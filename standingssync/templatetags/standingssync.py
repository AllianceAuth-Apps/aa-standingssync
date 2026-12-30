"""Template tags for standingssync."""

from collections.abc import Container

from django import template
from eveuniverse.core import zkillboard
from eveuniverse.models import EveEntity

from standingssync.models import EveWar

register = template.Library()


@register.inclusion_tag("standingssync/partial/war_participant.html")
def war_participant(
    obj: EveEntity, icon_size=None, own_ids: Container[int] = ()
) -> dict:
    """Render war participant with icon, name and link to ZKB.

    Participants with an ID in own_ids are highlighted as belonging to the user.
    """
    context = {"has_data": False, "icon_size": icon_size or 20}
    try:
        category = obj.category
    except AttributeError:
        return context

    if not category:
        return context

    if obj.is_alliance:
        profile_url = zkillboard.alliance_url(obj.id)
    elif obj.is_corporation:
        profile_url = zkillboard.corporation_url(obj.id)
    else:
        profile_url = ""
    context.update(
        {
            "has_data": True,
            "is_own": obj.id in own_ids,
            "name": obj.name,
            "profile_url": profile_url,
            "icon_url": obj.icon_url(32),
        }
    )
    return context


@register.inclusion_tag("standingssync/partial/war_state_icon.html")
def war_state_icon(state: str) -> dict:
    """Render icon for the state of a war."""
    if state == EveWar.State.PENDING:
        return {"icon": "fa-pause text-warning", "title": "pending"}

    if state == EveWar.State.FINISHED:
        return {"icon": "fa-stop text-success", "title": "finished"}

    return {"icon": "fa-play text-danger", "title": "active"}
