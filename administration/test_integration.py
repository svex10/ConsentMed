from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone


@skipUnless(apps.is_installed("patients"), "Ces tests nécessitent la partie B.")
@override_settings(
    CONSENTMED_CONSENT_SUMMARY="administration.dashboard.patient_consent_counts",
)
class PatientIntegrationTests(TestCase):
    password = "Patient-De-Test-567!"

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.admin = user_model.objects.create_superuser("test-admin-e")
        cls.patient = user_model.objects.create_user("test-patient-b", password=cls.password)
        from patients.models import PatientProfile

        cls.patient_profile = PatientProfile.objects.create(user=cls.patient)

    def test_supervision_reports_effective_patient_consent_status(self):
        from patients.models import Consent

        today = timezone.localdate()
        states = (
            (Consent.Status.ACTIVE, -1, 0),
            (Consent.Status.ACTIVE, -5, -1),
            (Consent.Status.ACTIVE, 1, 5),
            (Consent.Status.DRAFT, 1, 5),
            (Consent.Status.REVOKED, -1, 1),
        )
        for status, start, end in states:
            Consent.objects.create(
                patient=self.patient,
                professional_name="Professionnel de test",
                purpose=Consent.Purpose.CARE,
                status=status,
                starts_on=today + timedelta(days=start),
                ends_on=today + timedelta(days=end),
            )

        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:supervision"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["consentements_total"], 5)
        self.assertEqual(response.context["consentements_actifs"], 1)
        self.assertEqual(
            {item["statut"]: item["valeur"] for item in response.context["consentements_legende"]},
            {"ACTIVE": 1, "DRAFT": 1, "EXPIRED": 1, "REVOKED": 1, "À venir": 1},
        )

    def test_patient_can_use_part_b_but_not_administration(self):
        response = self.client.post(reverse("administration:connexion"), {
            "username": self.patient.get_username(),
            "password": self.password,
        })
        self.assertContains(response, "Ce compte n’a pas accès à l’administration.")
        self.assertFalse(response.wsgi_request.user.is_authenticated)

        self.client.force_login(self.patient)
        response = self.client.get(reverse("administration:supervision"))
        self.assertEqual(response.status_code, 403)
        self.assertIn("no-store", response.headers["Cache-Control"])
        for page in ("dashboard", "consents", "integrity", "fhir_export"):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(reverse(f"patients:{page}")).status_code, 200)

    def test_admin_deletion_preserves_patient_profile(self):
        from patients.models import PatientProfile

        profile = self.patient_profile
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("administration:supprimer_utilisateur", args=(self.patient.pk,)),
            {"confirmation": self.patient.get_username()},
            follow=True,
        )
        self.assertContains(response, "Désactivez-le pour conserver son dossier.")
        self.assertTrue(PatientProfile.objects.filter(pk=profile.pk).exists())

    def test_journal_failure_does_not_interrupt_patient_login(self):
        with patch("administration.services.audit", side_effect=DatabaseError("Test")):
            with self.assertLogs("administration.services", level="ERROR"):
                logged_in = self.client.login(
                    username=self.patient.get_username(), password=self.password,
                )
        self.assertTrue(logged_in)
        self.assertEqual(self.client.get(reverse("patients:dashboard")).status_code, 200)
