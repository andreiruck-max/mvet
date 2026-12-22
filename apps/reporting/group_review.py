"""Master review in the seller's individual context. Group stays read-only."""
from decimal import Decimal
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.access import master
from apps.core.services import audit
from apps.inventory.services import domain_lock
from apps.sales.models import GroupReview
from .company_dre import StatementForm
from .intercompany import invoices, manual_sales, sale_digest


class Decision(forms.Form):
    owner = forms.IntegerField()
    previous = forms.IntegerField(min_value=0)
    digest = forms.CharField(max_length=64)
    sale = forms.IntegerField(required=False, min_value=1)
    key = forms.CharField(required=False, max_length=44)
    decision = forms.ChoiceField(choices=GroupReview._meta.get_field('decision').choices)
    amount = forms.DecimalField(required=False, max_digits=18, decimal_places=2, min_value=Decimal(0))
    evidence = forms.CharField(max_length=500)


def owner_for(actor):
    master(actor)
    scope = getattr(actor, '_mvet_company_scope', None)
    if not scope or scope.group or scope.company_ids not in ((1,), (2,)):
        raise PermissionDenied
    return scope.company_ids[0]


@transaction.atomic
def record(actor, data, period):
    owner = owner_for(actor)
    if data['owner'] != owner:
        raise PermissionDenied
    domain_lock()
    current = GroupReview.objects.filter(company_id=owner, successor=None)
    docs = invoices(owner)
    key, decision, amount = data['key'], data['decision'], data['amount']
    if data['sale']:
        sale = manual_sales(owner, period['start'], period['end']).select_for_update(of=('self',)).filter(pk=data['sale']).first()
        if not sale or decision == 'TAX' or amount is not None:
            raise ValidationError('Venda indisponível para esta conferência.')
        if decision == 'INTERNAL':
            if key not in docs:
                raise ValidationError('Selecione um fornecimento ativo desta empresa.')
        else:
            key = ''
        digest = sale_digest(sale)
        previous = current.filter(sale=sale).first()
    else:
        doc = docs.get(key)
        if not doc or not doc.complete or decision not in ('TAX', 'PENDING'):
            raise ValidationError('Fornecimento incompleto ou estornado.')
        if decision == 'TAX' and (amount is None or amount > doc.amount):
            raise ValidationError('Informe o imposto apurado, de zero até o valor do fornecimento.')
        if decision == 'PENDING':
            amount = None
        digest = doc.digest
        previous = current.filter(sale=None, access_key=key).first()
    if digest != data['digest'] or (previous.pk if previous else 0) != data['previous']:
        raise ValidationError('A origem ou a revisão mudou. Atualize a página antes de confirmar.')
    review = GroupReview.objects.create(company_id=owner, previous=previous, actor=actor, decision=decision,
        amount=amount, access_key=key, source_digest=digest, sale_id=data['sale'], evidence=data['evidence'])
    audit(actor, review, 'group_review', after=dict(company=owner, decision=decision,
        sale=data['sale'], key=key, amount=str(amount), previous=data['previous']))


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def review(request):
    owner = owner_for(request.user)
    form = StatementForm(request.GET or {'period': 'month'})
    context = dict(form=form, owner=owner)
    if not form.is_valid():
        return render(request, 'reporting/group_review.html', context, status=400)
    period = form.cleaned_data
    if request.method == 'POST':
        payload = request.POST.copy()
        payload['amount'] = payload.get('amount', '').replace(',', '.')
        decision = Decision(payload)
        if decision.is_valid():
            try:
                record(request.user, decision.cleaned_data, period)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Conferência registrada com histórico.')
                return redirect(reverse('group_review') + '?' + request.GET.urlencode())
        else:
            messages.error(request, 'Confira os valores e informe a justificativa.')
    docs = invoices(owner)
    page = Paginator(manual_sales(owner, period['start'], period['end']), 30).get_page(request.GET.get('page'))
    sales = list(page.object_list)
    current = {r.sale_id: r for r in GroupReview.objects.filter(sale__in=sales, successor=None)}
    for sale in sales:
        sale.digest = sale_digest(sale)
        sale.review = current.get(sale.pk)
    history = GroupReview.objects.filter(company_id=owner).select_related('actor').order_by('-pk')[:30]
    context.update(docs=sorted(docs.values(), key=lambda d: d.day, reverse=True), sales=sales, history=history,
                   page=page, dates=urlencode(dict(start=period['start'], end=period['end'])))
    return render(request, 'reporting/group_review.html', context, status=400 if request.method == 'POST' else 200)
