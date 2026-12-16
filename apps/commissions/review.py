"""Compare confirmed profit contracts with current sale economics without posting."""

from django.db import transaction

from apps.accounts.access import master
from apps.core.services import audit
from apps.inventory.services import domain_lock
from .selectors import plans
from .services import commission_base, manage, rounded, ZERO


@transaction.atomic
def check_history(actor, payee=None):
    from apps.finance.services import require_payment_context
    require_payment_context(actor, 1)
    master(actor)
    manage(actor)
    domain_lock()
    rows = plans(actor).filter(basis='PROFIT', sale__status='CONFIRMED', cancelled=False)
    if payee:
        rows = rows.filter(payee=payee)
    findings = []
    fixed = []
    count = 0
    for plan in rows.prefetch_related('sale__tax_revisions').iterator(chunk_size=200):
        count += 1
        base = commission_base(plan.sale, 'PROFIT')
        expected = (plan.override_total if plan.override_total is not None
                    else rounded(base * plan.rate / 100))
        if plan.override_total is not None:
            fixed.append(plan)
        reasons = []
        if plan.base != base:
            reasons.append('Base de lucro')
        if plan.total != expected:
            reasons.append('Comissão do plano')
        if plan.sale.commission != expected:
            reasons.append('Comissão na venda')
        parts = list(plan.installments.all())
        allocated = ZERO
        for index, part in enumerate(parts, 1):
            cumulative = rounded(expected * index / len(parts))
            forecast = cumulative - allocated
            allocated = cumulative
            events = list(part.entries.all())
            received = sum((e.received for e in events), ZERO)
            target = rounded(forecast * received / part.amount)
            if part.forecast != forecast or sum((e.released for e in events), ZERO) != target:
                reasons.append(f'Parcela {part.number}')
        if not parts:
            reasons.append('Sem parcelas')
        if reasons:
            findings.append((plan, expected, ', '.join(reasons)))
        audit(actor, plan, 'commission_history_check', after={
            'base': str(base), 'expected': str(expected), 'plan': str(plan.total),
            'sale': str(plan.sale.commission), 'manual': plan.override_total is not None,
            'tax_revisions': [r.pk for r in plan.sale.tax_revisions.all()], 'issues': reasons})
    return count, findings, fixed
