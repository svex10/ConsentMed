from urllib.parse import urlencode

from django.contrib import messages
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from .fhir_export import build_export, patient_fhir_id
from .fhir_forms import FhirExportForm
from .fhir_server import FhirServerError, fhir_server_state, publish_collection
from .views import account_context, patient_required


@never_cache
@patient_required
@require_safe
def fhir_export(request):
    today = timezone.localdate()
    default_types = {"ressources": ["Patient", "Observation"]}
    form = FhirExportForm(request.GET or default_types, patient=request.user, today=today)
    context = {
        **account_context(request.user),
        "form": form,
        "patient_id": patient_fhir_id(request.user),
        "fhir_server_state": fhir_server_state()[0],
    }
    if form.is_valid():
        types = form.cleaned_data["ressources"]
        scope = form.cleaned_data["consentement"]
        payload, count = build_export(request, types, scope, today)
        context.update(preview=payload, resource_count=count, consent_scope=scope)
        if count:
            query = [("ressources", resource_type) for resource_type in dict.fromkeys(types)]
            if scope is not None:
                query.append(("consentement", scope.pk))
            context["download_url"] = reverse("patients:fhir_download", query=query)

    response = render(request, "patients/fhir_export.html", context)
    response["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@patient_required
@require_POST
def fhir_publish(request):
    today = timezone.localdate()
    form = FhirExportForm(request.POST, patient=request.user, today=today)
    if not form.is_valid():
        messages.error(request, "Vérifiez les ressources et le consentement sélectionnés.")
        return redirect("patients:fhir_export")

    types = form.cleaned_data["ressources"]
    scope = form.cleaned_data["consentement"]
    payload, resource_count = build_export(request, types, scope, today)
    if not resource_count:
        messages.error(request, "Aucune ressource autorisée ne correspond à cette sélection.")
        return redirect("patients:fhir_export")

    try:
        published_count = publish_collection(payload)
    except FhirServerError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"{published_count} ressource(s) FHIR envoyée(s) au serveur HAPI local.",
        )

    query = [("ressources", resource_type) for resource_type in types]
    if scope is not None:
        query.append(("consentement", scope.pk))
    url = reverse("patients:fhir_export")
    return redirect(f"{url}?{urlencode(query)}")


@never_cache
@patient_required
@require_safe
def fhir_download(request):
    today = timezone.localdate()
    form = FhirExportForm(request.GET, patient=request.user, today=today)
    if not form.is_valid():
        return HttpResponseBadRequest("Vérifiez la sélection de ressources et le consentement dans la page Export FHIR.")

    payload, count = build_export(request, form.cleaned_data["ressources"], form.cleaned_data["consentement"], today)
    if not count:
        return HttpResponseBadRequest("Aucune ressource ne correspond à cette sélection.")

    response = HttpResponse(payload, content_type="application/fhir+json; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="consentmed-export-fhir.json"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    return response
