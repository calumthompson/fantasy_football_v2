import unittest
import sys
from streamlit.testing.v1 import AppTest
from types import SimpleNamespace
from unittest.mock import patch

from app.components.my_team.player_points_chart import (
    _player_fixture_details,
    _render_chart,
)
from app.components.my_team.transfer_recommendation import (
    build_transfer_actuals,
    build_transfer_forecasts,
)
from app.services.app_data import AppData


class TransferForecastTests(unittest.TestCase):
    def test_eight_weeks_transfer_colors_and_tooltips_without_bench_weighting(self):
        players = {
            pid: SimpleNamespace(
                player_id=pid,
                web_name=f"Player {pid}",
                team_name="Club",
                team_fixed_id=3,
                position="MID",
                status="Available",
                this_season_performance=[
                    SimpleNamespace(gameweek_number=gw, total_points=score)
                    for gw, score in ((6, 99), (7, 4), (7, 6), (9, -1), (10, 99))
                ],
                chance_of_playing_next_round=None,
                upcoming_fixtures=[
                    SimpleNamespace(
                        fixture_id=i,
                        gameweek_number=10,
                        opponent_team_name="Club",
                        player_game_difficulty=3,
                        is_home=True,
                    )
                    for i in (1, 2)
                ],
            )
            for pid in (1, 2, 3)
        }
        snapshot = SimpleNamespace(
            players=list(players.values()),
            gameweeks=[
                SimpleNamespace(number=i, is_next=i == 10) for i in range(1, 39)
            ],
            get_player_by_id=players.__getitem__,
            current_manager_team_picks=SimpleNamespace(substitute_player_ids=[1]),
        )
        data = AppData(
            snapshot,
            SimpleNamespace(
                results=[
                    SimpleNamespace(player_id=pid, fixture_id=i, predicted_points=4)
                    for pid in players
                    for i in (1, 2)
                ]
            ),
        )

        def comparison_page():
            from comparison_fixture import app_data
            from app.components.my_team.player_points_chart import (
                render_player_comparison,
            )

            render_player_comparison(app_data)

        with patch.dict(sys.modules, comparison_fixture=SimpleNamespace(app_data=data)):
            app = AppTest.from_function(comparison_page).run()
            self.assertFalse(app.exception)
            self.assertEqual(set(app.multiselect[0].value), {1, 2, 3})
            self.assertEqual(len(app.get("vega_lite_chart")), 1)
            app.multiselect[0].set_value([1, 2]).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("vega_lite_chart")), 1)
            app.multiselect[0].unselect(1).unselect(2).run()
            self.assertEqual(len(app.get("vega_lite_chart")), 0)

        transfer = SimpleNamespace(outgoing_player_ids=(1,), incoming_player_ids=(2,))
        frame, colors = build_transfer_forecasts(data, transfer)
        self.assertEqual(frame.index.tolist(), [f"GW{i}" for i in range(10, 18)])
        self.assertEqual(frame.columns.tolist(), ["Player 1 (1)", "Player 2 (2)"])
        self.assertEqual(frame.iloc[0].tolist(), [8, 8])
        for weight in (0.0, 1.0):
            data.bench_haircut = weight
            self.assertTrue(frame.equals(build_transfer_forecasts(data, transfer)[0]))
        data.bench_haircut = 0.25
        self.assertEqual(frame.iloc[1:].sum().sum(), 0)
        self.assertEqual(list(colors.values()), ["#E53935", "#174A8B"])
        details = _player_fixture_details(data, frame.index, (1, 2))
        with patch(
            "app.components.my_team.player_points_chart.st.vega_lite_chart"
        ) as chart:
            _render_chart(frame, "Player", details, colors=colors)
        chart_data, spec = chart.call_args.args
        self.assertEqual(len(chart_data), 16)
        self.assertEqual(
            spec["encoding"]["color"]["scale"]["range"], list(colors.values())
        )
        self.assertEqual(chart_data.iloc[0]["Opponent"], "Club, Club")
        self.assertEqual(spec["mark"]["type"], "line")
        historical = build_transfer_actuals(data, transfer)
        self.assertEqual(historical.index.tolist(), ["GW7", "GW8", "GW9"])
        # Actual points stay raw even for a benched player; doubles sum and blanks are zero.
        self.assertEqual(historical["Player 1 (1)"].tolist(), [109 / 3, 109 / 3, 3])
        with patch(
            "app.components.my_team.player_points_chart.st.vega_lite_chart"
        ) as chart:
            _render_chart(
                frame, "Player", details, colors=colors, historical=historical
            )
        chart_data, spec = chart.call_args.args
        self.assertEqual(len(chart_data), 22)
        self.assertEqual(
            spec["encoding"]["x"]["sort"], list(historical.index) + list(frame.index)
        )
        self.assertEqual(
            spec["encoding"]["strokeDash"]["scale"]["range"], [[6, 4], [1, 0]]
        )
        self.assertEqual(
            spec["encoding"]["color"]["scale"]["range"], list(colors.values())
        )
        self.assertEqual(
            set(chart_data["Measure"]), {"Actual (3-GW average)", "Forecast"}
        )
        snapshot.gameweeks = [SimpleNamespace(number=1, is_next=True)]
        self.assertTrue(build_transfer_actuals(data, transfer).empty)
        snapshot.gameweeks = [
            SimpleNamespace(number=i, is_next=i == 10) for i in range(1, 39)
        ]
        transfer.outgoing_player_ids = ()
        transfer.incoming_player_ids = ()
        self.assertTrue(build_transfer_forecasts(data, transfer)[0].empty)
        snapshot.gameweeks = snapshot.gameweeks[:12]
        transfer.incoming_player_ids = (2,)
        self.assertEqual(len(build_transfer_forecasts(data, transfer)[0]), 3)
