import tempfile
from datetime import datetime
from unittest.mock import patch
from django.core.files.storage import FileSystemStorage
from django.test import TestCase, Client, override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from .models import Etablissement, Justificatif, EvenementSecurite
from .services import audit

class ConsoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('initialiser_administration', verbosity=0)
        User = get_user_model()
        cls.admin = User.objects.create_superuser('admin','admin@example.com','Unique-Admin-Pass-923!')
        cls.patient = User.objects.create_user('patient','patient@example.com','Unique-Patient-Pass-923!')
        cls.patient.groups.add(Group.objects.get(name='Patient'))
        cls.org = Etablissement.objects.create(nom='Clinique Test', type='Clinique',identifiant_legal='TEST-001',ville='Rabat',responsable='Test')

    def setUp(self):
        self.client.force_login(self.admin)

    def url(self,name,**kwargs):
        return reverse('administration:'+name,kwargs=kwargs or None)

    def test_all_pages_render(self):
        for name in ['supervision','utilisateurs','roles','etablissements','journaux','utilisateur_ajouter','etablissement_ajouter']:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.url(name)).status_code,200)
        for name in ['utilisateur_modifier','supprimer_utilisateur']:
            self.assertEqual(self.client.get(self.url(name,pk=self.patient.pk)).status_code,200)
        self.assertEqual(self.client.get(self.url('etablissement_detail',pk=self.org.pk)).status_code,200)

    def test_anonymous_redirect_and_patient_denied(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url('utilisateurs')).status_code,302)
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get(self.url('utilisateurs')).status_code,403)
        self.assertTrue(EvenementSecurite.objects.filter(type='Accès refusé').exists())

    def test_console_permission_does_not_grant_user_management(self):
        from django.contrib.auth.models import Permission
        self.patient.user_permissions.add(Permission.objects.get(content_type__app_label='administration',codename='access_console'))
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get(self.url('supervision')).status_code,200)
        self.assertEqual(self.client.get(self.url('utilisateurs')).status_code,403)

    def test_search_and_pagination(self):
        self.assertContains(self.client.get(self.url('utilisateurs'),{'q':'patient@example.com'}),'patient@example.com')
        self.assertNotContains(self.client.get(self.url('utilisateurs'),{'q':'missing'}),'patient@example.com')
        for i in range(12): get_user_model().objects.create_user(f'extra{i}')
        response = self.client.get(self.url('utilisateurs'),{'page':2})
        self.assertEqual(response.context['page_obj'].number,2)

    def test_post_and_csrf_required(self):
        url = self.url('changer_statut_utilisateur',pk=self.patient.pk)
        self.assertEqual(self.client.get(url).status_code,405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(url,{'action':'desactiver'}).status_code,403)
        self.assertEqual(self.client.post(url,{'action':'desactiver'}).status_code,302)
        self.patient.refresh_from_db()
        self.assertFalse(self.patient.is_active)
        self.client.post(url,{'action':'activer'})
        self.patient.refresh_from_db()
        self.assertTrue(self.patient.is_active)

    def test_protected_admin_cannot_be_changed_or_deleted(self):
        for name in ['changer_statut_utilisateur','supprimer_utilisateur','utilisateur_modifier']:
            self.assertEqual(self.client.post(self.url(name,pk=self.admin.pk),{'action':'desactiver','confirmation':'admin'}).status_code,403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_create_and_edit_user(self):
        response = self.client.post(self.url('utilisateur_ajouter'),{'username':'nouveau','email':'nouveau@example.com','first_name':'Nouveau','last_name':'Test','role':'Patient','password1':'Strong-User-987234!','password2':'Strong-User-987234!'})
        self.assertEqual(response.status_code,302)
        user = get_user_model().objects.get(username='nouveau')
        self.assertTrue(user.check_password('Strong-User-987234!'))
        self.assertFalse(user.is_staff)
        response = self.client.post(self.url('utilisateur_modifier',pk=user.pk),{'email':'new@example.com','first_name':'Nouveau','last_name':'Test','role':'Professionnel','is_superuser':'on'})
        self.assertEqual(response.status_code,302)
        user.refresh_from_db()
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.groups.filter(name='Professionnel').exists())

    def test_delete_confirmation_preserves_audit(self):
        event = EvenementSecurite.objects.create(acteur=self.patient,acteur_nom='patient',type='Test',detail='Trace conservée')
        url = self.url('supprimer_utilisateur',pk=self.patient.pk)
        self.client.post(url,{'confirmation':'incorrect'})
        self.assertTrue(get_user_model().objects.filter(pk=self.patient.pk).exists())
        self.client.post(url,{'confirmation':'patient'})
        event.refresh_from_db()
        self.assertIsNone(event.acteur_id)
        self.assertEqual(event.acteur_nom,'patient')

    def test_roles_persist_and_forbidden_grants_rejected(self):
        self.assertEqual(self.client.post(self.url('roles'),{'droits':['0_create_consent']}).status_code,302)
        group = Group.objects.get(name='Patient')
        self.assertTrue(group.permissions.filter(codename='create_consent').exists())
        self.assertFalse(group.permissions.filter(codename='read_medical_record').exists())
        self.assertEqual(self.client.post(self.url('roles'),{'droits':['3_read_medical_record']}).status_code,400)
        self.assertFalse(Group.objects.get(name='Administrateur').permissions.filter(codename='read_medical_record').exists())
        call_command('initialiser_administration',verbosity=0)
        self.assertFalse(group.permissions.filter(codename='read_medical_record').exists())

    def test_organization_transition_requires_document_and_reason(self):
        url = self.url('etablissement_statut',pk=self.org.pk)
        self.client.post(url,{'statut':'approved'})
        self.org.refresh_from_db()
        self.assertEqual(self.org.statut,'pending')
        with tempfile.TemporaryDirectory() as temp, patch.object(Justificatif._meta.get_field('fichier'), 'storage', FileSystemStorage(location=temp)):
            f = SimpleUploadedFile('preuve.pdf',b'%PDF-1.4\nTest',content_type='application/pdf')
            response = self.client.post(self.url('etablissement_detail',pk=self.org.pk),{'nom':'Preuve','fichier':f})
            self.assertEqual(response.status_code,302)
            doc = self.org.justificatifs.get()
            response = self.client.get(self.url('document',pk=doc.pk))
            self.assertEqual(response.status_code,200)
            response.close()
            self.client.force_login(self.patient)
            self.assertEqual(self.client.get(self.url('document',pk=doc.pk)).status_code,403)
            self.client.force_login(self.admin)
            self.client.post(url,{'statut':'approved'})
            self.org.refresh_from_db()
            self.assertEqual(self.org.statut,'approved')
            self.client.post(url,{'statut':'suspended'})
            self.org.refresh_from_db()
            self.assertEqual(self.org.statut,'approved')
            self.client.post(url,{'statut':'suspended','motif':'Vérification nécessaire'})
            self.org.refresh_from_db()
            self.assertEqual(self.org.statut,'suspended')

    def test_invalid_upload_rejected(self):
        response = self.client.post(self.url('etablissement_detail',pk=self.org.pk),{'nom':'Faux PDF','fichier':SimpleUploadedFile('test.pdf',b'<script>bad</script>')})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Un fichier PDF est requis.')
        self.assertFalse(self.org.justificatifs.exists())

    def test_csv_filters_and_formula_escaping(self):
        EvenementSecurite.objects.create(type='Test',detail='=1+1',acteur_nom='test',gravite='critical')
        response = self.client.get(self.url('export_journaux'),{'gravite':'critical'})
        self.assertEqual(response.status_code,200)
        self.assertIn("'=1+1",response.content.decode('utf-8-sig'))
        self.assertEqual(self.client.get(self.url('export_journaux'),{'debut':'2026-12-01','fin':'2026-01-01'}).status_code,400)

    def test_journal_period_includes_entire_local_day_in_list_and_export(self):
        with timezone.override('Africa/Casablanca'):
            events = (
                (datetime(2022, 1, 2, 23, 59, 59), 'avant la période'),
                (datetime(2022, 1, 3), 'début de la période'),
                (datetime(2022, 1, 3, 23, 59, 59, 999999), 'fin de la période'),
                (datetime(2022, 1, 4), 'après la période'),
            )
            for timestamp, detail in events:
                event = EvenementSecurite.objects.create(type='Test période', detail=detail)
                EvenementSecurite.objects.filter(pk=event.pk).update(
                    cree_le=timezone.make_aware(timestamp),
                )

            filters = {'debut': '03/01/2022', 'fin': '2022-01-03', 'type': 'Test période'}
            response = self.client.get(self.url('journaux'), filters)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                [event.detail for event in response.context['page_obj']],
                ['fin de la période', 'début de la période'],
            )

            export = self.client.get(self.url('export_journaux'), filters)
            self.assertEqual(export.status_code, 200)
            content = export.content.decode('utf-8-sig')
            self.assertIn('début de la période', content)
            self.assertIn('fin de la période', content)
            self.assertNotIn('avant la période', content)
            self.assertNotIn('après la période', content)

    def test_journal_calendar_renders_iso_and_legacy_french_dates(self):
        filters = {'debut': '03/01/2022', 'fin': '2022-01-04'}
        response = self.client.get(self.url('journaux'), filters)
        self.assertContains(response, 'data-log-calendar', count=1)
        for name, value in [('debut', '2022-01-03'), ('fin', '2022-01-04')]:
            self.assertContains(
                response, f'<input type="date" name="{name}" value="{value}" id="id_{name}">', html=True,
            )

    def test_login_failure_does_not_log_password(self):
        self.client.logout()
        self.client.post(self.url('connexion'),{'username':'missing','password':'DoNotLogThisPassword!'})
        event = EvenementSecurite.objects.filter(type='Échec de connexion').latest('pk')
        self.assertNotIn('DoNotLogThisPassword!',event.detail)

    def test_demo_is_idempotent(self):
        call_command('donnees_demo',verbosity=0)
        first = (get_user_model().objects.count(),Etablissement.objects.count())
        call_command('donnees_demo',verbosity=0)
        self.assertEqual(first,(get_user_model().objects.count(),Etablissement.objects.count()))
        self.assertFalse(get_user_model().objects.get(username='demo.patient').has_usable_password())
