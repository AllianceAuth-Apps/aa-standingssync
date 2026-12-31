import datetime as dt
from unittest.mock import MagicMock, patch

from django.utils.timezone import now
from eveuniverse.models import EveEntity
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCorporationFactory,
)

from app_utils.testdata_factories import (
    EveAllianceInfoFactory,
    EveCharacterFactory,
    UserFactory,
)
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingssync.models import EveWar, SyncManager
from standingssync.tests.factories import (
    EveContactFactory,
    EveWarEmptyFactory,
    EveWarFactory,
    SyncManagerFactory,
    UserMainDefaultFactory,
)
from standingssync.tests.helpers import extract

MANAGERS_PATH = "standingssync.managers"


class TestEveContactManager(NoSocketsTestCase):
    def test_grouped_by_standing(self):
        # given
        sync_manager = SyncManagerFactory()

        contact_terrible = EveContactFactory(
            manager=sync_manager,
            standing=-10.0,
        )
        contact_bad = EveContactFactory(
            manager=sync_manager,
            standing=-5.0,
        )
        contact_neutral = EveContactFactory(
            manager=sync_manager,
            standing=0.0,
        )
        contact_good = EveContactFactory(
            manager=sync_manager,
            standing=5.0,
        )
        contact_excellent = EveContactFactory(
            manager=sync_manager,
            standing=10.0,
        )

        expected = {
            -10.0: {contact_terrible},
            -5.0: {contact_bad},
            0.0: {contact_neutral},
            5.0: {contact_good},
            10.0: {contact_excellent},
        }

        # when
        result = sync_manager.contacts.grouped_by_standing()

        # then
        self.maxDiff = None
        self.assertDictEqual(result, expected)
        self.assertListEqual(list(result.keys()), list(expected.keys()))

    def test_apply_filters_should_keep_contact_with_unresolved_category(self):
        # given
        sync_manager = SyncManagerFactory(exclude_character_contacts=True)
        contact = EveContactFactory(
            manager=sync_manager, eve_entity=EveEntity.objects.create(id=1234567)
        )

        # when
        result = sync_manager.contacts.apply_filters()

        # then
        self.assertSetEqual(set(result), {contact})


class TestEveWarManagerWarTargets(NoSocketsTestCase):
    def test_should_return_defender_and_allies_for_aggressor(self):
        # given
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        ally_1 = EveEntityAllianceFactory()
        ally_2 = EveEntityAllianceFactory()
        EveWarFactory(aggressor=aggressor, defender=defender, allies=[ally_1, ally_2])
        alliance = EveAllianceInfoFactory(alliance_id=aggressor.id)
        # when
        result = EveWar.objects.alliance_war_targets(alliance)
        # then
        self.assertSetEqual(
            {obj.id for obj in result}, {defender.id, ally_1.id, ally_2.id}
        )

    def test_should_return_aggressor_for_defender(self):
        # given
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        ally = EveEntityAllianceFactory()
        EveWarFactory(aggressor=aggressor, defender=defender, allies=[ally])
        alliance = EveAllianceInfoFactory(alliance_id=defender.id)
        # when
        result = EveWar.objects.alliance_war_targets(alliance)
        # then
        self.assertSetEqual({obj.id for obj in result}, {aggressor.id})

    def test_should_return_aggressor_for_ally(self):
        # given
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        ally = EveEntityAllianceFactory()
        EveWarFactory(aggressor=aggressor, defender=defender, allies=[ally])
        alliance = EveAllianceInfoFactory(alliance_id=ally.id)
        # when
        result = EveWar.objects.alliance_war_targets(alliance)
        # then
        self.assertSetEqual({obj.id for obj in result}, {aggressor.id})


class TestEveWarManagerPendingWarTargets(NoSocketsTestCase):
    def test_should_return_opponents_for_each_role(self):
        # given
        aggressor = EveEntityAllianceFactory()
        defender = EveEntityAllianceFactory()
        ally = EveEntityAllianceFactory()
        EveWarFactory(
            aggressor=aggressor, defender=defender, allies=[ally], is_pending=True
        )
        cases = [
            ("aggressor", aggressor, {defender.id, ally.id}),
            ("defender", defender, {aggressor.id}),
            ("ally", ally, {aggressor.id}),
        ]
        for role, entity, want in cases:
            with self.subTest(role=role):
                alliance = EveAllianceInfoFactory(alliance_id=entity.id)
                # when
                result = EveWar.objects.alliance_pending_war_targets(alliance)
                # then
                self.assertSetEqual({obj.id for obj in result}, want)

    def test_should_not_return_targets_of_active_wars(self):
        # given
        entity = EveEntityAllianceFactory()
        opponent = EveEntityAllianceFactory()
        EveWarFactory(aggressor=entity, defender=opponent)
        EveWarFactory(aggressor=opponent, defender=entity, is_pending=True)
        alliance = EveAllianceInfoFactory(alliance_id=entity.id)
        # when
        result = EveWar.objects.alliance_pending_war_targets(alliance)
        # then
        self.assertEqual(result.count(), 0)


