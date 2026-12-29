"""Compare external sales by issuing company. Never allocate corporate costs to a channel."""
from calendar import monthrange
from collections import defaultdict
from datetime import date

from django import forms
from django.db.models import Count, F, Sum
from django.db.models.functions import TruncMonth

from apps.core.models import Company
from apps.sales.models import Sale, SalesChannel
from .company_dre import StatementForm, project
from .evolution import month_start, variation
from .selectors import ZERO


def prior_year(day):
    return date(day.year-1, day.month, min(day.day, monthrange(day.year-1, day.month)[1]))


class ChannelChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return ('Mercadovet' if obj.company_id == 1 else 'MVet Agro') + ' · ' + obj.name


class GroupForm(StatementForm):
    compare_start = forms.DateField(label='Comparar de', required=False, widget=forms.DateInput(
        format='%Y-%m-%d',attrs={'type':'date'}))
    compare_end = forms.DateField(label='Comparar até', required=False, widget=forms.DateInput(
        format='%Y-%m-%d',attrs={'type':'date'}))
    sales_channel = ChannelChoice(label='Canal da análise comercial', required=False,
        queryset=SalesChannel.objects.filter(company_id__in=(1,2)).order_by('company_id','name'),
        empty_label='Todos os canais')

    def clean(self):
        values = super().clean()
        a,b = values.get('compare_start'), values.get('compare_end')
        if values['start'].year < 2:
            raise forms.ValidationError('Período fora do histórico.')
        if not a and not b:
            a,b = prior_year(values['start']), prior_year(values['end'])
        if not a or not b or not 0 <= (b-a).days <= 365:
            raise forms.ValidationError('Informe as duas datas da comparação em ordem, até 366 dias.')
        values.update(compare_start=a,compare_end=b)
        return values


def period_sales(start, end, channel):
    sales = Sale.objects.filter(company_id__in=(1,2),date__range=(start,end),status='CONFIRMED')
    if channel:
        sales = sales.filter(company_id=channel.company_id,channel=channel)
    rows = sales.order_by().annotate(month=TruncMonth('date')).values(
        'company_id','channel_id','channel__name','month').annotate(
            count=Count('id'), amount=Sum(F('products_amount')-F('discount')+
                                         F('shipping_received')+F('revenue_adjustment')))
    months = {}
    day = start.replace(day=1)
    while day <= end:
        months[day] = {1:ZERO,2:ZERO}
        if day.year == end.year and day.month == end.month:
            break
        day = month_start(day,1)
    channels = defaultdict(lambda: [0,ZERO])
    for row in rows:
        owner = row['company_id']
        months[row['month']][owner] += row['amount']
        cell = channels[owner,row['channel_id'],row['channel__name'] or 'Sem canal']
        cell[0] += row['count']
        cell[1] += row['amount']
    return months, channels


def comparison(data, scope, current):
    start,end = data['compare_start'],data['compare_end']
    selected = data.get('sales_channel')
    previous = None
    cutover = min(Company.objects.filter(pk__in=scope.company_ids).values_list('cutover_date',flat=True))
    if start >= cutover:
        prior = project(dict(start=start,end=end),scope)
        if prior['consolidated']:
            previous = {label:amounts[-1] for label,amounts,_ in prior['display']}
            previous['Margem de contribuição (%)'] = (previous['Margem de contribuição']*100 /
                previous['Receita operacional'] if previous['Receita operacional'] else None)
    for item in current['rows']:
        item['prior'] = previous.get(item['label']) if previous is not None else None
        item['change'] = (item['total']-item['prior'] if item['total'] is not None
                          and item['prior'] is not None else None)
    result = dict(compare_start=start,compare_end=end,comparable=previous is not None,
                  selected_channel=('Mercadovet' if selected.company_id == 1 else 'MVet Agro') + ' · ' + selected.name if selected else None, channels=[], months=[])
    if not current['consolidated']:
        return result
    months, now = period_sales(data['start'],data['end'],selected)
    old = period_sales(start,end,selected)[1] if previous is not None else {}
    for key in sorted(now.keys() | old.keys(),key=lambda k:(k[0],k[2],k[1] or 0)):
        count,amount = now.get(key,(0,ZERO))
        prior_amount = old.get(key,(0,ZERO))[1] if previous is not None else None
        result['channels'].append(dict(company_id=key[0],channel_id=key[1],name=key[2],
            count=count,revenue=amount,ticket=amount/count if count else None,previous=prior_amount,
            growth=variation(amount,prior_amount) if prior_amount is not None else None))
    for day, amounts in months.items():
        result['months'].append(dict(month=day,primary=amounts[1],agro=amounts[2],total=sum(amounts.values())))
    result['maximum'] = max((row['total'] for row in result['months']),default=ZERO) or 1
    return result
