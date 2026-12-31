"""Agro commissions use the receivable ledger as the single source of receipts."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.services import audit
from apps.finance.models import FinancialOperation
from apps.inventory.services import domain_lock, number
from apps.sales.models import SalesChannel
from apps.sales.tax_access import require_agro_configuration
from .models import AgroPartner, AgroPayment, AgroPlan, AgroRule
from .services import CENT, ZERO, commission_base, reason_check, rounded, write_sale_cost


def manage(actor):
    require_agro_configuration(actor, 'core.manage_commissions')


@transaction.atomic
def configure(actor, channel, name, basis, percent, previous, inherit=False):
    from .agro_registry import channel_rules, current_default, rate_for
    manage(actor)
    domain_lock()
    channel = SalesChannel.objects.select_for_update().get(pk=channel.pk, company_id=2, active=True)
    last = channel_rules().filter(channel=channel).order_by('-pk').first()
    if (last.pk if last else 0) != previous:
        raise ValidationError('Regra alterada. Reabra a configuração.')
    name = ' '.join(name.split())
    if not inherit and (percent is None or bool(name) != bool(percent)):
        raise ValidationError('Informe nome e percentual positivo ou deixe o nome vazio com percentual zero.')
    partner = AgroPartner.objects.filter(name__iexact=name).first() if name else None
    profile = getattr(partner, 'profile', None)
    if profile and not profile.active:
        raise ValidationError('Selecione um comissionado ativo.')
    if inherit:
        if not profile:
            raise ValidationError('Selecione um nome com cadastro completo.')
        basis = profile.basis
        percent, _ = rate_for(profile, current_default())
    if name and not partner:
        partner = AgroPartner.objects.create(name=name)
    if not partner and not last:
        raise ValidationError('Este canal já está sem comissão.')
    rule = AgroRule(channel=channel, partner=partner, basis=basis, percent=percent, actor=actor,
                    source='INHERIT' if inherit else 'CHANNEL')
    rule.full_clean(exclude=['partner'] if not partner else [])
    rule.save()
    audit(actor, rule, 'agro_commission_rule', {'previous': previous}, {
        'company_id': 2, 'partner': rule.partner_id, 'channel': channel.pk,
        'basis': basis, 'rate': str(percent)})
    return rule


def calculate(sale, rule):
    if rule.fixed_total is not None:
        return rule.fixed_total
    return rounded(commission_base(sale, rule.basis) * rule.percent / 100)


def prepare(sale, actor):
    from .agro_registry import resolve
    rule = resolve(sale, actor)
    if not rule or not rule.partner_id:
        return None
    if sale.products_amount - sale.discount + sale.shipping_received <= 0:
        raise ValidationError('Venda com comissão exige valor a receber positivo.')
    sale.commission = calculate(sale, rule)
    return rule


def bind(sale, rule, actor):
    if not rule:
        from .agro_registry import choice_for
        choice = choice_for(sale)
        if choice and choice.fixed_total is not None:
            # Same audited cost-only exception as a subsequent manual correction.
            write_sale_cost(sale, actor, choice.fixed_total, 'Custo fixo sem comissionado na confirmação',
                            trigger='MANUAL_COST')
        return
    plan = AgroPlan.objects.create(rule=rule, sale=sale, original=sale.commission)
    audit(actor, plan, 'agro_commission_plan', {}, {
        'company_id': 2, 'sale': sale.pk, 'rule': rule.pk, 'source': rule.source, 'amount': str(sale.commission)})


def refresh(sale, actor, reason, *, prior_tax, deferred=None):
    plan = AgroPlan.objects.select_related('rule').filter(sale=sale, rule__basis='PROFIT').first()
    if plan and sale.status == 'CONFIRMED':
        write_sale_cost(sale, actor, calculate(sale, plan.contract), reason[:500],
                        trigger='TAX' if prior_tax is not None else 'COST')
        if deferred is None:
            from .agro_obligations import reconcile_sale
            reconcile_sale(sale, actor, reason)
        else:
            deferred[plan.rule.partner_id] = reason


def effective_terms(sale, terms):
    """Keep the approved order. Returns reduce the tail and reversals restore the full face."""
    from datetime import date
    from decimal import Decimal
    remaining = sale.products_amount - sale.discount + sale.shipping_received
    if not terms:
        return [(sale.date, remaining)]
    result = []
    for term in terms:
        if remaining <= 0:
            break
        amount = min(remaining, Decimal(term['amount']))
        result.append((date.fromisoformat(term['due_date']), amount))
        remaining -= amount
    if result and remaining > 0:
        due, value = result[-1]
        result[-1] = (due, value + remaining)
    return result


def release(sale, received, basis, *, terms=None):
    """Allocate cumulative principal in due-date order. Conserve cents at term boundaries."""
    if not received or sale.status != 'CONFIRMED':
        return ZERO
    face = sale.products_amount - sale.discount + sale.shipping_received
    if received >= face:
        return sale.commission
    if basis == 'PRODUCTS':
        return rounded(sale.commission * received / face)
    if terms is None:
        from decimal import Decimal
        terms = sorted(sale.commission_installments, key=lambda t: (t['due_date'], Decimal(t['amount'])))
    terms = effective_terms(sale, terms)
    result = ZERO
    for index, (_, amount) in enumerate(terms, 1):
        target = rounded(sale.commission * index / len(terms))
        if received < amount:
            return result + rounded((target - result) * received / amount)
        result = target
        received -= amount
    return result


def realized_receipts():
    return FinancialOperation.objects.filter(
        company_id=2, title__company_id=2, title__source='sale', title__sale__company_id=2,
        kind='SETTLEMENT', status='POSTED', reversal__isnull=True, date__lte=timezone.localdate())


def plan_rows(plans):
    """Single projection for the partner ledger, review and detail, including revised terms."""
    from .agro_contracts import with_conditions
    plans = plans.filter(sale__company_id=2).select_related(
        'sale', 'rule__channel', 'rule__partner').order_by('-sale__date', '-pk')
    receipts = realized_receipts().filter(title__sale_id__in=plans.order_by().values('sale_id'))
    amounts = dict(receipts.values('title__sale_id').annotate(total=Sum('principal')).order_by().values_list(
        'title__sale_id', 'total'))
    for plan in with_conditions(plans).iterator(chunk_size=500):
        sale = plan.sale
        principal = amounts.get(sale.pk, ZERO)
        current = sale.commission if sale.status == 'CONFIRMED' else ZERO
        contract = plan.contract
        credit = release(sale, principal, contract.basis, terms=contract.terms)
        yield dict(plan=plan, sale=sale, contract=contract, principal=principal, current=current,
                   delta=current-plan.original, credit=credit, pending=current-credit)


def positions(partners, *, details=False):
    """Read all partners in a bounded number of queries, including future and reversed receipts."""
    states = {person.pk: dict(person=person, rows=[], released=ZERO, pending=ZERO, paid=ZERO)
              for person in partners}
    for row in plan_rows(AgroPlan.objects.filter(rule__partner_id__in=states)):
        state = states[row['plan'].rule.partner_id]
        state['released'] += row['credit']
        state['pending'] += row['pending']
        if details:
            state['rows'].append(row)
    paid = AgroPayment.objects.filter(partner_id__in=states).values('partner_id').annotate(total=Sum('amount'))
    for row in paid:
        states[row['partner_id']]['paid'] = row['total']
    for state in states.values():
        state['balance'] = state['released'] - state['paid']
    return states


def statement(partner):
    state = positions([partner], details=True)[partner.pk]
    state['payments'] = AgroPayment.objects.filter(partner=partner).select_related('actor', 'reversal', 'bank_operation', 'title_operation__reversal_of').order_by('-pk')
    return state


@transaction.atomic
def record(actor, partner, key, amount, reason, reverse_id=None, account_id=None, *, operation=None):
    from .agro_obligations import outstanding, reconcile
    manage(actor)
    domain_lock()
    reason = reason_check(reason)
    original = None
    if reverse_id:
        original = AgroPayment.objects.filter(pk=reverse_id, partner=partner, reversal_of=None).first()
        if not original:
            raise ValidationError('Pagamento inválido.')
        if original.title_operation_id and not operation:
            raise ValidationError('Estorne pelo título no Financeiro.')
        amount = -original.amount
    else:
        amount = number(amount, CENT)
    prior = AgroPayment.objects.filter(key=key).first()
    if prior:
        if prior.title_operation_id != getattr(operation, 'pk', None):
            raise ValidationError('Origem de pagamento diferente.')
        linked = getattr(prior, 'bank_operation', None)
        if not reverse_id and (linked.entries.get().account_id if linked else None) != account_id:
            raise ValidationError('Conta diferente do pagamento registrado.')
        if (prior.actor_id, prior.partner_id, prior.amount, prior.reason, prior.reversal_of_id) != (
                actor.pk, partner.pk, amount, reason, reverse_id):
            raise ValidationError('Identificador já utilizado em outra operação.')
        return prior
    if operation and account_id:
        raise ValidationError('A baixa do título já movimenta a conta.')
    if not operation and not original and outstanding(partner).exists():
        raise ValidationError('Registre a baixa pelo título vinculado no Financeiro.')
    if original and hasattr(original, 'reversal'):
        raise ValidationError('Pagamento já estornado.')
    balance = positions([partner])[partner.pk]['balance']
    if not original and amount > balance:
        raise ValidationError('Valor superior ao saldo liberado após compensação.')
    payment = AgroPayment.objects.create(partner=partner, amount=amount, key=key, reason=reason,
                                         actor=actor, reversal_of=original, title_operation=operation)
    from apps.finance.agro_cash import debit
    if original and hasattr(original, 'bank_operation'):
        debit(actor, key, reason, payment=payment, reverse_id=original.bank_operation.pk)
    elif account_id and not original:
        debit(actor, key, reason, payment=payment, account_id=account_id)
    if original or operation:
        reconcile(partner, actor, reason)
    audit(actor, payment, 'agro_commission_payment', {'balance': str(balance)}, {
        'company_id': 2, 'partner': partner.pk, 'amount': str(amount),
        'balance': str(balance-amount), 'reason': reason, 'reversal': reverse_id, 'operation': payment.title_operation_id})
    return payment
