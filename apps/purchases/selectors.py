from datetime import timedelta
from django.db.models import Q, F, Sum, Count, Max
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.inventory.services import _require_owner
from .models import Purchase, PurchaseItem, PurchaseInstallment

def owned_purchases(*, company_id=1):
    return Purchase.objects.filter(company_id=_require_owner(company_id))

def current_installments(*, company_id=1):
    return PurchaseInstallment.objects.filter(company_id=_require_owner(company_id)).annotate(current_due_date=Coalesce('financial_title__due_date','due_date'))

def purchases(data, *, company_id=1):
    return filter_purchases(data, owned_purchases(company_id=company_id), current_installments(company_id=company_id))


def agro_installments():
    return PurchaseInstallment.objects.filter(company_id=2, purchase__company_id=2).filter(
        Q(financial_title__isnull=True) | Q(financial_title__company_id=2)
    ).annotate(current_due_date=Coalesce('financial_title__due_date', 'due_date'))


def agro_purchases(data):
    terms = agro_installments()
    return filter_purchases(data, Purchase.objects.filter(company_id=2), terms), terms


def filter_purchases(data, orders, terms):
    rows=orders.select_related('supplier','location')
    if data.get('q'):
        q=data['q'];rows=rows.filter(Q(document__icontains=q)|Q(items__sku_snapshot__icontains=q)|Q(items__name_snapshot__icontains=q)|Q(items__product__sku__icontains=q)|Q(items__product__name__icontains=q)).distinct()
    for field in ['supplier','location','status']:
        if data.get(field):rows=rows.filter(**{field:data[field]})
    start,end=data.get('start'),data.get('end');today=timezone.localdate();period=data.get('period')
    if period=='today':start=end=today
    elif period=='yesterday':start=end=today-timedelta(days=1)
    elif period=='week':start=today-timedelta(days=today.weekday());end=today
    elif period=='month':start=today.replace(day=1);end=today
    elif period=='previous_month':end=today.replace(day=1)-timedelta(days=1);start=end.replace(day=1)
    elif period=='year':start=today.replace(month=1,day=1);end=today
    if start:rows=rows.filter(date__gte=start)
    if end:rows=rows.filter(date__lte=end)
    # A single installment must satisfy the complete due/status filter.
    if data.get('due_start') or data.get('due_end') or data.get('pending'):
        installments=terms
        if data.get('due_start'):installments=installments.filter(current_due_date__gte=data['due_start'])
        if data.get('due_end'):installments=installments.filter(current_due_date__lte=data['due_end'])
        if data.get('pending'):installments=installments.filter(status='PENDING',purchase__status__in=['ORDERED','RECEIVED'])
        if data.get('pending')=='paid':installments=installments.filter(financial_title__settled=F('financial_title__amount'))
        elif data.get('pending'):installments=installments.exclude(financial_title__settled=F('financial_title__amount'))
        if data.get('pending')=='overdue':installments=installments.filter(current_due_date__lt=today)
        rows=rows.filter(pk__in=installments.values('purchase_id'))
    return rows.order_by(data.get('sort') or '-date','-pk')

def supplier_report(supplier, *, company_id=1):
    return _supplier_report(supplier, _require_owner(company_id))


def _supplier_report(supplier, company_id):
    orders=Purchase.objects.filter(company_id=company_id,supplier=supplier,status__in=['ORDERED','RECEIVED'])
    summary=orders.aggregate(total=Sum('total'),count=Count('pk'),last=Max('date'))
    summary['average']=summary['total']/summary['count'] if summary['count'] else None
    prices=PurchaseItem.objects.filter(company_id=company_id,purchase__company_id=company_id,purchase__supplier=supplier,purchase__status='RECEIVED').select_related('purchase','product').order_by('-purchase__received_date','-pk')
    outstanding=PurchaseInstallment.objects.filter(
        company_id=company_id, purchase__in=orders, status='PENDING'
    ).filter(Q(financial_title__isnull=True) | Q(financial_title__company_id=company_id, financial_title__status='OPEN')).annotate(
        current_due_date=Coalesce('financial_title__due_date','due_date')
    ).exclude(financial_title__settled=F('financial_title__amount')).select_related('purchase','financial_title').order_by('current_due_date','pk')
    summary['outstanding']=outstanding.aggregate(total=Sum(Coalesce('financial_title__amount','amount')-Coalesce('financial_title__settled',0,output_field=PurchaseInstallment._meta.get_field('amount'))))['total']
    return summary,prices,outstanding
