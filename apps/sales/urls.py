from apps.reporting.group_review import review
from apps.reporting.company_dre import statement
from apps.reporting.agro_sales import report as agro_sales_report
from django.urls import path
from . import agro_manual, agro_return_views, supply_views, views
urlpatterns=[
    path('agro/vendas/<int:pk>/devolucao/', agro_return_views.detail, name='agro_return'),
    path('agro/manuais/', agro_manual.index, name='agro_manual'),
    path('agro/manuais/produtos/', agro_manual.products, name='agro_manual_products'),
    path('agro/manuais/nova/', agro_manual.edit, name='agro_manual_new'),
    path('agro/manuais/<int:pk>/editar/', agro_manual.edit, name='agro_manual_edit'),
    path('agro/manuais/<int:pk>/', agro_manual.detail, name='agro_manual_detail'),
    path('agro/manuais/<int:pk>/cmv/', views.sale_correct_cost, {'agro': True}, name='agro_manual_cost'),
    path('fornecimentos/conferencia/', review, name='group_review'),
    path('agro/dre/', statement, name='agro_dre'),
    path('grupo/dre/', statement, {'group': True}, name='group_dre'),
    path('agro/relatorio/', agro_sales_report, name='agro_sales_report'),
    path('agro/configuracoes/<str:kind>/', views.configuration, {'agro': True}, name='agro_sales_configuration'),
    path('agro/configuracoes/<str:kind>/<int:pk>/', views.configuration, {'agro': True}, name='agro_sales_configuration_edit'),
    path('agro/impostos/<int:pk>/aliquota/', views.tax_change, {'agro': True}, name='agro_tax_change'),
    path('impostos/<int:pk>/aliquota/',views.tax_change,name='tax_change'),
    path('',views.sale_list,name='sales'),
    path('nova/',views.sale_edit,name='sale_new'),
    path('<int:pk>/',views.sale_detail,name='sale_detail'),
    path('<int:pk>/documento/<int:match_id>/parcelas/', supply_views.book_supply_payables, name='book_supply_payables'),
    path('<int:pk>/documento/<int:match_id>/regularizar/', supply_views.settle_supply, name='settle_supply'),
    path('<int:pk>/documento/<int:match_id>/estornar/', supply_views.release_supply_invoice, name='release_supply_invoice'),
    path('<int:pk>/origem/', supply_views.sale_supply, name='sale_supply'),
    path('<int:pk>/origem/<int:allocation_id>/nota/', supply_views.sale_supply_invoice, name='sale_supply_invoice'),
    path('<int:pk>/origem/<int:allocation_id>/estornar/', supply_views.reverse_sale_supply, name='reverse_sale_supply'),
    path('<int:pk>/editar/',views.sale_edit,name='sale_edit'),
    path('<int:pk>/corrigir-cmv/',views.sale_correct_cost,name='sale_correct_cost'),
    path('<int:pk>/corrigir/',views.sale_correct,name='sale_correct'),
    path('<int:pk>/confirmar/',views.sale_confirm,name='sale_confirm'),
    path('<int:pk>/cancelar/',views.sale_cancel,name='sale_cancel'),
    path('<int:pk>/recuperar/',views.sale_recover,name='sale_recover'),
    path('configuracoes/<str:kind>/',views.configuration,name='sales_configuration'),
    path('configuracoes/<str:kind>/<int:pk>/',views.configuration,name='sales_configuration_edit'),
]
