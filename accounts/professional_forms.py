from django import forms
from django.contrib.auth import get_user_model

from patients.forms import process_profile_photo
from patients.models import AccessLog, AccessRequest, Consent, MedicalDocument


class ProfessionalProfileForm(forms.Form):
    first_name = forms.CharField(label="Prénom", max_length=150)
    last_name = forms.CharField(label="Nom", max_length=150)
    email = forms.EmailField(label="Email", max_length=254)
    profession = forms.CharField(label="Profession", max_length=100)
    specialty = forms.CharField(label="Spécialité", max_length=100, required=False)
    organization = forms.CharField(label="Établissement", max_length=150, required=False)
    phone = forms.CharField(label="Téléphone", max_length=32, required=False)
    photo_upload = forms.FileField(
        label="Photo de profil",
        required=False,
        help_text="JPG, PNG ou WebP. 5 Mo maximum.",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def __init__(self, *args, user, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.profile = profile
        self.initial.update(
            first_name=user.first_name,
            last_name=user.last_name,
            email=user.email,
            profession=profile.profession,
            specialty=profile.specialty,
            organization=profile.organization,
            phone=profile.phone,
        )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        user_model = get_user_model()
        if user_model.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Cette adresse email est déjà utilisée.")
        if user_model.objects.filter(username__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Cette adresse email ne peut pas être utilisée.")
        return email

    def clean_photo_upload(self):
        return process_profile_photo(self.cleaned_data["photo_upload"])

    def clean(self):
        cleaned_data = super().clean()
        full_name = " ".join(filter(None, (
            cleaned_data.get("first_name", "").strip(),
            cleaned_data.get("last_name", "").strip(),
        )))
        if full_name and len(full_name) > 150:
            raise forms.ValidationError("Le nom complet ne peut pas dépasser 150 caractères.")
        return cleaned_data


class ProfessionalAccessRequestForm(forms.Form):
    patient_code = forms.CharField(
        label="Code patient privé", max_length=35,
        help_text="Demandez ce code directement au patient.",
    )
    categories = forms.MultipleChoiceField(
        label="Catégories demandées",
        choices=MedicalDocument.Category.choices,
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Sélectionnez au moins une catégorie."},
    )
    purpose = forms.ChoiceField(
        label="Finalité", choices=Consent.Purpose.choices,
    )

    def clean_patient_code(self):
        return self.cleaned_data["patient_code"].strip().upper()


class ProfessionalHistoryFilters(forms.Form):
    start_date = forms.DateField(
        label="Du", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="Au", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    result = forms.ChoiceField(
        label="Résultat", required=False,
        choices=[("", "Tous les résultats"), *AccessLog.Result.choices],
    )

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and start_date > end_date:
            self.add_error("end_date", "La date de fin doit suivre ou égaler la date de début.")
        return cleaned_data
