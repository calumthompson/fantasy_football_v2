import streamlit as st

from app.components.my_team.team_table import (
    render_lineup,
)
from app.services.app_data import AppData
from optimiser import _get_upcoming_gameweeks, create_optimal_team, recommend_lineup


def render_optimal_team(app_data: AppData, number_of_gameweeks: int = 5) -> None:
    """Show the optimal £100m squad for the selected forecast horizon."""
    st.subheader("Best predicted team")
    st.caption(
        "Optimised across all players for the selected forecast horizon: "
        f"Bench forecasts count at {app_data.bench_haircut:.0%} of their value. "
        "15 players within £100m, with 2 goalkeepers, 5 defenders, "
        "5 midfielders, 3 forwards and at most 3 players per club. "
        "The average weekly forecast sums the displayed XI plus weighted bench across the selected "
        "horizon and divides by the number of gameweeks, without captain multipliers. "
        "Uplift compares the displayed squad with your current squad, "
        "holding both lineups fixed across that horizon."
    )
    snapshot = app_data.snapshot
    gameweeks = _get_upcoming_gameweeks(snapshot)[:number_of_gameweeks]
    if not gameweeks:
        st.info("No upcoming gameweeks are available.")
        return

    gameweek_label = (
        f"GW{gameweeks[0]}"
        if len(gameweeks) == 1
        else f"GW{gameweeks[0]}–GW{gameweeks[-1]}"
    )
    forecast = {
        player.player_id: sum(
            (
                app_data.get_forecast_points_for_gameweek_player(player.player_id, gw)
                for gw in gameweeks
            )
        )
        for player in snapshot.players
    }
    try:
        squad = create_optimal_team(
            snapshot, forecast, bench_haircut=app_data.bench_haircut
        )
        lineup = recommend_lineup(
            snapshot,
            app_data.get_forecast_points_for_gameweek_player,
            set(squad),
        )
    except ValueError as error:
        st.info(f"No optimal team available: {error}")
        return

    weekly_forecast = sum(forecast[pid] for pid in lineup.starting_player_ids) / len(
        gameweeks
    )
    weekly_forecast += (
        app_data.bench_haircut
        * sum(forecast[pid] for pid in lineup.substitute_player_ids)
        / len(gameweeks)
    )
    current_weekly_forecast = sum(
        forecast[pid] for pid in snapshot.current_manager_team_picks.starting_player_ids
    ) / len(gameweeks)
    current_weekly_forecast += (
        app_data.bench_haircut
        * sum(
            forecast[pid]
            for pid in snapshot.current_manager_team_picks.substitute_player_ids
        )
        / len(gameweeks)
    )
    columns = st.columns(3)
    columns[0].metric(
        f"Average weekly weighted squad forecast ({gameweek_label})",
        f"{weekly_forecast:.2f} pts/week",
    )
    columns[1].metric(
        f"Average weekly weighted squad uplift vs current team ({gameweek_label})",
        f"{weekly_forecast - current_weekly_forecast:+.2f} pts/week",
    )
    columns[2].metric(
        "Squad cost",
        f"£{sum(snapshot.get_player_by_id(pid).value for pid in squad) / 10:.1f}m",
    )
    render_lineup(app_data, lineup)
