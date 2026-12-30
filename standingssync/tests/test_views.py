from http import HTTPStatus
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase
from django.urls import reverse
from esi.models import Token
from eveuniverse.tests.testdata.factories_2 import EveEntityCharacterFactory

from allianceauth.eveonline.models import EveCharacter
from app_utils.testdata_factories import (
    EveAllianceInfoFactory,
    EveCharacterFactory,
    UserMainFactory,
)
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingssync import views
from standingssync.models import SyncedCharacter, SyncManager
from standingssync.tests.factories import (
    EveContactFactory,
    SyncedCharacterFactory,
    SyncManagerFactory,
    UserMainDefaultFactory,
    UserMainManagerFactory,
)

MODULE_PATH = "standingssync.views"


class TestMainScreen(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.factory = RequestFactory()

        cls.user_manager = UserMainManagerFactory()
        cls.sync_manager = SyncManagerFactory(user=cls.user_manager)
        cls.user_normal = UserMainDefaultFactory(
            main_character__alliance_id=cls.sync_manager.alliance.alliance_id
        )
        cls.sync_char = SyncedCharacterFactory(
            manager=cls.sync_manager, user=cls.user_manager
        )

        cls.user_no_permission = UserMainFactory()

    def test_should_redirect_to_main_page(self):
        # given
        request = self.factory.get(reverse("standingssync:characters"))
        request.user = self.user_normal
        # when
        response = views.index(request)
        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))

    def test_user_with_permission_can_open_app(self):
        request = self.factory.get(reverse("standingssync:characters"))
        request.user = self.user_normal
        response = views.characters(request)
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_user_wo_permission_can_not_open_app(self):
        request = self.factory.get(reverse("standingssync:characters"))
        request.user = self.user_no_permission
        response = views.characters(request)
        self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def test_should_show_page_title_in_header_and_browser_tab(self):
        cases = [
            ("standingssync:characters", "My Characters"),
            ("standingssync:wars", "Current Wars"),
        ]
        self.client.force_login(self.user_normal)
        for url_name, title in cases:
            with self.subTest(url_name=url_name):
                # when
                response = self.client.get(reverse(url_name))
                # then
                self.assertContains(response, f"<title>{title} - Standings Sync")
                self.assertInHTML(
                    f'<h1 class="page-header text-center">{title}</h1>',
                    response.content.decode(),
                )

    def test_user_can_remove_own_sync_char(self):
        # given
        sync_char = SyncedCharacterFactory(
            manager=self.sync_manager, user=self.user_normal
        )
        self.client.force_login(self.user_normal)
        # when
        response = self.client.post(
            reverse("standingssync:remove_character", args=(sync_char.pk,))
        )
        # then
        self.assertRedirects(response, reverse("standingssync:characters"))
        self.assertFalse(SyncedCharacter.objects.filter(pk=sync_char.pk).exists())

    def test_user_can_not_remove_sync_char_of_other_user(self):
        # given
        self.client.force_login(self.user_normal)
        # when
        response = self.client.post(
            reverse("standingssync:remove_character", args=(self.sync_char.pk,))
        )
        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertTrue(SyncedCharacter.objects.filter(pk=self.sync_char.pk).exists())

    def test_should_not_remove_sync_char_on_get_request(self):
        # given
        sync_char = SyncedCharacterFactory(
            manager=self.sync_manager, user=self.user_normal
        )
        self.client.force_login(self.user_normal)
        # when
        response = self.client.get(
            reverse("standingssync:remove_character", args=(sync_char.pk,))
        )
        # then
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        self.assertTrue(SyncedCharacter.objects.filter(pk=sync_char.pk).exists())


