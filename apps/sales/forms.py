import uuid
from decimal import Decimal
from django import forms
from django.utils import timezone
from apps.products.models import Product
from apps.core.models import Company
from apps.inventory.models import StockLocation
from .models import Sale, SalesChannel, TaxRule
from .services import EDIT_FIELDS, FINANCIAL_FIELDS

class CorrectionForm(forms.ModelForm):
    tax_mode=forms.ChoiceField(label='Correção do imposto',required=False,initial='keep',choices=[('keep','Manter tratamento atual'),('rate','Informar nova alíquota para esta venda'),('amount','Informar valor do imposto para esta venda')])
    tax_rate=forms.DecimalField(label='Nova alíquota (%)',max_digits=7,decimal_places=4,min_value=0,max_value=100,required=False)
    corrected_tax_amount=forms.DecimalField(label='Novo imposto (R$)',max_digits=18,decimal_places=2,min_value=0,required=False)
    key=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    revision=forms.IntegerField(widget=forms.HiddenInput)
    reason=forms.CharField(label='Motivo da correção',max_length=500,widget=forms.Textarea(attrs={'rows':2}))
    class Meta:
        model=Sale
        fields=['channel','location','products_amount','discount','shipping_received','shipping_paid','fees','difal','commission','other_costs']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.db.models import Q
        self.fields['channel'].queryset = SalesChannel.objects.filter(company_id=self.instance.company_id).filter(Q(active=True)|Q(pk=self.instance.channel_id))
        self.fields['location'].queryset = StockLocation.objects.filter(Q(active=True)|Q(pk=self.instance.location_id))
        self.fields['channel'].required = self.fields['location'].required = True
        self.fields['location'].label = 'Estoque da venda'
        self.fields['location'].help_text = 'A troca devolve a saída ao depósito anterior e registra a saída no novo, preservando o CMV histórico.'
        if self.instance.company_id == 2:
            commission = self.fields['commission']
            if hasattr(self.instance, 'agro_plan'):
                commission.widget.attrs['readonly'] = True
                commission.help_text = ('Valor fixo da venda, preservado nas revisões.' if
                    self.instance.agro_plan.contract.fixed_total is not None else
                    'A comissão acompanha a regra vigente do plano, inclusive na troca de canal.')
            else:
                commission.help_text = 'Sem parceiro vinculado, este valor registra somente custo. Não gera pagamento.'
        self.initial['tax_rate']=self.instance.tax_snapshot.get('rate')
        self.initial['corrected_tax_amount']=self.instance.tax_amount
        self.order_fields([*self.Meta.fields,'tax_mode','tax_rate','corrected_tax_amount','reason','key','revision'])

    def clean(self):
        data=super().clean();data['tax_mode']=data.get('tax_mode') or 'keep'
        field={'rate':'tax_rate','amount':'corrected_tax_amount'}.get(data['tax_mode'])
        if field and data.get(field) is None and field not in self.errors:self.add_error(field,'Informe o valor para a opção escolhida.')
        return data


class RecoveryForm(forms.Form):
    key=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    revision=forms.IntegerField(widget=forms.HiddenInput)
    fees=forms.DecimalField(label='Taxas corrigidas (R$)',max_digits=18,decimal_places=2,min_value=0)
    reason=forms.CharField(label='Motivo da recuperação',max_length=500,widget=forms.Textarea(attrs={'rows':2}))

