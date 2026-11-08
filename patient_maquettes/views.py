"""Affichage des huit maquettes ; aucune logique médicale ni authentification.

Chaque vue affiche les valeurs de démonstration du PDF. Les futurs contrôles
d'accès et les données des modèles devront être intégrés par l'équipe.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render, redirect
from django.views.decorators.http import require_GET, require_http_methods

from .forms import ProfilPatientForm
from .models import ProfilPatient


@require_GET
def ecran_06(request):
    """Tableau de bord patient."""
    return render(request, "patient_maquettes/06_tableau_de_bord.html")


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def ecran_07(request):
    utilisateur = request.user

    profil = ProfilPatient.objects.filter(
        utilisateur=utilisateur,
    ).first()

    if profil is None:
        profil = ProfilPatient(utilisateur=utilisateur)

    form = ProfilPatientForm(
        data=request.POST if request.method == "POST" else None,
        instance=profil,
        utilisateur=utilisateur,
    )

    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            utilisateur.last_name = form.cleaned_data["nom"]
            utilisateur.first_name = form.cleaned_data["prenom"]
            utilisateur.email = form.cleaned_data["email"]

            utilisateur.save(
                update_fields=["last_name", "first_name", "email"],
            )

            profil = form.save(commit=False)
            profil.utilisateur = utilisateur
            profil.save()

        messages.success(request, "Votre profil a été enregistré.")
        return redirect("patient_maquettes:ecran_07")

    return render(
        request,
        "patient_maquettes/07_mon_profil.html",
        {"form": form, "profil": profil},
    )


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
