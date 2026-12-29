"""Hooks for integrating standingssync with Alliance Auth."""

from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.services.hooks import MenuItemHook, UrlHook

from standingssync import __title__, urls


class StandingsSyncMenuItem(MenuItemHook):
    """This class ensures only authorized users will see the menu entry"""

    def __init__(self):  # noqa: D107
        # setup menu entry for sidebar
        MenuItemHook.__init__(
            self,
            _(__title__),
            "fas fa-sync-alt",
            "standingssync:characters",
            navactive=["standingssync:characters"],
        )

    def render(self, request):  # noqa: D102
        if request.user.has_perm("standingssync.add_syncedcharacter"):
            return MenuItemHook.render(self, request)
        return ""


@hooks.register("menu_item_hook")
def register_menu():  # noqa: D103
    return StandingsSyncMenuItem()


@hooks.register("url_hook")
def register_urls():  # noqa: D103
    return UrlHook(urls, "standingssync", r"^standingssync/")
