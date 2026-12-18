from django.contrib.auth.views import LogoutView
from django.urls import path

from . import (
    access_history_views, access_request_views, blockchain_transaction_views,
    consent_views, fhir_api, fhir_views, integrity_views, views,
)

app_name = "patients"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("profil/", views.profile, name="profile"),
    path("profil/photo/", views.profile_photo, name="profile_photo"),
    path("profil/mot-de-passe/", views.password_change, name="password_change"),
    path("dossier/", views.medical_records, name="medical_records"),
    path("dossier/<int:pk>/", views.medical_document, name="medical_document"),
    path("dossier/<int:pk>/telecharger/", views.medical_document_download, name="medical_document_download"),
    path("consentements/", views.consents, name="consents"),
    path("consentements/nouveau/", consent_views.consent_create, name="consent_create"),
    path("consentements/<int:pk>/", consent_views.consent_detail, name="consent_detail"),
    path("consentements/<int:pk>/modifier/", consent_views.consent_edit, name="consent_edit"),
    path("consentements/<int:pk>/revoquer/", consent_views.consent_revoke, name="consent_revoke"),
    path("demandes-acces/", access_request_views.access_requests, name="access_requests"),
    path("demandes-acces/<int:request_pk>/approuver/", consent_views.consent_create, name="access_request_approve"),
    path("demandes-acces/<int:pk>/refuser/", access_request_views.access_request_refuse, name="access_request_refuse"),
    path("historique-acces/", access_history_views.access_history, name="access_history"),
    path("historique-acces/export.csv", access_history_views.access_history_csv, name="access_history_csv"),
    path(
        "transactions-blockchain/",
        blockchain_transaction_views.blockchain_transactions,
        name="blockchain_transactions",
    ),
    path("integrite/", integrity_views.integrity, name="integrity"),
    path("export-fhir/", fhir_views.fhir_export, name="fhir_export"),
    path("export-fhir/export.json", fhir_views.fhir_download, name="fhir_download"),
    path("export-fhir/publier/", fhir_views.fhir_publish, name="fhir_publish"),
    path("api/fhir/export.json", fhir_api.patient_fhir_bundle, name="fhir_api"),
    path("deconnexion/", LogoutView.as_view(next_page="home"), name="logout"),
]