class TestEveWarQuerySet_PendingWars(NoSocketsTestCase):
    def test_should_return_pending_wars_only(self):
        # given
        pending = EveWarFactory(is_pending=True)
        EveWarFactory()  # active
        EveWarFactory(is_finished=True)
        EveWarFactory(is_pending=True, is_finished=True)
        EveWarEmptyFactory()
        # when
        result = EveWar.objects.pending_wars()
        # then
        self.assertSetEqual(set(result), {pending})


class TestEveWarQueryset(NoSocketsTestCase):
    def test_should_return_wars_of_alliance_only(self):
        # given
        alliance_entity = EveEntityAllianceFactory()
        alliance = EveAllianceInfoFactory(alliance_id=alliance_entity.id)
        other_1 = EveEntityAllianceFactory()
        other_2 = EveEntityAllianceFactory()
        war_1 = EveWarFactory(aggressor=alliance_entity, defender=other_1)
        war_2 = EveWarFactory(aggressor=other_1, defender=alliance_entity)
        war_3 = EveWarFactory(
            aggressor=other_1, defender=other_2, allies=[alliance_entity]
        )
        EveWarFactory(aggressor=other_1, defender=other_2)

        # when
        qs = EveWar.objects.alliance_wars(alliance)

        # then
        expected = {war_1.id, war_2.id, war_3.id}
        result = set(qs.values_list("id", flat=True))
        self.assertSetEqual(expected, result)

    def test_should_return_non_empty_wars(self):
        # given
        war = EveWarFactory()
        EveWarEmptyFactory()

        # when
        got = EveWar.objects.non_empty()

        # then
        self.assertCountEqual(got, [war])

    def test_should_return_empty_wars(self):
        # given
        EveWarFactory()
        war = EveWarEmptyFactory()

        # when
        got = EveWar.objects.empty()

        # then
        self.assertCountEqual(got, [war])

    def test_should_return_wars_that_need_update_only(self):
        # given
        EveWarFactory()  # should not include recently synced active wars
        EveWarFactory(finished=now())  # should not include finished wars
        war_1 = EveWarEmptyFactory()  # should include empty wars
        with patch("django.utils.timezone.now") as m:
            m.return_value = now() - dt.timedelta(hours=1, seconds=1)
            war_2 = EveWarFactory()  # should include stale active wars
            EveWarFactory(finished=now())  # should not include stale finished wars

        # when
        got = EveWar.objects.needs_update()

        # then
        want = [war_1, war_2]
        self.assertCountEqual(got, want)


class TestEveWarQueryset_ParticipantWars(NoSocketsTestCase):
    def test_should_return_wars_of_given_entities_once(self):
        # given
        entity_1, entity_2 = EveEntityAllianceFactory.create_batch(2)
        war_aggressor = EveWarFactory(aggressor=entity_1)
        war_defender = EveWarFactory(defender=entity_2)
        war_ally = EveWarFactory(allies=[EveEntityAllianceFactory(), entity_1])
        war_shared = EveWarFactory(aggressor=entity_1, allies=[entity_2])
        EveWarFactory(allies=[EveEntityAllianceFactory()])  # unrelated
        # when
        result = EveWar.objects.participant_wars({entity_1.id, entity_2.id})
        # then
        self.assertCountEqual(
            result, [war_aggressor, war_defender, war_ally, war_shared]
        )

    def test_should_return_nothing_when_no_entities_given(self):
        # given
        EveWarFactory()
        # when
        result = EveWar.objects.participant_wars(set())
        # then
        self.assertFalse(result.exists())


