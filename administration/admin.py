from django.contrib import admin
from .models import EvenementSecurite
@admin.register(EvenementSecurite)
class JournalAdmin(admin.ModelAdmin):
    list_display = ['cree_le','type','acteur_nom','gravite']
    readonly_fields = ['cree_le','acteur','acteur_nom','gravite','type','detail','adresse_ip']
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False
