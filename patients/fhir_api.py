import json

from django.core.exceptions import PermissionDenied
from django.utils import timezone
from rest_framework.decorators import (
    api_view, authentication_classes, permission_classes, renderer_classes,
)
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.authentication import SessionAuthentication

from .fhir_export import build_export
from .fhir_forms import FhirExportForm
from .models import PatientProfile


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
@renderer_classes([JSONRenderer])
def patient_fhir_bundle(request: Request) -> Response:
    if not PatientProfile.objects.filter(user_id=request.user.pk).exists():
        raise PermissionDenied

    today = timezone.localdate()
    form = FhirExportForm(
        request.query_params,
        patient=request.user,
        today=today,
    )
    if not form.is_valid():
        raise ValidationError(form.errors.get_json_data())

    payload, resource_count = build_export(
        request,
        form.cleaned_data["ressources"],
        form.cleaned_data["consentement"],
        today,
    )
    if not resource_count:
        raise NotFound("Aucune ressource ne correspond à cette sélection.")
    return Response(
        json.loads(payload),
        content_type="application/fhir+json; charset=utf-8",
    )
