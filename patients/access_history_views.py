import csv

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import AccessLog, Consent, ConsentProfessional
from .views import account_context


CSV_LINE_CONTROLS = str.maketrans({"\r": " ", "\n": " ", "\t": " ", "\x00": ""})
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


class AccessHistoryFilters(forms.Form):
    du = forms.DateField(
        label="Du", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        error_messages={"invalid": "Indiquez une date de début valide."},
    )
    au = forms.DateField(
        label="Au", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        error_messages={"invalid": "Indiquez une date de fin valide."},
    )
    professionnel = forms.ModelChoiceField(
        label="Professionnel", required=False, queryset=ConsentProfessional.objects.none(),
        empty_label="Tous les professionnels",
        error_messages={"invalid_choice": "Sélectionnez un professionnel dans la liste."},
    )
    resultat = forms.ChoiceField(
        label="Résultat", required=False, choices=[("", "Tous les résultats"), *AccessLog.Result.choices],
        error_messages={"invalid_choice": "Sélectionnez un résultat dans la liste."},
    )
    consentement = forms.ModelChoiceField(
        required=False, queryset=Consent.objects.none(), widget=forms.HiddenInput,
        error_messages={"invalid_choice": "Sélectionnez un consentement de votre compte."},
    )

    def __init__(self, data, *, patient):
        super().__init__(data)
        self.fields["professionnel"].queryset = ConsentProfessional.objects.filter(
            access_logs__patient=patient,
        ).distinct()
        self.fields["consentement"].queryset = Consent.objects.filter(patient=patient)

    def clean(self):
        values = super().clean()
        if values.get("du") and values.get("au") and values["du"] > values["au"]:
            self.add_error("au", "La date de fin doit suivre ou égaler la date de début.")
        return values


def filtered_history(request):
    logs = AccessLog.objects.filter(patient=request.user).select_related("consent")
    form = AccessHistoryFilters(request.GET, patient=request.user)
    valid = form.is_valid()
    filters = {}
    parameters = {}
    for name, lookup in (
        ("du", "accessed_at__date__gte"),
        ("au", "accessed_at__date__lte"),
        ("professionnel", "professional_id"),
        ("resultat", "result"),
        ("consentement", "consent_id"),
    ):
        value = form.cleaned_data.get(name)
        if value:
            filters[lookup] = getattr(value, "pk", value)
            parameters[name] = request.GET[name]
    return form, logs.filter(**filters) if valid else logs.none(), parameters


@never_cache
@login_required(login_url="login")
@require_safe
def access_history(request):
    form, logs, parameters = filtered_history(request)
    paginator = Paginator(logs, 6)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "patients/access_history.html", {
        **account_context(request.user),
        "filters": form,
        "filter_parameters": parameters,
        "filters_without_consent": {name: value for name, value in parameters.items() if name != "consentement"},
        "selected_consent": form.cleaned_data.get("consentement"),
        "history_page": page,
        "page_numbers": paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
    })


class CsvBuffer:
    def write(self, value):
        return value


def csv_text(value):
    value = value.translate(CSV_LINE_CONTROLS)
    if value.lstrip().startswith(CSV_FORMULA_PREFIXES):
        return "\t" + value
    return value


def csv_rows(logs, current_timezone):
    writer = csv.writer(CsvBuffer(), delimiter=";", quoting=csv.QUOTE_ALL)
    yield "\ufeff" + writer.writerow((
        "Date et heure", "Professionnel", "Donnée concernée", "Consentement",
        "Résultat", "Motif du refus", "Démonstration",
    ))
    for entry in logs.iterator(chunk_size=500):
        accessed_at = entry.accessed_at
        if timezone.is_aware(accessed_at):
            accessed_at = timezone.localtime(accessed_at, current_timezone)
        yield writer.writerow((
            accessed_at.isoformat(sep=" ", timespec="seconds"),
            csv_text(entry.professional_name),
            csv_text(entry.data_label),
            entry.consent_reference,
            entry.get_result_display(),
            csv_text(entry.refusal_reason),
            "Oui" if entry.demo_number else "",
        ))


@never_cache
@login_required(login_url="login")
@require_safe
def access_history_csv(request):
    form, logs, _ = filtered_history(request)
    if form.errors:
        return HttpResponse("Les filtres de l’export sont invalides.", status=400, content_type="text/plain; charset=utf-8")
    return StreamingHttpResponse(
        csv_rows(logs, timezone.get_current_timezone()),
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="consentmed-historique-acces.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
