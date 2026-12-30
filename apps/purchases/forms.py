import uuid
from decimal import Decimal
from django import forms
from apps.expenses.category_fields import NonstockCategoryField
from django.utils import timezone
from apps.core.models import Company
from apps.products.models import Product
from apps.inventory.models import StockLocation
from .models import Purchase, PurchaseItem, Supplier
from .services import FIELDS

class SupplierForm(forms.ModelForm):
    class Meta:
        model=Supplier
        fields=['legal_name','trade_name','document','contact','phone','email','notes','active']
        widgets={'notes':forms.Textarea(attrs={'rows':2})}

def ncm_field(label):
    return forms.CharField(label=label + ' externo por NCM', required=False, max_length=5000,
        widget=forms.Textarea(attrs={'rows': 2, 'placeholder':'85437092=510,82'}),
        help_text='Uma linha por NCM. Substitui o tributo das linhas desse código pelo rateio proporcional. '
                  'Em branco, mantém os valores por item. Use zero para retirar o tributo.')


class PurchaseForm(forms.ModelForm):
    key=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    revision=forms.IntegerField(widget=forms.HiddenInput,initial=0)
    class Meta:
        model=Purchase
        fields=FIELDS
        widgets={'date':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'),'notes':forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        from apps.finance.models import FinancialAccount
        if self.instance.company_id == 2:
            self.fields['st_by_ncm'] = ncm_field('ICMS-ST')
            self.fields['difal_by_ncm'] = ncm_field('DIFAL')
        self.fields['account'].queryset=FinancialAccount.objects.filter(company_id=self.instance.company_id,active=True)
        self.fields['supplier'].queryset=Supplier.objects.filter(active=True)
        self.fields['location'].queryset=StockLocation.objects.filter(active=True)
        self.fields['date'].initial=timezone.localdate
        if self.instance.pk:
            self.initial['key']=self.instance.key;self.initial['revision']=self.instance.revision
        else:
            self.initial['date'] = timezone.localdate()
            company=Company.objects.filter(pk=self.instance.company_id).first()
            if company and company.default_stock_location_id and company.default_stock_location.active:self.initial['location']=company.default_stock_location_id
        for field in ['discount','freight','other_costs','external_freight','acquisition_kind']:self.fields[field].required=False
        self.fields['freight'].label='Frete incluído na nota (R$)'
        self.fields['external_freight'].help_text='Rateado nos produtos de estoque. Não altera as parcelas nem registra pagamento à transportadora.'
        self.fields['discount'].help_text='Desconto geral adicional. Não repita os descontos informados por item.'
    def clean(self):
        data=super().clean()
        data['acquisition_kind']=data.get('acquisition_kind') or 'NORMAL'
        for field in ['discount','freight','external_freight','other_costs']:
            if data.get(field) is None and field not in self.errors:data[field]=Decimal('0')
        return data

class ExpenseCompetenceField(forms.DateField):
    def __init__(self):
        super().__init__(label='Competência da despesa', required=False,
            widget=forms.DateInput(attrs={'type':'date'}, format='%Y-%m-%d'),
            help_text='Em branco, vale a data da compra.')


class ItemForm(forms.Form):
    def __init__(self, *args, company_id=1, **kwargs):
        super().__init__(*args, **kwargs)
        if company_id == 2:
            self.fields['category'] = NonstockCategoryField(company_id=2)
            self.fields['category'].queryset = self.fields['category'].queryset.filter(
                nature__in=['OPERATING','FINANCIAL','UNCLASSIFIED'])
            self.fields['unit_cost'] = forms.DecimalField(
                label='Preço unitário (R$)', max_digits=28, decimal_places=10, min_value=0,
                widget=forms.NumberInput(attrs={'step':'0.0000000001'}))


    mode=forms.ChoiceField(label='Destino do item',choices=[('STOCK','Movimentar estoque'),('NONSTOCK','Somente financeiro — sem estoque')],initial='STOCK',required=False)
    name=forms.CharField(label='Descrição sem estoque',max_length=240,required=False)
    expense_date = ExpenseCompetenceField()
    category=NonstockCategoryField()
    product=forms.ModelChoiceField(required=False,queryset=Product.objects.filter(active=True,kind='SIMPLE'),widget=forms.HiddenInput(attrs={'data-product-lookup':'true'}),label='Produto')
    quantity=forms.DecimalField(label='Quantidade',max_digits=18,decimal_places=4,min_value=Decimal('0.0001'),initial=1)
    unit_cost=forms.DecimalField(label='Preço unitário (R$)',max_digits=24,decimal_places=6,min_value=0)
    discount=forms.DecimalField(label='Desconto total deste item (R$)',max_digits=18,decimal_places=2,min_value=0,initial=Decimal('0.00'),required=False)
    original_line=forms.IntegerField(required=False, widget=forms.HiddenInput)
    ncm=forms.CharField(label='NCM (8 dígitos)',max_length=8,required=False)
    ipi=forms.DecimalField(label='IPI deste item, incluído na NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0.00'))
    st=forms.DecimalField(label='ICMS-ST de entrada, fora da NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0.00'))
    difal=forms.DecimalField(label='DIFAL de entrada, fora da NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0.00'))

    invoice_other_tax=forms.DecimalField(label='II / IPI devolvido na NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0'))
    invoice_st=forms.DecimalField(label='ST/FCP-ST incluído na NF (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0'))
    credit_evidence = PurchaseItem._meta.get_field('credit_evidence').formfield()
    recoverable_tax=forms.DecimalField(label='Crédito tributário recuperável da linha (R$)',max_digits=18,decimal_places=2,min_value=0,required=False,initial=Decimal('0'),help_text='Conferir com a contabilidade. Excluído do custo, sem reduzir a obrigação fiscal/fornecedor.')

    def clean(self):
        data=super().clean();data['mode']=data.get('mode') or 'STOCK'
        for field in ('discount','ipi','st','difal','invoice_st','invoice_other_tax','recoverable_tax'):
            data[field]=data.get(field) or Decimal('0')
        if data['mode']=='STOCK':
            if not data.get('product'):self.add_error('product','Selecione um produto.')
            data['category']=None
        elif not data.get('name') and not data.get('product'):self.add_error('name','Informe a descrição.')
        return data

