"""業務の処理（画面から呼ぶ）。テストはここを中心に書く"""
from collections import OrderedDict

from django.db import transaction as db_transaction
from django.db.models import Max, Q, Sum
from django.db.models.functions import Coalesce

from .models import Product, Receipt, Settlement, Transaction


class BusinessError(Exception):
    """画面にそのまま出せるエラー"""


def record_receipt(farmer, staff, lines, signature):
    """入庫を確定する。lines は [(product, quantity), ...]"""
    if not lines:
        raise BusinessError('入庫する商品がありません。')
    if not signature:
        raise BusinessError('農家さんのサインがありません。')
    with db_transaction.atomic():
        receipt = Receipt.objects.create(farmer=farmer, staff=staff, signature=signature)
        for product, qty in lines:
            if product.farmer_id != farmer.id:
                raise BusinessError('ほかの農家さんの商品はまぜられません。')
            if qty < 1:
                raise BusinessError('数量は1以上にしてください。')
            Transaction.objects.create(
                product=product, kind=Transaction.IN, quantity=qty, cost=product.cost,
                price=product.price, tax_rate=product.tax_rate, staff=staff, receipt=receipt)
    return receipt


def record_outgoing(product, kind, quantity, staff, memo=''):
    """販売・自家消費・返品・廃棄を記録して在庫を減らす"""
    if kind == Transaction.IN:
        raise BusinessError('入庫は入庫登録から行ってください。')
    if quantity < 1:
        raise BusinessError('数量は1以上にしてください。')
    with db_transaction.atomic():
        stock = product.stock()
        if quantity > stock:
            raise BusinessError(f'残りは {stock}{product.unit} です。それより多くは記録できません。')
        return Transaction.objects.create(
            product=product, kind=kind, quantity=quantity, cost=product.cost, price=product.price,
            tax_rate=product.tax_rate, memo=memo, staff=staff)


def unsettled(farmer):
    """まだ精算していない販売・自家消費を、商品ごとにまとめる"""
    qs = (Transaction.objects.filter(product__farmer=farmer, kind__in=Transaction.PAYABLE, settlement__isnull=True)
          .select_related('product').order_by('product_id', 'created_at'))
    rows = OrderedDict()
    for t in qs:
        key = (t.product_id, t.cost, t.tax_rate)  # 原価が途中で変わっても、記録したときの原価で払う
        r = rows.setdefault(key, {'product': t.product, 'cost': t.cost, 'tax_rate': t.tax_rate,
                                  'sold': 0, 'used': 0, 'ids': []})
        r['sold' if t.kind == Transaction.SALE else 'used'] += t.quantity
        r['ids'].append(t.id)
    result = []
    for r in rows.values():
        r['total_qty'] = r['sold'] + r['used']
        r['amount'] = r['total_qty'] * r['cost']
        result.append(r)
    return result


def summarize(rows):
    """原価の合計・消費税（税率ごとに1円未満切り捨て）・支払額"""
    subtotal = sum(r['amount'] for r in rows)
    tax = 0
    for rate in {r['tax_rate'] for r in rows}:
        tax += sum(r['amount'] for r in rows if r['tax_rate'] == rate) * rate // 100
    return {'subtotal': subtotal, 'tax': tax, 'total': subtotal + tax}


def unsettled_ids(rows):
    return sorted(i for r in rows for i in r['ids'])


def settle(farmer, staff, signature, shown_ids=None):
    """まだ精算していない分を精算し、取引を「精算済み」にする。
    shown_ids は、農家さんがサインしたときに画面に出ていた取引。その間に記録が増えたり
    取り消されたりして中身が変わっていたら、サインした金額とずれるので確定しない"""
    if not signature:
        raise BusinessError('農家さんのサインがありません。')
    with db_transaction.atomic():
        rows = unsettled(farmer)
        if not rows:
            raise BusinessError('まだ精算していない取引はありません。')
        if shown_ids is not None and sorted(shown_ids) != unsettled_ids(rows):
            raise BusinessError('画面を開いたあとに販売・自家消費の記録が変わりました。'
                                '金額を確かめて、もう一度サインをもらってください。')
        s = summarize(rows)
        settlement = Settlement.objects.create(farmer=farmer, staff=staff, signature=signature, **s)
        ids = [i for r in rows for i in r['ids']]
        Transaction.objects.filter(id__in=ids).update(settlement=settlement)
    return settlement


def change_cost(product, new_cost):
    """原価を変える。まだ精算していない分があるときは、先に精算してもらう（RFP）"""
    if new_cost < 1:
        raise BusinessError('原価は1円以上にしてください。')
    if product.has_unsettled_usage():
        raise BusinessError('まだ精算していない分があります。先にいまの原価で精算してから変えてください。')
    old = product.cost
    product.cost = new_cost
    product.save(update_fields=['cost'])
    return old


def change_price(product, new_price):
    """店頭価格を変える。店頭価格はお店が決めるので、精算していない分があっても変えられる"""
    if new_price < 1:
        raise BusinessError('店頭価格は1円以上にしてください。')
    old = product.price
    product.price = new_price
    product.save(update_fields=['price'])
    return old


def cancel_outgoing(t):
    """打ちまちがえた販売・自家消費・返品・廃棄を取り消す（在庫は自動で元に戻る）。
    精算した記録は、農家さんのサインした金額が変わるので取り消せない"""
    if t.kind == Transaction.IN:
        raise BusinessError('入庫は取り消せません。')
    if t.settlement_id:
        raise BusinessError('精算済みの記録は取り消せません。')
    t.delete()


def products_for(farmer=None):
    qs = Product.objects.filter(active=True).select_related('farmer')
    return qs.filter(farmer=farmer) if farmer else qs


def products_with_stock(farmer=None):
    """残りの数（left）と最後の入庫日時（last_in）つきの商品。1回の問い合わせでまとめて計算する"""
    return products_for(farmer).annotate(
        left=Coalesce(Sum('transactions__quantity', filter=Q(transactions__kind=Transaction.IN)), 0)
        - Coalesce(Sum('transactions__quantity', filter=~Q(transactions__kind=Transaction.IN)), 0),
        last_in=Max('transactions__created_at', filter=Q(transactions__kind=Transaction.IN)),
    )
