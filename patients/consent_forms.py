from django import forms

from .models import Consent, ConsentProfessional, MedicalDocument


class ProfessionalForm(forms.Form):
    professional = forms.ModelChoiceField(
        queryset=ConsentProfessional.objects.none(),
        error_messages={
            "required": "Choisissez un professionnel.",
            "invalid_choice": "Choisissez un professionnel disponible dans l’annuaire.",
        },
    )

    def __init__(self, *args, directory, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professional"].queryset = directory


class CategoriesForm(forms.Form):
    categories = forms.MultipleChoiceField(
        choices=MedicalDocument.Category.choices,
        error_messages={
            "required": "Sélectionnez au moins une catégorie.",
            "invalid_choice": "Sélectionnez les catégories proposées dans le formulaire.",
        },
    )

    def __init__(self, *args, allowed_categories=None, **kwargs):
        super().__init__(*args, **kwargs)
        if allowed_categories is not None:
            self.fields["categories"].choices = [
                (code, label) for code, label in MedicalDocument.Category.choices if code in allowed_categories
            ]

    def clean_categories(self):
        selected = set(self.cleaned_data["categories"])
        return [code for code in MedicalDocument.Category.values if code in selected]


class PurposeForm(forms.Form):
    purpose = forms.ChoiceField(
        label="Finalité",
        choices=[("", "Choisir une finalité"), *Consent.Purpose.choices],
        error_messages={
            "required": "Choisissez une finalité.",
            "invalid_choice": "Choisissez une finalité proposée dans le formulaire.",
        },
    )
    purpose_details = forms.CharField(
        label="Précision complémentaire (facultatif)",
        max_length=500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
        error_messages={"max_length": "La précision peut comporter jusqu’à 500 caractères."},
    )

    def __init__(self, *args, fixed_purpose=None, **kwargs):
        super().__init__(*args, **kwargs)
        if fixed_purpose is not None:
            self.initial["purpose"] = fixed_purpose
            self.fields["purpose"].disabled = True


class PeriodForm(forms.Form):
    starts_on = forms.DateField(
        label="Date de début",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "max": "9999-12-31"}),
        error_messages={"required": "Indiquez une date de début.", "invalid": "Indiquez une date de début valide."},
    )
    ends_on = forms.DateField(
        label="Date de fin",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "max": "9999-12-31"}),
        error_messages={"required": "Indiquez une date de fin.", "invalid": "Indiquez une date de fin valide."},
    )

    def __init__(self, *args, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = today
        self.fields["starts_on"].widget.attrs["min"] = today.isoformat()
        self.fields["ends_on"].widget.attrs["min"] = today.isoformat()

    def clean_starts_on(self):
        starts_on = self.cleaned_data["starts_on"]
        if starts_on < self.today:
            raise forms.ValidationError("Choisissez une date de début à partir d’aujourd’hui.")
        return starts_on

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("starts_on")
        end = cleaned.get("ends_on")
        if start and end and end < start:
            self.add_error("ends_on", "La date de fin doit être égale ou postérieure à la date de début.")
        return cleaned


class ConfirmationForm(forms.Form):
    confirm = forms.BooleanField(
        label="Je confirme ce consentement",
        error_messages={"required": "Cochez la case pour confirmer votre consentement."},
    )


class EditProfessionalSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value:
            option["attrs"]["data-organization"] = value.instance.organization
        return option


class EditProfessionalField(forms.ModelChoiceField):
    def label_from_instance(self, professional):
        parts = [professional.name, professional.specialty, professional.organization]
        if professional.demo_code:
            parts.append("Démonstration")
        return " · ".join(part for part in parts if part)


class ConsentEditForm(CategoriesForm, PurposeForm, PeriodForm):
    professional = EditProfessionalField(
        label="Professionnel",
        queryset=ConsentProfessional.objects.none(),
        required=False,
        widget=EditProfessionalSelect,
        error_messages={"invalid_choice": "Choisissez un professionnel disponible dans l’annuaire."},
    )

    def __init__(self, *args, consent, categories, today, **kwargs):
        self.consent = consent
        initial = {
            "categories": categories,
            "purpose": consent.purpose,
            "purpose_details": consent.purpose_details,
            "starts_on": consent.starts_on,
            "ends_on": consent.ends_on,
        }
        super().__init__(*args, today=today, initial=initial, **kwargs)
        field = self.fields["professional"]
        field.queryset = ConsentProfessional.objects.filter(is_active=True).exclude(pk=consent.professional_id)
        field.empty_label = " · ".join(part for part in (consent.professional_name, consent.specialty) if part)
        starts_on = self.fields["starts_on"]
        starts_on.widget.attrs["min"] = min(today, consent.starts_on).isoformat()
        if consent.starts_on < today:
            starts_on.help_text = "Vous pouvez conserver la date initiale ou choisir une date à partir d’aujourd’hui."

        categories_field = self.fields["categories"]
        categories_field.widget = forms.CheckboxSelectMultiple(choices=categories_field.choices)

    def clean_starts_on(self):
        if self.cleaned_data["starts_on"] == self.consent.starts_on:
            return self.consent.starts_on
        return super().clean_starts_on()

    def clean_ends_on(self):
        ends_on = self.cleaned_data["ends_on"]
        if ends_on < self.today:
            raise forms.ValidationError("Choisissez une date de fin à partir d’aujourd’hui.")
        return ends_on


class ConsentRevokeForm(forms.Form):
    reason = forms.CharField(
        label="Motif (facultatif)",
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Expliquez la raison de la révocation…",
        }),
        error_messages={"max_length": "Le motif peut comporter jusqu’à 500 caractères."},
    )
