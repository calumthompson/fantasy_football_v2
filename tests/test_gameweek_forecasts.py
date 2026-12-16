import unittest
from dataclasses import replace
from types import SimpleNamespace

from app.services.app_data import AppData


class GameweekForecastTests(unittest.TestCase):
    def test_weekly_getter_sums_fixtures_on_demand_and_applies_settings_once(
        self,
    ):
        player = SimpleNamespace(
            player_id=1,
            status="Doubtful",
            chance_of_playing_next_round=50,
            upcoming_fixtures=[
                SimpleNamespace(fixture_id=fid, gameweek_number=gw)
                for fid, gw in ((1, 1), (2, 1), (3, 3), (4, None))
            ],
        )
        snapshot = SimpleNamespace(
            players=[player], get_player_by_id=lambda pid: player
        )
        predictions = SimpleNamespace(
            results=[
                SimpleNamespace(player_id=1, fixture_id=fid, predicted_points=score)
                for fid, score in ((1, 4), (2, 6), (4, 100))
            ]
        )
        data = AppData(snapshot, predictions)
        self.assertEqual(data.get_forecast_points_for_gameweek_player(1, 1), 4)
        self.assertEqual(data.get_forecast_points_for_gameweek_player(1, 2), 0)
        self.assertEqual(data.get_forecast_points_for_gameweek_player(1, 3), 0)
        self.assertIs(data.predictions, predictions)
        updated = replace(data, playing_chance_haircut=0, bench_haircut=0)
        self.assertEqual(updated.get_forecast_points_for_gameweek_player(1, 1), 5)
        for haircut in (0, 0.2, 1):
            adjusted = replace(data, playing_chance_haircut=haircut)
            self.assertEqual(
                adjusted.get_forecast_points_for_gameweek_player(1, 1),
                5 * (1 - haircut),
            )
        # No cached weekly value: subsequent calls reflect the underlying predictions.
        predictions.results[0].predicted_points = 9
        self.assertEqual(data.get_forecast_points_for_gameweek_player(1, 1), 6)
