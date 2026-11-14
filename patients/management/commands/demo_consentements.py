from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.models import Consent, ConsentCategory, MedicalDocument


class Command(BaseCommand):
    help = "Ajoute des consentements fictifs à un compte de test existant."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Identifiant du compte de test.")

    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            patient = user_model.objects.get_by_natural_key(options["username"])
        except user_model.DoesNotExist as error:
            raise CommandError("Identifiant du compte de test introuvable.") from error

        states = Consent.Status
        purposes = Consent.Purpose
        kinds = MedicalDocument.Category
        professionals = (
            ("Samir Démo", "Cardiologie", "Clinique de démonstration"),
            ("Nadia Démo", "Radiologie", "Centre d’imagerie de démonstration"),
            ("Omar Démo", "Médecine générale", "Cabinet de démonstration"),
            ("Lina Démo", "Endocrinologie", "Clinique de démonstration"),
        )
        examples = (
            (0, purposes.CARE, -10, 20, states.ACTIVE, (kinds.LABORATORY, kinds.PRESCRIPTION, kinds.REPORT)),
            (1, purposes.FOLLOW_UP, -60, -15, states.ACTIVE, (kinds.IMAGING,)),
            (2, purposes.SECOND_OPINION, 3, 30, states.DRAFT, (kinds.LABORATORY, kinds.HISTORY)),
            (3, purposes.RESEARCH, -25, 10, states.REVOKED, (kinds.LABORATORY,)),
            (0, purposes.FOLLOW_UP, -7, 4, states.ACTIVE, (kinds.PRESCRIPTION,)),
            (2, purposes.CARE, 8, 45, states.ACTIVE, (kinds.HISTORY, kinds.REPORT)),
            (1, purposes.SECOND_OPINION, 5, 21, states.DRAFT, (kinds.IMAGING,)),
            (3, purposes.FOLLOW_UP, -50, -18, states.ACTIVE, (kinds.LABORATORY, kinds.REPORT)),
            (2, purposes.CARE, -6, 21, states.ACTIVE, (kinds.HISTORY,)),
            (1, purposes.CARE, -20, 5, states.REVOKED, (kinds.IMAGING,)),
        )
        now = timezone.now()
        today = timezone.localdate(now)
        added = 0

        with transaction.atomic():
            for index, (professional, purpose, start, end, status, categories) in enumerate(examples, start=1):
                name, specialty, organization = professionals[professional]
                consent, created = Consent.objects.get_or_create(
                    patient=patient,
                    demo_number=index,
                    defaults={
                        "professional_name": name,
                        "specialty": specialty,
                        "organization": organization,
                        "purpose": purpose,
                        "starts_on": today + timedelta(days=start),
                        "ends_on": today + timedelta(days=end),
                        "status": status,
                        "created_at": now - timedelta(days=90 + index),
                        "revoked_at": now - timedelta(days=1) if status == states.REVOKED else None,
                    },
                )
                if created:
                    ConsentCategory.objects.bulk_create([
                        ConsentCategory(consent=consent, category=category)
                        for category in categories
                    ])
                    added += 1

        self.stdout.write(self.style.SUCCESS(f"Consentements de démonstration ajoutés : {added}."))
