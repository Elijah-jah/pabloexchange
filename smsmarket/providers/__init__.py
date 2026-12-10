from django.conf import settings

from .daisysms import DaisySmsProvider
from .instantnums import InstantNumsProvider


_PROVIDERS = {
    'daisysms': DaisySmsProvider,
    'instantnums': InstantNumsProvider,
}


def get_provider(name=None):
    name = name or getattr(settings, 'SMS_PROVIDER', 'daisysms')

    if name not in _PROVIDERS:
        raise ValueError(f'Unknown SMS provider: {name}')

    return _PROVIDERS[name]()