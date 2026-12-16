import unittest
from types import SimpleNamespace

from app.components.my_team.player_points_chart import top_player_ids


class PlayerComparisonDefaultsTests(unittest.TestCase):
    def test_top_six_by_actual_season_points(self):
        players = [
            SimpleNamespace(
                player_id=pid,
                web_name=f"Player {pid}",
                this_season_performance=[
                    SimpleNamespace(total_points=pid),
                    SimpleNamespace(total_points=pid),
                ],
            )
            for pid in range(8)
        ]
        self.assertEqual(top_player_ids(players), [7, 6, 5, 4, 3, 2])
        self.assertEqual(top_player_ids(players[:2]), [1, 0])
        self.assertEqual(top_player_ids([]), [])


class PlayerPointsRollingAverageTests(unittest.TestCase):
    def test_rolling_actuals_include_prior_weeks_blanks_and_short_start(self):
        from app.components.my_team.player_points_chart import build_player_points
        from app.services.app_data import AppData

        player = SimpleNamespace(
            player_id=1,
            web_name="Player",
            status="Available",
            chance_of_playing_next_round=None,
            upcoming_fixtures=[],
            this_season_performance=[
                SimpleNamespace(gameweek_number=gw, total_points=score)
                for gw, score in ((1, 3), (2, 3), (2, 6), (4, -3), (6, 99))
            ],
        )
        snapshot = SimpleNamespace(
            players=[player],
            gameweeks=[
                SimpleNamespace(number=gw, is_next=gw == 6) for gw in range(1, 15)
            ],
            get_player_by_id=lambda pid: player,
        )
        data = AppData(snapshot, SimpleNamespace(results=[]))
        forecasts, actuals = build_player_points(data, [1])
        self.assertEqual(actuals.index.tolist(), ["GW3", "GW4", "GW5"])
        self.assertEqual(actuals.iloc[:, 0].tolist(), [4, 2, -1])
        self.assertEqual(forecasts.iloc[:, 0].tolist(), [0] * 8)
        snapshot.gameweeks = [
            SimpleNamespace(number=gw, is_next=gw == 3) for gw in range(1, 15)
        ]
        _, actuals = build_player_points(data, [1])
        self.assertEqual(actuals.iloc[:, 0].tolist(), [3, 6])
