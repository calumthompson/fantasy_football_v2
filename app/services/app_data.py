import streamlit as st
from dataclasses import dataclass
from prediction.availability import adjust_for_availability

from domain.snapshot import FPLSnapshot
from settings import DEFAULT_BENCH_HAIRCUT, DEFAULT_PLAYING_CHANCE_HAIRCUT
from integrations.fpl_api import FPLAPIClient
from prediction.models.base_model import ModelResult
from prediction.models.ensemble_model import ensemble_model


@dataclass
class AppData:
    snapshot: FPLSnapshot
    predictions: ModelResult
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT
    bench_haircut: float = DEFAULT_BENCH_HAIRCUT

    def get_forecast_points_for_gameweek_player(
        self, player_id: int, gameweek: int
    ) -> float:
        """Return one player's weekly points, adjusted for availability, without bench weighting."""
        player = self.snapshot.get_player_by_id(player_id)
        fixture_ids = {
            fixture.fixture_id
            for fixture in player.upcoming_fixtures
            if fixture.gameweek_number == gameweek
        }
        fixture_points = (
            {
                prediction.fixture_id: prediction.predicted_points
                for prediction in self.predictions.results
                if prediction.player_id == player_id
                and prediction.fixture_id in fixture_ids
            }
            if fixture_ids
            else {}
        )
        points = sum(fixture_points.values())
        return adjust_for_availability(
            points,
            player.status,
            player.chance_of_playing_next_round,
            self.playing_chance_haircut,
        )


@st.cache_data
def load_app_data(manager_id: int, revision: str) -> AppData:
    """Cache each manager's data separately for each deployed Git revision."""

    snapshot = FPLAPIClient(manager_id).load_snapshot()
    model_results = ensemble_model.predict_for_snapshot(snapshot)

    return AppData(snapshot=snapshot, predictions=model_results)
