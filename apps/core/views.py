from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError, PermissionDenied
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods
from .forms import CompanyForm
from .selectors import get_company
from .services import update_company
from .navigation import can_manage_settings

@login_required
@require_GET
def home(request):
    if request.user.has_perm("core.view_dashboard"):
        return redirect("dashboard")
    from apps.crm.access import can_operate
    scope = getattr(request, 'company_scope', None)
    owner = scope.company_ids[0] if scope else 1
    if can_operate(request.user, owner):
        return redirect("crm_queue")
    if owner == 2:
        if request.user.has_perm('core.manage_commissions'):
            return redirect('agro_commissions')
        profile = getattr(request.user, 'agro_commission_profile', None)
        if profile and profile.active and request.user.has_perm('core.view_own_commissions'):
            return redirect('agro_commission_mine')
        return redirect('company_context')
    if request.user.has_perm("core.view_own_commissions") or request.user.has_perm("core.manage_commissions"):
        return redirect("commissions")
    return render(request, "core/home.html", {"company": get_company()})

@login_required
@require_http_methods(["GET", "POST"])
def configuration(request):
    if not can_manage_settings(request.user):
        raise PermissionDenied
    can_edit=request.user.has_perm('core.manage_configuration')
    if request.method == 'POST' and not can_edit: raise PermissionDenied
    scope = getattr(request, 'company_scope', None)
    if scope:
        from .models import Company
        company = Company.objects.filter(pk=scope.company_ids[0], active=True).first()
    else:
        company = get_company()
    if company is None:
        return render(request, "core/setup_required.html", status=503)
    expected_revision = None
    if scope and request.method == 'POST':
        if (request.POST.getlist('settings_company') != [str(company.pk)] or
                request.POST.getlist('settings_revision') != [str(company.revision)]):
            from django.http import HttpResponse
            return HttpResponse('A empresa ou os parâmetros mudaram. Reabra as configurações.', status=409)
        expected_revision = company.revision
    form = CompanyForm(request.POST if request.method == 'POST' else None, instance=company)
    if request.method == "POST" and form.is_valid():
        try:
            update_company(actor=request.user, expected_revision=expected_revision, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Configurações salvas.")
            return redirect("configuration")
    return render(request, "core/configuration.html", {"form": form, "company": company, 'can_edit_company':can_edit, 'agro':company.pk == 2})

@login_required
@permission_required("core.view_dashboard", raise_exception=True)
@require_GET
def dashboard(request):
    return render(request, "core/not_available.html", {"title": "Indicadores", "description":
        "Os indicadores serão liberados após a validação dos módulos de vendas, estoque e despesas."})

@login_required
@permission_required("core.view_dre", raise_exception=True)
@require_GET
def dre(request):
    return render(request, "core/not_available.html", {"title": "DRE gerencial", "description":
        "A DRE por competência será liberada após a implementação e validação das fontes de receita, CMV e despesas."})

@login_required
@permission_required("core.view_finance", raise_exception=True)
@require_GET
def finance(request):
    return render(request, "core/not_available.html", {"title": "Financeiro", "description":
        "Contas, títulos, pagamentos e fluxo diário estão na próxima etapa de implementação."})

@login_required
@permission_required("core.view_dashboard", raise_exception=True)
@require_GET
def dashboard_api(request):
    return JsonResponse({"status": "not_implemented", "detail":
        "Indicadores ainda não implementados. Nenhum valor financeiro é retornado."}, status=501)
