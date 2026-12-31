"""Managers for standingssync."""

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any, NamedTuple

from django.contrib.auth.models import User
from django.db import models
from django.db.models import Case, Max, Q, Value, When
from django.utils.timezone import now
from eveuniverse.models import EveEntity

from allianceauth.eveonline.models import EveAllianceInfo
from allianceauth.services.hooks import get_extension_logger

from standingssync.core import esi_api
from standingssync.helpers import fetch_organization_ids

logger = get_extension_logger(__name__)


class EveContactQuerySet(models.QuerySet):  # noqa: D101
    def grouped_by_standing(self) -> dict[int, Any]:
        """Group alliance contacts by standing and convert into sorted dict."""
        contacts_by_standing = defaultdict(set)
        for contact in self.all():
            contacts_by_standing[contact.standing].add(contact)
        return dict(sorted(contacts_by_standing.items()))

    def apply_filters(self) -> models.QuerySet:
        """Remove contacts excluded by the filters of their manager.

        War targets are never removed.
        """
        is_excluded = (
            Q(manager__exclude_positive_standings=True, standing__gt=0)
            | Q(manager__exclude_negative_standings=True, standing__lt=0)
            | Q(
                manager__exclude_character_contacts=True,
                eve_entity__category=EveEntity.CATEGORY_CHARACTER,
            )
        )
        return self.filter(Q(is_war_target=True) | ~is_excluded)


class EveContactManagerBase(models.Manager):  # noqa: D101
    pass


EveContactManager = EveContactManagerBase.from_queryset(EveContactQuerySet)


class EveWarQuerySet(models.QuerySet):  # noqa: D101
    def annotate_state(self) -> models.QuerySet:
        """Add state field to queryset."""
        from standingssync.models import EveWar

        return self.annotate(
            state=Case(
                When(started__gt=now(), then=Value(EveWar.State.PENDING.value)),
                When(
                    started__lte=now(),
                    finished__isnull=True,
                    then=Value(EveWar.State.ONGOING.value),
                ),
                When(
                    started__lte=now(),
                    finished__gt=now(),
                    retracted__isnull=False,
                    then=Value(EveWar.State.RETRACTED.value),
                ),
                When(
                    started__lte=now(),
                    finished__gt=now(),
                    retracted__isnull=True,
                    then=Value(EveWar.State.CONCLUDING.value),
                ),
                When(
                    finished__isnull=False,
                    then=Value(EveWar.State.FINISHED.value),
                ),
                default=Value(EveWar.State.UNKNOWN.value),
            )
        )

    def annotate_is_active(self) -> models.QuerySet:
        """Add is_active field to queryset. Requires prior annotation of state."""
        return self.annotate(
            is_active=Case(
                When(state__in=self.model.State.active_states(), then=Value(True)),
                default=Value(False),
            )
        )

    def current_wars(self) -> models.QuerySet:
        """Add filter for current wars.

        This includes wars that are about to start,
        active wars and wars that ended recently.
        """
        cutoff = now() - dt.timedelta(hours=24)
        qs = self.filter(declared__lt=now())
        return (
            qs.filter(finished__gt=cutoff) | qs.filter(finished__isnull=True)
        ).distinct()

    def active_wars(self) -> models.QuerySet:
        """Add filter for active wars."""
        qs = self.filter(
            Q(started__lt=now()) & (Q(finished__gt=now()) | Q(finished__isnull=True))
        ).distinct()
        return qs

    def pending_wars(self) -> models.QuerySet:
        """Add filter for wars that are declared, but have not started yet."""
        return self.filter(
            Q(started__gt=now()) & (Q(finished__gt=now()) | Q(finished__isnull=True))
        )

    def alliance_wars(self, alliance: EveAllianceInfo) -> models.QuerySet:
        """Include wars where a given alliance is participating only."""
        return self.participant_wars([alliance.alliance_id])

    def participant_wars(self, entity_ids: Iterable[int]) -> models.QuerySet:
        """Include wars where any of the given entities is participating only."""
        return self.filter(
            Q(aggressor_id__in=entity_ids)
            | Q(defender_id__in=entity_ids)
            | Q(allies__id__in=entity_ids)
        ).distinct()

    def needs_update(self) -> models.QuerySet:
        """Filter for wars that need to be updated."""
        threshold = now() - dt.timedelta(hours=1)
        qs = self.filter(
            Q(finished__isnull=True)
            & (
                Q(aggressor__isnull=True)  # empty wars
                | Q(last_modified__lt=threshold)  # stale active war
            )
        ).distinct()
        return qs

    def non_empty(self) -> models.QuerySet:
        """Filter non-empty war objects."""
        return self.filter(
            aggressor__isnull=False, declared__isnull=False, defender__isnull=False
        )

    def empty(self) -> models.QuerySet:
        """Filter empty war objects."""
        return self.filter(
            Q(aggressor__isnull=True)
            | Q(declared__isnull=True)
            | Q(defender__isnull=True)
        )


