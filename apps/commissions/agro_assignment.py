"""Attach the first Agro commission plan after sale confirmation, without replaying the sale."""
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.accounts.company_access import has_company_permission
from apps.core.services import audit
from apps.inventory.services import domain_lock, number, _fingerprint
from apps.sales.installments import normalize_terms
from apps.sales.models import Sale
from . import agro, agro_registry
from .agro_obligations import reconcile_sale
from .forms import PlanForm
from .models import AgroPartner, AgroPlan, AgroProfile, AgroRule
from .services import CENT, ZERO, reason_check, write_sale_cost


SALT = 'commissions.agro.assignment'


def candidates():
    return Sale.objects.filter(company_id=2, status='CONFIRMED', agro_plan__isnull=True)


def people():
    return AgroPartner.objects.filter(profile__active=True).select_related('profile').order_by('name')


def version():
    default = agro_registry.current_default()
    return _fingerprint([default.pk if default else None,
                         list(people().order_by('pk').values_list('pk', 'profile__revision'))])


class AssignmentForm(PlanForm):
    target = forms.CharField(widget=forms.HiddenInput)
    sale = forms.ModelChoiceField(queryset=Sale.objects.none(), widget=forms.HiddenInput)
    payee = forms.ModelChoiceField(label='Comissionado da Agro', queryset=AgroPartner.objects.none())

    def __init__(self, *args, sale, customers, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['sale'].queryset = Sale.objects.filter(company_id=2, pk=sale.pk)
        self.fields['payee'].queryset = people()
        if not customers:
            self.fields.pop('customer')

    def clean(self):
        try:
            return super().clean()
        except OverflowError:
            raise ValidationError('Confira as datas das parcelas.')


@transaction.atomic
def assign(actor, sale_id, *, key, revision, registry, partner_id, rate, override_total, installments,
           reason, customer=''):
    agro.manage(actor)
    domain_lock()
    agro.manage(actor)
    if customer and not has_company_permission(actor, 2, 'core.view_sales'):
        raise ValidationError('Reabra a venda para conferir as permissões.')
    reason = reason_check(reason)
    fingerprint = _fingerprint([actor.pk, sale_id, revision, registry, partner_id, rate, override_total,
                                installments, reason, customer])
    prior = AgroPlan.objects.filter(assignment_key=key, sale__company_id=2).first()
    if prior:
        if prior.assignment_fingerprint != fingerprint:
            raise ValidationError('Envio já utilizado com outros dados.')
        return prior
    sale = Sale.objects.select_for_update().filter(pk=sale_id, company_id=2, status='CONFIRMED').first()
    if not sale or sale.revision != revision or AgroPlan.objects.filter(sale=sale).exists():
        raise ValidationError('Venda alterada, indisponível ou já vinculada. Reabra a página.')
    if not sale.channel_id or sale.channel.company_id != 2:
        raise ValidationError('Confira o canal de venda da Agro antes de criar o plano.')
    profile = AgroProfile.objects.select_for_update().filter(partner_id=partner_id, active=True).first()
    if not profile or registry != version():
        raise ValidationError('Cadastro ou percentual alterado. Reabra a página.')
    face = sale.products_amount - sale.discount + sale.shipping_received
    if not installments or face <= 0:
        raise ValidationError('Confira o valor da venda e informe de 1 a 60 parcelas.')
    terms = normalize_terms([dict(due_date=due, amount=amount) for due, amount in installments], sale.date, face)
    terms.sort(key=lambda part: part['due_date'])
    if override_total is not None:
        override_total = number(override_total, CENT, zero=True)
        percent, source = ZERO, 'FIXED'
    elif rate is not None:
        percent, source = number(rate, Decimal('0.0001'), zero=True), 'MANUAL'
        if percent > 100:
            raise ValidationError('Percentual acima de 100%.')
    else:
        percent, source = agro_registry.rate_for(profile, agro_registry.current_default())
    rule = AgroRule.objects.create(channel_id=sale.channel_id, partner_id=partner_id, actor=actor,
        basis=profile.basis, source=source, percent=percent, fixed_total=override_total)
    previous = sale.commission
    assigned_at = timezone.now()
    write_sale_cost(sale, actor, agro.calculate(sale, rule), reason, trigger='PLAN')
    plan = AgroPlan.objects.create(sale=sale, rule=rule, original=sale.commission, assigned_at=assigned_at,
        assignment_key=key, assignment_fingerprint=fingerprint, assigned_terms=terms, assigned_customer=customer)
    reconcile_sale(sale, actor, reason)
    audit(actor, plan, 'agro_commission_assignment', {'commission': str(previous)}, {
        'company_id': 2, 'sale': sale.pk, 'rule': rule.pk, 'partner': partner_id, 'source': source,
        'amount': str(sale.commission), 'reason': reason, 'revision': sale.revision})
    return plan


@login_required
@never_cache
@require_GET
def select_sale(request):
    agro.manage(request.user)
    sales = candidates().order_by('-date', '-pk')
    customers = has_company_permission(request.user, 2, 'core.view_sales')
    term = request.GET.get('q', '').strip()
    if term:
        match = Q(invoice_number__icontains=term)
        if term.isdecimal() and len(term) <= 18:
            match |= Q(pk=int(term))
        if customers:
            match |= Q(customer_name__icontains=term)
        sales = sales.filter(match)
    return render(request, 'commissions/agro_select_sale.html', {
        'page': Paginator(sales, 50).get_page(request.GET.get('page')), 'customers': customers, 'q': term})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def create(request, sale_id):
    actor = request.user
    agro.manage(actor)
    if sale_id > 2**63 - 1:
        raise Http404
    customers = has_company_permission(actor, 2, 'core.view_sales')
    submitted = request.method == 'POST'
    if submitted:
        try:
            token = signing.loads(request.POST.get('target', ''), salt=SALT)
        except signing.BadSignature:
            token = {}
        if (len(request.POST.getlist('payee')) != 1
                or any(len(request.POST.getlist(field)) > 1 for field in AssignmentForm.base_fields)
                or request.POST.getlist('sales_company') != ['2'] or len(request.POST.getlist('target')) != 1
                or request.POST.getlist('sale') != [str(sale_id)] or token.get('sale') != sale_id
                or token.get('actor') != actor.pk or request.POST.getlist('key') != [token.get('key')]):
            return HttpResponse('Reabra a venda da Agro e confira a empresa.', status=409)
        sale = get_object_or_404(Sale, company_id=2, pk=sale_id)
        initial = {}
    else:
        sale = get_object_or_404(candidates(), pk=sale_id)
        key = str(uuid4())
        token = dict(sale=sale.pk, revision=sale.revision, actor=actor.pk, key=key, registry=version())
        initial = dict(sale=sale.pk, key=key, target=signing.dumps(token, salt=SALT),
                       customer=sale.customer_name, first_date=sale.date)
        choice = agro_registry.choice_for(sale)
        if sale.commission or (choice and choice.fixed_total is not None):
            initial['override_total'] = sale.commission
        if sale.commission_installments:
            parts = agro.effective_terms(sale, sorted(sale.commission_installments,
                key=lambda term: (term['due_date'], Decimal(term['amount']))))
            initial['schedule'] = '\n'.join(f'{due:%d/%m/%Y};{amount:.2f}' for due, amount in parts)
    form = AssignmentForm(request.POST if submitted else None, initial=initial, sale=sale, customers=customers)
    if submitted and form.is_valid():
        d = form.cleaned_data
        try:
            plan = assign(actor, sale_id, key=d['key'], revision=token['revision'], registry=token['registry'],
                          partner_id=d['payee'].pk, rate=d['rate'], override_total=d['override_total'],
                          installments=d['installments'], reason=d['reason'], customer=d.get('customer', ''))
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
        else:
            messages.success(request, 'Plano vinculado à venda da Agro.')
            return redirect('agro_commission_detail', pk=plan.pk)
    return render(request, 'commissions/agro_assign.html', {
        'sale': sale, 'face': sale.products_amount - sale.discount + sale.shipping_received, 'form': form})
