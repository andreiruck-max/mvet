"""Audited management classification, independent of the purchase contract."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.access import master
from apps.core.models import Company
from apps.core.services import audit
from apps.expenses.services import category_path
from apps.inventory.services import domain_lock
from .models import PurchaseExpenseClassification, PurchaseItem


def editable_items(company_id=1):
    return PurchaseItem.objects.select_related('purchase','expense_override').filter(
        company_id=company_id, purchase__company_id=company_id, moves_stock=False, purchase__status__in=('ORDERED','RECEIVED'))


def classification(item):
    override = getattr(item,'expense_override',None)
    return dict(category=override.category_id if override else item.category_id,
                competence=override.competence if override else item.expense_date or item.purchase.date,
                revision=override.revision if override else 0)


def validate_competence(value, company_id=1):
    if value and value < Company.objects.get(pk=company_id).cutover_date:
        raise ValidationError('A competência da despesa deve respeitar a data de corte.')


@transaction.atomic
def correct(*, actor, item_id, category, competence, revision, reason, company_id=1):
    master(actor)
    scope = getattr(actor, '_mvet_company_scope', None)
    if (company_id not in (1, 2) or (not scope and company_id != 1)
            or (scope and (scope.group or scope.company_ids != (company_id,)))):
        raise PermissionDenied
    domain_lock()
    item = editable_items(company_id).select_for_update(of=('self',)).filter(pk=item_id).first()
    if not item:
        raise ValidationError('Selecione um item sem estoque de compra confirmada ou recebida.')
    current = classification(item)
    if current['revision'] != revision:
        raise ValidationError('Classificação alterada em outra sessão. Reabra a correção.')
    if not reason.strip() or len(reason)>500:
        raise ValidationError('Informe o motivo em até 500 caracteres.')
    validate_competence(competence, company_id)
    if company_id == 2 and (not competence or not category or category.nature not in ('OPERATING','FINANCIAL','UNCLASSIFIED')):
        raise ValidationError('Informe a categoria de despesa e a competência da Agro.')
    if category and (category.company_id != item.company_id or not category.postable or category.nature in ('REVENUE','DEPRECIATION','GROUP')):
        raise ValidationError('Categoria inválida para item sem estoque.')
    snapshot = category_path(category, expense=False, company_id=company_id) if category else {}
    previous = getattr(item,'expense_override',None)
    before = dict(category=current['category'],competence=str(current['competence']),
                  snapshot=previous.snapshot if previous else item.category_snapshot)
    PurchaseExpenseClassification.objects.update_or_create(item=item, defaults=dict(
        company_id=item.company_id,category=category,snapshot=snapshot,competence=competence,revision=revision+1))
    audit(actor,item,'purchase_expense_classification',before,dict(category=category.pk if category else None,
          competence=str(competence),snapshot=snapshot,reason=reason.strip()))
