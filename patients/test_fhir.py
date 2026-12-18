import io
import json
import re
from http.client import RemoteDisconnected
from unittest.mock import patch
from urllib.error import URLError

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .fhir_server import FhirServerError, fhir_server_state, publish_collection
from .models import PatientProfile


class FhirApiTests(TestCase):
    def setUp(self):
        self.patient = get_user_model().objects.create_user(
            username="fhir-api-patient@example.com",
            password="Un-Mot-De-Passe-7!",
            first_name="Patiente",
            last_name="Démo",
        )
        PatientProfile.objects.create(user=self.patient)

    def test_authenticated_patient_can_get_fhir_bundle_from_rest_api(self):
        self.client.force_login(self.patient)

        response = self.client.get(
            reverse("patients:fhir_api"),
            {"ressources": "Patient"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/fhir+json"))
        bundle = response.json()
        self.assertEqual(bundle["resourceType"], "Bundle")
        self.assertEqual(bundle["type"], "collection")
        self.assertEqual(bundle["entry"][0]["resource"]["resourceType"], "Patient")
        self.assertEqual(
            bundle["entry"][0]["resource"]["name"][0]["family"],
            "Démo",
        )

    def test_rest_api_rejects_anonymous_and_non_patient_users(self):
        url = reverse("patients:fhir_api")
        self.assertEqual(
            self.client.get(url, {"ressources": "Patient"}).status_code,
            403,
        )

        other_user = get_user_model().objects.create_user(
            username="fhir-api-non-patient@example.com",
            password="Un-Mot-De-Passe-7!",
        )
        self.client.force_login(other_user)
        self.assertEqual(
            self.client.get(url, {"ressources": "Patient"}).status_code,
            403,
        )

    @override_settings(
        CONSENTMED_FHIR_SERVER_URL="http://127.0.0.1:8081/fhir",
    )
    @patch(
        "patients.fhir_views.publish_collection",
        return_value=1,
    )
    def test_patient_can_explicitly_publish_selected_bundle_to_local_hapi(self, publish):
        self.client.force_login(self.patient)

        response = self.client.post(
            reverse("patients:fhir_publish"),
            {"ressources": ["Patient"]},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("ressources=Patient", response["Location"])
        bundle = json.loads(publish.call_args.args[0])
        self.assertEqual(bundle["type"], "collection")
        self.assertEqual(bundle["entry"][0]["resource"]["resourceType"], "Patient")

    @patch(
        "patients.fhir_views.publish_collection",
        return_value=1,
    )
    def test_local_null_origin_publish_still_requires_a_valid_csrf_token(self, publish):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.patient)
        host = "127.0.0.1:8000"
        url = reverse("patients:fhir_publish")
        page = client.get(reverse("patients:fhir_export"), HTTP_HOST=host)
        token = re.search(
            rb'name="csrfmiddlewaretoken" value="([^"]+)"',
            page.content,
        )
        self.assertEqual(page.status_code, 200)
        self.assertIsNotNone(token)

        rejected = client.post(
            url,
            {"ressources": ["Patient"]},
            HTTP_HOST=host,
            HTTP_ORIGIN="null",
        )
        self.assertEqual(rejected.status_code, 403)

        response = client.post(
            url,
            {
                "ressources": ["Patient"],
                "csrfmiddlewaretoken": token.group(1).decode(),
            },
            HTTP_HOST=host,
            HTTP_ORIGIN="null",
        )

        self.assertEqual(response.status_code, 302)
        publish.assert_called_once()

    def test_null_origin_publish_is_still_rejected_for_nonlocal_hosts(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.patient)
        host = "testserver"
        page = client.get(reverse("patients:fhir_export"), HTTP_HOST=host)
        token = re.search(
            rb'name="csrfmiddlewaretoken" value="([^"]+)"',
            page.content,
        )
        self.assertEqual(page.status_code, 200)
        self.assertIsNotNone(token)

        response = client.post(
            reverse("patients:fhir_publish"),
            {
                "ressources": ["Patient"],
                "csrfmiddlewaretoken": token.group(1).decode(),
            },
            HTTP_HOST=host,
            HTTP_ORIGIN="null",
        )

        self.assertEqual(response.status_code, 403)


class HapiFhirClientTests(TestCase):
    def setUp(self):
        self.collection = {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {
                    "fullUrl": "urn:uuid:patient-1",
                    "resource": {"resourceType": "Patient", "id": "PAT-1"},
                },
                {
                    "fullUrl": "urn:uuid:consent-1",
                    "resource": {"resourceType": "Consent", "id": "C-1"},
                },
            ],
        }

    @override_settings(
        CONSENTMED_FHIR_SERVER_URL="http://127.0.0.1:8081/fhir",
    )
    @patch(
        "patients.fhir_server.urlopen",
        return_value=io.BytesIO(json.dumps({
            "resourceType": "Bundle",
            "type": "transaction-response",
            "entry": [
                {"response": {"status": "201 Created"}},
                {"response": {"status": "200 OK"}},
            ],
        }).encode("utf-8")),
    )
    def test_collection_is_sent_as_an_idempotent_fhir_transaction(self, urlopen):
        count = publish_collection(json.dumps(self.collection))

        self.assertEqual(count, 2)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8081/fhir/")
        transaction = json.loads(request.data)
        self.assertEqual(transaction["type"], "transaction")
        self.assertEqual(
            [entry["request"]["url"] for entry in transaction["entry"]],
            ["Patient/PAT-1", "Consent/C-1"],
        )
        self.assertEqual(
            [entry["request"]["method"] for entry in transaction["entry"]],
            ["PUT", "PUT"],
        )
        self.assertEqual(self.collection["type"], "collection")
        self.assertNotIn("request", self.collection["entry"][0])

    @override_settings(
        CONSENTMED_FHIR_SERVER_URL="https://example.invalid/fhir",
    )
    def test_hapi_client_rejects_non_local_server_urls(self):
        with self.assertRaises(FhirServerError):
            publish_collection(self.collection)

    @override_settings(
        CONSENTMED_FHIR_SERVER_URL="http://127.0.0.1:8081/fhir",
    )
    @patch(
        "patients.fhir_server.urlopen",
        side_effect=URLError("connection refused"),
    )
    def test_hapi_connection_errors_are_reported(self, urlopen):
        with self.assertRaises(FhirServerError):
            publish_collection(self.collection)

    @override_settings(
        CONSENTMED_FHIR_SERVER_URL="http://127.0.0.1:8081/fhir",
    )
    @patch(
        "patients.fhir_server.urlopen",
        side_effect=RemoteDisconnected("server closed the connection"),
    )
    def test_hapi_health_check_handles_a_dropped_connection(self, urlopen):
        self.assertEqual(fhir_server_state(), ("Indisponible", "—"))
