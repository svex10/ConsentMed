from django.conf import settings
from django.db import models


class ProfilPatient(models.Model):
    SEXES = [
        ("F", "Femme"),
        ("M", "Homme"),
        ("A", "Autre"),
    ]

    GROUPES_SANGUINS = [
        ("A+", "A+"),
        ("A-", "A-"),
        ("B+", "B+"),
        ("B-", "B-"),
        ("AB+", "AB+"),
        ("AB-", "AB-"),
        ("O+", "O+"),
        ("O-", "O-"),
    ]

    utilisateur = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profil_patient",
    )

    date_naissance = models.DateField(
        blank=True,
        null=True,
    )

    sexe = models.CharField(
        max_length=1,
        choices=SEXES,
        blank=True,
    )

    cin = models.CharField(max_length=30, blank=True)
    telephone = models.CharField(max_length=30, blank=True)

    groupe_sanguin = models.CharField(
        max_length=3,
        choices=GROUPES_SANGUINS,
        blank=True,
    )

    adresse = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return f"Profil patient : {self.utilisateur.get_username()}"