from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from django.db.models import F, Q, Sum, Case, When
from django.utils import timezone
from .models import FinancialAccount as Account, FinancialTitle as Title, FinancialEntry as Entry

ZERO=Decimal('0.00')


def titles(data, *, company_id=1):
    rows=Title.objects.filter(company_id=company_id).select_related('account','purchase_installment__purchase','sale')
    if data.get('q'):
        rows=rows.filter(Q(description__icontains=data['q'])|Q(counterparty__icontains=data['q']))
    for field in ['direction','account','category']:
        if data.get(field): rows=rows.filter(**{field:data[field]})
    if data.get('start'): rows=rows.filter(due_date__gte=data['start'])
    if data.get('end'): rows=rows.filter(due_date__lte=data['end'])
    status=data.get('status','pending')
    if status=='cancelled': rows=rows.filter(status='CANCELLED')
    elif status in ['pending','overdue','paid']:
        rows=rows.filter(status='OPEN')
        rows=rows.filter(settled=F('amount')) if status=='paid' else rows.filter(settled__lt=F('amount'))
        if status=='overdue': rows=rows.filter(due_date__lt=timezone.localdate())
    return rows.order_by(data.get('sort') or 'due_date','pk')


def agro_title_rows(data, *, limit=None):
    # One row per obligation. For split sales use the next unpaid, renegotiated maturity.
    from django.db.models import Exists, OuterRef
    from .installments import with_receipts
    from .models import FinancialOperation
    from .receivables import with_totals
    today = timezone.localdate()
    source = data.get('source')
    status = data.get('status')
    rows = titles(dict(data, start=None, end=None, status='all'), company_id=2)
    if source:
        rows = rows.filter(source=source)
    if status == 'cancelled':
        rows = rows.filter(status='CANCELLED')
    elif status in ('pending', 'overdue', 'paid'):
        rows = rows.filter(status='OPEN')
    future = FinancialOperation.objects.filter(title=OuterRef('pk'), kind='SETTLEMENT', date__gt=today, reversal=None)
    rows = with_totals(rows.select_related('purchase_installment__purchase__supplier')).annotate(
        future_settlement=Exists(future))
    if status in ('pending', 'overdue', 'paid'):
        due = Q(settled__lt=F('amount') - F('returned_total'))
        rows = rows.filter(~due if status == 'paid' else due)
    result = []
    for title in with_receipts(rows).iterator(chunk_size=500):
        title.display_due = title.next_due or title.due_date
        if (status == 'overdue' and title.display_due >= today or
                data.get('start') and title.display_due < data['start'] or
                data.get('end') and title.display_due > data['end']):
            continue
        result.append(title)
        if limit and len(result) >= limit:
            break
    if data.get('sort') != '-amount':
        result.sort(key=lambda t: t.display_due, reverse=data.get('sort') == '-due_date')
    return result


def with_statement_details(rows):
    return rows.select_related(
        'operation__title__purchase_installment__purchase__supplier',
        'operation__reversal_of__title__purchase_installment__purchase__supplier',
    )


def pending_cash_titles(end, *, company_id=1):
    face = F('amount')
    if company_id == 2:
        from django.db.models import OuterRef, Subquery
        from django.db.models.functions import Coalesce
        from apps.sales.models import AgroReturn
        # Aggregate separately so two returns cannot multiply a title in the daily totals.
        returns = AgroReturn.objects.filter(
            title_id=OuterRef('pk'), operation__reversal=None
        ).order_by().values('title_id').annotate(value=Sum('amount')).values('value')
        face = F('amount') - Coalesce(Subquery(returns), ZERO)
    account = Case(When(due_payment__enabled=True, then=F('due_payment__account_id')),
                   default=F('account_id'))
    if company_id == 2:
        # Do not drop outstanding Agro payments when the designated bank is deactivated.
        account = Case(When(account__active=True, then=F('account_id')), default=None)
    horizon = Q(due_date__lte=end)
    if company_id == 2:
        from django.db.models import Exists
        from .models import ReceiptReschedule
        horizon |= Exists(ReceiptReschedule.objects.filter(title_id=OuterRef('pk')))
    return Title.objects.filter(horizon, company_id=company_id, status='OPEN').annotate(
        forecast_amount=face - F('settled')).filter(forecast_amount__gt=0).annotate(
        forecast_account_id=account)


