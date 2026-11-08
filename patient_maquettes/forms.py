from django import forms
from django.utils import timezone

from .models import ProfilPatient


class ProfilPatientForm(forms.ModelForm):
    nom = forms.CharField(
        max_length=150,
        required=False,
        label="Nom",
    )

    prenom = forms.CharField(
        max_length=150,
        required=False,
        label="Prénom",
    )

    email = forms.EmailField(
        max_length=254,
        label="Email",
    )

    date_naissance = forms.DateField(
        required=False,
        input_formats=["%d/%m/%Y", "%Y-%m-%d"],
        widget=forms.TextInput(
            attrs={"placeholder": "JJ/MM/AAAA"},
        ),
        label="Date de naissance",
    )

    class Meta:
        model = ProfilPatient
        fields = [
            "nom",
            "prenom",
            "date_naissance",
            "sexe",
            "cin",
            "telephone",
            "email",
            "groupe_sanguin",
            "adresse",
        ]

    def __init__(self, *args, utilisateur, **kwargs):
        super().__init__(*args, **kwargs)

        self.initial.update({
            "nom": utilisateur.last_name,
            "prenom": utilisateur.first_name,
            "email": utilisateur.email,
        })

    def clean_date_naissance(self):
        date_naissance = self.cleaned_data.get("date_naissance")

        if date_naissance and date_naissance > timezone.localdate():
            raise forms.ValidationError(
                "La date de naissance ne peut pas être dans le futur."
            )

        return date_naissance