Items=forms.formset_factory(ItemForm,extra=1,can_delete=True,max_num=100,validate_max=True)

class InstallmentForm(forms.Form):
    due_date=forms.DateField(label='Vencimento',widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))
    amount=forms.DecimalField(label='Valor da parcela (R$)',max_digits=18,decimal_places=2,min_value=Decimal('0.01'))
    notes=forms.CharField(label='Observação da parcela',max_length=500,required=False)

Installments=forms.formset_factory(InstallmentForm,extra=0,can_delete=True,max_num=120,validate_max=True)

class ReceiveForm(forms.Form):
    date=forms.DateField(label='Data do recebimento',initial=timezone.localdate,widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))
    revision=forms.IntegerField(widget=forms.HiddenInput)

class CancelForm(forms.Form):
    reason=forms.CharField(label='Motivo do cancelamento',max_length=500)

class FilterForm(forms.Form):
    q=forms.CharField(label='Documento, SKU ou produto',required=False)
    supplier=forms.ModelChoiceField(label='Fornecedor',queryset=Supplier.objects.all(),required=False)
    location=forms.ModelChoiceField(label='Estoque',queryset=StockLocation.objects.all(),required=False)
    status=forms.ChoiceField(label='Situação da compra',choices=[('','Todas'),*Purchase._meta.get_field('status').choices],required=False)
    start=forms.DateField(label='Compra de',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    end=forms.DateField(label='Compra até',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    due_start=forms.DateField(label='Vencimento de',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    due_end=forms.DateField(label='Vencimento até',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    pending=forms.ChoiceField(label='Parcelas',required=False,choices=[('','Todas'),('pending','Pendentes'),('overdue','Vencidas'),('paid','Pagas')])
    period=forms.ChoiceField(label='Período da compra',required=False,choices=[('','Personalizado'),('today','Hoje'),('yesterday','Ontem'),('week','Semana'),('month','Mês'),('previous_month','Mês anterior'),('year','Ano')])
    sort=forms.ChoiceField(label='Ordenação',required=False,choices=[('-date','Mais recentes'),('date','Mais antigas'),('document','Documento')])

class TaxObligationForm(forms.Form):
    kind=forms.ChoiceField(label='Tributo externo',choices=[('ST','ICMS-ST'),('DIFAL','DIFAL')])
    counterparty=forms.CharField(label='Credor fiscal / favorecido',max_length=240)
    due_date=forms.DateField(label='Vencimento',widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))

    def __init__(self,*args,company_id,**kwargs):
        super().__init__(*args,**kwargs)
        from apps.finance.models import FinancialAccount
        self.fields['account']=forms.ModelChoiceField(label='Conta prevista',queryset=FinancialAccount.objects.filter(company_id=company_id,active=True),required=False)
