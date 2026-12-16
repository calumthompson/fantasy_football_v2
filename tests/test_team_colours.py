import unittest
from types import SimpleNamespace

from app.components.player_lookup.team_colours import player_team_colours


class TeamColourTests(unittest.TestCase):
    def test_stable_club_code_controls_colour_and_unknown_clubs_have_fallback(self):
        players = [
            SimpleNamespace(
                player_id=pid,
                web_name=f"Player {pid}",
                team_fixed_id=code,
                team_season_id=season,
            )
            for pid, code, season in ((1, 3, 1), (2, 3, 99), (3, 8, 2), (4, 999, 3))
        ]
        colors = player_team_colours(players)
        self.assertEqual(colors["Player 1 (1)"], "#EF0107")
        self.assertEqual(colors["Player 2 (2)"], colors["Player 1 (1)"])
        self.assertEqual(colors["Player 3 (3)"], "#034694")
        self.assertEqual(colors["Player 4 (4)"], "#64748B")
