from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.utils import timezone

from patients.models import PatientProfile


class PatientSignupForm(forms.Form):
    nom = forms.CharField(max_length=150)
    prenom = forms.CharField(max_length=150)
    date_naissance = forms.DateField(
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    sexe = forms.ChoiceField(choices=PatientProfile.Sex.choices)
    email = forms.EmailField(max_length=254)
    telephone = forms.CharField(max_length=32, required=False)
    cin = forms.CharField(max_length=32)
    adresse = forms.CharField(max_length=255, required=False)
    password1 = forms.CharField(
        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput,
    )
    password2 = forms.CharField(
        label="Confirmation du mot de passe",
        strip=False,
        widget=forms.PasswordInput,
    )
    cgu = forms.BooleanField()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        user_model = get_user_model()
        if user_model.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte avec cette adresse email existe déjà.")
        if user_model.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError("Cette adresse email ne peut pas être utilisée.")
        return email

    def clean_date_naissance(self):
        birth_date = self.cleaned_data["date_naissance"]
        if birth_date > timezone.localdate():
            raise forms.ValidationError("La date de naissance ne peut pas être dans le futur.")
        return birth_date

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
                first_name=cleaned_data.get("prenom", ""),
                last_name=cleaned_data.get("nom", ""),
            )
            try:
                password_validation.validate_password(password, user=candidate)
            except ValidationError as error:
                self.add_error("password1", error)
        return cleaned_data
