"""Affichage des huit maquettes ; aucune logique médicale ni authentification.

Chaque vue affiche les valeurs de démonstration du PDF. Les futurs contrôles
d'accès et les données des modèles devront être intégrés par l'équipe.
"""
from django.shortcuts import render
from django.views.decorators.http import require_GET


@require_GET
def ecran_06(request):
    """Tableau de bord patient."""
    return render(request, "patient_maquettes/06_tableau_de_bord.html")


@require_GET
def ecran_07(request):
    """Mon profil."""
    return render(request, "patient_maquettes/07_mon_profil.html")


@require_GET
def ecran_08(request):
    """Mon dossier médical."""
    return render(request, "patient_maquettes/08_mon_dossier_medical.html")


@require_GET
def ecran_09(request):
    """Détail d’une donnée médicale."""
    return render(request, "patient_maquettes/09_detail_donnee_medicale.html")


@require_GET
def ecran_16(request):
    """Historique des accès."""
    return render(request, "patient_maquettes/16_historique_des_acces.html")


@require_GET
def ecran_17a(request):
    """Vérification d’intégrité — Conforme."""
    return render(request, "patient_maquettes/17A_integrite_conforme.html")


@require_GET
def ecran_17b(request):
    """Vérification d’intégrité — Empreintes différentes."""
    return render(request, "patient_maquettes/17B_integrite_modifiee.html")


@require_GET
def ecran_18(request):
    """Export FHIR."""
    return render(request, "patient_maquettes/18_export_fhir.html")
