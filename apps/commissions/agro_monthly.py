"""Read-only monthly ledger. A closed partner keeps the original snapshot."""
from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.core.models import Company
from apps.core.services import audit
from apps.inventory.services import domain_lock
from .agro_closing import ZERO, portfolio
from .agro_review import scope
from .exports import issuer
from .models import AgroPartner

BRAND = '#14532D'
COLUMNS = ('opening', 'positive', 'negative', 'paid', 'due', 'debt')
STATES = {'': 'Todas', 'due': 'A pagar', 'debt': 'A compensar', 'zero': 'Sem saldo',
          'closed': 'Fechamento registrado', 'preview': 'Prévia'}


class MonthFilter(forms.Form):
    month = forms.DateField(label='Competência', input_formats=['%Y-%m'],
                            widget=forms.DateInput(format='%Y-%m', attrs={'type': 'month'}))
    payee = forms.ModelChoiceField(label='Comissionado', queryset=AgroPartner.objects.none(),
                                   empty_label='Todos', required=False)
    status = forms.ChoiceField(label='Situação', choices=STATES.items(), required=False)

    def __init__(self, data, *, people, manager):
        super().__init__(data)
        if manager:
            self.fields['payee'].queryset = people
        else:
            self.fields.pop('payee')

    def clean_month(self):
        month = self.cleaned_data['month']
        if (month.year < 2026 or month > timezone.localdate()
                or month.strftime('%Y-%m') != self.data['month']):
            raise forms.ValidationError('Consulte uma competência de janeiro de 2026 até o mês atual.')
        return month


def matches(row, status):
    return {'': True, 'due': row['due'] > 0, 'debt': row['debt'] > 0, 'zero': row['balance'] == 0,
            'closed': row['closed'], 'preview': not row['closed']}[status]


@login_required
@never_cache
@require_GET
def index(request):
    params = request.GET.dict()
    params.setdefault('month', timezone.localdate().strftime('%Y-%m'))
    fmt = params.get('export')
    if (any(len(values) != 1 for _, values in request.GET.lists())
            or params.get('mine', '1') != '1' or fmt not in (None, 'pdf', 'xlsx')):
        return HttpResponseBadRequest('Confira os parâmetros de consulta.')
    with transaction.atomic():
        domain_lock()
        people, manager = scope(request)
        if 'payee' in params and not manager:
            return HttpResponseBadRequest('A consulta pessoal usa o vínculo do usuário.')
        form = MonthFilter(params, people=people, manager=manager)
        if not form.is_valid():
            return render(request, 'commissions/agro_monthly.html', dict(form=form, manager=manager), status=400)
        data = form.cleaned_data
        if data.get('payee'):
            people = [data['payee']]
        month = data['month']
        rows = [row for row in portfolio(people, month) if matches(row, data['status'])]
    totals = {key: sum((row[key] for row in rows), ZERO) for key in COLUMNS}
    if fmt:
        return download(request, fmt, rows, totals, data, manager)
    return render(request, 'commissions/agro_monthly.html', dict(
        form=form, manager=manager, month=month, totals=totals, page=Paginator(rows, 25).get_page(params.get('page'))))


def download(request, fmt, rows, totals, data, manager):
    from apps.reporting.datasets import Dataset
    from apps.reporting.files import xlsx
    from apps.reporting.pdf_layout import Report, SECTION, dataset_table, p

    count = sum(1 + len(row['lines']) for row in rows)
    if count > (2000 if fmt == 'pdf' else 10000):
        return HttpResponseBadRequest('Limite de linhas excedido. Refine a seleção.')
    month = data['month']
    company = Company.objects.get(pk=2)
    notes = f"MVet Agro · {month:%m/%Y} · {STATES[data['status']]} · Valores em reais por comissionado"
    table, changes = [], []
    for row in rows:
        name = row['partner'].name
        table.append([name, 'Fechado' if row['closed'] else 'Prévia', *(row[k] for k in COLUMNS)])
        for line in row['lines']:
            changes.append([name, line['reference'], Decimal(line['previous']),
                            Decimal(line['released']), Decimal(line['difference'])])
    table.append(['Total', '', *(totals[k] for k in COLUMNS)])
    summary = Dataset('Apuração mensal', ['Comissionado', 'Situação', 'Saldo inicial', 'Créditos',
                      'Débitos', 'Pago líquido', 'A pagar', 'A compensar'], table, notes)
    detail = Dataset('Variações por venda', ['Comissionado', 'Venda', 'Liberado antes',
                     'Liberado no corte', 'Variação'], changes, notes)
    if fmt == 'xlsx':
        summary.sections = [detail]
        content = xlsx(summary, issuer(company), brand=BRAND)
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        report = Report('Apuração mensal de comissões', issuer(company), brand=BRAND)
        story = [p(notes)]
        for dataset in (summary, detail):
            if dataset.rows:
                story.extend([p(dataset.title, SECTION),
                              dataset_table(dataset, report.width, range(len(dataset.headers)), brand=BRAND)])
        content = report.build(story)
        mime = 'application/pdf'
    audit(request.user, company, 'export_report', after=dict(
        report='agro_monthly', month=str(month), status=data['status'], format=fmt, personal=not manager,
        partner=getattr(data.get('payee'), 'pk', None), partners=len(rows)))
    response = HttpResponse(content, content_type=mime)
    response['Content-Disposition'] = f'attachment; filename="MVet_Agro_Comissoes_{month:%Y-%m}.{fmt}"'
    return response
