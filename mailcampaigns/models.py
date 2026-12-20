
import uuid

from django.conf import settings
from django.db import models


class MailCampaign(models.Model):

    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("sending", "Sending"),
        ("sent", "Sent"),
        ("partially_sent", "Partially Sent"),
        ("failed", "Failed"),
    )

    subject = models.CharField(max_length=255)

    message = models.TextField(
        help_text="Write the email message that recipients will receive."
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
    )

    total_recipients = models.PositiveIntegerField(default=0)
    successful_deliveries = models.PositiveIntegerField(default=0)
    failed_sends = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mail_campaigns",
    )

    def __str__(self):
        return self.subject

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Mail Campaign"
        verbose_name_plural = "Mail Campaigns"


class CampaignRecipient(models.Model):

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("sent", "Accepted by Email Server"),
        ("failed", "Failed"),
    )

    campaign = models.ForeignKey(
        MailCampaign,
        on_delete=models.CASCADE,
        related_name="recipients",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    email = models.EmailField()

    unsubscribe_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )

    error_message = models.TextField(blank=True)

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "email"],
                name="unique_campaign_recipient_email",
            )
        ]

    def __str__(self):
        return f"{self.email} - {self.campaign.subject}"


class UnsubscribedUser(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaign_unsubscriptions",
    )

    email = models.EmailField(unique=True)

    unsubscribe_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    unsubscribed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email

    class Meta:
        ordering = ["-unsubscribed_at"]
        verbose_name = "Unsubscribed User"
        verbose_name_plural = "Unsubscribed Users"


class SuppressedEmail(models.Model):

    REASON_CHOICES = (
        ("invalid_format", "Invalid Email Format"),
        ("invalid_recipient", "Invalid or Nonexistent Recipient"),
    )

    SOURCE_CHOICES = (
        ("format_validation", "Email Format Validation"),
        ("smtp_rejection", "SMTP Recipient Rejection"),
    )

    email = models.EmailField(unique=True)

    reason = models.CharField(
        max_length=30,
        choices=REASON_CHOICES,
    )

    source = models.CharField(
        max_length=30,
        choices=SOURCE_CHOICES,
    )

    error_message = models.TextField(
        blank=True,
        help_text="The error returned when the address was rejected.",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Suppressed Email"
        verbose_name_plural = "Suppressed Emails"
