
from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from .models import (
    MailCampaign,
    UnsubscribedUser,
    SuppressedEmail,
)


@admin.register(MailCampaign)
class MailCampaignAdmin(admin.ModelAdmin):

    add_form_template = (
        "admin/mailcampaigns/mailcampaign/add_form.html"
    )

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

    search_fields = ("subject", "message")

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
                "<path:object_id>/send/",
                self.admin_site.admin_view(self.send_view),
                name="mailcampaigns_mailcampaign_send",
            ),
        ]

        return custom_urls + super().get_urls()

    @admin.display(description="Actions")
    def campaign_actions(self, obj):

        if obj.status == "sent":
            return format_html(
                '<span style="color:green;font-weight:600;">{}</span>',
                "Sent",
            )

        if obj.status == "sending":
            return format_html(
                '<span style="color:#2563eb;font-weight:600;">{}</span>',
                "Processing",
            )

        send_url = reverse(
            "admin:mailcampaigns_mailcampaign_send",
            args=[obj.pk],
        )

        return format_html(
            '<a class="button" href="{}">Send</a>',
            send_url,
        )

    @admin.display(description="Status")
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

    def save_model(self, request, obj, form, change):

        if not change and request.user.is_authenticated:
            obj.created_by = request.user

        super().save_model(request, obj, form, change)

    def response_add(self, request, obj, post_url_continue=None):

        if "_send_campaign" in request.POST:
            return redirect(
                "admin:mailcampaigns_mailcampaign_send",
                obj.pk,
            )

        return super().response_add(
            request,
            obj,
            post_url_continue,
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

            from .services import queue_campaign

            try:
                queue_campaign(campaign.pk)

                self.message_user(
                    request,
                    "Campaign successfully queued. "
                    "It will be processed by the scheduled job.",
                    level=messages.SUCCESS,
                )

            except Exception as exc:
                self.message_user(
                    request,
                    f"Campaign could not be queued: {exc}",
                    level=messages.ERROR,
                )

            return redirect(
                "admin:mailcampaigns_mailcampaign_change",
                object_id,
            )

        if campaign.status in ("sending", "sent"):

            self.message_user(
                request,
                "This campaign is already processing or has been sent.",
                level=messages.WARNING,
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


@admin.register(UnsubscribedUser)
class UnsubscribedUserAdmin(admin.ModelAdmin):

    list_display = (
        "email",
        "user",
        "unsubscribed_at",
    )

    search_fields = (
        "email",
        "user__username",
    )

    list_filter = ("unsubscribed_at",)

    readonly_fields = (
        "user",
        "email",
        "unsubscribe_token",
        "unsubscribed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SuppressedEmail)
class SuppressedEmailAdmin(admin.ModelAdmin):

    list_display = (
        "email",
        "reason",
        "source",
        "created_at",
    )

    list_filter = (
        "reason",
        "source",
        "created_at",
    )

    search_fields = (
        "email",
        "error_message",
    )

    readonly_fields = (
        "email",
        "reason",
        "source",
        "error_message",
        "created_at",
    )

    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
