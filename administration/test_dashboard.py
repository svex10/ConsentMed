from datetime import timedelta
from django.test import TestCase, override_settings
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.urls import reverse
from .dashboard import access_curve, consent_summary
from .models import EvenementSecurite

def example_counts():
    return {'ACTIVE': 8, 'DRAFT': 2, 'EXPIRED': 1, 'REVOKED': 1}

def empty_counts():
    return dict.fromkeys(['ACTIVE', 'DRAFT', 'EXPIRED', 'REVOKED'], 0)

class DashboardTests(TestCase):
    def test_missing_consent_source_is_not_zero(self):
        with override_settings(CONSENTMED_CONSENT_SUMMARY=None):
            result = consent_summary()
        self.assertIsNone(result['consentements_total'])
        self.assertFalse(result['consentements_connectes'])
        self.assertEqual(result['anneau_fond'], '#e8edf4')

    @override_settings(CONSENTMED_CONSENT_SUMMARY='administration.test_dashboard.example_counts')
    def test_connected_consent_distribution(self):
        result = consent_summary()
        self.assertEqual(result['consentements_total'], 12)
        self.assertEqual(result['consentements_actifs'], 8)
        self.assertIn('100.0000%', result['anneau_fond'])

    @override_settings(CONSENTMED_CONSENT_SUMMARY='administration.test_dashboard.empty_counts')
    def test_connected_empty_source(self):
        result = consent_summary()
        self.assertEqual(result['consentements_total'], 0)
        self.assertTrue(result['consentements_connectes'])
        self.assertEqual(result['anneau_fond'], '#e8edf4')

    def test_thirty_day_access_window_excludes_edits_and_old_events(self):
        for kind in ['Connexion', 'Accès refusé', 'Création utilisateur']:
            EvenementSecurite.objects.create(type=kind, detail='Test')
        old = EvenementSecurite.objects.create(type='Connexion', detail='Ancien')
        EvenementSecurite.objects.filter(pk=old.pk).update(cree_le=timezone.now()-timedelta(days=31))
        result = access_curve(EvenementSecurite.objects.all())
        self.assertEqual(len(result['courbe_jours']), 30)
        self.assertEqual(sum(day['valeur'] for day in result['courbe_jours']), 2)
        self.assertEqual(len(result['courbe_points'].split()), 30)

    def test_page_renders_charts_without_fake_consent_counts(self):
        admin = get_user_model().objects.create_superuser('dashboard-admin',password='Test-Only-Password-234!')
        self.client.force_login(admin)
        response = self.client.get(reverse('administration:supervision'))
        self.assertContains(response,'Accès sur les 30 derniers jours')
        self.assertContains(response,'consent-donut')
        self.assertContains(response,'dashboard-services')
        self.assertNotContains(response,'Derniers événements')
        self.assertEqual(len(response.context['courbe_jours']),30)
