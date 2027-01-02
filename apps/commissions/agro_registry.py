"""Agro defaults and per-sale instructions. Never use the primary payee table."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from apps.accounts.models import UserCompanyAccess
from apps.core.services import audit
from apps.inventory.services import domain_lock, number
from .agro import manage
from .models import AgroDefault, AgroPartner, AgroPlan, AgroProfile, AgroRule, AgroSaleChoice
from .services import CENT, ZERO, reason_check


def employees():
    grants = UserCompanyAccess.objects.filter(company_id=2, active=True).values('user_id')
    return get_user_model().objects.filter(is_active=True, pk__in=grants).order_by('username')


def available():
    return AgroPartner.objects.filter(Q(profile=None) | Q(profile__active=True)).order_by('name')


def current_default():
    return AgroDefault.objects.order_by('-pk').first()


@transaction.atomic
def set_default(actor, previous, percent, reason):
    manage(actor)
    domain_lock()
    old = current_default()
    if (old.pk if old else 0) != previous:
        raise ValidationError('O percentual geral mudou. Reabra a página.')
    value = AgroDefault(actor=actor, percent=percent, reason=reason_check(reason))
    value.full_clean()
    value.save()
    audit(actor, value, 'agro_default', {'previous': previous}, {'company_id': 2, 'percent': str(percent)})
    return value


def snapshot(profile):
    return dict(company_id=2, user=profile.user_id, kind=profile.get_kind_display(), active=profile.active,
                percent=str(profile.percent) if profile.percent is not None else None, revision=profile.revision)


@transaction.atomic
def configure_profile(actor, person, *, name, kind, active, user, percent, revision, reason):
    manage(actor)
    domain_lock()
    reason = reason_check(reason)
    if not person:
        name = ' '.join(name.split())
        if not name or AgroPartner.objects.filter(name__iexact=name).exists():
            raise ValidationError('Informe um nome novo ou abra o cadastro existente.')
        person = AgroPartner(name=name)
        person.full_clean()
        person.save()
    profile = AgroProfile.objects.select_for_update().filter(partner=person).first()
    previous = snapshot(profile) if profile else {}
    if not profile:
        profile = AgroProfile(partner=person, kind=kind)
    if profile.revision != revision:
        raise ValidationError('Cadastro alterado. Reabra a página.')
    if (profile.kind if profile.pk else 'PARTNER_PROFIT') != kind:
        from .agro_obligations import outstanding
        if outstanding(person).exists():
            raise ValidationError('Concilie o título de comissão em aberto antes de trocar a categoria.')
    if user != profile.user:
        if profile.user_id and AgroPlan.objects.filter(rule__partner=person).exists():
            raise ValidationError('Preserve o usuário vinculado ao histórico de comissões.')
        if user and not employees().filter(pk=user.pk).exists():
            raise ValidationError('O funcionário deve ter vínculo ativo com a Agro.')
    profile.user, profile.active = user, active
    profile.kind, profile.percent = kind, percent
    profile.revision += 1
    profile.full_clean()
    profile.save()
    audit(actor, person, 'agro_profile', previous, dict(snapshot(profile), reason=reason))
    return profile


def rate_for(profile, default):
    if profile.percent is not None:
        return profile.percent, 'PAYEE'
    if default:
        return default.percent, 'DEFAULT'
    raise ValidationError('Informe um percentual individual ou configure o padrão geral da Agro.')


def choice_for(sale):
    return sale.agro_choices.order_by('-revision').first() if sale.pk else None


def save_choice(sale, actor, partner=None, fixed=None):
    if sale.company_id != 2 or sale.status != 'DRAFT':
        raise ValidationError('Seleção disponível apenas em rascunhos da Agro.')
    if partner and not available().filter(pk=partner.pk).exists():
        raise ValidationError('Selecione um comissionado ativo da Agro.')
    if fixed is not None:
        fixed = number(fixed, CENT, zero=True)
    old = choice_for(sale)
    if not old and not partner and fixed is None:
        return
    selection = AgroSaleChoice.objects.create(sale=sale, revision=sale.revision, actor=actor,
                                               partner=partner, fixed_total=fixed)
    audit(actor, selection, 'agro_sale_choice', {'previous': old.pk if old else None}, {
        'company_id': 2, 'sale': sale.pk, 'partner': selection.partner_id,
        'fixed': str(fixed) if fixed is not None else None})


def channel_rules():
    return AgroRule.objects.filter(source__in=['CHANNEL', 'INHERIT'])


def resolve(sale, actor):
    """Freeze the terms at confirmation without making a sale-specific rule the channel default."""
    rule = channel_rules().filter(channel=sale.channel).select_related('partner').order_by('-pk').first()
    choice = choice_for(sale)
    explicit = choice and choice.partner_id
    partner = choice.partner if explicit else rule.partner if rule else None
    fixed = choice.fixed_total if choice else None
    if not partner:
        return None
    profile = AgroProfile.objects.filter(partner=partner).first()
    if profile and not profile.active:
        raise ValidationError('Comissionado inativo. Revise a seleção ou a regra do canal.')
    if not explicit and rule.source == 'CHANNEL' and fixed is None:
        return rule
    if explicit or rule.source == 'INHERIT':
        if not profile:
            raise ValidationError('Complete o cadastro do comissionado antes de selecioná-lo diretamente.')
        basis = profile.basis
        if fixed is None:
            percent, source = rate_for(profile, current_default())
    else:
        basis = rule.basis
    if fixed is not None:
        percent, source = ZERO, 'FIXED'
    return AgroRule.objects.create(channel=sale.channel, partner=partner, basis=basis, percent=percent,
                                   fixed_total=fixed, source=source, actor=actor)
