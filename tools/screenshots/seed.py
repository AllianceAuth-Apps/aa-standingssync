"""Create the fake data for the screenshots. Started by run.sh."""

# ruff: noqa: E402

import datetime as dt

import django

django.setup()

from shot_session import save_session

from django.utils.timezone import now
from eveuniverse.models import EveEntity

from app_utils.testdata_factories import (
    EveAllianceInfoFactory,
    EveCharacterFactory,
    EveCorporationInfoFactory,
)
from app_utils.testing import add_character_to_user

from standingssync.models import EveContact, EveWar, SyncedCharacter, SyncManager
from standingssync.tests.factories import EveWarFactory, UserMainManagerFactory

# The ID decides which portrait or logo is shown. The character IDs belong to
# NPC agents and the corporation IDs to NPC corporations, while a random ID could
# show a real player. No alliance has these IDs, so they get a neutral logo.
FIRST_CHARACTER_ID = 3008416
CHARACTER_ID_STEP = 7
FIRST_CORPORATION_ID = 1000002
FIRST_ALLIANCE_ID = 1
FIRST_CONTACT_ID = 10_001

PACT = "Copper Lantern Pact"
COALITION = "Quiet Harbor Coalition"
# alliance, ticker, member corporation, character of the user, number of contacts
ALLIANCES = [
    (PACT, "COPLN", "Copper Lantern Industries", "Mirela Tashkent", 214),
    (COALITION, "QHLOG", "Quiet Harbor Logistics", "Teodor Quill", 137),
]
# character, corporation, synced alliance, has label, synced minutes ago
SYNCED_CHARACTERS = [
    ("Dax Ferrowin", "Ninth Meridian Patrol", PACT, True, 25),
    ("Ilka Brandvold", "Lowlight Salvage", COALITION, True, 40),
    ("Oren Valdrik", "Tidewater Haulage", PACT, True, 25),
    ("Suvi Halloran", "Lowlight Salvage", PACT, False, 25),
    ("Yara Nightwell", "Ninth Meridian Patrol", COALITION, None, None),
]
OTHER_ALLIANCES = [
    "Ashen Vanguard",
    "Grey Talon Union",
    "Hollow Crown Accord",
    "Obsidian Choir",
    "Saltglass Dominion",
]
OTHER_CORPORATION = "Rustwater Syndicate"
# aggressor, defender, allies, declared hours ago, finishes in hours
WARS = [
    ("Obsidian Choir", PACT, [], 5, None),
    (OTHER_CORPORATION, COALITION, [], 75, None),
    ("Grey Talon Union", PACT, [COALITION, "Saltglass Dominion"], 131, 9),
    (PACT, "Ashen Vanguard", ["Hollow Crown Accord"], 222, None),
    ("Saltglass Dominion", COALITION, [], 340, -6),
]


def create_user():
    """Create the user with one character in each alliance and return both."""
    user = None
    managers = {}
    for num, (name, ticker, corporation, character_name, _) in enumerate(ALLIANCES):
        alliance = EveAllianceInfoFactory(
            alliance_id=FIRST_ALLIANCE_ID + num,
            alliance_name=name,
            alliance_ticker=ticker,
        )
        character = EveCharacterFactory(
            character_id=FIRST_CHARACTER_ID + num * CHARACTER_ID_STEP,
            character_name=character_name,
            corporation=EveCorporationInfoFactory(
                corporation_id=FIRST_CORPORATION_ID + num,
                corporation_name=corporation,
                alliance=alliance,
            ),
        )
        if user is None:
            user = UserMainManagerFactory(
                main_character__character=character,
                permissions__=[
                    "standingssync.add_syncmanager",
                    "standingssync.add_syncedcharacter",
                ],
            )
            ownership = user.profile.main_character.character_ownership
        else:
            ownership = add_character_to_user(user, character)
        managers[name] = SyncManager.objects.create(
            alliance=alliance, character_ownership=ownership, last_sync_at=now()
        )
    return user, managers


def create_synced_characters(user, managers):
    """Create the alts of the user, which are not in an alliance."""
    names = sorted({row[1] for row in SYNCED_CHARACTERS})
    corporations = {
        name: EveCorporationInfoFactory(
            corporation_id=FIRST_CORPORATION_ID + len(ALLIANCES) + num,
            corporation_name=name,
            create_alliance=False,
        )
        for num, name in enumerate(names)
    }
    for num, (name, corporation, alliance, has_label, synced) in enumerate(
        SYNCED_CHARACTERS, start=len(ALLIANCES)
    ):
        character = EveCharacterFactory(
            character_id=FIRST_CHARACTER_ID + num * CHARACTER_ID_STEP,
            character_name=name,
            corporation=corporations[corporation],
        )
        SyncedCharacter.objects.create(
            manager=managers[alliance],
            character_ownership=add_character_to_user(user, character),
            has_war_targets_label=has_label,
            last_sync_at=synced and now() - dt.timedelta(minutes=synced),
        )


def create_wars():
    """Create the wars with all participants."""
    names = [row[0] for row in ALLIANCES] + OTHER_ALLIANCES
    entities = {
        name: EveEntity.objects.update_or_create(
            id=FIRST_ALLIANCE_ID + num,
            defaults={"name": name, "category": EveEntity.CATEGORY_ALLIANCE},
        )[0]
        for num, name in enumerate(names)
    }
    entities[OTHER_CORPORATION] = EveEntity.objects.create(
        id=FIRST_CORPORATION_ID + 100,
        name=OTHER_CORPORATION,
        category=EveEntity.CATEGORY_CORPORATION,
    )
    for aggressor, defender, allies, declared, finishes in WARS:
        finished = finishes and now() + dt.timedelta(hours=finishes, minutes=30)
        EveWarFactory(
            aggressor=entities[aggressor],
            defender=entities[defender],
            allies=[entities[name] for name in allies],
            declared=now() - dt.timedelta(hours=declared, minutes=30),
            retracted=finished and finished - dt.timedelta(hours=24),
            finished=finished,
        )


def create_contacts(managers):
    """Create the alliance contacts and war targets, which are only counted."""
    contact_id = FIRST_CONTACT_ID
    for name, *_, count in ALLIANCES:
        manager = managers[name]
        entities = EveEntity.objects.bulk_create(
            EveEntity(
                id=contact_id + num,
                name=f"Contact {contact_id + num}",
                category=EveEntity.CATEGORY_CHARACTER,
            )
            for num in range(count)
        )
        contact_id += count
        contacts = [
            EveContact(
                manager=manager, eve_entity=entity, standing=5, is_war_target=False
            )
            for entity in entities
        ]
        contacts += [
            EveContact(
                manager=manager, eve_entity=entity, standing=-10, is_war_target=True
            )
            for entity in EveWar.objects.alliance_war_targets(manager.alliance)
        ]
        EveContact.objects.bulk_create(contacts)


main_user, all_managers = create_user()
create_synced_characters(main_user, all_managers)
create_wars()
create_contacts(all_managers)
save_session(main_user)
