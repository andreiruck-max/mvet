from django.urls import path
from . import views
from .group_stock import group_stock
from apps.integrations.stock_views import comparison, catalog
from .history_views import inventory_report
urlpatterns=[
 path('agro/estoque/', views.agro_inventory, name='agro_inventory'),
 path("grupo/posicao/", group_stock, name="group_stock"),
 path("transferir-varios/", views.transfer_batch_new, name="transfer_batch"),
 path("conferir-bling/cadastrar/", catalog, name="bling_product_catalog"),
 path("conferir-bling/", comparison, name="bling_stock_comparison"),
 path("conciliar/modelo/", views.inventory_template, name="inventory_template"),
 path("conciliar/", views.reconcile_inventory, name="inventory_reconcile"),
 path("precos/", views.pricing, name="stock_pricing"),
 path("produtos/<int:pk>/preco/", views.pricing, name="product_pricing"),
 path('agro/planejar-compra/', views.planning, {'company_id': 2}, name='agro_purchase_planning'),
 path('planejar-compra/', views.planning, name='purchase_planning'),
 path('produtos/<int:pk>/contar/<int:location_id>/', views.product_count, name='product_count'),
 path('produtos/<int:pk>/inativar/', views.product_inactivate, name='product_inactivate'),
 path('produtos/',views.products,name='products'),path('produtos/novo/',views.product_edit,name='product_new'),
 path('produtos/<int:pk>/',views.product_detail,name='product_detail'),path('produtos/<int:pk>/editar/',views.product_edit,name='product_edit'),
 path('produtos/<int:pk>/excluir/',views.product_remove,name='product_remove'),path('produtos/<int:pk>/componentes/',views.components,name='components'),
 path('movimentos/',views.operations,name='operations'),path('movimentos/novo/',views.operation_new,name='operation_new'),
 path('movimentos/<int:pk>/',views.operation_detail,name='operation_detail'),
 path('cadastros/<str:kind>/',views.named,name='named'),path('cadastros/<str:kind>/<int:pk>/',views.named,name='named_edit'),
 path("relatorio/", inventory_report, name="inventory_report"),
 path("relatorio/<int:pk>/", inventory_report, name="inventory_saved"),
]
