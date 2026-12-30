from uuid import uuid4
from decimal import Decimal
from datetime import timedelta
from django import forms
from django.utils import timezone
from .categories import HELP, grouped_choices
from .models import FinancialAccount as Account, FinancialTitle as Title


class DateInput(forms.DateInput):
    input_type='date'
    def __init__(self): super().__init__(format='%Y-%m-%d')


class AccountForm(forms.ModelForm):
    class Meta:
        model=Account
        fields=['name','institution','kind','opening_balance','opening_date','active']
        widgets={'opening_date':DateInput()}


class ClassificationSelect(forms.Select):
    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option['attrs']['data-help'] = HELP.get(option['value'], '')
        return option


def manual_category(*, direct=False, historical=False):
    return forms.ChoiceField(label='Classificação' if direct else 'Classificação gerencial', widget=ClassificationSelect,
        choices=[('', 'Selecione a classificação'), *grouped_choices(include_operating=historical, direct=direct)],
        help_text='Escolha a finalidade do lançamento para ver o impacto na DRE.')


def category_filter():
    return forms.ChoiceField(label='Classificação', required=False,
        choices=[('', 'Todas'), *grouped_choices(include_operating=True)])


class TitleForm(forms.ModelForm):
    category=manual_category()
    key=forms.UUIDField(initial=uuid4,widget=forms.HiddenInput)
    class Meta:
        model=Title
        fields=['direction','description','counterparty','date','due_date','amount','account','category','opening','notes']
        widgets={'date':DateInput(),'due_date':DateInput()}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['account'].queryset=Account.objects.filter(company_id=1,active=True)
        self.initial['category']=''
        self.fields['date'].initial=timezone.localdate
        self.fields['due_date'].initial=timezone.localdate


class ReclassifyForm(forms.Form):
    category = manual_category()
    revision = forms.IntegerField(widget=forms.HiddenInput)
    reason = forms.CharField(label='Motivo da reclassificação', max_length=500)


class ScheduleForm(forms.Form):
    due_date=forms.DateField(label='Novo vencimento',widget=DateInput())
    account=forms.ModelChoiceField(label='Conta prevista',queryset=Account.objects.filter(company_id=1,active=True),required=False)
    notes=forms.CharField(label='Observação',max_length=500,required=False)
    revision=forms.IntegerField(widget=forms.HiddenInput)


class SettlementForm(forms.Form):
    key=forms.UUIDField(initial=uuid4,widget=forms.HiddenInput)
    revision=forms.IntegerField(widget=forms.HiddenInput)
    account=forms.ModelChoiceField(label='Conta efetiva',queryset=Account.objects.filter(company_id=1,active=True))
    date=forms.DateField(label='Data da baixa',widget=DateInput(),initial=timezone.localdate,help_text='Aceita data futura: a baixa aparece no realizado na data informada.')
    principal=forms.DecimalField(label='Principal a baixar (R$)',max_digits=18,decimal_places=2,min_value=Decimal('0.01'))
    interest=forms.DecimalField(label='Juros / acréscimos / multas (R$)',initial=0,max_digits=18,decimal_places=2,min_value=0)
    discount=forms.DecimalField(label='Desconto / abatimento (R$)',initial=0,max_digits=18,decimal_places=2,min_value=0)
    actual=forms.DecimalField(label='Valor efetivamente pago / recebido (R$)',max_digits=18,decimal_places=2,min_value=0)
    notes=forms.CharField(label='Observação / motivo das diferenças',max_length=500,required=False)


class TransferForm(forms.Form):
    key=forms.UUIDField(initial=uuid4,widget=forms.HiddenInput)
    source=forms.ModelChoiceField(label='Conta de origem',queryset=Account.objects.filter(company_id=1,active=True))
    destination=forms.ModelChoiceField(label='Conta de destino',queryset=Account.objects.filter(company_id=1,active=True))
    date=forms.DateField(label='Data',widget=DateInput(),initial=timezone.localdate)
    amount=forms.DecimalField(label='Valor (R$)',max_digits=18,decimal_places=2,min_value=Decimal('0.01'))
    notes=forms.CharField(label='Descrição (opcional)',max_length=500,required=False,help_text='Em branco, será usada Transferência entre contas.')
    planned=forms.BooleanField(label='Apenas prevista (ainda não movimentou dinheiro)',required=False)


class ReverseForm(forms.Form):
    date=forms.DateField(label='Data efetiva',widget=DateInput(),initial=timezone.localdate,help_text='Baixas futuras aparecem no realizado na data informada. Estornar este lançamento também remove sua previsão.')
    reason=forms.CharField(label='Motivo',max_length=500)


class FilterForm(forms.Form):
    q=forms.CharField(label='Descrição / favorecido',required=False)
    direction=forms.ChoiceField(label='Tipo',choices=[('','Todos'),*Title.DIRECTIONS],required=False)
    status=forms.ChoiceField(label='Situação',choices=[('pending','Pendentes'),('overdue','Vencidos'),('paid','Liquidados'),('cancelled','Cancelados'),('all','Todos')],required=False)
    account=forms.ModelChoiceField(label='Conta',queryset=Account.objects.filter(company_id=1),required=False)
    category=category_filter()
    start=forms.DateField(label='Vencimento de',widget=DateInput(),required=False)
    end=forms.DateField(label='Vencimento até',widget=DateInput(),required=False)
    sort=forms.ChoiceField(label='Ordenação',choices=[('due_date','Vencimento crescente'),('-due_date','Vencimento decrescente'),('-amount','Maior valor')],required=False)


