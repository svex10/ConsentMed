from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.models import AccessLog, Consent, ConsentProfessional


class Command(BaseCommand):
    help = "Ajoute douze événements d’accès fictifs à l’historique du compte de test indiqué."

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
        professionals = ConsentProfessional.objects.in_bulk(["samir", "nadia", "omar"], field_name="demo_code")
        allowed = AccessLog.Result.ALLOWED
        denied = AccessLog.Result.DENIED
        examples = (
            ("nadia", "Imagerie médicale", allowed, ""),
            ("samir", "Ordonnance", allowed, ""),
            ("samir", "Analyse biologique", allowed, ""),
            ("nadia", "Imagerie médicale", denied, "Consentement expiré"),
            ("omar", "Antécédents", allowed, ""),
            ("samir", "Rapport diagnostique", denied, "Catégorie non autorisée"),
            ("nadia", "Imagerie médicale", allowed, ""),
            ("omar", "Analyse biologique", allowed, ""),
            ("samir", "Ordonnance", denied, "Consentement révoqué"),
            ("omar", "Antécédents", allowed, ""),
            ("nadia", "Imagerie médicale", denied, "Consentement introuvable"),
            ("samir", "Rapport diagnostique", allowed, ""),
        )
        now = timezone.now()
        today = timezone.localdate(now)
        active = Consent.objects.filter(patient=patient).with_effective_status(today).filter(
            effective_status=Consent.Status.ACTIVE,
        )
        current_nadia = active.filter(professional=professionals["nadia"], categories__category="imagerie").first()
        added = 0
        for number, (code, label, result, reason) in enumerate(examples, start=1):
            professional = professionals[code]
            _, created = AccessLog.objects.get_or_create(
                patient=patient,
                demo_number=number,
                defaults={
                    "professional": professional,
                    "professional_name": professional.name,
                    "data_label": label,
                    "consent": current_nadia if number == 1 else None,
                    "result": result,
                    "refusal_reason": reason,
                    "accessed_at": now if number == 1 else now - timedelta(hours=11 * (number - 1)),
                },
            )
            added += int(created)

        self.stdout.write(self.style.SUCCESS(f"Événements d’accès de démonstration ajoutés : {added}."))
