from django import forms
from django.db.models import F
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .blockchain import verify_consent_on_ledger
from .consent_integrity import DEMO_LABELS, compare_fingerprints
from .models import Consent
from .views import account_context, patient_required


class ConsentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, consent):
        label = f"#C-{consent.pk:04d} · {consent.professional_name} · {consent.get_purpose_display()}"
        if consent.demo_number in DEMO_LABELS:
            label += f" · {DEMO_LABELS[consent.demo_number]}"
        return label


class IntegrityForm(forms.Form):
    consentement = ConsentChoiceField(
        queryset=Consent.objects.none(),
        label="Consentement",
        empty_label="Choisir un consentement",
        error_messages={
            "required": "Choisissez un consentement.",
            "invalid_choice": "Sélectionnez un consentement de votre compte.",
        },
        widget=forms.Select(attrs={"id": "integrity-consent"}),
    )

    def __init__(self, *args, consents, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["consentement"].queryset = consents


@never_cache
@patient_required
@require_safe
def integrity(request):
    owned_consents = Consent.objects.filter(patient=request.user)
    choices = owned_consents.only("professional_name", "purpose", "demo_number")
    data = request.GET if "consentement" in request.GET else None
    initial = choices.first() if data is None else None
    form = IntegrityForm(data, consents=choices, initial={"consentement": initial})

    consent = initial
    if form.is_bound and form.is_valid():
        consent = form.cleaned_data["consentement"]

    comparison = None
    blockchain_verification = None
    if consent is not None:
        # Relire les champs et les catégories dans la même requête SQL.
        snapshot = list(
            owned_consents.filter(pk=consent.pk)
            .annotate(category_code=F("categories__category"))
            .order_by("categories__pk")
        )
        if not snapshot:
            raise Http404

        consent = snapshot[0]
        categories = [row.category_code for row in snapshot if row.category_code is not None]
        comparison = compare_fingerprints(consent, categories)
        blockchain_verification = verify_consent_on_ledger(consent)

    return render(request, "patients/integrity.html", {
        **account_context(request.user),
        "has_consents": consent is not None or choices.exists(),
        "form": form,
        "consent": consent,
        "comparison": comparison,
        "blockchain_verification": blockchain_verification,
    })
