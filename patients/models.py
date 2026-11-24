import json
import secrets
import uuid
from datetime import UTC
from hashlib import sha256

from django.conf import settings
from django.db import models
from django.utils import timezone


def generate_patient_access_code():
    return f"CM-{secrets.token_hex(16).upper()}"


class PatientProfile(models.Model):
    class Sex(models.TextChoices):
        FEMALE = "F", "Femme"
        MALE = "M", "Homme"
        OTHER = "X", "Autre"

    BLOOD_GROUPS = [(group, group) for group in (
        "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-",
    )]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="patient_profile",
    )
    access_code = models.CharField(
        "Code patient privé", max_length=35, unique=True,
        default=generate_patient_access_code, editable=False,
    )
    birth_date = models.DateField("Date de naissance", null=True, blank=True)
    sex = models.CharField("Sexe", max_length=1, choices=Sex.choices, blank=True)
    cin = models.CharField("CIN", max_length=32, blank=True)
    phone = models.CharField("Téléphone", max_length=32, blank=True)
    blood_group = models.CharField(
        "Groupe sanguin", max_length=3, choices=BLOOD_GROUPS, blank=True,
    )
    address = models.CharField("Adresse", max_length=255, blank=True)
    photo = models.BinaryField(null=True, blank=True, editable=False)
    password_changed_at = models.DateTimeField(null=True, blank=True, editable=False)


class MedicalDocument(models.Model):
    class Category(models.TextChoices):
        LABORATORY = "analyses", "Analyses biologiques"
        PRESCRIPTION = "ordonnances", "Ordonnances"
        HISTORY = "antecedents", "Antécédents"
        IMAGING = "imagerie", "Imagerie"
        REPORT = "rapports", "Rapports diagnostiques"

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="medical_documents",
    )
    reference = models.CharField("Référence du dossier", max_length=64)
    title = models.CharField("Intitulé", max_length=200)
    category = models.CharField("Catégorie", max_length=16, choices=Category.choices)
    document_date = models.DateField("Date du document")
    source = models.CharField("Source", max_length=150, blank=True)
    organization = models.CharField("Établissement", max_length=150, blank=True)
    summary = models.TextField("Résumé", blank=True)

    class Meta:
        ordering = ("-document_date", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("patient", "reference"), name="patients_document_reference_unique",
            ),
        ]

    def __str__(self):
        return self.title


class MedicalResult(models.Model):
    document = models.ForeignKey(
        MedicalDocument, on_delete=models.CASCADE, related_name="results",
    )
    label = models.CharField("Analyse", max_length=120)
    value = models.CharField("Résultat", max_length=120)
    unit = models.CharField("Unité", max_length=40, blank=True)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(
                fields=("document", "label"), name="patients_unique_result_label",
            ),
        ]


class ConsentQuerySet(models.QuerySet):
    def with_effective_status(self, today):
        status = self.model.Status
        return self.annotate(
            effective_status=models.Case(
                models.When(
                    status=status.ACTIVE, ends_on__lt=today,
                    then=models.Value(status.EXPIRED),
                ),
                models.When(
                    status=status.ACTIVE, starts_on__gt=today,
                    then=models.Value(status.SCHEDULED),
                ),
                default=models.F("status"),
                output_field=models.CharField(),
            ),
        )


def name_initials(name):
    parts = name.split()
    if len(parts) < 2:
        return name.strip()[:1].upper()
    return (parts[0][0] + parts[-1][0]).upper()


