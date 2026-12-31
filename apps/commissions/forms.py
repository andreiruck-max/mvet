import calendar
from datetime import timedelta
from uuid import uuid4
from decimal import Decimal
from django import forms
from django.utils import timezone
from apps.sales.models import Sale
from apps.crm.forms import DateInput
from .partner_statement import REPORT_TYPES
from .statements import MODES
from .models import Payee
from .positions import FILTERS

class ActionForm(forms.Form):
    key=forms.UUIDField(initial=uuid4,widget=forms.HiddenInput)
    reason=forms.CharField(label='Motivo / observação',max_length=500,widget=forms.Textarea(attrs={'rows':2}))

class PlanForm(ActionForm):
    sale=forms.ModelChoiceField(label='Venda confirmada',queryset=Sale.objects.none())
    payee=forms.ModelChoiceField(label='Comissionado',queryset=Payee.objects.filter(active=True))
    customer=forms.CharField(label='Cliente (somente identificação)',max_length=240,required=False)
    rate=forms.DecimalField(label='Percentual manual (%) — vazio usa o padrão',min_value=0,max_value=100,max_digits=7,decimal_places=4,required=False)
    override_total=forms.DecimalField(label='Valor manual da comissão (R$) — opcional',min_value=0,max_digits=18,decimal_places=2,required=False,localize=True,
        help_text='Preenchido, substitui o cálculo percentual. Vazio usa o percentual manual ou o padrão do comissionado/global. Zero define comissão de R$ 0,00.')
    count=forms.IntegerField(label='Quantidade de parcelas iguais',min_value=1,max_value=60,initial=1)
    first_date=forms.DateField(label='Primeiro vencimento',initial=timezone.localdate,widget=DateInput())
    days=forms.IntegerField(label='Intervalo entre parcelas (dias)',min_value=1,max_value=365,initial=30)
    schedule=forms.CharField(label='Parcelas com valores diferentes (opcional)',required=False,max_length=5000,
        help_text='Uma por linha: DD/MM/AAAA;valor. Ex.: 10/11/2026;475,00. Se preenchido, substitui as parcelas iguais.',widget=forms.Textarea(attrs={'rows':3}))
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['sale'].queryset=Sale.objects.filter(company_id=1,status='CONFIRMED',commission_plan__isnull=True).order_by('-date','-pk')
        self.fields['sale'].label_from_instance=lambda s:f'{s.reference} / {s.invoice_series or "—"} · {s.date:%d/%m/%Y} · R$ {s.products_amount-s.discount+s.shipping_received:.2f}'
    def clean(self):
        from datetime import datetime,timedelta
        from decimal import Decimal,InvalidOperation
        from .services import rounded
        d=super().clean();rows=[]
        if d.get('schedule'):
            try:
                for line in d['schedule'].splitlines():
                    if not line.strip():continue
                    date,amount=line.split(';')
                    value=amount.strip()
                    if ',' in value:value=value.replace('.','').replace(',','.')
                    rows.append((datetime.strptime(date.strip(),'%d/%m/%Y').date(),Decimal(value)))
            except (ValueError,InvalidOperation):raise forms.ValidationError('Parcelas: use uma linha por data e valor, como 10/11/2026;475,00.')
        elif all(d.get(x) is not None for x in ('sale','count','first_date','days')):
            sale=d['sale'];face=sale.products_amount-sale.discount+sale.shipping_received;allocated=Decimal(0)
            for n in range(d['count']):
                target=rounded(face*Decimal(n+1)/d['count'])
                rows.append((d['first_date']+timedelta(days=n*d['days']),target-allocated));allocated=target
        d['installments']=rows
        return d

class ReceiptForm(ActionForm):
    amount=forms.DecimalField(label='Valor recebido (R$)',min_value=Decimal('.01'),max_digits=18,decimal_places=2)
    date=forms.DateField(label='Data efetiva do recebimento',initial=timezone.localdate,widget=DateInput())

class ReverseForm(ActionForm):
    date=forms.DateField(label='Data efetiva do estorno',initial=timezone.localdate,widget=DateInput())

class ScheduleActionForm(ActionForm):
    reason=forms.CharField(label='Observação (opcional)',max_length=500,required=False,widget=forms.Textarea(attrs={'rows':2}))
    revision=forms.IntegerField(widget=forms.HiddenInput)

class ScheduleRow(forms.Form):
    installment_id=forms.IntegerField(widget=forms.HiddenInput)
    due_date=forms.DateField(label='Vencimento',widget=DateInput())
    amount=forms.DecimalField(label='Valor da parcela (R$)',min_value=Decimal('.01'),max_digits=18,decimal_places=2)

ScheduleRows=forms.formset_factory(ScheduleRow,extra=0,max_num=60,validate_max=True,min_num=1,validate_min=True)

class AdjustForm(ActionForm):
    revision=forms.IntegerField(widget=forms.HiddenInput)
    rate=forms.DecimalField(label='Percentual (%)',min_value=0,max_value=100,max_digits=7,decimal_places=4)
    override_total=forms.DecimalField(label='Comissão total manual (R$) — opcional',min_value=0,max_digits=18,decimal_places=2,required=False,
        help_text='Vazio calcula pela base × percentual. Um valor preenchido substitui esse cálculo e fica identificado no histórico.')

class PaymentForm(ActionForm):
    payee=forms.ModelChoiceField(label='Comissionado',queryset=Payee.objects.all())
    amount=forms.DecimalField(label='Valor pago (R$)',min_value=Decimal('.01'),max_digits=18,decimal_places=2)
    date=forms.DateField(label='Data efetiva do pagamento',initial=timezone.localdate,widget=DateInput())
    period=forms.DateField(label='Mês de apuração (qualquer dia do mês)',initial=timezone.localdate,widget=DateInput())
    method=forms.CharField(label='Forma de pagamento',max_length=100,initial='PIX')

