from datetime import timedelta
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.utils import timezone

from .blockchain import queue_consent_event, verify_consent_on_ledger
from .models import BlockchainProofEvent, Consent


@skipUnless(
    settings.CONSENTMED_FABRIC_GATEWAY_URL
    and settings.CONSENTMED_FABRIC_API_TOKEN,
    "Set up the local Fabric Gateway to run this integration test.",
)
class FabricLedgerIntegrationTests(TransactionTestCase):
    def test_create_update_and_revoke_proofs_are_committed_and_verifiable(self):
        patient = get_user_model().objects.create_user(
            username="fabric-integration-patient@example.com",
            email="fabric-integration-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        today = timezone.localdate()
        consent = Consent.objects.create(
            patient=patient,
            professional_name="Professionnel de test Fabric",
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today + timedelta(days=1),
            status=Consent.Status.ACTIVE,
            integrity_hash="a" * 64,
        )

        created = queue_consent_event(
            consent, BlockchainProofEvent.Action.CREATED,
            consent.integrity_hash, consent.created_at,
        )
        created.refresh_from_db()
        self.assertEqual(created.status, BlockchainProofEvent.Status.CONFIRMED)
        self.assertTrue(verify_consent_on_ledger(consent)["matches"])

        consent.integrity_hash = "b" * 64
        consent.modified_at = timezone.now()
        consent.save(update_fields=("integrity_hash", "modified_at"))
        updated = queue_consent_event(
            consent, BlockchainProofEvent.Action.UPDATED,
            consent.integrity_hash, consent.modified_at,
        )
        updated.refresh_from_db()
        self.assertEqual(updated.status, BlockchainProofEvent.Status.CONFIRMED)
        self.assertTrue(verify_consent_on_ledger(consent)["matches"])

        consent.status = Consent.Status.REVOKED
        consent.revoked_at = timezone.now()
        consent.revocation_hash = "c" * 64
        consent.save(update_fields=("status", "revoked_at", "revocation_hash"))
        revoked = queue_consent_event(
            consent, BlockchainProofEvent.Action.REVOKED,
            consent.revocation_hash, consent.revoked_at,
        )
        revoked.refresh_from_db()
        self.assertEqual(revoked.status, BlockchainProofEvent.Status.CONFIRMED)
        self.assertTrue(verify_consent_on_ledger(consent)["matches"])
