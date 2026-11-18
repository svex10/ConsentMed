from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.contrib.auth.forms import PasswordChangeForm
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .forms import PatientProfileForm
from .models import AccessLog, AccessRequest, Consent, MedicalDocument, PatientProfile
from .record_pdf import build_record_pdf


def patient_required(view):
    @wraps(view)
    @login_required(login_url="login")
    def wrapped(request, *args, **kwargs):
        if not PatientProfile.objects.filter(user_id=request.user.pk).exists():
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def account_context(user, *, pending_request_count=None):
    if pending_request_count is None:
        pending_request_count = AccessRequest.objects.filter(
            patient=user, status=AccessRequest.Status.PENDING,
        ).count()
    return {
        "prenom": user.first_name or user.get_username(),
        "has_profile_photo": PatientProfile.objects.filter(
            user_id=user.pk, photo__isnull=False,
        ).exists(),
        "demandes_en_attente": pending_request_count,
    }


@never_cache
@patient_required
@require_safe
def dashboard(request):
    today = timezone.localdate()
    active_consents = Consent.objects.filter(patient=request.user).with_effective_status(today).filter(
        effective_status=Consent.Status.ACTIVE,
    )
    statistics = active_consents.aggregate(
        consentements_actifs=Count("pk"),
        expirent_bientot=Count("pk", filter=Q(ends_on__lte=today + timedelta(days=7))),
    )
    access_logs = AccessLog.objects.filter(patient=request.user)
    statistics.update(
        access_logs.filter(accessed_at__date__range=(today.replace(day=1), today)).aggregate(
            acces_ce_mois=Count("pk"),
            acces_refuses=Count("pk", filter=Q(result=AccessLog.Result.DENIED)),
        )
    )
    return render(request, "patients/dashboard.html", {
        **account_context(request.user),
        "statistiques": statistics,
        "consultations_recentes": access_logs[:5],
    })


@never_cache
@patient_required
@require_safe
def consents(request):
    today = timezone.localdate()
    consent_list = Consent.objects.filter(patient=request.user).with_effective_status(today)
    search = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("statut", "")
    period = request.GET.get("periode", "")
    periods = {
        "actuelle": ("Inclut aujourd’hui", Q(starts_on__lte=today, ends_on__gte=today)),
        "future": ("À venir", Q(starts_on__gt=today)),
        "passee": ("Terminée", Q(ends_on__lt=today)),
    }
    filters = {}

    if search:
        consent_list = consent_list.filter(professional_name__icontains=search)
        filters["q"] = search
    if status in Consent.Status.values:
        consent_list = consent_list.filter(effective_status=status)
        filters["statut"] = status
    if period in periods:
        consent_list = consent_list.filter(periods[period][1])
        filters["periode"] = period

    consent_list = consent_list.select_related("professional").prefetch_related("categories")
    paginator = Paginator(consent_list, per_page=6)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "patients/consents.html", {
        **account_context(request.user),
        "filter_parameters": filters,
        "status_options": Consent.Status.choices,
        "period_options": [(key, label) for key, (label, _) in periods.items()],
        "page_obj": page,
        "page_numbers": paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
    })


@never_cache
@patient_required
@require_safe
def medical_records(request):
    documents = MedicalDocument.objects.filter(patient=request.user).defer("summary")
    search = request.GET.get("q", "").strip()[:160]
    category = request.GET.get("categorie", "")
    if category not in MedicalDocument.Category.values:
        category = ""

    if search:
        documents = documents.filter(
            Q(title__icontains=search)
            | Q(source__icontains=search)
            | Q(organization__icontains=search)
            | Q(reference__icontains=search)
        )

    counts = dict(
        documents.order_by().values_list("category").annotate(total=Count("pk"))
    )
    categories = [
        {"key": key, "label": label, "total": counts.get(key, 0)}
        for key, label in MedicalDocument.Category.choices
    ]
    search_parameters = {"q": search} if search else {}
    filter_parameters = search_parameters.copy()
    if category:
        documents = documents.filter(category=category)
        filter_parameters["categorie"] = category

    paginator = Paginator(documents, per_page=7)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "patients/records.html", {
        **account_context(request.user),
        "search": search,
        "category": category,
        "categories": categories,
        "search_total": sum(counts.values()),
        "search_parameters": search_parameters,
        "filter_parameters": filter_parameters,
        "page_obj": page,
        "page_numbers": paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
    })


@never_cache
@patient_required
@require_safe
def medical_document(request, pk):
    document = get_object_or_404(MedicalDocument, patient=request.user, pk=pk)
    return render(request, "patients/record_detail.html", {
        **account_context(request.user),
        "document": document,
        "results": list(document.results.all()),
    })


@never_cache
@patient_required
@require_safe
def medical_document_download(request, pk):
    document = get_object_or_404(MedicalDocument, patient=request.user, pk=pk)
    response = FileResponse(
        build_record_pdf(document, request.user),
        as_attachment=True,
        filename=f"consentmed-document-{document.pk}.pdf",
        content_type="application/pdf",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@sensitive_post_parameters()
@never_cache
@patient_required
@require_http_methods(["GET", "POST"])
def profile(request):
    user = request.user
    patient_profile = PatientProfile.objects.filter(user_id=user.pk).defer("photo").first()
    submitted = request.method == "POST"

    with translation.override("fr"):
        form = PatientProfileForm(
            request.POST if submitted else None,
            request.FILES if submitted else None,
            instance=patient_profile,
            user=user,
        )

        if submitted and form.is_valid():
            data = form.cleaned_data
            account_fields = ("last_name", "first_name", "email")
            profile_fields = ("birth_date", "sex", "cin", "phone", "blood_group", "address")
            profile_values = {field: data[field] for field in profile_fields}
            if data["photo_upload"] is not None:
                profile_values["photo"] = data["photo_upload"]

            with transaction.atomic():
                for field in account_fields:
                    setattr(user, field, data[field])
                user.save(update_fields=account_fields)
                PatientProfile.objects.update_or_create(
                    user_id=user.pk, defaults=profile_values,
                )

            messages.success(request, "Votre profil a été enregistré.")
            return redirect("patients:profile")

        return render(request, "patients/profile.html", {
            **account_context(user),
            "form": form,
            "profile": patient_profile,
        })


@never_cache
@patient_required
@require_safe
def profile_photo(request):
    photo = PatientProfile.objects.filter(user_id=request.user.pk).values_list(
        "photo", flat=True,
    ).first()
    if photo is None:
        raise Http404
    return HttpResponse(bytes(photo), content_type="image/png")


@sensitive_post_parameters()
@never_cache
@patient_required
@require_http_methods(["GET", "POST"])
def password_change(request):
    with translation.override("fr"):
        if request.method == "POST":
            with transaction.atomic():
                user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
                form = PasswordChangeForm(user, request.POST)
                if form.is_valid():
                    user = form.save(commit=False)
                    user.save(update_fields=["password"])
                    PatientProfile.objects.filter(user_id=user.pk).update(
                        password_changed_at=timezone.now(),
                    )
                    update_session_auth_hash(request, user)
                    messages.success(request, "Votre mot de passe a été modifié.")
                    return redirect("patients:profile")
        else:
            form = PasswordChangeForm(request.user)

        return render(request, "patients/password_change.html", {
            **account_context(request.user),
            "form": form,
        })
