from dataclasses import replace

import streamlit as st

from app.components.my_team.team_table import render_lineup
from app.services.app_data import AppData
from optimiser import (
    _forecast_player_points,
    forecast_xi_points,
    recommend_lineup,
    recommend_transfers,
)


def _format_price(value: int) -> str:
    return f"£{value / 10:.1f}m"


def recommendation_app_data(app_data: AppData) -> AppData:
    """Use the latest permanent squad and its matching bank for transfer planning."""
    snapshot = app_data.snapshot
    return replace(
        app_data,
        snapshot=snapshot.model_copy(
            update={
                "current_manager_team_picks": snapshot.recommendation_team_picks,
                "manager": snapshot.manager.model_copy(
                    update={"bank": snapshot.recommendation_bank}
                ),
            }
        ),
    )


def render_transfer_recommendation(
    app_data: AppData,
    number_of_gameweeks: int = 5,
    number_of_transfers: int = 1,
    minimum_remaining_bank: int = 0,
) -> None:
    """Show the best forecast transfers within the selected swap limit."""
    st.subheader("Recommended transfers")

    snapshot = app_data.snapshot
    if snapshot.recommendation_team_picks is None:
        st.info("No team from a gameweek without an active Free Hit is available.")
        return

    st.caption(
        f"Based on your GW{snapshot.recommendation_gameweek} team (no Free Hit active)."
    )
    app_data = recommendation_app_data(app_data)

    try:
        recommendation = recommend_transfers(
            app_data.snapshot,
            app_data.predictions,
            number_of_gameweeks=number_of_gameweeks,
            number_of_transfers=number_of_transfers,
            minimum_remaining_bank=minimum_remaining_bank,
            bench_haircut=app_data.bench_haircut,
            playing_chance_haircut=app_data.playing_chance_haircut,
        )
    except ValueError as error:
        st.info(f"No transfer recommendation available: {error}")
        return

    next_week = recommendation.gameweeks[0]
    next_week_forecast = _forecast_player_points(
        app_data.snapshot,
        app_data.predictions,
        {next_week},
        app_data.playing_chance_haircut,
    )
    gameweek_label = (
        f"GW{recommendation.gameweeks[0]}"
        if len(recommendation.gameweeks) == 1
        else f"GW{recommendation.gameweeks[0]}–GW{recommendation.gameweeks[-1]}"
    )
    if not recommendation.incoming_player_ids:
        st.info(
            "Keep your current squad. "
            + (
                "The transfer limit is zero."
                if number_of_transfers == 0
                else f"No legal transfers improve the {gameweek_label} forecast."
            )
        )
    else:
        count = len(recommendation.incoming_player_ids)
        st.success(f"Recommended {count} transfer{'s' if count != 1 else ''}.")
        columns = st.columns(2)
        for column, label, player_ids in (
            (columns[0], "Transfer out", recommendation.outgoing_player_ids),
            (columns[1], "Transfer in", recommendation.incoming_player_ids),
        ):
            column.markdown(f"**{label}**")
            for player_id in player_ids:
                player = snapshot.get_player_by_id(player_id)
                column.write(
                    f"{player.web_name} ({player.position}) — {_format_price(player.value)} · "
                    f"GW{next_week}: {next_week_forecast[player_id]:.2f} pts"
                )
    current_ids = set(app_data.snapshot.current_manager_team_picks.player_ids)
    new_ids = (current_ids - set(recommendation.outgoing_player_ids)) | set(
        recommendation.incoming_player_ids
    )
    next_week_gain = forecast_xi_points(
        app_data.snapshot, new_ids, next_week_forecast, app_data.bench_haircut
    ) - forecast_xi_points(
        app_data.snapshot, current_ids, next_week_forecast, app_data.bench_haircut
    )
    columns = st.columns(2)
    columns[0].metric(
        f"Weighted squad forecast gain next week (GW{next_week})",
        f"{next_week_gain:+.2f} pts",
    )
    columns[1].metric(
        f"Average weekly weighted squad uplift ({gameweek_label})",
        f"{recommendation.predicted_points_gain / len(recommendation.gameweeks):+.2f} pts/week",
    )
    st.caption(
        f"Up to {number_of_transfers} transfers allowed. "
        f"Remaining bank: {_format_price(recommendation.remaining_bank)}. "
        f"Minimum required: {_format_price(minimum_remaining_bank)}. "
        "Sale values use current prices because exact selling prices are unavailable. "
        f"Compares the full XV each week with bench forecasts counted at {app_data.bench_haircut:.0%}, including captaincy. "
        "Transfer hits are not deducted."
    )
    _render_recommended_lineup(app_data, recommendation)


def _render_recommended_lineup(app_data: AppData, transfer) -> None:
    try:
        squad_ids = set(app_data.snapshot.current_manager_team_picks.player_ids)
        squad_ids.difference_update(transfer.outgoing_player_ids)
        squad_ids.update(transfer.incoming_player_ids)
        lineup = recommend_lineup(
            app_data.snapshot,
            app_data.predictions,
            squad_ids,
            playing_chance_haircut=app_data.playing_chance_haircut,
        )
    except ValueError as error:
        st.info(f"No lineup recommendation available: {error}")
        return

    st.subheader(f"Recommended team — GW{lineup.gameweek}")
    outgoing = transfer.outgoing_player_ids
    render_lineup(app_data, lineup, outgoing)
