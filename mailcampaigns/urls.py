
from django.urls import path

from . import views

app_name = "mailcampaigns"

urlpatterns = [
    path(
        "unsubscribe/<uuid:token>/",
        views.unsubscribe,
        name="unsubscribe",
    ),
]
