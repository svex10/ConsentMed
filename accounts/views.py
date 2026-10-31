from django.shortcuts import render, redirect
from django.urls import reverse

# Create your views here.
from django.shortcuts import render

def home(request):
    return render(request, 'accounts/home.html')

def login_view(request):
    return render(request, 'accounts/login.html')

def signup_view(request):
    role = request.GET.get("role")
    if role not in ("patient", "professionnel", "etablissement"):
        role = None
    return render(request, 'accounts/signup.html', {"role": role})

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