def agro_forecasts(end, *, account_id=None, category=None):
    from .installments import expand
    pending = pending_cash_titles(end, company_id=2).select_related('account')
    if account_id is not None:
        pending = pending.filter(forecast_account_id=account_id)
    if category and category != 'all_classified':
        pending = pending.filter(category=category)
    pending = pending.annotate(returned_total=F('amount') - F('settled') - F('forecast_amount'))
    return expand(pending, end)


def daily_cash(start,end,account_id=None, *, active_only=False, company_id=1, include_forecast=True):
    """Bounded report. Actual ledger is immutable; balances are derived, never cached."""
    today=timezone.localdate()
    accounts=Account.objects.filter(company_id=company_id,opening_date__lte=end)
    if active_only: accounts=accounts.filter(active=True)
    if account_id: accounts=accounts.filter(pk=account_id)
    accounts=list(accounts)
    ids=[a.pk for a in accounts]
    posted=Entry.objects.filter(company_id=company_id,account_id__in=ids,operation__status='POSTED',operation__date__lte=end)
    prior={r['account_id']:r['total'] for r in posted.filter(operation__date__lt=start).values('account_id').annotate(total=Sum('amount'))}
    movements=defaultdict(lambda:[ZERO,ZERO])
    for row in posted.filter(operation__date__gte=start).values('account_id','operation__date').annotate(credit=Sum('amount',filter=Q(amount__gt=0)),debit=Sum('amount',filter=Q(amount__lt=0))):
        movements[(row['account_id'],row['operation__date'])]=[row['credit'] or ZERO,-(row['debit'] or ZERO)]
    forecast=defaultdict(lambda:ZERO)
    forecast_credits=defaultdict(lambda:ZERO)
    forecast_debits=defaultdict(lambda:ZERO)
    opening_dates={a.pk:a.opening_date for a in accounts}
    # Overdue forecasts roll forward to today; history is only actual cash.
    planned = Entry.objects.filter(company_id=company_id, account_id__in=ids,
                                   operation__date__lte=end, operation__status='PLANNED')
    if not include_forecast:
        planned = planned.none()
    for row in planned.values('account_id','operation__date').annotate(total=Sum('amount'),credit=Sum('amount',filter=Q(amount__gt=0)),debit=Sum('amount',filter=Q(amount__lt=0))):
        date=max(row['operation__date'],today)
        if date<=end:
            forecast[(row['account_id'],date)]+=row['total']
            forecast_credits[(row['account_id'],date)]+=row['credit'] or ZERO
            forecast_debits[(row['account_id'],date)]-=row['debit'] or ZERO
    unallocated = {'pay': ZERO, 'receive': ZERO}
    forecast_titles = []
    if include_forecast:
        pending = pending_cash_titles(end, company_id=company_id)
        if company_id == 2 and account_id is not None:
            pending = pending.filter(forecast_account_id=account_id)
        if company_id == 2:
            from .installments import expand
            from itertools import chain
            split = pending.filter(source='sale').annotate(returned_total=F('amount')-F('settled')-F('forecast_amount'))
            pending = pending.exclude(source='sale')
        forecast_titles = pending.filter(
            Q(forecast_account_id__in=ids) | Q(forecast_account_id__isnull=True)
        ).order_by().values('forecast_account_id', 'due_date').annotate(
            receive=Sum('forecast_amount', filter=Q(direction='RECEIVE')),
            pay=Sum('forecast_amount', filter=Q(direction='PAY')))
        if company_id == 2:
            forecast_titles = chain(forecast_titles, (
                dict(forecast_account_id=None, due_date=line.due_date, receive=line.forecast_amount, pay=ZERO)
                for line in expand(split, end)))
    for row in forecast_titles:
        bank = row['forecast_account_id']
        received, paid = row['receive'] or ZERO, row['pay'] or ZERO
        if bank is None:
            unallocated['receive'] += received
            unallocated['pay'] += paid
        date = max(row['due_date'], today, opening_dates.get(bank, today))
        if date <= end:
            forecast[(bank,date)] += received - paid
            forecast_credits[(bank,date)] += received
            forecast_debits[(bank,date)] += paid
    result=[]
    for account in accounts:
        balance=account.opening_balance+prior.get(account.pk,ZERO) if account.opening_date<=start else ZERO
        projected=balance+sum((v for (a,d),v in forecast.items() if a==account.pk and d<start),ZERO)
        date=start
        while date<=end:
            if date<account.opening_date:
                date+=timedelta(days=1); continue
            if date==account.opening_date and date>start: balance=projected=account.opening_balance
            credit,debit=movements[(account.pk,date)]
            begin=balance; balance+=credit-debit
            projected+=credit-debit+forecast[(account.pk,date)]
            result.append(dict(account=account,date=date,initial=begin,credits=credit,debits=debit,final=balance,projected=projected,projected_credits=credit+forecast_credits[(account.pk,date)],projected_debits=debit+forecast_debits[(account.pk,date)],forecast=forecast[(account.pk,date)]))
            date+=timedelta(days=1)
    if account_id is None and end >= today and any(unallocated.values()):
        balance = sum((value for (bank, day), value in forecast.items() if bank is None and day < start), ZERO)
        day = max(start, today)
        while day <= end:
            key = (None, day)
            balance += forecast[key]
            result.append(dict(account=None, date=day, initial=ZERO, credits=ZERO, debits=ZERO, final=ZERO,
                               projected=balance, projected_credits=forecast_credits[key],
                               projected_debits=forecast_debits[key], forecast=forecast[key]))
            day += timedelta(days=1)
    return result, unallocated