@patch(MODULE_PATH + ".tasks.run_character_sync")
@patch(MODULE_PATH + ".messages")
class TestAddSyncChar(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

        alliance = EveAllianceInfoFactory()
        character = EveCharacterFactory(corporation__alliance=alliance)
        cls.user_manager = UserMainManagerFactory(main_character__character=character)
        cls.sync_manager = SyncManagerFactory(user=cls.user_manager)

        cls.character_normal = EveCharacterFactory(corporation__alliance=alliance)
        cls.user_normal = UserMainDefaultFactory(
            main_character__character=cls.character_normal
        )

    def make_request(
        self, user: User, character: EveCharacter, manager_pk: int | None = None
    ):
        manager_pk = manager_pk or self.sync_manager.pk
        token: Token = user.token_set.get(character_id=character.character_id)
        token.character_id = character.character_id
        request = self.factory.get(
            reverse("standingssync:add_character", args=(manager_pk,))
        )
        request.user = user
        request.token = token  # type: ignore
        middleware = SessionMiddleware(Mock())
        middleware.process_request(request)
        orig_view = views.add_character.__wrapped__.__wrapped__.__wrapped__
        return orig_view(request, token, manager_pk)

    def test_user_can_add_blue_alt(self, mock_messages, mock_run_character_sync):
        # given
        alt_character = EveCharacterFactory()
        add_character_to_user(self.user_normal, alt_character)
        EveContactFactory(
            manager=self.sync_manager,
            eve_entity=EveEntityCharacterFactory(id=alt_character.character_id),
            standing=10,
        )

        # when
        response = self.make_request(self.user_normal, alt_character)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))
        self.assertTrue(mock_messages.success.called)
        self.assertTrue(mock_run_character_sync.delay.called)
        self.assertTrue(
            SyncedCharacter.objects.filter(manager=self.sync_manager)
            .filter(character_ownership__character=alt_character)
            .exists()
        )

    def test_users_can_not_add_alliance_members(
        self, mock_messages, mock_run_character_sync
    ):
        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.1):
            response = self.make_request(self.user_normal, self.character_normal)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))
        self.assertTrue(mock_messages.warning.called)
        self.assertFalse(mock_run_character_sync.delay.called)

    @patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0)
    def test_user_can_add_neutral_alt(self, mock_messages, mock_run_character_sync):
        # given
        alt_character = EveCharacterFactory()
        add_character_to_user(self.user_normal, alt_character)

        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0):
            response = self.make_request(self.user_normal, alt_character)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))
        self.assertTrue(mock_messages.success.called)
        self.assertTrue(mock_run_character_sync.delay.called)
        self.assertTrue(
            SyncedCharacter.objects.filter(manager=self.sync_manager)
            .filter(character_ownership__character=alt_character)
            .exists()
        )

    def test_user_can_not_add_non_blue_alt(
        self, mock_messages, mock_run_character_sync
    ):
        # given
        alt_character = EveCharacterFactory()
        add_character_to_user(self.user_normal, alt_character)

        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.1):
            response = self.make_request(self.user_normal, alt_character)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))
        self.assertTrue(mock_messages.warning.called)
        self.assertFalse(mock_run_character_sync.delay.called)
        self.assertFalse(
            SyncedCharacter.objects.filter(manager=self.sync_manager)
            .filter(character_ownership__character=alt_character)
            .exists()
        )

    def test_can_handle_missing_alliance_character(
        self, mock_messages, mock_run_character_sync
    ):
        # given
        sm = SyncManagerFactory(character_ownership=None)
        main = EveCharacterFactory(corporation__alliance=sm.alliance)
        user = UserMainDefaultFactory(main_character__character=main)
        alt_character = EveCharacterFactory()
        add_character_to_user(user, alt_character)
        EveContactFactory(
            manager=sm,
            eve_entity=EveEntityCharacterFactory(id=alt_character.character_id),
            standing=10,
        )
        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.1):
            response = self.make_request(user, alt_character, sm.pk)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:characters"))
        self.assertFalse(mock_messages.warning.called)
        self.assertTrue(mock_run_character_sync.delay.called)
        self.assertTrue(
            SyncedCharacter.objects.filter(manager=sm)
            .filter(character_ownership__character=alt_character)
            .exists()
        )

    @patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_user_can_choose_alliance_of_an_alt(
        self, mock_messages, mock_run_character_sync
    ):
        # given
        user = UserMainDefaultFactory(
            main_character__character=EveCharacterFactory(
                corporation__alliance=self.sync_manager.alliance
            )
        )
        other_manager = SyncManagerFactory()
        member = EveCharacterFactory(corporation__alliance=other_manager.alliance)
        add_character_to_user(user, member)
        alt_character = EveCharacterFactory()
        add_character_to_user(user, alt_character)

        # when
        self.make_request(user, alt_character, other_manager.pk)

        # then
        self.assertTrue(mock_messages.success.called)
        self.assertTrue(mock_run_character_sync.delay.called)
        synced_character = SyncedCharacter.objects.get()
        self.assertEqual(synced_character.manager, other_manager)
        self.assertEqual(synced_character.character, alt_character)

    @patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_show_warning_when_user_can_not_use_manager(
        self, mock_messages, mock_run_character_sync
    ):
        alt_character = EveCharacterFactory()
        add_character_to_user(self.user_normal, alt_character)
        cases = [
            ("no character in alliance", SyncManagerFactory().pk),
            ("manager does not exist", 999_999_999),
        ]
        for name, manager_pk in cases:
            with self.subTest(name):
                mock_messages.reset_mock()
                # when
                response = self.make_request(
                    self.user_normal, alt_character, manager_pk
                )
                # then
                self.assertRedirects(
                    response,
                    reverse("standingssync:characters"),
                    fetch_redirect_response=False,
                )
                self.assertTrue(mock_messages.warning.called)
                self.assertFalse(mock_run_character_sync.delay.called)
                self.assertFalse(SyncedCharacter.objects.exists())

    @patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_should_not_switch_alliance_of_synced_character(
        self, mock_messages, mock_run_character_sync
    ):
        # given
        alt_character = EveCharacterFactory()
        ownership = add_character_to_user(self.user_normal, alt_character)
        other_manager = SyncManagerFactory()
        SyncedCharacterFactory(manager=other_manager, character_ownership=ownership)

        # when
        self.make_request(self.user_normal, alt_character)

        # then
        self.assertIn(
            str(other_manager.alliance), mock_messages.warning.call_args.args[1]
        )
        self.assertFalse(mock_run_character_sync.delay.called)
        self.assertEqual(SyncedCharacter.objects.get().manager, other_manager)

    @patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
    def test_can_add_character_again_for_same_alliance(
        self, mock_messages, mock_run_character_sync
    ):
        # given
        alt_character = EveCharacterFactory()
        ownership = add_character_to_user(self.user_normal, alt_character)
        SyncedCharacterFactory(manager=self.sync_manager, character_ownership=ownership)

        # when
        self.make_request(self.user_normal, alt_character)

        # then
        self.assertTrue(mock_messages.success.called)
        self.assertTrue(mock_run_character_sync.delay.called)
        self.assertEqual(SyncedCharacter.objects.count(), 1)


