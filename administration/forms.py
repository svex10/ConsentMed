from datetime import datetime

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.validators import RegexValidator
from django.utils import timezone
from .models import (
    Etablissement,
    EvenementSecurite,
    Justificatif,
    ProfessionnelEtablissement,
    ServiceEtablissement,
)
from patients.models import Consent, ConsentProfessional, PatientProfile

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


class ProfessionnelAdminForm(forms.ModelForm):
    class Meta:
        model = ConsentProfessional
        fields = (
            'name', 'profession', 'specialty', 'organization', 'phone',
            'registration_number',
        )


class EtablissementForm(forms.ModelForm):
    class Meta:
        model = Etablissement
        fields = [
            'nom','type','identifiant_legal','ville','adresse','responsable',
            'fonction_responsable','email','telephone',
        ]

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


class ServiceEtablissementForm(forms.ModelForm):
    class Meta:
        model = ServiceEtablissement
        fields = ('nom',)
        labels = {'nom': 'Nom du service'}
        widgets = {'nom': forms.TextInput(attrs={'maxlength': 100})}

    def clean_nom(self):
        return self.cleaned_data['nom'].strip()


class InvitationProfessionnelForm(forms.Form):
    nom = forms.CharField(max_length=150, label='Nom complet')
    email = forms.EmailField(max_length=254)
    specialite = forms.CharField(max_length=100, label='Spécialité')
    service = forms.ModelChoiceField(
        queryset=None, label='Service', empty_label='Choisir un service',
    )

    def __init__(self, *args, etablissement, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['service'].queryset = ServiceEtablissement.objects.filter(
            etablissement=etablissement,
        )

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()

    def clean_nom(self):
        value = self.cleaned_data['nom'].strip()
        if not value:
            raise forms.ValidationError('Ce champ est obligatoire.')
        return value

    def clean_specialite(self):
        value = self.cleaned_data['specialite'].strip()
        if not value:
            raise forms.ValidationError('Ce champ est obligatoire.')
        return value


class ChoixConsentementField(forms.ModelChoiceField):
    def label_from_instance(self, consentement):
        return (
            f'Consentement #{consentement.pk} · '
            f'{consentement.get_purpose_display()} · '
            f'valable jusqu’au {consentement.ends_on:%d/%m/%Y}'
        )


class ChoixProfessionnelEtablissementField(forms.ModelChoiceField):
    def label_from_instance(self, membre):
        return f'{membre.nom} · {membre.specialite}'


class EchangeEtablissementForm(forms.Form):
    patient_code = forms.CharField(
        max_length=35,
        label='Code privé du patient',
        validators=[RegexValidator(
            regex=r'^CM-[A-F0-9]{32}$',
            message='Saisissez le code patient au format CM- suivi de 32 caractères.',
        )],
    )
    professionnel = ChoixProfessionnelEtablissementField(
        queryset=None, label='Professionnel autorisé',
    )
    consentement = ChoixConsentementField(
        queryset=None, label='Consentement actif', required=False,
    )
    destinataire = forms.ModelChoiceField(queryset=None, label='Établissement destinataire')
    ressources = forms.MultipleChoiceField(
        choices=(
            ('Patient', 'Patient'),
            ('Consent', 'Consentement'),
            ('Observation', 'Résultats et observations'),
            ('DiagnosticReport', 'Rapports diagnostiques'),
        ),
        widget=forms.CheckboxSelectMultiple,
        label='Ressources FHIR à partager',
    )

    def __init__(self, *args, etablissement, **kwargs):
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        memberships = ProfessionnelEtablissement.objects.filter(
            etablissement=etablissement,
            statut=ProfessionnelEtablissement.Statut.ACTIF,
            professionnel__is_active=True,
            professionnel__verification_status=ConsentProfessional.VerificationStatus.APPROVED,
            professionnel__user__is_active=True,
        ).select_related('professionnel', 'professionnel__user', 'service')
        self.fields['professionnel'].queryset = memberships
        self.fields['destinataire'].queryset = Etablissement.objects.filter(
            statut=Etablissement.Statut.VALIDE,
        ).exclude(pk=etablissement.pk)
        self.fields['consentement'].queryset = Consent.objects.none()

        if self.is_bound:
            code = self.data.get(self.add_prefix('patient_code'), '').strip().upper()
            membership_id = self.data.get(self.add_prefix('professionnel'), '')
            patient = PatientProfile.objects.filter(access_code=code).values_list('user_id', flat=True).first()
            membership = memberships.filter(pk=membership_id).first()
            if patient and membership:
                self.fields['consentement'].queryset = (
                    Consent.objects.filter(
                        patient_id=patient,
                        professional=membership.professionnel,
                        status=Consent.Status.ACTIVE,
                        starts_on__lte=today,
                        ends_on__gte=today,
                    )
                    .with_effective_status(today)
                    .filter(effective_status=Consent.Status.ACTIVE)
                    .distinct()
                )

    def clean_patient_code(self):
        code = self.cleaned_data['patient_code'].strip().upper()

        self.patient_profile = (
            PatientProfile.objects.select_related('user')
            .filter(access_code=code).first()
        )
        if self.patient_profile is None:
            raise forms.ValidationError('Aucun patient ne correspond à ce code.')
        return code

    def clean(self):
        cleaned_data = super().clean()
        consent = cleaned_data.get('consentement')
        resources = cleaned_data.get('ressources', [])
        if consent and hasattr(self, 'patient_profile'):
            if consent.patient_id != self.patient_profile.user_id:
                self.add_error('consentement', 'Ce consentement ne correspond pas au patient.')
            elif 'DiagnosticReport' in resources and not consent.categories.filter(
                category='rapports',
            ).exists():
                self.add_error(
                    'ressources',
                    'Le consentement ne couvre pas les rapports diagnostiques.',
                )
        return cleaned_data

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
