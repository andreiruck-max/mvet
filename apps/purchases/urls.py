from django.urls import path
from . import agro_invoices, agro_needs, agro_transfers, views
from . import agro_suppliers
from . import agro_views
urlpatterns=[
    path('agro/compras/<int:pk>/tributos/', agro_views.tax, name='agro_purchase_tax'),
    path('agro/compras/', agro_views.listing, name='agro_purchases'),
    path('agro/compras/produtos/', agro_views.products, name='agro_purchase_products'),
    path('agro/compras/nova/', agro_views.edit, name='agro_purchase_new'),
    path('agro/compras/<int:pk>/editar/', agro_views.edit, name='agro_purchase_edit'),
    path('agro/compras/<int:pk>/', agro_views.detail, name='agro_purchase_detail'),
    path('agro/compras/<int:pk>/acao/', agro_views.action, name='agro_purchase_action'),
    path('agro/fornecedores/', agro_suppliers.directory, name='agro_suppliers'),
    path('agro/fornecedores/novo/', agro_suppliers.edit, name='agro_supplier_new'),
    path('agro/fornecedores/<int:pk>/', agro_suppliers.detail, name='agro_supplier_detail'),
    path('agro/fornecedores/<int:pk>/editar/', agro_suppliers.edit, name='agro_supplier_edit'),
    path('agro/fornecedores/<int:pk>/resumo/', agro_suppliers.summary, name='agro_supplier_summary'),
    path("agro/necessidades/", agro_needs.needs, name="agro_needs"),
    path('agro/notas/<int:pk>/parcelas/', agro_transfers.post_payables, name='agro_payables'),
    path('agro/notas/<int:pk>/transferencia/', agro_transfers.post_transfer, name='agro_transfer'),
    path('agro/notas/<int:pk>/produtos/', agro_invoices.reconcile, name='agro_invoice_reconcile'),
    path('agro/notas/', agro_invoices.intake, name='agro_invoice_intake'),
    path('<int:pk>/tributos/',views.purchase_tax_obligation,name='purchase_tax_obligation'),
    path('<int:pk>/confirmar-receber/',views.purchase_confirm_receive,name='purchase_confirm_receive'),
    path('',views.purchase_list,name='purchases'),path('nova/',views.purchase_edit,name='purchase_new'),
    path('<int:pk>/',views.purchase_detail,name='purchase_detail'),path('<int:pk>/editar/',views.purchase_edit,name='purchase_edit'),
    path('<int:pk>/confirmar/',views.purchase_confirm,name='purchase_confirm'),path('<int:pk>/receber/',views.purchase_receive,name='purchase_receive'),path('<int:pk>/cancelar/',views.purchase_cancel,name='purchase_cancel'),
    path('fornecedores/',views.supplier_list,name='suppliers'),path('fornecedores/novo/',views.supplier_edit,name='supplier_new'),path('fornecedores/<int:pk>/',views.supplier_detail,name='supplier_detail'),path('fornecedores/<int:pk>/editar/',views.supplier_edit,name='supplier_edit'),
]
