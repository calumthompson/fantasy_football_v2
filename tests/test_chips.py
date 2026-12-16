import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.components.my_team.chips import _player_fixture_details, build_chip_forecasts
from app.services.app_data import AppData
from app.components.my_team.transfer_recommendation import build_transfer_gains
from domain.lineup import LineUp
from optimiser import forecast_xi_points, optimal_starting_xi, recommend_lineup


class ChipsTests(unittest.TestCase):
    def setUp(self):
        positions = ["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3 + ["FWD"]
        self.players = [
            SimpleNamespace(
                player_id=i,
                web_name=f"Player {i}",
                position=position,
                team_season_id=i % 6,
                value=50,
                status="Available",
                chance_of_playing_next_round=None,
                upcoming_fixtures=[
                    SimpleNamespace(
                        fixture_id=1,
                        gameweek_number=1,
                        opponent_team_name="Arsenal",
                        player_game_difficulty=4,
                        is_home=True,
                    ),
                    SimpleNamespace(
                        fixture_id=2,
                        gameweek_number=1,
                        opponent_team_name="Chelsea",
                        player_game_difficulty=3,
                        is_home=False,
                    ),
                    SimpleNamespace(
                        fixture_id=3,
                        gameweek_number=3,
                        opponent_team_name="Fulham",
                        player_game_difficulty=2,
                        is_home=True,
                    ),
                ],
            )
            for i, position in enumerate(positions)
        ]
        self.starters = [0, 2, 3, 4, 7, 8, 9, 10, 12, 13, 14]
        self.bench = [1, 5, 6, 11]
        self.snapshot = SimpleNamespace(
            players=self.players,
            gameweeks=[SimpleNamespace(number=i, is_next=i == 1) for i in range(1, 7)],
            current_manager_team_picks=LineUp(
                captain_player_id=1,
                vice_captain_player_id=2,
                starting_player_ids=self.starters,
                substitute_player_ids=self.bench,
            ),
            get_player_by_id=lambda pid: self.players[pid],
        )
        self.data = AppData(
            self.snapshot,
            SimpleNamespace(
                results=[
                    SimpleNamespace(
                        player_id=i,
                        fixture_id=fixture,
                        predicted_points=(20 if i == 15 and fixture == 3 else 1),
                    )
                    for i in range(16)
                    for fixture in (1, 2, 3)
                ]
            ),
        )

    def test_forecasts_keep_current_picks_and_optimise_each_week(self):
        players, totals = build_chip_forecasts(self.data)
        self.assertEqual(players.shape, (3, 15))
        self.assertEqual(players.index.tolist(), ["GW1", "GW2", "GW3"])
        self.assertEqual(totals["Current bench"].tolist(), [8, 0, 4])
        self.assertEqual(totals["Current starting XI"].tolist(), [22, 0, 11])
        self.assertEqual(totals["Optimal weighted squad"].tolist(), [24, 0, 31])
        forecast = {i: 20 if i == 15 else 1 for i in range(16)}
        xi = optimal_starting_xi(self.snapshot, forecast)
        self.assertEqual(len(xi.starting_player_ids), 11)
        self.assertIn(15, xi.starting_player_ids)
        # A high-scoring player cannot enter an XI if a supporting squad is unaffordable.
        self.players[15].value = 1000
        self.assertNotIn(
            15, optimal_starting_xi(self.snapshot, forecast).starting_player_ids
        )

    def test_individual_and_bench_boost_forecasts_ignore_bench_weight(self):
        players, totals = build_chip_forecasts(self.data)
        self.assertEqual(players["Player 1 (1)"].tolist(), [2, 0, 1])
        self.data.bench_haircut = 0.0
        unweighted_players, updated_totals = build_chip_forecasts(self.data)
        self.assertTrue(players.equals(unweighted_players))
        self.assertTrue(totals["Current bench"].equals(updated_totals["Current bench"]))
        self.assertNotEqual(
            totals["Current weighted squad"].tolist(),
            updated_totals["Current weighted squad"].tolist(),
        )

    def test_transfer_uplift_evaluates_five_weeks_for_the_selected_squad(self):
        current_ids = set(self.starters + self.bench)
        new_ids = (current_ids - {14}) | {15}
        gains = build_transfer_gains(self.data, current_ids, new_ids)
        self.assertEqual(list(gains), [1, 2, 3, 4, 5])
        self.assertAlmostEqual(gains[1], 0)
        self.assertAlmostEqual(gains[3], 19)
        self.assertAlmostEqual(sum(gains.values()) / len(gains), 3.8)
        self.snapshot.gameweeks = self.snapshot.gameweeks[:3]
        shortened = build_transfer_gains(self.data, current_ids, new_ids)
        self.assertEqual(list(shortened), [1, 2, 3])
        self.assertAlmostEqual(sum(shortened.values()) / len(shortened), 19 / 3)

    def test_uplift_matches_displayed_lineups_with_discounted_bench(self):
        # Match the screenshot's incoming forecasts for the two bench positions.
        scores = {pid: 5.0 for pid in range(16)} | {
            5: 2.66,
            11: 4.12,
            14: 3.61,
            15: 6.21,
        }
        for prediction in self.data.predictions.results:
            prediction.predicted_points = (
                scores[prediction.player_id] if prediction.fixture_id == 1 else 0
            )
        current_ids = set(self.starters + self.bench)
        new_ids = (current_ids - {14}) | {15}
        after = recommend_lineup(
            self.snapshot, self.data.get_forecast_points_for_gameweek_player, new_ids
        )
        self.assertIn(5, after.substitute_player_ids)
        self.assertIn(11, after.substitute_player_ids)

        gains = build_transfer_gains(self.data, current_ids, new_ids)
        # Only the incoming/outgoing forward counts, without captain bonus or retained players.
        self.assertAlmostEqual(gains[1], scores[15] - scores[14])

    def test_net_transfer_uplift_changes_with_bench_percentage(self):
        replacement = SimpleNamespace(**vars(self.players[1]))
        replacement.player_id = 16
        replacement.web_name = "Replacement keeper"
        self.players.append(replacement)
        for prediction in self.data.predictions.results:
            if prediction.player_id == 0:
                prediction.predicted_points = 10 if prediction.fixture_id == 1 else 0
        self.data.predictions.results.append(
            SimpleNamespace(player_id=16, fixture_id=1, predicted_points=4)
        )
        current_ids = set(self.starters + self.bench)
        new_ids = (current_ids - {1}) | {16}
        lineup = recommend_lineup(
            self.snapshot, self.data.get_forecast_points_for_gameweek_player, new_ids
        )
        self.assertIn(16, lineup.substitute_player_ids)
        for weight, expected in ((0.0, 0.0), (0.25, 0.5), (1.0, 2.0)):
            self.data.bench_haircut = weight
            self.assertAlmostEqual(
                build_transfer_gains(self.data, current_ids, new_ids)[1], expected
            )

    def test_weighted_squad_score_endpoints_and_captaincy(self):
        ids = set(self.starters + self.bench)
        forecast = dict.fromkeys(ids, 2.0)
        for weight, expected in ((0.0, 22), (0.25, 24), (1.0, 30)):
            self.assertAlmostEqual(
                forecast_xi_points(
                    self.snapshot, ids, forecast, weight, include_captain=False
                ),
                expected,
            )
            self.assertAlmostEqual(
                forecast_xi_points(self.snapshot, ids, forecast, weight),
                expected + 2,
            )

    def test_player_tooltips_show_double_and_blank_gameweeks(self):
        players, _ = build_chip_forecasts(self.data)
        details = _player_fixture_details(self.data, players.index)
        player = details[details["Player"] == "Player 0 (0)"].set_index("Gameweek")
        self.assertEqual(player.loc["GW1", "Opponent"], "Arsenal, Chelsea")
        self.assertEqual(player.loc["GW1", "Game difficulty"], "4, 3")
        self.assertEqual(player.loc["GW1", "Home/away"], "Home, Away")
        self.assertEqual(player.loc["GW2", "Opponent"], "Blank")
        self.assertEqual(player.loc["GW3", "Opponent"], "Fulham")

    def test_chip_tab_renders_three_charts(self):
        def page():
            from chips_fixture import data

            from app.components.my_team.chips import render_chips

            render_chips(data)

        with patch.dict(sys.modules, chips_fixture=SimpleNamespace(data=self.data)):
            app = AppTest.from_function(page).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.get("vega_lite_chart")), 3)
        self.assertEqual(
            [s.value for s in app.subheader],
            ["Chips", "Triple captain", "Bench boost", "Free hit / Wildcard"],
        )

    def test_no_future_fixtures(self):
        for player in self.players:
            player.upcoming_fixtures = []
        players, totals = build_chip_forecasts(self.data)
        self.assertTrue(players.empty)
        self.assertTrue(totals.empty)


if __name__ == "__main__":
    unittest.main()
