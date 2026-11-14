from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .fhir_export import RESOURCE_CHOICES, build_export, patient_fhir_id
from .models import Consent
from .views import account_context


class ConsentScopeField(forms.ModelChoiceField):
    def label_from_instance(self, consent):
        return f"#C-{consent.pk:04d} · {consent.professional_name}"


class FhirExportForm(forms.Form):
    ressources = forms.MultipleChoiceField(
        choices=RESOURCE_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        label="Ressources à exporter",
        error_messages={
            "required": "Sélectionnez au moins un type de ressource.",
            "invalid_choice": "Choisissez parmi les types de ressources proposés.",
        },
    )
    consentement = ConsentScopeField(
        queryset=Consent.objects.none(),
        label="Limiter à un consentement actif",
        empty_label="Mon dossier complet",
        required=False,
        error_messages={"invalid_choice": "Sélectionnez un consentement actif de votre compte."},
    )

    def __init__(self, data, *, patient, today):
        super().__init__(data)
        self.fields["consentement"].queryset = (
            Consent.objects.filter(patient=patient)
            .with_effective_status(today)
            .filter(effective_status=Consent.Status.ACTIVE)
            .only("professional_name", "starts_on", "ends_on")
        )


@never_cache
@login_required(login_url="login")
@require_safe
def fhir_export(request):
    today = timezone.localdate()
    default_types = {"ressources": ["Patient", "Observation"]}
    form = FhirExportForm(request.GET or default_types, patient=request.user, today=today)
    context = {**account_context(request.user), "form": form, "patient_id": patient_fhir_id(request.user)}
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
@login_required(login_url="login")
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
