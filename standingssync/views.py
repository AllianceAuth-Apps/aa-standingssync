"""Views for standingssync."""

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST
from esi.decorators import token_required
from esi.models import Token

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveAllianceInfo, EveCharacter
from allianceauth.services.hooks import get_extension_logger

from standingssync import tasks
from standingssync.app_settings import (
    STANDINGSSYNC_ADD_WAR_TARGETS,
    STANDINGSSYNC_CHAR_MIN_STANDING,
    STANDINGSSYNC_REPLACE_CONTACTS,
    STANDINGSSYNC_WAR_TARGETS_LABEL_NAME,
)
from standingssync.constants import MAX_CHARACTER_CONTACTS
from standingssync.models import EveWar, SyncedCharacter, SyncManager

logger = get_extension_logger(__name__)

MY_DATETIME_FORMAT = "Y-M-d H:i"


def common_context(ctx: dict) -> dict:
    """Return common context used by several views."""
    result = {
        "DATEFORMAT": MY_DATETIME_FORMAT,
        "STANDINGSSYNC_ADD_WAR_TARGETS": STANDINGSSYNC_ADD_WAR_TARGETS,
        "STANDINGSSYNC_REPLACE_CONTACTS": STANDINGSSYNC_REPLACE_CONTACTS,
    }
    result.update(ctx)
    return result


@login_required
@permission_required("standingssync.add_syncedcharacter")
def index(request):  # noqa: ARG001
    """Render index page."""
    return redirect("standingssync:characters")


def _alliance_row(sync_manager: SyncManager) -> dict:
    contacts = sync_manager.filtered_contacts()
    contacts_count = (
        contacts.filter(is_war_target=False).count()
        if STANDINGSSYNC_REPLACE_CONTACTS
        else 0
    )
    war_targets_count = (
        contacts.filter(is_war_target=True).count()
        if STANDINGSSYNC_ADD_WAR_TARGETS
        else 0
    )
    return {
        "manager_pk": sync_manager.pk,
        "name": sync_manager.alliance.alliance_name,
        "logo_url": sync_manager.alliance.logo_url,
        "contacts_count": contacts_count,
        "war_targets_count": war_targets_count,
        "overflow": contacts_count + war_targets_count > MAX_CHARACTER_CONTACTS,
    }


def _synced_character_row(synced_character: SyncedCharacter) -> dict:
    character = synced_character.character
    organization = str(character.corporation_name)
    if character.alliance_ticker:
        organization += f" [{character.alliance_ticker}]"

    errors = []
    if not STANDINGSSYNC_ADD_WAR_TARGETS and not STANDINGSSYNC_REPLACE_CONTACTS:
        errors.append("No sync feature enabled")
    if not synced_character.is_sync_fresh:
        errors.append("Sync is outdated")
    if (
        STANDINGSSYNC_ADD_WAR_TARGETS
        and synced_character.has_war_targets_label is False
    ):
        errors.append(
            f"Please create a contact label with the name: "
            f"{STANDINGSSYNC_WAR_TARGETS_LABEL_NAME}"
        )
    return {
        "name": character.character_name,
        "portrait_url": character.portrait_url,
        "organization": organization,
        "alliance": synced_character.manager.alliance.alliance_name,
        "errors": errors,
        "pk": synced_character.pk,
    }


@login_required
@permission_required("standingssync.add_syncedcharacter")
def characters(request):
    """Render main page."""
    sync_managers = (
        SyncManager.objects.filter_for_user(request.user)
        .select_related("alliance")
        .order_by("alliance__alliance_name")
    )
    synced_characters = SyncedCharacter.objects.filter(
        character_ownership__user=request.user
    ).select_related("character_ownership__character", "manager__alliance")

    context = {
        "page_title": _("My Characters"),
        "alliances": [_alliance_row(obj) for obj in sync_managers],
        "synced_characters": [_synced_character_row(obj) for obj in synced_characters],
        "war_targets_label_name": STANDINGSSYNC_WAR_TARGETS_LABEL_NAME,
    }

    return render(request, "standingssync/characters.html", common_context(context))


@login_required
@permission_required("standingssync.add_syncmanager")
@token_required(SyncManager.get_esi_scopes())  # type: ignore
def add_alliance_manager(request, token: Token):
    """Add or update sync manager for an alliance."""
    token_char = get_object_or_404(EveCharacter, character_id=token.character_id)
    if not token_char.alliance_id:
        messages.warning(
            request,
            f"Can not add {token_char}, because it is not a member of any alliance.",
        )
    else:
        character_ownership = get_object_or_404(
            CharacterOwnership, user=request.user, character=token_char
        )
        try:
            alliance = EveAllianceInfo.objects.get(alliance_id=token_char.alliance_id)
        except EveAllianceInfo.DoesNotExist:
            alliance = EveAllianceInfo.objects.create_alliance(token_char.alliance_id)
            alliance.save()
        sync_manager, _ = SyncManager.objects.update_or_create(
            alliance=alliance, defaults={"character_ownership": character_ownership}
        )
        tasks.run_manager_sync.delay(sync_manager.pk)
        messages.success(
            request,
            f"{sync_manager.character.character_name} "
            f"set as alliance character for {alliance.alliance_name}. "
            "Started syncing of alliance contacts. ",
        )
    return redirect("standingssync:index")


