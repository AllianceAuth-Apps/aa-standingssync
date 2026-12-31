import datetime as dt
from http import HTTPStatus
from typing import NamedTuple
from unittest.mock import patch

import pook

from django.utils.timezone import now
from esi.errors import IncompleteResponseError, TokenInvalidError
from esi.models import Token
from eveuniverse.models import EveEntity
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
    EveEntityFactionFactory,
)

from allianceauth.eveonline.models import EveCharacter
from app_utils.testdata_factories import (
    EveAllianceInfoFactory,
    EveCharacterFactory,
    UserMainFactory,
)
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingssync.core.esi_contacts import EsiContact, EsiContactsContainer
from standingssync.models import (
    EveContact,
    SyncedCharacter,
    SyncManager,
    _get_or_create_eve_entity_from_participant,
)
from standingssync.tests.factories import (
    EsiContactAllianceFactory,
    EsiContactCharacterFactory,
    EsiContactCorporationFactory,
    EsiContactFactionFactory,
    EsiContactLabelFactory,
    EveContactFactory,
    EveWarEmptyFactory,
    EveWarFactory,
    SyncedCharacterFactory,
    SyncManagerFactory,
    UserMainDefaultFactory,
    UserMainManagerFactory,
    make_esi_url,
)
from standingssync.tests.helpers import (
    EsiCharacterContactsStub,
    TestCaseWithClearCache,
    add_token_without_scopes,
    expire_tokens,
    extract,
)

try:
    from esi.errors import SSOUnavailableError
except ImportError:  # django-esi < 10
    SSOUnavailableError = IncompleteResponseError

ESI_CONTACTS_PATH = "standingssync.core.esi_contacts"
ESI_API_PATH = "standingssync.core.esi_api"
MODELS_PATH = "standingssync.models"
TOKEN_REFRESH_PATH = "esi.models.Token.refresh"
WAR_TARGET_LABEL = "WAR TARGETS"


