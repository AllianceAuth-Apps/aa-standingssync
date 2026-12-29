from django.test import TestCase
from django.urls import reverse

from standingssync.tests.factories import UserMainDefaultFactory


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
