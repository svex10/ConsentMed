from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_safe

from administration.forms import JustificatifForm
from administration.models import Etablissement, Justificatif, ProfessionnelEtablissement
from administration.services import (
    assign_user_role,
    invitation_digest,
    valid_professional_invitation,
)
from patients.models import ConsentProfessional, PatientProfile

from .forms import (
    EstablishmentSignupForm,
    EstablishmentProfileForm,
    PatientSignupForm,
    ProfessionalSignupForm,
)

def home(request):
    if (
        request.user.is_authenticated
        and request.user.has_perm("administration.access_console")
    ):
        return redirect("administration:supervision")
    return render(request, 'accounts/home.html')

@sensitive_post_parameters()
def login_view(request):
    error = None
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        user = authenticate(request, username=email, password=password)
        if user is not None:
            login(request, user)
            if "remember" not in request.POST:
                request.session.set_expiry(0)
            next_url = request.POST.get("next", "")
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            if user.has_perm("administration.access_console"):
                return redirect("administration:supervision")
            if PatientProfile.objects.filter(user=user).exists():
                return redirect("patients:dashboard")
            if user.groups.filter(name="Professionnel").exists():
                return redirect("page1")
            if user.groups.filter(name="Établissement").exists():
                return redirect("establishment_dashboard")
            return redirect("home")
        error = "Adresse email ou mot de passe incorrect."
    return render(request, 'accounts/login.html', {
        "error": error,
        "next": request.GET.get("next", ""),
    })

@sensitive_post_parameters()
def signup_view(request):
    role = request.GET.get("role")
    if role not in ("patient", "professionnel", "etablissement"):
        role = None
    error = None
    invitation_token = request.GET.get("invitation", "").strip()
    invitation = valid_professional_invitation(invitation_token) if invitation_token else None
    if invitation_token and (role != "professionnel" or invitation is None):
        error = "Cette invitation est invalide ou a expiré."
    establishment_types = Etablissement._meta.get_field("type").choices

    if request.method == "POST" and error is None:
        form_classes = {
            "patient": PatientSignupForm,
            "professionnel": ProfessionalSignupForm,
            "etablissement": EstablishmentSignupForm,
        }
        form_class = form_classes.get(role)
        if form_class is None:
            error = "Choisissez un type de compte avant de vous inscrire."
        else:
            form = form_class(request.POST)
            if form.is_valid():
                data = form.cleaned_data
                user_model = get_user_model()
                patient_signup = role == "patient"
                first_name = data.get("prenom", data.get("responsable_prenom", ""))
                last_name = data.get("nom", data.get("responsable_nom", ""))
                invitation_error = False

                with transaction.atomic():
                    if invitation_token:
                        invitation = valid_professional_invitation(
                            invitation_token, lock=True,
                        )
                        if invitation is None or invitation.email.lower() != data["email"].lower():
                            form.add_error(
                                "email",
                                "L’adresse email doit correspondre à l’invitation, qui peut avoir expiré.",
                            )
                            invitation_error = True

                    if not invitation_error:
                        user = user_model.objects.create_user(
                            username=data["email"],
                            email=data["email"],
                            password=data["password1"],
                            first_name=first_name,
                            last_name=last_name,
                            is_active=patient_signup,
                        )

                        if role == "patient":
                            PatientProfile.objects.create(
                                user=user,
                                birth_date=data["date_naissance"],
                                sex=data["sexe"],
                                cin=data["cin"],
                                phone=data["telephone"],
                                address=data["adresse"],
                            )
                            assign_user_role(user, "Patient")
                        elif role == "professionnel":
                            professional = ConsentProfessional.objects.create(
                                user=user,
                                name=f"{first_name} {last_name}",
                                profession=data["profession"],
                                specialty=data["specialite"],
                                organization=(
                                    invitation.etablissement.nom
                                    if invitation_token
                                    else data["etablissement"]
                                ),
                                phone=data["telephone"],
                                registration_number=data["numero_ordre"],
                                verification_status=ConsentProfessional.VerificationStatus.PENDING,
                                is_active=False,
                            )
                            assign_user_role(user, "Professionnel")
                            if invitation_token:
                                invitation.professionnel = professional
                                invitation.nom = professional.name
                                invitation.specialite = professional.specialty
                                invitation.statut = ProfessionnelEtablissement.Statut.ACTIF
                                invitation.accepte_le = timezone.now()
                                invitation.save(update_fields=(
                                    "professionnel", "nom", "specialite", "statut", "accepte_le",
                                ))
                        else:
                            organization = Etablissement.objects.create(
                                nom=data["nom_etablissement"],
                                type=data["type_etablissement"],
                                identifiant_legal=data["numero_autorisation"],
                                ville=data["ville"],
                                adresse=data["adresse"],
                                responsable=f"{first_name} {last_name}",
                                fonction_responsable=data["responsable_fonction"],
                                email=data["email"],
                                telephone=data["telephone"],
                                compte_responsable=user,
                                statut=Etablissement.Statut.EN_ATTENTE,
                            )
                            assign_user_role(user, "Établissement")

                if invitation_error:
                    error = "L’invitation n’est plus valide ou ne correspond pas à cette adresse email."
                elif patient_signup:
                    login(request, user)
                    return redirect("patients:dashboard")
                else:
                    pending_organization = (
                        invitation.etablissement
                        if role == "professionnel" and invitation_token
                        else organization if role == "etablissement" else None
                    )
                    return render(request, "accounts/signup_pending.html", {
                        "role_label": {
                            "professionnel": "professionnel de santé",
                            "etablissement": "établissement",
                        }[role],
                        "organization": pending_organization,
                        "invited_professional": bool(role == "professionnel" and invitation_token),
                    })
            error = " ".join(
                message
                for field_errors in form.errors.values()
                for message in field_errors
            ) or error

    return render(request, 'accounts/signup.html', {
        "role": role,
        "error": error,
        "establishment_types": establishment_types,
        "invitation": invitation,
        "invitation_token": invitation_token,
    })


