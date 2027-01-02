from django.db import transaction
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.sales.models import SalesChannel, SaleCorrection

from . import agro, agro_registry
from .agro_forms import DefaultForm, LedgerFilter, ProfileForm
from .models import AgroDefault, AgroPartner, AgroRule


class RuleForm(forms.Form):
    previous = forms.IntegerField(widget=forms.HiddenInput)
    name = forms.CharField(label='Comissionado', max_length=180, required=False,
                           widget=forms.TextInput(attrs={'list': 'partners'}))
    basis = forms.ChoiceField(label='Base de cálculo', choices=AgroRule._meta.get_field('basis').choices)
    inherit = forms.BooleanField(label='Usar a base e o percentual do cadastro nas próximas vendas', required=False)
    percent = forms.DecimalField(label='Percentual específico do canal (%)', required=False, max_digits=7, decimal_places=4, min_value=0, max_value=100)


class PaymentForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    amount = forms.DecimalField(label='Valor pago (R$)', decimal_places=2, max_digits=18)
    reason = forms.CharField(label='Referência do pagamento', max_length=500)


class UndoForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    reverse_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    reason = forms.CharField(label='Motivo do estorno', max_length=500)


def stale(request):
    if request.method == 'POST' and request.POST.getlist('sales_company') != ['2']:
        return HttpResponse('Reabra a página e confira a empresa.', status=409)


def filter_rows(request, state):
    form = LedgerFilter(request.GET)
    state['filters'] = form
    state['rows'] = Paginator(form.apply(state['rows']), 40).get_page(request.GET.get('page'))


@login_required
@never_cache
@require_GET
def mine(request):
    from apps.sales.tax_access import require_agro_configuration
    require_agro_configuration(request.user, 'core.view_own_commissions')
    person = get_object_or_404(AgroPartner, profile__user=request.user, profile__active=True)
    state = agro.statement(person)
    filter_rows(request, state)
    for row in state['rows']:
        row['terms'] = agro.effective_terms(row['sale'], row['contract'].terms) if row['sale'].status == 'CONFIRMED' else []
    return render(request, 'commissions/agro_mine.html', state)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def settings(request, pk=None):
    from apps.core.models import AuditLog
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    person = get_object_or_404(AgroPartner, pk=pk) if pk else None
    current = agro_registry.current_default()
    submitted = request.POST if request.method == 'POST' else None
    general = submitted is not None and submitted.get('action') == 'default'
    default = DefaultForm(submitted if general else None, prefix='general', initial={
        'previous': current.pk if current else 0, 'percent': current.percent if current else None})
    form = ProfileForm(None if general else submitted, person)
    chosen = default if general else form
    if submitted is not None and chosen.is_valid():
        try:
            if general:
                agro_registry.set_default(request.user, **default.cleaned_data)
            else:
                agro_registry.configure_profile(request.user, person, **form.cleaned_data)
        except ValidationError as exc:
            chosen.add_error(None, ' '.join(exc.messages))
        else:
            messages.success(request, 'Configuração salva. As vendas já confirmadas preservam suas condições.')
            return redirect('agro_commissions')
    history = AuditLog.objects.filter(entity=AgroPartner._meta.label, entity_id=str(pk),
                                      operation='agro_profile').select_related('actor') if person else []
    return render(request, 'commissions/agro_settings.html', dict(
        form=form, person=person, default=default, history=history,
        rates=AgroDefault.objects.select_related('actor').order_by('-pk')))


@login_required
@never_cache
@require_GET
def index(request):
    agro.manage(request.user)
    latest = {}
    general = agro_registry.current_default()
    for rule in agro_registry.channel_rules().select_related('partner__profile').order_by('-pk'):
        if rule.channel_id in latest:
            continue
        profile = getattr(rule.partner, 'profile', None)
        if rule.source == 'INHERIT' and profile:
            rule.basis = profile.basis
            rule.percent = profile.percent if profile.percent is not None else general.percent if general else None
        latest.setdefault(rule.channel_id, rule)
    channels = [(c, latest.get(c.pk)) for c in SalesChannel.objects.filter(company_id=2, active=True)]
    partners = agro.positions(AgroPartner.objects.select_related('profile').order_by('name')).values()
    totals = {key: sum(row[key] for row in partners) for key in ('paid', 'released', 'pending')}
    totals['due'] = sum(row['balance'] for row in partners if row['balance'] > 0)
    totals['debt'] = -sum(row['balance'] for row in partners if row['balance'] < 0)
    return render(request, 'commissions/agro.html', dict(channels=channels, partners=partners,
                                                        general=general, totals=totals))


