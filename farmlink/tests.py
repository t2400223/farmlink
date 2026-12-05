"""テスト： python manage.py test farmlink"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from . import services
from .models import Farmer, Product, Profile, Receipt, Settlement, Transaction
from .services import BusinessError

SIGN = 'data:image/png;base64,' + 'A' * 300


class Base(TestCase):
    def setUp(self):
        self.yamada = Farmer.objects.create(name='山田農園')
        self.hokuto = Farmer.objects.create(name='北杜ファーム')
        self.staff = self.user('sato', Profile.STAFF)
        self.farmer_user = self.user('yamada', Profile.FARMER, self.yamada)
        self.tomato = Product.objects.create(farmer=self.yamada, name='トマト', cost=135, price=194)
        self.nasu = Product.objects.create(farmer=self.yamada, name='なす', cost=100, price=162, tax_rate=10)
        self.potato = Product.objects.create(farmer=self.hokuto, name='じゃがいも', cost=150, price=216)

    def user(self, name, role, farmer=None):
        u = User.objects.create_user(name, password='pass12345')
        Profile.objects.create(user=u, role=role, farmer=farmer)
        return u

    def receive(self, lines, farmer=None):
        return services.record_receipt(farmer or self.yamada, self.staff, lines, SIGN)


class ServiceTests(Base):
    """業務の処理（クラス）のテスト"""

    def test_receipt_increases_stock(self):
        self.receive([(self.tomato, 10), (self.nasu, 6)])
        self.assertEqual(self.tomato.stock(), 10)
        self.assertEqual(self.nasu.stock(), 6)

    def test_receipt_needs_signature_and_same_farmer(self):
        with self.assertRaises(BusinessError):
            services.record_receipt(self.yamada, self.staff, [(self.tomato, 1)], '')
        with self.assertRaises(BusinessError):
            self.receive([(self.potato, 1)])  # 北杜ファームの商品は山田農園の入庫にまぜられない
        self.assertEqual(Receipt.objects.count(), 0)  # 途中で失敗したら何も残らない

    def test_outgoing_cannot_exceed_stock(self):
        self.receive([(self.tomato, 3)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        with self.assertRaises(BusinessError):
            services.record_outgoing(self.tomato, Transaction.USE, 2, self.staff)
        self.assertEqual(self.tomato.stock(), 1)

    def test_settle_counts_only_unsettled_sales_and_use(self):
        self.receive([(self.tomato, 10), (self.nasu, 5)])
        services.record_outgoing(self.tomato, Transaction.SALE, 3, self.staff)
        services.record_outgoing(self.tomato, Transaction.USE, 2, self.staff)
        services.record_outgoing(self.tomato, Transaction.DISCARD, 1, self.staff)  # 廃棄は払わない
        services.record_outgoing(self.nasu, Transaction.SALE, 1, self.staff)
        s = services.settle(self.yamada, self.staff, SIGN)
        self.assertEqual(s.subtotal, 5 * 135 + 100)
        self.assertEqual(s.tax, (5 * 135) * 8 // 100 + 100 * 10 // 100)  # 税率ごとに切り捨て
        self.assertEqual(s.total, s.subtotal + s.tax)
        # 2回目は「まだ精算していない分」がないので精算できない
        self.assertEqual(services.unsettled(self.yamada), [])
        with self.assertRaises(BusinessError):
            services.settle(self.yamada, self.staff, SIGN)
        # 精算のあとに売れた分だけが次の精算に入る
        services.record_outgoing(self.tomato, Transaction.SALE, 1, self.staff)
        self.assertEqual(services.summarize(services.unsettled(self.yamada))['subtotal'], 135)

    def test_cost_change_requires_settlement_first(self):
        self.receive([(self.tomato, 10)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        with self.assertRaises(BusinessError):
            services.change_cost(self.tomato, 140)
        services.settle(self.yamada, self.staff, SIGN)
        services.change_cost(self.tomato, 140)
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.cost, 140)
        self.assertEqual(self.tomato.display_name, '山田農園のトマト')


class StaffScreenTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def test_menu_has_no_approval(self):
        r = self.client.get(reverse('farmlink:menu'))
        self.assertContains(r, '入庫登録')
        self.assertNotContains(r, '承認')

    def test_receive_flow(self):
        url = reverse('farmlink:receive')
        self.client.get(url, {'farmer': self.yamada.id})
        self.client.post(url, {'product': self.tomato.id, 'quantity': 10})
        self.client.post(url, {'product': self.nasu.id, 'quantity': 4})
        r = self.client.get(reverse('farmlink:receive_confirm'))
        self.assertContains(r, '山田農園のトマト')
        # サインなしでは確定しない
        r = self.client.post(reverse('farmlink:receive_confirm'), {'signature': ''})
        self.assertEqual(Receipt.objects.count(), 0)
        r = self.client.post(reverse('farmlink:receive_confirm'), {'signature': SIGN})
        self.assertRedirects(r, reverse('farmlink:receive_done', args=[Receipt.objects.get().pk]))
        self.assertEqual(self.tomato.stock(), 10)
        self.assertEqual(self.nasu.stock(), 4)

    def test_sales_records_and_shows_done(self):
        self.receive([(self.tomato, 5)])
        r = self.client.post(reverse('farmlink:sales'), {'product': self.tomato.id, 'kind': 'sale', 'quantity': 2})
        self.assertContains(r, '記録しました')
        self.assertContains(r, '残り 5 → 3')
        # 販売画面で返品はできない
        self.client.post(reverse('farmlink:sales'), {'product': self.tomato.id, 'kind': 'return', 'quantity': 1})
        self.assertEqual(self.tomato.stock(), 3)

    def test_settle_screen(self):
        self.receive([(self.tomato, 5)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        r = self.client.get(reverse('farmlink:settle'), {'farmer': self.yamada.id})
        self.assertContains(r, '¥270')
        self.client.post(reverse('farmlink:settle'), {'farmer': self.yamada.id, 'signature': SIGN})
        self.assertEqual(Settlement.objects.get().total, 270 + 21)

    def test_unknown_product_is_404(self):
        self.assertEqual(self.client.get(reverse('farmlink:product_detail', args=[999])).status_code, 404)


class FarmerScreenTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.farmer_user)

    def test_farmer_sees_only_own_products(self):
        r = self.client.get(reverse('farmlink:farmer_stock'))
        self.assertContains(r, 'トマト')
        self.assertNotContains(r, 'じゃがいも')
        self.assertEqual(self.client.get(reverse('farmlink:farmer_product', args=[self.potato.id])).status_code, 404)

    def test_farmer_cannot_use_staff_screens(self):
        self.assertEqual(self.client.get(reverse('farmlink:menu')).status_code, 403)
        self.assertEqual(self.client.post(reverse('farmlink:sales'), {}).status_code, 403)

    def test_login_sends_each_role_to_own_menu(self):
        self.client.logout()
        r = self.client.post(reverse('farmlink:login'), {'username': 'yamada', 'password': 'pass12345'}, follow=True)
        self.assertContains(r, '山田農園さんのメニュー')
        self.client.logout()
        r = self.client.post(reverse('farmlink:login'), {'username': 'yamada', 'password': 'wrong'})
        self.assertContains(r, 'IDかパスワードがちがいます')
