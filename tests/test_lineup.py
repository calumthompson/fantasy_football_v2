import unittest

from domain.lineup import LineUp
from integrations.fpl_api.api_handler import FPLParser


class LineUpTests(unittest.TestCase):
    def test_current_lineup_preserves_starters_bench_order_and_captaincy(self):
        for bench_boost in (False, True):
            with self.subTest(bench_boost=bench_boost):
                record = {
                    "entry_history": {"event": 12},
                    "picks": [
                        {
                            "element": i,
                            "position": i,
                            "multiplier": 1 if bench_boost or i <= 11 else 0,
                            "is_captain": i == 3,
                            "is_vice_captain": i == 4,
                        }
                        for i in reversed(range(1, 16))
                    ],
                }
                lineup = FPLParser.parse_manager_team_picks(record)
                self.assertIsInstance(lineup, LineUp)
                self.assertEqual(lineup.starting_player_ids, tuple(range(1, 12)))
                self.assertEqual(lineup.substitute_player_ids, (12, 13, 14, 15))
                self.assertEqual(lineup.player_ids, tuple(range(1, 16)))
                self.assertEqual(lineup.captain_player_id, 3)
                self.assertEqual(lineup.vice_captain_player_id, 4)
                self.assertEqual(lineup.gameweek, 12)
                self.assertEqual(lineup.predicted_points, {})
                self.assertEqual(
                    LineUp.model_validate_json(lineup.model_dump_json()), lineup
                )
