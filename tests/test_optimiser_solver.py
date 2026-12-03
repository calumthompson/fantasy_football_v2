import unittest
from collections import Counter
from types import SimpleNamespace

import pandas as pd

from optimiser import (
    create_optimal_team,
    recommend_lineup,
    recommend_lineup_after_transfer,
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
            current_manager_team_picks=SimpleNamespace(
                selected_player_ids=list(range(11)),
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
        lineup = recommend_lineup_after_transfer(snapshot, predictions, None)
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
        # with a positive gain, but together they improve the squad by 9 points.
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
            current_manager_team_picks=SimpleNamespace(
                selected_player_ids=list(range(11)),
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
        for limit in (0, 1):
            plan = recommend_transfers(snapshot, predictions, number_of_transfers=limit)
            self.assertEqual(plan.incoming_player_ids, ())
            self.assertAlmostEqual(plan.predicted_points_gain, 0)
        plan = recommend_transfers(snapshot, predictions, number_of_transfers=2)
        self.assertEqual(plan.incoming_player_ids, (15, 16))
        self.assertEqual(len(plan.outgoing_player_ids), 2)
        self.assertAlmostEqual(plan.predicted_points_gain, 9)
        self.assertEqual(plan.remaining_bank, 0)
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
        self.assertAlmostEqual(forced.predicted_points_gain, -1)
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
        candidates = pd.DataFrame(
            [
                {
                    "name": p.web_name,
                    "position": p.position,
                    "team": f"Club {i % 5}",
                    "value": 50,
                    "Forecast": i,
                }
                for i, p in enumerate(self.players)
            ]
        )
        candidates.loc[len(candidates)] = ["Better forward", "FWD", "Club 5", 60, 100]
        squad = create_optimal_team(candidates, "Forecast")
        self.assertEqual(len(squad), 15)
        self.assertIn("Better forward", squad.name.tolist())
        self.assertNotIn("Player 12", squad.name.tolist())
        self.assertLessEqual(squad.value.sum(), 1000)
        self.assertLessEqual(squad.team.value_counts().max(), 3)
        self.assertEqual(
            squad.position.value_counts().to_dict(),
            {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3},
        )


if __name__ == "__main__":
    unittest.main()
