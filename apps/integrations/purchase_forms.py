from decimal import Decimal
from django import forms
from apps.expenses.category_fields import NonstockCategoryField
from apps.inventory.models import StockLocation
from apps.products.models import Product
from apps.purchases.models import Supplier, Purchase, PurchaseItem
from apps.purchases.forms import ExpenseCompetenceField
from .forms import QueryForm, MoneyInput


class PurchaseQueryForm(QueryForm):
    number = forms.RegexField(regex=r'^[0-9]{1,30}\Z', required=False, label='Número da NF',
                              widget=forms.TextInput(attrs={'inputmode': 'numeric'}))
    external_id = forms.RegexField(regex=r'^[0-9]{1,40}\Z', label='ID Bling', required=False)
    access_key = forms.RegexField(regex=r'^[0-9]{44}\Z', label='Chave de acesso (44 dígitos)', required=False)

    def clean(self):
        data = super().clean()
        if sum(bool(data.get(k)) for k in ('external_id', 'access_key', 'number')) > 1:
            raise forms.ValidationError('Use apenas número, ID Bling ou chave de acesso.')
        if data.get('number'):
            data['number_text'] = data['number']
            data['number'] = int(data['number'])
        else:
            data['number'] = None
            if data.get('series') is not None:
                raise forms.ValidationError('Informe a série junto com o número da NF.')
        return data

    source_status = forms.TypedChoiceField(label='Situação no Bling', coerce=int, choices=[(7, 'Registradas'), (5, 'Autorizadas'), (2, 'Canceladas — conferir divergências')])


class PurchaseReviewForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    supplier = forms.ModelChoiceField(label='Fornecedor cadastrado', queryset=Supplier.objects.filter(active=True),required=False)
    create_supplier=forms.BooleanField(label='Cadastrar novo fornecedor com os dados da nota',required=False)
    from apps.finance.models import FinancialAccount
    account = forms.ModelChoiceField(label='Conta bancária prevista para as parcelas',queryset=FinancialAccount.objects.filter(company_id=1,active=True),required=False,help_text='Será aplicada aos títulos quando a compra for confirmada. Não registra pagamento.')
    location = forms.ModelChoiceField(label='Estoque de destino', queryset=StockLocation.objects.filter(active=True))
    discount = forms.DecimalField(label='Desconto geral adicional (R$)', max_digits=18, decimal_places=2, min_value=0, initial=Decimal('0'), localize=True, widget=MoneyInput)
    freight = forms.DecimalField(label='Frete incluído na nota (R$)', max_digits=18, decimal_places=2, min_value=0, initial=Decimal('0'), localize=True, widget=MoneyInput)
    external_freight = forms.DecimalField(label='Frete pago à transportadora fora da nota (R$)', required=False, max_digits=18, decimal_places=2, min_value=0, localize=True, widget=MoneyInput, help_text='Rateado nos produtos de estoque. Não altera as parcelas nem registra pagamento à transportadora.')
    other_costs = forms.DecimalField(label='Outros custos de aquisição (R$)', max_digits=18, decimal_places=2, min_value=0, initial=Decimal('0'), localize=True, widget=MoneyInput)
    st_by_ncm = forms.CharField(label='ICMS-ST na entrada por NCM (fora da NF)', required=False,
        widget=forms.Textarea(attrs={'rows':3, 'placeholder':'85437092=510,82\n85354010=23,52'}),
        help_text='Uma linha por NCM: 8 dígitos = valor total do ST. O MVet rateia proporcionalmente ao valor líquido de cada item do mesmo NCM.')
    difal_by_ncm = forms.CharField(label='DIFAL na entrada por NCM (fora da NF)', required=False,
        widget=forms.Textarea(attrs={'rows':2, 'placeholder':'73121090=11,20'}),
        help_text='Uma linha por NCM. O valor é incorporado ao custo, mas não às parcelas do fornecedor.')
    acquisition_kind=forms.ChoiceField(label='Tipo de entrada',choices=Purchase._meta.get_field('acquisition_kind').choices,initial='NORMAL',required=False)

    def clean_acquisition_kind(self):return self.cleaned_data['acquisition_kind'] or 'NORMAL'

    def clean(self):
        data=super().clean()
        if not data.get('supplier') and not data.get('create_supplier'):
            self.add_error('supplier','Selecione um fornecedor ou marque cadastrar novo fornecedor.')
        if data.get('supplier') and data.get('create_supplier'):
            self.add_error('supplier','Limpe o fornecedor cadastrado para criar um novo.')
        return data


from apps.purchases.forms import SupplierForm

class ImportSupplierForm(SupplierForm):
    class Meta(SupplierForm.Meta):
        fields=['legal_name','trade_name','document','contact','phone','email','notes']


class LocalProductChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f'{obj.sku} · {obj.name} ({obj.unit})'


class PurchaseProductForm(forms.Form):
    discount=forms.DecimalField(label='Desconto total deste item (R$)',max_digits=18,decimal_places=2,min_value=0,initial=Decimal('0.00'),required=False,localize=True,widget=MoneyInput)
    ncm=forms.CharField(label='NCM fiscal',max_length=8,required=False,
        help_text='Preenchido pelo XML quando disponível; sem XML, informe o NCM para permitir rateio de ST e DIFAL.')
    ipi=forms.DecimalField(label='IPI deste item incluído na NF (R$)',max_digits=18,decimal_places=2,min_value=0,
        initial=Decimal('0'),required=False,localize=True,widget=MoneyInput)
    mode=forms.ChoiceField(label='Destino do item',choices=[('STOCK','Movimentar estoque'),('NEW','Cadastrar produto e movimentar estoque'),('NONSTOCK','Somente financeiro — sem estoque')],initial='STOCK',required=False)
    product = LocalProductChoice(label='Produto MVet', required=False, queryset=Product.objects.filter(active=True, kind='SIMPLE').order_by('name'))
    category=NonstockCategoryField()
    expense_date=ExpenseCompetenceField()
    new_sku=forms.CharField(label='SKU do novo produto',max_length=60,required=False)
    new_name=forms.CharField(label='Nome no MVet',max_length=240,required=False)
    new_unit=forms.CharField(label='Unidade no MVet',max_length=12,initial='UN',required=False)

    invoice_st=forms.DecimalField(label='ST/FCP-ST incluído na NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0'))
    credit_evidence = PurchaseItem._meta.get_field('credit_evidence').formfield()
    recoverable_tax=forms.DecimalField(label='Crédito tributário recuperável da linha (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0'),help_text='Conferir com a contabilidade. Excluído do custo, sem reduzir a obrigação fiscal/fornecedor.')

    def clean(self):
        data=super().clean();mode=data.get('mode') or 'STOCK';data['mode']=mode
        data['discount']=data.get('discount') or Decimal('0')
        data['ipi']=data.get('ipi') or Decimal('0')
        data['invoice_st']=data.get('invoice_st') or Decimal('0')
        data['recoverable_tax']=data.get('recoverable_tax') or Decimal('0')
        if mode=='STOCK' and not data.get('product'):self.add_error('product','Selecione o produto ou escolha cadastrar um novo.')
        if mode=='NEW':
            for field in ('new_sku','new_name','new_unit'):
                if not data.get(field):self.add_error(field,'Preencha para cadastrar o produto.')
            data['product']=None
        if mode!='NONSTOCK':data['category']=None
        else:data['product']=None
        return data

PurchaseProducts = forms.formset_factory(PurchaseProductForm, extra=0, min_num=1, validate_min=True, max_num=100, validate_max=True)
