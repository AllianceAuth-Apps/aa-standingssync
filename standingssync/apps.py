"""App configuration for standingssync."""

from django.apps import AppConfig


class SyncAltContactsConfig(AppConfig):  # noqa: D101
    name = "standingssync"
    label = "standingssync"
    verbose_name = "Standings Sync"
