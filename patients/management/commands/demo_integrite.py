from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.consent_integrity import DEMO_LABELS, DEMO_MATCH, DEMO_MISMATCH
from patients.models import Consent, ConsentCategory, MedicalDocument


class Command(BaseCommand):
    help = "Ajoute deux brouillons fictifs pour tester la vérification d’intégrité."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Identifiant du compte de test.")

    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            patient = user_model.objects.get_by_natural_key(options["username"])
        except user_model.DoesNotExist as error:
            raise CommandError("Identifiant du compte de test introuvable.") from error

        today = timezone.localdate()
        category = MedicalDocument.Category.IMAGING
        examples = (
            (DEMO_MISMATCH, "Nadia Démo", Consent.Purpose.SECOND_OPINION),
            (DEMO_MATCH, "Samir Démo", Consent.Purpose.CARE),
        )
        results = []

        with transaction.atomic():
            for demo_number, name, purpose in examples:
                consent, created = Consent.objects.get_or_create(
                    patient=patient,
                    demo_number=demo_number,
                    defaults={
                        "professional_name": name,
                        "organization": "Clinique de démonstration",
                        "purpose": purpose,
                        "starts_on": today,
                        "ends_on": today + timedelta(days=30),
                        "status": Consent.Status.DRAFT,
                    },
                )
                if created:
                    ConsentCategory.objects.create(consent=consent, category=category)
                    consent.integrity_hash = consent.calculate_integrity_hash([category])
                    if demo_number == DEMO_MISMATCH:
                        consent.purpose_details = "Brouillon fictif modifié après le calcul de l’empreinte."
                    consent.save(update_fields=["integrity_hash", "purpose_details"])

                results.append((demo_number, consent.pk))

        for demo_number, consent_pk in sorted(results):
            self.stdout.write(f"{DEMO_LABELS[demo_number]} : #C-{consent_pk:04d}")