class AgroFilterForm(FilterForm):
    source = forms.ChoiceField(label='Origem', required=False, choices=[
        ('', 'Todas'), ('manual', 'Manual'), ('purchase', 'Compra'), ('purchase_tax', 'Tributo de compra'),
        ('expense', 'Despesa'), ('sale', 'Venda'), ('group_invoice', 'Nota interempresa')])

    def clean(self):
        data = super().clean()
        if data.get('start') and data.get('end') and data['start'] > data['end']:
            raise forms.ValidationError('Confira a ordem das datas.')
        return data


class CashForm(forms.Form):
    category=forms.ChoiceField(label='Classificação', required=False, choices=[
        ('','Fluxo por conta'), ('all_classified','Resumo de todas as classificações'),
        *grouped_choices(include_operating=True)])
    mode=forms.ChoiceField(label='Visão', required=False, initial='actual', choices=[('actual','Somente realizado'),('projected','Realizado + previsto')])
    period=forms.ChoiceField(label='Período',required=False,choices=[('','Personalizado'),('next15','Hoje até 15 dias à frente'),('today','Hoje'),('yesterday','Ontem'),('last7','Últimos 7 dias'),('week','Semana'),('month','Mês'),('previous_month','Mês anterior'),('year','Ano')])
    start=forms.DateField(label='De',widget=DateInput(),initial=timezone.localdate,required=False)
    end=forms.DateField(label='Até',widget=DateInput(),initial=lambda:timezone.localdate()+timedelta(days=30),required=False)
    account=forms.ModelChoiceField(label='Conta',queryset=Account.objects.filter(company_id=1,active=True),required=False)
    def clean(self):
        data=super().clean()
        data['mode']=data.get('mode') or 'actual'
        from apps.reporting.forms import PeriodForm
        values={k:data.get(k) for k in ['start','end','period']}
        if values['period']=='next15' or not any(values.values()):
            values.update(period='',start=timezone.localdate(),end=timezone.localdate()+timedelta(days=15))
        period=PeriodForm(values)
        if not period.is_valid():raise forms.ValidationError('Selecione um período válido, de até 366 dias.')
        data.update(start=period.cleaned_data['start'],end=period.cleaned_data['end'])
        return data


class AccountEntryForm(forms.Form):
    counterparty=forms.CharField(label='Favorecido / sócio (opcional)',max_length=240,required=False)
    key=forms.UUIDField(initial=uuid4,widget=forms.HiddenInput)
    direction=forms.ChoiceField(label='Movimento',choices=[('RECEIVE','Crédito — entrada'),('PAY','Débito — saída')])
    date=forms.DateField(label='Data efetiva',widget=DateInput(),initial=timezone.localdate,help_text='Baixas futuras aparecem no realizado na data informada. Estornar este lançamento também remove sua previsão.')
    description=forms.CharField(label='Descrição',max_length=240)
    amount=forms.DecimalField(label='Valor (R$)',max_digits=18,decimal_places=2,min_value=Decimal('.01'),initial=Decimal('0.00'),localize=True)
    category=manual_category(direct=True)
    notes=forms.CharField(label='Observação',max_length=500,required=False)


class TitleEditForm(forms.ModelForm):
    revision=forms.IntegerField(widget=forms.HiddenInput)
    reason=forms.CharField(label='Motivo da alteração',max_length=500)
    class Meta:
        model=Title
        fields=['direction','description','counterparty','date','due_date','amount','account','category','opening','notes']
        widgets={'date':DateInput(),'due_date':DateInput()}
    def __init__(self,*args,**kwargs):
        from django.db.models import Q
        super().__init__(*args,**kwargs)
        self.fields['category']=manual_category(historical=self.instance.category == 'OPERATING')
        self.initial['revision']=self.instance.revision
        self.fields['account'].queryset=Account.objects.filter(Q(active=True)|Q(pk=self.instance.account_id),company_id=1)
        if self.instance.purchase_installment_id or self.instance.sale_id or self.instance.source!='manual' or self.instance.operations.exists():
            self.fields['direction'].disabled=True
            self.fields['opening'].disabled=True
            self.fields['direction'].help_text='Preservado pelo vínculo de origem ou pelo histórico de baixas.'


class DuePaymentForm(forms.Form):
    action = forms.ChoiceField(label='Ação', choices=[('pay', 'Registrar pagamento no vencimento')],
                               initial='pay', widget=forms.HiddenInput)
    account = forms.ModelChoiceField(label='Conta do pagamento', queryset=Account.objects.filter(company_id=1,active=True))
    revision = forms.IntegerField(widget=forms.HiddenInput)

    def __init__(self, *args, scheduled=False, **kwargs):
        super().__init__(*args, **kwargs)
        if scheduled:
            self.fields['action'].widget = forms.Select()
            self.fields['action'].choices = [
                ('pay', 'Registrar pagamento no vencimento'),
                ('cancel', 'Desativar a programação anterior'),
            ]
            self.fields['account'].required = False

    def clean(self):
        data = super().clean()
        if data.get('action') == 'pay' and not data.get('account') and 'account' not in self.errors:
            self.add_error('account', 'Selecione a conta para a baixa.')
        return data