@login_required
@require_http_methods(['GET', 'POST'])
def channel(request, pk):
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    obj = get_object_or_404(SalesChannel, pk=pk, company_id=2, active=True)
    history = agro_registry.channel_rules().filter(channel=obj).select_related('partner', 'actor').order_by('-pk')
    last = history.first()
    form = RuleForm(request.POST or None, initial={
        'previous': last.pk if last else 0, 'name': last.partner.name if last and last.partner else '',
        'inherit': bool(last and last.source == 'INHERIT'),
        'basis': last.basis if last else 'PRODUCTS', 'percent': last.percent if last else 0})
    if request.method == 'POST' and form.is_valid():
        try:
            agro.configure(request.user, obj, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
        else:
            messages.success(request, 'Regra salva para as próximas confirmações.')
            return redirect('agro_commissions')
    return render(request, 'commissions/agro_channel.html', {
        'channel': obj, 'history': history, 'form': form, 'partners': agro_registry.available()})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def partner(request, pk):
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    obj = get_object_or_404(AgroPartner, pk=pk)
    from apps.accounts.company_access import has_company_permission
    from apps.finance.models import FinancialAccount
    can_bank = all(has_company_permission(request.user, 2, 'core.' + code)
                   for code in ('view_finance', 'operate_finance', 'pay_titles'))
    accounts = FinancialAccount.objects.filter(company_id=2, active=True) if can_bank else []
    if request.method == 'POST':
        if any(len(request.POST.getlist(field)) > 1 for field in
               ('action', 'key', 'amount', 'bank_account', 'reverse_id', 'reason')):
            return HttpResponse('Confira o pagamento e envie cada campo uma única vez.', status=409)
        undo = request.POST.get('action') == 'undo'
        form = (UndoForm if undo else PaymentForm)(request.POST)
        if form.is_valid() and request.POST.get('action') in ('pay', 'undo'):
            try:
                data = form.cleaned_data
                account = request.POST.get('bank_account')
                if account and (undo or not can_bank or not account.isdecimal() or len(account) > 18
                                or not accounts.filter(pk=int(account)).exists()):
                    raise ValidationError('Conta indisponível para pagamento.')
                agro.record(request.user, obj, data['key'], data.get('amount'), data['reason'],
                            data.get('reverse_id'), int(account) if account else None)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Estorno registrado.' if undo else 'Pagamento registrado.')
        else:
            messages.error(request, 'Confira o valor e a referência da operação.')
        return redirect('agro_commission_partner', pk=pk)
    from .agro_obligations import outstanding, partners
    state = agro.statement(obj)
    title = outstanding(obj).first()
    state['linked'] = bool(title)
    state['payable'] = title if can_bank else None
    state['can_reverse_bank'] = all(has_company_permission(request.user, 2, 'core.' + code)
                                    for code in ('view_finance', 'operate_finance', 'reverse_finance'))
    state['can_link'] = request.user.is_superuser and (state['linked'] or partners().filter(pk=pk).exists())
    filter_rows(request, state)
    changes = {}
    for correction in SaleCorrection.objects.filter(
            company_id=2, sale_id__in=[row['sale'].pk for row in state['rows']]).order_by('-pk'):
        changes.setdefault(correction.sale_id, []).append(correction)
    for row in state['rows']:
        row['changes'] = changes.get(row['sale'].pk, [])
    for payment in state['payments']:
        payment.undo_key = uuid4()
    return render(request, 'commissions/agro_partner.html', dict(state, form=PaymentForm(), accounts=accounts))


@login_required
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def closing(request, pk):
    from datetime import date
    from django.utils import timezone
    from .agro_closing import report
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    partner = get_object_or_404(AgroPartner, pk=pk)
    current = timezone.localdate().replace(day=1)
    close = request.method == 'POST'
    value = request.POST.get('month', '') if close else request.GET.get('month', current.strftime('%Y-%m'))
    try:
        month = date.fromisoformat(value + '-01')
        snapshot, saved = report(request.user, partner, month, close=close)
    except (ValidationError, ValueError) as exc:
        messages.error(request, ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Mês inválido.')
        return redirect('agro_commission_closing', pk=pk)
    if not close and "export" in request.GET:
        from .agro_statements import download
        return download(request, partner, month, snapshot, saved)
    if close:
        from django.urls import reverse
        return redirect(reverse('agro_commission_closing', args=[pk]) + '?month=' + month.strftime('%Y-%m'))
    return render(request, 'commissions/agro_closing.html', dict(
        partner=partner, summary=snapshot, saved=saved, month=month,
        can_close=month < current and not saved, history=partner.closings.order_by('-month')))


@login_required
@require_GET
def group(request):
    from datetime import date
    from django.core.exceptions import PermissionDenied
    from django.db import transaction
    from django.utils import timezone
    from apps.accounts.company_context import can_read_group_commissions
    from apps.core.models import Company
    from apps.inventory.services import domain_lock
    from .agro_closing import portfolio
    from .selectors import monthly
    if not can_read_group_commissions(request.user, request.company_scope):
        raise PermissionDenied
    current = timezone.localdate().replace(day=1)
    try:
        month = date.fromisoformat(request.GET.get('month',current.strftime('%Y-%m'))+'-01')
        if month.year < 2026 or month > current:
            raise ValueError
    except ValueError:
        return HttpResponse('Mês inválido.',status=400)
    with transaction.atomic():
        domain_lock()
        primary = monthly(request.user,month,status='all',group=True)[0]
        rows = [(r['payee'].name, r['paid'], r['settlement'][-2][1], r['settlement'][-1][1]) for r in primary]
        secondary = [(row['partner'].name, row['paid'], row['due'], row['debt'])
                     for row in portfolio(AgroPartner.objects.order_by('name'), month)]
        companies = Company.objects.in_bulk([1,2])
    return render(request,'commissions/group.html',dict(month=month,
        groups=[(companies[1],rows),(companies[2],secondary)]))


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def revise(request, pk, *, scheduling=False):
    from . import agro_contracts
    from .agro_forms import AgroAdjustForm, AgroScheduleForm
    from .forms import ScheduleRows
    from .models import AgroPlan

    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    plan = get_object_or_404(AgroPlan.objects.select_related('sale', 'rule__partner'), pk=pk, sale__company_id=2)
    contract = plan.contract
    data = request.POST if request.method == 'POST' else None
    form = (AgroScheduleForm if scheduling else AgroAdjustForm)(data, initial={
        'revision': contract.revision, 'sale_revision': plan.sale.revision,
        'rate': contract.percent, 'override_total': contract.fixed_total})
    terms = agro_contracts.schedule(plan.sale, contract)
    rows = ScheduleRows(data, initial=terms, prefix='terms') if scheduling else None
    if data is not None and form.is_valid() and (rows is None or rows.is_valid()):
        try:
            agro_contracts.revise(request.user, pk, rows=rows.cleaned_data if rows is not None else None,
                                  **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
        else:
            messages.success(request, 'Revisão registrada. Confira a posição atualizada.')
            return redirect('agro_commission_partner', pk=plan.rule.partner_id)
    sale = plan.sale
    realized, reserved = agro_contracts.receipts(sale)
    return render(request, 'commissions/agro_revision.html', dict(
        plan=plan, sale=sale, contract=contract, rows=rows, form=form, scheduling=scheduling,
        face=sale.products_amount-sale.discount+sale.shipping_received, realized=realized, reserved=reserved,
        history=plan.revisions.select_related('actor').order_by('-revision')))


@login_required
@never_cache
@require_http_methods(['POST'])
def check_history(request):
    from apps.accounts.access import master
    from .agro_contracts import check_history as check
    master(request.user)
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    pk = request.POST.get('partner')
    if pk and (not pk.isdecimal() or len(pk) > 18):
        return HttpResponse('Comissionado inválido.', status=400)
    person = get_object_or_404(AgroPartner, pk=pk) if pk else None
    return render(request, 'commissions/agro_check.html', check(request.user, person))


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def link_title(request, pk):
    from . import agro_obligations as obligations
    from .agro_forms import AgroLinkForm
    obligations.authorize(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    person = get_object_or_404(AgroPartner, pk=pk)
    pending = obligations.outstanding(person)
    if not pending.exists():
        person = get_object_or_404(obligations.partners(), pk=pk)
    form = AgroLinkForm(request.POST or None)
    if request.method == 'POST':
        if request.POST.get('action') == 'refresh' and pending.exists():
            obligations.refresh(request.user, person)
            messages.success(request, 'Saldo do título conferido.')
            return redirect('agro_commission_partner', pk=pk)
        if form.is_valid():
            title_id, revision = map(int, form.cleaned_data['title'].split(':'))
            try:
                obligations.bind(request.user, pk, title_id, revision, form.cleaned_data['reason'])
            except ValidationError as exc:
                form.add_error(None, ' '.join(exc.messages))
            else:
                messages.success(request, 'Título vinculado. Registre a baixa pelo Financeiro.')
                return redirect('agro_commission_partner', pk=pk)
    balance = agro.positions([person])[pk]['balance']
    return render(request, 'commissions/agro_link.html', dict(
        person=person, target=max(balance, 0), pending=pending, form=form))
