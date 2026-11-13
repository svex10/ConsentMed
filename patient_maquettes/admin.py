from django.contrib import admin
from .models import Professionnel, Consentement, DemandeAcces

admin.site.register(Professionnel)
admin.site.register(Consentement)
admin.site.register(DemandeAcces)