import json
from uuid import UUID, uuid4

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Exists, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .blockchain import queue_consent_event
from .consent_forms import (
    CategoriesForm, ConfirmationForm, ConsentEditForm, ConsentRevokeForm,
    PeriodForm, ProfessionalForm, PurposeForm,
)
from .consent_integrity import compare_fingerprints
from .models import (
    AccessLog, AccessRequest, BlockchainProofEvent, Consent, ConsentCategory,
    ConsentProfessional, MedicalDocument,
)
from .views import account_context, patient_required


SESSION_KEY = "patients_consent_form"
STEP_LABELS = (
    "Professionnel", "Données", "Finalité", "Période", "Récapitulatif",
)
STEP_TITLES = (
    "Choisissez un professionnel",
    "Quelles données partager ?",
    "Définissez la finalité",
    "Définissez la période d’accès",
    "Vérifiez votre consentement",
)
CATEGORY_DESCRIPTIONS = {
    MedicalDocument.Category.LABORATORY: "Résultats de laboratoire et bilans biologiques",
    MedicalDocument.Category.PRESCRIPTION: "Prescriptions et traitements médicaux",
    MedicalDocument.Category.HISTORY: "Historique médical et allergies",
    MedicalDocument.Category.IMAGING: "Radiographies, IRM et échographies",
    MedicalDocument.Category.REPORT: "Comptes rendus et rapports médicaux",
}
EDITABLE_CONSENT_STATES = (Consent.Status.DRAFT, Consent.Status.ACTIVE, Consent.Status.SCHEDULED)
REVOCABLE_CONSENT_STATES = (Consent.Status.ACTIVE, Consent.Status.SCHEDULED)
ACCESS_REQUEST_FLOW_KEY = "patients_access_request_consent"


def step_url(step, access_request=None):
    query = {"etape": step} if step > 1 else None
    if access_request is not None:
        return reverse(
            "patients:access_request_approve", kwargs={"request_pk": access_request.pk}, query=query,
        )
    return reverse("patients:consent_create", query=query)


def next_incomplete_step(answers):
    for number, field in enumerate(("professional", "categories", "purpose", "starts_on"), start=1):
        if field not in answers:
            return number
    return len(STEP_LABELS)


def submitted_consent_exists(patient, raw_token, access_request=None):
    try:
        token = UUID(raw_token)
    except ValueError:
        return False
    consents = Consent.objects.filter(patient=patient, creation_token=token)
    if access_request is not None:
        consents = consents.filter(source_access_request=access_request)
    return consents.exists()


def directory_context(request, directory, selected_professional):
    search = request.GET.get("q", "").strip()[:150]
    organization = request.GET.get("etablissement", "").strip()[:150]
    organizations = list(
        directory.exclude(organization="").order_by("organization").values_list("organization", flat=True).distinct()
    )
    filtered = directory
    filters = {}
    if search:
        filtered = filtered.filter(Q(name__icontains=search) | Q(specialty__icontains=search))
        filters["q"] = search
    if organization in organizations:
        filtered = filtered.filter(organization=organization)
        filters["etablissement"] = organization
    page = Paginator(filtered, 12).get_page(request.GET.get("page"))
    rows = list(page)
    selected_outside_page = None
    if selected_professional and selected_professional not in rows:
        selected_outside_page = selected_professional
    return {
        "directory_filters": filters,
        "organizations": organizations,
        "professionals": rows,
        "professional_page": page,
        "selected_outside_page": selected_outside_page,
        "directory_has_entries": bool(page.paginator.count or (filters and directory.exists())),
    }


def review_signature(flow, professional):
    values = (
        flow["token"], flow["answers"], professional.name, professional.specialty,
        professional.organization, professional.demo_code,
    )
    if flow.get("request_id") is not None:
        values += (flow["request_id"],)
    serialized = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return salted_hmac("patients.consent.review", serialized, algorithm="sha256").hexdigest()


class AccessRequestChanged(Exception):
    pass


