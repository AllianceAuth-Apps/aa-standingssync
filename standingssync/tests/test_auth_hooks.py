import datetime as dt
import re
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils.timezone import now
from eveuniverse.tests.testdata.factories_2 import EveEntityAllianceFactory

from app_utils.testdata_factories import UserMainFactory

from standingssync.auth_hooks import StandingsSyncMenuItem
from standingssync.tests.factories import EveWarFactory, UserMainDefaultFactory

HOOKS_PATH = "standingssync.auth_hooks"
TAB_BADGE = 'text-bg-danger" title="1 active, 1 pending">2</span>'
SIDEBAR_BADGE = r'class="badge text-bg-primary[^>]*>\s*2\s*</span>'


class TestMenuItem(TestCase):
    def test_should_highlight_sidebar_entry_on_all_pages(self):
        self.client.force_login(UserMainDefaultFactory())
        for url_name in ["standingssync:characters", "standingssync:wars"]:
            with self.subTest(url_name=url_name):
                # when
                response = self.client.get(reverse(url_name))
                # then
                self.assertRegex(
                    response.content.decode(), r'class="[^"]*fa-sync-alt[^"]* active'
                )


class TestWarBadges(TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = UserMainDefaultFactory()
        cls.alliance = EveEntityAllianceFactory(
            id=cls.user.profile.main_character.alliance_id
        )

    def create_wars(self):
        EveWarFactory(aggressor=self.alliance, declared=now() - dt.timedelta(days=5))
        EveWarFactory(aggressor=self.alliance, declared=now() - dt.timedelta(hours=1))

    def assert_badges(self, *, tab: bool, sidebar: bool):
        for url_name in ["standingssync:characters", "standingssync:wars"]:
            with self.subTest(url_name=url_name):
                html = self.client.get(reverse(url_name)).content.decode()
                self.assertEqual(TAB_BADGE in html, tab)
                self.assertEqual(bool(re.search(SIDEBAR_BADGE, html)), sidebar)

    def test_should_show_badges_with_number_of_wars(self):
        # given
        self.create_wars()
        # when
        self.client.force_login(self.user)
        # then
        self.assert_badges(tab=True, sidebar=True)

    def test_should_not_show_badges_when_there_are_no_own_wars(self):
        # given
        EveWarFactory(declared=now() - dt.timedelta(days=5))
        # when
        self.client.force_login(self.user)
        # then
        self.assert_badges(tab=False, sidebar=False)

    def test_should_not_keep_sidebar_badge_of_other_user(self):
        # given
        self.create_wars()
        self.client.force_login(self.user)
        self.client.get(reverse("standingssync:characters"))
        # when
        self.client.force_login(UserMainDefaultFactory())
        # then
        self.assert_badges(tab=False, sidebar=False)

    @patch(HOOKS_PATH + ".STANDINGSSYNC_SIDEBAR_WAR_BADGE_ENABLED", False)
    def test_should_not_show_sidebar_badge_when_disabled(self):
        # given
        self.create_wars()
        # when
        self.client.force_login(self.user)
        # then
        self.assert_badges(tab=True, sidebar=False)

    @patch(HOOKS_PATH + ".EveWar.objects.count_for_user")
    def test_should_not_count_wars_when_not_needed(self, mock_count_for_user):
        request = RequestFactory().get("/")
        cases = [
            ("no permission", UserMainFactory(), True),
            ("disabled", self.user, False),
        ]
        for name, user, is_enabled in cases:
            with (
                self.subTest(name),
                patch(
                    HOOKS_PATH + ".STANDINGSSYNC_SIDEBAR_WAR_BADGE_ENABLED", is_enabled
                ),
            ):
                request.user = user
                # when
                StandingsSyncMenuItem().render(request)
                # then
                self.assertFalse(mock_count_for_user.called)
