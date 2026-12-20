
import uuid

from django.db import migrations


def populate_unsubscribe_tokens(apps, schema_editor):
    CampaignRecipient = apps.get_model(
        "mailcampaigns",
        "CampaignRecipient",
    )

    for recipient in CampaignRecipient.objects.all().iterator():
        recipient.unsubscribe_token = uuid.uuid4()
        recipient.save(update_fields=["unsubscribe_token"])


class Migration(migrations.Migration):

    dependencies = [
        ("mailcampaigns", "0003_campaignrecipient_unsubscribe_token_unsubscribeduser_and_more"),
    ]

    operations = [
        migrations.RunPython(
            populate_unsubscribe_tokens,
            migrations.RunPython.noop,
        ),
    ]
