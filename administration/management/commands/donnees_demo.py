from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from administration.models import Etablissement, EvenementSecurite

class Command(BaseCommand):
    help = 'Ajoute des données fictives identifiées DEMO. Aucun mot de passe utilisable.'
    @transaction.atomic
    def handle(self,*args,**options):
        call_command('initialiser_administration')
        data = [('demo.patient','Salma','El Idrissi','Patient'),('demo.medecin','Samir','Alami','Professionnel'),('demo.structure','Nadia','El Mansouri','Établissement')]
        for username,first,last,role in data:
            user,created = get_user_model().objects.get_or_create(username=username,defaults={'first_name':first,'last_name':last,'email':username+'@example.com'})
            if created:
                user.set_unusable_password()
                user.save()
                user.groups.add(Group.objects.get(name=role))
        for name,kind,city,code in [('Clinique Atlas [DEMO]','Clinique','Casablanca','DEMO-001'),('Laboratoire Al Badr [DEMO]','Laboratoire','Rabat','DEMO-002'),('Centre Anfa [DEMO]','Centre d’imagerie','Casablanca','DEMO-003')]:
            Etablissement.objects.get_or_create(identifiant_legal=code,defaults={'nom':name,'type':kind,'ville':city,'responsable':'Responsable fictif'})
        EvenementSecurite.objects.get_or_create(type='Données de démonstration',acteur_nom='Système',detail='Jeu de données fictif DEMO installé explicitement.')
        self.stdout.write(self.style.SUCCESS('Données DEMO ajoutées. Elles ne représentent pas des patients réels.'))
