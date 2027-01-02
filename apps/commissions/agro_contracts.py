"""Versioned conditions for a confirmed Agro plan. The original rule can serve many sales."""
from dataclasses import dataclass, replace
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, Sum
from django.utils import timezone

from apps.core.services import audit
from apps.finance.models import FinancialOperation
from apps.inventory.services import domain_lock, number, _fingerprint
from apps.sales.installments import normalize_terms
from . import agro
from .models import AgroPlan, AgroPlanRevision
from .services import CENT, ZERO, reason_check, write_sale_cost


@dataclass(frozen=True)
class Contract:
    basis: str
    percent: Decimal
    fixed_total: Decimal | None
    terms: list
    revision: int = 0
    adjusted: bool = False


def with_conditions(plans, end=None):
    revisions = AgroPlanRevision.objects.order_by('-revision')
    if end is not None:
        revisions = revisions.filter(created_at__date__lte=end)
    return plans.prefetch_related(Prefetch('revisions', queryset=revisions[:1], to_attr='at_cutoff'))


def conditions(plan):
    if hasattr(plan, 'at_cutoff'):
        latest = next(iter(plan.at_cutoff), None)
    else:
        latest = plan.revisions.order_by('-revision').first()
    if latest:
        state = latest.after
        fixed = state['fixed_total']
        return Contract(plan.rule.basis, Decimal(state['percent']), Decimal(fixed) if fixed is not None else None,
                        state['terms'], latest.revision, state['adjusted'])
    if plan.assigned_at:
        return Contract(plan.rule.basis, plan.rule.percent, plan.rule.fixed_total, plan.assigned_terms)
    # Preserve the legacy tie-break for installments due on the same day.
    terms = sorted(plan.sale.commission_installments, key=lambda t: (t['due_date'], Decimal(t['amount'])))
    return Contract(plan.rule.basis, plan.rule.percent, plan.rule.fixed_total, terms)


def schedule(sale, contract):
    face = sale.products_amount - sale.discount + sale.shipping_received
    terms = contract.terms or [dict(due_date=str(sale.date), amount=str(face))]
    return [dict(row, installment_id=n) for n, row in enumerate(terms, 1)]


def receipts(sale):
    rows = FinancialOperation.objects.filter(company_id=2, title__company_id=2, title__sale=sale,
        title__source='sale', kind='SETTLEMENT', status='POSTED', reversal__isnull=True)
    reserved = rows.aggregate(v=Sum('principal'))['v'] or ZERO
    realized = rows.filter(date__lte=timezone.localdate()).aggregate(v=Sum('principal'))['v'] or ZERO
    return realized, reserved


def allocated(terms, principal):
    parts = []
    for term in terms:
        parts.append(min(Decimal(term['amount']), principal))
        principal -= parts[-1]
    return parts


def reprogram(sale, current, rows, realized, reserved):
    original = schedule(sale, current)
    if [r.get('installment_id') for r in rows] != [r['installment_id'] for r in original]:
        raise ValidationError('Preserve as parcelas existentes e a numeração original.')
    face = sale.products_amount - sale.discount + sale.shipping_received
    terms = normalize_terms(rows, sale.date, face)
    if any(a['due_date'] > b['due_date'] for a, b in zip(terms, terms[1:])):
        raise ValidationError('Informe os vencimentos em ordem cronológica.')
    # Agro applies principal in order. Do not move receipts from one installment to another.
    for amount in (realized, reserved):
        if allocated(original, amount) != allocated(terms, amount):
            raise ValidationError('Preserve o principal já recebido ou reservado em cada parcela.')
    if terms == [{k: row[k] for k in ('amount', 'due_date')} for row in original]:
        raise ValidationError('Nenhuma alteração nas parcelas.')
    return replace(current, terms=terms)


def snapshot(sale, contract, realized, amount):
    return dict(percent=str(contract.percent),
        fixed_total=str(contract.fixed_total) if contract.fixed_total is not None else None,
        adjusted=contract.adjusted, terms=contract.terms, basis=contract.basis, commission=str(amount),
        principal=str(realized), released=str(agro.release(sale, realized, contract.basis, terms=contract.terms)))


