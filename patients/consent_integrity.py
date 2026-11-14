from django.utils.crypto import constant_time_compare

from .models import Consent


DEMO_MATCH = 1701
DEMO_MISMATCH = 1702
DEMO_LABELS = {
    DEMO_MATCH: "Démo · Intègre",
    DEMO_MISMATCH: "Démo · Modifié",
}


def compare_fingerprints(consent, categories):
    calculated = consent.calculate_integrity_hash(categories)
    reference = consent.integrity_hash

    revocation_matches = None
    if consent.status == Consent.Status.REVOKED and consent.revoked_at and consent.revocation_hash:
        revocation_matches = constant_time_compare(
            consent.revocation_hash, consent.calculate_revocation_hash(categories),
        )

    return {
        "calculated": calculated,
        "reference": reference,
        "simulated": consent.demo_number in DEMO_LABELS,
        "matches": constant_time_compare(calculated, reference) if reference else None,
        "revocation_matches": revocation_matches,
    }
