from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from administration.models import EvenementTechnique


class Command(BaseCommand):
    help = 'Supprime les événements techniques plus anciens que la durée de conservation.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--jours',
            type=int,
            default=30,
            help='Durée de conservation en jours (30 par défaut).',
        )

    def handle(self, *args, **options):
        days = options['jours']
        if days < 1:
            raise CommandError('La durée de conservation doit être d’au moins un jour.')

        cutoff = timezone.now() - timedelta(days=days)
        deleted, _ = EvenementTechnique.objects.filter(cree_le__lt=cutoff).delete()
        self.stdout.write(self.style.SUCCESS(
            f'{deleted} événement(s) technique(s) supprimé(s).',
        ))
