"""Command to load wars for Standings Sync."""

from django.core.management.base import BaseCommand

from standingssync import tasks


class Command(BaseCommand):
    """Load all current wars from ESI."""

    help = "Load all current wars from ESI, e.g. after the installation of this app"

    def handle(self, *args, **options):  # noqa: D102
        tasks.sync_all_wars.delay()
        self.stdout.write(
            self.style.SUCCESS(
                "Started loading wars from ESI in the background. "
                "This should take a few minutes."
            )
        )
