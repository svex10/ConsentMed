import ipaddress
import logging

from django.db import DatabaseError, connection, transaction
from .models import EvenementSecurite


logger = logging.getLogger(__name__)

def audit(request, kind, detail, severity='info', actor=None):
    user = actor or getattr(request, 'user', None)
    authenticated = user is not None and user.is_authenticated
    address = request.META.get('REMOTE_ADDR') if request is not None else None
    try:
        address = str(ipaddress.ip_address(address))
    except (ValueError, TypeError):
        address = None
    return EvenementSecurite.objects.create(
        acteur=user if authenticated else None,
        acteur_nom=user.get_username() if authenticated else 'Anonyme',
        type=kind, detail=detail[:1000], gravite=severity, adresse_ip=address)


def audit_access(request, kind, detail, severity='info', actor=None):
    try:
        with transaction.atomic():
            audit(request, kind, detail, severity, actor)
    except DatabaseError:
        logger.exception('Événement d’authentification ou d’accès non journalisé.')


def service_states():
    from time import perf_counter
    start = perf_counter()
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        state = 'Opérationnel'
        elapsed = f'{(perf_counter()-start)*1000:.1f} ms'
    except Exception:
        state, elapsed = 'Indisponible', '—'
    db = 'PostgreSQL' if connection.vendor == 'postgresql' else 'SQLite · développement'
    return [(db, state, elapsed), ('Blockchain', 'À connecter', '—'), ('Serveur FHIR', 'À connecter', '—')]
