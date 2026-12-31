from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse, Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.core.services import require
from apps.products.models import Brand, ProductCategory
from .history import access, position, restore
from .models import InventorySnapshot, StockLocation


class Filters(forms.Form):
    day = forms.DateField(label='Data-base',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    location = forms.ModelChoiceField(label='Depósito',queryset=StockLocation.objects.all(),required=False,empty_label='Todos')
    mode = forms.ChoiceField(label='Apresentação',choices=[('summary','Consolidado por SKU'),('detail','SKU e depósito')])
    sku = forms.CharField(label='SKU',required=False,max_length=60)
    name = forms.CharField(label='Produto',required=False,max_length=240)
    brand = forms.ModelChoiceField(label='Marca',queryset=Brand.objects.all(),required=False,empty_label='Todas')
    category = forms.ModelChoiceField(label='Categoria',queryset=ProductCategory.objects.all(),required=False,empty_label='Todas')
    ncm = forms.CharField(label='NCM',required=False,max_length=8)
    signs = forms.MultipleChoiceField(label='Saldo',widget=forms.CheckboxSelectMultiple,
                                      choices=[('positive','Positivo'),('negative','Negativo'),('zero','Zerado')])

    def clean(self):
        data = super().clean()
        for k in ('location','brand','category'):
            if data.get(k):
                data[k] = data[k].pk
        return data


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def inventory_report(request, pk=None):
    actor = request.user
    from django.core.exceptions import PermissionDenied
    owner,costs,can_export = access(actor)
    marker = str(owner or 'group')
    if request.method=='POST' and getattr(actor,'_mvet_company_scope',None) and request.POST.getlist('inventory_company') != [marker]:
        return HttpResponse('Empresa alterada. Reabra o inventário.',status=409)
    export = request.GET.get('export')
    if export:
        if not can_export:
            raise PermissionDenied
        if export not in ('xlsx','pdf'):
            raise Http404
    params = (request.POST if request.method=='POST' else request.GET).copy()
    params.setdefault('day',timezone.localdate().isoformat())
    params.setdefault('mode','summary')
    if 'signs' not in params and 'submitted' not in params:
        params.setlist('signs',['positive','negative'])
    form = Filters(params)
    if owner is None:
        form.fields['mode'].choices = [*form.fields['mode'].choices, ('owners','SKU e empresa'),('cells','SKU, empresa e depósito')]
    result = None
    try:
        if pk:
            if request.method=='POST':
                return HttpResponseBadRequest()
            if not costs:
                raise PermissionDenied
            result = restore(get_object_or_404(InventorySnapshot,pk=pk,company_id=owner),actor)
        elif form.is_valid():
            if request.method=='POST':
                if params.get('save')!='yes':
                    return HttpResponseBadRequest()
                snapshot = position(actor,form.cleaned_data,save=True)
                return redirect('inventory_saved',pk=snapshot.pk)
            result = position(actor,form.cleaned_data)
        if result and export:
            from .history_files import document
            content = document(result,export)
            mime = 'application/pdf' if export=='pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            response = HttpResponse(content,content_type=mime)
            suffix = f"_v{result['version']}" if pk else ''
            label = {1:'Mercadovet',2:'MVet_Agro',None:'Consolidado'}[owner]
            response['Content-Disposition'] = f'attachment; filename="MVet_Inventario_{label}_{result["day"]}{suffix}.{export}"'
            return response
    except ValidationError as error:
        if export or pk:
            return HttpResponseBadRequest(' · '.join(error.messages))
        form.add_error(None,error)
    if export and not result:
        return HttpResponseBadRequest('Revise a data e os filtros do inventário.')
    saved = InventorySnapshot.objects.filter(company_id=owner).select_related('actor').defer('payload') if costs else []
    page = Paginator(result[result['filters']['mode']],80).get_page(params.get('page')) if result else None
    return render(request,'inventory/history.html',dict(form=form,r=result,page=page,saved=saved,pk=pk,
                  snapshot_form=Filters(params,auto_id=False),marker=marker,can_export=can_export),
                  status=200 if result else 400)
