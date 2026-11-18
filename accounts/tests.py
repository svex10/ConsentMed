from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from patients.models import PatientProfile


class PatientAccountFlowTests(TestCase):
    def setUp(self):
        self.signup_url = reverse("signup") + "?role=patient"
        self.signup_data = {
            "nom": "Dupont",
            "prenom": "Camille",
            "date_naissance": (timezone.localdate() - timedelta(days=365 * 30)).isoformat(),
            "sexe": PatientProfile.Sex.FEMALE,
            "email": "camille@example.com",
            "telephone": "+212600000000",
            "cin": "AB123456",
            "adresse": "Rabat",
            "password1": "Un-Mot-De-Passe-7!",
            "password2": "Un-Mot-De-Passe-7!",
            "cgu": "on",
        }

    def test_patient_signup_creates_user_and_profile_then_redirects_to_dashboard(self):
        response = self.client.post(self.signup_url, self.signup_data)

        self.assertRedirects(response, reverse("patients:dashboard"))
        user = get_user_model().objects.get(email="camille@example.com")
        self.assertTrue(user.check_password(self.signup_data["password1"]))
        profile = PatientProfile.objects.get(user=user)
        self.assertEqual(profile.cin, "AB123456")
        self.assertEqual(profile.sex, PatientProfile.Sex.FEMALE)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_patient_login_redirects_to_dashboard(self):
        self.client.post(self.signup_url, self.signup_data)
        self.client.logout()

        response = self.client.post(reverse("login"), {
            "email": "CAMILLE@example.com",
            "password": self.signup_data["password1"],
        })

        self.assertRedirects(response, reverse("patients:dashboard"))

    def test_invalid_password_confirmation_does_not_create_account(self):
        data = {**self.signup_data, "password2": "Different-Pass-8!"}

        response = self.client.post(self.signup_url, data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Les deux mots de passe ne correspondent pas.")
        self.assertFalse(get_user_model().objects.filter(email="camille@example.com").exists())
