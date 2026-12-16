import math

import pandas as pd
import streamlit as st
from catboost import CatBoostError

from app.services.app_data import AppData
from app.services.deployment_restart import get_deployed_revision
from app.services.prediction_explanations import load_player_forecast_explanation
from prediction.models.base_model import PredictionExplanation

FEATURE_LABELS = {
    "team": "Team",
    "position": "Position",
    "target_gw": "Gameweek",
    "was_home": "Home fixture",
    "pre_season_model_score": "Pre-season model score",
    "in_season_model_score": "In-season model score",
    "player_game_difficulty": "Fixture difficulty",
    "opponent_game_difficulty": "Opponent difficulty",
}


def build_shap_waterfall(explanation: PredictionExplanation) -> pd.DataFrame:
    rows = [
        {
            "Feature": "Baseline",
            "Feature value": "",
            "Contribution": explanation.base_value,
            "Start": 0.0,
            "End": explanation.base_value,
            "Direction": "Total",
        }
    ]
    running = explanation.base_value
    for name, contribution in sorted(
        explanation.contributions.items(), key=lambda item: -abs(item[1])
    ):
        value = explanation.feature_values[name]
        if value is None or (isinstance(value, float) and math.isnan(value)):
            formatted = "Missing"
        elif isinstance(value, float):
            formatted = f"{value:.3f}"
        else:
            formatted = str(value)
        rows.append(
            {
                "Feature": FEATURE_LABELS.get(name, name),
                "Feature value": formatted,
                "Contribution": contribution,
                "Start": running,
                "End": running + contribution,
                "Direction": (
                    "Raises prediction" if contribution >= 0 else "Lowers prediction"
                ),
            }
        )
        running += contribution
    rows.append(
        {
            "Feature": "Prediction",
            "Feature value": "",
            "Contribution": explanation.predicted_points,
            "Start": 0.0,
            "End": explanation.predicted_points,
            "Direction": "Total",
        }
    )
    return pd.DataFrame(rows)


def render_prediction_explanation(
    app_data: AppData, player_id: int, fixture_id: int, historical: bool
) -> None:
    st.markdown("#### Why this prediction? — SHAP")
    try:
        with st.spinner("Explaining the selected prediction..."):
            explanation = load_player_forecast_explanation(
                app_data.snapshot,
                player_id,
                fixture_id,
                get_deployed_revision(),
                historical,
            )
    except (ValueError, TypeError, CatBoostError) as error:
        st.info(f"Explanation unavailable: {error}")
        return
    columns = st.columns(2)
    columns[0].metric("Model baseline", f"{explanation.base_value:.2f} pts")
    columns[1].metric("Predicted points", f"{explanation.predicted_points:.2f} pts")
    st.vega_lite_chart(
        build_shap_waterfall(explanation),
        {
            "mark": {"type": "bar", "cornerRadius": 2},
            "encoding": {
                "y": {
                    "field": "Feature",
                    "type": "nominal",
                    "sort": None,
                    "title": None,
                },
                "x": {
                    "field": "Start",
                    "type": "quantitative",
                    "title": "Predicted points",
                },
                "x2": {"field": "End"},
                "color": {
                    "field": "Direction",
                    "type": "nominal",
                    "scale": {
                        "domain": ["Raises prediction", "Lowers prediction", "Total"],
                        "range": ["#E53935", "#174A8B", "#888888"],
                    },
                },
                "tooltip": [
                    {"field": "Feature", "type": "nominal"},
                    {"field": "Feature value", "type": "nominal"},
                    {"field": "Contribution", "type": "quantitative", "format": "+.3f"},
                ],
            },
        },
        width="stretch",
    )
    st.caption(
        "Baseline + SHAP contributions = predicted points. Red raises the forecast; "
        "blue lowers it. Hover to see each input value and contribution in points. "
        "This explains the ensemble model: the pre-season and in-season scores are "
        "inputs, rather than separate explanations of their underlying features. "
        "Historical rows use the same reconstructed deadline inputs as the table."
    )
