"""画面。どの作業も「メニュー → 作業 → 完了 → メニュー」の流れ（設計書 第2章・第3章）"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import services
from .forms import NewProductForm, OutgoingForm, PriceForm, ReceiveLineForm, SignatureForm
from .models import Farmer, Product, Profile, Transaction
from .services import BusinessError


# ---------- 権限 ----------
def role_required(role):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            profile = getattr(request.user, 'profile', None)
            if profile is None or profile.role != role:
                return HttpResponseForbidden('この画面は使えません。')
            return view(request, *args, **kwargs)
        return wrapper
    return deco


staff_only = role_required(Profile.STAFF)
farmer_only = role_required(Profile.FARMER)


class LoginView(auth_views.LoginView):
    template_name = 'farmlink/login.html'
    redirect_authenticated_user = True


@login_required
def home(request):
    profile = getattr(request.user, 'profile', None)
    if profile and profile.is_farmer:
        return redirect('farmlink:farmer_menu')
    if profile and profile.is_staff_member:
        return redirect('farmlink:menu')
    return HttpResponseForbidden('利用者区分が設定されていません。管理者に連絡してください。')


def done(request, title, lines, again_url, again_label='続けて操作する', cancel=None):
    """操作完了画面。cancel に取引を渡すと「取り消す」ボタンを出す"""
    return render(request, 'farmlink/done.html', {
        'title': title, 'lines': lines, 'again_url': again_url, 'again_label': again_label, 'cancel': cancel})


# ---------- 店員：メニュー ----------
@staff_only
def menu(request):
    return render(request, 'farmlink/menu.html')


# ---------- 店員：入庫登録 → 入庫の確認（サイン） → 入庫完了 ----------
SESSION_KEY = 'receive'


def _cart(request):
    return request.session.get(SESSION_KEY, {'farmer': None, 'lines': []})


def _save_cart(request, cart):
    request.session[SESSION_KEY] = cart


def _cart_lines(cart):
    products = {p.id: p for p in Product.objects.filter(id__in=[l['product'] for l in cart['lines']])}
    return [(products[l['product']], l['quantity']) for l in cart['lines'] if l['product'] in products]


@staff_only
def receive(request):
    cart = _cart(request)
    farmers = Farmer.objects.all()
    farmer = None
    if request.GET.get('farmer'):
        farmer = get_object_or_404(Farmer, pk=request.GET['farmer'])
        if cart['farmer'] != farmer.id:  # 農家さんを変えたら、リストを空にする
            cart = {'farmer': farmer.id, 'lines': []}
            _save_cart(request, cart)
    elif cart['farmer']:
        farmer = Farmer.objects.filter(pk=cart['farmer']).first()

    line_form = ReceiveLineForm(farmer=farmer)
    product_form = NewProductForm()
    if request.method == 'POST' and farmer:
        if request.POST.get('action') == 'new_product':
            product_form = NewProductForm(request.POST)
            if product_form.is_valid():
                p = product_form.save(commit=False)
                p.farmer = farmer
                if Product.objects.filter(farmer=farmer, name=p.name).exists():
                    product_form.add_error('name', 'その商品はもう登録されています。')
                else:
                    p.save()
                    messages.success(request, f'「{p.display_name}」を登録しました。数量を入れてリストに追加してください。')
                    return redirect(f"{reverse('farmlink:receive')}?product={p.id}")
        elif request.POST.get('action') == 'remove':
            idx = request.POST.get('index', '')
            idx = int(idx) if idx.isdigit() else -1
            if 0 <= idx < len(cart['lines']):
                cart['lines'].pop(idx)
                _save_cart(request, cart)
            return redirect('farmlink:receive')
        else:
            line_form = ReceiveLineForm(request.POST, farmer=farmer)
            if line_form.is_valid():
                p = line_form.cleaned_data['product']
                # 値段が変わったときだけ書きかえる
                cost, price = request.POST.get('cost'), request.POST.get('price')
                changed = []
                if cost and cost.isdigit() and int(cost) > 0 and int(cost) != p.cost:
                    try:
                        services.change_cost(p, int(cost))
                        changed.append('原価')
                    except BusinessError as e:
                        messages.error(request, str(e))
                        return redirect(f"{reverse('farmlink:receive')}?product={p.id}")
                if price and price.isdigit() and int(price) > 0 and int(price) != p.price:
                    p.price = int(price)
                    p.save(update_fields=['price'])
                    changed.append('店頭価格')
                cart['lines'].append({'product': p.id, 'quantity': line_form.cleaned_data['quantity']})
                _save_cart(request, cart)
                if changed:
                    messages.info(request, f'{p.display_name}の{"・".join(changed)}を変更しました。')
                return redirect('farmlink:receive')

    selected = None
    if farmer and request.GET.get('product'):
        selected = Product.objects.filter(pk=request.GET['product'], farmer=farmer).first()
    lines = _cart_lines(cart)
    return render(request, 'farmlink/receive.html', {
        'farmers': farmers, 'farmer': farmer, 'products': services.products_for(farmer) if farmer else [],
        'selected': selected, 'line_form': line_form, 'product_form': product_form,
        'lines': lines, 'total': sum(p.cost * q for p, q in lines),
        'show_new': request.GET.get('new') == '1' or product_form.errors,
    })


@staff_only
def receive_confirm(request):
    cart = _cart(request)
    farmer = Farmer.objects.filter(pk=cart['farmer']).first()
    lines = _cart_lines(cart)
    if not farmer or not lines:
        messages.error(request, '入庫する商品がありません。')
        return redirect('farmlink:receive')
    form = SignatureForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            receipt = services.record_receipt(farmer, request.user, lines, form.cleaned_data['signature'])
        except BusinessError as e:
            messages.error(request, str(e))
        else:
            request.session.pop(SESSION_KEY, None)
            return redirect('farmlink:receive_done', pk=receipt.pk)
    return render(request, 'farmlink/receive_confirm.html', {
        'farmer': farmer, 'lines': [(p, q, p.cost * q) for p, q in lines],
        'total': sum(p.cost * q for p, q in lines), 'form': form})


@staff_only
def receive_done(request, pk):
    from .models import Receipt
    r = get_object_or_404(Receipt, pk=pk)
    names = '・'.join(t.product.name for t in r.transactions.select_related('product'))
    return done(request, '入庫を記録しました',
                [f'{r.farmer.name}・{r.transactions.count()}品目（{names}）',
                 f'原価の合計 ¥{r.total_cost():,}・農家さんのサイン済み'],
                reverse('farmlink:receive'), '次の農家さんの入庫')


# ---------- 店員：販売・自家消費、返品・廃棄 ----------
LAST_KEY = 'last_outgoing'  # 販売・自家消費の画面で、直前に記録したもの（取り消し用）


def _outgoing(request, kinds, template, url_name, stay):
    """stay=True（販売・自家消費）は、記録しても画面を移らずに上に結果と「取り消す」を出す。
    営業中にいちばん使う画面なので、操作完了画面をはさまずにタッチの回数を減らす"""
    form = OutgoingForm(request.POST or None, kinds=kinds, initial={'kind': kinds[0], 'quantity': 1})
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        before = d['product'].stock()
        try:
            t = services.record_outgoing(d['product'], d['kind'], d['quantity'], request.user, d['memo'])
        except BusinessError as e:
            form.add_error('quantity', str(e))
        else:
            if stay:
                request.session[LAST_KEY] = {'id': t.id, 'before': before}
                return redirect(f"{reverse(url_name)}?product={t.product_id}")
            return done(request, '記録しました',
                        [f'{t.get_kind_display()}　{t.product.display_name} {t.quantity}{t.product.unit}',
                         f'残り {before} → {before - t.quantity}'],
                        reverse(url_name), cancel=t)
    last = None
    if stay and request.method == 'GET' and LAST_KEY in request.session:
        info = request.session.pop(LAST_KEY)  # 結果は1回だけ出す
        last = Transaction.objects.select_related('product').filter(pk=info['id']).first()
        if last:
            last.before = info['before']
            last.after = info['before'] - last.quantity
    selected_id = request.POST.get('product') or request.GET.get('product')
    return render(request, template, {'products': services.products_with_stock(), 'form': form,
                                      'selected_id': str(selected_id or ''), 'kinds': kinds, 'last': last,
                                      'next': url_name})


@staff_only
def sales(request):
    return _outgoing(request, [Transaction.SALE, Transaction.USE], 'farmlink/sales.html', 'farmlink:sales', stay=True)


@staff_only
def returns(request):
    return _outgoing(request, [Transaction.RETURN, Transaction.DISCARD], 'farmlink/returns.html', 'farmlink:returns',
                     stay=False)


CANCEL_BACK = {'farmlink:sales', 'farmlink:returns'}


@staff_only
@require_POST
def cancel(request, pk):
    """打ちまちがえた記録を取り消して、元の画面に戻る"""
    t = get_object_or_404(Transaction.objects.select_related('product'), pk=pk)
    back = request.POST.get('next') if request.POST.get('next') in CANCEL_BACK else 'farmlink:menu'
    try:
        services.cancel_outgoing(t)
    except BusinessError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f'取り消しました：{t.get_kind_display()}　{t.product.display_name} '
                                  f'{t.quantity}{t.product.unit}（在庫を元に戻しました）')
    return redirect(back)


# ---------- 在庫管理・商品詳細 ----------
def _stock_rows(farmer=None):
    return [{'p': p, 'left': p.left, 'last_in': p.last_in} for p in services.products_with_stock(farmer)]


def _detail_counts(p):
    counts = {k: 0 for k, _ in Transaction.KIND_CHOICES}
    for t in p.transactions.all():
        counts[t.kind] += t.quantity
    return counts


@staff_only
def stock(request):
    return render(request, 'farmlink/stock.html', {'rows': _stock_rows()})


@staff_only
def product_detail(request, pk):
    p = get_object_or_404(Product.objects.select_related('farmer'), pk=pk)
    form = PriceForm(request.POST or None, initial={'cost': p.cost, 'price': p.price})
    if request.method == 'POST' and form.is_valid():
        cost, price = form.cleaned_data['cost'], form.cleaned_data['price']
        lines = [p.display_name]
        try:
            # 原価を先に確かめる（精算していない分があると変えられない）。だめなら店頭価格も変えない
            if cost != p.cost:
                old = services.change_cost(p, cost)
                lines.append(f'原価 ¥{old:,} → ¥{p.cost:,}（農家さんの画面にも出ます）')
            if price != p.price:
                old = services.change_price(p, price)
                lines.append(f'店頭価格 ¥{old:,} → ¥{p.price:,}')
        except BusinessError as e:
            form.add_error('cost', str(e))
        else:
            if len(lines) == 1:
                form.add_error(None, '原価も店頭価格も、いまと同じです。')
            else:
                return done(request, '価格を変更しました', lines, reverse('farmlink:stock'))
    return render(request, 'farmlink/product_detail.html', {
        'p': p, 'left': p.stock(), 'counts': _detail_counts(p), 'last': p.last_receipt(), 'form': form,
        'unsettled': p.has_unsettled_usage()})


# ---------- 履歴 ----------
HISTORY_KINDS = {
    'use': ([Transaction.SALE, Transaction.USE], '使用・販売履歴'),
    'in': ([Transaction.IN], '仕入履歴'),
    'out': ([Transaction.RETURN, Transaction.DISCARD], '返品・廃棄履歴'),
}


def _history(request, kind, farmer=None, base='farmlink/base_staff.html'):
    qs = Transaction.objects.select_related('product__farmer', 'staff', 'receipt')
    if farmer:
        qs = qs.filter(product__farmer=farmer)
    kinds, title = HISTORY_KINDS.get(kind, (None, None))
    if kinds is None:
        raise Http404
    qs = qs.filter(kind__in=kinds)
    return render(request, 'farmlink/history_list.html', {
        'rows': qs[:200], 'kind': kind, 'title': title, 'base': base, 'farmer_view': bool(farmer)})


@staff_only
def history(request):
    return render(request, 'farmlink/history.html', {'base': 'farmlink/base_staff.html', 'prefix': ''})


@staff_only
def history_list(request, kind):
    return _history(request, kind)


# ---------- 売上精算 ----------
@staff_only
def settle(request):
    farmers = Farmer.objects.all()
    if not farmers:
        messages.error(request, '取引先がまだ登録されていません。')
        return redirect('farmlink:menu')
    farmer_id = request.GET.get('farmer') or request.POST.get('farmer') or ''
    farmer = get_object_or_404(Farmer, pk=farmer_id) if farmer_id.isdigit() else farmers.first()
    rows = services.unsettled(farmer)
    form = SignatureForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        # 農家さんがサインしたときに画面に出ていた取引（これと中身がちがえば確定しない）
        shown = [int(i) for i in request.POST.get('ids', '').split(',') if i.isdigit()]
        try:
            s = services.settle(farmer, request.user, form.cleaned_data['signature'], shown_ids=shown)
        except BusinessError as e:
            messages.error(request, str(e))
        else:
            return done(request, '精算しました',
                        [f'{farmer.name}さんへの支払額 ¥{s.total:,}', f'原価 ¥{s.subtotal:,} + 消費税 ¥{s.tax:,}・サイン済み'],
                        reverse('farmlink:settle'))
    last = farmer.settlements.first()
    return render(request, 'farmlink/settle.html', {
        'farmers': farmers, 'farmer': farmer, 'rows': rows, 'sum': services.summarize(rows),
        'ids': ','.join(map(str, services.unsettled_ids(rows))), 'last': last, 'form': form})


# ---------- 農家さん（見るだけ） ----------
def _my_farmer(request):
    return request.user.profile.farmer


@farmer_only
def farmer_menu(request):
    return render(request, 'farmlink/farmer_menu.html', {'farmer': _my_farmer(request)})


@farmer_only
def farmer_stock(request):
    return render(request, 'farmlink/farmer_stock.html', {'rows': _stock_rows(_my_farmer(request))})


@farmer_only
def farmer_product(request, pk):
    p = get_object_or_404(Product, pk=pk, farmer=_my_farmer(request))  # ほかの農家さんの商品は 404
    return render(request, 'farmlink/farmer_product.html', {
        'p': p, 'left': p.stock(), 'counts': _detail_counts(p), 'last': p.last_receipt()})


@farmer_only
def farmer_history(request):
    return render(request, 'farmlink/history.html', {'base': 'farmlink/base_farmer.html', 'prefix': 'farmer_'})


@farmer_only
def farmer_history_list(request, kind):
    return _history(request, kind, farmer=_my_farmer(request), base='farmlink/base_farmer.html')
