
import logging

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from mailcampaigns.models import MailCampaign
from mailcampaigns.services import process_campaign

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process queued PabloExchange email campaigns."

    def handle(self, *args, **options):

        self.stdout.write("Checking for queued campaigns...")

        close_old_connections()

        try:
            campaign_ids = list(
                MailCampaign.objects
                .filter(status="sending")
                .order_by("created_at")
                .values_list("id", flat=True)
            )

            if not campaign_ids:
                self.stdout.write("No campaigns awaiting processing.")
                return

            for campaign_id in campaign_ids:
                close_old_connections()

                try:
                    self.stdout.write(
                        f"Processing campaign {campaign_id}..."
                    )

                    process_campaign(campaign_id)

                    self.stdout.write(
                        self.style.SUCCESS(
                            f"Campaign {campaign_id} processing finished."
                        )
                    )

                except Exception:
                    logger.exception(
                        "Campaign %s encountered an error.",
                        campaign_id,
                    )

                    self.stderr.write(
                        self.style.ERROR(
                            f"Campaign {campaign_id} encountered an error."
                        )
                    )

                finally:
                    close_old_connections()

        finally:
            close_old_connections()

        self.stdout.write("Campaign processing check completed.")
