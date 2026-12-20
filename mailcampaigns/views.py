
from django.shortcuts import get_object_or_404, render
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

        UnsubscribedUser.objects.get_or_create(
            email=recipient.email.lower(),
            defaults={
                "user": recipient.user,
            },
        )

        return render(
            request,
            "mailcampaigns/unsubscribe_success.html",
        )

    return render(
        request,
        "mailcampaigns/unsubscribe_confirm.html",
    )
