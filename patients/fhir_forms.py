from django import forms

from .fhir_export import RESOURCE_CHOICES
from .models import Consent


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