@never_cache
@require_http_methods(["GET", "POST"])
def accept_establishment_invitation(request, token):
    if not token or len(token) > 100:
        raise Http404
    invitation = valid_professional_invitation(token)
    if invitation is None:
        invitation = ProfessionnelEtablissement.objects.filter(
            invitation_hash=invitation_digest(token),
        ).select_related('etablissement', 'professionnel__user').first()
        if invitation is None:
            raise Http404
        if invitation.statut == ProfessionnelEtablissement.Statut.ACTIF:
            return render(request, "accounts/establishment_invitation.html", {
                "invitation": invitation,
                "accepted": True,
            })
        if (
            request.user.is_authenticated
            and invitation.professionnel_id
            and invitation.professionnel.user_id == request.user.pk
        ):
            return render(request, "accounts/establishment_invitation.html", {
                "invitation": invitation,
                "accepted": True,
            })
        raise Http404

    next_url = reverse("accept_establishment_invitation", kwargs={"token": token})
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={next_url}")
        if request.user.email.strip().lower() != invitation.email.lower():
            return render(request, "accounts/establishment_invitation.html", {
                "invitation": invitation,
                "error": "Connectez-vous avec l’adresse email qui a reçu cette invitation.",
            }, status=403)
        professional = ConsentProfessional.objects.filter(user=request.user).first()
        if professional is None:
            return render(request, "accounts/establishment_invitation.html", {
                "invitation": invitation,
                "error": "Cette invitation est réservée à un compte professionnel de santé.",
            }, status=403)
        try:
            with transaction.atomic():
                invitation = valid_professional_invitation(token, lock=True)
                if invitation is None:
                    raise Http404
                if ProfessionnelEtablissement.objects.filter(
                    etablissement=invitation.etablissement,
                    professionnel=professional,
                ).exclude(pk=invitation.pk).exists():
                    return render(request, "accounts/establishment_invitation.html", {
                        "invitation": invitation,
                        "error": "Ce compte professionnel est déjà rattaché à cet établissement.",
                    }, status=409)
                invitation.professionnel = professional
                invitation.nom = professional.name
                invitation.specialite = professional.specialty
                invitation.statut = ProfessionnelEtablissement.Statut.ACTIF
                invitation.accepte_le = timezone.now()
                invitation.save(update_fields=(
                    "professionnel", "nom", "specialite", "statut", "accepte_le",
                ))
        except IntegrityError:
            return render(request, "accounts/establishment_invitation.html", {
                "invitation": invitation,
                "error": "Ce compte professionnel est déjà rattaché à cet établissement.",
            }, status=409)
        messages.success(
            request,
            "Invitation acceptée. Le rattachement sera actif après la vérification de votre compte professionnel.",
        )
        return redirect("accept_establishment_invitation", token=token)

    return render(request, "accounts/establishment_invitation.html", {
        "invitation": invitation,
        "signup_url": (
            f"{reverse('signup')}?role=professionnel&invitation={token}"
        ),
        "login_url": f"{reverse('login')}?next={next_url}",
    })


