"""お試し用のデータを入れる： python manage.py seed_demo"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from farmlink import services
from farmlink.models import Farmer, Product, Profile, Transaction

DUMMY_SIGN = 'data:image/png;base64,' + 'A' * 300  # お試し用のサイン（本番では画面で書いたサインが入る）


class Command(BaseCommand):
    help = 'お試し用の取引先・商品・アカウント・取引を作る'

    @transaction.atomic
    def handle(self, *args, **opts):
        if Farmer.objects.exists():
            self.stdout.write('もうデータがあるので何もしません。')
            return
        yamada = Farmer.objects.create(name='山田農園', contact='山田', phone='0551000000')
        hokuto = Farmer.objects.create(name='北杜ファーム', contact='北杜', phone='0551111111')

        def account(username, password, role, farmer=None, name=''):
            u = User.objects.create_user(username=username, password=password, first_name=name)
            Profile.objects.create(user=u, role=role, farmer=farmer)
            return u

        sato = account('agile-sato', 'farmlink-pass', Profile.STAFF, name='佐藤')
        account('yamada', 'farmlink-pass', Profile.FARMER, yamada)
        account('hokuto', 'farmlink-pass', Profile.FARMER, hokuto)
        User.objects.create_superuser('admin', password='farmlink-admin')

        items = [(yamada, 'トマト', 135, 194, 10), (yamada, 'なす', 100, 162, 6), (yamada, 'きゅうり', 95, 151, 6),
                 (yamada, 'ピーマン', 80, 130, 8), (hokuto, 'ほうれん草', 120, 173, 5), (hokuto, 'じゃがいも', 150, 216, 10)]
        lines = {yamada: [], hokuto: []}
        for f, name, cost, price, qty in items:
            p = Product.objects.create(farmer=f, name=name, cost=cost, price=price)
            lines[f].append((p, qty))
        for f, ls in lines.items():
            services.record_receipt(f, sato, ls, DUMMY_SIGN)
        tomato = Product.objects.get(name='トマト')
        services.record_outgoing(tomato, Transaction.SALE, 3, sato)
        services.record_outgoing(tomato, Transaction.USE, 2, sato)
        services.record_outgoing(Product.objects.get(name='きゅうり'), Transaction.SALE, 5, sato)
        self.stdout.write(self.style.SUCCESS(
            'できました。店員 agile-sato / 農家 yamada・hokuto（パスワード farmlink-pass）、管理者 admin / farmlink-admin'))
