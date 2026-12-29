import warnings
from http import HTTPStatus

from django.contrib.admin.sites import AdminSite
from django.test import TestCase

from app_utils.testdata_factories import UserFactory

from standingssync.admin import SyncManagerAdmin
from standingssync.models import SyncManager
from standingssync.tests.factories import (
    EveContactFactory,
    SyncedCharacterFactory,
    SyncManagerFactory,
)


class TestSyncedCharacterChangeList(TestCase):
    def test_should_open_main_page(self):
        # given
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        # when
        response = self.client.get("/admin/standingssync/syncedcharacter/")
        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_should_filter_by_character(self):
        # given
        SyncedCharacterFactory()
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        # when
        response = self.client.get("/admin/standingssync/syncedcharacter/?o=2")
        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)


class TestSyncManagerChangeList_HTTP(TestCase):
    def test_can_open_page_normally(self):
        # given
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        SyncManagerFactory()

        # when
        response = self.client.get("/admin/standingssync/syncmanager/")

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)


class TestSyncManagerChangeList_Admin(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.modeladmin = SyncManagerAdmin(model=SyncManager, admin_site=AdminSite())
        cls.user = UserFactory(is_superuser=True, is_staff=True)

    def test_contacts_count(self):
        # given
        sm = SyncManagerFactory()
        EveContactFactory(manager=sm)
        EveContactFactory(manager=sm)
        EveContactFactory(manager=sm)

        # when
        got = self.modeladmin._contacts_count(sm)

        # then
        self.assertEqual(got, "3")

    def test_filters_shows_state_of_each_filter(self):
        # given
        sm = SyncManagerFactory(
            compress_contacts=True,
            exclude_character_contacts=False,
            exclude_negative_standings=False,
            exclude_positive_standings=False,
            unmask_war_targets=False,
        )

        # when
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            got = self.modeladmin._filters(sm)

        # then
        self.assertHTMLEqual(
            got,
            "compress contacts: <b>enabled</b><br>"
            "exclude character contacts: disabled<br>"
            "exclude negative standings: disabled<br>"
            "exclude positive standings: disabled<br>"
            "unmask war targets: disabled",
        )


class TestEveWarChangeList(TestCase):
    def test_can_open_page_normally(self):
        # given
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        SyncManagerFactory()

        # when
        response = self.client.get("/admin/standingssync/evewar/")

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)


class TestEvContactChangeList(TestCase):
    def test_can_open_page_normally(self):
        # given
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        sm = SyncManagerFactory()
        EveContactFactory(manager=sm)

        # when
        response = self.client.get("/admin/standingssync/evecontact/")

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_should_filter_by_excluded_contacts(self):
        # given
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        sm_1 = SyncManagerFactory(exclude_positive_standings=True)
        good_1 = EveContactFactory(manager=sm_1, standing=5)
        bad_1 = EveContactFactory(manager=sm_1, standing=-5)
        sm_2 = SyncManagerFactory(exclude_negative_standings=True)
        good_2 = EveContactFactory(manager=sm_2, standing=5)
        bad_2 = EveContactFactory(manager=sm_2, standing=-5)
        cases = [
            ("", {good_1, bad_1, good_2, bad_2}),
            ("?excluded=yes", {good_1, bad_2}),
            ("?excluded=no", {bad_1, good_2}),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                # when
                response = self.client.get(f"/admin/standingssync/evecontact/{query}")

                # then
                self.assertSetEqual(set(response.context["cl"].queryset), expected)