class TestEveWarManager_CountForUser(NoSocketsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = UserMainDefaultFactory()
        main = cls.user.profile.main_character
        cls.alliance = EveEntityAllianceFactory(id=main.alliance_id)
        cls.corporation = EveEntityCorporationFactory(id=main.corporation_id)

    def test_should_count_unfinished_wars_only(self):
        # given
        long_ago = now() - dt.timedelta(days=5)
        params = {"aggressor": self.alliance}
        EveWarFactory(declared=long_ago, **params)  # ongoing
        EveWarFactory(declared=long_ago, retracted=now(), **params)
        EveWarFactory(  # concluding
            declared=long_ago, finished=now() + dt.timedelta(hours=1), **params
        )
        EveWarFactory(declared=now() - dt.timedelta(hours=1), **params)  # pending
        EveWarFactory(  # finished recently
            declared=long_ago, finished=now() - dt.timedelta(hours=1), **params
        )
        EveWarFactory(declared=long_ago)  # unrelated
        # when
        result = EveWar.objects.count_for_user(self.user)
        # then
        self.assertEqual((result.active, result.pending, result.total), (3, 1, 4))

    def test_should_count_shared_war_once(self):
        # given
        EveWarFactory(
            declared=now() - dt.timedelta(days=5),
            allies=[EveEntityAllianceFactory(), self.alliance, self.corporation],
        )
        # when
        result = EveWar.objects.count_for_user(self.user)
        # then
        self.assertEqual(result.total, 1)

    def test_should_return_zero_when_user_has_no_characters(self):
        # given
        EveWarFactory(declared=now() - dt.timedelta(days=5))
        # when
        result = EveWar.objects.count_for_user(UserFactory())
        # then
        self.assertEqual(result.total, 0)


class TestEveWarManager_ActiveWars(NoSocketsTestCase):
    def test_should_return_started_war_as_defender(self):
        # given
        sync_manager = SyncManagerFactory()
        war = EveWarFactory(
            defender=EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id),
            declared=now() - dt.timedelta(days=2),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_return_started_war_as_attacker(self):
        # given
        sync_manager = SyncManagerFactory()
        war = EveWarFactory(
            aggressor=EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id),
            declared=now() - dt.timedelta(days=2),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_return_started_war_as_ally(self):
        # given
        sync_manager = SyncManagerFactory()
        war = EveWarFactory(
            allies=[EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id)],
            declared=now() - dt.timedelta(days=2),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_return_war_about_to_finish(self):
        # given
        sync_manager = SyncManagerFactory()
        war = EveWarFactory(
            defender=EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id),
            declared=now() - dt.timedelta(days=2),
            finished=now() + dt.timedelta(days=1),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_not_return_finished_war(self):
        # given
        sync_manager = SyncManagerFactory()
        EveWarFactory(
            defender=EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id),
            declared=now() - dt.timedelta(days=2),
            finished=now() - dt.timedelta(days=1),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 0)

    def test_should_not_return_war_not_yet_started(self):
        # given
        sync_manager = SyncManagerFactory()
        EveWarFactory(
            defender=EveEntityAllianceFactory(id=sync_manager.alliance.alliance_id),
            declared=now() - dt.timedelta(days=1),
            started=now() + dt.timedelta(hours=4),
        )
        # when
        result = EveWar.objects.active_wars()
        # then
        self.assertEqual(result.count(), 0)


class TestEveWarManager_Annotations(NoSocketsTestCase):
    def test_should_annotate_state(self):
        # given
        war_pending = EveWarFactory(declared=now())
        war_ongoing = EveWarFactory(declared=now() - dt.timedelta(hours=24))
        war_concluding = EveWarFactory(finished=now() + dt.timedelta(hours=24))
        war_retracted = EveWarFactory(retracted=now())
        war_finished = EveWarFactory(finished=now() - dt.timedelta(hours=1))
        war_unknown = EveWarEmptyFactory()

        # when
        qs = EveWar.objects.annotate_state()

        # then
        self.assertEqual(qs.get(id=war_pending.id).state, EveWar.State.PENDING.value)
        self.assertEqual(qs.get(id=war_ongoing.id).state, EveWar.State.ONGOING.value)
        self.assertEqual(
            qs.get(id=war_concluding.id).state, EveWar.State.CONCLUDING.value
        )
        self.assertEqual(
            qs.get(id=war_retracted.id).state, EveWar.State.RETRACTED.value
        )
        self.assertEqual(qs.get(id=war_finished.id).state, EveWar.State.FINISHED.value)
        self.assertEqual(qs.get(id=war_unknown.id).state, EveWar.State.UNKNOWN.value)

    def test_should_annotate_is_active(self):
        # given
        war_pending = EveWarFactory(declared=now())
        war_ongoing = EveWarFactory(declared=now() - dt.timedelta(hours=24))
        war_concluding = EveWarFactory(finished=now() + dt.timedelta(hours=24))
        war_retracted = EveWarFactory(retracted=now())
        war_finished = EveWarFactory(finished=now() - dt.timedelta(hours=1))
        # when
        qs = EveWar.objects.annotate_state().annotate_is_active()
        # then
        self.assertFalse(qs.get(id=war_pending.id).is_active)
        self.assertTrue(qs.get(id=war_ongoing.id).is_active)
        self.assertTrue(qs.get(id=war_concluding.id).is_active)
        self.assertTrue(qs.get(id=war_retracted.id).is_active)
        self.assertFalse(qs.get(id=war_finished.id).is_active)


