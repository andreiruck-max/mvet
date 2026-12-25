"""Consulta por emissão, restrita à Agro ativa, com projeção comum às exportações."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Length
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.company_access import has_company_permission
from apps.core.models import Company
from apps.core.services import audit
from apps.inventory.services import domain_lock
from apps.sales.models import Sale, SalesChannel
from apps.sales.tax_access import require_agro_configuration
from .datasets import Dataset, bound
from .files import pdf, xlsx
from .forms import SalesForm
from .selectors import sales_summary


class AgroSalesForm(SalesForm):
    channel = forms.ModelChoiceField(label='Canal', queryset=SalesChannel.objects.filter(company_id=2),
                                     required=False, empty_label='Todos')
    status = forms.ChoiceField(label='Situação', required=False, choices=[
        ('CONFIRMED', 'Confirmadas'), ('CANCELLED', 'Canceladas'), ('all', 'Todas')])
    q = forms.CharField(label='NF, cliente ou SKU', max_length=120, required=False)


def rows_for(data):
    rows = Sale.objects.filter(company_id=2, date__range=(data['start'], data['end']),
                               status__in=('CONFIRMED', 'CANCELLED'))
    if data['status'] != 'all':
        rows = rows.filter(status=data['status'] or 'CONFIRMED')
    if data['channel']:
        rows = rows.filter(channel=data['channel'])
    if term := data['q']:
        rows = rows.filter(Q(invoice_number__icontains=term) | Q(customer_name__icontains=term)
                           | Q(items__sku_snapshot__icontains=term)).distinct()
    return rows.select_related('channel', 'bling_import').annotate(
        digits=Length('invoice_number')).order_by(data['sort'] or 'date', 'digits', 'invoice_number',
                                                'invoice_series', 'pk')


def project(rows, data, totals, costs, margins):
    headers = ['Emissão', 'NF / série', 'Cliente', 'Canal', 'Situação', 'Receita']
    if costs:
        headers.extend(['CMV', 'Comissão'])
    headers += ['Frete pago', 'Taxas', 'Imposto', 'DIFAL']
    if margins:
        headers += ['Contribuição', 'Margem %']
    values = []
    for sale in rows:
        line = [sale.date, f'{sale.invoice_number} / {sale.invoice_series}', sale.customer_name,
                str(sale.channel), sale.get_status_display(), sale.revenue]
        if costs:
            line.extend([sale.effective_cmv, sale.commission if sale.status == 'CONFIRMED' else None])
        line.extend([sale.shipping_paid, sale.fees, sale.tax_amount, sale.difal])
        if margins:
            valid = sale.status == 'CONFIRMED'
            line.extend([sale.contribution if valid else None,
                         sale.margin_percent / 100 if valid and sale.margin_percent is not None else None])
        values.append(line)
    note = (f"{data['start']:%d/%m/%Y} a {data['end']:%d/%m/%Y} · "
            "Totais apenas de vendas confirmadas. Valores em reais.")
    return Dataset('Vendas da Agro', headers, values, notes=note, totals=totals)


@login_required
@never_cache
@require_GET
def report(request):
    user = request.user
    require_agro_configuration(user, 'core.view_sales_report')

    def allowed(code):
        return has_company_permission(user, 2, 'core.' + code)

    costs, margins = allowed('view_costs'), allowed('view_margins')
    fmt = request.GET.get('export')
    if fmt:
        require_agro_configuration(user, 'core.export_sales')
        if fmt not in ('xlsx', 'pdf'):
            return HttpResponseBadRequest('Formato inválido.')
    params = request.GET.copy()
    if not any(key in params for key in ('period', 'start', 'end')):
        params['period'] = 'month'
    form = AgroSalesForm(params)
    context = dict(form=form, costs=costs, margins=margins, exportable=allowed('export_sales'),
                   review=allowed('review_bling'))
    if not form.is_valid():
        return render(request, 'sales/agro_report.html', context, status=400)
    data = form.cleaned_data
    with transaction.atomic():
        domain_lock()
        rows = rows_for(data)
        summary = sales_summary(rows)
        keys = ['count', 'revenue', 'ticket', 'shipping_paid', 'fees', 'tax_amount', 'difal']
        if costs:
            keys.extend(['cmv', 'commission'])
        if margins:
            keys.extend(['contribution', 'margin'])
        totals = {key: summary[key] for key in keys}
        if fmt:
            try:
                dataset = project(bound(rows), data, totals, costs, margins)
            except ValidationError as exc:
                return HttpResponseBadRequest(' '.join(exc.messages))
            if fmt == 'pdf' and len(dataset.rows) > 2000:
                return HttpResponseBadRequest('PDF limitado a 2.000 vendas. Reduza o período ou exporte Excel.')
            company = Company.objects.get(pk=2)
        else:
            page = Paginator(rows, 50).get_page(request.GET.get('page'))
            page.object_list = list(page.object_list.prefetch_related('items__partial_returns__operation__reversal'))
            context.update(page=page, totals=totals, data=data)
    if not fmt:
        return render(request, 'sales/agro_report.html', context)
    content = pdf(dataset, company.name) if fmt == 'pdf' else xlsx(dataset, company.name)
    audit(user, company, 'export_report', after={'report': 'agro_sales', 'format': fmt,
          'rows': len(dataset.rows), 'start': str(data['start']), 'end': str(data['end'])})
    mime = 'application/pdf' if fmt == 'pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response = HttpResponse(content, content_type=mime)
    response['Content-Disposition'] = f'attachment; filename="mvet-agro-vendas-{data["start"]}-{data["end"]}.{fmt}"'
    return response
