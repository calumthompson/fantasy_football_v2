import streamlit as st

from domain.snapshot import FPLSnapshot
from prediction.historical import build_historical_snapshot
from prediction.models.base_model import PredictionExplanation
from prediction.models.ensemble_model import ensemble_model


@st.cache_data(show_spinner=False)
def load_player_forecast_explanation(
    snapshot: FPLSnapshot,
    player_id: int,
    fixture_id: int,
    revision: str,
    historical: bool,
) -> PredictionExplanation:
    """Calculate SHAP only for a selected row, with the matching model inputs."""
    player = snapshot.get_player_by_id(player_id)
    if historical:
        performance = next(
            (p for p in player.this_season_performance if p.fixture_id == fixture_id),
            None,
        )
        if performance is None:
            raise ValueError("Historical fixture unavailable")
        inputs = build_historical_snapshot(
            snapshot, player_id, performance.gameweek_number
        )
    else:
        inputs = snapshot.model_copy(update={"players": [player]})
    return ensemble_model.explain_for_snapshot(inputs, player_id, fixture_id)
