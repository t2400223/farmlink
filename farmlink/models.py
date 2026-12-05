"""Farm Link のデータ（設計書 第4章を、12/2の面談に合わせて直したもの）

- 在庫の数は保存しない。取引記録を足し引きして毎回計算する（数がずれないように）
- 精算は期間ではなく「まだ精算していない取引」をまとめて行う
- 承認は、入庫と精算のときのサインとして残す
"""
from django.conf import settings
from django.db import models
from django.db.models import Q, Sum


class Farmer(models.Model):
    """取引先（農家さん）"""
    name = models.CharField('取引先名', max_length=30)
    contact = models.CharField('担当者名', max_length=30, blank=True)
    phone = models.CharField('電話番号', max_length=11, blank=True)

    class Meta:
        verbose_name = verbose_name_plural = '取引先'

    def __str__(self):
        return self.name


class Profile(models.Model):
    """ログインする人が店員か農家さんかを分ける"""
    STAFF, FARMER = 'staff', 'farmer'
    ROLE_CHOICES = [(STAFF, '店員'), (FARMER, '農家')]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField('利用者区分', max_length=10, choices=ROLE_CHOICES)
    farmer = models.ForeignKey(Farmer, on_delete=models.PROTECT, null=True, blank=True,
                               verbose_name='所属取引先', help_text='農家さんのときだけ設定')

    @property
    def is_staff_member(self):
        return self.role == self.STAFF

    @property
    def is_farmer(self):
        return self.role == self.FARMER


class Product(models.Model):
    """委託商品。商品名は「山田農園のトマト」のように農家さんの名前つきで見せる"""
    TAX_CHOICES = [(8, '8%（食品）'), (10, '10%')]
    farmer = models.ForeignKey(Farmer, on_delete=models.PROTECT, related_name='products', verbose_name='取引先')
    name = models.CharField('商品名', max_length=30)
    unit = models.CharField('単位', max_length=10, default='袋')
    cost = models.PositiveIntegerField('原価（卸値）')
    price = models.PositiveIntegerField('店頭価格（税込）')
    tax_rate = models.PositiveSmallIntegerField('税率', choices=TAX_CHOICES, default=8)
    active = models.BooleanField('取り扱い中', default=True)

    class Meta:
        verbose_name = verbose_name_plural = '商品'
        ordering = ['farmer_id', 'id']
        constraints = [models.UniqueConstraint(fields=['farmer', 'name'], name='unique_product_per_farmer')]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return f'{self.farmer.name}の{self.name}'

    def stock(self):
        """残りの数 = 入庫 − (販売 + 自家消費 + 返品 + 廃棄)"""
        sums = self.transactions.aggregate(
            inn=Sum('quantity', filter=Q(kind=Transaction.IN)),
            out=Sum('quantity', filter=~Q(kind=Transaction.IN)),
        )
        return (sums['inn'] or 0) - (sums['out'] or 0)

    def last_receipt(self):
        return self.transactions.filter(kind=Transaction.IN).order_by('-created_at').first()

    def has_unsettled_usage(self):
        return self.transactions.filter(kind__in=Transaction.PAYABLE, settlement__isnull=True).exists()


class Receipt(models.Model):
    """入庫（農家さんが1回に持ってきた分）。最後にサインをもらって確定する"""
    farmer = models.ForeignKey(Farmer, on_delete=models.PROTECT, related_name='receipts', verbose_name='取引先')
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='受け取った店員')
    created_at = models.DateTimeField('入庫日時', auto_now_add=True)
    signature = models.TextField('農家さんのサイン（PNGのデータURL）')

    class Meta:
        verbose_name = verbose_name_plural = '入庫'
        ordering = ['-created_at']

    def total_cost(self):
        return sum(t.quantity * t.cost for t in self.transactions.all())


class Settlement(models.Model):
    """精算。まだ精算していない販売・自家消費をまとめて支払う"""
    farmer = models.ForeignKey(Farmer, on_delete=models.PROTECT, related_name='settlements', verbose_name='取引先')
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='担当')
    created_at = models.DateTimeField('精算日時', auto_now_add=True)
    subtotal = models.PositiveIntegerField('原価の合計')
    tax = models.PositiveIntegerField('消費税')
    total = models.PositiveIntegerField('支払額')
    signature = models.TextField('農家さんのサイン（PNGのデータURL）')

    class Meta:
        verbose_name = verbose_name_plural = '精算'
        ordering = ['-created_at']


class Transaction(models.Model):
    """取引記録。入庫・販売・自家消費・返品・廃棄をすべてここに残す"""
    IN, SALE, USE, RETURN, DISCARD = 'in', 'sale', 'use', 'return', 'discard'
    KIND_CHOICES = [(IN, '入庫'), (SALE, '販売'), (USE, '自家消費'), (RETURN, '返品'), (DISCARD, '廃棄')]
    PAYABLE = [SALE, USE]  # 農家さんに支払う対象

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='transactions', verbose_name='商品')
    kind = models.CharField('処理区分', max_length=10, choices=KIND_CHOICES)
    quantity = models.PositiveIntegerField('数量')
    cost = models.PositiveIntegerField('原価（記録したときの値）')
    price = models.PositiveIntegerField('店頭価格（記録したときの値）')
    tax_rate = models.PositiveSmallIntegerField('税率（記録したときの値）')
    memo = models.CharField('理由', max_length=100, blank=True)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='担当')
    created_at = models.DateTimeField('日時', auto_now_add=True)
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, null=True, blank=True, related_name='transactions')
    settlement = models.ForeignKey(Settlement, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='transactions', verbose_name='精算')

    class Meta:
        verbose_name = verbose_name_plural = '取引記録'
        ordering = ['-created_at', '-id']

    @property
    def amount(self):
        return self.quantity * self.cost