class ConsentProfessional(models.Model):
    class VerificationStatus(models.TextChoices):
        PENDING = "PENDING", "En attente de vérification"
        APPROVED = "APPROVED", "Vérifié"
        REJECTED = "REJECTED", "Refusé"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="professional_profile",
    )
    name = models.CharField("Nom du professionnel", max_length=150)
    profession = models.CharField("Profession", max_length=100, blank=True)
    specialty = models.CharField("Spécialité", max_length=100, blank=True)
    organization = models.CharField("Établissement", max_length=150, blank=True)
    phone = models.CharField("Téléphone", max_length=32, blank=True)
    registration_number = models.CharField(
        "Numéro d’ordre professionnel", max_length=64, null=True, blank=True, unique=True,
    )
    verification_status = models.CharField(
        "Vérification", max_length=8, choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    photo = models.BinaryField("Photo de profil", null=True, blank=True, editable=False)
    is_active = models.BooleanField("Disponible dans l’annuaire", default=True)
    demo_code = models.CharField(max_length=24, null=True, blank=True, unique=True, editable=False)

    class Meta:
        ordering = ("name", "pk")
        verbose_name = "professionnel de l’annuaire"
        verbose_name_plural = "professionnels de l’annuaire"

    @property
    def initials(self):
        return name_initials(self.name)

    def __str__(self):
        return self.name


class Consent(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        ACTIVE = "ACTIVE", "Actif"
        EXPIRED = "EXPIRED", "Expiré"
        REVOKED = "REVOKED", "Révoqué"
        SCHEDULED = "SCHEDULED", "À venir"

    class Purpose(models.TextChoices):
        CARE = "soins", "Soins"
        FOLLOW_UP = "suivi", "Suivi"
        SECOND_OPINION = "second_avis", "Second avis"
        RESEARCH = "recherche", "Recherche"

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="consents",
    )
    blockchain_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    professional = models.ForeignKey(
        ConsentProfessional, on_delete=models.PROTECT, null=True, blank=True,
        related_name="consents",
    )
    professional_name = models.CharField("Professionnel", max_length=150)
    specialty = models.CharField("Spécialité", max_length=100, blank=True)
    organization = models.CharField("Établissement", max_length=150, blank=True)
    purpose = models.CharField("Finalité", max_length=16, choices=Purpose.choices)
    purpose_details = models.CharField("Précision complémentaire", max_length=500, blank=True)
    starts_on = models.DateField("Date de début")
    ends_on = models.DateField("Date de fin")
    # L’expiration et les périodes futures sont calculées à la lecture.
    status = models.CharField(
        "Statut", max_length=12, default=Status.DRAFT,
        choices=[(state.value, state.label) for state in (Status.DRAFT, Status.ACTIVE, Status.REVOKED)],
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    modified_at = models.DateTimeField(null=True, blank=True, editable=False)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.CharField("Motif de la révocation", max_length=500, blank=True, editable=False)
    revocation_hash = models.CharField(max_length=64, blank=True, editable=False)
    demo_number = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    creation_token = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    integrity_hash = models.CharField(max_length=64, blank=True, editable=False)

    objects = ConsentQuerySet.as_manager()

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")),
                name="patients_consent_valid_period",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=("DRAFT", "ACTIVE", "REVOKED")),
                name="patients_consent_stored_status",
            ),
            models.UniqueConstraint(
                fields=("patient", "demo_number"), name="patients_consent_unique_demo",
            ),
        ]

    @property
    def professional_initials(self):
        return name_initials(self.professional_name)

    @property
    def effective_status_label(self):
        return self.Status(self.effective_status).label

    @staticmethod
    def _fingerprint(payload):
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(encoded.encode("utf-8")).hexdigest()

    @staticmethod
    def _timestamp(value):
        if timezone.is_aware(value):
            value = value.astimezone(UTC)
        return value.isoformat()

    def calculate_integrity_hash(self, categories):
        payload = {
            "version": 1,
            "consent_id": str(self.pk),
            "patient_id": str(self.patient_id),
            "professional_id": str(self.professional_id),
            "professional_name": self.professional_name,
            "specialty": self.specialty,
            "organization": self.organization,
            "categories": sorted(categories),
            "purpose": self.purpose,
            "purpose_details": self.purpose_details,
            "starts_on": self.starts_on.isoformat(),
            "ends_on": self.ends_on.isoformat(),
            "confirmed_at": self._timestamp(self.created_at),
        }
        if self.modified_at is not None:
            payload["version"] = 2
            payload["modified_at"] = self._timestamp(self.modified_at)

        return self._fingerprint(payload)

    def calculate_revocation_hash(self, categories):
        return self._fingerprint({
            "version": 1,
            "event": "revocation",
            "consent_id": str(self.pk),
            "patient_id": str(self.patient_id),
            "consent_hash": self.integrity_hash or self.calculate_integrity_hash(categories),
            "revoked_at": self._timestamp(self.revoked_at),
            "reason": self.revocation_reason,
        })

    def __str__(self):
        return self.professional_name


class ConsentCategory(models.Model):
    consent = models.ForeignKey(Consent, on_delete=models.CASCADE, related_name="categories")
    category = models.CharField(
        "Catégorie", max_length=16, choices=MedicalDocument.Category.choices,
    )

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(
                fields=("consent", "category"), name="patients_consent_unique_category",
            ),
        ]


