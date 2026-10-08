import unittest
from collections import Counter
from types import SimpleNamespace

import pandas as pd

from optimiser import create_optimal_team, recommend_lineup_after_transfer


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