def cash_summary(start, end, account_id=None, *, active_only=False, company_id=1):
    """Period endpoint, independent of pagination; company includes unassigned debts."""
    rows, unallocated = daily_cash(start, end, account_id, active_only=active_only, company_id=company_id)
    return summarize_cash(rows, unallocated, end, account_id)


def summarize_cash(rows, unallocated, end, account_id=None):
    """Reuse an already materialized ledger instead of querying every source twice."""
    final_rows = [row for row in rows if row['date'] == end]
    actual = sum((row['final'] for row in final_rows), ZERO)
    projected = sum((row['projected'] for row in final_rows), ZERO)
    return {'actual': actual, 'projected': projected, 'unallocated': unallocated, 'end': end}


def cash_matrix(rows, dates, mode='projected'):
    # Transpose daily balances, leaving blanks before account opening.
    accounts = {}
    totals = {day: {'credits': ZERO, 'debits': ZERO, 'balance': ZERO} for day in dates}
    for row in rows:
        account = row['account']
        if account is None and mode == 'actual':
            continue
        group = accounts.setdefault(account, {'account': account, 'by_date': {}})
        cell = {'date': row['date'],
                'credits': row['credits'] if mode == 'actual' else row['projected_credits'],
                'debits': row['debits'] if mode == 'actual' else row['projected_debits'],
                'balance': row['final'] if mode == 'actual' else row['projected']}
        group['by_date'][row['date']] = cell
        for key in ('credits','debits','balance'):
            totals[row['date']][key] += cell[key]
    return ([{'account': group['account'], 'cells': [group['by_date'].get(day) for day in dates]}
             for group in accounts.values()], [dict(totals[day], date=day) for day in dates])


def account_statement(account, start, end, *, category=None):
    from django.db.models import Case, When, Value, Window, DecimalField
    money=DecimalField(max_digits=24,decimal_places=2)
    prior=Entry.objects.filter(account=account,operation__status='POSTED',operation__date__lt=start).aggregate(total=Sum('amount'))['total'] or ZERO
    initial=account.opening_balance+prior if account.opening_date<=start else ZERO
    rows=Entry.objects.filter(account=account,operation__date__range=(start,end)).select_related('operation','operation__title').order_by('operation__date','pk')
    # Opening can occur inside the selected range; every entry is on/after it.
    running_base=account.opening_balance+prior
    if category:
        # SQL filters run before window functions. For filtered rows, compute the
        # balance against the whole ledger through that entry (ties use the PK).
        from django.db.models import OuterRef, Subquery
        from django.db.models.functions import Coalesce
        posted_through_row = Entry.objects.filter(account=account, operation__status='POSTED').filter(
            Q(operation__date__lt=OuterRef('operation__date')) |
            Q(operation__date=OuterRef('operation__date'), pk__lte=OuterRef('pk')))
        subtotal = posted_through_row.order_by().values('account_id').annotate(value=Sum('amount')).values('value')
        rows = category_entries(rows, category).annotate(running_balance=Value(account.opening_balance,
            output_field=money) + Coalesce(Subquery(subtotal, output_field=money), Value(ZERO, output_field=money)))
        return rows, initial
    rows=rows.annotate(running_balance=Value(running_base,output_field=money)+Window(
        expression=Sum(Case(When(operation__status='POSTED',then=F('amount')),default=Value(ZERO),output_field=money)),
        order_by=[F('operation__date').asc(),F('pk').asc()]))
    return rows, initial


