import pandas as pd
import streamlit as st

from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    render_lineup,
)
from app.services.app_data import AppData
from optimiser import _get_upcoming_gameweeks, create_optimal_team, recommend_lineup


def render_optimal_team(app_data: AppData, number_of_gameweeks: int = 5) -> None:
    """Show the optimal £100m squad for the selected forecast horizon."""
    st.subheader("Best predicted team")
    st.caption(
        "Optimised across all players for the selected forecast horizon: "
        "15 players within £100m, with 2 goalkeepers, 5 defenders, "
        "5 midfielders, 3 forwards and at most 3 players per club. "
        "Forecast totals include all 15 players, without captain multipliers."
    )
    snapshot = app_data.snapshot
    predictions = {
        (prediction.player_id, prediction.fixture_id): prediction.predicted_points
        for prediction in app_data.predictions.results
    }
    gameweeks = _get_upcoming_gameweeks(snapshot)[:number_of_gameweeks]
    if not gameweeks:
        st.info("No upcoming gameweeks are available.")
        return

    gameweek_label = (
        f"GW{gameweeks[0]}"
        if len(gameweeks) == 1
        else f"GW{gameweeks[0]}–GW{gameweeks[-1]}"
    )
    candidates = pd.DataFrame(
        [
            {
                "player_id": player.player_id,
                "name": player.web_name,
                "position": player.position,
                "team": player.team_name,
                "value": player.value,
                "Forecast": sum(
                    _forecast_points_by_gameweek(
                        player, gameweeks, predictions, app_data.playing_chance_haircut
                    ).values()
                ),
            }
            for player in snapshot.players
        ]
    )
    try:
        squad = create_optimal_team(candidates, target_column="Forecast")
        lineup = recommend_lineup(
            snapshot,
            app_data.predictions,
            set(squad["player_id"]),
            app_data.playing_chance_haircut,
        )
    except ValueError as error:
        st.info(f"No optimal team available: {error}")
        return

    columns = st.columns(2)
    columns[0].metric(
        f"{gameweek_label} squad forecast", f"{squad['Forecast'].sum():.2f} pts"
    )
    columns[1].metric("Squad cost", f"£{squad['value'].sum() / 10:.1f}m")
    render_lineup(app_data, lineup)
