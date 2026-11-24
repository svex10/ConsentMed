from datetime import timedelta
from io import BytesIO
import re
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import FileSystemStorage
from django.core import mail
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from administration.models import Etablissement, Justificatif
from administration.services import assign_user_role
from patients.models import (
    AccessLog, AccessRequest, AccessRequestCategory, Consent, ConsentCategory,
    ConsentProfessional, MedicalDocument, PatientProfile,
)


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
        self.assertRegex(profile.access_code, r"^CM-[0-9A-F]{32}$")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        profile_response = self.client.get(reverse("patients:profile"))
        self.assertContains(profile_response, profile.access_code)

    def test_patient_login_redirects_to_dashboard(self):
        self.client.post(self.signup_url, self.signup_data)
        self.client.logout()

        response = self.client.post(reverse("login"), {
            "email": "CAMILLE@example.com",
            "password": self.signup_data["password1"],
        })

        self.assertRedirects(response, reverse("patients:dashboard"))
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_admin_login_redirects_to_administration_console(self):
        admin_user = get_user_model().objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="Un-Mot-De-Passe-7!",
        )

        response = self.client.post(reverse("login"), {
            "email": admin_user.email,
            "password": "Un-Mot-De-Passe-7!",
        })

        self.assertRedirects(response, reverse("administration:supervision"))

    def test_authenticated_admin_home_redirects_to_console(self):
        admin_user = get_user_model().objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("home"))

        self.assertRedirects(response, reverse("administration:supervision"))

    def test_public_home_remains_available_to_anonymous_visitors(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)

    def test_custom_403_and_404_pages_are_rendered(self):
        not_found = self.client.get("/route-inexistante/")
        self.assertContains(not_found, "Page introuvable", status_code=404)

        patient = get_user_model().objects.create_user(
            username="forbidden-patient@example.com",
            email="forbidden-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        self.client.force_login(patient)
        forbidden = self.client.get(reverse("establishment_profile"))
        self.assertContains(forbidden, "Accès refusé", status_code=403)

    def test_csrf_rejection_displays_custom_forbidden_page(self):
        user = get_user_model().objects.create_user(
            username="csrf-patient@example.com",
            email="csrf-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)

        response = client.post(
            reverse("patients:logout"),
            HTTP_ORIGIN="null",
        )

        self.assertContains(response, "Accès refusé", status_code=403)

    def test_invalid_password_confirmation_does_not_create_account(self):
        data = {**self.signup_data, "password2": "Different-Pass-8!"}

        response = self.client.post(self.signup_url, data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Les deux mots de passe ne correspondent pas.")
        self.assertFalse(get_user_model().objects.filter(email="camille@example.com").exists())

    def test_professional_signup_creates_an_inactive_pending_profile(self):
        response = self.client.post(reverse("signup") + "?role=professionnel", {
            "nom": "Alami",
            "prenom": "Samir",
            "email": "samir@example.com",
            "telephone": "+212600000000",
            "profession": "Médecin",
            "specialite": "Cardiologie",
            "numero_ordre": "MED-MA-45821",
            "etablissement": "Clinique Al Amal",
            "password1": "Un-Mot-De-Passe-7!",
            "password2": "Un-Mot-De-Passe-7!",
            "cgu": "on",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demande d’inscription reçue")
        user = get_user_model().objects.get(email="samir@example.com")
        profile = ConsentProfessional.objects.get(user=user)
        self.assertFalse(user.is_active)
        self.assertFalse(profile.is_active)
        self.assertEqual(profile.verification_status, ConsentProfessional.VerificationStatus.PENDING)
        self.assertTrue(user.groups.filter(name="Professionnel").exists())
        self.client.post(reverse("login"), {
            "email": "samir@example.com",
            "password": "Un-Mot-De-Passe-7!",
        })
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_establishment_signup_creates_a_pending_organization_and_inactive_account(self):
        response = self.client.post(reverse("signup") + "?role=etablissement", {
            "responsable_nom": "Mansouri",
            "responsable_prenom": "Nadia",
            "nom_etablissement": "Clinique Al Amal",
            "type_etablissement": "Clinique",
            "numero_autorisation": "ICE-123456",
            "ville": "Rabat",
            "adresse": "1 rue de la Santé",
            "telephone": "+212522000000",
            "email": "contact@alamal.example",
            "responsable_fonction": "Directrice",
            "password1": "Un-Mot-De-Passe-7!",
            "password2": "Un-Mot-De-Passe-7!",
            "cgu": "on",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demande d’inscription reçue")
        user = get_user_model().objects.get(email="contact@alamal.example")
        organization = Etablissement.objects.get(compte_responsable=user)
        self.assertFalse(user.is_active)
        self.assertEqual(organization.statut, Etablissement.Statut.EN_ATTENTE)
        self.assertTrue(user.groups.filter(name="Établissement").exists())


class ProfessionalMockupTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="professional@example.com",
            email="professional@example.com",
            password="Un-Mot-De-Passe-7!",
            is_active=True,
        )
        self.profile = ConsentProfessional.objects.create(
            user=self.user,
            name="Samir Alami",
            profession="Médecin",
            specialty="Cardiologie",
            registration_number="MED-MA-45821",
            verification_status=ConsentProfessional.VerificationStatus.APPROVED,
            is_active=True,
        )
        assign_user_role(self.user, "Professionnel")
        self.patient = get_user_model().objects.create_user(
            username="patient@example.com",
            email="patient@example.com",
            password="Un-Mot-De-Passe-7!",
            first_name="Camille",
            last_name="Dupont",
        )
        self.patient_profile = PatientProfile.objects.create(
            user=self.patient, access_code="CM-" + "A" * 32,
        )

    def test_all_professional_mockups_render(self):
        pending_request = AccessRequest.objects.create(
            patient=self.patient,
            professional=self.profile,
            purpose=Consent.Purpose.CARE,
        )
        AccessRequestCategory.objects.create(
            request=pending_request, category=MedicalDocument.Category.LABORATORY,
        )
        refused_request = AccessRequest.objects.create(
            patient=self.patient,
            professional=self.profile,
            purpose=Consent.Purpose.CARE,
            status=AccessRequest.Status.REFUSED,
            responded_at=timezone.now(),
        )
        consent = Consent.objects.create(
            patient=self.patient,
            professional=self.profile,
            professional_name=self.profile.name,
            purpose=Consent.Purpose.CARE,
            starts_on=timezone.localdate(),
            ends_on=timezone.localdate() + timedelta(days=14),
            status=Consent.Status.ACTIVE,
        )
        ConsentCategory.objects.create(
            consent=consent, category=MedicalDocument.Category.LABORATORY,
        )
        self.client.force_login(self.user)
        for page_name in (f"page{number}" for number in range(1, 9)):
            with self.subTest(page=page_name):
                query = {
                    "page4": f"?demande={pending_request.pk}",
                    "page5": f"?demande={refused_request.pk}",
                    "page7": f"?consent={consent.pk}",
                }.get(page_name, "")
                response = self.client.get(reverse(page_name) + query)
                self.assertEqual(response.status_code, 200)

    def test_patient_cannot_open_professional_pages(self):
        self.client.force_login(self.patient)

        response = self.client.get(reverse("page1"))

        self.assertEqual(response.status_code, 403)

    def test_professional_cannot_open_patient_workspace(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("patients:dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_professional_can_request_access_only_with_patient_shared_code(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("page3"), {
            "patient_code": self.patient_profile.access_code.lower(),
            "categories": [MedicalDocument.Category.LABORATORY],
            "purpose": Consent.Purpose.CARE,
        })

        request = AccessRequest.objects.get(patient=self.patient, professional=self.profile)
        self.assertRedirects(response, f"{reverse('page4')}?demande={request.pk}")
        self.assertEqual(
            list(request.categories.values_list("category", flat=True)),
            [MedicalDocument.Category.LABORATORY],
        )

    def test_professional_can_save_contact_profile_fields_without_editing_registration_number(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("page2"), {
            "first_name": "Sami",
            "last_name": "Alami",
            "email": "sami@example.com",
            "profession": "Médecin spécialiste",
            "specialty": "Cardiologie",
            "organization": "Clinique Al Amal",
            "phone": "+212600111222",
        })

        self.assertRedirects(response, reverse("page2"))
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.user.email, "sami@example.com")
        self.assertEqual(self.profile.name, "Sami Alami")
        self.assertEqual(self.profile.registration_number, "MED-MA-45821")

    def test_professional_can_upload_and_view_a_processed_profile_photo(self):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="blue").save(image_buffer, format="PNG")
        self.client.force_login(self.user)

        response = self.client.post(reverse("page2"), {
            "first_name": "Samir",
            "last_name": "Alami",
            "email": self.user.email,
            "profession": self.profile.profession,
            "specialty": self.profile.specialty,
            "organization": self.profile.organization,
            "phone": self.profile.phone,
            "photo_upload": SimpleUploadedFile(
                "portrait.png", image_buffer.getvalue(), content_type="image/png",
            ),
        })

        self.assertRedirects(response, reverse("page2"))
        self.profile.refresh_from_db()
        self.assertTrue(bytes(self.profile.photo).startswith(b"\x89PNG"))
        photo_response = self.client.get(reverse("professional_photo"))
        self.assertEqual(photo_response.status_code, 200)
        self.assertEqual(photo_response["Content-Type"], "image/png")
        self.assertEqual(photo_response.content, bytes(self.profile.photo))

    def test_professional_navigation_has_a_real_logout_button(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("page1"))

        self.assertContains(response, 'action="/patient/deconnexion/"')
        self.assertContains(response, ">Déconnexion</button>")

    def test_access_request_with_unknown_patient_code_is_not_created(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("page3"), {
            "patient_code": "CM-" + "B" * 32,
            "categories": [MedicalDocument.Category.LABORATORY],
            "purpose": Consent.Purpose.CARE,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aucun patient ne correspond à ce code.")
        self.assertFalse(AccessRequest.objects.exists())

    def test_professional_dossier_shows_only_consented_categories_and_logs_access(self):
        consent = Consent.objects.create(
            patient=self.patient,
            professional=self.profile,
            professional_name=self.profile.name,
            purpose=Consent.Purpose.CARE,
            starts_on=timezone.localdate(),
            ends_on=timezone.localdate() + timedelta(days=14),
            status=Consent.Status.ACTIVE,
        )
        ConsentCategory.objects.create(
            consent=consent, category=MedicalDocument.Category.LABORATORY,
        )
        allowed_document = MedicalDocument.objects.create(
            patient=self.patient,
            reference="LAB-1",
            title="Analyse autorisée",
            category=MedicalDocument.Category.LABORATORY,
            document_date=timezone.localdate(),
        )
        MedicalDocument.objects.create(
            patient=self.patient,
            reference="IMG-1",
            title="Imagerie non autorisée",
            category=MedicalDocument.Category.IMAGING,
            document_date=timezone.localdate(),
        )
        self.client.force_login(self.user)

        response = self.client.get(f"{reverse('page7')}?consent={consent.pk}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, allowed_document.title)
        self.assertNotContains(response, "Imagerie non autorisée")
        self.assertTrue(AccessLog.objects.filter(
            professional=self.profile, patient=self.patient, consent=consent,
            result=AccessLog.Result.ALLOWED,
        ).exists())


class EstablishmentWorkspaceTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="manager@example.com",
            email="manager@example.com",
            password="Un-Mot-De-Passe-7!",
            is_active=True,
        )
        assign_user_role(self.user, "Établissement")
        self.organization = Etablissement.objects.create(
            nom="Clinique Al Amal",
            type="Clinique",
            identifiant_legal="ICE-ETAB-1",
            ville="Rabat",
            adresse="1 rue de la Santé",
            responsable="Nadia Mansouri",
            email="manager@example.com",
            telephone="+212522000000",
            compte_responsable=self.user,
            statut=Etablissement.Statut.VALIDE,
        )
        self.client.force_login(self.user)

    def test_establishment_dashboard_shows_saved_organization_details(self):
        response = self.client.get(reverse("establishment_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.organization.nom)
        self.assertContains(response, "Professionnels")
        self.assertContains(response, 'action="/patient/deconnexion/"')
        self.assertContains(response, "</svg>Déconnexion")

    def test_non_establishment_role_cannot_open_establishment_workspace(self):
        patient = get_user_model().objects.create_user(
            username="patient-role@example.com",
            email="patient-role@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        assign_user_role(patient, "Patient")
        self.client.force_login(patient)

        response = self.client.get(reverse("establishment_dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_establishment_manager_can_update_contact_details(self):
        response = self.client.post(reverse("establishment_profile"), {
            "profile-adresse": "2 avenue des soins",
            "profile-email": "contact@alamal.example",
            "profile-telephone": "+212522111111",
            "profile-responsable": "Nadia Mansouri",
            "profile-fonction_responsable": "Directrice",
            "save_profile": "1",
        })

        self.assertRedirects(response, reverse("establishment_profile"))
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.adresse, "2 avenue des soins")
        self.assertEqual(self.organization.email, "contact@alamal.example")

    def test_establishment_manager_can_upload_and_view_a_processed_logo(self):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="green").save(image_buffer, format="PNG")

        response = self.client.post(reverse("establishment_profile"), {
            "profile-adresse": self.organization.adresse,
            "profile-email": self.organization.email,
            "profile-telephone": self.organization.telephone,
            "profile-responsable": self.organization.responsable,
            "profile-fonction_responsable": self.organization.fonction_responsable,
            "profile-logo_upload": SimpleUploadedFile(
                "logo.png", image_buffer.getvalue(), content_type="image/png",
            ),
            "save_profile": "1",
        })

        self.assertRedirects(response, reverse("establishment_profile"))
        self.organization.refresh_from_db()
        self.assertTrue(bytes(self.organization.logo).startswith(b"\x89PNG"))
        logo_response = self.client.get(reverse("establishment_logo"))
        self.assertEqual(logo_response.status_code, 200)
        self.assertEqual(logo_response["Content-Type"], "image/png")
        self.assertEqual(logo_response.content, bytes(self.organization.logo))

    def test_establishment_manager_can_add_a_private_pdf_justificatif(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                Justificatif._meta.get_field("fichier"),
                "storage",
                FileSystemStorage(location=temp),
            ):
                response = self.client.post(
                    reverse("establishment_profile"),
                    {
                        "document-nom": "Autorisation d’exercice",
                        "document-fichier": SimpleUploadedFile(
                            "autorisation.pdf", b"%PDF-1.4\ncontenu de test",
                            content_type="application/pdf",
                        ),
                        "upload_document": "1",
                    },
                )

        self.assertRedirects(response, reverse("establishment_profile"))
        document = Justificatif.objects.get(etablissement=self.organization)
        self.assertEqual(document.nom, "Autorisation d’exercice")

    def test_establishment_manager_can_download_only_its_own_justificatifs(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                Justificatif._meta.get_field("fichier"),
                "storage",
                FileSystemStorage(location=temp),
            ):
                document = Justificatif.objects.create(
                    etablissement=self.organization,
                    nom="Autorisation",
                    fichier=SimpleUploadedFile(
                        "autorisation.pdf", b"%PDF-1.4\ncontenu",
                        content_type="application/pdf",
                    ),
                )
                response = self.client.get(reverse(
                    "establishment_document", kwargs={"pk": document.pk},
                ))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
                response.close()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="reset@example.com",
            email="reset@example.com",
            password="Un-Mot-De-Passe-7!",
            is_active=True,
        )

    def test_password_reset_email_link_changes_password(self):
        response = self.client.post(reverse("password_reset"), {
            "email": self.user.email,
        })

        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        match = re.search(r"/password-reset/([^/]+)/([^/\s]+)/", mail.outbox[0].body)
        self.assertIsNotNone(match)
        reset_url = reverse("password_reset_confirm", kwargs={
            "uidb64": match.group(1),
            "token": match.group(2),
        })
        response = self.client.get(reset_url)
        self.assertEqual(response.status_code, 302)
        reset_url = response.url
        response = self.client.get(reset_url)
        self.assertContains(response, "Choisir un nouveau mot de passe")

        response = self.client.post(reset_url, {
            "new_password1": "Un-Nouveau-Mot-De-Passe-8!",
            "new_password2": "Un-Nouveau-Mot-De-Passe-8!",
        })

        self.assertRedirects(response, reverse("password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Un-Nouveau-Mot-De-Passe-8!"))

    def test_unknown_email_gets_generic_confirmation_without_email(self):
        response = self.client.post(reverse("password_reset"), {
            "email": "inconnu@example.com",
        })

        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(mail.outbox, [])
