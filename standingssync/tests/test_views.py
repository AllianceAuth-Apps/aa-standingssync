import datetime as dt
from http import HTTPStatus
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.timezone import now
from esi.models import Token
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
)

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
    EveWarEmptyFactory,
    EveWarFactory,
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
            ("standingssync:characters", "Characters"),
            ("standingssync:wars", "Wars"),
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

    def test_should_always_show_link_to_wars_page(self):
        self.client.force_login(self.user_normal)
        for is_enabled in [True, False]:
            with (
                self.subTest(add_war_targets=is_enabled),
                patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", is_enabled),
            ):
                # when
                response = self.client.get(reverse("standingssync:characters"))
                # then
                self.assertContains(response, f'href="{reverse("standingssync:wars")}"')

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

    @patch(MODULE_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", True)
    @patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True)
    def test_should_not_show_counts_when_alliance_has_not_been_synced_yet(self):
        # given
        self.manager_a.last_sync_at = None
        self.manager_a.save()
        # when
        response = self.client.get(reverse("standingssync:characters"))
        # then
        row_a, row_b = response.context["alliances"]
        self.assertTrue(row_a["is_sync_pending"])
        self.assertFalse(row_b["is_sync_pending"])
        self.assertContains(response, "Sync pending", count=1)
        self.assertContains(response, "<td>0</td>", count=2, html=True)  # alliance B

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

    def test_should_show_sync_status_and_label_hint_independently(self):
        fresh = now()
        outdated = now() - dt.timedelta(days=1)
        cases = [
            # (last_sync_at, has_label, want status, want hint)
            (fresh, True, "synced", False),
            (fresh, None, "synced", False),
            (fresh, False, "synced", True),
            (outdated, True, "outdated", False),
            (outdated, False, "outdated", True),
            (None, None, "pending", False),
        ]
        markers = {
            "synced": "fa-check text-success",
            "outdated": "Sync is outdated",
            "pending": "Sync pending",
        }
        ownership = add_character_to_user(self.user, EveCharacterFactory())
        for last_sync_at, has_label, want_status, want_hint in cases:
            with (
                self.subTest(status=want_status, has_label=has_label),
                patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", True),
            ):
                SyncedCharacter.objects.all().delete()
                SyncedCharacterFactory(
                    manager=self.manager_a,
                    character_ownership=ownership,
                    last_sync_at=last_sync_at,
                    has_war_targets_label=has_label,
                )
                # when
                response = self.client.get(reverse("standingssync:characters"))
                # then
                html = response.content.decode()
                got = [name for name, marker in markers.items() if marker in html]
                self.assertEqual(got, [want_status])
                self.assertEqual(
                    "Please create a contact label with the name" in html, want_hint
                )
                self.assertEqual(
                    'class="character-has-errors"' in html, want_status == "outdated"
                )

    @patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", False)
    @patch(MODULE_PATH + ".STANDINGSSYNC_REPLACE_CONTACTS", False)
    def test_should_show_error_when_no_sync_feature_is_enabled(self):
        # given
        ownership = add_character_to_user(self.user, EveCharacterFactory())
        SyncedCharacterFactory(
            manager=self.manager_a, character_ownership=ownership, last_sync_at=now()
        )
        # when
        response = self.client.get(reverse("standingssync:characters"))
        # then
        self.assertContains(response, "No sync feature enabled")
        self.assertContains(response, 'class="character-has-errors"')
        self.assertNotContains(response, "fa-check text-success")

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
        self.assertIn("added with", mock_messages.success.call_args.args[1])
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

    def test_should_replace_character_of_existing_alliance(
        self, mock_messages, mock_tasks
    ):
        # given
        sync_manager = SyncManagerFactory()
        character = EveCharacterFactory(corporation__alliance=sync_manager.alliance)
        user = UserMainManagerFactory(main_character__character=character)

        # when
        self.make_request(user)

        # then
        sync_manager = SyncManager.objects.get()
        self.assertEqual(sync_manager.character, character)
        self.assertTrue(mock_tasks.run_manager_sync.delay.called)
        self.assertIn("is now used for", mock_messages.success.call_args.args[1])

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


