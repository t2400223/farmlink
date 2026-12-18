from django import forms

from .models import Product, Transaction


class NewProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ['name', 'unit', 'cost', 'price', 'tax_rate']


class ReceiveLineForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none(), label='商品')
    quantity = forms.IntegerField(min_value=1, max_value=999, label='数量')

    def __init__(self, *args, farmer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product'].queryset = Product.objects.filter(farmer=farmer, active=True)


class OutgoingForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.filter(active=True), label='商品')
    quantity = forms.IntegerField(min_value=1, max_value=999, label='数量')
    memo = forms.CharField(max_length=100, required=False, label='理由')

    def __init__(self, *args, kinds=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['kind'] = forms.ChoiceField(
            choices=[c for c in Transaction.KIND_CHOICES if c[0] in kinds], label='処理区分')


class PriceForm(forms.Form):
    """商品詳細：原価（農家さんが決める）と店頭価格（お店が決める）の変更"""
    cost = forms.IntegerField(min_value=1, max_value=99999, label='原価（卸値）')
    price = forms.IntegerField(min_value=1, max_value=99999, label='店頭価格（税込）')


class SignatureForm(forms.Form):
    signature = forms.CharField(widget=forms.HiddenInput, error_messages={'required': '農家さんのサインがありません。'})

    def clean_signature(self):
        s = self.cleaned_data['signature']
        if not s.startswith('data:image/png;base64,') or len(s) < 200:
            raise forms.ValidationError('農家さんのサインがありません。')
        return s
