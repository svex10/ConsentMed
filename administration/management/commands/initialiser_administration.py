from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.db import transaction
from administration.policy import ROLES, BUSINESS, ADMIN_PERMS

class Command(BaseCommand):
    help = 'Crée les rôles et leurs droits initiaux sans écraser les rôles existants.'
    @transaction.atomic
    def handle(self,*args,**options):
        for role in ROLES:
            group,created = Group.objects.get_or_create(name=role)
            if created:
                codes = ADMIN_PERMS if role == 'Administrateur' else [code for code,label,allowed in BUSINESS if role in allowed]
                group.permissions.add(*Permission.objects.filter(content_type__app_label='administration',content_type__model='habilitation',codename__in=codes))
        self.stdout.write(self.style.SUCCESS('Rôles initialisés. Les permissions déjà modifiées sont conservées.'))
