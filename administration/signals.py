from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from .services import audit_access

@receiver(user_logged_in)
def login_success(sender, request, user, **kwargs):
    audit_access(request, 'Connexion', 'Authentification réussie.', actor=user)

@receiver(user_logged_out)
def logout_success(sender, request, user, **kwargs):
    if user is not None:
        audit_access(request, 'Déconnexion', 'Fin de session.', actor=user)

@receiver(user_login_failed)
def login_failure(sender, credentials, request, **kwargs):
    # Ne jamais conserver credentials : ils peuvent contenir le mot de passe.
    audit_access(request, 'Échec de connexion', 'Tentative de connexion refusée.', 'warning')
