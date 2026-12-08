import ipaddress
import logging
import os
from pathlib import Path
from hashlib import sha256

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from patients.blockchain import fabric_gateway_state
from patients.fhir_server import fhir_server_state

from .models import EvenementSecurite, ProfessionnelEtablissement


logger = logging.getLogger(__name__)


def assign_user_role(user, role):
    from .policy import BUSINESS, ROLES

    if role not in ROLES[:3]:
        raise ValueError("Seuls les rôles d’inscription patient, professionnel et établissement sont acceptés.")

    group, created = Group.objects.get_or_create(name=role)
    if created:
        codes = [code for code, _, allowed_roles in BUSINESS if role in allowed_roles]
        permissions = list(Permission.objects.filter(
            content_type__app_label="administration",
            content_type__model="habilitation",
            codename__in=codes,
        ))
        if len(permissions) != len(codes):
            raise RuntimeError("Les permissions d’administration ne sont pas initialisées. Exécutez les migrations.")
        group.permissions.add(*permissions)

    user.groups.remove(*Group.objects.filter(name__in=ROLES[:3]))
    user.groups.add(group)


def invitation_digest(token):
    return sha256(token.encode('utf-8')).hexdigest()


def valid_professional_invitation(token, *, lock=False):
    if not token or len(token) > 100:
        return None
    invitations = ProfessionnelEtablissement.objects.filter(
        invitation_hash=invitation_digest(token),
        statut=ProfessionnelEtablissement.Statut.INVITE,
        invitation_expire_le__gt=timezone.now(),
    )
    if lock:
        invitations = invitations.select_for_update(of=('self',))
    return invitations.select_related('etablissement', 'service').first()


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
    except DatabaseError:
        logger.exception('Sonde de base de données indisponible.')
        state, elapsed = 'Indisponible', '—'
    db = 'PostgreSQL' if connection.vendor == 'postgresql' else 'SQLite · développement'

    start = perf_counter()
    storage_path = Path(settings.PRIVATE_DOCUMENT_ROOT)
    try:
        if storage_path.exists():
            storage_ready = storage_path.is_dir() and os.access(storage_path, os.W_OK)
            storage_state = 'Opérationnel' if storage_ready else 'Indisponible'
        else:
            parent = storage_path.parent
            storage_ready = parent.is_dir() and os.access(parent, os.W_OK)
            storage_state = 'Prêt à initialiser' if storage_ready else 'Indisponible'
    except OSError:
        logger.exception('Sonde du stockage privé indisponible.')
        storage_state = 'Indisponible'
    storage_elapsed = f'{(perf_counter()-start)*1000:.1f} ms'

    blockchain_state, blockchain_elapsed = fabric_gateway_state()
    fhir_state, fhir_elapsed = fhir_server_state()

    return [
        (db, state, elapsed),
        ('Stockage privé', storage_state, storage_elapsed),
        ('Hyperledger Fabric', blockchain_state, blockchain_elapsed),
        ('Serveur HAPI FHIR', fhir_state, fhir_elapsed),
    ]
