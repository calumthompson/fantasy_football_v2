import unittest
from collections import Counter
from types import SimpleNamespace

from domain.lineup import LineUp
from app.services.app_data import AppData
from optimiser import (
    create_optimal_team,
    recommend_lineup,
    recommend_transfers,
)


class OptimiserSolverTests(unittest.TestCase):
    def setUp(self):
        positions = ["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3
        self.players = [
            SimpleNamespace(
                player_id=index,
                web_name=f"Player {index}",
                position=position,
                status="Available",
                chance_of_playing_next_round=None,
                upcoming_fixtures=[
                    SimpleNamespace(fixture_id=index, gameweek_number=1)
                ],
            )
            for index, position in enumerate(positions)
        ]

    def test_native_solver_selects_legal_lineup_and_captain(self):
        snapshot = SimpleNamespace(
            players=self.players,
            gameweeks=[SimpleNamespace(number=1, is_next=True)],
            current_manager_team_picks=LineUp(
                captain_player_id=1,
                vice_captain_player_id=2,
                starting_player_ids=list(range(11)),
                substitute_player_ids=list(range(11, 15)),
            ),
            get_player_by_id=lambda player_id: self.players[player_id],
        )
        predictions = SimpleNamespace(
            results=[
                SimpleNamespace(player_id=i, fixture_id=i, predicted_points=float(i))
                for i in range(15)
            ]
        )
        predictions = AppData(
            snapshot, predictions
        ).get_forecast_points_for_gameweek_player
        lineup = recommend_lineup(snapshot, predictions, set(range(15)))
        self.assertIsInstance(lineup, LineUp)
        self.assertEqual(len(lineup.starting_player_ids), 11)
        self.assertEqual(len(lineup.substitute_player_ids), 4)
        self.assertTrue(
            set(lineup.starting_player_ids).isdisjoint(lineup.substitute_player_ids)
        )
        counts = Counter(self.players[i].position for i in lineup.starting_player_ids)
        self.assertEqual(counts, {"GKP": 1, "DEF": 3, "MID": 4, "FWD": 3})
        self.assertEqual(lineup.captain_player_id, 14)
        self.assertEqual(lineup.vice_captain_player_id, 13)

    def test_transfer_limit_and_shared_budget(self):
        for i, player in enumerate(self.players):
            player.value = 50
            player.team_season_id = i % 5
        # Selling the defender funds the forward; neither is affordable alone
        # with a positive gain, but together they improve the XI including captaincy by 20 points.
        for pid, position, value in [(15, "DEF", 40), (16, "FWD", 60)]:
            self.players.append(
                SimpleNamespace(
                    player_id=pid,
                    web_name=f"Player {pid}",
                    position=position,
                    value=value,
                    team_season_id=pid,
                    status="Available",
                    chance_of_playing_next_round=None,
                    upcoming_fixtures=[
                        SimpleNamespace(fixture_id=pid, gameweek_number=1)
                    ],
                )
            )
        snapshot = SimpleNamespace(
            players=self.players,
            manager=SimpleNamespace(bank=0),
            gameweeks=[SimpleNamespace(number=1, is_next=True)],
            current_manager_team_picks=LineUp(
                captain_player_id=1,
                vice_captain_player_id=2,
                starting_player_ids=list(range(11)),
                substitute_player_ids=list(range(11, 15)),
            ),
            get_player_by_id=lambda pid: self.players[pid],
        )
        predictions = SimpleNamespace(
            results=[
                SimpleNamespace(
                    player_id=i,
                    fixture_id=i,
                    predicted_points=4 if i == 15 else 15 if i == 16 else 5,
                )
                for i in range(17)
            ]
        )
        predictions = AppData(
            snapshot, predictions
        ).get_forecast_points_for_gameweek_player
        for limit in (0, 1):
            plan = recommend_transfers(snapshot, predictions, number_of_transfers=limit)
            self.assertEqual(plan.incoming_player_ids, ())
            self.assertAlmostEqual(plan.predicted_points_gain, 0)
        plan = recommend_transfers(snapshot, predictions, number_of_transfers=2)
        self.assertEqual(plan.incoming_player_ids, (15, 16))
        self.assertEqual(len(plan.outgoing_player_ids), 2)
        self.assertAlmostEqual(plan.predicted_points_gain, 19.75)
        self.assertEqual(plan.remaining_bank, 0)
        xi_only = recommend_transfers(
            snapshot, predictions, number_of_transfers=2, bench_haircut=0.0
        )
        self.assertAlmostEqual(xi_only.predicted_points_gain, 20)
        full_squad = recommend_transfers(
            snapshot, predictions, number_of_transfers=2, bench_haircut=1.0
        )
        self.assertAlmostEqual(full_squad.predicted_points_gain, 19)
        for haircut in (-0.1, 1.1, float("nan")):
            with self.assertRaisesRegex(ValueError, "bench_haircut"):
                recommend_transfers(snapshot, predictions, bench_haircut=haircut)

        final_ids = (set(range(15)) - set(plan.outgoing_player_ids)) | set(
            plan.incoming_player_ids
        )
        self.assertEqual(
            Counter(self.players[i].position for i in final_ids),
            {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3},
        )
        self.assertLessEqual(
            max(Counter(self.players[i].team_season_id for i in final_ids).values()), 3
        )
        lineup = recommend_lineup(snapshot, predictions, final_ids)
        self.assertEqual(
            set(lineup.starting_player_ids + lineup.substitute_player_ids), final_ids
        )
        # Keeping £1.0m back requires a cheaper squad instead of the upgrade.
        reserved = recommend_transfers(
            snapshot, predictions, number_of_transfers=2, minimum_remaining_bank=10
        )
        self.assertEqual(reserved.incoming_player_ids, (15,))
        self.assertEqual(reserved.remaining_bank, 10)
        with self.assertRaisesRegex(ValueError, "No valid transfers"):
            recommend_transfers(
                snapshot, predictions, number_of_transfers=0, minimum_remaining_bank=1
            )
        with self.assertRaisesRegex(ValueError, "non-negative"):
            recommend_transfers(snapshot, predictions, minimum_remaining_bank=-1)
        # A required expensive incoming player needs an extra funding transfer.
        forced = recommend_transfers(
            snapshot, predictions, number_of_transfers=2, forced_incoming_ids={16}
        )
        self.assertEqual(forced.incoming_player_ids, (15, 16))
        with self.assertRaisesRegex(ValueError, "No valid transfers"):
            recommend_transfers(snapshot, predictions, forced_incoming_ids={16})
        # Required outgoing moves are honoured even when forecast points fall.
        forced = recommend_transfers(snapshot, predictions, forced_outgoing_ids={2})
        self.assertIn(2, forced.outgoing_player_ids)
        self.assertEqual(forced.incoming_player_ids, (15,))
        self.assertAlmostEqual(forced.predicted_points_gain, -0.25)
        for kwargs in (
            {"forced_incoming_ids": {999}},
            {"forced_incoming_ids": {2}},
            {"forced_outgoing_ids": {16}},
            {"forced_outgoing_ids": {2, 3}},
            {"number_of_transfers": 0, "forced_incoming_ids": {15}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                recommend_transfers(snapshot, predictions, **kwargs)
        for limit in (-1, 16):
            with self.assertRaises(ValueError):
                recommend_transfers(snapshot, predictions, number_of_transfers=limit)

    def test_native_solver_selects_best_valid_squad(self):
        for i, player in enumerate(self.players):
            player.team_season_id = i % 5
            player.value = 50
        self.players.append(
            SimpleNamespace(
                player_id=15,
                web_name="Better forward",
                position="FWD",
                team_season_id=5,
                value=60,
            )
        )
        snapshot = SimpleNamespace(players=self.players)
        forecast = {i: float(i) for i in range(15)} | {15: 100.0}
        squad = create_optimal_team(snapshot, forecast)
        self.assertEqual(len(squad), 15)
        self.assertIn(15, squad)
        self.assertNotIn(12, squad)
        self.assertLessEqual(sum(self.players[i].value for i in squad), 1000)
        self.assertLessEqual(
            max(Counter(self.players[i].team_season_id for i in squad).values()), 3
        )
        self.assertEqual(
            Counter(self.players[i].position for i in squad),
            {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3},
        )
        excluded = create_optimal_team(snapshot, forecast, excluded_player_ids={15})
        self.assertNotIn(15, excluded)


if __name__ == "__main__":
    unittest.main()
