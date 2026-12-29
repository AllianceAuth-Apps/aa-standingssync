"""App configuration for standingssync."""

from django.apps import AppConfig

from standingssync import __version__


class SyncAltContactsConfig(AppConfig):  # noqa: D101
    name = "standingssync"
    label = "standingssync"
    verbose_name = f"Standings Sync v{__version__}"