@patch(MODULE_PATH + ".STANDINGSSYNC_CHAR_MIN_STANDING", 0.0)
@patch(MODULE_PATH + ".tasks.run_character_sync")
class TestAddSyncCharTokenSelection(NoSocketsTestCase):
    def test_should_add_character_for_chosen_alliance(self, mock_run_character_sync):
        # given
        manager = SyncManagerFactory()
        member = EveCharacterFactory(corporation__alliance=manager.alliance)
        user = UserMainDefaultFactory(main_character__character=member)
        alt_character = EveCharacterFactory()
        add_character_to_user(
            user, alt_character, scopes=SyncedCharacter.get_esi_scopes()
        )
        token = user.token_set.get(character_id=alt_character.character_id)
        self.client.force_login(user)
        # when
        response = self.client.post(
            reverse("standingssync:add_character", args=(manager.pk,)),
            {"_token": token.pk},
        )
        # then
        self.assertRedirects(response, reverse("standingssync:characters"))
        synced_character = SyncedCharacter.objects.get()
        self.assertEqual(synced_character.manager, manager)
        self.assertEqual(synced_character.character, alt_character)


class TestCharactersPage(NoSocketsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.manager_b, cls.manager_a, cls.manager_other = (
            SyncManagerFactory(
                alliance=EveAllianceInfoFactory(alliance_name=alliance_name)
            )
            for alliance_name in ["Bravo", "Alpha", "Other"]
        )
        cls.user = UserMainDefaultFactory(
            main_character__character=EveCharacterFactory(
                corporation__alliance=cls.manager_b.alliance
            )
        )
        member = EveCharacterFactory(corporation__alliance=cls.manager_a.alliance)
        add_character_to_user(cls.user, member)

    def setUp(self):
        self.client.force_login(self.user)

    def test_should_list_alliances_the_user_has_a_character_in(self):
        # when
        response = self.client.get(reverse("standingssync:characters"))
        # then
        self.assertEqual(
            [obj["name"] for obj in response.context["alliances"]], ["Alpha", "Bravo"]
        )
        for manager, is_shown in [
            (self.manager_a, True),
            (self.manager_b, True),
            (self.manager_other, False),
        ]:
            url = reverse("standingssync:add_character", args=(manager.pk,))
            self.assertEqual(f'href="{url}"' in response.content.decode(), is_shown)

    def test_should_show_counts_and_overflow_per_alliance(self):
        # given
        EveContactFactory.create_batch(2, manager=self.manager_a)
        EveContactFactory(manager=self.manager_a, is_war_target=True)
        EveContactFactory(manager=self.manager_b)
        cases = [
            # (replace_contacts, add_war_targets, want for alliance A)
            (True, True, (2, 1, True)),
            (True, False, (2, 0, False)),
            (False, True, (0, 1, False)),
            (False, False, (0, 0, False)),
        ]
        for replace_contacts, add_war_targets, want in cases:
            with (
                self.subTest(replace=replace_contacts, war_targets=add_war_targets),
                patch(
                    MODULE_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", replace_contacts
                ),
                patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", add_war_targets),
                patch(MODULE_PATH + ".MAX_CHARACTER_CONTACTS", 2),
            ):
                # when
                response = self.client.get(reverse("standingssync:characters"))
                # then
                row_a, row_b = response.context["alliances"]
                got = tuple(
                    row_a[key]
                    for key in ("contacts_count", "war_targets_count", "overflow")
                )
                self.assertEqual(got, want)
                self.assertFalse(row_b["overflow"])
                self.assertEqual(
                    "Too many contacts" in response.content.decode(), want[2]
                )

    def test_should_show_own_synced_characters_with_their_alliance(self):
        # given
        for manager in [self.manager_a, self.manager_b]:
            ownership = add_character_to_user(self.user, EveCharacterFactory())
            SyncedCharacterFactory(manager=manager, character_ownership=ownership)
        SyncedCharacterFactory(manager=self.manager_a)  # other user
        # when
        response = self.client.get(reverse("standingssync:characters"))
        # then
        self.assertCountEqual(
            [obj["alliance"] for obj in response.context["synced_characters"]],
            ["Alpha", "Bravo"],
        )

    def test_should_show_message_when_no_alliance_available(self):
        # given
        self.client.force_login(UserMainDefaultFactory())
        # when
        response = self.client.get(reverse("standingssync:characters"))
        # then
        self.assertEqual(response.context["alliances"], [])
        self.assertContains(response, "None of your characters is a member")


@patch(MODULE_PATH + ".tasks")
@patch(MODULE_PATH + ".messages")
class TestAddAllianceManager(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

    def make_request(self, user: User):
        character: EveCharacter = user.profile.main_character
        token: Token = user.token_set.get(character_id=character.character_id)
        token.character_id = character.character_id
        request = self.factory.get(reverse("standingssync:add_alliance_manager"))
        request.user = user
        request.token = token  # type: ignore
        middleware = SessionMiddleware(Mock())
        middleware.process_request(request)
        orig_view = views.add_alliance_manager.__wrapped__.__wrapped__.__wrapped__
        return orig_view(request, token)

    def test_user_with_permission_can_add_alliance_manager(
        self, mock_messages, mock_tasks
    ):
        # given
        user = UserMainManagerFactory()

        # when
        response = self.make_request(user)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:index"))
        self.assertTrue(mock_messages.success.called)
        self.assertTrue(mock_tasks.run_manager_sync.delay.called)
        self.assertTrue(SyncManager.objects.exists())

    # def test_user_wo_permission_can_not_add_alliance_manager(
    #     self, mock_messages, mock_tasks
    # ):
    #     # given
    #     user = UserMainSyncerFactory()

    #     # when
    #     response = self.make_request(user)

    #     # then
    #     self.assertEqual(response.status_code, HTTPStatus.FOUND)
    #     self.assertEqual(response.url, reverse("standingssync:index"))
    #     self.assertFalse(mock_messages.success.called)
    #     self.assertFalse(mock_tasks.run_manager_sync.delay.called)
    #     self.assertFalse(SyncManager.objects.exists())

    def test_should_sync_wars_when_adding_alliance_char_and_feature_enabled(
        self, mock_messages, mock_tasks
    ):
        # given
        user = UserMainManagerFactory()

        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True):
            self.make_request(user)

        # then
        self.assertTrue(mock_tasks.sync_all_wars.delay.called)

    def test_should_not_sync_wars_when_adding_alliance_char_and_feature_disabled(
        self, mock_messages, mock_tasks
    ):
        # given
        user = UserMainManagerFactory()

        # when
        with patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False):
            self.make_request(user)

        # then
        self.assertFalse(mock_tasks.sync_all_wars.delay.called)

    def test_character_for_manager_must_be_alliance_member(
        self, mock_messages, mock_tasks
    ):
        # given
        character = EveCharacterFactory(alliance_id=None, alliance_name="")
        user = UserMainManagerFactory(main_character__character=character)

        # when
        response = self.make_request(user)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("standingssync:index"))
        self.assertTrue(mock_messages.warning.called)
        self.assertFalse(mock_tasks.run_manager_sync.delay.called)
        self.assertFalse(SyncManager.objects.exists())