class TestSyncManager(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainManagerFactory()
        cls.alliance_id = cls.user.profile.main_character.alliance_id

    def test_should_return_token(self):
        # given
        obj = SyncManagerFactory()
        # when/then
        self.assertIsInstance(obj.fetch_token(), Token)

    def test_should_return_none_when_no_character_ownership(self):
        # given
        obj = SyncManagerFactory(character_ownership=None)
        # when/then
        self.assertIsNone(obj.fetch_token())

    def test_should_return_character(self):
        # given
        obj = SyncManagerFactory()
        # when/then
        self.assertEqual(obj.character, obj.character_ownership.character)  # type: ignore

    def test_should_raise_error_when_no_character(self):
        # given
        obj = SyncManagerFactory(character_ownership=None)
        # when
        with self.assertRaises(ValueError):
            _ = obj.character

    def test_should_report_sync_as_ok(self):
        # given
        my_dt = now()
        sync_manager = SyncManagerFactory(last_sync_at=my_dt - dt.timedelta(minutes=1))
        # when/then
        with patch(MODELS_PATH + ".STANDINGSSYNC_SYNC_TIMEOUT", 60):
            self.assertTrue(sync_manager.is_sync_fresh)

    def test_should_report_sync_as_not_ok(self):
        # given
        my_dt = now()
        sync_manager = SyncManagerFactory(last_sync_at=my_dt - dt.timedelta(minutes=61))
        # when/then
        with patch(MODELS_PATH + ".STANDINGSSYNC_SYNC_TIMEOUT", 60):
            self.assertFalse(sync_manager.is_sync_fresh)


def war_target_contact_ids(sync_manager: SyncManager) -> set[int]:
    query = sync_manager.contacts.filter(is_war_target=True).values_list(
        "eve_entity_id", flat=True
    )
    return set(query)


@patch(MODELS_PATH + ".esi_api")
class TestSyncManager_RunSync(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainManagerFactory()
        cls.my_alliance_id = cls.user.profile.main_character.alliance_id

    def test_should_add_new_contacts_from_scratch_no_wt(self, mock_esi_api):
        # given
        contact_esi = EsiContactCharacterFactory()
        mock_esi_api.fetch_alliance_contacts.return_value = [contact_esi]
        EveEntityCharacterFactory(id=contact_esi.contact_id)
        sm = SyncManagerFactory(user=self.user)

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            sm.run_sync()

        # then
        self.assertEqual(sm.contacts.count(), 1)
        contact: EveContact = sm.contacts.first()
        self.assertEqual(contact.eve_entity.id, contact_esi.contact_id)
        self.assertEqual(contact.standing, contact_esi.standing)
        self.assertFalse(contact.is_war_target)

    def test_should_update_existing_contacts_no_wt(self, mock_esi_api):
        # given
        sm = SyncManagerFactory(user=self.user)
        contact = EveContactFactory(manager=sm, standing=-5)
        contact_esi: EsiContact = EsiContact.from_eve_entity(contact.eve_entity, 10.0)
        mock_esi_api.fetch_alliance_contacts.return_value = [contact_esi]

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            sm.run_sync()

        # then
        sm.refresh_from_db()
        self.assertEqual(sm.contacts.count(), 1)
        contact: EveContact = sm.contacts.first()
        self.assertEqual(contact.standing, 10.0)

    def test_should_not_update_contacts_when_unchanged(self, mock_esi_api):
        # given
        contact_esi = EsiContactCharacterFactory()
        mock_esi_api.fetch_alliance_contacts.return_value = [contact_esi]
        EveEntityCharacterFactory(id=contact_esi.contact_id)
        sm = SyncManagerFactory(user=self.user)

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            sm.run_sync()
            got = sm.run_sync()

        # then
        self.assertFalse(got)

    def test_should_update_contacts_when_unchanged_but_forced(self, mock_esi_api):
        # given
        contact_esi = EsiContactCharacterFactory()
        mock_esi_api.fetch_alliance_contacts.return_value = [contact_esi]
        EveEntityCharacterFactory(id=contact_esi.contact_id)
        sm = SyncManagerFactory(user=self.user)

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            sm.run_sync()
            got = sm.run_sync(force_update=True)

        # then
        self.assertTrue(got)

    @patch(MODELS_PATH + ".EveEntity.objects.bulk_resolve_ids")
    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_save_contacts_when_names_can_not_be_resolved(
        self, mock_bulk_resolve_ids, mock_esi_api
    ):
        # given
        mock_bulk_resolve_ids.side_effect = RuntimeError
        sm = SyncManagerFactory(user=self.user)
        contact = EsiContactCharacterFactory()
        mock_esi_api.fetch_alliance_contacts.return_value = {contact}
        # when
        result = sm.run_sync()
        # then
        self.assertTrue(result)
        self.assertSetEqual(extract(sm.contacts, "eve_entity_id"), {contact.contact_id})

    def test_should_remove_obsolete_contacts_no_wt(self, mock_esi_api):
        # given
        sm = SyncManagerFactory(user=self.user)
        EveContactFactory(manager=sm)  # to be removed
        remaining_contact = EveContactFactory(manager=sm)
        contact = EsiContact.from_eve_contact(remaining_contact)
        mock_esi_api.fetch_alliance_contacts.return_value = [contact]

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = {remaining_contact.contact_id}
        self.assertSetEqual(got, want)

    def test_should_add_new_contacts_from_scratch_with_wt(self, mock_esi_api):
        # given
        contact_esi = EsiContactCharacterFactory()
        mock_esi_api.fetch_alliance_contacts.return_value = [contact_esi]
        EveEntityCharacterFactory(id=contact_esi.contact_id)
        sm = SyncManagerFactory(user=self.user)
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory(id=self.my_alliance_id)
        EveWarFactory(aggressor=aggressor, defender=defender)
        EveWarFactory()  # should be ignored

        # when
        with (
            patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True),
            patch(
                MODELS_PATH + ".EsiContactsContainer.prune",
                lambda *args, **kwargs: 0,
            ),
        ):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = {aggressor.id, contact_esi.contact_id}
        self.assertSetEqual(got, want)
        contact: EveContact = sm.contacts.get(eve_entity_id=aggressor.id)
        self.assertEqual(contact.standing, -10.0)
        self.assertTrue(contact.is_war_target)

    def test_should_add_war_target_contacts_as_aggressor(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []
        sm = SyncManagerFactory(user=self.user)
        aggressor = EveEntityAllianceFactory(id=self.my_alliance_id)
        defender = EveEntityAllianceFactory()
        ally = EveEntityAllianceFactory()
        EveWarFactory(aggressor=aggressor, defender=defender, allies=[ally])
        EveWarFactory()  # should be ignored

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = {defender.id, ally.id}
        self.assertSetEqual(got, want)

        contact_1: EveContact = sm.contacts.get(eve_entity_id=defender.id)
        self.assertEqual(contact_1.standing, -10.0)
        self.assertTrue(contact_1.is_war_target)

        contact_2: EveContact = sm.contacts.get(eve_entity_id=ally.id)
        self.assertEqual(contact_2.standing, -10.0)
        self.assertTrue(contact_2.is_war_target)

    def test_should_add_war_target_contact_as_defender(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []
        sm = SyncManagerFactory(user=self.user)
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory(id=self.my_alliance_id)
        EveWarFactory(aggressor=aggressor, defender=defender)
        EveWarFactory()  # should be ignored

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = {aggressor.id}
        self.assertSetEqual(got, want)
        contact: EveContact = sm.contacts.get(eve_entity_id=aggressor.id)
        self.assertEqual(contact.standing, -10.0)
        self.assertTrue(contact.is_war_target)

    def test_should_add_war_target_contact_as_ally(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []
        sm = SyncManagerFactory(user=self.user)
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        ally = EveEntityAllianceFactory(id=self.my_alliance_id)
        EveWarFactory(aggressor=aggressor, defender=defender, allies=[ally])
        EveWarFactory()  # should be ignored

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = {aggressor.id}
        self.assertSetEqual(got, want)
        contact: EveContact = sm.contacts.get(eve_entity_id=aggressor.id)
        self.assertEqual(contact.standing, -10.0)
        self.assertTrue(contact.is_war_target)

    @patch(MODELS_PATH + ".STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    def test_should_update_standing_when_pending_war_has_started(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []
        sm = SyncManagerFactory(user=self.user)
        war = EveWarFactory(
            defender=EveEntityAllianceFactory(id=self.my_alliance_id), is_pending=True
        )
        sm.run_sync()
        contact: EveContact = sm.contacts.get(eve_entity_id=war.aggressor_id)
        self.assertEqual(contact.standing, -5.0)
        self.assertTrue(contact.is_war_target)
        war.started = now() - dt.timedelta(minutes=1)
        war.save()

        # when
        was_updated = sm.run_sync()

        # then
        self.assertTrue(was_updated)
        contact = sm.contacts.get(eve_entity_id=war.aggressor_id)
        self.assertEqual(contact.standing, -10.0)
        self.assertTrue(contact.is_war_target)

    def test_remove_outdated_war_target_contacts(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []
        sm = SyncManagerFactory(user=self.user)
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory(id=self.my_alliance_id)
        EveWarFactory(
            aggressor=aggressor,
            defender=defender,
            finished=now(),
        )
        EveContactFactory(manager=sm, eve_entity=aggressor, is_war_target=True)
        EveWarFactory()  # should be ignored

        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            sm.run_sync()

        # then
        got = extract(sm.contacts, "eve_entity_id")
        want = set()
        self.assertSetEqual(got, want)
        self.assertFalse(sm.contacts.filter(eve_entity_id=aggressor.id).exists())

    def test_should_abort_when_no_char(self, mock_esi_api):
        # given
        sync_manager = SyncManagerFactory(character_ownership=None)
        # when/then
        with self.assertRaises(RuntimeError):
            sync_manager.run_sync()

    def test_should_abort_when_insufficient_permission(self, mock_esi_api):
        # given
        sync_manager = SyncManagerFactory(user=UserMainDefaultFactory())

        # when/then
        with self.assertRaises(RuntimeError):
            sync_manager.run_sync()

    def test_should_report_error_when_character_has_no_valid_token(self, mock_esi_api):
        # given
        user = UserMainManagerFactory()
        sync_manager = SyncManagerFactory(user=user)
        user.token_set.all().delete()

        # when/then
        with self.assertRaises(RuntimeError):
            sync_manager.run_sync()

    def test_should_call_prune_when_required(self, mock_esi_api):
        # given
        mock_esi_api.fetch_alliance_contacts.return_value = []

        class Case(NamedTuple):
            compress_contacts: bool
            unmask_war_targets: bool
            add_wt: bool
            want_called: bool
            want_unmask_war_targets: bool = None

        cases = [
            Case(
                compress_contacts=False,
                unmask_war_targets=False,
                add_wt=False,
                want_called=False,
            ),
            Case(
                compress_contacts=False,
                unmask_war_targets=False,
                add_wt=True,
                want_called=False,
            ),
            Case(
                compress_contacts=False,
                unmask_war_targets=True,
                add_wt=False,
                want_called=False,
            ),
            Case(
                compress_contacts=False,
                unmask_war_targets=True,
                add_wt=True,
                want_called=True,
                want_unmask_war_targets=True,
            ),
            Case(
                compress_contacts=True,
                unmask_war_targets=False,
                add_wt=False,
                want_called=True,
                want_unmask_war_targets=False,
            ),
            Case(
                compress_contacts=True,
                unmask_war_targets=False,
                add_wt=True,
                want_called=True,
                want_unmask_war_targets=False,
            ),
            Case(
                compress_contacts=True,
                unmask_war_targets=True,
                add_wt=False,
                want_called=True,
                want_unmask_war_targets=False,
            ),
            Case(
                compress_contacts=True,
                unmask_war_targets=True,
                add_wt=True,
                want_called=True,
                want_unmask_war_targets=True,
            ),
        ]

        # when
        for tc in cases:
            with (
                patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", tc.add_wt),
                patch(MODELS_PATH + ".EsiContactsContainer.prune") as mock_prune,
            ):
                sm = SyncManagerFactory(
                    unmask_war_targets=tc.unmask_war_targets,
                    compress_contacts=tc.compress_contacts,
                )
                sm.run_sync()

                # then
                self.assertEqual(mock_prune.called, tc.want_called)
                if not tc.want_called:
                    continue

                _, kwargs = mock_prune.call_args
                self.assertEqual(kwargs["compress_contacts"], tc.compress_contacts)
                self.assertEqual(
                    kwargs["unmask_war_targets"], tc.want_unmask_war_targets
                )


@patch(MODELS_PATH + ".esi_api")
class TestSyncManager_RunSync_Filters(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainManagerFactory()

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_apply_contact_filters_no_wt(self, mock_esi_api):
        # given
        alliance_bad = EsiContactAllianceFactory(contact_id=3011, standing=-5)
        alliance_good = EsiContactAllianceFactory(contact_id=3001, standing=5)
        alliance_neutral = EsiContactAllianceFactory(contact_id=3002, standing=0)
        character_bad = EsiContactCharacterFactory(contact_id=1011, standing=-5)
        character_good = EsiContactCharacterFactory(contact_id=1001, standing=5)
        character_neutral = EsiContactCharacterFactory(contact_id=1002, standing=0)
        corporation_bad = EsiContactCorporationFactory(contact_id=2011, standing=-5)
        corporation_good = EsiContactCorporationFactory(contact_id=2001, standing=5)
        corporation_neutral = EsiContactCorporationFactory(contact_id=2002, standing=0)
        faction_bad = EsiContactFactionFactory(contact_id=5011, standing=-5)
        faction_good = EsiContactFactionFactory(contact_id=5001, standing=5)
        faction_neutral = EsiContactFactionFactory(contact_id=5002, standing=0)
        contacts = [
            alliance_bad,
            alliance_good,
            alliance_neutral,
            character_bad,
            character_good,
            character_neutral,
            corporation_bad,
            corporation_good,
            corporation_neutral,
            faction_bad,
            faction_good,
            faction_neutral,
        ]

        mock_esi_api.fetch_alliance_contacts.return_value = contacts
        for c in contacts:
            match c.contact_type:
                case EsiContact.Category.ALLIANCE:
                    EveEntityAllianceFactory(id=c.contact_id)
                case EsiContact.Category.CHARACTER:
                    EveEntityCharacterFactory(id=c.contact_id)
                case EsiContact.Category.CORPORATION:
                    EveEntityCorporationFactory(id=c.contact_id)
                case EsiContact.Category.FACTION:
                    EveEntityFactionFactory(id=c.contact_id)

        class Case(NamedTuple):
            exclude_character_contacts: bool
            exclude_positive_standings: bool
            exclude_negative_standings: bool
            want: list[EsiContact]

        cases = [
            Case(
                exclude_character_contacts=False,
                exclude_positive_standings=False,
                exclude_negative_standings=False,
                want=[
                    alliance_bad,
                    alliance_good,
                    alliance_neutral,
                    character_bad,
                    character_good,
                    character_neutral,
                    corporation_bad,
                    corporation_good,
                    corporation_neutral,
                    faction_bad,
                    faction_good,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=True,
                exclude_positive_standings=False,
                exclude_negative_standings=False,
                want=[
                    alliance_bad,
                    alliance_good,
                    alliance_neutral,
                    corporation_bad,
                    corporation_good,
                    corporation_neutral,
                    faction_bad,
                    faction_good,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=False,
                exclude_positive_standings=True,
                exclude_negative_standings=False,
                want=[
                    alliance_bad,
                    alliance_neutral,
                    character_bad,
                    character_neutral,
                    corporation_bad,
                    corporation_neutral,
                    faction_bad,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=False,
                exclude_positive_standings=False,
                exclude_negative_standings=True,
                want=[
                    alliance_good,
                    alliance_neutral,
                    character_good,
                    character_neutral,
                    corporation_good,
                    corporation_neutral,
                    faction_good,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=False,
                exclude_positive_standings=True,
                exclude_negative_standings=True,
                want=[
                    alliance_neutral,
                    character_neutral,
                    corporation_neutral,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=True,
                exclude_positive_standings=True,
                exclude_negative_standings=False,
                want=[
                    alliance_bad,
                    alliance_neutral,
                    corporation_bad,
                    corporation_neutral,
                    faction_bad,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=True,
                exclude_positive_standings=False,
                exclude_negative_standings=True,
                want=[
                    alliance_good,
                    alliance_neutral,
                    corporation_good,
                    corporation_neutral,
                    faction_good,
                    faction_neutral,
                ],
            ),
            Case(
                exclude_character_contacts=True,
                exclude_positive_standings=True,
                exclude_negative_standings=True,
                want=[
                    alliance_neutral,
                    corporation_neutral,
                    faction_neutral,
                ],
            ),
        ]
        for i, tc in enumerate(cases, start=1):
            with self.subTest(num=i):
                sm = SyncManagerFactory(
                    user=self.user,
                    exclude_character_contacts=tc.exclude_character_contacts,
                    exclude_positive_standings=tc.exclude_positive_standings,
                    exclude_negative_standings=tc.exclude_negative_standings,
                )

                # when
                sm.run_sync()

                # then
                got = extract(sm.filtered_contacts(), "eve_entity_id")
                want = {x.contact_id for x in tc.want}
                self.assertSetEqual(got, want)
                sm.delete()

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_keep_standing_of_blue_character(self, mock_esi_api):
        # given
        character = EveCharacterFactory()
        EveEntityCharacterFactory(id=character.character_id)
        mock_esi_api.fetch_alliance_contacts.return_value = [
            EsiContactCharacterFactory(contact_id=character.character_id, standing=5)
        ]
        for option in ["exclude_positive_standings", "exclude_character_contacts"]:
            with self.subTest(option=option):
                sm = SyncManagerFactory(user=self.user, **{option: True})

                # when
                sm.run_sync()
                result = sm.effective_standing_with_character(character)
                sm.delete()

                # then
                self.assertEqual(result, 5)

    def test_should_not_filter_out_war_targets(self, mock_esi_api):
        # given
        sm = SyncManagerFactory(
            user=self.user,
            exclude_character_contacts=True,
            exclude_negative_standings=True,
        )
        war_target = EveContactFactory(manager=sm, is_war_target=True)
        EveContactFactory(manager=sm, standing=-5)

        # when
        result = sm.filtered_contacts()

        # then
        self.assertSetEqual(set(result), {war_target})

    @pook.on
    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    def test_should_keep_war_target_when_its_alliance_is_filtered_out(
        self, mock_esi_api
    ):
        # given
        sm = SyncManagerFactory(
            user=self.user, compress_contacts=True, exclude_negative_standings=True
        )
        alliance = EveEntityAllianceFactory()
        war_target = EveEntityCorporationFactory()
        EveWarFactory(
            aggressor=war_target,
            defender=EveEntityAllianceFactory(id=sm.alliance.alliance_id),
        )
        mock_esi_api.fetch_alliance_contacts.return_value = {
            EsiContact.from_eve_entity(alliance, standing=-10)
        }
        pook.get(
            make_esi_url(f"corporations/{war_target.id}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "alliance_id": alliance.id,
                "member_count": 42,
                "name": "name",
                "tax_rate": 0,
                "ticker": "ticker",
            },
        )
        # when
        sm.run_sync()
        # then
        got = extract(sm.filtered_contacts(), "eve_entity_id")
        self.assertSetEqual(got, {war_target.id})

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_filter_out_unresolved_character(self, mock_esi_api):
        # given
        sm = SyncManagerFactory(user=self.user, exclude_character_contacts=True)
        contact = EsiContactCharacterFactory()
        EveEntity.objects.create(id=contact.contact_id)  # unresolved
        mock_esi_api.fetch_alliance_contacts.return_value = {contact}
        # when
        sm.run_sync()
        # then
        self.assertFalse(sm.filtered_contacts().exists())

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_store_category_of_unresolved_contacts(self, mock_esi_api):
        # given
        contacts = {
            EsiContactAllianceFactory(),
            EsiContactCharacterFactory(),
            EsiContactCorporationFactory(),
            EsiContactFactionFactory(),
        }
        mock_esi_api.fetch_alliance_contacts.return_value = contacts
        for entity_exists in (False, True):
            with self.subTest(entity_exists=entity_exists):
                EveEntity.objects.all().delete()
                if entity_exists:
                    for contact in contacts:
                        EveEntity.objects.create(id=contact.contact_id)
                sm = SyncManagerFactory(user=UserMainManagerFactory())
                # when
                sm.run_sync()
                # then
                got = {
                    EsiContact.from_eve_contact(obj) for obj in sm.filtered_contacts()
                }
                self.assertSetEqual(got, contacts)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    def test_should_not_change_resolved_entities(self, mock_esi_api):
        # given
        entity = EveEntityCorporationFactory(name="Wayne Technologies")
        mock_esi_api.fetch_alliance_contacts.return_value = {
            EsiContactCorporationFactory(contact_id=entity.id)
        }
        sm = SyncManagerFactory(user=self.user)
        # when
        sm.run_sync()
        # then
        entity.refresh_from_db()
        self.assertEqual(entity.name, "Wayne Technologies")
        self.assertEqual(entity.category, EveEntity.CATEGORY_CORPORATION)


class TestSyncManager_AddWarTargets(NoSocketsTestCase):
    def test_should_add_war_targets(self):
        # given
        sync_manager = SyncManagerFactory()
        alliance_entity = EveEntityAllianceFactory(
            id=sync_manager.alliance.alliance_id,
            name=sync_manager.alliance.alliance_name,
        )
        alliance_contacts = EsiContactsContainer()
        war = EveWarFactory(defender=alliance_entity)
        aggressor = EsiContact.from_eve_entity(
            war.aggressor, standing=-10, is_war_target=True
        )
        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            result = sync_manager._add_war_targets(alliance_contacts)
        # then
        self.assertSetEqual(alliance_contacts.contacts(), {aggressor})
        self.assertSetEqual(result, {aggressor.contact_id})

    def test_should_not_add_war_targets_when_disabled(self):
        # given
        sync_manager = SyncManagerFactory()
        alliance_entity = EveEntityAllianceFactory(
            id=sync_manager.alliance.alliance_id,
            name=sync_manager.alliance.alliance_name,
        )
        alliance_contacts = EsiContactsContainer()
        EveWarFactory(defender=alliance_entity)
        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            result = sync_manager._add_war_targets(alliance_contacts)
        # then
        self.assertSetEqual(alliance_contacts.contacts(), set())
        self.assertSetEqual(result, set())

    def test_should_ignore_unknown_war_targets(self):
        # given
        sync_manager = SyncManagerFactory()
        alliance_entity = EveEntityAllianceFactory(
            id=sync_manager.alliance.alliance_id,
            name=sync_manager.alliance.alliance_name,
        )
        alliance_contacts = EsiContactsContainer()
        ally = EveEntity.objects.create(id=1234567)
        war = EveWarFactory(aggressor=alliance_entity, allies=[ally])
        defender = EsiContact.from_eve_entity(
            war.defender, standing=-10, is_war_target=True
        )
        # when
        with patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            result = sync_manager._add_war_targets(alliance_contacts)
        # then
        self.assertSetEqual(alliance_contacts.contacts(), {defender})
        self.assertSetEqual(result, {defender.contact_id})

    def test_should_add_pending_war_targets_when_enabled(self):
        # given
        sync_manager = SyncManagerFactory()
        alliance_entity = EveEntityAllianceFactory(
            id=sync_manager.alliance.alliance_id,
            name=sync_manager.alliance.alliance_name,
        )
        active = EsiContact.from_eve_entity(
            EveWarFactory(defender=alliance_entity).aggressor,
            standing=-10,
            is_war_target=True,
        )
        pending = EsiContact.from_eve_entity(
            EveWarFactory(defender=alliance_entity, is_pending=True).aggressor,
            standing=-5,
            is_war_target=True,
        )
        cases = [
            # (add_war_targets, add_pending_war_targets, want)
            (True, True, {active, pending}),
            (True, False, {active}),
            (False, True, set()),
        ]
        for add_war_targets, add_pending, want in cases:
            with (
                self.subTest(war_targets=add_war_targets, pending=add_pending),
                patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", add_war_targets),
                patch(
                    MODELS_PATH + ".STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING",
                    add_pending,
                ),
            ):
                contacts = EsiContactsContainer()
                # when
                result = sync_manager._add_war_targets(contacts)
                # then
                self.assertSetEqual(contacts.contacts(), want)
                self.assertSetEqual(result, {o.contact_id for o in want})

    @patch(MODELS_PATH + ".STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    def test_should_overwrite_existing_contact_with_pending_war_target(self):
        for standing in (10, -10):
            with self.subTest(standing=standing):
                # given
                sync_manager = SyncManagerFactory()
                war = EveWarFactory(
                    defender=EveEntityAllianceFactory(
                        id=sync_manager.alliance.alliance_id
                    ),
                    is_pending=True,
                )
                contacts = EsiContactsContainer.from_esi_contacts(
                    [EsiContact.from_eve_entity(war.aggressor, standing=standing)]
                )
                # when
                sync_manager._add_war_targets(contacts)
                # then
                contact = contacts.contact_by_id(war.aggressor_id)
                self.assertEqual(contact.standing, -5)
                self.assertTrue(contact.is_war_target)


class TestSyncManager_EffectiveStandingWithCharacter(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sync_manager = SyncManagerFactory()
        contacts = [
            (EveEntityCharacterFactory(id=1001), -10),
            (EveEntityCorporationFactory(id=2001), 10),
            (EveEntityAllianceFactory(id=3001), 5),
        ]
        for contact, standing in contacts:
            EveContactFactory(
                manager=cls.sync_manager, eve_entity=contact, standing=standing
            )

    def test_char_with_character_standing(self):
        c1 = EveCharacter(
            character_id=1001,
            character_name="Char 1",
            corporation_id=201,
            corporation_name="Corporation 1",
            corporation_ticker="C1",
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c1), -10)

    def test_char_with_corporation_standing(self):
        c2 = EveCharacter(
            character_id=1002,
            character_name="Char 2",
            corporation_id=2001,
            corporation_name="Corporation 1",
            corporation_ticker="C1",
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c2), 10)

    def test_char_with_alliance_standing(self):
        c3 = EveCharacter(
            character_id=1003,
            character_name="Char 3",
            corporation_id=2003,
            corporation_name="Corporation 3",
            corporation_ticker="C2",
            alliance_id=3001,
            alliance_name="Alliance 1",
            alliance_ticker="A1",
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c3), 5)

    def test_char_without_standing_and_has_alliance(self):
        c4 = EveCharacter(
            character_id=1003,
            character_name="Char 3",
            corporation_id=2003,
            corporation_name="Corporation 3",
            corporation_ticker="C2",
            alliance_id=3002,
            alliance_name="Alliance 2",
            alliance_ticker="A2",
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c4), 0.0)

    def test_char_without_standing_and_without_alliance_1(self):
        c4 = EveCharacter(
            character_id=1003,
            character_name="Char 3",
            corporation_id=2003,
            corporation_name="Corporation 3",
            corporation_ticker="C2",
            alliance_id=None,
            alliance_name=None,
            alliance_ticker=None,
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c4), 0.0)

    def test_char_without_standing_and_without_alliance_2(self):
        c4 = EveCharacter(
            character_id=1003,
            character_name="Char 3",
            corporation_id=2003,
            corporation_name="Corporation 3",
            corporation_ticker="C2",
        )
        self.assertEqual(self.sync_manager.effective_standing_with_character(c4), 0.0)


@patch(MODELS_PATH + ".notify")
class TestSyncCharacter_FetchToken(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sync_manager = SyncManagerFactory()

    def test_should_return_token(self, mock_notify):
        # given
        sc = SyncedCharacterFactory(manager=self.sync_manager)

        # when
        result = sc.fetch_token()

        # then
        self.assertIsInstance(result, Token)
        self.assertFalse(mock_notify.called)

    def test_should_return_token_when_refreshed(self, mock_notify):
        # given
        sc = SyncedCharacterFactory(manager=self.sync_manager)
        expire_tokens(sc.character_ownership.user)

        # when
        with patch(TOKEN_REFRESH_PATH, spec=True):
            result = sc.fetch_token()

        # then
        self.assertIsInstance(result, Token)
        self.assertFalse(mock_notify.called)

    def test_should_deactivate_sync_when_token_rejected(self, mock_notify):
        # the character ownership is deleted together with its last token
        for has_other_token in [True, False]:
            with self.subTest(has_other_token=has_other_token):
                # given
                mock_notify.reset_mock()
                sc = SyncedCharacterFactory(manager=self.sync_manager)
                user = sc.character_ownership.user
                expire_tokens(user)
                if has_other_token:
                    add_token_without_scopes(
                        user.token_set.get(character_id=sc.character_id)
                    )

                # when
                with patch(
                    TOKEN_REFRESH_PATH, spec=True, side_effect=TokenInvalidError
                ):
                    result = sc.fetch_token()

                # then
                self.assertIsNone(result)
                self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
                self.assertEqual(mock_notify.call_count, 1)

    def test_should_deactivate_sync_when_token_not_found(self, mock_notify):
        cases = {
            "token deleted": lambda token: token.delete(),
            "scopes missing": lambda token: token.scopes.clear(),
            "expired and not refreshable": lambda token: Token.objects.filter(
                pk=token.pk
            ).update(created=now() - dt.timedelta(days=1), refresh_token=None),
        }
        for name, make_unusable in cases.items():
            with self.subTest(name):
                # given
                mock_notify.reset_mock()
                sc = SyncedCharacterFactory(manager=self.sync_manager)
                token = Token.objects.get(character_id=sc.character_id)
                add_token_without_scopes(token)
                make_unusable(token)

                # when
                result = sc.fetch_token()

                # then
                self.assertIsNone(result)
                self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
                self.assertEqual(mock_notify.call_count, 1)

    def test_should_keep_sync_when_token_can_not_be_refreshed_now(self, mock_notify):
        for exception in [SSOUnavailableError, IncompleteResponseError]:
            with self.subTest(exception=exception.__name__):
                # given
                sc = SyncedCharacterFactory(manager=self.sync_manager)
                user = sc.character_ownership.user
                expire_tokens(user)

                # when
                with (
                    patch(TOKEN_REFRESH_PATH, spec=True, side_effect=exception),
                    self.assertRaises(SSOUnavailableError),
                ):
                    sc.fetch_token()

                # then
                self.assertTrue(SyncedCharacter.objects.filter(pk=sc.pk).exists())
                self.assertTrue(
                    user.token_set.filter(character_id=sc.character_id).exists()
                )
                self.assertFalse(mock_notify.called)


@patch(ESI_CONTACTS_PATH + ".STANDINGSSYNC_WAR_TARGETS_LABEL_NAME", WAR_TARGET_LABEL)
@patch(MODELS_PATH + ".notify")
@patch(MODELS_PATH + ".esi_api")
class TestSyncCharacter_RunSync(NoSocketsTestCase):
    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_replace_contacts_no_wt(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )
        alliance_contact_1 = EveContactFactory(manager=sync_manager)
        alliance_contact_2 = EveContactFactory(manager=sync_manager, standing=10)
        character_contact_1 = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -5
        )
        EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )  # alliance_wt_contact
        character_contact_2 = EsiContact.from_eve_contact(alliance_contact_2).clone(
            standing=-5
        )
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[character_contact_1, character_contact_2],
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertTrue(result)
        synced_character.refresh_from_db()
        self.assertIsNotNone(synced_character.last_sync_at)
        expected = {
            EsiContact.from_eve_contact(alliance_contact_1),
            EsiContact.from_eve_contact(alliance_contact_2),
        }
        self.assertSetEqual(esi_character_contacts.contacts(), expected)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0)
    def test_should_replace_contacts_no_wt_no_standing(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=0,
        )
        alliance_contact_1 = EveContactFactory(manager=sync_manager)
        alliance_contact_2 = EveContactFactory(manager=sync_manager, standing=10)
        character_contact_1 = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -5
        )
        EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )  # alliance_wt_contact
        character_contact_2 = EsiContact.from_eve_contact(alliance_contact_2).clone(
            standing=-5
        )
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[character_contact_1, character_contact_2],
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertTrue(result)
        synced_character.refresh_from_db()
        self.assertIsNotNone(synced_character.last_sync_at)
        expected = {
            EsiContact.from_eve_contact(alliance_contact_1),
            EsiContact.from_eve_contact(alliance_contact_2),
        }
        self.assertSetEqual(esi_character_contacts.contacts(), expected)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_replace_contacts_incl_wt(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )
        alliance_contact_1 = EveContactFactory(manager=sync_manager)
        alliance_contact_2 = EveContactFactory(manager=sync_manager, standing=10)
        alliance_wt_contact = EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )
        character_contact_1 = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -5
        )
        character_contact_2 = EsiContact.from_eve_contact(alliance_contact_2).clone(
            standing=-5
        )
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[character_contact_1, character_contact_2],
            labels=[wt_label],
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertTrue(result)
        synced_character.refresh_from_db()
        self.assertIsNotNone(synced_character.last_sync_at)
        expected = {
            EsiContact.from_eve_contact(alliance_contact_1),
            EsiContact.from_eve_contact(alliance_contact_2),
            EsiContact.from_eve_contact(alliance_wt_contact, label_ids=[wt_label.id]),
        }
        self.assertSetEqual(esi_character_contacts.contacts(), expected)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", False)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_not_update_anything(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )
        EveContactFactory(manager=sync_manager)  # alliance_contact_1
        alliance_contact_2 = EveContactFactory(manager=sync_manager, standing=10)
        character_contact_1 = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -5
        )
        EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )  # alliance_wt_contact
        character_contact_2 = EsiContact.from_eve_contact(alliance_contact_2).clone(
            standing=-5
        )
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[character_contact_1, character_contact_2],
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertTrue(result)
        synced_character.refresh_from_db()
        self.assertIsNotNone(synced_character.last_sync_at)
        expected = {character_contact_1, character_contact_2}
        self.assertSetEqual(esi_character_contacts.contacts(), expected)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", False)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_sync_war_targets_but_not_alliance_contacts(
        self, mock_esi_api, mock_notify
    ):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        EveContactFactory(manager=sync_manager)  # should not sync this alliance contact
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )  # sync char must have standing with alliance
        alliance_wt_contact_1 = EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )  # new war target
        alliance_wt_contact_2 = EveContactFactory(
            manager=sync_manager, standing=-10, is_war_target=True
        )  # new war target
        character_contact_1 = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -5
        )  # character contact must be kept in place
        character_old_wt_contact = EsiContact.from_eve_entity(
            EveEntityCharacterFactory(), -10, [wt_label.id]
        )  # should remove this old WT contact
        character_contact_2 = EsiContact.from_eve_contact(alliance_wt_contact_2).clone(
            standing=10
        )  # should replace this existing character contact with a WT
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[
                character_contact_1,
                character_old_wt_contact,
                character_contact_2,
            ],
            labels=[wt_label],
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertTrue(result)
        synced_character.refresh_from_db()
        self.assertIsNotNone(synced_character.last_sync_at)
        expected = {
            character_contact_1,
            EsiContact.from_eve_contact(alliance_wt_contact_1, label_ids=[wt_label.id]),
            EsiContact.from_eve_contact(alliance_wt_contact_2, label_ids=[wt_label.id]),
        }
        self.assertSetEqual(esi_character_contacts.contacts(), expected)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_add_wt_label_info(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )
        EveContactFactory(manager=sync_manager)  # alliance_contact
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        EsiCharacterContactsStub.create(
            synced_character.character_id, mock_esi_api, labels=[wt_label]
        )
        # when
        synced_character.run_sync()
        # then
        synced_character.refresh_from_db()
        self.assertTrue(synced_character.has_war_targets_label)

    @patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_remove_wt_label_info(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory(has_war_targets_label=True)
        sync_manager = synced_character.manager
        EveContactFactory(
            manager=sync_manager,
            eve_entity=EveEntityCharacterFactory(id=synced_character.character_id),
            standing=10,
        )
        EveContactFactory(manager=sync_manager)  # alliance_contact
        other_label = EsiContactLabelFactory()
        EsiCharacterContactsStub.create(
            synced_character.character_id, mock_esi_api, labels=[other_label]
        )
        # when
        synced_character.run_sync()
        # then
        synced_character.refresh_from_db()
        self.assertFalse(synced_character.has_war_targets_label)

    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.01)
    def test_should_update_character_when_nothing_to_sync(
        self, mock_esi_api, mock_notify
    ):
        # given
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        personal_contact = EsiContactCharacterFactory()
        old_war_target = EsiContactCorporationFactory(
            standing=-10, label_ids=[wt_label.id]
        )

        class Case(NamedTuple):
            replace_contacts: bool
            add_war_targets: bool
            want: set[EsiContact]

        cases = [
            Case(False, False, {personal_contact, old_war_target}),
            Case(False, True, {personal_contact}),
            Case(True, False, set()),
            Case(True, True, set()),
        ]
        for tc in cases:
            with self.subTest(case=tc):
                synced_character = SyncedCharacterFactory(
                    manager__exclude_positive_standings=True, last_sync_at=None
                )
                EveContactFactory(
                    manager=synced_character.manager,
                    eve_entity=EveEntityCorporationFactory(
                        id=synced_character.character.corporation_id
                    ),
                    standing=10,
                )  # makes the character blue, but is excluded by the filter
                character_contacts = EsiCharacterContactsStub.create(
                    synced_character.character_id,
                    mock_esi_api,
                    contacts=[personal_contact, old_war_target],
                    labels=[wt_label],
                )
                # when
                with (
                    patch(
                        MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS",
                        tc.replace_contacts,
                    ),
                    patch(
                        MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS",
                        tc.add_war_targets,
                    ),
                ):
                    result = synced_character.run_sync()
                # then
                self.assertTrue(result)
                self.assertSetEqual(character_contacts.contacts(), tc.want)
                synced_character.refresh_from_db()
                self.assertTrue(synced_character.is_sync_fresh)

    @patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_not_update_character_when_manager_was_never_synced(
        self, mock_esi_api, mock_notify
    ):
        # given
        synced_character = SyncedCharacterFactory(manager__last_sync_at=None)
        personal_contact = EsiContactCharacterFactory()
        character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id, mock_esi_api, contacts=[personal_contact]
        )
        # when
        result = synced_character.run_sync()
        # then
        self.assertIsNone(result)
        self.assertSetEqual(character_contacts.contacts(), {personal_contact})
        synced_character.refresh_from_db()
        self.assertIsNone(synced_character.last_sync_at)

    def test_should_delete_contacts(self, mock_esi_api, mock_notify):
        # given
        synced_character = SyncedCharacterFactory()
        character_contact_1 = EsiContactCharacterFactory()
        esi_character_contacts = EsiCharacterContactsStub.create(
            synced_character.character_id,
            mock_esi_api,
            contacts=[character_contact_1],
        )
        # when
        synced_character.delete_all_contacts()
        # then
        self.assertSetEqual(esi_character_contacts.contacts(), set())

    def test_should_do_nothing_when_no_token(self, mock_esi_api, mock_notify):
        # given
        obj = SyncedCharacterFactory()
        obj.character_ownership.user.token_set.all().delete()
        with patch(MODELS_PATH + ".esi_api.delete_character_contacts") as esi_api:
            # when
            obj.delete_all_contacts()
            # then
            self.assertFalse(esi_api.called)

    def test_should_delete_when_insufficient_permission(
        self, mock_esi_api, mock_notify
    ):
        # given
        sm = SyncManagerFactory()
        character = EveCharacterFactory(corporation__alliance=sm.alliance)
        user = UserMainFactory(main_character__character=character)
        sc = SyncedCharacterFactory(manager=sm, user=user)
        # when
        result = sc.run_sync()

        # then
        self.assertFalse(result)
        self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
        self.assertTrue(mock_notify.called)

    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_delete_when_user_has_no_character_in_alliance(
        self, mock_esi_api, mock_notify
    ):
        # given
        sc = SyncedCharacterFactory(user=UserMainDefaultFactory())
        character_contacts = EsiCharacterContactsStub.create(
            sc.character_id, mock_esi_api, contacts=[EsiContactCharacterFactory()]
        )
        contacts_before = character_contacts.contacts()

        # when
        result = sc.run_sync()

        # then
        self.assertFalse(result)
        self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
        self.assertTrue(mock_notify.called)
        self.assertSetEqual(character_contacts.contacts(), contacts_before)

    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_delete_when_only_other_users_have_characters_in_alliance(
        self, mock_esi_api, mock_notify
    ):
        # given
        sc = SyncedCharacterFactory(user=UserMainDefaultFactory())
        character = EveCharacterFactory(corporation__alliance=sc.manager.alliance)
        UserMainDefaultFactory(main_character__character=character)

        # when
        result = sc.run_sync()

        # then
        self.assertFalse(result)
        self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
        message = mock_notify.call_args.args[2]
        self.assertIn("no longer have a character in the alliance", message)

    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_sync_when_only_an_alt_is_in_alliance(
        self, mock_esi_api, mock_notify
    ):
        # given
        user = UserMainDefaultFactory()
        sc = SyncedCharacterFactory(user=user)
        alt = EveCharacterFactory(corporation__alliance=sc.manager.alliance)
        add_character_to_user(user, alt)
        EsiCharacterContactsStub.create(sc.character_id, mock_esi_api)

        # when
        result = sc.run_sync()

        # then
        self.assertTrue(result)
        self.assertTrue(SyncedCharacter.objects.filter(pk=sc.pk).exists())
        self.assertFalse(mock_notify.called)

    @patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.1)
    def test_should_delete_when_character_has_no_standing(
        self, mock_esi_api, mock_notify
    ):
        # given
        sm = SyncManagerFactory()
        sc = SyncedCharacterFactory(manager=sm)
        EveContactFactory(
            manager=sm,
            eve_entity=EveEntityCharacterFactory(id=sc.character_id),
            standing=-10,
        )

        # when
        result = sc.run_sync()

        # then
        self.assertFalse(result)
        self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
        self.assertTrue(mock_notify.called)


