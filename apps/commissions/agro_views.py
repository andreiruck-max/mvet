from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.sales.models import SalesChannel, SaleCorrection
from . import agro
from .models import AgroPartner, AgroRule


class RuleForm(forms.Form):
    previous = forms.IntegerField(widget=forms.HiddenInput)
    name = forms.CharField(label='Comissionado', max_length=180, required=False,
                           widget=forms.TextInput(attrs={'list': 'partners'}))
    basis = forms.ChoiceField(label='Base de cálculo', choices=AgroRule._meta.get_field('basis').choices)
    percent = forms.DecimalField(label='Percentual (%)', max_digits=7, decimal_places=4, min_value=0, max_value=100)


class PaymentForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    amount = forms.DecimalField(label='Valor pago (R$)', decimal_places=2, max_digits=18)
    reason = forms.CharField(label='Referência do pagamento', max_length=500)


class UndoForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    reverse_id = forms.IntegerField(min_value=1)
    reason = forms.CharField(label='Motivo do estorno', max_length=500)


def stale(request):
    if request.method == 'POST' and request.POST.getlist('sales_company') != ['2']:
        return HttpResponse('Reabra a página e confira a empresa.', status=409)


@login_required
@require_GET
def index(request):
    agro.manage(request.user)
    latest = {}
    for rule in AgroRule.objects.select_related('partner').order_by('-pk'):
        latest.setdefault(rule.channel_id, rule)
    channels = [(c, latest.get(c.pk)) for c in SalesChannel.objects.filter(company_id=2, active=True)]
    partners = agro.positions(AgroPartner.objects.order_by('name')).values()
    return render(request, 'commissions/agro.html', {'channels': channels, 'partners': partners})


@login_required
@require_http_methods(['GET', 'POST'])
def channel(request, pk):
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    obj = get_object_or_404(SalesChannel, pk=pk, company_id=2, active=True)
    history = AgroRule.objects.filter(channel=obj).select_related('partner', 'actor').order_by('-pk')
    last = history.first()
    form = RuleForm(request.POST or None, initial={
        'previous': last.pk if last else 0, 'name': last.partner.name if last and last.partner else '',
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
        'channel': obj, 'history': history, 'form': form, 'partners': AgroPartner.objects.order_by('name')})


@login_required
@require_http_methods(['GET', 'POST'])
def partner(request, pk):
    agro.manage(request.user)
    conflict = stale(request)
    if conflict:
        return conflict
    obj = get_object_or_404(AgroPartner, pk=pk)
    if request.method == 'POST':
        undo = request.POST.get('action') == 'undo'
        form = (UndoForm if undo else PaymentForm)(request.POST)
        if form.is_valid() and request.POST.get('action') in ('pay', 'undo'):
            try:
                data = form.cleaned_data
                agro.record(request.user, obj, data['key'], data.get('amount'), data['reason'], data.get('reverse_id'))
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Estorno registrado.' if undo else 'Pagamento registrado.')
        else:
            messages.error(request, 'Confira o valor e a referência da operação.')
        return redirect('agro_commission_partner', pk=pk)
    state = agro.statement(obj)
    state['rows'] = Paginator(state['rows'], 40).get_page(request.GET.get('page'))
    changes = {}
    for correction in SaleCorrection.objects.filter(
            company_id=2, sale_id__in=[row['sale'].pk for row in state['rows']]).order_by('-pk'):
        changes.setdefault(correction.sale_id, []).append(correction)
    for row in state['rows']:
        row['changes'] = changes.get(row['sale'].pk, [])
    for payment in state['payments']:
        payment.undo_key = uuid4()
    return render(request, 'commissions/agro_partner.html', dict(state, form=PaymentForm()))