def save_consent(patient, flow, professional, dates, access_request=None):
    answers = flow["answers"]
    categories = answers["categories"]
    try:
        with transaction.atomic():
            consent = Consent.objects.create(
                patient=patient,
                professional=professional,
                professional_name=professional.name,
                specialty=professional.specialty,
                organization=professional.organization,
                purpose=answers["purpose"],
                purpose_details=answers["purpose_details"],
                starts_on=dates["starts_on"],
                ends_on=dates["ends_on"],
                status=Consent.Status.ACTIVE,
                creation_token=flow["token"],
            )
            if access_request is not None:
                professional_available = ConsentProfessional.objects.filter(pk=professional.pk, is_active=True)
                approved = AccessRequest.objects.filter(
                    Exists(professional_available),
                    pk=access_request.pk, patient=patient,
                    status=AccessRequest.Status.PENDING, professional=professional, purpose=answers["purpose"],
                ).update(
                    status=AccessRequest.Status.APPROVED, responded_at=timezone.now(), consent=consent,
                )
                current_categories = set(access_request.categories.values_list("category", flat=True))
                if not approved or not set(categories).issubset(current_categories):
                    raise AccessRequestChanged
            ConsentCategory.objects.bulk_create([
                ConsentCategory(consent=consent, category=category) for category in categories
            ])
            consent.integrity_hash = consent.calculate_integrity_hash(categories)
            consent.save(update_fields=["integrity_hash"])
            queue_consent_event(
                consent, BlockchainProofEvent.Action.CREATED,
                consent.integrity_hash, consent.created_at,
            )
    except IntegrityError:
        if not submitted_consent_exists(patient, flow["token"], access_request):
            raise


def prepare_access_request(request, request_pk):
    access_request = get_object_or_404(
        AccessRequest.objects.filter(patient=request.user).select_related("professional").prefetch_related("categories"),
        pk=request_pk,
    )
    if access_request.status != AccessRequest.Status.PENDING:
        messages.info(request, "Cette demande a déjà été traitée.")
        return access_request, None
    if not access_request.professional.is_active:
        messages.warning(request, "Le professionnel de cette demande est indisponible dans l’annuaire.")
        return access_request, None

    requested_codes = {entry.category for entry in access_request.categories.all()}
    category_codes = [code for code in MedicalDocument.Category.values if code in requested_codes]
    if not category_codes or access_request.purpose not in Consent.Purpose.values:
        messages.warning(request, "Cette demande doit préciser une finalité et des catégories de données valides.")
        return access_request, None
    return access_request, category_codes


