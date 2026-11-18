import json
import re
from itertools import groupby
from operator import attrgetter
from uuid import NAMESPACE_URL, uuid5

from django.db.models import F
from django.urls import get_script_prefix, reverse
from django.utils import timezone

from .models import Consent, MedicalDocument, MedicalResult, PatientProfile


RESOURCE_CHOICES = (
    ("Patient", "Patient"),
    ("Consent", "Consent"),
    ("Observation", "Observation"),
    ("DiagnosticReport", "DiagnosticReport"),
    ("DocumentReference", "DocumentReference"),
)
RESOURCE_STATUS = {
    Consent.Status.DRAFT: "draft",
    Consent.Status.ACTIVE: "active",
    Consent.Status.SCHEDULED: "active",
    Consent.Status.REVOKED: "inactive",
    Consent.Status.EXPIRED: "inactive",
}
PATIENT_GENDER = {
    PatientProfile.Sex.FEMALE: "female",
    PatientProfile.Sex.MALE: "male",
    PatientProfile.Sex.OTHER: "other",
}
TERM_SYSTEM = "http://terminology.hl7.org/CodeSystem/"
STANDARD_PURPOSE = {Consent.Purpose.CARE: "TREAT", Consent.Purpose.RESEARCH: "HRESCH"}
DOCUMENT_CATEGORIES = dict(MedicalDocument.Category.choices)
DECIMAL_TEXT = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")


def patient_fhir_id(patient):
    suffix = f"{patient.pk:04d}" if isinstance(patient.pk, int) else str(uuid5(NAMESPACE_URL, str(patient.pk)))
    return f"PAT-{suffix}"


def full_url(site_url, resource_type, resource_id):
    return f"urn:uuid:{uuid5(NAMESPACE_URL, f'{site_url}{resource_type}/{resource_id}')}"


def demo_tag(resource, site_url):
    resource["meta"] = {"tag": [{"system": f"{site_url}fhir/tags", "code": "demo", "display": "Démonstration"}]}


def patient_resource(patient, identifier):
    resource = {"resourceType": "Patient", "id": identifier["value"], "identifier": [identifier]}
    name = {}
    if patient.last_name.strip():
        name["family"] = patient.last_name.strip()
    if patient.first_name.strip():
        name["given"] = [patient.first_name.strip()]
    if name:
        resource["name"] = [name]
    profile = PatientProfile.objects.filter(user=patient).only("birth_date", "sex").first()
    if profile and profile.birth_date:
        resource["birthDate"] = profile.birth_date.isoformat()
    if profile and profile.sex in PATIENT_GENDER:
        resource["gender"] = PATIENT_GENDER[profile.sex]
    return resource


def category_concept(site_url, code):
    return {"coding": [{
        "system": f"{site_url}fhir/data-category",
        "code": code,
        "display": DOCUMENT_CATEGORIES.get(code, code),
    }]}


def consent_snapshots(consents):
    rows = (
        consents.select_related("professional")
        .annotate(category_code=F("categories__category"))
        .order_by("-created_at", "-pk", "categories__pk")
    )
    # Une même requête lit la version du consentement et ses catégories.
    for _, group in groupby(rows.iterator(), key=attrgetter("pk")):
        consent = next(group)
        categories = [consent.category_code, *(row.category_code for row in group)]
        yield consent, [code for code in categories if code in DOCUMENT_CATEGORIES]


def consent_resource(consent, categories, subject, site_url):
    provision = {"period": {"start": consent.starts_on.isoformat(), "end": consent.ends_on.isoformat()}}
    restriction = {"action": [{"coding": [{"system": f"{TERM_SYSTEM}consentaction", "code": "access"}]}]}
    if consent.purpose:
        standard = STANDARD_PURPOSE.get(consent.purpose)
        purpose = {
            "system": f"{TERM_SYSTEM}v3-ActReason" if standard else f"{site_url}fhir/consent-purpose",
            "code": standard or consent.purpose,
        }
        if not standard:
            purpose["display"] = consent.get_purpose_display()
        restriction["purpose"] = [purpose]
    professional = {"type": "Practitioner"}
    professional_label = " · ".join(filter(None, (consent.professional_name, consent.organization)))
    if professional_label:
        professional["display"] = professional_label
    if consent.professional_id:
        professional["identifier"] = {
            "system": f"{site_url}fhir/practitioner-ids", "value": str(consent.professional_id),
        }
    if professional_label or consent.professional_id:
        restriction["actor"] = [{"role": {"text": "Professionnel désigné"}, "reference": professional}]
    if categories:
        restriction["code"] = [category_concept(site_url, code) for code in categories]
    active = consent.effective_status in (Consent.Status.ACTIVE, Consent.Status.SCHEDULED)
    if active and consent.professional_id and consent.purpose in Consent.Purpose.values and categories:
        provision["provision"] = [{"type": "permit", **restriction}]
    else:
        provision.update(restriction)
    resource = {
        "resourceType": "Consent",
        "id": f"C-{consent.pk:04d}",
        "status": RESOURCE_STATUS[consent.effective_status],
        "scope": {"coding": [{"system": f"{TERM_SYSTEM}consentscope", "code": "patient-privacy"}]},
        "category": [{"coding": [{"system": "http://loinc.org", "code": "64292-6"}]}],
        "patient": subject,
        "dateTime": (
            consent.created_at.isoformat(timespec="seconds")
            if timezone.is_aware(consent.created_at)
            else consent.created_at.date().isoformat()
        ),
        "policyRule": {"coding": [{
            "system": f"{site_url}fhir/consent-policy",
            "code": "deny-unless-permitted",
        }], "text": "Accès limité aux autorisations du patient"},
        "provision": provision,
    }
    if consent.demo_number or (consent.professional and consent.professional.demo_code):
        demo_tag(resource, site_url)
    return resource


