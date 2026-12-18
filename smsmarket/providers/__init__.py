
from django.conf import settings

from .darasms import DaraSmsProvider
from .instantnums import InstantNumsProvider


_PROVIDERS = {
    # New provider identifier
    'darasms': DaraSmsProvider,

    # Backward compatibility for existing settings and references
    'daisysms': DaraSmsProvider,

    'instantnums': InstantNumsProvider,
}


def get_provider(name=None):
    name = name or getattr(settings, 'SMS_PROVIDER', 'darasms')

    if name not in _PROVIDERS:
        raise ValueError(f'Unknown SMS provider: {name}')

    return _PROVIDERS[name]()
