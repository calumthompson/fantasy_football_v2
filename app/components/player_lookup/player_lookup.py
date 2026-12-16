import pandas as pd
import streamlit as st

from app.components.player_lookup.prediction_explanation import (
    render_prediction_explanation,
)
from app.components.my_team.player_points_chart import render_player_comparison
from app.services.app_data import AppData
from app.services.deployment_restart import get_deployed_revision
from app.services.historical_forecasts import load_historical_player_forecasts


def render_player_lookup(app_data: AppData) -> None:
    render_player_comparison(app_data)
    snapshot = app_data.snapshot
    players_by_label = {
        f"{player.web_name} — {player.team_name} ({player.position})": player
        for player in snapshot.players
    }

    selected_label = st.selectbox(
        "Player name",
        options=sorted(players_by_label),
        index=None,
        placeholder="Type a player's name…",
    )
    if selected_label is None:
        st.info("Search for and select a player to view their fixtures.")
        return

    player = players_by_label[selected_label]
    st.subheader(player.web_name)
    summary_columns = st.columns(3)
    summary_columns[0].metric("Team", player.team_name)
    summary_columns[1].metric("Position", player.position)
    summary_columns[2].metric("Player ID", player.player_id)
    if player.news:
        st.warning(player.news)

    historical_predictions = {}
    unavailable = {}
    if player.this_season_performance:
        try:
            with st.spinner("Reconstructing forecasts at each gameweek deadline..."):
                historical, unavailable = load_historical_player_forecasts(
                    snapshot, player.player_id, get_deployed_revision()
                )
            historical_predictions = {
                p.fixture_id: p.predicted_points for p in historical.results
            }
        except (ValueError, TypeError) as error:
            st.warning(f"Historical forecasts unavailable: {error}")

    team_names = {team.team_season_id: team.name for team in snapshot.teams}
    history_rows = []
    for performance in sorted(
        player.this_season_performance,
        key=lambda performance: performance.kickoff_time,
        reverse=True,
    ):
        row = performance.model_dump()
        row["opponent"] = team_names.get(
            performance.opponent_team_season_id,
            str(performance.opponent_team_season_id),
        )
        row["venue"] = "Home" if performance.was_home else "Away"
        row["Predicted points"] = historical_predictions.get(performance.fixture_id)
        row["Forecast note"] = unavailable.get(performance.fixture_id, "")
        history_rows.append(row)

    st.markdown("#### Past fixtures")
    st.caption(
        "Draft current-season retrospective forecasts using today's saved models and only performance "
        "history available before each GW deadline. Both double-gameweek fixtures use "
        "the same cutoff. No historical availability adjustment. Position and difficulty "
        "use the loaded data; completion is estimated as kickoff + 3 hours. "
        "These are not archived forecasts or an independent model backtest. "
        "Unavailable predictions are left blank."
    )
    if history_rows:
        history = pd.DataFrame(history_rows)
        leading_columns = [
            "gameweek_number",
            "kickoff_time",
            "opponent",
            "venue",
            "total_points",
            "Predicted points",
        ]
        history = history[
            leading_columns
            + [column for column in history.columns if column not in leading_columns]
        ]
        st.caption("Select a fixture row to explain its predicted points with SHAP.")
        selection = st.dataframe(
            history,
            key=f"past_fixtures_{player.player_id}_{snapshot.retrieved_at.isoformat()}",
            on_select="rerun",
            selection_mode="single-row",
            hide_index=True,
            use_container_width=True,
            column_config={
                "kickoff_time": st.column_config.DatetimeColumn(
                    format="DD MMM YYYY HH:mm"
                ),
                "Predicted points": st.column_config.NumberColumn(format="%.2f"),
            },
        )
        if selection.selection.rows:
            selected = history.iloc[selection.selection.rows[0]]
            if pd.isna(selected["Predicted points"]):
                st.info(
                    "No historical prediction is available to explain for this fixture."
                )
            else:
                st.caption(
                    f"Selected GW{selected['gameweek_number']} · {selected['opponent']} · {selected['venue']}"
                )
                render_prediction_explanation(
                    app_data,
                    player.player_id,
                    int(selected["fixture_id"]),
                    historical=True,
                )
    else:
        st.info("No past fixtures are available for this player.")

    predictions = {
        (prediction.player_id, prediction.fixture_id): prediction.predicted_points
        for prediction in app_data.predictions.results
    }
    upcoming_rows = [
        {
            "Gameweek": fixture.gameweek_number,
            "Kickoff": fixture.kickoff_time,
            "Opponent": fixture.opponent_team_name,
            "Venue": "Home" if fixture.is_home else "Away",
            "Fixture difficulty": fixture.player_game_difficulty,
            "Opponent difficulty": fixture.opponent_game_difficulty,
            "Predicted points": predictions.get(
                (player.player_id, fixture.fixture_id),
                0.0,
            ),
            "Fixture ID": fixture.fixture_id,
        }
        for fixture in sorted(
            player.upcoming_fixtures,
            key=lambda fixture: (
                fixture.gameweek_number is None,
                fixture.gameweek_number or 0,
                fixture.kickoff_time is None,
                fixture.kickoff_time,
            ),
        )
    ]

    st.markdown("#### Upcoming fixtures")
    if upcoming_rows:
        st.caption("Select a fixture row to explain its predicted points with SHAP.")
        upcoming = pd.DataFrame(upcoming_rows)
        selection = st.dataframe(
            upcoming,
            key=f"upcoming_fixtures_{player.player_id}_{snapshot.retrieved_at.isoformat()}",
            on_select="rerun",
            selection_mode="single-row",
            hide_index=True,
            use_container_width=True,
            column_config={
                "Kickoff": st.column_config.DatetimeColumn(format="DD MMM YYYY HH:mm"),
                "Predicted points": st.column_config.NumberColumn(format="%.2f"),
            },
        )
        if selection.selection.rows:
            selected = upcoming.iloc[selection.selection.rows[0]]
            fixture_id = int(selected["Fixture ID"])
            if (player.player_id, fixture_id) not in predictions:
                st.info("No prediction is available to explain for this fixture.")
            else:
                st.caption(
                    f"Selected GW{selected['Gameweek']} · {selected['Opponent']} · {selected['Venue']}"
                )
                render_prediction_explanation(
                    app_data, player.player_id, fixture_id, historical=False
                )
    else:
        st.info("No upcoming fixtures are available for this player.")