@sensitive_post_parameters()
@never_cache
@patient_required
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def consent_create(request, request_pk=None):
    access_request = None
    requested_categories = None
    session_key = SESSION_KEY
    if request_pk is not None:
        access_request, requested_categories = prepare_access_request(request, request_pk)
        session_key = ACCESS_REQUEST_FLOW_KEY
        if requested_categories is None:
            saved_flow = request.session.get(session_key)
            if saved_flow and saved_flow.get("request_id") == request_pk:
                request.session.pop(session_key)
            return redirect("patients:access_requests")

    raw_step = request.GET.get("etape", "1")
    if raw_step not in ("1", "2", "3", "4", "5"):
        return redirect(step_url(1, access_request))
    step = int(raw_step)
    submitted = request.method == "POST"
    flow = request.session.get(session_key)
    if flow and (flow["patient"] != str(request.user.pk) or flow.get("request_id") != request_pk):
        flow = None

    if submitted and (not flow or request.POST.get("flow_token") != flow["token"]):
        if access_request is None and step == 5 and submitted_consent_exists(request.user, request.POST.get("flow_token", "")):
            messages.success(request, "Ce consentement est déjà enregistré.")
            return redirect("patients:consents")
        messages.warning(request, "Ce formulaire a expiré. Rouvrez-le pour continuer.")
        return redirect(step_url(1, access_request))

    if not flow:
        flow = {"token": str(uuid4()), "patient": str(request.user.pk), "answers": {}}
        if access_request is not None:
            flow["request_id"] = request_pk
            flow["answers"] = {
                "professional": str(access_request.professional_id),
                "categories": requested_categories,
                "purpose": access_request.purpose,
                "purpose_details": "",
            }
        request.session[session_key] = flow

    answers = flow["answers"]
    if access_request is not None and (
        answers["professional"] != str(access_request.professional_id)
        or answers["purpose"] != access_request.purpose
        or not set(answers["categories"]).issubset(requested_categories)
    ):
        request.session.pop(session_key)
        messages.warning(request, "La demande a changé. Vérifiez ses informations avant de continuer.")
        return redirect("patients:access_requests")

    allowed_step = next_incomplete_step(answers)
    if step > allowed_step:
        return redirect(step_url(allowed_step, access_request))

    directory = ConsentProfessional.objects.filter(is_active=True)
    if access_request is not None:
        directory = directory.filter(pk=access_request.professional_id)
        professional = access_request.professional
    else:
        professional = directory.filter(pk=answers["professional"]).first() if "professional" in answers else None
    if step > 1 and professional is None:
        answers.pop("professional", None)
        request.session[session_key] = flow
        messages.warning(request, "Ce professionnel n’est plus disponible. Choisissez un autre professionnel.")
        return redirect(step_url(1, access_request))

    today = timezone.localdate()
    post_data = request.POST if submitted else None
    context = {
        **account_context(request.user),
        "steps": STEP_LABELS,
        "step": step,
        "step_title": STEP_TITLES[step - 1],
        "form_url": step_url(step, access_request),
        "previous_url": step_url(step - 1, access_request) if step > 1 else None,
        "flow_token": flow["token"],
        "professional": professional,
        "access_request": access_request,
    }

    if step == 1:
        form = ProfessionalForm(post_data, directory=directory, initial=answers)
        context.update(directory_context(request, directory, professional))
    elif step == 2:
        form = CategoriesForm(post_data, initial=answers, allowed_categories=requested_categories)
        context["category_options"] = [
            (code, label, CATEGORY_DESCRIPTIONS[code]) for code, label in form.fields["categories"].choices
        ]
    elif step == 3:
        form = PurposeForm(post_data, initial=answers, fixed_purpose=access_request.purpose if access_request else None)
    elif step == 4:
        initial = {"starts_on": today, **answers}
        form = PeriodForm(post_data, today=today, initial=initial)
    else:
        saved_period = PeriodForm(answers, today=today)
        if not saved_period.is_valid():
            messages.warning(request, "Vérifiez la période avant de confirmer votre consentement.")
            return redirect(step_url(4, access_request))
        dates = saved_period.cleaned_data
        signature = review_signature(flow, professional)
        form = ConfirmationForm(post_data)
        if submitted and form.is_valid():
            if constant_time_compare(request.POST.get("review_signature", ""), signature):
                try:
                    save_consent(request.user, flow, professional, dates, access_request)
                except AccessRequestChanged:
                    request.session.pop(session_key, None)
                    messages.warning(request, "Cette demande a changé ou a déjà été traitée.")
                    return redirect("patients:access_requests")
                request.session.pop(session_key, None)
                if access_request is not None:
                    messages.success(request, "La demande a été approuvée et le consentement a été enregistré.")
                    return redirect("patients:access_requests")
                messages.success(request, "Votre consentement a été enregistré.")
                return redirect("patients:consents")
            form.add_error("confirm", "Le récapitulatif a changé. Relisez-le et confirmez à nouveau.")
        context.update(
            review_signature=signature,
            selected_categories=[MedicalDocument.Category(code).label for code in answers["categories"]],
            selected_purpose=Consent.Purpose(answers["purpose"]).label,
            purpose_details=answers["purpose_details"],
            starts_on=dates["starts_on"],
            ends_on=dates["ends_on"],
            period_days=(dates["ends_on"] - dates["starts_on"]).days + 1,
        )

    if step < len(STEP_LABELS) and submitted and form.is_valid():
        data = form.cleaned_data
        if step == 1:
            answers["professional"] = str(data["professional"].pk)
        elif step == 4:
            answers.update({field: value.isoformat() for field, value in data.items()})
        else:
            answers.update(data)
        request.session[session_key] = flow
        return redirect(step_url(step + 1, access_request))

    return render(request, "patients/consent_create.html", {**context, "form": form})


