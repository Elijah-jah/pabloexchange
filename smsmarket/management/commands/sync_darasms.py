
from django.core.management.base import BaseCommand

from countries.models import Country
from pricing.models import Pricing, PricingConfiguration
from smsmarket.models import Service
from smsmarket.providers import get_provider


class Command(BaseCommand):
    help = "Sync DaraSMS (USA) catalog + prices — ONE API call."

    def handle(self, *args, **options):
        provider_name = 'darasms'
        provider = get_provider(provider_name)

        config = PricingConfiguration.objects.first()

        if not config:
            self.stdout.write(
                self.style.ERROR(
                    'Create a PricingConfiguration row first (admin).'
                )
            )
            return

        country, _ = Country.objects.get_or_create(
            code='US',
            defaults={'name': 'United States'}
        )

        # One bulk API call to DaraSMS.
        catalog = provider.get_all_prices(country=187)

        self.stdout.write(
            f'DaraSMS returned {len(catalog)} services'
        )

        created = updated = unavailable = 0

        for code, info in catalog.items():
            service, _ = Service.objects.get_or_create(
                provider=provider_name,
                code=code,
                defaults={
                    'name': provider.service_display_name(code),
                    'is_active': True,
                }
            )

            cost = float(
                info.get('cost', info.get('price', 0)) or 0
            )

            count = int(
                info.get('count', info.get('available', 0)) or 0
            )

            sell = config.price_for(cost)

            available = count > 0 and cost > 0

            pricing, was_created = Pricing.objects.get_or_create(
                provider=provider_name,
                service=service,
                country=country,
                defaults={
                    'cost_usd': cost,
                    'sell_price': sell,
                    'is_available': available,
                }
            )

            if was_created:
                created += 1

            else:
                pricing.cost_usd = cost
                pricing.sell_price = sell
                pricing.is_available = available

                pricing.save(
                    update_fields=[
                        'cost_usd',
                        'sell_price',
                        'is_available',
                    ]
                )

                updated += 1

            if not available:
                unavailable += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Done: {created} created, '
                f'{updated} updated, '
                f'{unavailable} out of stock'
            )
        )
