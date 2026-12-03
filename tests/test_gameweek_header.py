import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from streamlit.testing.v1 import AppTest

from app.components.gameweek_header import _format_countdown


class GameweekHeaderTests(unittest.TestCase):
    def test_countdown_handles_days_timezones_and_expired_deadline(self):
        now = datetime(2026, 12, 3, tzinfo=UTC)
        deadline = now + timedelta(days=2, hours=3, minutes=4, seconds=5)
        self.assertEqual(_format_countdown(deadline, now), "2d 03h 04m 05s")
        local = deadline.astimezone(ZoneInfo("Asia/Kolkata"))
        self.assertEqual(_format_countdown(local, now), "2d 03h 04m 05s")
        for expired in (now, now - timedelta(seconds=1)):
            self.assertIn("Deadline passed", _format_countdown(expired, now))

    def test_banner_only_when_current_gameweek_has_unfinished_fixtures(self):
        def page():
            from header_fixture import snapshot

            from app.components.gameweek_header import render_gameweek_header

            render_gameweek_header(snapshot)

        now = datetime.now(UTC)
        snapshot = SimpleNamespace(
            gameweeks=[
                SimpleNamespace(
                    number=14,
                    is_current=True,
                    is_next=False,
                    deadline=now - timedelta(days=1),
                ),
                SimpleNamespace(
                    number=15,
                    is_current=False,
                    is_next=True,
                    deadline=now + timedelta(days=3),
                ),
            ],
            fixtures=[
                SimpleNamespace(gameweek_number=14, finished=False, kickoff_time=now),
                SimpleNamespace(
                    gameweek_number=15,
                    finished=False,
                    kickoff_time=now + timedelta(days=3),
                ),
            ],
        )
        with patch.dict(sys.modules, header_fixture=SimpleNamespace(snapshot=snapshot)):
            app = AppTest.from_function(page).run()
            self.assertFalse(app.exception)
            self.assertIn("Gameweek 14 is still in progress", app.warning[0].value)
            self.assertEqual(app.metric[0].label, "Gameweek 14")
            self.assertEqual(app.metric[1].label, "Gameweek 15 deadline")
            self.assertIn("Estimated last game ends:", app.caption[0].value)
            snapshot.fixtures[0].finished = True
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.warning), 0)
            self.assertEqual(app.metric[0].value, "Finished")
            snapshot.gameweeks = []
            snapshot.fixtures = []
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.warning), 0)
            self.assertEqual(len(app.metric), 0)