@transaction.atomic
def revise(actor, plan_id, *, key, revision, sale_revision, reason, rows=None, rate=None, override_total=None):
    agro.manage(actor)
    domain_lock()
    kind = 'SCHEDULE' if rows is not None else 'ADJUST'
    if rows is not None:
        reason = reason.strip() or 'Cronograma de comissão atualizado.'
    reason = reason_check(reason)
    fingerprint = _fingerprint([actor.pk, plan_id, kind, revision, sale_revision, reason, rows, rate, override_total])
    prior = AgroPlanRevision.objects.filter(key=key).first()
    if prior:
        if prior.fingerprint != fingerprint:
            raise ValidationError('Envio já utilizado com outros dados.')
        return prior
    plan = AgroPlan.objects.select_related('sale', 'rule').select_for_update(
        of=('self', 'sale')).get(pk=plan_id, sale__company_id=2)
    sale, current = plan.sale, plan.contract
    if sale.status != 'CONFIRMED' or sale.revision != sale_revision or current.revision != revision:
        raise ValidationError('Venda ou plano alterado ou cancelado. Reabra a página.')
    realized, reserved = receipts(sale)
    before = snapshot(sale, current, realized, sale.commission)
    if rows is not None:
        updated = reprogram(sale, current, rows, realized, reserved)
    else:
        percent = number(rate, Decimal('0.0001'), zero=True)
        if percent > 100:
            raise ValidationError('Percentual acima de 100%.')
        fixed = number(override_total, CENT, zero=True) if override_total is not None else None
        if (percent, fixed) == (current.percent, current.fixed_total):
            raise ValidationError('Nenhuma alteração nas condições.')
        updated = replace(current, percent=percent, fixed_total=fixed, adjusted=True)
        write_sale_cost(sale, actor, agro.calculate(sale, updated), reason, trigger='PLAN')
    after = snapshot(sale, updated, realized, sale.commission)
    change = AgroPlanRevision.objects.create(plan=plan, revision=revision + 1, sale_revision=sale_revision,
        key=key, kind=kind, fingerprint=fingerprint, actor=actor, reason=reason, before=before, after=after)
    from .agro_obligations import reconcile_sale
    reconcile_sale(sale, actor, reason)
    audit(actor, plan, 'agro_commission_revision', before,
          dict(after, company_id=2, revision=change.revision, reason=reason, kind=kind, sale_id=sale.pk))
    return change


@transaction.atomic
def check_history(actor, partner=None):
    """Independently allocate profit shares and compare each plan with the sale and ledger."""
    from collections import defaultdict
    from apps.accounts.access import master
    from apps.sales.models import SaleTaxRevision
    from .models import AgroPartner
    from .services import rounded

    master(actor)
    agro.manage(actor)
    domain_lock()
    people = [partner] if partner else AgroPartner.objects.all()
    states = agro.positions(people, details=True)
    taxes = defaultdict(list)
    for sale_id, pk in SaleTaxRevision.objects.filter(company_id=2, sale__company_id=2,
            sale__agro_plan__rule__partner_id__in=states).values_list('sale_id', 'pk').order_by('pk'):
        taxes[sale_id].append(pk)
    findings, fixed = [], []
    count = 0
    for state in states.values():
        for row in state['rows']:
            sale, contract = row['sale'], row['contract']
            if sale.status != 'CONFIRMED' or contract.basis != 'PROFIT':
                continue
            count += 1
            expected = agro.calculate(sale, contract)
            issues = []
            if contract.fixed_total is not None:
                fixed.append(row)
            if expected != sale.commission:
                issues.append('Comissão na venda')
            parts = agro.effective_terms(sale, contract.terms)
            principal = row['principal']
            target = previous = ZERO
            for index, (_, amount) in enumerate(parts, 1):
                cumulative = rounded(expected * index / len(parts))
                applied = min(principal, amount)
                target += rounded((cumulative - previous) * applied / amount)
                principal -= applied
                previous = cumulative
            if not parts or previous != expected:
                issues.append('Rateio das parcelas')
            if target != row['credit']:
                issues.append('Liberação por recebimento')
            if issues:
                findings.append(dict(row, expected=expected, issues=', '.join(issues)))
            audit(actor, row['plan'], 'agro_commission_history_check', after=dict(
                company_id=2, sale_id=sale.pk, revision=contract.revision, expected=str(expected),
                commission=str(sale.commission), manual=contract.fixed_total is not None,
                principal=str(row['principal']), released=str(row['credit']), expected_release=str(target),
                tax_revisions=taxes[sale.pk], issues=issues))
    return dict(count=count, findings=findings, fixed=fixed, automatic=count-len(fixed), partner=partner)
