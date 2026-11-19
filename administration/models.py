import uuid
from django.conf import settings
from django.db import models
from django.core.files.storage import FileSystemStorage
from django.utils import timezone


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
    fonction_responsable = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    logo = models.BinaryField("Logo de l’établissement", null=True, blank=True, editable=False)
    compte_responsable = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='etablissement_responsable',
    )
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


class ServiceEtablissement(models.Model):
    etablissement = models.ForeignKey(
        Etablissement, on_delete=models.CASCADE, related_name='services',
    )
    nom = models.CharField(max_length=100)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('nom', 'pk')
        constraints = [
            models.UniqueConstraint(
                fields=('etablissement', 'nom'),
                name='administration_service_name_unique',
            ),
        ]

    def __str__(self):
        return f'{self.nom} — {self.etablissement.nom}'


class ProfessionnelEtablissement(models.Model):
    class Statut(models.TextChoices):
        INVITE = 'invited', 'Invitation envoyée'
        ACTIF = 'active', 'Actif'
        SUSPENDU = 'suspended', 'Suspendu'
        RETIRE = 'revoked', 'Retiré'

    etablissement = models.ForeignKey(
        Etablissement, on_delete=models.CASCADE, related_name='equipe',
    )
    professionnel = models.ForeignKey(
        'patients.ConsentProfessional', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='etablissements',
    )
    service = models.ForeignKey(
        ServiceEtablissement, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='professionnels',
    )
    nom = models.CharField(max_length=150)
    email = models.EmailField()
    specialite = models.CharField(max_length=100)
    statut = models.CharField(
        max_length=12, choices=Statut.choices, default=Statut.INVITE,
    )
    invitation_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    invitation_expire_le = models.DateTimeField(null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    accepte_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('nom', 'pk')
        constraints = [
            models.UniqueConstraint(
                fields=('etablissement', 'email'),
                name='administration_team_email_unique',
            ),
            models.UniqueConstraint(
                fields=('etablissement', 'professionnel'),
                condition=models.Q(professionnel__isnull=False),
                name='administration_team_professional_unique',
            ),
        ]

    @property
    def est_actif(self):
        return bool(
            self.statut == self.Statut.ACTIF
            and self.professionnel_id
            and self.professionnel.is_active
            and self.professionnel.verification_status
            == self.professionnel.VerificationStatus.APPROVED
            and self.professionnel.user_id
            and self.professionnel.user.is_active
        )

    @property
    def statut_affiche(self):
        if self.statut == self.Statut.INVITE:
            return self.Statut.INVITE.label
        if self.statut == self.Statut.SUSPENDU:
            return self.Statut.SUSPENDU.label
        if self.statut == self.Statut.RETIRE:
            return self.Statut.RETIRE.label
        if self.est_actif:
            return 'Actif'
        return 'En attente de vérification'

    def __str__(self):
        return f'{self.nom} — {self.etablissement.nom}'


class EchangeEtablissement(models.Model):
    expediteur = models.ForeignKey(
        Etablissement, on_delete=models.PROTECT, related_name='echanges_envoyes',
    )
    destinataire = models.ForeignKey(
        Etablissement, on_delete=models.PROTECT, related_name='echanges_recus',
    )
    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='echanges_etablissement',
    )
    professionnel = models.ForeignKey(
        'patients.ConsentProfessional', on_delete=models.PROTECT,
        related_name='echanges_etablissement',
    )
    consentement = models.ForeignKey(
        'patients.Consent', on_delete=models.PROTECT, related_name='echanges_etablissement',
    )
    empreinte_consentement = models.CharField(max_length=64, default='', editable=False)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='echanges_etablissement_crees',
    )
    ressources = models.JSONField(default=list)
    contenu_fhir = models.TextField()
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ('-cree_le', '-pk')
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(expediteur=models.F('destinataire')),
                name='administration_exchange_distinct_orgs',
            ),
        ]

    def __str__(self):
        return f'Échange #{self.pk} — {self.expediteur} vers {self.destinataire}'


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


class EvenementTechnique(models.Model):
    cree_le = models.DateTimeField(default=timezone.now, db_index=True)
    endpoint = models.CharField(max_length=150, db_index=True)
    methode = models.CharField(max_length=10)
    code_http = models.PositiveSmallIntegerField()
    duree_ms = models.PositiveIntegerField()

    class Meta:
        ordering = ('-cree_le', '-pk')
        indexes = [
            models.Index(
                fields=('cree_le', 'code_http'),
                name='administration_technical_idx',
            ),
        ]

    def __str__(self):
        return f'{self.methode} {self.endpoint} — {self.code_http}'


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
