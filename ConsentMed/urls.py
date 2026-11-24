"""
URL configuration for ConsentMed project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.urls import reverse_lazy
from django.views.generic import RedirectView
from accounts import views
from accounts import professional_views
from administration import establishment_views

urlpatterns = [
    path("administration/", include("administration.urls")),
    path('patient/', include('patients.urls')),
    path('admin/', RedirectView.as_view(
        pattern_name='administration:supervision',
        permanent=False,
    ), name='admin_platform'),
    path('django-admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('signup/', views.signup_view, name='signup'),
    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset.html',
            email_template_name='accounts/password_reset_email.txt',
            subject_template_name='accounts/password_reset_subject.txt',
            success_url=reverse_lazy('password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'password-reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset_confirm.html',
            success_url=reverse_lazy('password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'password-reset/complete/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='accounts/password_reset_complete.html',
        ),
        name='password_reset_complete',
    ),
    path('etablissement/', establishment_views.tableau_de_bord, name='establishment_dashboard'),
    path('etablissement/profil/', views.establishment_profile, name='establishment_profile'),
    path('etablissement/', include(('administration.establishment_urls', 'etablissement'), namespace='etablissement')),
    path('invitation/etablissement/<str:token>/', views.accept_establishment_invitation, name='accept_establishment_invitation'),
    path('etablissement/logo/', views.establishment_logo, name='establishment_logo'),
    path('etablissement/documents/<int:pk>/', views.establishment_document, name='establishment_document'),
    path('403/', views.error_403, name='error_403'),
    path('404/', views.error_404, name='error_404'),
    path('session-expired/', views.session_expired, name='session_expired'),
    path('professionnel/', professional_views.page1, name='page1'),
    path('professionnel/profil/', professional_views.page2, name='page2'),
    path('professionnel/profil/photo/', professional_views.professional_photo, name='professional_photo'),
    path('professionnel/demande-acces/', professional_views.page3, name='page3'),
    path('professionnel/resultat-acces/autorise/', professional_views.page4, name='page4'),
    path('professionnel/resultat-acces/refuse/', professional_views.page5, name='page5'),
    path('professionnel/autorisations/', professional_views.page6, name='page6'),
    path('professionnel/dossier/', professional_views.page7, name='page7'),
    path('professionnel/historique/', professional_views.page8, name='page8'),
    path('maquettes/', include('patient_maquettes.urls')),
]

handler403 = 'accounts.views.error_403'
handler404 = 'accounts.views.error_404'