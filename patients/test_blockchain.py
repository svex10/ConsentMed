from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .blockchain import (
    FabricGatewayError, ledger_history, queue_consent_event,
    verify_consent_on_ledger,
)
from .consent_views import save_consent, save_consent_edit
from .models import (
    BlockchainProofEvent, Consent, ConsentCategory, ConsentProfessional,
    MedicalDocument, PatientProfile,
)


class BlockchainProofTests(TransactionTestCase):
    def setUp(self):
        self.patient = get_user_model().objects.create_user(
            username="blockchain-patient@example.com",
            email="blockchain-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        PatientProfile.objects.create(user=self.patient)
        today = timezone.localdate()
        self.consent = Consent.objects.create(
            patient=self.patient,
            professional_name="Professionnel de démonstration",
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today,
            status=Consent.Status.ACTIVE,
            integrity_hash="a" * 64,
        )
        ConsentCategory.objects.create(
            consent=self.consent,
            category=MedicalDocument.Category.LABORATORY,
        )

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="http://fabric-gateway.test",
        CONSENTMED_FABRIC_API_TOKEN="test-token",
    )
    @patch("patients.blockchain._request")
    def test_creation_event_is_published_without_consent_details(self, request):
        request.return_value = {"transactionId": "tx-created"}

        event = queue_consent_event(
            self.consent,
            BlockchainProofEvent.Action.CREATED,
            self.consent.integrity_hash,
            self.consent.created_at,
        )
        event.refresh_from_db()

        self.assertEqual(event.status, BlockchainProofEvent.Status.CONFIRMED)
        self.assertEqual(event.transaction_id, "tx-created")
        payload = request.call_args.kwargs["payload"]
        self.assertEqual(
            set(payload),
            {"eventId", "consentId", "action", "digest", "occurredAt"},
        )
        self.assertNotIn(self.patient.email, str(payload))

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="http://fabric-gateway.test",
        CONSENTMED_FABRIC_API_TOKEN="test-token",
    )
    @patch("patients.blockchain._request", side_effect=FabricGatewayError("offline"))
    def test_gateway_failure_leaves_proof_pending_for_retry(self, request):
        with self.assertLogs("patients.blockchain", level="ERROR"):
            event = queue_consent_event(
                self.consent,
                BlockchainProofEvent.Action.CREATED,
                self.consent.integrity_hash,
                self.consent.created_at,
            )
        event.refresh_from_db()

        self.assertEqual(event.status, BlockchainProofEvent.Status.PENDING)
        self.assertEqual(event.attempts, 1)
        self.assertEqual(request.call_count, 1)

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="http://fabric-gateway.test",
        CONSENTMED_FABRIC_API_TOKEN="test-token",
    )
    @patch("patients.blockchain._request")
    def test_ledger_verification_compares_status_and_digest(self, request):
        request.return_value = {
            "consentId": str(self.consent.blockchain_id),
            "consentHash": self.consent.integrity_hash,
            "status": "ACTIVE",
            "lastTransactionId": "tx-created",
        }

        result = verify_consent_on_ledger(self.consent)

        self.assertEqual(result["state"], "verified")
        self.assertTrue(result["matches"])
        self.assertEqual(result["transaction_id"], "tx-created")

        request.return_value["consentHash"] = "b" * 64
        result = verify_consent_on_ledger(self.consent)
        self.assertEqual(result["state"], "mismatch")
        self.assertFalse(result["matches"])

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="http://fabric-gateway.test",
        CONSENTMED_FABRIC_API_TOKEN="test-token",
    )
    @patch("patients.blockchain._request")
    def test_ledger_history_reads_gateway_entries(self, request):
        request.return_value = [{
            "transactionId": "tx-created",
            "timestamp": "2026-12-05T12:00:00Z",
            "record": {
                "consentId": str(self.consent.blockchain_id),
                "consentHash": "a" * 64,
                "status": "ACTIVE",
            },
        }]

        result = ledger_history(self.consent)

        self.assertEqual(result["state"], "verified")
        self.assertEqual(result["entries"][0]["transactionId"], "tx-created")


    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="http://fabric-gateway.test",
        CONSENTMED_FABRIC_API_TOKEN="test-token",
    )
    @patch(
        "patients.integrity_views.ledger_history",
        return_value={
            "state": "verified",
            "entries": [{
                "transactionId": "tx-ledger-created",
                "timestamp": "2026-12-05T12:00:00Z",
                "record": {
                    "consentId": "opaque-consent-id",
                    "consentHash": "a" * 64,
                    "status": "ACTIVE",
                    "lastEventId": "opaque-event-id",
                },
            }],
        },
    )
    @patch(
        "patients.integrity_views.verify_consent_on_ledger",
        return_value={"state": "verified", "matches": True},
    )
    def test_integrity_page_displays_history_read_from_fabric(
        self, verify, history,
    ):
        self.client.force_login(self.patient)

        response = self.client.get(
            reverse("patients:integrity"),
            {"consentement": self.consent.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Historique inscrit dans Hyperledger Fabric")
        self.assertContains(response, "tx-ledger-created")
        self.assertContains(response, self.consent.integrity_hash)
        self.assertNotContains(response, "Ouvrir l’explorateur Blockchain")
        self.assertNotContains(response, "Voir dans l’explorateur")
        history.assert_called_once()

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="",
        CONSENTMED_FABRIC_API_TOKEN="",
    )
    def test_consent_creation_and_edit_enqueue_distinct_proofs(self):
        professional = ConsentProfessional.objects.create(
            name="Professionnel de démonstration",
        )
        today = timezone.localdate()
        save_consent(
            self.patient,
            {
                "token": "9e435dac-2308-44b2-90e6-d8470a9eb004",
                "answers": {
                    "categories": [MedicalDocument.Category.LABORATORY],
                    "purpose": Consent.Purpose.CARE,
                    "purpose_details": "",
                },
            },
            professional,
            {"starts_on": today, "ends_on": today},
        )
        created_consent = Consent.objects.get(creation_token=
            "9e435dac-2308-44b2-90e6-d8470a9eb004")
        created_event = BlockchainProofEvent.objects.get(
            consent=created_consent,
            action=BlockchainProofEvent.Action.CREATED,
        )
        self.assertEqual(created_event.digest, created_consent.integrity_hash)
        self.assertEqual(created_event.status, BlockchainProofEvent.Status.PENDING)

        updated_consent = Consent.objects.get(pk=self.consent.pk)
        result = save_consent_edit(
            Consent.objects.filter(pk=updated_consent.pk),
            updated_consent,
            {
                "categories": [MedicalDocument.Category.LABORATORY],
                "purpose": updated_consent.purpose,
                "purpose_details": "Précision mise à jour",
                "starts_on": updated_consent.starts_on,
                "ends_on": updated_consent.ends_on,
                "professional": None,
            },
            [MedicalDocument.Category.LABORATORY],
        )

        self.assertEqual(result, "saved")
        edit_event = BlockchainProofEvent.objects.get(
            consent=updated_consent,
            action=BlockchainProofEvent.Action.UPDATED,
        )
        self.assertEqual(edit_event.digest, updated_consent.integrity_hash)

    @override_settings(
        CONSENTMED_FABRIC_GATEWAY_URL="",
        CONSENTMED_FABRIC_API_TOKEN="",
    )
    def test_consent_revocation_enqueues_revocation_proof(self):
        self.client.force_login(self.patient)
        revoke_url = reverse("patients:consent_revoke", args=(self.consent.pk,))
        page = self.client.get(revoke_url)

        response = self.client.post(revoke_url, {
            "revoke_signature": page.context["revoke_signature"],
            "reason": "Fin de la prise en charge",
        })

        self.assertRedirects(
            response, reverse("patients:consent_detail", args=(self.consent.pk,)),
        )
        self.consent.refresh_from_db()
        event = BlockchainProofEvent.objects.get(
            consent=self.consent,
            action=BlockchainProofEvent.Action.REVOKED,
        )
        self.assertEqual(self.consent.status, Consent.Status.REVOKED)
        self.assertEqual(event.digest, self.consent.revocation_hash)


class BlockchainTransactionsPageTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.patient = user_model.objects.create_user(
            username="transactions-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        PatientProfile.objects.create(user=self.patient)
        other_patient = user_model.objects.create_user(
            username="transactions-other@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        PatientProfile.objects.create(user=other_patient)
        today = timezone.localdate()
        self.consent = Consent.objects.create(
            patient=self.patient,
            professional_name="Professionnel de démonstration",
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today,
            status=Consent.Status.ACTIVE,
            integrity_hash="a" * 64,
        )
        other_consent = Consent.objects.create(
            patient=other_patient,
            professional_name="Autre professionnel",
            purpose=Consent.Purpose.CARE,
            starts_on=today,
            ends_on=today,
            status=Consent.Status.ACTIVE,
            integrity_hash="b" * 64,
        )
        self.event = BlockchainProofEvent.objects.create(
            consent=self.consent,
            consent_blockchain_id=self.consent.blockchain_id,
            action=BlockchainProofEvent.Action.CREATED,
            digest="a" * 64,
            occurred_at=timezone.now(),
            status=BlockchainProofEvent.Status.CONFIRMED,
            transaction_id="tx-patient-proof",
        )
        BlockchainProofEvent.objects.create(
            consent=other_consent,
            consent_blockchain_id=other_consent.blockchain_id,
            action=BlockchainProofEvent.Action.CREATED,
            digest="b" * 64,
            occurred_at=timezone.now(),
            status=BlockchainProofEvent.Status.CONFIRMED,
            transaction_id="tx-other-patient-proof",
        )

    def test_patient_sees_only_transactions_for_their_own_consents(self):
        url = reverse("patients:blockchain_transactions")
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.patient)
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "tx-patient-proof")
        self.assertContains(response, self.event.digest)
        self.assertNotContains(response, "tx-other-patient-proof")
        self.assertNotContains(response, "Autre professionnel")
