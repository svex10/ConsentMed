from functools import wraps
from django.apps import apps
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from .services import audit_access

ROLES = ['Patient', 'Professionnel', 'Établissement', 'Administrateur']
BUSINESS = [
    ('read_medical_record', 'Consulter un dossier médical', ['Patient','Professionnel']),
    ('create_consent', 'Créer un consentement', ['Patient']),
    ('revoke_consent', 'Révoquer un consentement', ['Patient']),
    ('request_access', 'Demander un accès', ['Professionnel']),
    ('exchange_fhir', 'Exporter / échanger en FHIR', ['Patient','Établissement']),
    ('manage_care_teams', 'Gérer les professionnels et services', ['Établissement']),
]
ADMIN_PERMS = ['access_console','manage_users','manage_roles','validate_organizations','view_security_logs']

def console_required(permission='access_console'):
    def decorator(view):
        @never_cache
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse('administration:connexion'))
            permissions = ('administration.access_console', f'administration.{permission}')
            try:
                if not request.user.is_active or not request.user.has_perms(permissions):
                    raise PermissionDenied
                return view(request, *args, **kwargs)
            except PermissionDenied:
                audit_access(request, 'Accès refusé', 'Accès refusé à la console administrative.', 'warning')
                return render(request, 'administration/403.html', status=403)
        return wrapper
    return decorator


def has_patient_data(user):
    if not apps.is_installed('patients'):
        return False

    from patients.models import AccessLog, AccessRequest, Consent, MedicalDocument, PatientProfile

    return PatientProfile.objects.filter(user=user).exists() or any(
        model.objects.filter(patient=user).exists()
        for model in (Consent, MedicalDocument, AccessRequest, AccessLog)
    )


def protected(user):
    return user.is_superuser or user.is_staff or user.groups.filter(name='Administrateur').exists() or user.has_perm('administration.access_console')

def role_of(user):
    if user.is_superuser or user.is_staff:
        return 'Administrateur'
    return ', '.join(g.name for g in user.groups.all() if g.name in ROLES) or 'Non attribué'
