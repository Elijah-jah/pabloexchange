
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt

from .models import CampaignRecipient, UnsubscribedUser


@csrf_exempt
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):

    recipient = get_object_or_404(
        CampaignRecipient,
        unsubscribe_token=token,
    )

    if request.method == "POST":

        # Save the email address permanently in the unsubscribe list.
        UnsubscribedUser.objects.get_or_create(
            email=recipient.email.lower(),
            defaults={
                "user": recipient.user,
                "unsubscribed_at": timezone.now(),
            },
        )

        return render(
            request,
            "mailcampaigns/unsubscribe_success.html",
        )

    # GET displays the confirmation page without unsubscribing.
    return render(
        request,
        "mailcampaigns/unsubscribe_confirm.html",
    )
