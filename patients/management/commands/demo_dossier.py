from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.models import MedicalDocument, MedicalResult


class Command(BaseCommand):
    help = "Prépare des documents et des résultats fictifs pour un compte de test existant."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Identifiant du compte de test.")

    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            patient = user_model.objects.get_by_natural_key(options["username"])
        except user_model.DoesNotExist as error:
            raise CommandError("Identifiant introuvable. Utilisez le nom d’utilisateur du compte de test.") from error

        category = MedicalDocument.Category
        examples = (
            ("Bilan sanguin complet", category.LABORATORY, "Laboratoire de démonstration"),
            ("Ordonnance de suivi", category.PRESCRIPTION, "Dr Martin Démo"),
            ("Radiographie thoracique", category.IMAGING, "Centre d’imagerie de démonstration"),
            ("Compte rendu ECG", category.REPORT, "Dr Lina Démo"),
            ("Résumé des antécédents", category.HISTORY, "Dr Martin Démo"),
            ("Analyse thyroïdienne", category.LABORATORY, "Laboratoire de démonstration"),
            ("IRM du genou", category.IMAGING, "Centre d’imagerie de démonstration"),
            ("Compte rendu de suivi", category.REPORT, "Dr Lina Démo"),
        )
        today = timezone.localdate()
        added = 0
        results_added = 0
        with transaction.atomic():
            for index, (title, kind, source) in enumerate(examples, start=1):
                document, created = MedicalDocument.objects.get_or_create(
                    patient=patient,
                    reference=f"DEMO-B08-{index:02}",
                    defaults={
                        "title": title,
                        "category": kind,
                        "document_date": today - timedelta(days=index),
                        "source": source,
                        "organization": "Clinique de démonstration",
                        "summary": "Document fictif utilisé pour tester le dossier médical.",
                    },
                )
                added += int(created)
                if index == 1:
                    examples_results = (
                        ("Hémoglobine", "13,2", "g/dL"),
                        ("Leucocytes", "6,8", "G/L"),
                        ("Plaquettes", "245", "G/L"),
                    )
                    for label, value, unit in examples_results:
                        _, result_created = MedicalResult.objects.get_or_create(
                            document=document, label=label,
                            defaults={"value": value, "unit": unit},
                        )
                        results_added += int(result_created)

        self.stdout.write(self.style.SUCCESS(f"Documents de démonstration ajoutés : {added}."))
        self.stdout.write(self.style.SUCCESS(f"Résultats de démonstration ajoutés : {results_added}."))
