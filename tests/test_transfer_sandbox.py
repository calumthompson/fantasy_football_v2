import unittest
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.components.my_team.squad_forecast import build_squad_forecast
from app.services.app_data import AppData
from domain.lineup import LineUp


class TransferSandboxTests(unittest.TestCase):
    def setUp(self):
        # This chart fixture has one player; legal-XI solving is covered by solver tests.
        score = patch(
            "app.components.my_team.squad_forecast.forecast_xi_points",
            side_effect=lambda snapshot, ids, forecast, weight, include_captain: sum(
                forecast[pid] for pid in ids
            ),
        )
        score.start()
        self.addCleanup(score.stop)
        self.snapshot = SimpleNamespace(
            players=[
                SimpleNamespace(
                    player_id=1,
                    web_name="Current",
                    position="DEF",
                    team_name="Club",
                    value=50,
                    status="Available",
                    chance_of_playing_next_round=None,
                    upcoming_fixtures=[
                        SimpleNamespace(fixture_id=1, gameweek_number=1),
                        SimpleNamespace(fixture_id=2, gameweek_number=1),
                        SimpleNamespace(fixture_id=3, gameweek_number=3),
                    ],
                )
            ],
            gameweeks=[SimpleNamespace(number=i, is_next=i == 1) for i in range(1, 7)],
            current_manager_team_picks=LineUp(
                captain_player_id=1,
                vice_captain_player_id=2,
                starting_player_ids=[1],
                substitute_player_ids=[],
            ),
            recommendation_team_picks=True,
            recommendation_gameweek=1,
            manager=SimpleNamespace(manager_id=123),
        )
        self.snapshot.get_player_by_id = lambda pid: self.snapshot.players[0]
        self.app_data = AppData(
            self.snapshot,
            SimpleNamespace(
                results=[
                    SimpleNamespace(player_id=1, fixture_id=1, predicted_points=3),
                    SimpleNamespace(player_id=1, fixture_id=2, predicted_points=4),
                ]
            ),
        )

    def test_chart_uses_five_calendar_gameweeks_and_sums_double_fixtures(self):
        frame = build_squad_forecast(
            self.app_data,
            {"Current team": {1}, "Recommended team": {1}, "Forced-transfer team": {1}},
        )
        self.assertEqual(frame.index.tolist(), ["GW1", "GW2", "GW3", "GW4", "GW5"])
        self.assertEqual(frame["Current team"].tolist(), [7, 0, 0, 0, 0])
        self.assertTrue(frame["Current team"].equals(frame["Recommended team"]))

    def test_team_comparison_renders_current_and_recommended_series(self):
        from app.components.my_team.squad_forecast import render_squad_forecast

        with patch("app.components.my_team.squad_forecast.st.vega_lite_chart") as chart:
            render_squad_forecast(
                self.app_data, {"Current team": {1}, "Recommended team": {1}}
            )
        chart_data = chart.call_args.args[0]
        self.assertEqual(set(chart_data["Team"]), {"Current team", "Recommended team"})
        self.assertEqual(len(chart_data), 10)

    def test_sandbox_renders_chart_and_handles_invalid_selections(self):
        def page():
            from tests_sandbox_fixture import app_data

            from app.components.my_team.transfer_sandbox import render_transfer_sandbox

            render_transfer_sandbox(app_data)

        import sys

        fixture = SimpleNamespace(app_data=self.app_data)
        plan = SimpleNamespace(
            outgoing_player_ids=(),
            incoming_player_ids=(),
            remaining_bank=0,
            predicted_points_gain=0,
        )
        with patch.dict(sys.modules, tests_sandbox_fixture=fixture), patch(
            "app.components.my_team.transfer_sandbox.recommendation_app_data",
            side_effect=lambda data: data,
        ), patch(
            "app.components.my_team.transfer_sandbox.recommend_transfers",
            return_value=plan,
        ) as solve, patch(
            "app.components.my_team.transfer_sandbox.recommend_lineup",
            side_effect=ValueError("No lineup in fixture"),
        ):
            app = AppTest.from_function(page).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.multiselect), 2)
            self.assertEqual(len(app.get("vega_lite_chart")), 1)
            solve.side_effect = ValueError(
                "Forced selections exceed the maximum transfers"
            )
            app.multiselect[0].select(1).run()
            self.assertFalse(app.exception)
            self.assertIn("Cannot complete", app.warning[0].value)
            self.assertEqual(solve.call_args.kwargs["forced_outgoing_ids"], {1})


if __name__ == "__main__":
    unittest.main()
