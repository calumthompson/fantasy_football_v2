import pandas as pd
import streamlit as st

from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    _get_forecast_gameweeks,
    _get_next_gameweek,
    render_team_table,
)
from app.services.app_data import AppData


def render_current_team(app_data: AppData) -> None:
    picks = app_data.snapshot.current_manager_team_picks
    st.subheader("Current squad")
    render_team_table(
        app_data,
        picks.starting_player_ids,
        picks.substitute_player_ids,
        picks.captain_player_id,
        picks.vice_captain_player_id,
    )


def render_all_players(app_data: AppData) -> None:
    snapshot = app_data.snapshot
    next_gameweek = _get_next_gameweek(snapshot)
    forecast_gameweeks = _get_forecast_gameweeks(snapshot, next_gameweek)
    predictions = {
        (prediction.player_id, prediction.fixture_id): prediction.predicted_points
        for prediction in app_data.predictions.results
    }

    all_players = []
    for player in snapshot.players:
        points_by_gameweek = _forecast_points_by_gameweek(
            player, forecast_gameweeks, predictions, app_data.playing_chance_haircut
        )
        next_fixtures = [
            fixture
            for fixture in player.upcoming_fixtures
            if fixture.gameweek_number == next_gameweek
        ]
        row = {
            "Player": player.web_name,
            "Status": player.status,
            "Next round playing chance": player.chance_of_playing_next_round,
            "Position": player.position,
            "Next opponent": ", ".join(
                fixture.opponent_team_name for fixture in next_fixtures
            )
            or "Blank",
            "Next game difficulty": ", ".join(
                str(fixture.player_game_difficulty) for fixture in next_fixtures
            )
            or "Blank",
        }
        for number_of_gameweeks in range(1, 6):
            gameweeks = forecast_gameweeks[:number_of_gameweeks]
            row[f"Next {number_of_gameweeks} GW mean"] = (
                sum(points_by_gameweek[gameweek] for gameweek in gameweeks)
                / len(gameweeks)
                if gameweeks
                else 0.0
            )
        all_players.append(row)

    all_players_forecast = pd.DataFrame(all_players).sort_values(
        by="Next 5 GW mean",
        ascending=False,
    )
    mean_columns = {
        f"Next {number_of_gameweeks} GW mean": st.column_config.NumberColumn(
            format="%.2f"
        )
        for number_of_gameweeks in range(1, 6)
    }

    st.subheader("All-player forecast")
    st.dataframe(
        all_players_forecast,
        hide_index=True,
        use_container_width=True,
        column_config={
            **mean_columns,
            "Next round playing chance": st.column_config.NumberColumn(format="%d%%"),
        },
    )
