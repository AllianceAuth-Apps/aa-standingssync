from app_utils.testing import NoSocketsTestCase

from standingssync.tests.factories import (
    EveContactFactory,
    EveWarEmptyFactory,
    EveWarFactory,
    SyncedCharacterFactory,
    SyncManagerFactory,
)


class TestEveContactFactory(NoSocketsTestCase):
    def test_basic(self):
        x = EveContactFactory()
        self.assertEqual(x.standing, 5)
        self.assertFalse(x.is_war_target)

    def test_should_create_war_target(self):
        x = EveContactFactory(is_war_target=True)
        self.assertEqual(x.standing, -10)
        self.assertTrue(x.is_war_target)


class TestSyncedCharacterFactory(NoSocketsTestCase):
    def test_can_create_empty(self):
        sc = SyncedCharacterFactory()
        self.assertTrue(sc)

    def test_should_create_alt_outside_alliance_with_main_in_alliance(self):
        sm = SyncManagerFactory()
        sc = SyncedCharacterFactory(manager=sm)
        main = sc.character_ownership.user.profile.main_character
        self.assertEqual(main.alliance_id, sm.alliance.alliance_id)
        self.assertNotEqual(sc.character, main)
        self.assertNotEqual(sc.character.alliance_id, sm.alliance.alliance_id)


class TestEveWarFactory(NoSocketsTestCase):
    def test_basic(self):
        war_1 = EveWarFactory()
        self.assertTrue(war_1.id)
        war_2 = EveWarEmptyFactory()
        self.assertTrue(war_2.id)