def observation_value(result):
    value = result.value.strip()
    unit = result.unit.strip()
    if not value:
        return {}
    normalized = value.replace(",", ".")
    if len(normalized) <= 16 and DECIMAL_TEXT.fullmatch(normalized):
        number = float(normalized) if "." in normalized else int(normalized)
        # Conserver le résultat en texte quand le nombre JSON perdrait sa précision.
        if str(number) == normalized and abs(number) <= 2**53 - 1:
            quantity = {"value": number}
            if unit:
                quantity["unit"] = unit
            return {"valueQuantity": quantity}
    return {"valueString": " ".join(filter(None, (value, unit)))}


def observation_resource(result, subject, site_url):
    return {
        "resourceType": "Observation",
        "id": f"OBS-{result.pk:04d}",
        "status": "unknown",
        "category": [category_concept(site_url, result.document.category)],
        "code": {"text": result.label.strip() or result.document.title},
        "subject": subject,
        "effectiveDateTime": result.document.document_date.isoformat(),
        **observation_value(result),
    }


def report_resource(document, subject, site_url, observations):
    resource = {
        "resourceType": "DiagnosticReport",
        "id": f"RPT-{document.pk:04d}",
        "status": "unknown",
        "category": [category_concept(site_url, document.category)],
        "code": {"text": document.title},
        "subject": subject,
        "effectiveDateTime": document.document_date.isoformat(),
    }
    if document.summary.strip():
        resource["conclusion"] = document.summary
    if document.source.strip():
        resource["performer"] = [{"display": document.source}]
    if observations:
        resource["result"] = observations
    return resource


def document_resource(document, subject, site_url, request):
    download_url = reverse("patients:medical_document_download", args=[document.pk])
    resource = {
        "resourceType": "DocumentReference",
        "id": f"DOC-{document.pk:04d}",
        "status": "current",
        "type": category_concept(site_url, document.category),
        "subject": subject,
        "content": [{"attachment": {
            "url": request.build_absolute_uri(download_url),
            "contentType": "application/pdf",
            "title": document.title,
            "creation": document.document_date.isoformat(),
        }}],
    }
    if document.reference.strip():
        resource["identifier"] = [{"value": document.reference}]
    return resource


def build_export(request, types, scope, today):
    return build_export_for_patient(request, request.user, types, scope, today)


def build_export_for_patient(request, patient, types, scope, today):
    site_url = request.build_absolute_uri(get_script_prefix())
    patient_id = patient_fhir_id(patient)
    patient_identifier = {"system": f"{site_url}fhir/patient-ids", "value": patient_id}
    if "Patient" in types:
        subject = {"reference": full_url(site_url, "Patient", patient_id)}
    else:
        subject = {"type": "Patient", "identifier": patient_identifier}

    consents = Consent.objects.filter(patient=patient).with_effective_status(today)
    documents = MedicalDocument.objects.filter(patient=patient)
    snapshots = ()
    if scope is not None:
        snapshot = next(consent_snapshots(consents.filter(pk=scope.pk, effective_status=Consent.Status.ACTIVE)), None)
        if snapshot is None:
            return "", 0
        snapshots = (snapshot,)
        documents = documents.filter(category__in=snapshot[1])
    elif "Consent" in types:
        snapshots = consent_snapshots(consents)

    resources = []
    if "Patient" in types:
        resources.append(patient_resource(patient, patient_identifier))
    if "Consent" in types:
        resources.extend(
            consent_resource(consent, categories, subject, site_url)
            for consent, categories in snapshots
        )
    observations_by_document = {}
    if "Observation" in types:
        results = MedicalResult.objects.filter(document__in=documents).select_related("document")
        for result in results.order_by("-document__document_date", "document_id", "pk"):
            resource = observation_resource(result, subject, site_url)
            if result.document.reference.startswith("DEMO-B08-"):
                demo_tag(resource, site_url)
            resources.append(resource)
            if "DiagnosticReport" in types and result.document.category == MedicalDocument.Category.REPORT:
                observations_by_document.setdefault(result.document_id, []).append({
                    "reference": full_url(site_url, "Observation", resource["id"]),
                })
    if "DiagnosticReport" in types or "DocumentReference" in types:
        if "DocumentReference" not in types:
            documents = documents.filter(category=MedicalDocument.Category.REPORT)
        for document in documents:
            document_resources = []
            if "DiagnosticReport" in types and document.category == MedicalDocument.Category.REPORT:
                document_resources.append(report_resource(
                    document, subject, site_url, observations_by_document.get(document.pk),
                ))
            if "DocumentReference" in types:
                document_resources.append(document_resource(document, subject, site_url, request))
            for resource in document_resources:
                if document.reference.startswith("DEMO-B08-"):
                    demo_tag(resource, site_url)
                resources.append(resource)

    bundle = {"resourceType": "Bundle", "type": "collection"}
    if resources:
        bundle["entry"] = [
            {"fullUrl": full_url(site_url, resource["resourceType"], resource["id"]), "resource": resource}
            for resource in resources
        ]
    return json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + "\n", len(resources)
