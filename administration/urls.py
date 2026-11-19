from django.urls import path
from . import views
app_name = 'administration'
urlpatterns = [
    path('',views.supervision,name='supervision'),
    path('connexion/',views.ConnexionView.as_view(),name='connexion'),
    path('deconnexion/',views.DeconnexionView.as_view(),name='deconnexion'),
    path('utilisateurs/',views.utilisateurs,name='utilisateurs'),
    path('utilisateurs/ajouter/',views.utilisateur_form,name='utilisateur_ajouter'),
    path('utilisateurs/<int:pk>/modifier/',views.utilisateur_form,name='utilisateur_modifier'),
    path('utilisateurs/<int:pk>/professionnel/',views.professionnel_detail,name='professionnel_detail'),
    path('utilisateurs/<int:pk>/statut/',views.changer_statut_utilisateur,name='changer_statut_utilisateur'),
    path('utilisateurs/<int:pk>/supprimer/',views.supprimer_utilisateur,name='supprimer_utilisateur'),
    path('roles/',views.roles,name='roles'),
    path('etablissements/',views.etablissements,name='etablissements'),
    path('etablissements/ajouter/',views.etablissement_form,name='etablissement_ajouter'),
    path('etablissements/<int:pk>/',views.etablissement_detail,name='etablissement_detail'),
    path('etablissements/<int:pk>/statut/',views.etablissement_statut,name='etablissement_statut'),
    path('documents/<int:pk>/',views.document,name='document'),
    path('journaux/',views.journaux,name='journaux'),
    path('journaux/export/',views.export_journaux,name='export_journaux'),
]
