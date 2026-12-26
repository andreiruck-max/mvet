from django.urls import path
from . import agro_review, views, purchase_views, bulk_views, bank_views

urlpatterns = [
    path('bancos/conferencia/', bank_views.bank_overview, name='bling_bank_overview'),
    path('agro/<str:kind>/<int:pk>/', agro_review.review, name='bling_agro_review'),
    path('bancos/<int:pk>/', bank_views.statement, name='bling_bank_statement'),
    path('bancos/<int:pk>/vinculo/', bank_views.settings, name='bling_bank_settings'),
    path('bancos/<int:pk>/estado/', bank_views.status, name='bling_bank_status'),
    path('bancos/<int:pk>/atualizar/', bank_views.refresh, name='bling_bank_refresh'),
    path('automaticas/', views.schedules, name='bling_schedules'),
    path('lote/<str:kind>/',bulk_views.review,name='bling_bulk'),
    path('compras/', purchase_views.queue, name='bling_purchase_queue'),
    path('compras/consultar/', purchase_views.query, name='bling_purchase_query'),
    path('compras/<int:pk>/', purchase_views.detail, name='bling_purchase_detail'),
    path('compras/<int:pk>/atualizar/', purchase_views.refresh, name='bling_purchase_refresh'),
    path('compras/<int:pk>/<str:action>/', purchase_views.decision, name='bling_purchase_decision'),
    path('', views.queue, name='bling_queue'),
    path('consultar/', views.query, name='bling_query'),
    path('conexao/', views.connection, name='bling_connection'),
    path('conectar/', views.connect, name='bling_connect'),
    path('retorno/', views.callback, name='bling_callback'),
    path('desconectar/', views.disconnect, name='bling_disconnect'),
    path('<int:pk>/', views.detail, name='bling_detail'),
    path('<int:pk>/produto/', views.alias, name='bling_alias'),
    path('<int:pk>/<str:action>/', views.decision, name='bling_decision'),
]
