
from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.template.loader import render_to_string
from django.utils import timezone

from .models import (
    MailCampaign,
    CampaignRecipient,
    CampaignSubscription,
)


class CampaignRecipientInline(admin.TabularInline):
    model = CampaignRecipient
    extra = 0
    can_delete = False

    fields = (
        "email",
        "status",
        "error_message",
        "sent_at",
    )

    readonly_fields = fields
    show_change_link = True


@admin.register(MailCampaign)
class MailCampaignAdmin(admin.ModelAdmin):

    change_form_template = (
        "admin/mailcampaigns/mailcampaign/change_form.html"
    )

    inlines = [CampaignRecipientInline]

    list_display = (
        "subject",
        "status_display",
        "total_recipients",
        "successful_deliveries",
        "failed_sends",
        "created_at",
        "sent_at",
        "campaign_actions",
    )

    list_filter = (
        "status",
        "created_at",
        "sent_at",
    )

    search_fields = (
        "subject",
        "message",
    )

    readonly_fields = (
        "status",
        "total_recipients",
        "successful_deliveries",
        "failed_sends",
        "created_by",
        "created_at",
        "sent_at",
    )

    fields = (
        "subject",
        "message",
        "status",
        "total_recipients",
        "successful_deliveries",
        "failed_sends",
        "created_by",
        "created_at",
        "sent_at",
    )

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/preview/",
                self.admin_site.admin_view(self.preview_view),
                name="mailcampaigns_mailcampaign_preview",
            ),
            path(
                "<path:object_id>/send/",
                self.admin_site.admin_view(self.send_view),
                name="mailcampaigns_mailcampaign_send",
            ),
        ]

        return custom_urls + super().get_urls()

    def campaign_actions(self, obj):
        preview_url = reverse(
            "admin:mailcampaigns_mailcampaign_preview",
            args=[obj.pk],
        )

        send_url = reverse(
            "admin:mailcampaigns_mailcampaign_send",
            args=[obj.pk],
        )

        return format_html(
            '<a class="button" href="{}">Preview</a> '
            '<a class="button" href="{}">Send</a>',
            preview_url,
            send_url,
        )

    campaign_actions.short_description = "Actions"

    def status_display(self, obj):
        colors = {
            "draft": "#64748b",
            "sending": "#2563eb",
            "sent": "#16a34a",
            "partially_sent": "#d97706",
            "failed": "#dc2626",
        }

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            colors.get(obj.status, "#64748b"),
            obj.get_status_display(),
        )

    status_display.short_description = "Status"

    def save_model(self, request, obj, form, change):
        if not change and request.user.is_authenticated:
            obj.created_by = request.user

        super().save_model(request, obj, form, change)

    def preview_view(self, request, object_id):
        campaign = get_object_or_404(
            MailCampaign,
            pk=object_id,
        )

        if not self.has_change_permission(request, campaign):
            self.message_user(
                request,
                "You do not have permission to preview this campaign.",
                level=messages.ERROR,
            )

            return redirect(
                "admin:mailcampaigns_mailcampaign_changelist"
            )

        context = {
            "subject": campaign.subject,
            "message": campaign.message,
            "unsubscribe_url": "#preview-unsubscribe-link",
            "current_year": timezone.now().year,
        }

        email_html = render_to_string(
            "mailcampaigns/emails/campaign.html",
            context,
        )

        return render(
            request,
            "admin/mailcampaigns/preview.html",
            {
                "campaign": campaign,
                "email_html": email_html,
                "opts": self.model._meta,
                "title": "Preview Campaign",
            },
        )

    def send_view(self, request, object_id):
        campaign = get_object_or_404(
            MailCampaign,
            pk=object_id,
        )

        if not self.has_change_permission(request, campaign):
            self.message_user(
                request,
                "You do not have permission to send this campaign.",
                level=messages.ERROR,
            )

            return redirect(
                "admin:mailcampaigns_mailcampaign_changelist"
            )

        if request.method == "POST":

            if campaign.status in ("sending", "sent"):
                self.message_user(
                    request,
                    "This campaign is already being processed or has been sent.",
                    level=messages.WARNING,
                )

                return redirect(
                    "admin:mailcampaigns_mailcampaign_change",
                    object_id,
                )

            from .services import send_campaign

            try:
                send_campaign(campaign.pk)

                campaign.refresh_from_db()

                self.message_user(
                    request,
                    (
                        f"Campaign finished. "
                        f"{campaign.successful_deliveries} accepted by "
                        f"the email server; "
                        f"{campaign.failed_sends} failed."
                    ),
                    level=messages.SUCCESS,
                )

            except Exception as exc:
                self.message_user(
                    request,
                    f"Campaign could not be sent: {exc}",
                    level=messages.ERROR,
                )

            return redirect(
                "admin:mailcampaigns_mailcampaign_change",
                object_id,
            )

        return render(
            request,
            "admin/mailcampaigns/send_confirmation.html",
            {
                "campaign": campaign,
                "opts": self.model._meta,
                "title": "Confirm Campaign",
            },
        )


@admin.register(CampaignSubscription)
class CampaignSubscriptionAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "is_subscribed",
        "subscribed_at",
        "unsubscribed_at",
    )

    list_filter = (
        "is_subscribed",
        "subscribed_at",
    )

    search_fields = (
        "user__email",
        "user__username",
    )

    readonly_fields = (
        "unsubscribe_token",
        "subscribed_at",
        "unsubscribed_at",
    )


@admin.register(CampaignRecipient)
class CampaignRecipientAdmin(admin.ModelAdmin):

    list_display = (
        "email",
        "campaign",
        "status",
        "sent_at",
    )

    list_filter = (
        "status",
        "created_at",
    )

    search_fields = (
        "email",
        "campaign__subject",
    )

    readonly_fields = (
        "campaign",
        "user",
        "email",
        "status",
        "error_message",
        "sent_at",
        "created_at",
    )