class SaleForm(forms.ModelForm):
    fixed_profit = forms.BooleanField(required=False, label='Fixar comissão desta venda em reais')
    key=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    revision=forms.IntegerField(widget=forms.HiddenInput,initial=0)
    revenue_target=forms.DecimalField(label='Receita líquida operacional ajustada (R$)', required=False, max_digits=18, decimal_places=2, min_value=0,
        help_text='Master: valor antes de CMV, impostos e custos variáveis. Não é o saldo recebido do marketplace. Regra tributária sobre receita inclui este ajuste na base.')
    class Meta:
        model=Sale
        fields=EDIT_FIELDS
        widgets={'date':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'),'notes':forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,actor=None,company_id=1,**kwargs):
        self.actor=actor
        super().__init__(*args,**kwargs)
        if not self.instance.pk:
            self.instance.company_id = company_id
        from apps.commissions.models import Payee
        self.fields['commission_payee'].queryset=Payee.objects.filter(active=True,company_id=self.instance.company_id)
        self.fields['commission_payee'].empty_label='Usar comissionado do canal'
        self.fields['commission_payee'].help_text='Em branco, usa o vínculo do canal. Sem vínculo, não cria controle de comissão.'
        self.fields['commission_manual_total'].help_text='Vazio: percentual do comissionado ou padrão global. Preenchido, inclusive zero: substitui o cálculo percentual. Sem comissionado, registra apenas o custo na venda.'
        self.fields['commission'].widget=forms.HiddenInput()
        if self.instance.pk and self.instance.commission_manual_total is None and self.instance.commission:
            self.initial['commission_manual_total']=self.instance.commission
        self.initial['fixed_profit'] = self.initial.get('commission_manual_total') is not None
        self.fields['revenue_adjustment'].widget=forms.HiddenInput()
        self.fields['revenue_adjustment'].disabled=True
        self.master_fields=[]
        if actor and actor.is_superuser:
            for name in EDIT_FIELDS:self.fields[name].required=False
            self.master_fields=[self['revenue_target'],self['revenue_adjustment_reason']]
            if self.instance.pk and self.instance.revenue_adjustment:self.initial['revenue_target']=self.instance.revenue
        else:
            self.fields.pop('revenue_target')
            self.fields['revenue_adjustment_reason'].widget=forms.HiddenInput()
            self.fields['revenue_adjustment_reason'].disabled=True
            self.fields['channel'].required=True
            self.fields['location'].required=True
        self.fields['date'].initial=timezone.localdate
        self.fields['channel'].queryset=SalesChannel.objects.filter(company_id=self.instance.company_id,active=True)
        self.fields['location'].queryset=StockLocation.objects.filter(active=True)
        self.fields['tax_rule'].queryset=TaxRule.objects.filter(company_id=self.instance.company_id,active=True)
        for name in ['channel']:
            if self.fields[name].queryset.count()==1:self.fields[name].initial=self.fields[name].queryset.first()
        if not self.instance.pk and 'tax_rule' not in self.initial:
            from .taxes import suggested_rule
            self.initial['tax_rule']=suggested_rule(self.initial.get('date') or timezone.localdate(), company_id=self.instance.company_id)
        company=Company.objects.select_related('default_stock_location').filter(pk=self.instance.company_id).first()
        if not self.instance.pk and company and company.default_stock_location and company.default_stock_location.active:
            self.initial['location']=company.default_stock_location_id
        elif not self.instance.pk and company and not company.default_stock_location_id and self.fields['location'].queryset.count()==1:
            self.initial['location']=self.fields['location'].queryset.first().pk
        self.fields['location'].label='Estoque da venda'
        self.basic_fields=[self[name] for name in ['date','invoice_number','invoice_series','customer_name','channel','commission_payee','commission_manual_total','location','products_amount','tax_rule']]
        if self.instance.company_id == 2:
            from apps.commissions.agro_registry import choice_for
            from apps.commissions.agro_forms import add_choice_fields
            add_choice_fields(self)
            choice = choice_for(self.instance)
            if choice:
                self.initial.update(agro_partner=choice.partner_id, agro_fixed=choice.fixed_total,
                                    agro_fix=choice.fixed_total is not None)
            self.basic_fields = [field for field in self.basic_fields if not field.name.startswith('commission')]
            self.basic_fields.extend(self[name] for name in ('agro_partner','agro_fix','agro_fixed'))
            for name in ('commission_payee', 'commission_manual_total', 'commission'):
                self.fields[name].disabled = True
        self.optional_fields=[self[name] for name in [*FINANCIAL_FIELDS[1:],'tax_override','tax_reason','notes'] if name!='commission']
        for name in FINANCIAL_FIELDS[1:]:self.fields[name].required=False
        if self.instance.pk:
            self.fields['key'].initial=self.instance.key
            self.fields['revision'].initial=self.instance.revision

    def commission_options(self):
        from apps.commissions.models import CommissionSettings
        default = CommissionSettings.objects.filter(pk=1).first()
        show_rate = self.actor and self.actor.has_perm('core.manage_commissions')
        partners = {}
        for person in self.fields['commission_payee'].queryset.filter(kind='PARTNER_PROFIT'):
            rate = person.default_rate if person.default_rate is not None else default.default_rate if default else None
            source = 'do parceiro' if person.default_rate is not None else 'global'
            label = f'{person.name} · percentual {source} sobre o lucro'
            if show_rate and rate is not None:
                label += ' (' + format(rate, 'f').rstrip('0').rstrip('.').replace('.', ',') + '%)'
            if not rate:
                label += ' · confira o percentual ausente ou zero com o administrador'
            partners[person.pk] = label
        return {'partners': partners, 'channels': dict(self.fields['channel'].queryset.values_list('pk', 'commission_payee_id'))}

    def clean(self):
        data=super().clean()
        if self.instance.company_id == 2:
            from apps.commissions.agro_forms import check_choice
            check_choice(self, data)
        channel = data.get('channel')
        person = data.get('commission_payee') or (channel.commission_payee if channel else None)
        if person and person.kind == 'PARTNER_PROFIT':
            manual = data.get('commission_manual_total')
            if manual is not None and not data.get('fixed_profit'):
                self.add_error('commission_manual_total', 'Para usar valor fixo, marque a opção de fixar comissão. Para cálculo automático, deixe o valor vazio.')
            elif data.get('fixed_profit') and manual is None:
                self.add_error('commission_manual_total', 'Informe o valor fixo ou desmarque a opção para calcular sobre o lucro.')
            elif manual is None:
                data['commission'] = Decimal('0')
        if data.get('invoice_number'):
            existing=Sale.objects.filter(company_id=self.instance.company_id,invoice_number=data['invoice_number'],invoice_series=data.get('invoice_series','')).exclude(pk=self.instance.pk).first()
            if existing:self.add_error('invoice_number',f'Esta NF/série já pertence à venda #{existing.pk} ({existing.get_status_display()}). Abra essa venda e use Corrigir valores ou Recuperar venda cancelada; não é necessário relançar.')
        for name in FINANCIAL_FIELDS[1:]:
            if data.get(name) is None and name not in self.errors:data[name]=Decimal('0')
        if 'commission_manual_total' in self.data:
            data['commission']=data.get('commission_manual_total') or Decimal('0')
        if self.actor and self.actor.is_superuser:
            data['date']=data.get('date') or timezone.localdate()
            if data.get('products_amount') is None and 'products_amount' not in self.errors:data['products_amount']=Decimal('0')
            if data.get('tax_override') is None and not data.get('tax_rule'):data['tax_override']=Decimal('0')
            if data.get('tax_override') is not None and not data.get('tax_reason'):data['tax_reason']='Imposto manual definido pelo master.'
            if data.get('revenue_target') is not None and all(data.get(f) is not None for f in ['products_amount','discount','shipping_received']):
                data['revenue_adjustment']=data['revenue_target']-(data['products_amount']-data['discount']+data['shipping_received'])
                if data['revenue_adjustment'] and not data.get('revenue_adjustment_reason'):data['revenue_adjustment_reason']='Ajuste gerencial definido pelo master.'
        return data

class ItemForm(forms.Form):
    product=forms.ModelChoiceField(label='Produto',queryset=Product.objects.filter(active=True),widget=forms.HiddenInput(attrs={'data-product-lookup':'true'}))
    quantity=forms.DecimalField(label='Quantidade',max_digits=18,decimal_places=4,min_value=Decimal('0.0001'),initial=1)

Items=forms.formset_factory(ItemForm,extra=1,can_delete=True,max_num=100,validate_max=True)

class MasterItemForm(ItemForm):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['product'].required=False
        self.fields['quantity'].required=False
    def clean(self):
        data=super().clean()
        if data.get('product') and data.get('quantity') is None and 'quantity' not in self.errors:data['quantity']=Decimal('1')
        return data

MasterItems=forms.formset_factory(MasterItemForm,extra=1,can_delete=True,max_num=100,validate_max=True)

class CancelForm(forms.Form):
    reason=forms.CharField(label='Motivo do cancelamento',max_length=500)

class ChannelForm(forms.ModelForm):
    class Meta:
        model=SalesChannel
        fields=['name','active','commission_payee']

class AgroChannelForm(ChannelForm):
    class Meta(ChannelForm.Meta):
        fields = ['name', 'active']


class TaxForm(forms.ModelForm):
    class Meta:
        model=TaxRule
        fields=['name','rate','starts_on','ends_on','base','active']
        widgets={field:forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d') for field in ['starts_on','ends_on']}

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if self.instance.pk:
            for field in ['rate','starts_on','base']:self.fields[field].disabled=True

class TaxChangeForm(forms.Form):
    rate=forms.DecimalField(label='Nova alíquota (%)',max_digits=7,decimal_places=4,min_value=0,max_value=100)
    effective_from=forms.DateField(label='Usar a partir de',initial=timezone.localdate,widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))
    base=forms.ChoiceField(label='Base de cálculo',choices=TaxRule._meta.get_field('base').choices)
    reason=forms.CharField(label='Motivo da alteração',max_length=500)
    revision=forms.IntegerField(widget=forms.HiddenInput,initial=0)

class ExtraCostForm(forms.Form):
    name=forms.CharField(label='Taxa / descrição',max_length=120)
    amount=forms.DecimalField(label='Valor (R$)',max_digits=18,decimal_places=2,min_value=0)

ExtraCosts=forms.formset_factory(ExtraCostForm,extra=0,can_delete=True,max_num=100,validate_max=True)

class MasterExtraCostForm(ExtraCostForm):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():field.required=False
    def clean(self):
        data=super().clean()
        if data.get('name') or data.get('amount') is not None:
            data['name']=data.get('name') or 'Taxa extra definida pelo master'
            if data.get('amount') is None and 'amount' not in self.errors:data['amount']=Decimal('0')
        return data

MasterExtraCosts=forms.formset_factory(MasterExtraCostForm,extra=0,can_delete=True,max_num=100,validate_max=True)

class FilterForm(forms.Form):
    q=forms.CharField(label='NF ou produto',required=False)
    start=forms.DateField(label='De',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    end=forms.DateField(label='Até',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    channel=forms.ModelChoiceField(label='Canal',queryset=SalesChannel.objects.filter(company_id=1),required=False)
    location=forms.ModelChoiceField(label='Estoque',queryset=StockLocation.objects.all(),required=False)
    status=forms.ChoiceField(label='Status',choices=[('','Todos'),*Sale._meta.get_field('status').choices],required=False)
    period=forms.ChoiceField(label='Período',required=False,choices=[('','Personalizado'),('today','Hoje'),('yesterday','Ontem'),('week','Semana'),('month','Mês'),('previous_month','Mês anterior'),('year','Ano')])
    sort=forms.ChoiceField(label='Ordenação',required=False,choices=[('-date','Mais recentes'),('date','Mais antigas'),('invoice_number','NF')])


class CostCorrectionForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    revision = forms.IntegerField(widget=forms.HiddenInput)
    reason = forms.CharField(label='Motivo da correção do CMV', max_length=500,
                             widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, sale, **kwargs):
        super().__init__(*args, **kwargs)
        from .cost_corrections import cost_rows
        self.rows = cost_rows(sale)
        for row in self.rows:
            name = 'cost_' + str(row['id'])
            self.fields[name] = forms.DecimalField(
                label=f"{row['sku']} · {row['name']} — custo por unidade (R$)",
                max_digits=18, decimal_places=6, min_value=0, localize=True,
                initial=Decimal(row['unit_cost']))

    def costs(self):
        return {row['id']: self.cleaned_data['cost_' + str(row['id'])] for row in self.rows}


class CommissionTermForm(forms.Form):
    due_date=forms.DateField(label='Vencimento',widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))
    amount=forms.DecimalField(label='Valor da parcela da venda (R$)',min_value=Decimal('0.01'),max_digits=18,decimal_places=2,localize=True)

CommissionTerms=forms.formset_factory(CommissionTermForm,extra=0,can_delete=True,max_num=60,validate_max=True)


class AgroRegisterFilter(FilterForm):
    q = forms.CharField(label='NF, cliente, SKU ou produto',required=False,max_length=120)
    channel = forms.ModelChoiceField(label='Canal',queryset=SalesChannel.objects.filter(company_id=2),required=False)
    source = forms.ChoiceField(label='Origem',choices=[('','Todas'),('manual','Manual'),('bling','Bling')],required=False)

    def clean(self):
        data = super().clean()
        if not data.get('period') and data.get('start') and data.get('end') and data['start'] > data['end']:
            raise forms.ValidationError('Confira a ordem das datas.')
        return data