@patch(MODELS_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
@patch(MODELS_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
@patch(MODELS_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.1)
@patch(MODELS_PATH + ".notify")
@patch(MODELS_PATH + ".esi_api")
class TestSyncCharacter_RunSync_Deactivation(NoSocketsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.manager = SyncManagerFactory()
        cls.alliance_contact = EveContactFactory(manager=cls.manager, standing=5)

    def make_synced_character(
        self, *, has_permission=True, has_member=True, is_blue=True, is_member=False
    ) -> SyncedCharacter:
        user_factory = UserMainDefaultFactory if has_permission else UserMainFactory
        user = user_factory(
            main_character__character=EveCharacterFactory(
                corporation__alliance=(
                    self.manager.alliance if has_member else EveAllianceInfoFactory()
                )
            )
        )
        character = (
            EveCharacterFactory(corporation__alliance=self.manager.alliance)
            if is_member
            else EveCharacterFactory()
        )
        ownership = add_character_to_user(
            user, character, scopes=SyncedCharacter.get_esi_scopes()
        )
        if is_blue:
            EveContactFactory(
                manager=self.manager,
                eve_entity=EveEntityCharacterFactory(id=character.character_id),
                standing=5,
            )
        return SyncedCharacterFactory(
            manager=self.manager, character_ownership=ownership
        )

    def test_should_deactivate_and_keep_contacts(self, mock_esi_api, mock_notify):
        cases = [
            ({"has_permission": False}, "no longer have permission"),
            ({"has_member": False}, "no longer have a character in the alliance"),
            ({"is_blue": False}, "no longer blue"),
            ({"is_member": True}, "is now a member of the alliance"),
            (
                {"is_member": True, "is_blue": False},
                "is now a member of the alliance",
            ),
        ]
        for params, reason in cases:
            with self.subTest(params=params):
                mock_notify.reset_mock()
                sc = self.make_synced_character(**params)
                contacts = {
                    EsiContact.from_eve_contact(self.alliance_contact),
                    EsiContactCharacterFactory(),
                }
                character_contacts = EsiCharacterContactsStub.create(
                    sc.character_id, mock_esi_api, contacts=contacts
                )
                # when
                result = sc.run_sync()
                # then
                self.assertIs(result, False)
                self.assertSetEqual(character_contacts.contacts(), contacts)
                self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())
                self.assertEqual(mock_notify.call_count, 1)
                message = mock_notify.call_args.args[2]
                self.assertIn(reason, message)
                self.assertIn("Synced contacts stay on your character", message)

    def test_should_deactivate_member_when_manager_was_never_synced(
        self, mock_esi_api, mock_notify
    ):
        # given
        sc = self.make_synced_character(is_member=True)
        self.manager.last_sync_at = None
        self.manager.save()
        # when
        result = sc.run_sync()
        # then
        self.assertIs(result, False)
        self.assertFalse(SyncedCharacter.objects.filter(pk=sc.pk).exists())

    def test_should_not_restore_character_that_was_removed_during_its_sync(
        self, mock_esi_api, mock_notify
    ):
        # the character is saved after fetching labels and at the end of the sync
        for method in ["fetch_character_contacts", "add_character_contacts"]:
            with self.subTest(removed_during=method):
                # given
                sc = self.make_synced_character()
                rows = SyncedCharacter.objects.filter(pk=sc.pk)
                EsiCharacterContactsStub.create(sc.character_id, mock_esi_api)
                esi_method = getattr(mock_esi_api, method)

                def remove_character(*args, rows=rows, esi_method=esi_method):
                    rows.delete()
                    return esi_method(*args)

                setattr(mock_esi_api, method, remove_character)
                # when
                sc.run_sync()
                # then
                self.assertFalse(rows.exists())
                self.assertFalse(mock_notify.called)


class TestSyncCharacter_IsSyncFresh(NoSocketsTestCase):
    def test_should_report_sync_as_ok(self):
        # given
        my_dt = now()
        obj = SyncedCharacterFactory(last_sync_at=my_dt - dt.timedelta(minutes=1))
        # when/then
        with patch(MODELS_PATH + ".STANDINGSSYNC_SYNC_TIMEOUT", 60):
            self.assertTrue(obj.is_sync_fresh)

    def test_should_report_sync_as_not_ok(self):
        # given
        my_dt = now()
        obj = SyncedCharacterFactory(last_sync_at=my_dt - dt.timedelta(minutes=61))
        # when/then
        with patch(MODELS_PATH + ".STANDINGSSYNC_SYNC_TIMEOUT", 60):
            self.assertFalse(obj.is_sync_fresh)


class TestSyncCharacter_UpdateWtLabelInfo(NoSocketsTestCase):
    def test_should_update_wt_label_info(self):
        # given
        synced_character = SyncedCharacterFactory()
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        character_contacts = EsiContactsContainer.from_esi_contacts(labels=[wt_label])
        # when
        synced_character._update_wt_label_info(character_contacts)
        # then
        synced_character.refresh_from_db()
        self.assertTrue(synced_character.has_war_targets_label)

    def test_should_not_update_wt_label_info(self):
        # given
        synced_character = SyncedCharacterFactory(has_war_targets_label=True)
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        character_contacts = EsiContactsContainer.from_esi_contacts(labels=[wt_label])
        # when
        synced_character._update_wt_label_info(character_contacts)
        # then
        synced_character.refresh_from_db()
        self.assertTrue(synced_character.has_war_targets_label)


class TestEveContact(NoSocketsTestCase):
    def test_str(self):
        # given
        contact = EveContactFactory(eve_entity__name="Alpha")
        # when/then
        self.assertEqual(str(contact), "Alpha")


class TestEveWar(NoSocketsTestCase):
    def test_str(self):
        # given
        aggressor = EveEntityAllianceFactory(name="Alpha")
        defender = EveEntityAllianceFactory(name="Bravo")
        war = EveWarFactory(aggressor=aggressor, defender=defender)
        # when/then
        self.assertEqual(str(war), "Alpha vs. Bravo")


class TestEveWar_UpdateFromESI(TestCaseWithClearCache):
    @pook.on
    def test_should_update_full_war_from_esi(self):
        # given
        war = EveWarEmptyFactory()
        declared = now() - dt.timedelta(days=5)
        started = now() - dt.timedelta(days=4)
        finished = now() + dt.timedelta(days=1)
        retracted = now()
        aggressor = EveEntityAllianceFactory()
        ally_1 = EveEntityAllianceFactory()
        ally_2 = EveEntityCorporationFactory()
        defender = EveEntityAllianceFactory()
        pook.get(
            make_esi_url(f"wars/{war.id}"),
            reply=HTTPStatus.OK,
            response_json={
                "aggressor": {
                    "alliance_id": aggressor.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "allies": [{"alliance_id": ally_1.id}, {"corporation_id": ally_2.id}],
                "declared": declared.isoformat(),
                "defender": {
                    "alliance_id": defender.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "finished": finished.isoformat(),
                "id": war.id,
                "mutual": False,
                "open_for_allies": True,
                "retracted": retracted.isoformat(),
                "started": started.isoformat(),
            },
        )

        # when
        war.update_from_esi()

        # then
        war.refresh_from_db()
        self.assertEqual(war.aggressor, aggressor)
        self.assertCountEqual(war.allies.all(), [ally_1, ally_2])
        self.assertEqual(war.declared, declared)
        self.assertEqual(war.defender, defender)
        self.assertEqual(war.finished, finished)
        self.assertFalse(war.is_mutual)
        self.assertTrue(war.is_open_for_allies)
        self.assertEqual(war.retracted, retracted)
        self.assertEqual(war.started, started)

    @pook.on
    def test_should_update_minimal_war_from_esi(self):
        # given
        war = EveWarEmptyFactory()
        declared = now() - dt.timedelta(days=5)
        started = now() - dt.timedelta(days=4)
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        pook.get(
            make_esi_url(f"wars/{war.id}"),
            reply=HTTPStatus.OK,
            response_json={
                "aggressor": {
                    "alliance_id": aggressor.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "declared": declared.isoformat(),
                "defender": {
                    "alliance_id": defender.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "id": war.id,
                "mutual": False,
                "open_for_allies": True,
                "started": started.isoformat(),
            },
        )

        # when
        war.update_from_esi()

        # then
        war.refresh_from_db()
        self.assertEqual(war.aggressor, aggressor)
        self.assertEqual(war.allies.count(), 0)
        self.assertEqual(war.declared, declared)
        self.assertEqual(war.defender, defender)
        self.assertIsNone(war.finished)
        self.assertFalse(war.is_mutual)
        self.assertTrue(war.is_open_for_allies)
        self.assertIsNone(war.retracted)
        self.assertEqual(war.started, started)

    @pook.on
    def test_should_update_existing_war_from_esi(self):
        # given
        war = EveWarFactory()
        declared = now() - dt.timedelta(days=5)
        started = now() - dt.timedelta(days=4)
        finished = now() + dt.timedelta(days=1)
        retracted = now()
        aggressor = EveEntityAllianceFactory()
        ally_1 = EveEntityAllianceFactory()
        ally_2 = EveEntityCorporationFactory()
        defender = EveEntityAllianceFactory()
        pook.get(
            make_esi_url(f"wars/{war.id}"),
            reply=HTTPStatus.OK,
            response_json={
                "aggressor": {
                    "alliance_id": aggressor.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "allies": [{"alliance_id": ally_1.id}, {"corporation_id": ally_2.id}],
                "declared": declared.isoformat(),
                "defender": {
                    "alliance_id": defender.id,
                    "isk_destroyed": 0,
                    "ships_killed": 0,
                },
                "finished": finished.isoformat(),
                "id": war.id,
                "mutual": False,
                "open_for_allies": True,
                "retracted": retracted.isoformat(),
                "started": started.isoformat(),
            },
        )

        # when
        war.update_from_esi()

        # then
        war.refresh_from_db()
        self.assertEqual(war.aggressor, aggressor)
        self.assertCountEqual(war.allies.all(), [ally_1, ally_2])
        self.assertEqual(war.declared, declared)
        self.assertEqual(war.defender, defender)
        self.assertEqual(war.finished, finished)
        self.assertFalse(war.is_mutual)
        self.assertTrue(war.is_open_for_allies)
        self.assertEqual(war.retracted, retracted)
        self.assertEqual(war.started, started)


class TestEveWarManager__GetOrCreateEveEntityFromParticipant(NoSocketsTestCase):
    def test_should_create_from_alliance_id(self):
        # given
        alliance = EveEntityAllianceFactory()
        data = {"alliance_id": alliance.id}
        # when
        result = _get_or_create_eve_entity_from_participant(data)
        # then
        self.assertEqual(result, alliance)

    def test_should_create_from_corporation_id(self):
        # given
        corporation = EveEntityCorporationFactory()
        data = {"corporation_id": corporation.id}
        # when
        result = _get_or_create_eve_entity_from_participant(data)
        # then
        self.assertEqual(result, corporation)

    def test_should_raise_error_when_no_id_found(self):
        # given
        data = {}
        # when/then
        with self.assertRaises(ValueError):
            _get_or_create_eve_entity_from_participant(data)