@never_cache
@patient_required
@require_safe
def consent_detail(request, pk):
    today = timezone.localdate()
    consents = (
        Consent.objects.filter(patient=request.user)
        .with_effective_status(today)
        .select_related("professional")
        .prefetch_related("categories")
    )
    consent = get_object_or_404(consents, pk=pk)
    categories = list(consent.categories.all())
    category_codes = [category.category for category in categories]

    fingerprints = compare_fingerprints(consent, category_codes)
    states = Consent.Status
    status = states(consent.effective_status)

    can_revoke = status in REVOCABLE_CONSENT_STATES
    revoke_form = ConsentRevokeForm() if can_revoke else None
    revoke_signature = consent_version_signature(consent, category_codes, "revoke") if can_revoke else None
    blockchain_events = list(
        consent.blockchain_events.order_by("-created_at", "-pk")[:10]
    )
    phase = {
        states.DRAFT: 1,
        states.SCHEDULED: 2,
        states.ACTIVE: 2,
        states.EXPIRED: 3,
        states.REVOKED: 3,
    }[status]
    lifecycle = (
        ("Brouillon", "document"),
        (states.SCHEDULED.label if status == states.SCHEDULED else states.ACTIVE.label, "shield"),
        (status.label if phase == 3 else "Expiré / Révoqué", "clock"),
    )

    return render(request, "patients/consent_detail.html", {
        **account_context(request.user),
        "consent": consent,
        "categories": categories,
        "fingerprint_matches": fingerprints["matches"],
        "revocation_hash_matches": fingerprints["revocation_matches"],
        "lifecycle": lifecycle,
        "phase": phase,
        "active": status == states.ACTIVE,
        "can_edit": status in EDITABLE_CONSENT_STATES,
        "can_revoke": can_revoke,
        "revoke_form": revoke_form,
        "revoke_signature": revoke_signature,
        "blockchain_events": blockchain_events,
        "latest_blockchain_event": blockchain_events[0] if blockchain_events else None,
        "days_remaining": (consent.ends_on - today).days + 1 if status == states.ACTIVE else None,
        "days_until_start": (consent.starts_on - today).days if status == states.SCHEDULED else None,
        "access_logs": AccessLog.objects.filter(patient=request.user, consent=consent)[:6],
    })


def consent_version_signature(consent, categories, action):
    snapshot = consent.calculate_integrity_hash(categories)
    value = f"{consent.status}:{consent.integrity_hash}:{snapshot}"
    return salted_hmac(f"patients.consent.{action}", value, algorithm="sha256").hexdigest()


def save_consent_edit(current_consent, consent, cleaned, categories_before):
    categories = cleaned["categories"]
    fields = {
        "purpose": cleaned["purpose"],
        "purpose_details": cleaned["purpose_details"],
        "starts_on": cleaned["starts_on"],
        "ends_on": cleaned["ends_on"],
    }
    professional = cleaned["professional"]
    if professional is not None:
        fields.update(
            professional_id=professional.pk,
            professional_name=professional.name,
            specialty=professional.specialty,
            organization=professional.organization,
        )

    if set(categories) == set(categories_before) and all(
        getattr(consent, field) == value for field, value in fields.items()
    ):
        return "unchanged"

    # Applique l’écriture uniquement à la version présentée au patient.
    same_version = current_consent.filter(
        status=consent.status,
        integrity_hash=consent.integrity_hash,
        modified_at=consent.modified_at,
    )
    for field, value in fields.items():
        setattr(consent, field, value)
    consent.modified_at = timezone.now()
    consent.integrity_hash = consent.calculate_integrity_hash(categories)

    with transaction.atomic():
        updated = same_version.update(
            **fields, modified_at=consent.modified_at, integrity_hash=consent.integrity_hash,
        )
        if not updated:
            return "conflict"

        ConsentCategory.objects.filter(consent=consent).exclude(category__in=categories).delete()
        existing_categories = set(categories_before)
        ConsentCategory.objects.bulk_create([
            ConsentCategory(consent=consent, category=category)
            for category in categories if category not in existing_categories
        ])
        queue_consent_event(
            consent, BlockchainProofEvent.Action.UPDATED,
            consent.integrity_hash, consent.modified_at,
        )

    return "saved"


