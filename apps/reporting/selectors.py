"""Read-only reports over historical sources; never derive accrual from cash."""
from decimal import Decimal
from django.db.models import Sum, Count, F, Q
from django.utils import timezone
from apps.sales.models import Sale
from apps.finance.models import FinancialTitle as Title, FinancialOperation as Operation
from apps.expenses.selectors import expense_report

ZERO=Decimal('0')
COST_FIELDS=['cmv','shipping_paid','fees','extra_costs_total','tax_amount','difal','commission','other_costs']
FIELDS=['products_amount','discount','shipping_received','revenue_adjustment',*COST_FIELDS]

def sale_rows(d, *, company_id=1):
    rows=Sale.objects.filter(company_id=company_id,date__range=(d['start'],d['end'])).select_related('channel','location')
    if d.get('channel'):rows=rows.filter(channel=d['channel'])
    if d.get('q'):rows=rows.filter(invoice_number__icontains=d['q'])
    status=d.get('status') or 'CONFIRMED'
    if status!='all':rows=rows.filter(status=status)
    from django.db.models.functions import Length
    return rows.annotate(invoice_length=Length('invoice_number')).order_by(
        d.get('sort') or 'date','invoice_length','invoice_number','invoice_series','pk')

def metrics(values):
    result={f:values.get(f) or ZERO for f in FIELDS}
    result['count']=values.get('count',0)
    result['revenue']=result['products_amount']-result['discount']+result['shipping_received']+result['revenue_adjustment']
    result['before_tax']=result['revenue']-result['cmv']-result['shipping_paid']-result['fees']
    result['contribution']=result['revenue']-sum((result[f] for f in COST_FIELDS),ZERO)
    result['margin']=result['contribution']/result['revenue']*100 if result['revenue'] else None
    result['ticket']=result['revenue']/result['count'] if result['count'] else ZERO
    return result

def sales_summary(rows):
    return metrics(rows.filter(status='CONFIRMED').aggregate(**{f:Sum(F('cmv') + F('cmv_adjustment') if f == 'cmv' else F(f)) for f in FIELDS},count=Count('pk')))

def channel_summary(d, *, company_id=1):
    rows=sale_rows({**d,'status':'CONFIRMED'}, company_id=company_id).order_by().values('channel_id','channel__name').annotate(**{f:Sum(F('cmv') + F('cmv_adjustment') if f == 'cmv' else F(f)) for f in FIELDS},count=Count('pk'))
    return [{'name':r['channel__name'],'id':r['channel_id'],**metrics(r)} for r in rows.order_by('channel__name')]

def payables(d, *, company_id=1):
    rows=Title.objects.filter(company_id=company_id,purchase_installment__company_id=company_id,purchase_installment__purchase__company_id=company_id,status='OPEN').select_related('account','purchase_installment__purchase__supplier')
    if d.get('start'):rows=rows.filter(due_date__gte=d['start'])
    if d.get('end'):rows=rows.filter(due_date__lte=d['end'])
    if d.get('supplier'):rows=rows.filter(purchase_installment__purchase__supplier=d['supplier'])
    if d.get('purchase_start'):rows=rows.filter(purchase_installment__purchase__date__gte=d['purchase_start'])
    if d.get('purchase_end'):rows=rows.filter(purchase_installment__purchase__date__lte=d['purchase_end'])
    status=d.get('status') or 'all'
    if d.get('category'): rows=rows.filter(category=d['category'])
    if status=='paid':rows=rows.filter(settled=F('amount'))
    elif status in ['pending','overdue']:rows=rows.filter(settled__lt=F('amount'))
    if status=='overdue':rows=rows.filter(due_date__lt=timezone.localdate())
    from django.db.models import OuterRef, Subquery, DecimalField, Value, ExpressionWrapper
    from django.db.models.functions import Coalesce
    money=DecimalField(max_digits=18,decimal_places=2)
    paid_before=Operation.objects.filter(company_id=company_id,title_id=OuterRef('pk'),kind='SETTLEMENT',status='POSTED',date__lt=timezone.localdate(),reversal__isnull=True).order_by().values('title_id').annotate(v=Sum('principal')).values('v')
    rows=rows.annotate(commitment=ExpressionWrapper(F('amount')-Coalesce(Subquery(paid_before),Value(ZERO),output_field=money),output_field=money))
    return rows.order_by('due_date','pk')

def payable_totals(rows):
    result=rows.aggregate(total_amount=Sum('amount'),paid=Sum('settled'),pending=Sum(F('amount')-F('settled')),commitment_total=Sum('commitment'))
    return dict(commitment=result['commitment_total'] or ZERO,amount=result['total_amount'] or ZERO,paid=result['paid'] or ZERO,pending=result['pending'] or ZERO)

def financial_sources(d, *, company_id):
    dates = d['start'], d['end']
    titles = Title.objects.filter(company_id=company_id, status='OPEN', opening=False, source='manual',
        sale__isnull=True, purchase_installment__isnull=True, expense__isnull=True, date__range=dates)
    return titles, Operation.objects.filter(company_id=company_id, status='POSTED', date__range=dates)


