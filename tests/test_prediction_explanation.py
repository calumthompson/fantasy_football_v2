import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.components.player_lookup.prediction_explanation import build_shap_waterfall
from prediction.models.base_model import PredictionExplanation


class PredictionExplanationTests(unittest.TestCase):
    def setUp(self):
        self.explanation = PredictionExplanation(
            model_name="Test",
            base_value=2,
            predicted_points=3.5,
            feature_values={"was_home": True, "in_season_model_score": float("nan")},
            contributions={"was_home": 2, "in_season_model_score": -0.5},
        )

    def test_waterfall_preserves_additivity_and_missing_input_labels(self):
        chart = build_shap_waterfall(self.explanation)
        self.assertEqual(
            chart.Feature.tolist(),
            ["Baseline", "Home fixture", "In-season model score", "Prediction"],
        )
        self.assertEqual(chart.iloc[-2].End, self.explanation.predicted_points)
        self.assertEqual(chart.iloc[2]["Feature value"], "Missing")
        self.assertEqual(chart.iloc[2].Direction, "Lowers prediction")

    def test_explanation_chart_renders_on_demand(self):
        def page():
            from explanation_fixture import data

            from app.components.player_lookup.prediction_explanation import (
                render_prediction_explanation,
            )

            render_prediction_explanation(data, 1, 2, historical=True)

        data = SimpleNamespace(snapshot="snapshot")
        with patch.dict(
            sys.modules, explanation_fixture=SimpleNamespace(data=data)
        ), patch(
            "app.components.player_lookup.prediction_explanation.load_player_forecast_explanation",
            return_value=self.explanation,
        ) as explain, patch(
            "app.components.player_lookup.prediction_explanation.get_deployed_revision",
            return_value="draft",
        ):
            app = AppTest.from_function(page).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[1].value, "3.50 pts")
        self.assertEqual(len(app.get("vega_lite_chart")), 1)
        explain.assert_called_once_with("snapshot", 1, 2, "draft", True)
