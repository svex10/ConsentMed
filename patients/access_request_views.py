from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from .models import AccessRequest
from .views import account_context


@never_cache
@login_required(login_url="login")
@require_safe
def access_requests(request):
    pending = AccessRequest.objects.filter(
        patient=request.user, status=AccessRequest.Status.PENDING,
    ).select_related("professional").prefetch_related("categories")
    paginator = Paginator(pending, 6)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "patients/access_requests.html", {
        **account_context(request.user, pending_request_count=paginator.count),
        "request_page": page,
    })


@never_cache
@login_required(login_url="login")
@require_POST
@csrf_protect
def access_request_refuse(request, pk):
    owned = AccessRequest.objects.filter(patient=request.user)
    access_request = get_object_or_404(owned.only("pk"), pk=pk)
    updated = owned.filter(pk=access_request.pk, status=AccessRequest.Status.PENDING).update(
        status=AccessRequest.Status.REFUSED, responded_at=timezone.now(),
    )
    if updated:
        messages.success(request, "La demande d’accès a été refusée.")
    else:
        messages.info(request, "Cette demande a déjà été traitée.")
    return redirect("patients:access_requests")
