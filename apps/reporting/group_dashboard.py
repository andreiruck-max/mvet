"""Read-only Group dashboard. Use the DRE's eliminations and suspension rules."""
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import F, Sum
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.company_access import has_company_permission
from apps.finance.selectors import group_daily_balances, titles
from apps.inventory.models import StockBalance
from apps.purchases.models import Purchase
from .company_dre import project
from .group_commercial import GroupForm, comparison
from .selectors import ZERO


def grants(user, scope, *, menu=False):
    if not scope or not scope.group or scope.company_ids != (1, 2):
        return set()
    if not user.is_superuser:
        # Inherited permissions are evaluated outside the read-only group scope.
        user = get_user_model().objects.get(pk=user.pk)
    keys = ('dashboard',) if menu else ('dashboard','dre','costs','margins','stock','purchase_reports','finance')
    return {key for key in keys
            if all(has_company_permission(user, pk, 'core.view_' + key) for pk in scope.company_ids)}


def indicators(data, scope, access):
    statement = project(data, scope)
    complete = statement['consolidated']
    rows = []

    def add(label, amounts, total):
        rows.append(dict(label=label, primary=amounts[0], agro=amounts[1], total=total))

    visible = {'Receita operacional'}
    if 'costs' in access:
        visible.add('CMV efetivo')
    if {'dre','margins'} <= access:
        visible.update({'Margem de contribuição','EBITDA gerencial','Resultado gerencial',
                        'Despesas operacionais e diferenças de estoque','Impostos sobre vendas',
                        'DIFAL','Comissões'})
    for label, amounts, _ in statement['display']:
        if label in visible:
            add(label, amounts, amounts[-1] if complete else None)

    if {'dre','margins'} <= access:
        def margin(contribution, revenue):
            return contribution * 100 / revenue if revenue else None

        columns = [report['sales'] for _,report in statement['columns']]
        margins = [margin(col['contribution'],col['revenue']) for col in columns]
        totals = {row['label']:row['total'] for row in rows}
        add('Margem de contribuição (%)', margins,
            margin(totals['Margem de contribuição'], totals['Receita operacional']) if complete else None)

    if 'purchase_reports' in access:
        values = [Purchase.objects.filter(company_id=pk, status__in=('ORDERED','RECEIVED'),
                  date__range=(data['start'], data['end'])).aggregate(amount=Sum('total',default=ZERO))['amount']
                  for pk in scope.company_ids]
        # Source supplier identity can be missing on historical purchases.
        add('Compras confirmadas por titular', values, None)

    if {'stock','costs'} <= access:
        values = [StockBalance.objects.filter(company_id=pk).aggregate(amount=Sum('value',default=ZERO))['amount']
                  for pk in scope.company_ids]
        add('Estoque atual', values, sum(values) - statement['stock_spread'] if complete else None)

    if 'finance' in access:
        today = timezone.localdate()
        cash = group_daily_balances(today, today)[0]
        add('Caixa realizado hoje · contas ativas', [cash['primary'],cash['agro']], cash['total'])
        for label, direction, overdue in (('A receber','RECEIVE',False), ('A pagar','PAY',False),
                                          ('A pagar em atraso hoje','PAY',True)):
            values = []
            for pk in scope.company_ids:
                filters = {'direction':direction, 'status':'overdue' if overdue else 'pending'}
                if not overdue:
                    filters.update(start=data['start'],end=data['end'])
                pending = titles(filters,company_id=pk)
                values.append(pending.aggregate(value=Sum(F('amount')-F('settled'),default=ZERO))['value'])
            # Legal obligations stay with the debtor. Do not sum intercompany liabilities.
            add(label, values, None)
    return dict(rows=rows, consolidated=complete, provisional=statement['provisional'],
                start=data['start'],end=data['end'])


@login_required
@never_cache
@require_GET
def dashboard(request, *, api=False):
    scope = getattr(request, 'company_scope', None)
    params = request.GET.copy()
    if not any(key in params for key in ('period','start','end')):
        params['period'] = 'month'
    form = GroupForm(params)
    outermost = not connection.in_atomic_block
    with transaction.atomic():
        if outermost and connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        access = grants(request.user, scope)
        if 'dashboard' not in access:
            raise PermissionDenied
        valid = form.is_valid()
        if request.GET.get('channel'):
            form.add_error(None, 'O consolidado exige todos os canais.')
            valid = False
        result = indicators(form.cleaned_data,scope,access) if valid else {}
        if valid:
            result.update(comparison(form.cleaned_data,scope,result))
    if api:
        return JsonResponse(result if valid else {'errors':form.errors.get_json_data()},status=200 if valid else 400)
    return render(request,'reporting/group_dashboard.html',dict(form=form, **result),status=200 if valid else 400)
