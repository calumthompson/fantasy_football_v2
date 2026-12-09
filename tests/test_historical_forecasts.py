import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.services.app_data import AppData
from domain.gameweek import Fixture, GameWeek
from domain.models import Team
from domain.player import Player, PlayerFixturePerformance, PlayerPerformanceStats
from domain.snapshot import FPLSnapshot
from prediction.historical import (
    HistoricalForecastRunner,
    HistoricalForecastUnavailable,
    build_historical_snapshot,
)
from prediction.models.base_model import (
    ModelResult,
    PlayerFixturePrediction,
)
from prediction.models.ensemble_model import ensemble_model
from prediction.models.in_season_model import in_season_model


class HistoricalForecastTests(unittest.TestCase):
    def setUp(self):
        self.cutoff = datetime(2026, 1, 10, 12, tzinfo=UTC)

        def fixture(fid, kickoff, gw, finished=True):
            return Fixture(
                fixture_id=fid,
                fixture_fixed_id=fid,
                gameweek_number=gw,
                kickoff_time=kickoff,
                finished=finished,
                started=finished,
                home_team_season_id=1,
                away_team_season_id=2,
                home_team_difficulty=3,
                away_team_difficulty=4,
            )

        self.fixtures = [
            fixture(1, self.cutoff - timedelta(days=5), 1),
            fixture(2, self.cutoff - timedelta(hours=1), 1),
            fixture(3, self.cutoff + timedelta(days=1), 2),
            fixture(4, self.cutoff + timedelta(days=3), 2),
            fixture(5, self.cutoff + timedelta(days=8), 3),
        ]
        history = []
        for f in self.fixtures:
            stats = {name: 0 for name in PlayerPerformanceStats.model_fields}
            stats.update(total_points=6 if f.fixture_id == 1 else 999, minutes=90)
            history.append(
                PlayerFixturePerformance(
                    **stats,
                    player_id=10,
                    fixture_id=f.fixture_id,
                    opponent_team_season_id=2,
                    was_home=True,
                    kickoff_time=f.kickoff_time,
                    home_team_score=1,
                    away_team_score=0,
                    gameweek_number=f.gameweek_number,
                    modified=False,
                    value=50,
                    transfers_balance=0,
                    selected=100,
                    transfers_in=0,
                    transfers_out=0,
                    player_game_difficulty=3,
                    opponent_game_difficulty=4,
                )
            )
        self.player = Player(
            player_id=10,
            player_fixed_id=10,
            first_name="Test",
            second_name="Player",
            web_name="Test Player",
            team_season_id=2,
            team_fixed_id=2,
            team_name="Chelsea",
            position_id=3,
            position="MID",
            value=90,
            news="",
            status="Injured",
            chance_of_playing_next_round=0,
            last_season_performance=None,
            this_season_performance=history,
            upcoming_fixtures=[],
        )
        self.snapshot = FPLSnapshot.model_construct(
            players=[self.player],
            fixtures=self.fixtures,
            gameweeks=[
                GameWeek(
                    number=gw,
                    deadline=self.cutoff + timedelta(days=(gw - 2) * 7),
                    is_previous=False,
                    is_current=gw == 3,
                    is_next=False,
                )
                for gw in (1, 2, 3)
            ],
            teams=[
                Team(team_season_id=1, team_fixed_id=1, name="Arsenal"),
                Team(team_season_id=2, team_fixed_id=2, name="Chelsea"),
            ],
            retrieved_at=self.cutoff + timedelta(days=10),
            started_at=self.cutoff,
            time_to_complete=timedelta(0),
        )

    def test_cutoff_excludes_target_double_gameweek_and_near_deadline_match(self):
        historical = build_historical_snapshot(self.snapshot, 10, 2)
        player = historical.players[0]
        self.assertEqual([p.fixture_id for p in player.this_season_performance], [1])
        self.assertEqual([f.fixture_id for f in player.upcoming_fixtures], [3, 4])
        self.assertEqual(player.team_name, "Arsenal")
        self.assertEqual(player.value, 50)
        self.assertEqual(player.status, "Unknown")
        self.assertEqual({f.fixture_id for f in historical.fixtures if f.finished}, {1})
        features = in_season_model._generate_records_from_snapshot(historical)[0]
        self.assertEqual(features["calc_total_points_mean_last_3_fixtures"], 6)
        self.assertEqual(len(self.player.this_season_performance), 5)
        self.assertEqual(self.player.team_name, "Chelsea")
        self.assertTrue(self.fixtures[2].finished)

    def test_real_ensemble_scores_both_fixtures_without_target_result_leakage(self):
        before = ensemble_model.predict_for_snapshot(
            build_historical_snapshot(self.snapshot, 10, 2)
        )
        self.assertEqual({p.fixture_id for p in before.results}, {3, 4})
        for performance in self.player.this_season_performance[1:]:
            performance.total_points = -100
            performance.minutes = 0
        after = ensemble_model.predict_for_snapshot(
            build_historical_snapshot(self.snapshot, 10, 2)
        )
        self.assertEqual(before.results, after.results)

    def test_historical_shap_sums_to_the_same_fixture_prediction(self):
        historical = build_historical_snapshot(self.snapshot, 10, 2)
        predicted = ensemble_model.predict_for_snapshot(historical)
        explanation = ensemble_model.explain_for_snapshot(historical, 10, 3)
        self.assertEqual(
            set(explanation.contributions), set(ensemble_model.feature_columns)
        )
        self.assertAlmostEqual(
            explanation.base_value + sum(explanation.contributions.values()),
            explanation.predicted_points,
            places=9,
        )
        self.assertAlmostEqual(
            explanation.predicted_points,
            predicted.get_score_for_player_and_fixture_id(10, 3),
            places=9,
        )
        self.assertEqual(explanation.feature_values["target_gw"], 2)
        self.assertEqual(explanation.feature_values["team"], "Arsenal")

    def test_missing_deadline_is_reported(self):
        with self.assertRaisesRegex(
            HistoricalForecastUnavailable, "deadline unavailable"
        ):
            build_historical_snapshot(self.snapshot, 10, 99)

    def test_latest_gameweek_is_predicted_before_target_fixtures_finish(self):
        # The latest history row can be present before its fixture is complete.
        self.fixtures[4].finished = False
        self.fixtures[4].started = True
        result, unavailable = HistoricalForecastRunner(
            ensemble_model
        ).predict_player_history(self.snapshot, 10)
        self.assertIn(5, {p.fixture_id for p in result.results})
        self.assertNotIn(5, unavailable)
        historical = build_historical_snapshot(self.snapshot, 10, 3)
        self.assertNotIn(
            5, {p.fixture_id for p in historical.players[0].this_season_performance}
        )
        self.assertEqual(historical.players[0].upcoming_fixtures[0].fixture_id, 5)

    def test_double_gameweek_predictions_do_not_require_both_targets_to_finish(self):
        self.fixtures[3].finished = False
        self.fixtures[3].started = False
        result = ensemble_model.predict_for_snapshot(
            build_historical_snapshot(self.snapshot, 10, 2)
        )
        self.assertEqual({p.fixture_id for p in result.results}, {3, 4})
        self.assertEqual(
            {
                p.fixture_id
                for p in build_historical_snapshot(self.snapshot, 10, 2)
                .players[0]
                .this_season_performance
            },
            {1},
        )

    def test_player_lookup_shows_historical_prediction_beside_actual_points(self):
        def page():
            from historical_ui_fixture import data

            from app.components.player_lookup.player_lookup import render_player_lookup

            render_player_lookup(data)

        data = AppData(self.snapshot, ModelResult("test", self.cutoff, []))
        result = ModelResult(
            "test",
            self.cutoff,
            [
                PlayerFixturePrediction(
                    player_id=10, fixture_id=3, predicted_points=4.25
                )
            ],
        )
        from streamlit import dataframe as real_dataframe

        selected_rows = []

        def selectable_table(table, **kwargs):
            rendered = real_dataframe(table, **kwargs)
            if kwargs.get("key", "").startswith("past_fixtures_"):
                return SimpleNamespace(selection=SimpleNamespace(rows=selected_rows))
            return rendered

        with patch.dict(
            sys.modules, historical_ui_fixture=SimpleNamespace(data=data)
        ), patch(
            "app.components.player_lookup.player_lookup.load_historical_player_forecasts",
            return_value=(result, {4: "Unavailable fixture metadata"}),
        ), patch(
            "app.components.player_lookup.player_lookup.get_deployed_revision",
            return_value="draft",
        ), patch(
            "app.components.player_lookup.player_lookup.st.dataframe",
            side_effect=selectable_table,
        ), patch(
            "app.components.player_lookup.player_lookup.render_prediction_explanation",
        ) as render_explanation:
            app = AppTest.from_function(page).run()
            app.selectbox[0].select("Test Player — Chelsea (MID)").run()
            render_explanation.assert_not_called()
            selected_rows.append(2)  # Fixture 3 in reverse chronological order.
            app.run()
            self.assertFalse(app.exception)
            render_explanation.assert_called_once_with(data, 10, 3, historical=True)
            selected_rows[0] = 1  # Fixture 4 has no prediction to explain.
            render_explanation.reset_mock()
            app.run()
            render_explanation.assert_not_called()
            self.assertTrue(
                any("No historical prediction" in info.value for info in app.info)
            )
        self.assertFalse(app.exception)
        table = app.dataframe[0].value
        self.assertEqual(
            table.loc[table.fixture_id == 3, "Predicted points"].iloc[0], 4.25
        )
        self.assertTrue(
            table.loc[table.fixture_id == 4, "Predicted points"].isna().all()
        )
