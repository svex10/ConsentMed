from django.contrib.auth import authenticate, get_user_model, login
from django.db import transaction
from django.shortcuts import render, redirect
from django.urls import reverse

from patients.models import PatientProfile

from .forms import PatientSignupForm

def home(request):
    return render(request, 'accounts/home.html')

def login_view(request):
    error = None
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        user = authenticate(request, username=email, password=password)
        if user is not None:
            login(request, user)
            return redirect("patients:dashboard")
        error = "Adresse email ou mot de passe incorrect."
    return render(request, 'accounts/login.html', {"error": error})

def signup_view(request):
    role = request.GET.get("role")
    if role not in ("patient", "professionnel", "etablissement"):
        role = None
    error = None

    if request.method == "POST":
        if role != "patient":
            error = "L’inscription est actuellement disponible uniquement pour les patients."
        else:
            form = PatientSignupForm(request.POST)
            if form.is_valid():
                data = form.cleaned_data
                user_model = get_user_model()
                with transaction.atomic():
                    user = user_model.objects.create_user(
                        username=data["email"],
                        email=data["email"],
                        password=data["password1"],
                        first_name=data["prenom"],
                        last_name=data["nom"],
                    )
                    PatientProfile.objects.create(
                        user=user,
                        birth_date=data["date_naissance"],
                        sex=data["sexe"],
                        cin=data["cin"],
                        phone=data["telephone"],
                        address=data["adresse"],
                    )
                login(request, user)
                return redirect("patients:dashboard")
            error = " ".join(
                message
                for field_errors in form.errors.values()
                for message in field_errors
            )
            return render(request, 'accounts/signup.html', {
                "role": role,
                "error": error,
            })

    return render(request, 'accounts/signup.html', {"role": role, "error": error})

def password_reset(request):
    step = request.GET.get("step", "email")
    if step not in ("email", "code", "new"):
       step = "email"

    if request.method == "POST":
       if step == "email":
           return redirect(reverse("password_reset") + "?step=code")
       if step == "code":
           return redirect(reverse("password_reset") + "?step=new")
       if step == "new":
           return redirect("login")

    return render(request, 'accounts/password_reset.html', {"step": step})

def error_403(request):
    return render(request, 'accounts/403.html')

def error_404(request):
    return render(request, 'accounts/404.html')

def session_expired(request):
    return render(request, 'accounts/session_expired.html')