def withdrawals(start, end, account_id=None, *, company_id=1):
    from django.db.models import Q
    from .models import FinancialEntry
    rows=FinancialEntry.objects.filter(company_id=company_id,operation__status='POSTED',operation__date__range=(start,end)).filter(
        Q(operation__title__category='WITHDRAWAL') | Q(operation__reversal_of__title__category='WITHDRAWAL'))
    if account_id: rows=rows.filter(account_id=account_id)
    rows=rows.select_related('account','operation__title','operation__reversal_of__title').order_by('-operation__date','-pk')
    outgoing=ZERO; incoming=ZERO
    months={}; people={}
    for row in rows:
        if row.amount < 0: outgoing-=row.amount
        else: incoming+=row.amount
        title=row.operation.title or row.operation.reversal_of.title
        row.person=title.counterparty or 'Sócio não informado'
        month=row.operation.date.replace(day=1)
        months[month]=months.get(month,ZERO)-row.amount
        people[row.person]=people.get(row.person,ZERO)-row.amount
    return dict(rows=rows,outgoing=outgoing,incoming=incoming,net=outgoing-incoming,
        months=sorted(months.items()),people=sorted(people.items()))


def category_entries(entries, category):
    return entries.filter(Q(operation__title__category=category) |
                          Q(operation__reversal_of__title__category=category))


def classification_flow(start, end, *, category=None, account=None, projected=False, company_id=1):
    """Net actual cash by posting date. Open principal uses its forecast account.
    A future settlement is already reserved and only appears on its posting date.
    """
    from django.db.models.functions import Coalesce
    booked = Entry.objects.filter(company_id=company_id,operation__status='POSTED', operation__date__range=(start, end))
    booked = booked.annotate(
        classification=Coalesce('operation__title__category', 'operation__reversal_of__title__category'),
        direction=Coalesce('operation__title__direction', 'operation__reversal_of__title__direction'))
    booked = booked.exclude(classification__isnull=True)
    if category and category != 'all_classified':
        booked = booked.filter(classification=category)
    if account:
        booked = booked.filter(account=account)
    today = timezone.localdate()
    flows = defaultdict(lambda: dict(paid=ZERO, received=ZERO, payable=ZERO, receivable=ZERO))
    for day, code, direction, amount in booked.order_by().values_list(
            'operation__date', 'classification', 'direction').annotate(total=Sum('amount')):
        if direction == 'PAY':
            flows[day, code]['paid'] -= amount
        else:
            flows[day, code]['received'] += amount
    if not projected or end >= today:
        if company_id == 2:
            lines = agro_forecasts(end, account_id=account.pk if account else None, category=category)
            amounts = ((max(t.due_date, t.account.opening_date) if projected and t.forecast_account_id
                        else t.due_date, t.category, t.direction, t.forecast_amount) for t in lines)
        else:
            pending = pending_cash_titles(end, company_id=company_id)
            if account:
                pending = pending.filter(forecast_account_id=account.pk)
            if category and category != 'all_classified':
                pending = pending.filter(category=category)
            if not projected or start > today:
                pending = pending.filter(due_date__gte=start)
            amounts = pending.order_by().values_list('due_date', 'category', 'direction').annotate(
                total=Sum('forecast_amount'))
        for due, code, direction, amount in amounts:
            day = max(today, due) if projected else due
            if start <= day <= end:
                flows[day, code]['payable' if direction == 'PAY' else 'receivable'] += amount
    labels = dict(Title.CATEGORIES)
    return [dict(date=day, category=code, label=labels[code], **values)
            for (day, code), values in sorted(flows.items())]


def classified_cash_report(data, *, company_id=1):
    rows = classification_flow(data['start'], data['end'], category=data['category'],
        account=data.get('account'), projected=data['mode'] == 'projected', company_id=company_id)
    keys = ('paid', 'received', 'payable', 'receivable')
    totals = {key: ZERO for key in keys}
    by_category = {}
    for row in rows:
        group = by_category.setdefault(row['label'], {key: ZERO for key in keys})
        for key in keys:
            group[key] += row[key]
            totals[key] += row[key]
    return dict(rows=rows, totals=totals, by_category=sorted(by_category.items()))


def group_daily_balances(start, end):
    """Realized active-account balances only. Do not create a synthetic intercompany receipt."""
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    companies = []
    for pk in (1, 2):
        rows, _ = daily_cash(start, end, active_only=True, company_id=pk, include_forecast=False)
        _, days = cash_matrix(rows, dates, mode='actual')
        companies.append(days)
    return [dict(date=a['date'], primary=a['balance'], agro=b['balance'],
                 total=a['balance'] + b['balance']) for a, b in zip(*companies)]
