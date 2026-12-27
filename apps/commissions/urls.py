from django.urls import path
from . import agro_views, views
urlpatterns=[
    path('grupo/', agro_views.group, name='group_commissions'),
    path('agro/parceiro/<int:pk>/mensal/', agro_views.closing, name='agro_commission_closing'),
    path('agro/', agro_views.index, name='agro_commissions'),
    path('agro/canal/<int:pk>/', agro_views.channel, name='agro_commission_channel'),
    path('agro/parceiro/<int:pk>/', agro_views.partner, name='agro_commission_partner'),
    path('apuracao/conferir/', views.check_history, name='commission_check_history'),
    path('apuracao/<int:pk>/titulo/', views.link_title, name='commission_link_title'),
    path('',views.index,name='commissions'),
    path('conferencia/',views.index,{'review':True},name='commission_review'),
    path('apuracao/',views.monthly,name='commission_monthly'),
    path('pagamentos/',views.payments,name='commission_payments'),
    path('pagamentos/novo/',views.payment,name='commission_payment_new'),
    path('configuracoes/',views.settings,name='commission_settings'),
    path('configuracoes/<int:pk>/',views.settings,name='commission_payee_edit'),
    path('nova/',views.create,name='commission_new'),
    path('venda/<int:sale_id>/',views.create,name='commission_sale'),
    path('<int:pk>/',views.detail,name='commission_detail'),
    path('<int:pk>/parcelas/',views.schedule,name='commission_schedule'),
    path('acao/<str:kind>/<int:pk>/',views.action,name='commission_action'),
]