class BlockchainProofEvent(models.Model):
    class Action(models.TextChoices):
        CREATED = "CREATED", "Création"
        UPDATED = "UPDATED", "Modification"
        REVOKED = "REVOKED", "Révocation"

    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        CONFIRMED = "CONFIRMED", "Confirmée"

    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    consent = models.ForeignKey(
        Consent, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="blockchain_events",
    )
    consent_blockchain_id = models.UUIDField(db_index=True)
    action = models.CharField(max_length=8, choices=Action.choices)
    digest = models.CharField(max_length=64)
    occurred_at = models.DateTimeField()
    status = models.CharField(
        max_length=9, choices=Status.choices, default=Status.PENDING,
    )
    transaction_id = models.CharField(max_length=128, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ("created_at", "pk")
        indexes = [
            models.Index(
                fields=("consent_blockchain_id", "status", "created_at"),
                name="patients_chain_pending_idx",
            ),
        ]


class AccessRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        APPROVED = "APPROVED", "Approuvée"
        REFUSED = "REFUSED", "Refusée"

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="medical_access_requests",
        verbose_name="patient",
    )
    professional = models.ForeignKey(
        ConsentProfessional, on_delete=models.PROTECT, related_name="access_requests",
        verbose_name="professionnel",
    )
    purpose = models.CharField("Finalité", max_length=16, choices=Consent.Purpose.choices)
    status = models.CharField("Statut", max_length=8, choices=Status.choices, default=Status.PENDING, editable=False)
    created_at = models.DateTimeField("Date de la demande", default=timezone.now, editable=False)
    responded_at = models.DateTimeField("Date de la réponse", null=True, blank=True, editable=False)
    consent = models.OneToOneField(
        Consent, on_delete=models.RESTRICT, null=True, blank=True, editable=False,
        related_name="source_access_request",
    )
    demo_number = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "demande d’accès"
        verbose_name_plural = "demandes d’accès"
        indexes = [models.Index(fields=("patient", "status"), name="patients_request_status_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=("patient", "demo_number"), name="patients_request_unique_demo",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="PENDING", responded_at__isnull=True, consent__isnull=True)
                    | models.Q(status="REFUSED", responded_at__isnull=False, consent__isnull=True)
                    | models.Q(status="APPROVED", responded_at__isnull=False, consent__isnull=False)
                ),
                name="patients_request_response_valid",
            ),
        ]

    def __str__(self):
        return f"Demande d’accès #{self.pk}"


class AccessRequestCategory(models.Model):
    request = models.ForeignKey(AccessRequest, on_delete=models.CASCADE, related_name="categories")
    category = models.CharField("Catégorie", max_length=16, choices=MedicalDocument.Category.choices)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(
                fields=("request", "category"), name="patients_request_unique_category",
            ),
        ]


class AccessLog(models.Model):
    class Result(models.TextChoices):
        ALLOWED = "ALLOWED", "Autorisé"
        DENIED = "DENIED", "Refusé"

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="medical_access_logs",
    )
    professional = models.ForeignKey(
        ConsentProfessional, on_delete=models.PROTECT, related_name="access_logs",
    )
    professional_name = models.CharField("Professionnel au moment de l’accès", max_length=150)
    data_label = models.CharField("Donnée concernée", max_length=200)
    consent = models.ForeignKey(
        Consent, on_delete=models.SET_NULL, null=True, blank=True, related_name="access_logs",
    )
    result = models.CharField("Résultat", max_length=7, choices=Result.choices)
    refusal_reason = models.CharField("Motif du refus", max_length=150, blank=True)
    accessed_at = models.DateTimeField("Date de l’accès", default=timezone.now, editable=False)
    demo_number = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ("-accessed_at", "-pk")
        verbose_name = "événement d’accès"
        verbose_name_plural = "événements d’accès"
        indexes = [
            models.Index(fields=("patient", "-accessed_at", "-id"), name="patients_access_patient_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("patient", "demo_number"), name="patients_access_unique_demo",
            ),
            models.CheckConstraint(
                condition=models.Q(result="DENIED") | models.Q(result="ALLOWED", refusal_reason=""),
                name="patients_access_result_valid",
            ),
        ]

    @property
    def consent_reference(self):
        if self.consent_id and self.consent.patient_id == self.patient_id:
            return f"#C-{self.consent_id:04d}"
        return ""
