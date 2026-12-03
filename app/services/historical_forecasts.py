import streamlit as st

from domain.snapshot import FPLSnapshot
from prediction.historical import HistoricalForecastRunner
from prediction.models.base_model import ModelResult
from prediction.models.ensemble_model import ensemble_model


@st.cache_data(show_spinner=False)
def load_historical_player_forecasts(
    snapshot: FPLSnapshot, player_id: int, revision: str
) -> tuple[ModelResult, dict[int, str]]:
    """Compute on player selection and cache by source data and deployed revision."""
    runner = HistoricalForecastRunner(ensemble_model)
    return runner.predict_player_history(snapshot, player_id)
