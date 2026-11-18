from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.utils import timezone

from patients.forms import process_profile_photo
from administration.models import Etablissement
from patients.models import ConsentProfessional, PatientProfile


class EstablishmentProfileForm(forms.ModelForm):
    logo_upload = forms.FileField(
        label="Logo de l’établissement",
        required=False,
        help_text="JPG, PNG ou WebP. 5 Mo maximum.",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    class Meta:
        model = Etablissement
        fields = (
            "adresse", "email", "telephone", "responsable", "fonction_responsable",
        )

    def clean_logo_upload(self):
        return process_profile_photo(self.cleaned_data["logo_upload"])


class BaseSignupForm(forms.Form):
    email = forms.EmailField(max_length=254)
    password1 = forms.CharField(strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(strip=False, widget=forms.PasswordInput)
    cgu = forms.BooleanField()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        user_model = get_user_model()
        if user_model.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte avec cette adresse email existe déjà.")
        if user_model.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError("Cette adresse email ne peut pas être utilisée.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password1")
        confirmation = cleaned_data.get("password2")
        if password and confirmation and password != confirmation:
            self.add_error("password2", "Les deux mots de passe ne correspondent pas.")
        elif password:
            user_model = get_user_model()
            candidate = user_model(
                username=cleaned_data.get("email", ""),
                email=cleaned_data.get("email", ""),
                first_name=cleaned_data.get("prenom", cleaned_data.get("responsable_prenom", "")),
                last_name=cleaned_data.get("nom", cleaned_data.get("responsable_nom", "")),
            )
            try:
                password_validation.validate_password(password, user=candidate)
            except ValidationError as error:
                self.add_error("password1", error)
        return cleaned_data


class PatientSignupForm(BaseSignupForm):
    nom = forms.CharField(max_length=150)
    prenom = forms.CharField(max_length=150)
    date_naissance = forms.DateField(input_formats=["%Y-%m-%d"])
    sexe = forms.ChoiceField(choices=PatientProfile.Sex.choices)
    telephone = forms.CharField(max_length=32, required=False)
    cin = forms.CharField(max_length=32)
    adresse = forms.CharField(max_length=255, required=False)

    def clean_date_naissance(self):
        birth_date = self.cleaned_data["date_naissance"]
        if birth_date > timezone.localdate():
            raise forms.ValidationError("La date de naissance ne peut pas être dans le futur.")
        return birth_date


class ProfessionalSignupForm(BaseSignupForm):
    nom = forms.CharField(max_length=150)
    prenom = forms.CharField(max_length=150)
    telephone = forms.CharField(max_length=32, required=False)
    profession = forms.CharField(max_length=100)
    specialite = forms.CharField(max_length=100)
    numero_ordre = forms.CharField(max_length=64)
    etablissement = forms.CharField(max_length=150, required=False)

    def clean_numero_ordre(self):
        number = self.cleaned_data["numero_ordre"].strip()
        if ConsentProfessional.objects.filter(registration_number__iexact=number).exists():
            raise forms.ValidationError("Ce numéro d’ordre professionnel est déjà enregistré.")
        return number

    def clean(self):
        cleaned_data = super().clean()
        name = " ".join(filter(None, (cleaned_data.get("prenom"), cleaned_data.get("nom"))))
        if name and len(name) > 150:
            raise forms.ValidationError("Le nom complet ne peut pas dépasser 150 caractères.")
        return cleaned_data


class EstablishmentSignupForm(BaseSignupForm):
    responsable_nom = forms.CharField(max_length=150)
    responsable_prenom = forms.CharField(max_length=150)
    nom_etablissement = forms.CharField(max_length=160)
    type_etablissement = forms.ChoiceField(
        choices=Etablissement._meta.get_field("type").choices,
    )
    numero_autorisation = forms.CharField(max_length=60)
    ville = forms.CharField(max_length=100)
    adresse = forms.CharField(max_length=240)
    telephone = forms.CharField(max_length=30)
    responsable_fonction = forms.CharField(max_length=120)

    def clean_numero_autorisation(self):
        number = self.cleaned_data["numero_autorisation"].strip()
        if Etablissement.objects.filter(identifiant_legal__iexact=number).exists():
            raise forms.ValidationError("Cet identifiant légal est déjà enregistré.")
        return number

    def clean(self):
        cleaned_data = super().clean()
        responsible = " ".join(filter(None, (
            cleaned_data.get("responsable_prenom"),
            cleaned_data.get("responsable_nom"),
        )))
        if responsible and len(responsible) > 120:
            raise forms.ValidationError("Le nom complet du responsable ne peut pas dépasser 120 caractères.")
        return cleaned_data
