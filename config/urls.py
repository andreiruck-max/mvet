from apps.core.transition import panel as transition_panel
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from apps.core import views
from apps.reporting import views as reports, group_dashboard, dashboard_detail
from apps.reporting.exports import export
from apps.notifications import views as notifications
from apps.accounts.views import AuditedPasswordChangeView
from apps.accounts.access import users as user_access
from apps.accounts.access import employee_new, employee_password

from apps.inventory.views import lookup
from apps.sales.views import sale_result
from apps.purchases.views import supplier_summary
from apps.finance.views import cash_api
from apps.expenses.views import report_api as expense_report_api

from apps.core.companies import agro_activation, registry as company_registry
from apps.sales.views import configuration as tax_configuration, tax_change
from apps.accounts.company_access import access as company_user_access

from apps.accounts.company_context import context_view

urlpatterns = [
    path('contexto-empresa/', context_view, name='company_context'),
    path('empresas/agro/ativacao/', agro_activation, name='agro_activation'),
    path('empresas/', company_registry, name='company_registry'),
    path('empresas/<int:pk>/', company_registry, name='company_registry_edit'),
    path('empresas/<int:company_id>/tributacao/', tax_configuration, {'kind':'impostos'}, name='company_tax_rules'),
    path('empresas/<int:company_id>/tributacao/<int:pk>/', tax_configuration, {'kind':'impostos'}, name='company_tax_rule_edit'),
    path('empresas/<int:company_id>/tributacao/<int:pk>/aliquota/', tax_change, name='company_tax_change'),
    path('usuarios/<int:user_id>/empresas/<int:company_id>/', company_user_access, name='company_user_access'),
    path('indicadores/evolucao/', reports.evolution, name='report_evolution'),
    path('indicadores/ordem-cartoes/', reports.dashboard_order, name='dashboard_order'),
    path('comissoes/', include('apps.commissions.urls')),
    path('crm/', include('apps.crm.urls')),
    path('integracoes/bling/', include('apps.integrations.urls')),
    path('relatorios/exportar/<str:kind>/<str:format>/', export, name='report_export'),
    path('usuarios/', user_access, name='user_access_list'),
    path('usuarios/novo/', employee_new, name='employee_new'),
    path('usuarios/<int:pk>/senha/', employee_password, name='employee_password'),
    path('usuarios/<int:pk>/acessos/', user_access, name='user_access'),
    path('notificacoes/', include('apps.notifications.urls')),
    path('api/v1/notificacoes/', notifications.api, name='notifications_api'),
    path('despesas/',include('apps.expenses.urls')),
    path('api/v1/despesas/competencia/',expense_report_api,name='expense_report_api'),
    path("compras/", include("apps.purchases.urls")),
    path("api/v1/fornecedores/<int:pk>/resumo/", supplier_summary, name="supplier_summary"),
    path("vendas/", include("apps.sales.urls")),
    path("api/v1/vendas/<int:pk>/resultado/", sale_result, name="sale_result"),
    path("estoque/", include("apps.inventory.urls")),
    path("api/v1/produtos/", lookup, name="product_lookup"),
    path("entrar/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("senha/", AuditedPasswordChangeView.as_view(), name="password_change"),
    path("", views.home, name="home"),
    path("configuracoes/", views.configuration, name="configuration"),
    path("configuracoes/migracao/", transition_panel, name="transition"),
    path("indicadores/", reports.dashboard, name="dashboard"),
    path("relatorios/vendas/", reports.sales_sheet, name="sales_sheet"),
    path("relatorios/compras-a-pagar/", reports.purchase_payables, name="purchase_payables"),
    path("dre/", reports.dre, name="dre"),
    path("dre/lancamentos/", reports.dre_sources, name="dre_sources"),
    path("api/v1/dre/", reports.dre_api, name="dre_api"),
    path("financeiro/", include("apps.finance.urls")),
    path("api/v1/financeiro/diario/", cash_api, name="cash_api"),
    path("api/v1/indicadores/", reports.dashboard_api, name="dashboard_api"),
    path("grupo/indicadores/", group_dashboard.dashboard, name="group_dashboard"),
    path("api/v1/grupo/indicadores/", group_dashboard.dashboard, {'api':True}, name="group_dashboard_api"),
    path("indicadores/agro/compras/", dashboard_detail.detail, name="agro_dashboard_purchases"),
    path("indicadores/agro/parcelas/", dashboard_detail.detail, {'installments':True}, name="agro_dashboard_payables"),
    path("admin/", admin.site.urls),
]
