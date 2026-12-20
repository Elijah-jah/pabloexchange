
from urllib.parse import urljoin

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import (
    MailCampaign,
    CampaignRecipient,
    UnsubscribedUser,
)


User = get_user_model()


def get_campaign_recipients():
    """
    Return active customers who are eligible for campaign emails.
    Exclude customers who have unsubscribed.
    """

    return (
        User.objects
        .filter(
            is_active=True,
            marketing_email_consent=True,
        )
        .exclude(email="")
        .exclude(
            email__in=UnsubscribedUser.objects.values("email")
        )
        .order_by("id")
    )


def build_unsubscribe_url(recipient):
    """
    Build the full unsubscribe URL for a campaign recipient.
    """

    site_url = getattr(settings, "SITE_URL", "").strip()

    if not site_url:
        raise ValueError("SITE_URL is not configured.")

    path = reverse(
        "mailcampaigns:unsubscribe",
        kwargs={"token": recipient.unsubscribe_token},
    )

    return urljoin(
        site_url.rstrip("/") + "/",
        path.lstrip("/"),
    )


def send_campaign(campaign_id):
    """
    Send a campaign to eligible customers.

    Previously accepted emails are never sent again when retrying
    a partially completed or failed campaign.
    """

    campaign = MailCampaign.objects.get(pk=campaign_id)

    if not campaign.subject.strip():
        raise ValueError("Campaign subject cannot be empty.")

    if not campaign.message.strip():
        raise ValueError("Campaign message cannot be empty.")

    if not settings.DEFAULT_FROM_EMAIL:
        raise ValueError("DEFAULT_FROM_EMAIL is not configured.")

    if not getattr(settings, "SITE_URL", "").strip():
        raise ValueError("SITE_URL is not configured.")

    # Prevent two requests from sending the same campaign simultaneously.
    updated = (
        MailCampaign.objects
        .filter(pk=campaign_id)
        .exclude(status__in=["sending", "sent"])
        .update(
            status="sending",
            sent_at=None,
        )
    )

    if updated != 1:
        campaign.refresh_from_db()

        if campaign.status == "sent":
            raise ValueError("This campaign has already been sent.")

        raise ValueError(
            "This campaign is already being processed. "
            "Please wait and try again later."
        )

    campaign.refresh_from_db()

    try:
        users = list(get_campaign_recipients())

        for user in users:

            email = user.email.strip().lower()

            if not email:
                continue

            # Skip invalid email addresses.
            try:
                validate_email(email)
            except ValidationError:
                continue

            # Create or retrieve this campaign's recipient record.
            recipient, created = CampaignRecipient.objects.get_or_create(
                campaign=campaign,
                email=email,
                defaults={"user": user},
            )

            # Never send again if the email server already accepted it.
            if recipient.status == "sent":
                continue

            # Check current consent and unsubscribe status immediately
            # before sending.
            still_eligible = User.objects.filter(
                pk=user.pk,
                is_active=True,
                marketing_email_consent=True,
            ).exists()

            already_unsubscribed = UnsubscribedUser.objects.filter(
                email__iexact=email
            ).exists()

            if not still_eligible or already_unsubscribed:
                continue

            try:
                unsubscribe_url = build_unsubscribe_url(recipient)

                context = {
                    "subject": campaign.subject,
                    "message": campaign.message,
                    "unsubscribe_url": unsubscribe_url,
                    "current_year": timezone.now().year,
                }

                html_content = render_to_string(
                    "mailcampaigns/emails/campaign.html",
                    context,
                )

                text_content = render_to_string(
                    "mailcampaigns/emails/campaign.txt",
                    context,
                )

                email_message = EmailMultiAlternatives(
                    subject=campaign.subject,
                    body=text_content,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[email],
                    headers={
                        "List-Unsubscribe": f"<{unsubscribe_url}>",
                        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                    },
                )

                email_message.attach_alternative(
                    html_content,
                    "text/html",
                )

                sent_count = email_message.send(
                    fail_silently=False
                )

                if sent_count != 1:
                    raise RuntimeError(
                        "The email server did not accept this message."
                    )

                recipient.status = "sent"
                recipient.error_message = ""
                recipient.sent_at = timezone.now()
                recipient.user = user

                recipient.save(
                    update_fields=[
                        "status",
                        "error_message",
                        "sent_at",
                        "user",
                    ]
                )

            except Exception as exc:
                recipient.status = "failed"
                recipient.error_message = str(exc)[:2000]
                recipient.sent_at = None
                recipient.user = user

                recipient.save(
                    update_fields=[
                        "status",
                        "error_message",
                        "sent_at",
                        "user",
                    ]
                )

        # Calculate statistics from saved recipient records.
        recipients = campaign.recipients.all()

        successful = recipients.filter(status="sent").count()
        failed = recipients.filter(status="failed").count()

        campaign.total_recipients = successful + failed
        campaign.successful_deliveries = successful
        campaign.failed_sends = failed
        campaign.sent_at = timezone.now()

        if successful > 0 and failed == 0:
            campaign.status = "sent"

        elif successful > 0 and failed > 0:
            campaign.status = "partially_sent"

        else:
            campaign.status = "failed"

        campaign.save(
            update_fields=[
                "status",
                "total_recipients",
                "successful_deliveries",
                "failed_sends",
                "sent_at",
            ]
        )

        return campaign

    except Exception:
        campaign.status = "failed"
        campaign.sent_at = timezone.now()

        campaign.save(
            update_fields=[
                "status",
                "sent_at",
            ]
        )

        raise
