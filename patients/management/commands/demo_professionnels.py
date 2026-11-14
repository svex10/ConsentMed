from django.core.management.base import BaseCommand
from django.db import transaction

from patients.models import ConsentProfessional


class Command(BaseCommand):
    help = "Ajoute des professionnels fictifs à l’annuaire de démonstration."

    @transaction.atomic
    def handle(self, *args, **options):
        professionals = (
            ("samir", "Samir Démo", "Cardiologie", "Clinique de démonstration"),
            ("nadia", "Nadia Démo", "Radiologie", "Centre d’imagerie de démonstration"),
            ("omar", "Omar Démo", "Médecine générale", "Cabinet de démonstration"),
        )
        added = 0
        for code, name, specialty, organization in professionals:
            _, created = ConsentProfessional.objects.get_or_create(
                demo_code=code,
                defaults={"name": name, "specialty": specialty, "organization": organization},
            )
            added += int(created)

        self.stdout.write(self.style.SUCCESS(f"Professionnels de démonstration ajoutés : {added}."))
