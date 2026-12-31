"""Shared supplier directory with Agro-only commercial information."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.accounts.company_access import has_company_permission
from apps.accounts.models import UserCompanyAccess
from .forms import SupplierForm
from .models import Purchase, Supplier, SupplierNote
from .selectors import _supplier_report
from .services import _save_directory_entry


class NoteForm(forms.Form):
    text = forms.CharField(label='Observações exclusivas da Agro', required=False, max_length=3000,
                           widget=forms.Textarea(attrs={'rows': 3}))
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


@transaction.atomic
def save_note(actor, supplier, text, revision):
    from apps.core.services import audit
    from apps.expenses.services import require_owner
    from apps.inventory.services import domain_lock
    require_owner(actor, 2, 'core.operate_purchases', 'core.manage_suppliers')
    domain_lock()
    note = SupplierNote.objects.select_for_update().filter(company_id=2, supplier=supplier).first()
    if not note:
        note = SupplierNote(company_id=2, supplier=supplier)
    if note.revision != revision:
        raise ValidationError('Observações alteradas em outra sessão. Reabra o fornecedor.')
    if note.text != text:
        note.text = text
        note.revision += 1
        note.save()
        audit(actor, note, 'supplier_note', {'revision':revision},
              {'revision':note.revision, 'company':2, 'supplier':supplier.pk})


def access(request):
    scope = getattr(request, 'company_scope', None)
    if not scope or scope.group or scope.company_ids != (2,):
        raise PermissionDenied
    user = request.user
    operate = has_company_permission(user, 2, 'core.operate_purchases')
    reports = has_company_permission(user, 2, 'core.view_purchase_reports')
    if not (operate or reports):
        raise PermissionDenied
    create = operate and has_company_permission(user, 2, 'core.manage_suppliers')
    # As for shared products, read the other grant on a fresh principal only.
    # Keep the caller scoped to Agro for every query and write on this request.
    edit_shared = False
    if create:
        identity = get_user_model().objects.filter(pk=user.pk, is_active=True).first()
        edit_shared = all(has_company_permission(identity, 1, code)
                          for code in ('core.operate_purchases', 'core.manage_suppliers'))
    return dict(reports=reports, can_create=create, can_edit=edit_shared)


@login_required
@never_cache
@require_GET
def directory(request):
    context = access(request)
    rows = Supplier.objects.all()
    term = request.GET.get('q', '').strip()
    if term:
        rows = rows.filter(Q(legal_name__icontains=term) | Q(trade_name__icontains=term)
                           | Q(document__icontains=term))
    status = request.GET.get('status', 'active')
    if status != 'all':
        rows = rows.filter(active=status != 'inactive')
    context['page'] = Paginator(rows, 30).get_page(request.GET.get('page'))
    return render(request, 'purchases/agro_suppliers.html', context)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def detail(request, pk):
    context = access(request)
    supplier = get_object_or_404(Supplier, pk=pk)
    context['supplier'] = supplier
    note = SupplierNote.objects.filter(company_id=2, supplier=supplier).first()
    context['note'] = note
    if request.method == 'POST' and (not context['can_create'] or request.POST.getlist('supplier_company') != ['2']):
        raise PermissionDenied
    if context['can_create']:
        form = NoteForm(request.POST if request.method == 'POST' else None,
                        initial={'text': note.text if note else '', 'revision': note.revision if note else 0})
        context['note_form'] = form
        if request.method == 'POST' and form.is_valid():
            try:
                save_note(request.user, supplier, **form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, ' '.join(exc.messages))
            else:
                messages.success(request, 'Observações da Agro atualizadas.')
                return redirect('agro_supplier_detail', pk=pk)
    from django.utils import timezone
    from apps.inventory.planning import last_suppliers, planning_access
    if planning_access(request.user, 2):
        latest = last_suppliers(2, timezone.localdate()).values('pk')
        from .models import PurchaseItem
        links = PurchaseItem.objects.filter(pk__in=latest, purchase__supplier=supplier,
            company_id=2).select_related('product', 'purchase').order_by('product__sku')
        context['links'] = Paginator(links, 20).get_page(request.GET.get('links'))
    if context['reports']:
        totals, prices, outstanding = _supplier_report(supplier, 2)
        orders = Purchase.objects.filter(company_id=2, supplier=supplier).order_by('-date', '-pk')
        context['summary'] = totals
        for key, rows in [('orders', orders), ('prices', prices), ('outstanding', outstanding)]:
            context[key] = Paginator(rows, 20).get_page(request.GET.get(key))
    return render(request, 'purchases/agro_supplier.html', context)


@login_required
@never_cache
@require_GET
def summary(request, pk):
    if not access(request)['reports']:
        raise PermissionDenied
    totals, _, _ = _supplier_report(get_object_or_404(Supplier, pk=pk), 2)
    return JsonResponse({k: str(v) if v is not None else None for k, v in totals.items()})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def edit(request, pk=None):
    rights = access(request)
    if not rights['can_edit' if pk else 'can_create']:
        raise PermissionDenied
    supplier = get_object_or_404(Supplier, pk=pk) if pk else None
    form = SupplierForm(request.POST if request.method == 'POST' else None, instance=supplier)
    # Free-text legacy notes can contain private commercial terms.
    del form.fields['notes']
    if request.method == 'POST':
        if request.POST.getlist('supplier_company') != ['2']:
            raise PermissionDenied
        if form.is_valid():
            try:
                with transaction.atomic():
                    list(UserCompanyAccess.objects.select_for_update().filter(
                        user=request.user, company_id__in=(1, 2)).order_by('company_id'))
                    if not access(request)['can_edit' if pk else 'can_create']:
                        raise PermissionDenied
                    saved = _save_directory_entry(request.user, form.cleaned_data, pk, shared=True)
                return redirect('agro_supplier_detail', pk=saved.pk)
            except ValidationError as exc:
                form.add_error(None, ' '.join(exc.messages))
            except IntegrityError:
                form.add_error(None, 'Não foi possível salvar. Confira se o documento já existe.')
    return render(request, 'purchases/agro_supplier_edit.html', dict(form=form, supplier=supplier))
