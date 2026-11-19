from django.urls import path

from . import establishment_views

app_name = 'etablissement'

urlpatterns = [
    path('professionnels/', establishment_views.professionnels, name='professionnels'),
    path('professionnels/inviter/', establishment_views.inviter_professionnel, name='invite_professional'),
    path('professionnels/<int:pk>/action/', establishment_views.action_membre, name='member_action'),
    path('services/', establishment_views.services, name='services'),
    path('services/creer/', establishment_views.creer_service, name='service_create'),
    path('services/<int:pk>/supprimer/', establishment_views.supprimer_service, name='service_delete'),
    path('demandes-acces/', establishment_views.demandes_acces, name='access_requests'),
    path('echanges/', establishment_views.echanges, name='exchanges'),
    path('echanges/nouveau/', establishment_views.nouvel_echange, name='new_exchange'),
    path('echanges/creer/', establishment_views.creer_echange, name='exchange_create'),
    path('echanges/<int:pk>/', establishment_views.detail_echange, name='exchange_detail'),
    path('echanges/<int:pk>/telecharger/', establishment_views.telecharger_echange, name='exchange_download'),
]
