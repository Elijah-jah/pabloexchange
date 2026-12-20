
import logging
import re
import smtplib
from urllib.parse import urljoin

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import connection, transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import (
    MailCampaign,
    CampaignRecipient,
    UnsubscribedUser,
    SuppressedEmail,
)

logger = logging.getLogger(__name__)

User = get_user_model()

# Email processing limits
BATCH_SIZE = 20
MAX_BATCHES_PER_RUN = 5

# PostgreSQL advisory lock namespace
LOCK_NAMESPACE = 724193


def get_campaign_recipients():
    """
    Return all registered users with email addresses.

    Unsubscribed and suppressed addresses are excluded
    when recipient records are prepared.
    """
    return (
        User.objects
        .exclude(email="")
        .order_by("id")
    )


def build_unsubscribe_url(recipient):
    """
    Build the absolute unsubscribe URL for a recipient.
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


def queue_campaign(campaign_id):
    """
    Safely queue a campaign for the Render Cron Job.
    """

    with transaction.atomic():

        campaign = MailCampaign.objects.select_for_update().get(
            pk=campaign_id
        )

        if not campaign.subject.strip():
            raise ValueError("Campaign subject cannot be empty.")

        if not campaign.message.strip():
            raise ValueError("Campaign message cannot be empty.")

        if not settings.DEFAULT_FROM_EMAIL:
            raise ValueError(
                "DEFAULT_FROM_EMAIL is not configured."
            )

        if not getattr(settings, "SITE_URL", "").strip():
            raise ValueError("SITE_URL is not configured.")

        if campaign.status == "sent":
            raise ValueError(
                "This campaign has already been sent."
            )

        if campaign.status == "sending":
            raise ValueError(
                "This campaign is already queued or processing."
            )

        # Retry failed recipients only.
        # Previously accepted emails remain untouched.
        campaign.recipients.filter(
            status="failed"
        ).update(
            status="pending",
            error_message="",
            sent_at=None,
        )

        campaign.status = "sending"
        campaign.sent_at = None

        campaign.save(
            update_fields=["status", "sent_at"]
        )

    logger.info(
        "Campaign %s queued for scheduled processing.",
        campaign.pk,
    )

    return campaign


def suppress_email(email, reason, source, error_message=""):
    """
    Permanently add an email address to the suppression list.

    Existing suppression records are preserved.
    """
    email = (email or "").strip().lower()

    if not email:
        return

    suppressed, created = SuppressedEmail.objects.get_or_create(
        email=email,
        defaults={
            "reason": reason,
            "source": source,
            "error_message": str(error_message)[:4000],
        },
    )

    if created:
        logger.warning(
            "Email %s permanently suppressed. Reason: %s. Source: %s.",
            email,
            reason,
            source,
        )


def is_permanent_invalid_recipient(error, email):
    """
    Determine whether Brevo explicitly rejected the recipient
    as invalid or nonexistent.

    Generic SMTP errors and temporary rejections are not
    treated as permanent invalid addresses.
    """

    if not isinstance(error, smtplib.SMTPRecipientsRefused):
        return False

    refused = error.recipients or {}

    refusal = None

    for refused_email, response in refused.items():
        if refused_email.lower() == email.lower():
            refusal = response
            break

    if not refusal:
        return False

    try:
        smtp_code, smtp_message = refusal
    except (TypeError, ValueError):
        return False

    if isinstance(smtp_message, bytes):
        smtp_message = smtp_message.decode(
            "utf-8",
            errors="replace",
        )

    message = str(smtp_message).lower()

    # Enhanced SMTP status codes indicating an invalid
    # or nonexistent recipient mailbox.
    if re.search(r"\b5\.1\.(0|1|3|6)\b", message):
        return True

    invalid_recipient_phrases = (
        "user unknown",
        "unknown user",
        "no such user",
        "user does not exist",
        "mailbox does not exist",
        "recipient not found",
        "invalid recipient",
        "invalid email address",
        "address does not exist",
        "mailbox name not allowed",
    )

    if any(
        phrase in message
        for phrase in invalid_recipient_phrases
    ):
        return True

    # Other SMTP rejections are not enough evidence
    # to permanently suppress an address.
    return False


def prepare_campaign_recipients(campaign):
    """
    Create recipient records automatically.

    Existing records are preserved.
    Unsubscribed and suppressed addresses are excluded.
    """

    unsubscribed_emails = {
        email.strip().lower()
        for email in UnsubscribedUser.objects.values_list(
            "email",
            flat=True,
        )
    }

    suppressed_emails = {
        email.strip().lower()
        for email in SuppressedEmail.objects.values_list(
            "email",
            flat=True,
        )
    }

    seen_emails = set()

    for user in get_campaign_recipients().iterator():

        email = (user.email or "").strip().lower()

        if not email:
            continue

        if email in seen_emails:
            continue

        seen_emails.add(email)

        if email in unsubscribed_emails:
            continue

        if email in suppressed_emails:
            continue

        recipient, created = CampaignRecipient.objects.get_or_create(
            campaign=campaign,
            email=email,
            defaults={"user": user},
        )

        if created:
            logger.info(
                "Added recipient %s to campaign %s.",
                email,
                campaign.pk,
            )

    campaign.total_recipients = campaign.recipients.count()

    campaign.save(
        update_fields=["total_recipients"]
    )


def mark_recipient_failed(recipient, error):
    """
    Save a failed sending attempt.
    """
    recipient.status = "failed"
    recipient.error_message = str(error)[:2000]
    recipient.sent_at = None

    recipient.save(
        update_fields=[
            "status",
            "error_message",
            "sent_at",
        ]
    )


def send_one_recipient(campaign, recipient):
    """
    Send one email and save its result.

    Invalid addresses are permanently suppressed.
    Temporary errors remain eligible for manual retry.
    """

    email = recipient.email.strip().lower()

    # Never send to an address that has unsubscribed.
    if UnsubscribedUser.objects.filter(
        email__iexact=email
    ).exists():

        recipient.delete()

        logger.info(
            "Skipped unsubscribed address %s for campaign %s.",
            email,
            campaign.pk,
        )

        return

    # Never send to an address already suppressed.
    if SuppressedEmail.objects.filter(
        email__iexact=email
    ).exists():

        logger.info(
            "Skipped suppressed address %s for campaign %s.",
            email,
            campaign.pk,
        )

        recipient.delete()
        return

    try:
        # Validate the address before contacting Brevo.
        validate_email(email)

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

        recipient.save(
            update_fields=[
                "status",
                "error_message",
                "sent_at",
            ]
        )

        logger.info(
            "Campaign %s: email accepted for %s.",
            campaign.pk,
            email,
        )

    except ValidationError as exc:

        suppress_email(
            email=email,
            reason="invalid_format",
            source="format_validation",
            error_message=exc,
        )

        mark_recipient_failed(recipient, exc)

        logger.warning(
            "Invalid email format suppressed: %s",
            email,
        )

    except smtplib.SMTPRecipientsRefused as exc:

        if is_permanent_invalid_recipient(exc, email):

            suppress_email(
                email=email,
                reason="invalid_recipient",
                source="smtp_rejection",
                error_message=exc,
            )

            logger.warning(
                "Brevo permanently rejected invalid recipient: %s",
                email,
            )

        mark_recipient_failed(recipient, exc)

    except Exception as exc:

        mark_recipient_failed(recipient, exc)

        logger.exception(
            "Campaign %s: failed to send to %s.",
            campaign.pk,
            email,
        )


def update_campaign_progress(campaign, finalize=False):
    """
    Update campaign counters.

    If finalize=True, mark the campaign as completed
    using its final sending statistics.
    """

    recipients = campaign.recipients.all()

    total = recipients.count()
    successful = recipients.filter(status="sent").count()
    failed = recipients.filter(status="failed").count()

    campaign.total_recipients = total
    campaign.successful_deliveries = successful
    campaign.failed_sends = failed

    update_fields = [
        "total_recipients",
        "successful_deliveries",
        "failed_sends",
    ]

    if finalize:

        campaign.sent_at = timezone.now()

        if successful > 0 and failed == 0:
            campaign.status = "sent"

        elif successful > 0 and failed > 0:
            campaign.status = "partially_sent"

        else:
            campaign.status = "failed"

        update_fields.extend([
            "status",
            "sent_at",
        ])

    campaign.save(
        update_fields=update_fields
    )

    return campaign


def _process_campaign_locked(campaign_id):
    """
    Process up to MAX_BATCHES_PER_RUN batches.

    Remaining recipients are picked up by the next
    scheduled Render Cron Job execution.
    """

    campaign = MailCampaign.objects.get(pk=campaign_id)

    if campaign.status != "sending":
        return campaign

    prepare_campaign_recipients(campaign)

    batches_processed = 0

    while batches_processed < MAX_BATCHES_PER_RUN:

        campaign.refresh_from_db()

        if campaign.status != "sending":
            return campaign

        batch = list(
            campaign.recipients
            .filter(status="pending")
            .order_by("id")[:BATCH_SIZE]
        )

        if not batch:
            break

        for recipient in batch:

            campaign.refresh_from_db()

            if campaign.status != "sending":
                return campaign

            send_one_recipient(
                campaign,
                recipient,
            )

        batches_processed += 1

    # Check whether any pending recipients remain.
    pending_exists = campaign.recipients.filter(
        status="pending"
    ).exists()

    if pending_exists:

        update_campaign_progress(campaign)

        logger.info(
            "Campaign %s paused after %s batches. "
            "Remaining recipients will be processed "
            "during the next scheduled run.",
            campaign.pk,
            batches_processed,
        )

        return campaign

    # All recipients have been processed.
    campaign = update_campaign_progress(
        campaign,
        finalize=True,
    )

    logger.info(
        "Campaign %s finished: %s accepted, %s failed.",
        campaign.pk,
        campaign.successful_deliveries,
        campaign.failed_sends,
    )

    return campaign


def process_campaign(campaign_id):
    """
    Process a campaign safely using a PostgreSQL
    advisory lock.

    If another Cron execution is already processing
    this campaign, this execution skips it.
    """

    lock_acquired = False

    try:

        with connection.cursor() as cursor:

            cursor.execute(
                "SELECT pg_try_advisory_lock(%s, %s)",
                [LOCK_NAMESPACE, int(campaign_id)],
            )

            lock_acquired = cursor.fetchone()[0]

        if not lock_acquired:

            logger.info(
                "Campaign %s is already being processed. "
                "Skipping this execution.",
                campaign_id,
            )

            return MailCampaign.objects.get(
                pk=campaign_id
            )

        return _process_campaign_locked(campaign_id)

    finally:

        if lock_acquired:

            try:
                with connection.cursor() as cursor:

                    cursor.execute(
                        "SELECT pg_advisory_unlock(%s, %s)",
                        [LOCK_NAMESPACE, int(campaign_id)],
                    )

            except Exception:

                logger.exception(
                    "Could not release advisory lock "
                    "for campaign %s.",
                    campaign_id,
                )
