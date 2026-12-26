"""One idempotent settlement per original financial title, inside one atomic batch."""
from decimal import Decimal
from uuid import UUID, uuid5
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from .services import require_owner
from apps.inventory.services import domain_lock
from apps.finance.services import settle
from apps.finance.models import FinancialAccount
from types import SimpleNamespace
from apps.finance.models import FinancialTitle
from .purchase_rows import items
from .models import Expense


def check_access(actor, company_id=1):
    permissions = ['core.operate_expenses', 'core.operate_finance', 'core.pay_titles']
    if company_id == 2:
        permissions.append('core.view_finance')
    require_owner(actor, company_id, *permissions)


def purchase_obligations(title_ids, company_id=1):
    eligible = items(company_id=company_id).values('purchase_id')
    titles = FinancialTitle.objects.filter(
        Q(purchase_installment__purchase_id__in=eligible) | Q(purchase_tax_obligation__purchase_id__in=eligible),
        company_id=company_id,pk__in=title_ids).select_related('purchase_installment__purchase','purchase_tax_obligation__purchase')
    for title in titles:
        part = title.purchase_installment or title.purchase_tax_obligation
        purchase = part.purchase
        label = f'parcela {part.number}' if title.purchase_installment_id else part.kind
        yield SimpleNamespace(pk=-title.pk, purchase_title_id=title.pk, title=title, title_id=title.pk,
            revision=0, status='ACTIVE', document_date=purchase.date, category_snapshot={},
            description=f'NF {purchase.document} / {purchase.series} · {label} integral')


def selected_objects(ids, company_id=1):
    manual = Expense.objects.filter(company_id=company_id,pk__in=[pk for pk in ids if pk>0]).select_related('title').order_by('pk')
    return [*manual, *purchase_obligations([-pk for pk in ids if pk<0], company_id)]


def selection(ids, purchase_titles=(), *, company_id=1):
    ids = [*ids, *(-pk for pk in sorted(set(purchase_titles)))]
    if not ids or len(ids)>100 or len(set(ids))!=len(ids):raise ValidationError('Selecione de 1 a 100 obrigações distintas.')
    rows=selected_objects(ids, company_id)
    if len(rows)!=len(ids):raise ValidationError('Uma das obrigações selecionadas não existe.')
    for obj in rows:
        if obj.status!='ACTIVE' or not obj.title_id or obj.title.status!='OPEN' or obj.title.remaining<=0:
            raise ValidationError(f'Despesa {obj.pk}: selecione somente despesas com saldo pendente.')
    return rows


def preview_rows(rows):
    return [dict(id=obj.pk,revision=obj.revision,title_id=obj.title_id,title_revision=obj.title.revision,
                 principal=str(obj.title.remaining)) for obj in rows]


@transaction.atomic
def settle_batch(*,actor,key,rows,account_id,date,company_id=1):
    check_access(actor, company_id);domain_lock()
    try:key=UUID(str(key))
    except (TypeError,ValueError):raise ValidationError('Identificador do lote inválido.')
    if not FinancialAccount.objects.filter(company_id=company_id,pk=account_id).exists():raise ValidationError('Conta não encontrada. Confira o lote novamente.')
    ids=[r['id'] for r in rows]
    if not ids or len(ids)>100 or len(set(ids))!=len(ids):raise ValidationError('Lote inválido.')
    objects={obj.pk:obj for obj in selected_objects(ids, company_id)}
    if len(objects)!=len(ids):raise ValidationError('Uma das despesas não existe mais. Confira novamente.')
    operations=[]
    for row in sorted(rows,key=lambda r:r['id']):
        obj=objects[row['id']]
        if obj.status!='ACTIVE' or obj.revision!=row['revision'] or obj.title_id!=row['title_id']:
            raise ValidationError('Uma despesa mudou após a conferência. Selecione novamente.')
        operations.append(settle(actor=actor,company_id=company_id,key=uuid5(key,f'expense:{obj.pk}'),title_id=obj.title_id,
            account_id=account_id,date=date,principal=Decimal(row['principal']),interest=Decimal(0),
            discount=Decimal(0),actual=Decimal(row['principal']),revision=row['title_revision']))
    return operations
