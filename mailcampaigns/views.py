
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt

from .models import CampaignSubscription


@csrf_exempt
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):

    subscription = get_object_or_404(
        CampaignSubscription,
        unsubscribe_token=token,
    )

    # One-click unsubscribe requests from email providers
    if request.method == "POST":

        subscription.is_subscribed = False
        subscription.unsubscribed_at = timezone.now()

        subscription.save(
            update_fields=[
                "is_subscribed",
                "unsubscribed_at",
            ]
        )

        return render(
            request,
            "mailcampaigns/unsubscribe_success.html",
        )

    # GET only displays the confirmation page.
    # It does not unsubscribe the user automatically.
    return render(
        request,
        "mailcampaigns/unsubscribe_confirm.html",
    )