class PayeeForm(forms.ModelForm):
    class Meta:
        model=Payee
        fields=['name','kind','user','default_rate','active']
        labels={'default_rate':'Percentual padrão (%) — vazio usa o global'}

class DefaultForm(forms.Form):
    rate=forms.DecimalField(label='Percentual padrão global (%)',min_value=0,max_value=100,max_digits=7,decimal_places=4)
    reason=forms.CharField(label='Motivo',max_length=500)

class FilterForm(forms.Form):
    period=forms.ChoiceField(label='Período das vendas',required=False,choices=[('', 'Personalizado / todas as datas'),('today','Hoje'),('yesterday','Ontem'),('last7','Últimos 7 dias'),('week','Esta semana'),('previous_week','Semana passada'),('month','Este mês'),('previous_month','Mês passado'),('year','Este ano')])
    payee=forms.ModelChoiceField(label='Comissionado',queryset=Payee.objects.all(),required=False)
    q=forms.CharField(label='Cliente / NF / venda',required=False)
    start=forms.DateField(label='Venda de',widget=DateInput(),required=False)
    end=forms.DateField(label='Venda até',widget=DateInput(),required=False)
    received_start=forms.DateField(label='Recebimento de',widget=DateInput(),required=False)
    received_end=forms.DateField(label='Recebimento até',widget=DateInput(),required=False)
    state=forms.ChoiceField(label='Comissão',required=False,choices=[('','Todas'),('FORECAST','Prevista'),('PARTIAL','Parcialmente liberada'),('RELEASED','Totalmente liberada'),('PART_PAID','Parcialmente paga'),('PAID','Totalmente paga'),('CANCELLED','Cancelada'),('NEGATIVE','A compensar')])
    receipt=forms.ChoiceField(label='Recebimento da venda',required=False,choices=[('','Todos'),('OPEN','Não recebida'),('PARTIAL','Parcial'),('FULL','Integral')])
    payment=forms.ChoiceField(label='Pagamento',required=False,choices=[('','Todos'),('PENDING','Pendente'),('PAID','Pago'),('UNPAID','Sem pagamento')])
    def can_choose_payee(self,actor):
        return actor.has_perm('core.manage_commissions')

    def __init__(self,*args,actor,**kwargs):
        super().__init__(*args,**kwargs)
        if not self.can_choose_payee(actor):self.fields.pop('payee')
        if self.is_bound:
            today=timezone.localdate()
            week=today-timedelta(days=today.weekday())
            previous_month=today.replace(day=1)-timedelta(days=1)
            ranges={
                'today':(today,today), 'yesterday':(today-timedelta(days=1),today-timedelta(days=1)),
                'last7':(today-timedelta(days=6),today), 'week':(week,week+timedelta(days=6)),
                'previous_week':(week-timedelta(days=7),week-timedelta(days=1)),
                'month':(today.replace(day=1),today.replace(day=calendar.monthrange(today.year,today.month)[1])),
                'previous_month':(previous_month.replace(day=1),previous_month),
                'year':(today.replace(month=1,day=1),today.replace(month=12,day=31)),
            }
            dates=ranges.get(self.data.get('period'))
            if dates:
                self.data=self.data.copy()
                self.data['start'],self.data['end']=[date.isoformat() for date in dates]
    def clean(self):
        d=super().clean()
        for a,b in [('start','end'),('received_start','received_end')]:
            if d.get(a) and d.get(b) and d[a]>d[b]:raise forms.ValidationError('Intervalo de datas inválido.')
        return d

class MonthForm(forms.Form):
    status = forms.ChoiceField(label='Situação da comissão', choices=FILTERS, required=False)

    def clean_status(self):
        return self.cleaned_data['status'] or 'pending'

    month=forms.DateField(label='Mês de apuração',input_formats=['%Y-%m'],widget=forms.DateInput(format='%Y-%m',attrs={'type':'month'}))
    payee=forms.ModelChoiceField(label='Comissionado',queryset=Payee.objects.filter(company_id=1),required=False)
    report_type = forms.ChoiceField(label='Conteúdo da exportação do parceiro', choices=tuple(MODES.items()), required=False)
    products = forms.BooleanField(label='Incluir produtos vendidos', required=False)
    parts = forms.BooleanField(label='Incluir detalhamento das parcelas', required=False)
    history = forms.BooleanField(label='Incluir histórico individual dos ajustes', required=False)

    def __init__(self,*args,actor,**kwargs):
        super().__init__(*args,**kwargs)
        if self.data.get('report_type') in dict(REPORT_TYPES) and self.data.get('report_type'):
            self.fields['report_type'].choices = REPORT_TYPES
        if 'parts' not in self.data:
            self.data = {**self.data, 'parts': True}
        if 'export' not in self.data and not self.data.get('report_type'):
            self.data = {**self.data, 'report_type': 'payment'}
        if not actor.has_perm('core.manage_commissions'):self.fields.pop('payee')


class TitleLinkForm(forms.Form):
    title = forms.ChoiceField(label='Título a pagar · saldo pendente')
    reason = forms.CharField(label='Motivo do vínculo', max_length=500)
    confirmed = forms.BooleanField(label='Conferi o favorecido e as baixas anteriores no livro de comissões.')

    def __init__(self, *args, **kwargs):
        from .obligations import candidates
        super().__init__(*args, **kwargs)
        self.fields['title'].choices = [('', 'Selecione o título consolidado')] + [
            (f'{t.pk}:{t.revision}', f'#{t.pk} · {t.counterparty} · {t.description} · {t.due_date:%d/%m/%Y} · R$ {t.remaining:.2f}')
            for t in candidates()]
