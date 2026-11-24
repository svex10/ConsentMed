from django.core.management.base import BaseCommand, CommandError

from patients.blockchain import publish_pending_events


class Command(BaseCommand):
    help = "Publie les preuves de consentement en attente dans Hyperledger Fabric."

    def handle(self, *args, **options):
        result = publish_pending_events()
        self.stdout.write(
            f"Preuves publiées : {result['published']} ; "
            f"preuves en attente : {result['pending']}."
        )
        if result["pending"]:
            raise CommandError(
                "Certaines preuves restent en attente. Vérifiez la configuration "
                "et la disponibilité de la passerelle Fabric."
            )
