"""Company registry and audited laboratory activation."""
import re
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from apps.accounts.access import master
from .models import Company, AuditLog
from .services import audit


class CompanyRegistryForm(forms.Form):
    name = forms.CharField(label="Razão social", max_length=180)
    trade_name = forms.CharField(label="Nome fantasia", max_length=180, required=False)
    cnpj = forms.CharField(label="CNPJ (preencher quando disponível)", max_length=18, required=False)
    purchase_credit_policy = Company._meta.get_field("purchase_credit_policy").formfield()
    revision = forms.IntegerField(widget=forms.HiddenInput, initial=0)

    def clean_cnpj(self):
        value = self.cleaned_data['cnpj'].strip()
        if value and not re.fullmatch(r'[0-9./-]+', value):
            raise ValidationError('CNPJ deve conter apenas dígitos e separadores usuais.')
        value = re.sub(r'[./-]', '', value)
        if value and len(value) != 14:
            raise ValidationError('Informe 14 dígitos para o CNPJ.')
        return value or None


@transaction.atomic
def save_company(*, actor, company_id=None, name, trade_name='', cnpj=None, revision=0, purchase_credit_policy=None):
    master(actor)
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is not None and scope.group:
        raise PermissionDenied('O Grupo permite apenas consulta.')
    company = (Company.objects.select_for_update().get(pk=company_id)
               if company_id is not None else Company(active=False))
    if company.revision != revision:
        raise ValidationError('Cadastro alterado por outra sessão. Reabra a tela.')
    if company.cnpj and company.cnpj != cnpj:
        raise ValidationError('O CNPJ identifica a empresa e não pode ser trocado por esta tela.')
    before = {k: getattr(company, k) for k in ('name', 'trade_name', 'cnpj', 'active', 'revision', 'purchase_credit_policy')}
    company.name, company.trade_name, company.cnpj = name, trade_name, cnpj or None
    if purchase_credit_policy is not None:
        company.purchase_credit_policy = purchase_credit_policy.strip()
    company.revision += 1
    company.full_clean()
    company.save()
    audit(actor, company, 'company_registry_saved', before,
          {k: getattr(company, k) for k in before})
    return company


class CompanyActivationForm(forms.Form):
    active = forms.TypedChoiceField(choices=(('1', 'Ativar'), ('0', 'Desativar')),
                                    coerce=lambda value: value == '1')
    revision = forms.IntegerField(min_value=0)


@transaction.atomic
def set_agro_active(*, actor, active, revision):
    master(actor)
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise PermissionDenied
    scope = getattr(actor, '_mvet_company_scope', None)
    if scope is not None:
        scope.require_operation()
    from apps.inventory.services import domain_lock
    domain_lock()
    company = Company.objects.select_for_update().get(pk=2)
    if company.active == active:
        return company
    if company.revision != revision:
        raise ValidationError('O cadastro mudou. Reabra a tela antes de alterar a situação.')
    if active and not company.cnpj:
        raise ValidationError('Salve o CNPJ da MVet Agro antes de ativar o contexto.')
    before = {'active': company.active, 'revision': company.revision}
    company.active = active
    company.revision += 1
    company.full_clean()
    company.save(update_fields=['active', 'revision', 'updated_at'])
    audit(actor, company, 'company_activation_changed', before,
          {'active': company.active, 'revision': company.revision})
    return company


@login_required
@require_http_methods(['POST'])
def agro_activation(request):
    master(request.user)
    if request.session.get('company_selection', '1') != '1' or not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise PermissionDenied
    form = CompanyActivationForm(request.POST)
    if form.is_valid():
        try:
            company = set_agro_active(actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Contexto da MVet Agro ativo.' if company.active else 'Contexto da MVet Agro desativado.')
    else:
        messages.error(request, 'Situação ou revisão inválida. Reabra o cadastro.')
    return redirect('company_registry_edit', pk=2)


@login_required
@require_http_methods(['GET', 'POST'])
def registry(request, pk=None):
    master(request.user)
    if request.method == 'POST' and request.session.get('company_selection') == 'group':
        raise PermissionDenied('O Grupo permite apenas consulta.')
    company = get_object_or_404(Company, pk=pk) if pk is not None else None
    form = CompanyRegistryForm(request.POST if request.method == 'POST' else None,
        initial={k: getattr(company, k) for k in ('name', 'trade_name', 'cnpj', 'revision', 'purchase_credit_policy')} if company else None)
    if request.method == 'POST' and form.is_valid():
        try:
            company = save_company(actor=request.user, company_id=pk, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Cadastro salvo.')
            return redirect('company_registry_edit', pk=company.pk)
    history = AuditLog.objects.filter(entity='core.Company', operation__in=['company_registry_saved', 'company_activation_changed'])[:10]
    return render(request, 'core/companies.html', {'form': form, 'selected_company': company,
        'companies': Company.objects.order_by('pk'), 'history': history})
