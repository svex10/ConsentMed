import uuid
from django.conf import settings
from django.db import models
from django.core.files.storage import FileSystemStorage


class PrivateDocumentStorage(FileSystemStorage):
    def url(self, name):
        raise ValueError('Les justificatifs sont téléchargeables depuis la console.')


def private_storage():
    return PrivateDocumentStorage(location=settings.PRIVATE_DOCUMENT_ROOT)

def document_path(instance, filename):
    return f'etablissements/{uuid.uuid4().hex}.pdf'

class Etablissement(models.Model):
    class Statut(models.TextChoices):
        EN_ATTENTE = 'pending', 'En attente'
        VALIDE = 'approved', 'Validé'
        REFUSE = 'rejected', 'Refusé'
        SUSPENDU = 'suspended', 'Suspendu'
    nom = models.CharField(max_length=160)
    type = models.CharField(max_length=40, choices=[('Clinique','Clinique'),('Hôpital','Hôpital'),
        ('Laboratoire','Laboratoire'),('Centre d’imagerie','Centre d’imagerie'),('Cabinet','Cabinet')])
    identifiant_legal = models.CharField(max_length=60, unique=True)
    ville = models.CharField(max_length=100)
    adresse = models.CharField(max_length=240, blank=True)
    responsable = models.CharField(max_length=120)
    email = models.EmailField(blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE)
    motif = models.CharField(max_length=500, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['nom']
    def __str__(self):
        return self.nom

class Justificatif(models.Model):
    etablissement = models.ForeignKey(Etablissement, on_delete=models.CASCADE, related_name='justificatifs')
    nom = models.CharField(max_length=150)
    fichier = models.FileField(upload_to=document_path, storage=private_storage)
    ajoute_le = models.DateTimeField(auto_now_add=True)

class EvenementSecurite(models.Model):
    class Gravite(models.TextChoices):
        INFO = 'info', 'Info'
        AVERTISSEMENT = 'warning', 'Avertissement'
        CRITIQUE = 'critical', 'Critique'
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)
    acteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    acteur_nom = models.CharField(max_length=150, default='Système')
    gravite = models.CharField(max_length=12, choices=Gravite.choices, default=Gravite.INFO)
    type = models.CharField(max_length=60, db_index=True)
    detail = models.CharField(max_length=1000)
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    class Meta:
        ordering = ['-cree_le', '-pk']
    def __str__(self):
        return f'{self.type} — {self.acteur_nom}'

class Habilitation(models.Model):
    """Support des permissions : aucune donnée clinique stockée ici."""
    class Meta:
        default_permissions = ()
        permissions = [
            ('access_console', 'Accéder à la console'),
            ('manage_users', 'Gérer les utilisateurs'),
            ('manage_roles', 'Gérer les rôles'),
            ('validate_organizations', 'Valider les établissements'),
            ('view_security_logs', 'Voir les journaux de sécurité'),
            ('read_medical_record', 'Consulter un dossier médical'),
            ('create_consent', 'Créer un consentement'),
            ('revoke_consent', 'Révoquer un consentement'),
            ('request_access', 'Demander un accès'),
            ('exchange_fhir', 'Exporter / échanger en FHIR'),
            ('manage_care_teams', 'Gérer les professionnels et services'),
        ]
