import unittest
from types import SimpleNamespace

from app.components.my_team.team_table import build_team_table
from app.services.app_data import AppData


class TeamTableTests(unittest.TestCase):
    def test_double_and_blank_gameweeks_and_short_season_average(self):
        player = SimpleNamespace(
            player_id=1,
            web_name="Player",
            position="MID",
            team_name="Club",
            status="Available",
            chance_of_playing_next_round=None,
            value=75,
            upcoming_fixtures=[
                SimpleNamespace(
                    fixture_id=i,
                    gameweek_number=37,
                    opponent_team_name=f"Opponent {i}",
                    player_game_difficulty=i,
                )
                for i in (1, 2)
            ],
        )
        app_data = AppData(
            playing_chance_haircut=0.20,
            snapshot=SimpleNamespace(
                players=[player],
                gameweeks=[
                    SimpleNamespace(number=37, is_next=True),
                    SimpleNamespace(number=38, is_next=False),
                ],
                get_player_by_id=lambda _: player,
            ),
            predictions=SimpleNamespace(
                results=[
                    SimpleNamespace(player_id=1, fixture_id=i, predicted_points=score)
                    for i, score in ((1, 4.0), (2, 6.0))
                ]
            ),
        )
        app_data.bench_haircut = 0.25
        bench = build_team_table(app_data, [1], 1, 2)
        self.assertEqual(bench.iloc[0]["Next week forecast points"], 10)
        self.assertEqual(bench.iloc[0]["Next 5 weeks avg forecast points"], 5)
        table = build_team_table(app_data, [1], 1, 2, {1: "From bench"})
        self.assertEqual(
            table.columns.tolist(),
            [
                "Player",
                "Position",
                "Team",
                "Status",
                "Current cost",
                "Next opp",
                "Next difficulty",
                "Change",
                "Captaincy",
                "Next week forecast points",
                "Next 5 weeks avg forecast points",
            ],
        )
        row = table.iloc[0]
        self.assertEqual(row["Next week forecast points"], 10)
        self.assertEqual(row["Next 5 weeks avg forecast points"], 5)
        self.assertEqual(row["Current cost"], 7.5)
        self.assertEqual(row["Next opp"], "Opponent 1, Opponent 2")
        self.assertEqual(row["Next difficulty"], "1, 2")
        self.assertEqual(row["Captaincy"], "C")
        self.assertEqual(row["Change"], "From bench")
