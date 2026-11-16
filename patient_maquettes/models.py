import hashlib
import json
from datetime import date

from django.conf import settings
from django.db import models
from django.utils import timezone

CATEGORIES = [
    ("analyses", "Analyses biologiques"),
    ("ordonnances", "Ordonnances"),
    ("antecedents", "Antécédents"),
    ("imagerie", "Imagerie"),
    ("rapports", "Rapports diagnostiques"),
]
FINALITES = [("soins", "Soins"), ("suivi", "Suivi"),
             ("second_avis", "Second avis"), ("recherche", "Recherche")]


class Professionnel(models.Model):
    nom_complet = models.CharField(max_length=120)
    specialite = models.CharField(max_length=80)
    etablissement = models.CharField(max_length=120)
    ville = models.CharField(max_length=80, blank=True)

    def __str__(self):
        return f"{self.nom_complet} · {self.specialite}"


class Consentement(models.Model):
    class Statut(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        ACTIVE = "ACTIVE", "Actif"
        EXPIRED = "EXPIRED", "Expiré"
        REVOKED = "REVOKED", "Révoqué"

    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="consentements")
    professionnel = models.ForeignKey(Professionnel, on_delete=models.PROTECT)
    categories = models.JSONField(default=list)          # liste de clés de CATEGORIES
    finalite = models.CharField(max_length=20, choices=FINALITES)
    precision = models.TextField(blank=True)
    date_debut = models.DateField()
    date_fin = models.DateField()
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.DRAFT)
    empreinte_sha256 = models.CharField(max_length=64, blank=True)
    transaction_hash = models.CharField(max_length=80, blank=True)   # simulé
    enregistre_le = models.DateTimeField(null=True, blank=True)
    motif_revocation = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return f"#C-{self.pk:04d} · {self.professionnel.nom_complet}"

    @property
    def reference(self):
        return f"#C-{self.pk:04d}"

    @property
    def jours_restants(self):
        return max((self.date_fin - date.today()).days, 0)

    def calculer_empreinte(self):
        donnees = {
            "patient": self.patient_id, "professionnel": self.professionnel_id,
            "categories": sorted(self.categories), "finalite": self.finalite,
            "debut": self.date_debut.isoformat(), "fin": self.date_fin.isoformat(),
        }
        return hashlib.sha256(json.dumps(donnees, sort_keys=True).encode()).hexdigest()

    def enregistrer_preuve(self):
        """Simule l'enregistrement Blockchain : vraie empreinte, transaction fictive."""
        self.empreinte_sha256 = self.calculer_empreinte()
        self.enregistre_le = timezone.now()
        self.transaction_hash = "0x" + hashlib.sha256(
            (self.empreinte_sha256 + self.enregistre_le.isoformat()).encode()).hexdigest()
        self.save()


class DemandeAcces(models.Model):
    class Statut(models.TextChoices):
        PENDING = "PENDING", "En attente"
        APPROVED = "APPROVED", "Approuvée"
        REFUSED = "REFUSED", "Refusée"

    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="demandes_acces")
    professionnel = models.ForeignKey(Professionnel, on_delete=models.PROTECT)
    categories = models.JSONField(default=list)
    finalite = models.CharField(max_length=20, choices=FINALITES)
    message = models.TextField(blank=True)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.PENDING)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]