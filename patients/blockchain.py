import hmac
import json
import logging
from datetime import UTC
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import BlockchainProofEvent


logger = logging.getLogger(__name__)


class FabricGatewayError(Exception):
    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def gateway_configured():
    return bool(
        settings.CONSENTMED_FABRIC_GATEWAY_URL
        and settings.CONSENTMED_FABRIC_API_TOKEN
    )


def _request(path, *, method="GET", payload=None, timeout=5):
    if not gateway_configured():
        raise FabricGatewayError("Hyperledger Fabric gateway is not configured.")

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        settings.CONSENTMED_FABRIC_GATEWAY_URL.rstrip("/") + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {settings.CONSENTMED_FABRIC_API_TOKEN}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
            if not isinstance(result, (dict, list)):
                raise FabricGatewayError(
                    "Hyperledger Fabric gateway returned an invalid response.",
                )
            return result
    except HTTPError as exc:
        raise FabricGatewayError(
            "Hyperledger Fabric gateway rejected the request.",
            status_code=exc.code,
        ) from exc
    except (URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FabricGatewayError(
            "Hyperledger Fabric gateway is unavailable.",
        ) from exc


def queue_consent_event(consent, action, digest, occurred_at):
    event = BlockchainProofEvent.objects.create(
        consent=consent,
        consent_blockchain_id=consent.blockchain_id,
        action=action,
        digest=digest,
        occurred_at=occurred_at,
    )
    transaction.on_commit(
        lambda: publish_pending_events(consent_blockchain_id=consent.blockchain_id)
    )
    return event


def publish_pending_events(*, consent_blockchain_id=None):
    if not gateway_configured():
        pending = BlockchainProofEvent.objects.filter(
            status=BlockchainProofEvent.Status.PENDING,
        )
        if consent_blockchain_id is not None:
            pending = pending.filter(consent_blockchain_id=consent_blockchain_id)
        return {"published": 0, "pending": pending.count()}

    events = BlockchainProofEvent.objects.filter(
        status=BlockchainProofEvent.Status.PENDING,
    )
    if consent_blockchain_id is not None:
        events = events.filter(consent_blockchain_id=consent_blockchain_id)

    published = 0
    for event in events.order_by("created_at", "pk"):
        event.attempts += 1
        event.last_attempt_at = timezone.now()
        event.save(update_fields=("attempts", "last_attempt_at"))
        try:
            result = _request(
                "/v1/events",
                method="POST",
                payload={
                    "eventId": str(event.event_id),
                    "consentId": str(event.consent_blockchain_id),
                    "action": event.action,
                    "digest": event.digest,
                    "occurredAt": event.occurred_at.astimezone(UTC)
                    .isoformat().replace("+00:00", "Z"),
                },
            )
        except FabricGatewayError:
            logger.exception(
                "Blockchain proof event %s remains pending.", event.event_id,
            )
            break

        transaction_id = result.get("transactionId")
        if not isinstance(transaction_id, str) or not transaction_id:
            logger.error(
                "Blockchain gateway returned no transaction ID for event %s.",
                event.event_id,
            )
            break
        event.status = BlockchainProofEvent.Status.CONFIRMED
        event.transaction_id = transaction_id[:128]
        event.save(update_fields=("status", "transaction_id"))
        published += 1

    pending = BlockchainProofEvent.objects.filter(
        status=BlockchainProofEvent.Status.PENDING,
    )
    if consent_blockchain_id is not None:
        pending = pending.filter(consent_blockchain_id=consent_blockchain_id)
    return {"published": published, "pending": pending.count()}


def verify_consent_on_ledger(consent):
    if not gateway_configured():
        return {"state": "not_configured", "matches": None}

    encoded_id = quote(str(consent.blockchain_id), safe="")
    try:
        proof = _request(f"/v1/consents/{encoded_id}")
    except FabricGatewayError as exc:
        if exc.status_code == 404:
            return {"state": "not_found", "matches": False}
        logger.exception(
            "Could not verify consent %s against Hyperledger Fabric.",
            consent.blockchain_id,
        )
        return {"state": "unavailable", "matches": None}

    if not isinstance(proof, dict):
        logger.error(
            "Hyperledger Fabric returned an invalid proof for consent %s.",
            consent.blockchain_id,
        )
        return {"state": "unavailable", "matches": None}

    revoked = consent.status == consent.Status.REVOKED
    expected_status = "REVOKED" if revoked else "ACTIVE"
    expected_digest = consent.revocation_hash if revoked else consent.integrity_hash
    actual_digest = (
        proof.get("revocationHash") if revoked else proof.get("consentHash")
    )
    matches = (
        proof.get("consentId") == str(consent.blockchain_id)
        and proof.get("status") == expected_status
        and isinstance(expected_digest, str)
        and isinstance(actual_digest, str)
        and hmac.compare_digest(expected_digest, actual_digest)
    )
    return {
        "state": "verified" if matches else "mismatch",
        "matches": matches,
        "transaction_id": proof.get("lastTransactionId", ""),
    }


def ledger_history(consent):
    if not gateway_configured():
        return {"state": "not_configured", "entries": []}

    encoded_id = quote(str(consent.blockchain_id), safe="")
    try:
        entries = _request(f"/v1/consents/{encoded_id}/history")
    except FabricGatewayError as exc:
        if exc.status_code == 404:
            return {"state": "not_found", "entries": []}
        logger.exception(
            "Could not read consent history %s from Hyperledger Fabric.",
            consent.blockchain_id,
        )
        return {"state": "unavailable", "entries": []}

    if not isinstance(entries, list):
        return {"state": "unavailable", "entries": []}
    return {"state": "verified", "entries": entries}


def fabric_gateway_state():
    if not gateway_configured():
        return "À configurer", "—"

    started_at = timezone.now()
    try:
        _request("/healthz", timeout=2)
    except FabricGatewayError:
        logger.exception("Hyperledger Fabric gateway health check failed.")
        return "Indisponible", "—"

    elapsed_ms = (timezone.now() - started_at).total_seconds() * 1000
    return "Opérationnel", f"{elapsed_ms:.1f} ms"
