"""Read-only rows behind Agro's purchase and payable cards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Sum
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.purchases.models import Purchase
from .company_dre import StatementForm
from .dashboard_scope import dashboard_company
from .selectors import ZERO, payables, payable_totals


def purchases(data, owner):
    return Purchase.objects.filter(company_id=owner, date__range=(data['start'],data['end']),
                                   status__in=('ORDERED','RECEIVED'))


@login_required
@never_cache
@require_GET
def detail(request, *, installments=False):
    user = request.user
    permission = 'core.view_finance' if installments else 'core.view_purchase_reports'
    if dashboard_company(user) != 2 or not user.has_perm('core.view_dashboard') or not user.has_perm(permission):
        raise PermissionDenied
    form = StatementForm(request.GET or {'period':'month'})
    context = dict(form=form, installments=installments)
    if form.is_valid():
        outermost = not connection.in_atomic_block
        with transaction.atomic():
            if outermost and connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            data = form.cleaned_data
            if installments:
                rows = payables(dict(data,status='pending'),company_id=2)
                total = payable_totals(rows)['pending']
            else:
                rows = purchases(data,2).select_related('supplier').order_by('-date','-pk')
                total = rows.aggregate(amount=Sum('total',default=ZERO))['amount']
            page = Paginator(rows,30).get_page(request.GET.get('page'))
            page.object_list = list(page.object_list)
            context.update(page=page,total=total,data=data)
    return render(request,'reporting/dashboard_detail.html',context,status=400 if form.errors else 200)
