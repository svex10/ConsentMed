from django.urls import path
from . import views

app_name = "patient_maquettes"

urlpatterns = [
    path("06/", views.ecran_06, name="ecran_06"),
    path("07/", views.ecran_07, name="ecran_07"),
    path("08/", views.ecran_08, name="ecran_08"),
    path("09/", views.ecran_09, name="ecran_09"),
    path("16/", views.ecran_16, name="ecran_16"),
    path("17a/", views.ecran_17a, name="ecran_17a"),
    path("17b/", views.ecran_17b, name="ecran_17b"),
    path("18/", views.ecran_18, name="ecran_18"),
]
