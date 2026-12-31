from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, Http404
from django.views.decorators.http import require_GET
from django.utils import timezone
from apps.core.models import Company
from apps.core.services import require, audit
from apps.inventory.services import domain_lock
from .datasets import build
from .files import xlsx, pdf


@login_required
@require_GET
def export(request, kind, format):
    category={'cash':'finance','titles':'finance','payables':'purchases'}.get(kind,kind)
    if category not in ['sales','stock','purchases','finance','expenses','dre','dashboard'] or format not in ['xlsx','pdf']:raise Http404
    require(request.user,'core.export_'+category)
    from .dashboard_scope import dashboard_company
    owner = dashboard_company(request.user) if kind in ('dashboard', 'purchases', 'stock', 'dre', 'expenses', 'payables', 'sales') else 1
    if kind in ('dre', 'expenses', 'payables', 'sales') and 'report_owner' in request.GET and request.GET.getlist('report_owner') != [str(owner)]:
        return HttpResponse('A empresa mudou. Reabra o relatório antes de exportar.', status=409)
    try:
        # Materialize a consistent projection, then release the write mutex.
        # Rendering large files must not block sales and payments.
        with transaction.atomic():
            domain_lock()
            dataset=build(kind,request.user,request.GET)
            company=Company.objects.get(pk=owner)
        if format=='pdf' and len(dataset.rows)>2000:
            raise ValidationError('PDF limitado a 2.000 registros. Reduza os filtros ou exporte Excel; nenhum registro foi omitido.')
    except ValidationError as error:return HttpResponseBadRequest('; '.join(error.messages))
    label, brand = company.name, None
    if kind in ('dashboard', 'dre', 'expenses', 'payables', 'sales') or (kind in ('purchases', 'stock') and company.pk == 2):
        label = ' · '.join(filter(None, [company.name, company.cnpj]))
        brand = '#14532D' if company.pk == 2 else '#1B1C4A'
    content=(xlsx if format=='xlsx' else pdf)(dataset,label,brand=brand)
    audit(request.user,company,'export_report',after={'report':kind,'format':format,'rows':len(dataset.rows),'filters':dict(request.GET.lists())})
    response=HttpResponse(content,content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format=='xlsx' else 'application/pdf')
    response['Content-Disposition']=f'attachment; filename="mvet-{kind}-{timezone.localdate().isoformat()}.{format}"'
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff'
    return response
