from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import BlockchainProofEvent
from .views import account_context, patient_required


@never_cache
@patient_required
@require_safe
def blockchain_transactions(request):
    events = (
        BlockchainProofEvent.objects
        .filter(consent__patient=request.user)
        .select_related("consent")
        .order_by("-occurred_at", "-pk")
    )
    paginator = Paginator(events, 20)
    page = paginator.get_page(request.GET.get("page"))

    return render(request, "patients/blockchain_transactions.html", {
        **account_context(request.user),
        "transactions_page": page,
        "page_numbers": paginator.get_elided_page_range(
            page.number, on_each_side=1, on_ends=1,
        ),
    })
