from dataclasses import replace

import streamlit as st

from app.components.my_team.team_table import render_lineup
from app.services.app_data import AppData
from optimiser import recommend_lineup_after_transfer, recommend_transfer


def _format_price(value: int) -> str:
    return f"£{value / 10:.1f}m"


def render_transfer_recommendation(
    app_data: AppData, number_of_gameweeks: int = 5
) -> None:
    """Show the best forecast transfer over the selected horizon."""
    st.subheader("Recommended transfer")

    snapshot = app_data.snapshot
    if snapshot.recommendation_team_picks is None:
        st.info("No team from a gameweek without an active Free Hit is available.")
        return

    st.caption(f"Based on your GW{snapshot.recommendation_gameweek} team (no Free Hit active).")
    app_data = replace(
        app_data,
        snapshot=snapshot.model_copy(update={
            "current_manager_team_picks": snapshot.recommendation_team_picks,
            "manager": snapshot.manager.model_copy(update={"bank": snapshot.recommendation_bank}),
        }),
    )

    try:
        recommendation = recommend_transfer(
            app_data.snapshot,
            app_data.predictions,
            number_of_gameweeks=number_of_gameweeks,
            playing_chance_haircut=app_data.playing_chance_haircut,
        )
    except ValueError as error:
        st.info(f"No transfer recommendation available: {error}")
        return

    gameweek_label = (
        f"GW{recommendation.gameweeks[0]}"
        if len(recommendation.gameweeks) == 1
        else f"GW{recommendation.gameweeks[0]}–GW{recommendation.gameweeks[-1]}"
    )
    apply_transfer = recommendation.predicted_points_gain > 0
    if not apply_transfer:
        st.info(
            f"Hold the transfer. No legal move improves the {gameweek_label} forecast. "
            f"The best available move is {recommendation.outgoing_player_name} → "
            f"{recommendation.incoming_player_name} "
            f"({recommendation.predicted_points_gain:+.2f} points)."
        )
    else:
        st.success(
            f"Transfer **{recommendation.outgoing_player_name}** out and "
            f"**{recommendation.incoming_player_name}** in."
        )
        columns = st.columns(4)
        columns[0].metric("Position", recommendation.position)
        columns[1].metric(
            f"Forecast gain ({gameweek_label})",
            f"{recommendation.predicted_points_gain:+.2f} pts",
        )
        columns[2].metric(
            f"Forecast ({gameweek_label})",
            f"{recommendation.incoming_predicted_points:.2f} pts",
            delta=f"{recommendation.predicted_points_gain:+.2f}",
        )
        columns[3].metric("Price", _format_price(recommendation.incoming_value))

        available_funds = recommendation.bank + recommendation.outgoing_value
        st.caption(
            f"Budget: {_format_price(recommendation.bank)} in the bank + "
            f"{_format_price(recommendation.outgoing_value)} estimated sale value = "
            f"{_format_price(available_funds)} available. Sale value uses current price "
            "because the public FPL endpoint does not provide the manager's exact "
            "selling price."
        )

    _render_recommended_lineup(
        app_data,
        recommendation if apply_transfer else None,
    )


def _render_recommended_lineup(app_data: AppData, transfer) -> None:
    try:
        lineup = recommend_lineup_after_transfer(
            app_data.snapshot,
            app_data.predictions,
            transfer,
            playing_chance_haircut=app_data.playing_chance_haircut,
        )
    except ValueError as error:
        st.info(f"No lineup recommendation available: {error}")
        return

    st.subheader(f"Recommended team — GW{lineup.gameweek}")
    outgoing = (transfer.outgoing_player_id,) if transfer is not None else ()
    render_lineup(app_data, lineup, outgoing)
