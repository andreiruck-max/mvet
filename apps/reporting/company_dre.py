"""DRE por competência nos contextos secundários, sem lançamentos."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.company_access import has_company_permission
from apps.purchases.models import GroupInvoiceDocument
from apps.sales.models import Sale, SupplyInvoiceMatch
from .forms import PeriodForm
from .selectors import dre, ZERO
from .intercompany import invoices, pending_sales, trace


class StatementForm(PeriodForm):
    channel = None


def allowed(user, scope):
    expected = (1, 2) if scope.group else (2,)
    if scope.company_ids != expected:
        return False
    # Legacy permissions for the primary company must be evaluated individually.
    if scope.group and not user.is_superuser:
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.get(pk=user.pk)
    return all(has_company_permission(user, pk, 'core.view_dre') for pk in expected)


def statement_lines(report):
    s, e, f = report['sales'], report['expenses'], report['financial']
    return [
        ('Produtos', s['products_amount']),
        ('Descontos', -s['discount']),
        ('Frete recebido', s['shipping_received']),
        ('Ajustes de receita', s['revenue_adjustment']),
        ('Receita operacional', s['revenue']),
        ('CMV efetivo', -s['cmv']),
        ('Frete pago', -s['shipping_paid']),
        ('Taxas', -s['fees']),
        ('Custos adicionais', -s['extra_costs_total']),
        ('Impostos sobre vendas', -s['tax_amount']),
        ('DIFAL', -s['difal']),
        ('Comissões', -s['commission']),
        ('Outros custos', -s['other_costs']),
        ('Margem de contribuição', s['contribution']),
        ('Despesas operacionais e diferenças de estoque', -e['OPERATING']),
        ('EBITDA gerencial', report['ebitda']),
        ('Depreciação e amortização', -e['DEPRECIATION']),
        ('Receitas financeiras', f['income']),
        ('Despesas financeiras', -e['FINANCIAL'] - f['expense']),
        ('Resultado gerencial', report['result']),
    ]


def internal_sales(data):
    # An XML and a confirmed sale for the same key require reconciliation.
    keys = GroupInvoiceDocument.objects.values('access_key')
    reverse_keys = SupplyInvoiceMatch.objects.filter(release__isnull=True).values('access_key')
    return Sale.objects.filter(status='CONFIRMED', date__range=(data['start'], data['end'])).filter(
        Q(company_id=1, bling_import__access_key__in=keys) |
        Q(company_id=2, bling_import__access_key__in=reverse_keys)
    ).values('invoice_number', 'invoice_series', 'company_id').order_by('company_id', 'date', 'pk')


def project(data, scope):
    names = {1: 'Mercadovet', 2: 'MVet Agro'}
    docs = invoices(None if scope.group else 2)
    columns = [(names[pk], dre(data, company_id=pk, docs=docs)) for pk in scope.company_ids]
    conflicts = list(internal_sales(data)) if scope.group else []
    internal = [row for _, report in columns for row in report['internal']]
    warnings = {row['problem'] for row in internal if row['problem']}
    pending = []
    realized = ZERO
    if scope.group:
        pending = list(pending_sales(1, data['start'], data['end']))
        if pending:
            warnings.add('Vendas sem chave precisam de conferência ou correção na Mercadovet.')
        ledger = trace(docs)
        warnings.update(ledger.warnings)
        realized = sum((amount for day, amount in ledger.realized.items()
                        if data['start'] <= day <= data['end']), ZERO)
    combine = scope.group and not conflicts
    consolidated = combine and not warnings
    revenue = sum((row['revenue'] for row in internal if not row['problem']), ZERO)
    cost = sum((row['cmv'] for row in internal if not row['problem']), ZERO)
    delta = cost + realized - revenue
    adjustments = {'Produtos': -revenue, 'Receita operacional': -revenue,
                   'CMV efetivo': cost + realized, 'Margem de contribuição': delta,
                   'EBITDA gerencial': delta, 'Resultado gerencial': delta}
    rows = []
    display = []
    for entries in zip(*(statement_lines(report) for _, report in columns), strict=True):
        label = entries[0][0]
        amounts = [entry[1] for entry in entries]
        if combine:
            amounts.append(sum(amounts))
        subtotal = label in {'Receita operacional', 'Margem de contribuição', 'EBITDA gerencial', 'Resultado gerencial'}
        rows.append((label, amounts, subtotal))
        adjustment = adjustments.get(label, ZERO)
        if consolidated:
            amounts = amounts + [adjustment, amounts[-1] + adjustment]
        display.append((label, amounts, subtotal))
    return dict(columns=columns, rows=rows, display=display, combine=combine, conflicts=conflicts,
                stock_spread=sum(ledger.balances.values(), ZERO) if scope.group else None,
                consolidated=consolidated, warnings=sorted(warnings), pending=pending, internal=internal,
                realized=realized, eliminated_revenue=revenue, eliminated_cost=cost,
                provisional=bool(warnings or conflicts) or any(report['provisional'] for _, report in columns))


@login_required
@never_cache
@require_GET
def statement(request, *, group=False):
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group != group or not allowed(request.user, scope):
        raise PermissionDenied
    if not group:
        from .views import dre as individual
        return individual(request)
    form = StatementForm(request.GET or {'period': 'month'})
    context = dict(form=form, group=group)
    if form.is_valid():
        outermost = not connection.in_atomic_block
        with transaction.atomic():
            if outermost and connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            context.update(project(form.cleaned_data, scope))
    return render(request, 'reporting/company_dre.html', context, status=400 if form.errors else 200)