class TestWarsPage(NoSocketsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.main = EveCharacterFactory()
        cls.alt = EveCharacterFactory()
        cls.no_alliance = EveCharacterFactory(alliance_id=None, alliance_name="")
        cls.user = UserMainDefaultFactory(main_character__character=cls.main)
        add_character_to_user(cls.user, cls.alt)
        add_character_to_user(cls.user, cls.no_alliance)
        cls.main_alliance = EveEntityAllianceFactory(id=cls.main.alliance_id)
        cls.alt_alliance = EveEntityAllianceFactory(id=cls.alt.alliance_id)
        cls.corporation = EveEntityCorporationFactory(id=cls.no_alliance.corporation_id)

    def fetch_page(self):
        self.client.force_login(self.user)
        return self.client.get(reverse("standingssync:wars"))

    def test_should_show_wars_of_all_own_organizations(self):
        # given
        started = now() - dt.timedelta(days=3)
        wars = [
            EveWarFactory(aggressor=self.main_alliance, declared=started),
            EveWarFactory(defender=self.corporation, declared=started),
            EveWarFactory(
                allies=[EveEntityAllianceFactory(), self.alt_alliance], declared=started
            ),
        ]
        other_user = UserMainDefaultFactory()
        EveWarFactory(  # unrelated
            aggressor=EveEntityAllianceFactory(
                id=other_user.profile.main_character.alliance_id
            ),
            declared=started,
        )
        # when
        response = self.fetch_page()
        # then
        self.assertCountEqual(
            [row["defender"] for row in response.context["wars"]],
            [war.defender for war in wars],
        )
        for entity in [self.main_alliance, self.corporation, self.alt_alliance]:
            self.assertContains(response, f'class="fw-bold">{entity.name}</a>')
        self.assertContains(response, ">You</span>", count=4)  # incl. legend

    def test_should_show_shared_war_once_with_own_allies_first(self):
        # given
        other = EveEntityAllianceFactory(name="AAA")
        EveWarFactory(
            aggressor=self.main_alliance,
            allies=[other, self.alt_alliance, self.corporation],
        )
        # when
        response = self.fetch_page()
        # then
        (row,) = response.context["wars"]
        self.assertEqual(row["allies"][-1], other)
        self.assertCountEqual(row["allies"][:2], [self.alt_alliance, self.corporation])
        self.assertContains(response, ">You</span>", count=4)  # incl. legend

    def test_should_count_active_and_pending_wars(self):
        # given
        long_ago = now() - dt.timedelta(days=5)
        params = {"aggressor": self.main_alliance}
        EveWarFactory(declared=long_ago, **params)
        EveWarFactory(declared=long_ago, retracted=now(), **params)
        EveWarFactory(declared=now() - dt.timedelta(hours=1), **params)
        EveWarFactory(  # finished recently
            declared=long_ago, finished=now() - dt.timedelta(hours=1), **params
        )
        EveWarFactory(  # finished long ago
            declared=long_ago, finished=now() - dt.timedelta(days=2), **params
        )
        # when
        response = self.fetch_page()
        # then
        self.assertEqual(len(response.context["wars"]), 4)
        self.assertContains(response, "[2 active, 1 pending]")

    def test_should_show_page_when_user_has_no_wars(self):
        # given
        EveWarFactory()
        # when
        response = self.fetch_page()
        # then
        self.assertEqual(response.context["wars"], [])
        self.assertContains(response, "[0 active, 0 pending]")

    def test_should_show_hint_when_no_wars_have_been_loaded_yet(self):
        text = "Wars have not been loaded yet"
        # when/then
        self.assertContains(self.fetch_page(), text)
        EveWarEmptyFactory()  # known, but not loaded
        self.assertContains(self.fetch_page(), text)
        EveWarFactory()
        self.assertNotContains(self.fetch_page(), text)

    def test_should_explain_for_which_alliances_war_targets_are_synced(self):
        for is_enabled, text in [
            (True, "only synced to your characters for alliances that are configured"),
            (False, "War targets are not synced"),
        ]:
            with (
                self.subTest(is_enabled=is_enabled),
                patch(MODULE_PATH + ".STANDINGSSYNC_ADD_WAR_TARGETS", is_enabled),
            ):
                self.assertContains(self.fetch_page(), text)

    def test_should_not_need_more_queries_for_more_wars(self):
        # given
        params = {"aggressor": self.main_alliance}
        EveWarFactory(allies=[EveEntityAllianceFactory()], **params)
        self.fetch_page()
        with CaptureQueriesContext(connection) as before:
            self.fetch_page()
        for _ in range(5):
            EveWarFactory(allies=EveEntityAllianceFactory.create_batch(2), **params)
        # when
        with CaptureQueriesContext(connection) as after:
            self.fetch_page()
        # then
        self.assertEqual(len(after), len(before))
