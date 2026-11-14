from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.models import AccessRequest, AccessRequestCategory, Consent, ConsentProfessional, MedicalDocument


class Command(BaseCommand):
    help = "Ajoute deux demandes d’accès fictives au compte de test indiqué."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Identifiant du compte de test.")

    @transaction.atomic
    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            patient = user_model.objects.get_by_natural_key(options["username"])
        except user_model.DoesNotExist as error:
            raise CommandError("Identifiant du compte de test introuvable.") from error

        call_command("demo_professionnels", stdout=self.stdout)
        professionals = ConsentProfessional.objects.in_bulk(["nadia", "omar"], field_name="demo_code")
        kinds = MedicalDocument.Category
        examples = (
            ("nadia", Consent.Purpose.SECOND_OPINION, (kinds.IMAGING,)),
            ("omar", Consent.Purpose.FOLLOW_UP, (kinds.LABORATORY, kinds.HISTORY)),
        )
        now = timezone.now()
        added = 0
        for number, (professional, purpose, categories) in enumerate(examples, start=1):
            access_request, created = AccessRequest.objects.get_or_create(
                patient=patient,
                demo_number=number,
                defaults={
                    "professional": professionals[professional],
                    "purpose": purpose,
                    "created_at": now - timedelta(minutes=20 * number),
                },
            )
            if created:
                AccessRequestCategory.objects.bulk_create([
                    AccessRequestCategory(request=access_request, category=category)
                    for category in categories
                ])
                added += 1

        self.stdout.write(self.style.SUCCESS(f"Demandes d’accès de démonstration ajoutées : {added}."))