class WarCounts(NamedTuple):
    """Number of wars which have not finished yet."""

    active: int
    pending: int

    @property
    def total(self) -> int:
        """Return number of active and pending wars."""
        return self.active + self.pending


class EveWarManagerBase(models.Manager):  # noqa: D101
    def count_for_user(self, user: User) -> WarCounts:
        """Count wars involving any alliance or corporation of the user."""
        from standingssync.models import EveWar

        states = Counter(
            state
            for _, state in self.current_wars()
            .participant_wars(fetch_organization_ids(user))
            .annotate_state()
            .values_list("id", "state")
        )
        return WarCounts(
            active=sum(states[state] for state in EveWar.State.active_states()),
            pending=states[EveWar.State.PENDING],
        )

    def alliance_war_targets(
        self, alliance: EveAllianceInfo
    ) -> models.QuerySet[EveEntity]:
        """Identify current war targets of an alliance."""
        war_target_ids = self._war_target_ids(
            alliance, self.alliance_wars(alliance).active_wars()
        )
        return EveEntity.objects.filter(id__in=war_target_ids)

    def alliance_pending_war_targets(
        self, alliance: EveAllianceInfo
    ) -> models.QuerySet[EveEntity]:
        """Identify war targets of an alliance, which are in pending wars only."""
        wars = self.alliance_wars(alliance)
        pending_ids = self._war_target_ids(alliance, wars.pending_wars())
        active_ids = self._war_target_ids(alliance, wars.active_wars())
        return EveEntity.objects.filter(id__in=pending_ids - active_ids)

    @staticmethod
    def _war_target_ids(alliance: EveAllianceInfo, wars: models.QuerySet) -> set[int]:
        """Return IDs of all opponents of an alliance in the given wars."""
        war_target_ids = set()
        for war in wars:
            # case 1 alliance is aggressor
            if war.aggressor_id == alliance.alliance_id:
                war_target_ids.add(war.defender_id)
                war_target_ids |= set(war.allies.values_list("id", flat=True))

            # case 2 alliance is defender
            if war.defender_id == alliance.alliance_id:
                war_target_ids.add(war.aggressor_id)

            # case 3 alliance is ally
            if war.allies.filter(id=alliance.alliance_id).exists():
                war_target_ids.add(war.aggressor_id)

        return war_target_ids

    def sync_known_wars(self):
        """Synchronizes which wars are known. Wars are known if they have an ID."""
        from standingssync.models import EveWar

        min_war_id = self.aggregate(Max("id", default=0)).get("id__max") or 0
        war_ids = esi_api.fetch_war_ids(min_war_id)
        known_ids = set(self.values_list("id", flat=True))
        unknown_ids = war_ids - known_ids
        if not unknown_ids:
            logger.info("No new wars")
            return

        wars = (EveWar(id=war_id) for war_id in unknown_ids)
        EveWar.objects.bulk_create(wars, batch_size=500, ignore_conflicts=True)
        logger.info("Created %d new wars", len(unknown_ids))

    def updated_percentage(self) -> float:
        """Return the percentage of updated wars. Will return 0 when there are no wars."""
        total = self.count()
        if not total:
            return 0
        updated = self.non_empty().count()
        return updated / total


EveWarManager = EveWarManagerBase.from_queryset(EveWarQuerySet)


class SyncManagerManager(models.Manager):  # noqa: D101
    def filter_for_user(self, user: User) -> models.QuerySet:
        """Filter sync managers of alliances the user has a character in."""
        alliance_ids = user.character_ownerships.filter(
            character__alliance_id__isnull=False
        ).values("character__alliance_id")
        return self.filter(alliance__alliance_id__in=alliance_ids)