@sensitive_post_parameters()
@never_cache
@patient_required
@require_http_methods(["GET", "HEAD", "POST"])
def consent_edit(request, pk):
    today = timezone.localdate()
    owned_consent = Consent.objects.filter(patient=request.user, pk=pk)
    consent = get_object_or_404(owned_consent.with_effective_status(today).prefetch_related("categories"))
    if consent.effective_status not in EDITABLE_CONSENT_STATES:
        messages.warning(request, "Ce consentement ne peut plus être modifié.")
        return redirect("patients:consent_detail", pk=pk)

    categories = [entry.category for entry in consent.categories.all()]
    signature = consent_version_signature(consent, categories, "edit")
    submitted = request.method == "POST"
    form = ConsentEditForm(
        request.POST if submitted else None, consent=consent, categories=categories, today=today,
    )
    if submitted:
        stale_message = "Ce consentement a changé depuis l’ouverture du formulaire. Vérifiez sa fiche avant de réessayer."
        if not constant_time_compare(request.POST.get("edit_signature", ""), signature):
            messages.warning(request, stale_message)
            return redirect("patients:consent_detail", pk=pk)
        if form.is_valid():
            result = save_consent_edit(owned_consent, consent, form.cleaned_data, categories)
            if result == "saved":
                messages.success(request, "Les modifications du consentement ont été enregistrées.")
            elif result == "unchanged":
                messages.info(request, "Le formulaire contenait les mêmes informations.")
            else:
                messages.warning(request, stale_message)
            return redirect("patients:consent_detail", pk=pk)

    return render(request, "patients/consent_edit.html", {
        **account_context(request.user),
        "consent": consent,
        "form": form,
        "edit_signature": signature,
    })


@sensitive_post_parameters()
@never_cache
@patient_required
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def consent_revoke(request, pk):
    today = timezone.localdate()
    owned_consent = Consent.objects.filter(patient=request.user, pk=pk)
    consent = get_object_or_404(owned_consent.with_effective_status(today).prefetch_related("categories"))
    states = Consent.Status

    if consent.effective_status == states.REVOKED:
        messages.info(request, "Ce consentement est déjà révoqué.")
        return redirect("patients:consent_detail", pk=pk)
    if consent.effective_status not in REVOCABLE_CONSENT_STATES:
        messages.warning(request, "La révocation est réservée aux consentements actifs ou à venir.")
        return redirect("patients:consent_detail", pk=pk)

    category_codes = [entry.category for entry in consent.categories.all()]
    signature = consent_version_signature(consent, category_codes, "revoke")
    submitted = request.method == "POST"
    revoke_form = ConsentRevokeForm(request.POST if submitted else None)
    if submitted:
        stale_message = "Ce consentement a changé. Vérifiez sa fiche avant de confirmer la révocation."
        if not constant_time_compare(request.POST.get("revoke_signature", ""), signature):
            messages.warning(request, stale_message)
            return redirect("patients:consent_detail", pk=pk)
        if revoke_form.is_valid():
            revoked_at = timezone.now()
            consent.revoked_at = revoked_at
            consent.revocation_reason = revoke_form.cleaned_data["reason"]
            revocation_hash = consent.calculate_revocation_hash(category_codes)
            # Une seule écriture confirme la révocation de la version affichée.
            with transaction.atomic():
                updated = owned_consent.filter(
                    status=states.ACTIVE,
                    ends_on__gte=timezone.localdate(revoked_at),
                    modified_at=consent.modified_at,
                    integrity_hash=consent.integrity_hash,
                ).update(
                    status=states.REVOKED,
                    revoked_at=revoked_at,
                    revocation_reason=consent.revocation_reason,
                    revocation_hash=revocation_hash,
                )
                if updated:
                    queue_consent_event(
                        consent, BlockchainProofEvent.Action.REVOKED,
                        revocation_hash, revoked_at,
                    )
            if updated:
                messages.success(request, "Le consentement a été révoqué.")
            else:
                messages.warning(request, stale_message)
            return redirect("patients:consent_detail", pk=pk)

    return render(request, "patients/consent_revoke.html", {
        **account_context(request.user),
        "consent": consent,
        "revoke_form": revoke_form,
        "revoke_signature": signature,
    })
