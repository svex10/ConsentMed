import ipaddress
import json
import logging
import re
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.conf import settings


logger = logging.getLogger(__name__)
RESOURCE_TYPE_PATTERN = re.compile(r"^[A-Z][A-Za-z0-9]{0,63}$")
RESOURCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9.-]{1,64}$")


class FhirServerError(Exception):
    pass


def _base_url():
    url = settings.CONSENTMED_FHIR_SERVER_URL
    if not url:
        raise FhirServerError("HAPI FHIR n’est pas configuré.")
    parsed = urlsplit(url)
    try:
        is_loopback = parsed.hostname == "localhost" or ipaddress.ip_address(
            parsed.hostname or "",
        ).is_loopback
    except ValueError:
        is_loopback = False
    if (
        parsed.scheme != "http"
        or not is_loopback
        or not parsed.path.rstrip("/").endswith("/fhir")
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise FhirServerError(
            "Le prototype n’accepte qu’un serveur HAPI FHIR local sur HTTP."
        )
    return url.rstrip("/")


def _request(path, *, payload=None, timeout=5):
    url = f"{_base_url()}{path}"
    data = None if payload is None else json.dumps(
        payload, ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    headers = {"Accept": "application/fhir+json"}
    if data is not None:
        headers["Content-Type"] = "application/fhir+json; charset=utf-8"
    request = Request(url, data=data, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        logger.warning("HAPI FHIR returned HTTP %s for %s.", exc.code, path)
        raise FhirServerError(
            f"HAPI FHIR a refusé la requête (HTTP {exc.code})."
        ) from exc
    except (URLError, OSError, TimeoutError, json.JSONDecodeError) as exc:
        logger.warning("HAPI FHIR request failed for %s: %s", path, exc)
        raise FhirServerError(
            "HAPI FHIR est indisponible ou a renvoyé une réponse invalide."
        ) from exc
    if not isinstance(result, dict):
        logger.error("HAPI FHIR returned a non-object response for %s.", path)
        raise FhirServerError("HAPI FHIR a renvoyé une réponse invalide.")
    return result


def fhir_server_state():
    if not settings.CONSENTMED_FHIR_SERVER_URL:
        return "Non configuré", "—"
    started_at = perf_counter()
    try:
        metadata = _request("/metadata", timeout=2)
    except FhirServerError:
        return "Indisponible", "—"
    if metadata.get("resourceType") != "CapabilityStatement":
        logger.error("HAPI FHIR returned an invalid capability statement.")
        return "Indisponible", "—"
    elapsed_ms = (perf_counter() - started_at) * 1000
    return "Opérationnel", f"{elapsed_ms:.1f} ms"


def transaction_bundle(collection_bundle):
    if not isinstance(collection_bundle, dict):
        raise FhirServerError("Le Bundle FHIR à envoyer est invalide.")
    if collection_bundle.get("resourceType") != "Bundle":
        raise FhirServerError("La ressource FHIR à envoyer n’est pas un Bundle.")
    entries = collection_bundle.get("entry")
    if collection_bundle.get("type") != "collection" or not isinstance(entries, list) or not entries:
        raise FhirServerError("Le Bundle FHIR est vide ou n’est pas une collection.")

    transaction = dict(collection_bundle)
    transaction["type"] = "transaction"
    transaction_entries = []
    for entry in entries:
        resource = entry.get("resource") if isinstance(entry, dict) else None
        resource_type = resource.get("resourceType") if isinstance(resource, dict) else None
        resource_id = resource.get("id") if isinstance(resource, dict) else None
        if (
            not isinstance(resource_type, str)
            or not RESOURCE_TYPE_PATTERN.fullmatch(resource_type)
            or not isinstance(resource_id, str)
            or not RESOURCE_ID_PATTERN.fullmatch(resource_id)
        ):
            raise FhirServerError("Une ressource du Bundle FHIR n’a pas d’identifiant valide.")
        transaction_entry = dict(entry)
        transaction_entry["request"] = {
            "method": "PUT",
            "url": f"{resource_type}/{resource_id}",
        }
        transaction_entries.append(transaction_entry)
    transaction["entry"] = transaction_entries
    return transaction


def publish_collection(collection_bundle):
    if isinstance(collection_bundle, str):
        try:
            collection_bundle = json.loads(collection_bundle)
        except json.JSONDecodeError as exc:
            raise FhirServerError("Le Bundle FHIR à envoyer est invalide.") from exc
    transaction = transaction_bundle(collection_bundle)
    response = _request("/", payload=transaction, timeout=20)
    results = response.get("entry")
    if (
        response.get("resourceType") != "Bundle"
        or response.get("type") != "transaction-response"
        or not isinstance(results, list)
        or len(results) != len(transaction["entry"])
        or any(
            not isinstance(entry, dict)
            or not isinstance(entry.get("response"), dict)
            or not str(entry["response"].get("status", "")).startswith("2")
            for entry in results
        )
    ):
        logger.error("HAPI FHIR returned an unsuccessful transaction response.")
        raise FhirServerError(
            "HAPI FHIR n’a pas confirmé l’enregistrement de toutes les ressources."
        )
    return len(results)
