"""Validated company context. Group reporting is explicitly read-only."""
from dataclasses import dataclass
from django.core.exceptions import PermissionDenied
from apps.core.models import Company
from .models import UserCompanyAccess


@dataclass(frozen=True)
class CompanyScope:
    company_ids: tuple
    group: bool = False

    def require_operation(self):
        if self.group or self.company_ids != (1,):
            raise PermissionDenied('Operações neste contexto ainda não estão disponíveis.')
        return 1


def resolve_scope(user, selection):
    """Never silently fall back from a rejected company to the primary company."""
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied('Usuário sem acesso.')
    group = selection == 'group'
    if not group:
        try:
            company_id = int(selection)
        except (TypeError, ValueError):
            raise PermissionDenied('Empresa inválida.')
        companies = Company.objects.filter(pk=company_id, active=True)
    else:
        companies = Company.objects.filter(active=True)
    if not user.is_superuser:
        grants = UserCompanyAccess.objects.filter(user=user, active=True)
        if group:
            grants = grants.filter(can_view_group=True)
        companies = companies.filter(pk__in=grants.values('company_id'))
    ids = tuple(companies.order_by('pk').values_list('pk', flat=True))
    if not ids:
        raise PermissionDenied('Sem acesso ao contexto empresarial solicitado.')
    return CompanyScope(ids, group)


class CompanyContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.conf import settings
        if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False) or not request.user.is_authenticated:
            return None
        name = request.resolver_match.url_name
        if name in {'login', 'logout', 'company_context'}:
            return None
        if request.user.is_superuser and name in {'company_registry','company_registry_edit','company_user_access','user_access','user_access_list','employee_new','employee_password'}:
            if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.session.get('company_selection') == 'group':
                raise PermissionDenied('Selecione uma empresa para administrar cadastros e acessos.')
            return None
        try:
            scope = resolve_scope(request.user, request.session.get('company_selection', '1'))
        except PermissionDenied:
            if name == 'home' and request.method == 'GET':
                from django.shortcuts import redirect
                return redirect('company_context')
            raise
        if name in {'product_detail', 'sale_detail'} and 'origin_company' in request.GET:
            if scope.group or request.GET.getlist('origin_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse
                return HttpResponse('Empresa alterada. Reabra a consulta de origem.', status=409)
        # Legacy routes cannot serve secondary/group data before tenant migration.
        if (name in {'home', 'password_change', 'configuration', 'cash_api', 'dre_sources', 'dre_api', 'purchase_payables', 'expense_report', 'expense_report_api', 'sales_sheet', 'sales', 'sale_detail', 'sale_result', 'sale_recover', 'sale_correct', 'sale_correct_cost', 'dashboard', 'dashboard_api', 'dashboard_order', 'report_evolution'}
                or (name == 'report_export' and view_kwargs.get('kind') in ('dashboard', 'purchases', 'stock', 'dre', 'expenses', 'payables', 'sales'))):
            if scope.group or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
        elif name in {'bling_bank_overview', 'bling_bank_statement', 'bling_bank_settings', 'bling_bank_status', 'bling_bank_refresh',
                    'bling_connection', 'bling_connect', 'bling_callback', 'bling_disconnect',
                    'bling_agro_review', 'bling_bulk', 'bling_schedules', 'bling_queue', 'bling_purchase_queue', 'bling_query', 'bling_purchase_query'}:
            if scope.group or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
            # A different tab may have switched the session between two batches.
            if request.method == 'POST' and request.POST.getlist('bling_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse, JsonResponse
                message = 'A empresa da tela não corresponde à sessão. Confira a empresa e recarregue a página.'
                if request.headers.get('Accept') == 'application/json':
                    return JsonResponse({'message': message}, status=409)
                return HttpResponse(message, content_type='text/plain; charset=utf-8', status=409)
        elif name in {'notifications', 'notifications_api', 'notification_read', 'notification_preferences',
                      'notification_configuration', 'notification_refresh'}:
            if scope.group or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
            if request.method == 'POST' and request.POST.getlist('alert_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse
                return HttpResponse('Empresa alterada. Reabra as notificações.', status=409)
        elif name in {'operations', 'operation_new', 'operation_detail', 'transfer_batch', 'product_lookup',
                      'product_new', 'product_edit', 'product_detail', 'product_remove', 'product_inactivate',
                      'components', 'named', 'named_edit'}:
            if scope.group or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
            if request.method == 'POST' and request.POST.getlist('inventory_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse
                return HttpResponse('Empresa alterada. Reabra o estoque.', status=409)
        elif name in {'inventory_reconcile', 'inventory_template', 'stock_pricing', 'product_pricing',
                      'bling_stock_comparison', 'bling_product_catalog', 'product_count', 'agro_inventory'}:
            if scope.group or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
            if name == 'agro_inventory' and scope.company_ids != (2,):
                raise PermissionDenied
            if scope.company_ids == (2,) and name not in {'agro_inventory', 'product_count'} and not request.user.is_superuser:
                raise PermissionDenied
            if request.method == 'POST' and request.POST.getlist('inventory_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse
                return HttpResponse('Empresa alterada. Reabra a conferência.', status=409)
        elif name in {'crm_intake', 'crm_rules', 'crm_contacts', 'crm_queue', 'crm_new', 'crm_edit',
                     'crm_detail', 'crm_interaction', 'crm_state', 'crm_approvals', 'crm_decide',
                     'crm_report', 'crm_import', 'crm_import_preview'}:
            from apps.crm.access import can_operate
            if scope.group or not can_operate(request.user, scope.company_ids[0]):
                raise PermissionDenied
            if request.method == 'POST' and request.POST.getlist('crm_company') != [str(scope.company_ids[0])]:
                from django.http import HttpResponse
                return HttpResponse('Empresa alterada. Reabra a configuração do CRM.', status=409)
        elif name == 'group_review':
            if scope.group or not request.user.is_superuser or scope.company_ids not in ((1,), (2,)):
                raise PermissionDenied
        elif name in {'inventory_report', 'inventory_saved'}:
            if scope.group and scope.company_ids != (1, 2):
                raise PermissionDenied
        elif name in {'group_dashboard', 'group_dashboard_api', 'group_stock', 'group_dre', 'group_commissions', 'group_bank_status', 'group_cash'}:
            if not scope.group:
                raise PermissionDenied('Selecione o contexto Grupo para esta consulta.')
        elif name in {'agro_commission_link_title', 'agro_commission_schedule', 'agro_commission_adjust', 'agro_commission_check_history',
                       'agro_commission_new', 'agro_commission_sale', 'agro_commission_monthly',
                       'agro_commission_payments', 'agro_commission_mine', 'agro_commission_review', 'agro_commission_detail', 'agro_commission_settings', 'agro_commission_edit',
                       'agro_purchases', 'agro_purchase_products', 'agro_purchase_new', 'agro_purchase_edit',
                       'agro_purchase_detail', 'agro_purchase_tax', 'agro_purchase_action', 'agro_suppliers', 'agro_supplier_detail', 'agro_supplier_summary', 'agro_supplier_new', 'agro_supplier_edit',
                       'agro_dashboard_purchases', 'agro_dashboard_payables', 'agro_bank_transfers', 'agro_bank_action', 'agro_withdrawals', 'agro_titles', 'agro_title_new', 'agro_title_edit', 'agro_title_cancel', 'agro_purchase_planning', 'agro_commission_closing', 'agro_return', 'agro_commissions', 'agro_commission_channel', 'agro_commission_partner', 'agro_receivables', 'agro_receivable', 'agro_batch_receipts', 'agro_reschedule', 'agro_receive_reverse', 'agro_manual', 'agro_manual_new', 'agro_manual_edit', 'agro_manual_detail',
                       'agro_manual_products', 'agro_manual_cost', 'agro_dre', 'agro_needs', 'agro_sales_report', 'agro_sales_configuration', 'agro_sales_configuration_edit', 'agro_tax_change',
                       'agro_expense_new', 'agro_expense_rule_new', 'agro_expense_rule_edit', 'agro_expense_detail',
                       'agro_expense_update', 'agro_expense_classify', 'agro_expense_cancel', 'agro_expense_recurrence',
                       'agro_account_entry', 'agro_account_delete', 'agro_day', 'agro_operation',
                       'agro_schedule', 'agro_reclassify', 'agro_expense_stop', 'agro_expense_bulk', 'agro_cash_flow',
                       'agro_expense_edit', 'agro_expenses', 'agro_chart', 'agro_chart_edit', 'agro_invoice_intake', 'agro_invoice_reconcile', 'agro_transfer', 'agro_payables', 'agro_accounts', 'agro_account_edit', 'agro_payment', 'agro_payment_reverse', 'agro_statement'}:
            if scope.group or scope.company_ids != (2,):
                raise PermissionDenied
        elif name == 'company_payables':
            if scope.group:
                raise PermissionDenied('Selecione uma empresa para consultar suas parcelas.')
        else:
            scope.require_operation()
        request.company_scope = scope
        request.user._mvet_company_scope = scope


def context_view(request):
    from django.conf import settings
    from django.http import Http404
    from django.shortcuts import render, redirect
    if not getattr(settings, 'COMPANY_CONTEXT_ENABLED', False):
        raise Http404
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())
    if request.method == 'POST':
        if len(request.POST.getlist('company')) != 1:
            raise PermissionDenied('Selecione uma única empresa.')
        selection = request.POST['company']
        scope = resolve_scope(request.user, selection)
        request.session['company_selection'] = 'group' if scope.group else str(scope.company_ids[0])
        return redirect('company_context')
    if request.method != 'GET':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['GET','POST'])
    companies = Company.objects.filter(active=True)
    if not request.user.is_superuser:
        companies = companies.filter(pk__in=UserCompanyAccess.objects.filter(user=request.user,active=True).values('company_id'))
    try:
        resolve_scope(request.user,'group')
        group_allowed = True
    except PermissionDenied:
        group_allowed = False
    selection = request.session.get('company_selection','1')
    try:
        request.company_scope = resolve_scope(request.user, selection)
        request.user._mvet_company_scope = request.company_scope
    except PermissionDenied:
        selection = ''
    request.selector_context = selection
    from .company_access import has_company_permission
    return render(request, 'accounts/company_context.html', {
        'scope_companies': companies, 'group_allowed': group_allowed, 'selection': selection,
        'show_payables': selection == '1' and has_company_permission(request.user, 1, 'core.view_finance'),
    })


def can_read_group_commissions(user, scope):
    if not scope or not scope.group or scope.company_ids != (1, 2):
        return False
    from django.contrib.auth import get_user_model
    from .company_access import has_company_permission
    actor = get_user_model().objects.get(pk=user.pk)
    return all(has_company_permission(actor, pk, 'core.manage_commissions') for pk in scope.company_ids)


def can_read_group_cash(user, scope):
    if not scope or not scope.group or scope.company_ids != (1, 2):
        return False
    from django.contrib.auth import get_user_model
    from .company_access import has_company_permission
    # Evaluate inherited primary permissions outside the read-only group backend.
    actor = get_user_model().objects.get(pk=user.pk) if not user.is_superuser else user
    return all(has_company_permission(actor, pk, 'core.view_finance') for pk in scope.company_ids)


def secondary_menu(request, selection):
    if not request.user.is_authenticated or selection not in ('2', 'group'):
        return {}
    try:
        scope = resolve_scope(request.user, selection)
    except PermissionDenied:
        return {}
    if scope.group:
        from apps.inventory.group_stock import stock_columns
        from apps.reporting.company_dre import allowed as can_read_dre
        from apps.reporting.group_dashboard import grants
        columns = stock_columns(request.user, scope)
        return {'show_group_dashboard': 'dashboard' in grants(request.user, scope, menu=True),
                'show_group_commissions': can_read_group_commissions(request.user, scope),
                'show_group_cash': can_read_group_cash(request.user, scope),
                'show_group_stock': bool(columns),
                'show_group_history': scope.company_ids == (1, 2) and {c.company.pk for c in columns} == {1, 2},
                'show_group_dre': can_read_dre(request.user, scope)}
    rules = UserCompanyAccess.objects.filter(user=request.user, company_id=2, active=True).values_list(
        'rules', flat=True).first() or {}

    def allowed(code):
        return request.user.is_superuser or rules.get('core.' + code) is True

    return {
        'show_agro_alerts': allowed('manage_alerts') or allowed('view_stock') or allowed('view_finance') or (allowed('view_sales_report') and allowed('view_margins')),
        'show_agro_dre': allowed('view_dre'),
        'show_agro_bling': allowed('review_bling'),
        'show_agro_accounts': allowed('view_finance'),
        'show_agro_expenses': allowed('operate_expenses') or allowed('view_expense_reports'),
        'show_agro_commissions': allowed('manage_commissions'),
        'show_agro_own': allowed('view_own_commissions') and hasattr(request.user, 'agro_commission_profile')
                         and request.user.agro_commission_profile.active,
        'show_agro_returns': all(allowed(code) for code in ('view_sales', 'operate_sales', 'cancel_sales')),
        'show_agro_manual': allowed('view_sales'),
        'show_agro_dashboard': allowed('view_dashboard'),
        'show_agro_sales': allowed('view_sales_report'),
        'show_agro_channels': allowed('manage_channels'),
        'show_agro_taxes': allowed('manage_taxes'),
        'show_agro_chart': allowed('manage_expense_rules'),
        'show_agro_inventory': allowed('view_stock'),
        'show_agro_planning': allowed('view_stock') and (allowed('operate_purchases') or allowed('view_purchase_reports')),
        'show_agro_suppliers': allowed('operate_purchases') or allowed('view_purchase_reports'),
        'show_agro_intake': allowed('operate_purchases'),
        'show_agro_connection': request.user.is_superuser,
    }


def template_context(request):
    from django.conf import settings
    enabled = getattr(settings, 'COMPANY_CONTEXT_ENABLED', False)
    selection = request.session.get('company_selection', '1') if enabled else '1'
    selection = getattr(request, 'selector_context', selection)
    names = {'1': 'Mercadovet', '2': 'MVet Agro', 'group': 'Grupo MVet'}
    from apps.crm.access import can_operate
    from apps.inventory.planning import planning_access
    primary_plan = selection == '1' and getattr(request.user, 'is_active', False) and planning_access(request.user, 1)
    return {'show_primary_planning': primary_plan,
            'show_agro_crm': selection == '2' and can_operate(request.user, 2),
            'show_primary_crm': selection == '1' and can_operate(request.user),
            **secondary_menu(request, selection), 'secondary_context': selection != '1',
            'company_context_enabled': enabled, 'company_context_selection': selection,
            'company_context_name': names.get(selection, 'Selecionar empresa')}
