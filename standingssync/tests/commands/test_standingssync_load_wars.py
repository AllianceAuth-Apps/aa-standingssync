from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

from app_utils.testing import NoSocketsTestCase

COMMAND_PATH = "standingssync.management.commands.standingssync_load_wars"


class TestLoadWars(NoSocketsTestCase):
    @patch(COMMAND_PATH + ".tasks.sync_all_wars")
    def test_should_start_loading_wars(self, mock_sync_all_wars):
        # given
        out = StringIO()
        # when
        call_command("standingssync_load_wars", stdout=out)
        # then
        self.assertTrue(mock_sync_all_wars.delay.called)
        self.assertIn("Started loading wars", out.getvalue())
