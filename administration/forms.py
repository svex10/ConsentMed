from datetime import datetime

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from .models import Etablissement, Justificatif, EvenementSecurite

ROLE_CHOICES = [(r,r) for r in ['Patient','Professionnel','Établissement']]


class ConsoleAuthenticationForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.has_perm('administration.access_console'):
            raise forms.ValidationError('Ce compte n’a pas accès à l’administration.', code='no_console_access')


class CreationUtilisateurForm(UserCreationForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES, label='Rôle')
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ['username','first_name','last_name','email']

class ModificationUtilisateurForm(forms.ModelForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES, label='Rôle')
    class Meta:
        model = get_user_model()
        fields = ['first_name','last_name','email']

class EtablissementForm(forms.ModelForm):
    class Meta:
        model = Etablissement
        fields = ['nom','type','identifiant_legal','ville','adresse','responsable','email','telephone']

class JustificatifForm(forms.ModelForm):
    class Meta:
        model = Justificatif
        fields = ['nom','fichier']
        widgets = {'fichier': forms.ClearableFileInput(attrs={'accept': '.pdf,application/pdf'})}
    def clean_fichier(self):
        f = self.cleaned_data['fichier']
        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError('Le document doit faire moins de 5 Mo.')
        if not f.name.lower().endswith('.pdf') or f.read(5) != b'%PDF-':
            raise forms.ValidationError('Un fichier PDF est requis.')
        f.seek(0)
        return f

JOURNAL_DATE_FORMATS = ('%Y-%m-%d', '%d/%m/%Y')


class JournalDateInput(forms.DateInput):
    input_type = 'date'

    def format_value(self, value):
        # Les anciens liens des journaux peuvent encore contenir des dates JJ/MM/AAAA.
        if isinstance(value, str) and value:
            for date_format in JOURNAL_DATE_FORMATS:
                try:
                    return datetime.strptime(value.strip(), date_format).date().isoformat()
                except ValueError:
                    continue
        return super().format_value(value)


class FiltreJournalForm(forms.Form):
    q = forms.CharField(required=False, label='Recherche', max_length=150)
    gravite = forms.ChoiceField(required=False, choices=[('','Toutes les gravités')] + list(EvenementSecurite.Gravite.choices))
    type = forms.CharField(required=False, label='Type d’événement', max_length=60)
    debut = forms.DateField(
        required=False,
        label='Date de début',
        input_formats=JOURNAL_DATE_FORMATS,
        widget=JournalDateInput(format='%Y-%m-%d'),
    )
    fin = forms.DateField(
        required=False,
        label='Date de fin',
        input_formats=JOURNAL_DATE_FORMATS,
        widget=JournalDateInput(format='%Y-%m-%d'),
    )
    def clean(self):
        data = super().clean()
        if data.get('debut') and data.get('fin') and data['debut'] > data['fin']:
            raise forms.ValidationError('La date de début doit précéder la date de fin.')
        return data