@never_cache
@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def establishment_profile(request):
    if not request.user.groups.filter(name="Établissement").exists():
        raise PermissionDenied
    organization = Etablissement.objects.filter(
        compte_responsable=request.user,
        statut=Etablissement.Statut.VALIDE,
    ).first()
    if organization is None:
        return redirect("home")
    profile_form = EstablishmentProfileForm(
        request.POST if request.method == "POST" and "save_profile" in request.POST else None,
        request.FILES if request.method == "POST" and "save_profile" in request.POST else None,
        instance=organization,
        prefix="profile",
    )
    document_form = JustificatifForm(
        request.POST if request.method == "POST" and "upload_document" in request.POST else None,
        request.FILES if request.method == "POST" and "upload_document" in request.POST else None,
        prefix="document",
    )
    if request.method == "POST" and "save_profile" in request.POST:
        if profile_form.is_valid():
            with transaction.atomic():
                if profile_form.cleaned_data["logo_upload"] is not None:
                    organization.logo = profile_form.cleaned_data["logo_upload"]
                profile_form.save()
            messages.success(request, "Les coordonnées de l’établissement ont été enregistrées.")
            return redirect("establishment_profile")
    elif request.method == "POST" and "upload_document" in request.POST:
        if document_form.is_valid():
            with transaction.atomic():
                Justificatif.objects.create(
                    etablissement=organization,
                    nom=document_form.cleaned_data["nom"],
                    fichier=document_form.cleaned_data["fichier"],
                )
            messages.success(request, "Le justificatif a été ajouté de manière sécurisée.")
            return redirect("establishment_profile")
    return render(request, "accounts/establishment_profile.html", {
        "organization": organization,
        "profile_form": profile_form,
        "document_form": document_form,
        "documents": organization.justificatifs.order_by("-ajoute_le"),
    })


@never_cache
@login_required(login_url="login")
@require_safe
def establishment_logo(request):
    if not request.user.groups.filter(name="Établissement").exists():
        raise PermissionDenied
    logo = Etablissement.objects.filter(
        compte_responsable=request.user,
        statut=Etablissement.Statut.VALIDE,
    ).values_list("logo", flat=True).first()
    if logo is None:
        raise Http404
    response = HttpResponse(bytes(logo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required(login_url="login")
@require_safe
def establishment_document(request, pk):
    if not request.user.groups.filter(name="Établissement").exists():
        raise PermissionDenied
    document = get_object_or_404(
        Justificatif.objects.filter(
            etablissement__compte_responsable=request.user,
            etablissement__statut=Etablissement.Statut.VALIDE,
        ),
        pk=pk,
    )
    response = FileResponse(
        document.fichier.open("rb"),
        as_attachment=True,
        filename=f"justificatif-{document.pk}.pdf",
        content_type="application/pdf",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def error_403(request, exception=None):
    return render(request, 'accounts/403.html', status=403)

def error_404(request, exception=None):
    return render(request, 'accounts/404.html', status=404)

def csrf_failure(request, reason=''):
    return render(request, 'accounts/403.html', status=403)

def session_expired(request):
    return render(request, 'accounts/session_expired.html')
