from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.company_access import has_company_permission
from .agro_returns import authorize, process, manual_return_tax
from .models import AgroReturn, Sale
from .views import _check_agro_request

SALT = 'sales.agro.return'


class ReturnForm(forms.Form):
    key = forms.UUIDField(initial=uuid4, widget=forms.HiddenInput)
    revision = forms.IntegerField(widget=forms.HiddenInput)
    item_id = forms.TypedChoiceField(label='Produto e saldo disponível', coerce=int)
    quantity = forms.DecimalField(label='Quantidade devolvida', decimal_places=4, max_digits=16)
    amount = forms.DecimalField(label='Valor líquido devolvido (R$)', decimal_places=2, max_digits=14)
    manual_tax = forms.DecimalField(label='Redução do imposto manual (R$)', required=False,
                                    decimal_places=2, max_digits=14)
    reason = forms.CharField(label='Motivo e documento de referência', max_length=450)


@login_required
@require_http_methods(['GET', 'POST'])
def detail(request, pk):
    authorize(request.user)
    conflict = _check_agro_request(request)
    if conflict:
        return conflict
    sale = get_object_or_404(Sale, company_id=2, status='CONFIRMED', pk=pk)
    history = AgroReturn.objects.filter(item__sale=sale).select_related('item', 'operation__reversal').order_by('-pk')
    items = sale.items.prefetch_related('partial_returns__operation__reversal').order_by('pk')
    choices = {i.pk: f'{i.sku_snapshot} · {i.name_snapshot} (saldo {i.return_balance:f})' for i in items}
    form = ReturnForm(request.POST if request.method == 'POST' else None, initial={'revision': sale.revision})
    form.fields['item_id'].choices = choices
    if not manual_return_tax(sale):
        form.fields['manual_tax'].widget = forms.HiddenInput()
    else:
        form.fields['manual_tax'].required = True
    context = dict(net_products=sale.products_amount-sale.discount, form=form, history=history, sale=sale,
                   costs=has_company_permission(request.user, 2, 'core.view_costs'),
                   finance=has_company_permission(request.user, 2, 'core.view_finance'))
    context['latest'] = history.filter(operation__reversal=None).first()
    if request.method == 'POST' and request.POST.get('action') == 'undo':
        from .agro_returns import undo
        try:
            undo(request.user, pk, int(request.POST['return_id']), int(request.POST['revision']),
                 request.POST['reason'])
        except (KeyError, ValueError):
            messages.error(request, 'Reabra a devolução.')
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, 'Devolução estornada.')
        return redirect('agro_return', pk=pk)
    if form.is_valid():
        try:
            confirm = request.POST.get('action') == 'confirm'
            approval = signing.loads(request.POST.get('token', ''), salt=SALT, max_age=1800) if confirm else None
            result = process(actor=request.user, sale_id=pk, approval=approval, **form.cleaned_data)
            if confirm:
                messages.success(request, 'Devolução registrada. Nenhum pagamento bancário foi efetuado.')
                return redirect('agro_return', pk=pk)
            summary, digest = result
            context.update(summary=summary, token=signing.dumps(digest, salt=SALT),
                           product=choices[form.cleaned_data['item_id']])
        except signing.BadSignature:
            form.add_error(None, 'Prévia inválida ou expirada. Confira novamente.')
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, 'sales/agro_return.html', context)