@login_required
@permission_required("standingssync.add_syncedcharacter")
@token_required(scopes=SyncedCharacter.get_esi_scopes())  # type: ignore
def add_character(request, token: Token, manager_pk: int):
    """Add character to receive contacts of an alliance."""
    sync_manager = (
        SyncManager.objects.filter_for_user(request.user).filter(pk=manager_pk).first()
    )
    if not sync_manager:
        messages.warning(
            request,
            "Can not add a character, because sync is not configured for this "
            "alliance or none of your characters is a member of it.",
        )
        return redirect("standingssync:characters")

    token_char = get_object_or_404(EveCharacter, character_id=token.character_id)
    character_ownership = get_object_or_404(
        CharacterOwnership, user=request.user, character=token_char
    )
    obstacle = _find_obstacle_for_sync(sync_manager, character_ownership)
    if obstacle:
        messages.warning(request, obstacle)
        return redirect("standingssync:characters")

    sync_character, _ = SyncedCharacter.objects.update_or_create(
        character_ownership=character_ownership, defaults={"manager": sync_manager}
    )
    tasks.run_character_sync.delay(sync_character.pk)
    messages.success(
        request, f"Sync with {sync_manager} activated for {token_char.character_name}!"
    )
    return redirect("standingssync:characters")


def _find_obstacle_for_sync(
    sync_manager: SyncManager, character_ownership: CharacterOwnership
) -> str | None:
    """Return why a character can not sync with an alliance or None if it can."""
    character = character_ownership.character
    if character.alliance_id == sync_manager.alliance.alliance_id:
        return (
            "Adding alliance members does not make much sense, "
            "since they already have access to alliance contacts."
        )

    existing = (
        SyncedCharacter.objects.filter(character_ownership=character_ownership)
        .select_related("manager__alliance")
        .first()
    )
    if existing and existing.manager != sync_manager:
        return (
            f"Can not activate sync for your character {character.character_name}, "
            f"because it is already syncing with {existing.manager}. "
            "Please first remove it from sync and then try again."
        )

    eff_standing = sync_manager.effective_standing_with_character(character)
    if eff_standing < STANDINGSSYNC_CHAR_MIN_STANDING:
        return (
            f"Can not activate sync for your character {character.character_name}, "
            f"because it does not have blue standing with {sync_manager}. "
            f"The standing value is: {eff_standing:.1f}. "
            "Please first obtain blue standing for your character and then try again."
        )

    return None


@login_required
@permission_required("standingssync.add_syncedcharacter")
@require_POST
def remove_character(request, alt_pk):
    """remove character from receiving alliance contacts"""
    alt = get_object_or_404(
        SyncedCharacter, pk=alt_pk, character_ownership__user=request.user
    )
    alt_name = alt.character_ownership.character.character_name
    alt.delete()
    messages.success(
        request,
        f"Sync deactivated for {alt_name}. "
        "Synced contacts stay on your character. "
        "Please remove them in game if you no longer need them.",
    )
    return redirect("standingssync:characters")


def _fetch_organization_ids(user: User) -> set[int]:
    """Return IDs of all alliances and corporations the user has a character in."""
    ids = user.character_ownerships.values_list(
        "character__alliance_id", "character__corporation_id"
    )
    return {
        organization_id for row in ids for organization_id in row if organization_id
    }


def _war_row(war: EveWar, organization_ids: set[int]) -> dict:
    return {
        "started": war.started,
        "finished": war.finished,
        "aggressor": war.aggressor,
        "defender": war.defender,
        # own organizations first, because wars can have many allies
        "allies": sorted(
            war.allies.all(), key=lambda o: (o.id not in organization_ids, o.name)
        ),
        "state": war.state,
        "is_active": war.is_active,
    }


@login_required
@permission_required("standingssync.add_syncedcharacter")
def wars(request):
    """Render wars page."""
    organization_ids = _fetch_organization_ids(request.user)
    query = (
        EveWar.objects.current_wars()
        .participant_wars(organization_ids)
        .prefetch_related("allies")
        .select_related("aggressor", "defender")
        .annotate_state()
        .annotate_is_active()
        .order_by("-started")
    )
    all_wars = [_war_row(war, organization_ids) for war in query]
    context = {
        "page_title": _("Current Wars"),
        "wars": all_wars,
        "organization_ids": organization_ids,
        "active_wars_count": sum(1 for obj in all_wars if obj["is_active"]),
        "pending_wars_count": sum(
            1 for obj in all_wars if obj["state"] == EveWar.State.PENDING
        ),
        "State": EveWar.State,
        "has_loaded_wars": EveWar.objects.non_empty().exists(),
    }

    return render(request, "standingssync/wars.html", common_context(context))


@login_required
@staff_member_required
def admin_update_wars(request):
    """Start updating eve wars."""
    wars_count = EveWar.objects.count()
    tasks.sync_all_wars.delay()
    messages.info(
        request,
        (
            f"Started updating approx. {wars_count:,} wars from ESI in the background. "
            "This can take a minute."
        ),
    )
    return redirect("admin:standingssync_evewar_changelist")
