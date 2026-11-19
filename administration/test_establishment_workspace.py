import json
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from administration.models import (
    EchangeEtablissement,
    Etablissement,
    ProfessionnelEtablissement,
    ServiceEtablissement,
)
from administration.services import assign_user_role
from patients.models import (
    AccessLog,
    AccessRequest,
    Consent,
    ConsentCategory,
    ConsentProfessional,
    MedicalDocument,
    MedicalResult,
    PatientProfile,
)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EstablishmentPartDTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.manager = user_model.objects.create_user(
            username='manager-part-d@example.com',
            email='manager-part-d@example.com',
            password='Secure-Manager-Password-53!',
            is_active=True,
        )
        assign_user_role(self.manager, 'Établissement')
        self.organization = Etablissement.objects.create(
            nom='Clinique Part D',
            type='Clinique',
            identifiant_legal='ICE-PART-D-1',
            ville='Rabat',
            responsable='Responsable D',
            email=self.manager.email,
            compte_responsable=self.manager,
            statut=Etablissement.Statut.VALIDE,
        )
        self.partner = Etablissement.objects.create(
            nom='Centre Partenaire',
            type='Hôpital',
            identifiant_legal='ICE-PART-D-2',
            ville='Salé',
            responsable='Responsable partenaire',
            statut=Etablissement.Statut.VALIDE,
        )
        self.client.force_login(self.manager)

    def create_professional(self, email='doctor-part-d@example.com', name='Dr. Samira Test'):
        user = get_user_model().objects.create_user(
            username=email, email=email, password='Secure-Doctor-Password-53!', is_active=True,
        )
        assign_user_role(user, 'Professionnel')
        profile = ConsentProfessional.objects.create(
            user=user,
            name=name,
            profession='Médecin',
            specialty='Cardiologie',
            verification_status=ConsentProfessional.VerificationStatus.APPROVED,
            is_active=True,
        )
        return user, profile

    def test_dashboard_and_team_service_pages_render_real_metrics(self):
        service = ServiceEtablissement.objects.create(
            etablissement=self.organization, nom='Cardiologie',
        )
        _, professional = self.create_professional()
        ProfessionnelEtablissement.objects.create(
            etablissement=self.organization,
            professionnel=professional,
            service=service,
            nom=professional.name,
            email=professional.user.email,
            specialite=professional.specialty,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        )
        AccessRequest.objects.create(
            patient=get_user_model().objects.create_user(
                username='patient-pending@example.com', email='patient-pending@example.com',
            ),
            professional=professional,
            purpose=Consent.Purpose.CARE,
        )

        dashboard = self.client.get(reverse('establishment_dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.context['professional_count'], 1)
        self.assertEqual(dashboard.context['service_count'], 1)
        self.assertEqual(dashboard.context['pending_request_count'], 1)

        team = self.client.get(reverse('etablissement:professionnels'))
        self.assertContains(team, professional.name)
        service_page = self.client.get(reverse('etablissement:services'))
        self.assertContains(service_page, 'Cardiologie')
        request_page = self.client.get(reverse('etablissement:access_requests'))
        self.assertContains(request_page, professional.name)
        self.assertContains(request_page, 'PAT-')
        self.assertNotContains(request_page, 'patient-pending@example.com')

    def test_service_creation_duplicate_and_safe_deletion(self):
        create_url = reverse('etablissement:service_create')
        response = self.client.post(create_url, {'nom': 'Urgences'})
        self.assertRedirects(response, reverse('etablissement:services'))
        response = self.client.post(create_url, {'nom': 'Urgences'})
        self.assertEqual(response.status_code, 400)
        service = ServiceEtablissement.objects.get(nom='Urgences')

        _, professional = self.create_professional()
        ProfessionnelEtablissement.objects.create(
            etablissement=self.organization,
            professionnel=professional,
            service=service,
            nom=professional.name,
            email=professional.user.email,
            specialite=professional.specialty,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        )
        self.client.post(reverse('etablissement:service_delete', args=[service.pk]))
        self.assertTrue(ServiceEtablissement.objects.filter(pk=service.pk).exists())
        self.assertRedirects(self.client.post(
            reverse('etablissement:member_action', args=[
                self.organization.equipe.get().pk,
            ]),
            {'action': 'retirer'},
        ), reverse('etablissement:professionnels'))

        self.client.post(reverse('etablissement:service_delete', args=[service.pk]))
        self.assertFalse(ServiceEtablissement.objects.filter(pk=service.pk).exists())

    def test_invitation_email_is_hashed_and_signup_attaches_pending_professional(self):
        service = ServiceEtablissement.objects.create(
            etablissement=self.organization, nom='Cardiologie',
        )
        response = self.client.post(reverse('etablissement:invite_professional'), {
            'nom': 'Dr. Nouveau',
            'email': 'new-doctor@example.com',
            'specialite': 'Cardiologie',
            'service': service.pk,
        })
        self.assertRedirects(response, reverse('etablissement:professionnels'))
        self.assertEqual(len(mail.outbox), 1)
        member = ProfessionnelEtablissement.objects.get(email='new-doctor@example.com')
        match = re.search(r'/invitation/etablissement/([^/\s]+)/', mail.outbox[0].body)
        self.assertIsNotNone(match)
        token = match.group(1)
        self.assertNotEqual(member.invitation_hash, token)

        self.client.logout()
        invitation_url = reverse('accept_establishment_invitation', kwargs={'token': token})
        invitation_page = self.client.get(invitation_url)
        self.assertContains(invitation_page, self.organization.nom)
        signup_url = f'{reverse("signup")}?role=professionnel&invitation={token}'
        signup_page = self.client.get(signup_url)
        self.assertContains(signup_page, 'value="new-doctor@example.com"')

        response = self.client.post(signup_url, {
            'nom': 'Nouveau',
            'prenom': 'Docteur',
            'email': 'new-doctor@example.com',
            'telephone': '',
            'profession': 'Médecin',
            'specialite': 'Cardiologie',
            'numero_ordre': 'ORD-PART-D-1',
            'etablissement': self.organization.nom,
            'password1': 'Secure-New-Doctor-Password-53!',
            'password2': 'Secure-New-Doctor-Password-53!',
            'cgu': 'on',
        })
        self.assertEqual(response.status_code, 200)
        member.refresh_from_db()
        self.assertEqual(member.statut, ProfessionnelEtablissement.Statut.ACTIF)
        self.assertEqual(member.professionnel.user.email, 'new-doctor@example.com')
        self.assertFalse(member.est_actif)
        self.assertContains(response, 'sera actif après la vérification')

    def test_invitation_acceptance_requires_matching_professional_account(self):
        service = ServiceEtablissement.objects.create(
            etablissement=self.organization, nom='Cardiologie',
        )
        self.client.post(reverse('etablissement:invite_professional'), {
            'nom': 'Dr. Existant',
            'email': 'existing-doctor@example.com',
            'specialite': 'Cardiologie',
            'service': service.pk,
        })
        member = ProfessionnelEtablissement.objects.get(email='existing-doctor@example.com')
        token = re.search(r'/invitation/etablissement/([^/\s]+)/', mail.outbox[0].body).group(1)
        doctor_user, professional = self.create_professional(
            email='existing-doctor@example.com', name='Dr. Existant',
        )
        invitation_url = reverse('accept_establishment_invitation', kwargs={'token': token})

        self.client.force_login(self.manager)
        denied = self.client.post(invitation_url)
        self.assertEqual(denied.status_code, 403)
        self.client.force_login(doctor_user)
        accepted = self.client.post(invitation_url)
        self.assertRedirects(accepted, invitation_url)
        member.refresh_from_db()
        self.assertEqual(member.professionnel, professional)
        self.assertTrue(member.est_actif)

    def test_requests_are_limited_to_linked_professionals(self):
        _, linked = self.create_professional()
        _, outside = self.create_professional(
            email='outside-doctor@example.com', name='Dr. Hors Équipe',
        )
        ProfessionnelEtablissement.objects.create(
            etablissement=self.organization,
            professionnel=linked,
            nom=linked.name,
            email=linked.user.email,
            specialite=linked.specialty,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        )
        patient = get_user_model().objects.create_user(
            username='request-patient@example.com', email='request-patient@example.com',
        )
        linked_request = AccessRequest.objects.create(
            patient=patient, professional=linked, purpose=Consent.Purpose.CARE,
        )
        outsider_request = AccessRequest.objects.create(
            patient=patient, professional=outside, purpose=Consent.Purpose.CARE,
        )

        response = self.client.get(reverse('etablissement:access_requests'))
        self.assertContains(response, linked.name)
        self.assertNotContains(response, outside.name)

    def test_internal_exchange_contains_only_selected_consent_data_and_is_scoped(self):
        service = ServiceEtablissement.objects.create(
            etablissement=self.organization, nom='Cardiologie',
        )
        _, professional = self.create_professional()
        member = ProfessionnelEtablissement.objects.create(
            etablissement=self.organization,
            professionnel=professional,
            service=service,
            nom=professional.name,
            email=professional.user.email,
            specialite=professional.specialty,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        )
        patient = get_user_model().objects.create_user(
            username='exchange-patient@example.com',
            email='exchange-patient@example.com',
            first_name='Patient',
            last_name='Consentant',
        )
        patient_profile = PatientProfile.objects.create(user=patient)
        today = timezone.localdate()
        consent = Consent.objects.create(
            patient=patient,
            professional=professional,
            professional_name=professional.name,
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today + timedelta(days=14),
            status=Consent.Status.ACTIVE,
        )
        ConsentCategory.objects.create(
            consent=consent, category=MedicalDocument.Category.LABORATORY,
        )
        allowed = MedicalDocument.objects.create(
            patient=patient,
            reference='LAB-PART-D',
            title='Analyse autorisée',
            category=MedicalDocument.Category.LABORATORY,
            document_date=today,
        )
        MedicalResult.objects.create(
            document=allowed, label='Hémoglobine', value='14.2', unit='g/dL',
        )
        MedicalDocument.objects.create(
            patient=patient,
            reference='IMG-PART-D',
            title='Imagerie non autorisée',
            category=MedicalDocument.Category.IMAGING,
            document_date=today,
        )
        form_data = {
            'patient_code': patient_profile.access_code,
            'professionnel': member.pk,
            'destinataire': self.partner.pk,
            'ressources': ['Observation'],
        }
        load_response = self.client.post(
            reverse('etablissement:exchange_create'),
            {**form_data, 'load_consents': '1'},
        )
        self.assertEqual(load_response.status_code, 200)
        self.assertContains(load_response, f'value="{consent.pk}"')

        created = self.client.post(
            reverse('etablissement:exchange_create'),
            {**form_data, 'consentement': consent.pk, 'send_exchange': '1'},
        )
        self.assertRedirects(created, reverse('etablissement:exchanges'))
        exchange = EchangeEtablissement.objects.get()
        bundle = json.loads(exchange.contenu_fhir)
        entries = bundle['entry']
        resources = [entry['resource'] for entry in entries]
        self.assertEqual(bundle['resourceType'], 'Bundle')
        self.assertEqual(bundle['type'], 'collection')
        full_urls = [entry['fullUrl'] for entry in entries]
        self.assertEqual(len(full_urls), len(set(full_urls)))
        resources_by_url = {
            entry['fullUrl']: entry['resource']
            for entry in entries
        }
        for resource in resources:
            subject_reference = resource.get('subject', {}).get('reference')
            if subject_reference:
                self.assertIn(subject_reference, resources_by_url)
                self.assertEqual(
                    resources_by_url[subject_reference]['resourceType'],
                    'Patient',
                )
        self.assertEqual(
            {resource['resourceType'] for resource in resources},
            {'Patient', 'Consent', 'Observation'},
        )
        consent_resource = next(
            resource for resource in resources
            if resource['resourceType'] == 'Consent'
        )
        self.assertEqual(consent_resource['status'], 'active')
        self.assertEqual(
            consent_resource['provision']['provision'][0]['type'],
            'permit',
        )
        self.assertTrue(any(
            resource.get('code', {}).get('text') == 'Hémoglobine'
            for resource in resources
        ))
        self.assertFalse(any(
            resource.get('code', {}).get('text') == 'Imagerie non autorisée'
            for resource in resources
        ))
        self.assertTrue(AccessLog.objects.filter(
            patient=patient, professional=professional, consent=consent,
            result=AccessLog.Result.ALLOWED,
        ).exists())

        receiver_user = get_user_model().objects.create_user(
            username='partner-manager@example.com',
            email='partner-manager@example.com',
            password='Secure-Partner-Password-53!',
            is_active=True,
        )
        assign_user_role(receiver_user, 'Établissement')
        self.partner.compte_responsable = receiver_user
        self.partner.save(update_fields=('compte_responsable',))

        outsider_user = get_user_model().objects.create_user(
            username='outsider-manager@example.com',
            email='outsider-manager@example.com',
            password='Secure-Outsider-Password-53!',
            is_active=True,
        )
        assign_user_role(outsider_user, 'Établissement')
        Etablissement.objects.create(
            nom='Autre structure',
            type='Clinique',
            identifiant_legal='ICE-PART-D-3',
            ville='Casablanca',
            responsable='Autre responsable',
            compte_responsable=outsider_user,
            statut=Etablissement.Statut.VALIDE,
        )
        self.client.force_login(outsider_user)
        self.assertEqual(
            self.client.get(reverse('etablissement:exchange_download', args=[exchange.pk])).status_code,
            404,
        )

        self.client.force_login(receiver_user)
        received = self.client.get(
            reverse('etablissement:exchanges'), {'direction': 'recus'},
        )
        self.assertContains(received, self.organization.nom)
        detail = self.client.get(reverse('etablissement:exchange_detail', args=[exchange.pk]))
        self.assertContains(detail, exchange.professionnel.name)
        download = self.client.get(reverse('etablissement:exchange_download', args=[exchange.pk]))
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download['Content-Type'], 'application/fhir+json; charset=utf-8')
        self.assertIn('private, no-store', download['Cache-Control'])

        ConsentCategory.objects.create(
            consent=consent, category=MedicalDocument.Category.IMAGING,
        )
        modified_download = self.client.get(
            reverse('etablissement:exchange_download', args=[exchange.pk]),
        )
        self.assertEqual(modified_download.status_code, 404)
        Consent.objects.filter(pk=consent.pk).update(status=Consent.Status.REVOKED)
        revoked_download = self.client.get(
            reverse('etablissement:exchange_download', args=[exchange.pk]),
        )
        self.assertEqual(revoked_download.status_code, 404)
        received = self.client.get(
            reverse('etablissement:exchanges'), {'direction': 'recus'},
        )
        self.assertContains(received, 'Consentement révoqué ou modifié')

    def test_exchange_without_active_consent_is_not_created(self):
        service = ServiceEtablissement.objects.create(
            etablissement=self.organization, nom='Cardiologie',
        )
        _, professional = self.create_professional()
        member = ProfessionnelEtablissement.objects.create(
            etablissement=self.organization,
            professionnel=professional,
            service=service,
            nom=professional.name,
            email=professional.user.email,
            specialite=professional.specialty,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
        )
        patient = get_user_model().objects.create_user(
            username='no-consent-patient@example.com',
            email='no-consent-patient@example.com',
        )
        profile = PatientProfile.objects.create(user=patient)
        response = self.client.post(reverse('etablissement:exchange_create'), {
            'patient_code': profile.access_code,
            'professionnel': member.pk,
            'destinataire': self.partner.pk,
            'ressources': ['Observation'],
            'load_consents': '1',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aucun consentement actif')
        self.assertFalse(EchangeEtablissement.objects.exists())

    def test_exchange_listing_respects_page_parameter(self):
        patient = get_user_model().objects.create_user(
            username='pagination-patient@example.com',
            email='pagination-patient@example.com',
        )
        _, professional = self.create_professional()
        today = timezone.localdate()
        consent = Consent.objects.create(
            patient=patient,
            professional=professional,
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today,
            status=Consent.Status.ACTIVE,
        )
        for _ in range(13):
            EchangeEtablissement.objects.create(
                expediteur=self.organization,
                destinataire=self.partner,
                patient=patient,
                professionnel=professional,
                consentement=consent,
                contenu_fhir='{}',
            )

        response = self.client.get(
            reverse('etablissement:exchanges'),
            {'direction': 'envoyes', 'page': '2'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['exchange_page'].number, 2)
        self.assertEqual(len(response.context['exchange_page'].object_list), 1)
