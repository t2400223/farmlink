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

    def test_sales_stays_on_screen_and_can_be_undone(self):
        self.receive([(self.tomato, 5)])
        url = reverse('farmlink:sales')
        r = self.client.post(url, {'product': self.tomato.id, 'kind': 'sale', 'quantity': 2}, follow=True)
        # 操作完了画面をはさまず、同じ画面の上に結果と「取り消す」が出る
        self.assertEqual(r.redirect_chain[-1][0], f'{url}?product={self.tomato.id}')
        self.assertContains(r, '山田農園のトマト 2袋 を記録しました（残り 5 → 3）')
        self.assertContains(r, '取り消す')
        self.assertEqual(self.tomato.stock(), 3)
        # 結果は1回だけ出す（再読み込みでは出ない）
        self.assertNotContains(self.client.get(url), 'を記録しました')
        # 取り消すと在庫が元に戻る
        t = Transaction.objects.get(kind=Transaction.SALE)
        r = self.client.post(reverse('farmlink:cancel', args=[t.id]), {'next': 'farmlink:sales'}, follow=True)
        self.assertContains(r, '取り消しました')
        self.assertEqual(self.tomato.stock(), 5)
        # 販売画面で返品はできない
        self.client.post(url, {'product': self.tomato.id, 'kind': 'return', 'quantity': 1})
        self.assertEqual(self.tomato.stock(), 5)

    def test_returns_show_done_with_cancel(self):
        self.receive([(self.tomato, 5)])
        r = self.client.post(reverse('farmlink:returns'),
                             {'product': self.tomato.id, 'kind': 'discard', 'quantity': 1, 'memo': '傷み'})
        self.assertContains(r, '残り 5 → 4')
        self.assertContains(r, 'まちがえたので取り消す')

    def test_settled_and_receipt_records_cannot_be_cancelled(self):
        self.receive([(self.tomato, 5)])
        sale = services.record_outgoing(self.tomato, Transaction.SALE, 1, self.staff)
        services.settle(self.yamada, self.staff, SIGN)
        self.client.post(reverse('farmlink:cancel', args=[sale.id]))
        self.client.post(reverse('farmlink:cancel', args=[Transaction.objects.get(kind=Transaction.IN).id]))
        self.assertEqual(Transaction.objects.count(), 2)  # どちらも残っている
        self.assertEqual(self.client.get(reverse('farmlink:cancel', args=[sale.id])).status_code, 405)

    def test_settle_rejects_if_records_changed_after_opening(self):
        self.receive([(self.tomato, 5)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        r = self.client.get(reverse('farmlink:settle'), {'farmer': self.yamada.id})
        shown = r.context['ids']
        # 画面を開いたあとに、もう1袋売れた
        services.record_outgoing(self.tomato, Transaction.SALE, 1, self.staff)
        r = self.client.post(reverse('farmlink:settle'), {'farmer': self.yamada.id, 'ids': shown, 'signature': SIGN},
                             follow=True)
        self.assertContains(r, '記録が変わりました')
        self.assertEqual(Settlement.objects.count(), 0)
        # 開き直して、出ている内容にサインすれば確定する
        shown = self.client.get(reverse('farmlink:settle'), {'farmer': self.yamada.id}).context['ids']
        self.client.post(reverse('farmlink:settle'), {'farmer': self.yamada.id, 'ids': shown, 'signature': SIGN})
        self.assertEqual(Settlement.objects.get().subtotal, 3 * 135)

    def test_price_can_change_but_cost_waits_for_settlement(self):
        self.receive([(self.tomato, 5)])
        services.record_outgoing(self.tomato, Transaction.SALE, 1, self.staff)
        url = reverse('farmlink:product_detail', args=[self.tomato.id])
        r = self.client.post(url, {'cost': 135, 'price': 200})
        self.assertContains(r, '店頭価格 ¥194 → ¥200')
        r = self.client.post(url, {'cost': 140, 'price': 210})  # 精算していない分があるので原価は変えられない
        self.assertContains(r, '先にいまの原価で精算')
        self.tomato.refresh_from_db()
        self.assertEqual((self.tomato.cost, self.tomato.price), (135, 200))  # 店頭価格もそのまま
        self.assertContains(self.client.post(url, {'cost': 135, 'price': 200}), 'いまと同じです')

    def test_history_of_returns_and_bad_input(self):
        self.receive([(self.tomato, 5)])
        services.record_outgoing(self.tomato, Transaction.RETURN, 2, self.staff, '売れ残り')
        r = self.client.get(reverse('farmlink:history_list', args=['out']))
        self.assertContains(r, '返品・廃棄履歴')
        self.assertContains(r, '売れ残り')
        self.assertEqual(self.client.get(reverse('farmlink:history_list', args=['xyz'])).status_code, 404)
        # おかしな入力でも 500 にならない
        self.client.get(reverse('farmlink:receive'), {'farmer': self.yamada.id})
        self.assertEqual(self.client.post(reverse('farmlink:receive'), {'action': 'remove', 'index': 'x'}).status_code,
                         302)
        self.assertEqual(self.client.get(reverse('farmlink:settle'), {'farmer': 'abc'}).status_code, 200)

    def test_stock_list_matches_each_product(self):
        self.receive([(self.tomato, 5), (self.nasu, 3)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        services.record_outgoing(self.nasu, Transaction.DISCARD, 1, self.staff)
        for p in services.products_with_stock():
            self.assertEqual(p.left, p.stock())
        # 一覧は1回の問い合わせ。商品が増えても回数は変わらない（ログインの確認3回＋一覧1回）
        with self.assertNumQueries(4):
            self.client.get(reverse('farmlink:stock'))
        Product.objects.create(farmer=self.hokuto, name='にんじん', cost=90, price=140)
        with self.assertNumQueries(4):
            self.client.get(reverse('farmlink:stock'))

    def test_settle_screen(self):
        self.receive([(self.tomato, 5)])
        services.record_outgoing(self.tomato, Transaction.SALE, 2, self.staff)
        r = self.client.get(reverse('farmlink:settle'), {'farmer': self.yamada.id})
        self.assertContains(r, '¥270')
        # 画面に出ていた取引（ids）がないと確定しない
        self.client.post(reverse('farmlink:settle'), {'farmer': self.yamada.id, 'signature': SIGN})
        self.assertEqual(Settlement.objects.count(), 0)
        self.client.post(reverse('farmlink:settle'), {'farmer': self.yamada.id, 'ids': r.context['ids'], 'signature': SIGN})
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
        self.receive([(self.tomato, 5)])
        sale = services.record_outgoing(self.tomato, Transaction.SALE, 1, self.staff)
        self.assertEqual(self.client.post(reverse('farmlink:cancel', args=[sale.id])).status_code, 403)
        self.assertTrue(Transaction.objects.filter(pk=sale.pk).exists())

    def test_farmer_sees_own_returns_and_refill_hint(self):
        self.receive([(self.tomato, 5)])
        self.receive([(self.potato, 5)], farmer=self.hokuto)
        services.record_outgoing(self.tomato, Transaction.RETURN, 3, self.staff, '売れ残り')
        services.record_outgoing(self.potato, Transaction.RETURN, 1, self.staff)
        r = self.client.get(reverse('farmlink:farmer_history_list', args=['out']))
        self.assertContains(r, 'トマト')
        self.assertNotContains(r, 'じゃがいも')
        r = self.client.get(reverse('farmlink:farmer_stock'))
        self.assertContains(r, '補充の目安')  # トマトの残りは 2

    def test_login_sends_each_role_to_own_menu(self):
        self.client.logout()
        r = self.client.post(reverse('farmlink:login'), {'username': 'yamada', 'password': 'pass12345'}, follow=True)
        self.assertContains(r, '山田農園さんのメニュー')
        self.client.logout()
        r = self.client.post(reverse('farmlink:login'), {'username': 'yamada', 'password': 'wrong'})
        self.assertContains(r, 'IDかパスワードがちがいます')