class TestEveWarManager_CurrentWars(NoSocketsTestCase):
    def test_should_return_recently_declared_war(self):
        # given
        war = EveWarFactory(declared=now())
        # when
        result = EveWar.objects.current_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_return_recently_finished_war(self):
        # given
        war = EveWarFactory(finished=now() - dt.timedelta(hours=23))
        # when
        result = EveWar.objects.current_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)

    def test_should_return_active_war(self):
        # given
        war = EveWarFactory(declared=now() - dt.timedelta(days=2))
        # when
        result = EveWar.objects.current_wars()
        # then
        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first(), war)


class TestEveWarManager_SyncKnownWars(NoSocketsTestCase):
    @patch(MANAGERS_PATH + ".esi_api.fetch_war_ids")
    def test_should_sync_wars(self, mock_fetch_war_ids_from_esi: MagicMock):
        # given
        mock_fetch_war_ids_from_esi.return_value = {99, 98, 42}
        EveWarFactory(id=42, finished=now() - dt.timedelta(days=1))
        # when
        EveWar.objects.sync_known_wars()
        # then
        args, _ = mock_fetch_war_ids_from_esi.call_args
        self.assertEqual(args[0], 42)
        got = extract(EveWar.objects, "id")
        want = {99, 98, 42}
        self.assertSetEqual(got, want)


class TestEveWarManager_UpdatedPercentage(NoSocketsTestCase):
    def test_should_return_correct_percentage(self):
        # given
        EveWarFactory()
        EveWarFactory()
        EveWarFactory()
        EveWarEmptyFactory()

        # when
        got = EveWar.objects.updated_percentage()

        # then
        self.assertEqual(got, 0.75)

    def test_should_return_1_when_completed(self):
        # given
        EveWarFactory()
        EveWarFactory()
        EveWarFactory()

        # when
        got = EveWar.objects.updated_percentage()

        # then
        self.assertEqual(got, 1)

    def test_should_return_0_when_no_wars(self):
        # when
        got = EveWar.objects.updated_percentage()

        # then
        self.assertEqual(got, 0)


class TestSyncManagerManager_FilterForUser(NoSocketsTestCase):
    def test_should_return_managers_for_alliances_of_all_characters(self):
        # given
        manager_main, manager_alt, _other = SyncManagerFactory.create_batch(3)
        main = EveCharacterFactory(corporation__alliance=manager_main.alliance)
        user = UserMainDefaultFactory(main_character__character=main)
        for alliance in [manager_main.alliance, manager_alt.alliance]:
            alt = EveCharacterFactory(corporation__alliance=alliance)
            add_character_to_user(user, alt)
        # when
        result = SyncManager.objects.filter_for_user(user)
        # then
        self.assertCountEqual(result, [manager_main, manager_alt])

    def test_should_return_nothing_when_no_character_in_a_configured_alliance(self):
        # given
        manager = SyncManagerFactory()
        member = EveCharacterFactory(corporation__alliance=manager.alliance)
        UserMainDefaultFactory(main_character__character=member)  # other user
        user = UserMainDefaultFactory()
        no_alliance = EveCharacterFactory(alliance_id=None, alliance_name="")
        add_character_to_user(user, no_alliance)
        # when
        result = SyncManager.objects.filter_for_user(user)
        # then
        self.assertFalse(result.exists())

    def test_should_return_nothing_when_user_has_no_characters(self):
        # given
        SyncManagerFactory()
        # when
        result = SyncManager.objects.filter_for_user(UserFactory())
        # then
        self.assertFalse(result.exists())