def financial_result(d, *, company_id=1):
    """Manual financial titles accrue on origin date, additional interest when assessed.
    Reversals negate additional interest on their own effective date. Principal
    linked to an expense/sale/purchase is never recognized a second time.
    Abatements are unresolved (may already be marketplace costs), not guessed.
    """
    titles, ops = financial_sources(d, company_id=company_id)
    financial=titles.filter(category='FINANCIAL').aggregate(income=Sum('amount',filter=Q(direction='RECEIVE')),expense=Sum('amount',filter=Q(direction='PAY')))
    income=financial['income'] or ZERO;expense=financial['expense'] or ZERO
    direct=ops.filter(kind='SETTLEMENT').aggregate(income=Sum('interest',filter=Q(title__direction='RECEIVE')),expense=Sum('interest',filter=Q(title__direction='PAY')),discount=Sum('discount'))
    reversals=ops.filter(kind='REVERSAL',reversal_of__kind='SETTLEMENT').aggregate(income=Sum('reversal_of__interest',filter=Q(reversal_of__title__direction='RECEIVE')),expense=Sum('reversal_of__interest',filter=Q(reversal_of__title__direction='PAY')),discount=Sum('reversal_of__discount'))
    income+=(direct['income'] or ZERO)-(reversals['income'] or ZERO)
    expense+=(direct['expense'] or ZERO)-(reversals['expense'] or ZERO)
    unresolved=titles.filter(category__in=['OTHER','OPERATING']).aggregate(value=Sum('amount'))['value'] or ZERO
    # Gross volume highlights corrections even if different abatements net to zero.
    discounts=(direct['discount'] or ZERO)+(reversals['discount'] or ZERO)
    return dict(income=income,expense=expense,unresolved=unresolved,discounts=discounts)

def dre_variances(d, *, company_id):
    from apps.inventory.models import StockMovement
    movements = StockMovement.objects.filter(
        company_id=company_id, operation__date__range=(d['start'], d['end']),
        supply_receipt__isnull=True,
    ).exclude(cost_variance=0)
    if company_id == 2:
        # ADR 0122. The sale revision already recognizes this variance (and its reversal).
        movements = movements.filter(operation__agro_receipt__isnull=True,
                                     operation__reversal_of__agro_receipt__isnull=True)
    return movements


def dre(d, *, company_id=1, docs=None):
    sales=sales_summary(sale_rows({**d,'status':'CONFIRMED'}, company_id=company_id))
    from .intercompany import supplier_rows
    internal = [] if d.get('channel') else supplier_rows(company_id, d['start'], d['end'], docs)
    for row in internal:
        if not row['problem']:
            sales['products_amount'] += row['revenue']
            sales['cmv'] += row['cmv']
            sales['tax_amount'] += row['tax_amount']
    if internal:
        sales = metrics(sales)
    groups,expenses=expense_report({'start':d['start'],'end':d['end']}, company_id=company_id)
    movements = dre_variances(d, company_id=company_id)
    variances = movements.aggregate(amount=Sum('cost_variance'), count=Count('pk'))
    if variances['count']:
        groups.append(dict(label='Diferença de custo · estoque negativo',nature='OPERATING',amount=variances['amount'],count=variances['count'],source_kind='inventory'))
        expenses['OPERATING']+=variances['amount']
    for group in groups:group['nature_label']={'OPERATING':'Operacional','FINANCIAL':'Financeira','NONE':'A classificar','DEPRECIATION':'Depreciação / amortização'}[group['nature']]
    financial=financial_result(d, company_id=company_id)
    provisional=any(row['problem'] for row in internal) or bool(expenses['NONE'] or financial['unresolved'] or financial['discounts'])
    # A channel report has contribution only. Unassigned corporate expenses are
    # shown separately, never subtracted from each channel.
    ebitda=None if d.get('channel') else sales['contribution']-expenses['OPERATING']
    result=None if ebitda is None else ebitda-expenses['DEPRECIATION']-expenses['FINANCIAL']+financial['income']-financial['expense']
    return dict(internal=internal,sales=sales,groups=groups,expenses=expenses,financial=financial,ebitda=ebitda,result=result,provisional=provisional,channel_only=bool(d.get('channel')))


def payable_groups(rows):
    from django.db.models.functions import TruncMonth
    remaining=F('commitment')
    aggregates = dict(pending=Sum(remaining), open_count=Count('pk',filter=Q(commitment__gt=0)))
    months=list(rows.order_by().annotate(month=TruncMonth('due_date')).values('month').annotate(**aggregates).order_by('month'))
    suppliers=list(rows.order_by().values('purchase_installment__purchase__supplier_id','purchase_installment__purchase__supplier__legal_name').annotate(**aggregates).order_by('-pending','purchase_installment__purchase__supplier__legal_name'))
    def average(row): return (row['pending']/row['open_count']).quantize(Decimal('.01')) if row['open_count'] else ZERO
    for row in months: row['average']=average(row)
    return months,[{'id':r['purchase_installment__purchase__supplier_id'],'name':r['purchase_installment__purchase__supplier__legal_name'],'pending':r['pending'],'open_count':r['open_count'],'average':average(r)} for r in suppliers]
