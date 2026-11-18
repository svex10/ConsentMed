from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from patients.models import (
    AccessLog, AccessRequest, AccessRequestCategory, Consent, MedicalDocument,
    PatientProfile,
)

from .professional_forms import (
    ProfessionalAccessRequestForm, ProfessionalHistoryFilters, ProfessionalProfileForm,
)


def verified_professional_required(view):
    @wraps(view)
    @login_required(login_url="login")
    def wrapped(request, *args, **kwargs):
        profile = getattr(request.user, "professional_profile", None)
        if (
            not request.user.groups.filter(name="Professionnel").exists()
            or profile is None
            or profile.verification_status != profile.VerificationStatus.APPROVED
            or not profile.is_active
        ):
            raise PermissionDenied
        request.professional_profile = profile
        return view(request, *args, **kwargs)

    return wrapped


@never_cache
@require_safe
@verified_professional_required
def page1(request):
    profile = request.professional_profile
    today = timezone.localdate()
    consents = Consent.objects.filter(professional=profile).with_effective_status(today)
    active = consents.filter(effective_status=Consent.Status.ACTIVE)
    logs = AccessLog.objects.filter(professional=profile).select_related("patient")
    statistics = {
        "patients_accessibles": active.values("patient_id").distinct().count(),
        "expirent_bientot": active.filter(
            ends_on__lte=today + timedelta(days=7),
        ).count(),
        "demandes_en_attente": AccessRequest.objects.filter(
            professional=profile, status=AccessRequest.Status.PENDING,
        ).count(),
        "consultations_aujourdhui": logs.filter(accessed_at__date=today).count(),
    }
    return render(request, "page1.html", {
        "profile": profile,
        "statistics": statistics,
        "recent_logs": logs[:5],
        "expiring_consents": active.filter(
            ends_on__lte=today + timedelta(days=7),
        ).select_related("patient").prefetch_related("categories")[:5],
    })


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
@verified_professional_required
def page2(request):
    profile = request.professional_profile
    form = ProfessionalProfileForm(
        request.POST or None,
        request.FILES or None,
        user=request.user,
        profile=profile,
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            request.user.first_name = data["first_name"]
            request.user.last_name = data["last_name"]
            request.user.email = data["email"]
            request.user.username = data["email"]
            request.user.save(update_fields=["first_name", "last_name", "email", "username"])
            profile.name = " ".join(filter(None, (data["first_name"], data["last_name"])))
            for field in ("profession", "specialty", "organization", "phone"):
                setattr(profile, field, data[field])
            update_fields = [
                "name", "profession", "specialty", "organization", "phone",
            ]
            if data["photo_upload"] is not None:
                profile.photo = data["photo_upload"]
                update_fields.append("photo")
            profile.save(update_fields=update_fields)
        messages.success(request, "Votre profil professionnel a été enregistré.")
        return redirect("page2")
    return render(request, "page2.html", {"profile": profile, "form": form})


@never_cache
@require_safe
@verified_professional_required
def professional_photo(request):
    photo = request.professional_profile.photo
    if photo is None:
        raise Http404
    response = HttpResponse(bytes(photo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
@verified_professional_required
def page3(request):
    profile = request.professional_profile
    form = ProfessionalAccessRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        patient_profile = PatientProfile.objects.filter(
            access_code=form.cleaned_data["patient_code"],
        ).select_related("user").first()
        if patient_profile is None:
            form.add_error("patient_code", "Aucun patient ne correspond à ce code.")
        else:
            with transaction.atomic():
                access_request = AccessRequest.objects.create(
                    patient=patient_profile.user,
                    professional=profile,
                    purpose=form.cleaned_data["purpose"],
                )
                AccessRequestCategory.objects.bulk_create([
                    AccessRequestCategory(request=access_request, category=category)
                    for category in form.cleaned_data["categories"]
                ])
            messages.success(request, "La demande a été envoyée au patient.")
            return redirect(f"{reverse('page4')}?demande={access_request.pk}")
    return render(request, "page3.html", {"form": form})


@never_cache
@require_safe
@verified_professional_required
def page4(request):
    access_request = get_object_or_404(
        AccessRequest.objects.filter(professional=request.professional_profile)
        .select_related("patient").prefetch_related("categories"),
        pk=request.GET.get("demande"),
    )
    if access_request.status == AccessRequest.Status.REFUSED:
        return redirect(f"{reverse('page5')}?demande={access_request.pk}")
    return render(request, "page4.html", {"access_request": access_request})


@never_cache
@require_safe
@verified_professional_required
def page5(request):
    access_request = get_object_or_404(
        AccessRequest.objects.filter(
            professional=request.professional_profile,
            status=AccessRequest.Status.REFUSED,
        ).select_related("patient").prefetch_related("categories"),
        pk=request.GET.get("demande"),
    )
    return render(request, "page5.html", {"access_request": access_request})


@never_cache
@require_safe
@verified_professional_required
def page6(request):
    today = timezone.localdate()
    consents = Consent.objects.filter(
        professional=request.professional_profile,
    ).with_effective_status(today).select_related("patient").prefetch_related("categories")
    search = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("statut", "")
    if search:
        consents = consents.filter(
            Q(patient__first_name__icontains=search)
            | Q(patient__last_name__icontains=search)
        )
    if status in (Consent.Status.ACTIVE, Consent.Status.EXPIRED, Consent.Status.REVOKED):
        consents = consents.filter(effective_status=status)
    paginator = Paginator(consents, 10)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "page6.html", {
        "consent_page": page,
        "search": search,
        "status": status,
        "status_options": (
            (Consent.Status.ACTIVE, "Actives"),
            (Consent.Status.EXPIRED, "Expirées"),
            (Consent.Status.REVOKED, "Révoquées"),
        ),
    })


@never_cache
@require_safe
@verified_professional_required
def page7(request):
    consent = get_object_or_404(
        Consent.objects.filter(
            professional=request.professional_profile,
        ).with_effective_status(timezone.localdate()).filter(
            effective_status=Consent.Status.ACTIVE,
        ).select_related("patient").prefetch_related("categories"),
        pk=request.GET.get("consent"),
    )
    allowed_categories = list(consent.categories.values_list("category", flat=True))
    categories = [
        {
            "code": code,
            "label": label,
            "documents": MedicalDocument.objects.filter(
                patient=consent.patient, category=code,
            ),
        }
        for code, label in MedicalDocument.Category.choices
        if code in allowed_categories
    ]
    AccessLog.objects.create(
        patient=consent.patient,
        professional=request.professional_profile,
        professional_name=request.professional_profile.name,
        data_label="Dossier médical",
        consent=consent,
        result=AccessLog.Result.ALLOWED,
    )
    return render(request, "page7.html", {
        "consent": consent,
        "categories": categories,
    })


@never_cache
@require_safe
@verified_professional_required
def page8(request):
    profile = request.professional_profile
    form = ProfessionalHistoryFilters(request.GET or None)
    logs = AccessLog.objects.filter(
        professional=profile,
    ).select_related("patient", "consent")
    if form.is_valid():
        start_date = form.cleaned_data.get("start_date")
        end_date = form.cleaned_data.get("end_date")
        result = form.cleaned_data.get("result")
        if start_date:
            logs = logs.filter(accessed_at__date__gte=start_date)
        if end_date:
            logs = logs.filter(accessed_at__date__lte=end_date)
        if result:
            logs = logs.filter(result=result)
    else:
        logs = logs.none()
    paginator = Paginator(logs, 10)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "page8.html", {
        "history_form": form,
        "history_page": page,
    })
