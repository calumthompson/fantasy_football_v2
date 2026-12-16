from dataclasses import replace

import pandas as pd
import streamlit as st

from app.components.my_team.player_points_chart import (
    _player_fixture_details,
    _render_chart,
    build_player_points,
)
from app.components.my_team.team_table import (
    _get_next_gameweek,
    _get_forecast_gameweeks,
    render_lineup,
)
from app.components.my_team.squad_forecast import render_squad_forecast
from app.services.app_data import AppData
from optimiser import (
    _forecast_player_points,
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
    weekly_gains = build_transfer_gains(app_data, current_ids, new_ids)
    uplift_weeks = list(weekly_gains)
    uplift_label = (
        f"GW{uplift_weeks[0]}"
        if len(uplift_weeks) == 1
        else f"GW{uplift_weeks[0]}–GW{uplift_weeks[-1]}"
    )
    next_week_gain = weekly_gains[next_week]
    columns = st.columns(2)
    columns[0].metric(
        f"Net weighted transfer uplift next week (GW{next_week})",
        f"{next_week_gain:+.2f} pts",
    )
    columns[1].metric(
        f"Average weekly weighted transfer uplift ({uplift_label})",
        f"{sum(weekly_gains.values()) / len(weekly_gains):+.2f} pts/week",
    )
    st.caption(
        f"Up to {number_of_transfers} transfers allowed. "
        f"Remaining bank: {_format_price(recommendation.remaining_bank)}. "
        f"Minimum required: {_format_price(minimum_remaining_bank)}. "
        "Sale values use current prices because exact selling prices are unavailable. "
        f"Uplift counts incoming players minus outgoing players, with bench forecasts counted at {app_data.bench_haircut:.0%}. "
        "Current and recommended lineup roles are held fixed. Retained players and captain bonuses are excluded. "
        "Average weekly uplift always evaluates the selected transfers over the next five gameweeks, "
        "or the remaining gameweeks at season end, regardless of the optimisation horizon. "
        "Transfer hits are not deducted."
    )
    _render_recommended_lineup(app_data, recommendation)


def build_transfer_gains(
    app_data: AppData, current_ids: set[int], new_ids: set[int]
) -> dict[int, float]:
    """Score only transferred players, holding displayed lineup roles fixed for five weeks."""
    gameweeks = _get_forecast_gameweeks(
        app_data.snapshot, _get_next_gameweek(app_data.snapshot)
    )
    outgoing = current_ids - new_ids
    incoming = new_ids - current_ids
    if not outgoing and not incoming:
        return dict.fromkeys(gameweeks, 0.0)
    current_bench = set(
        app_data.snapshot.current_manager_team_picks.substitute_player_ids
    )
    new_lineup = recommend_lineup(
        app_data.snapshot,
        app_data.predictions,
        new_ids,
        app_data.playing_chance_haircut,
    )
    new_bench = set(new_lineup.substitute_player_ids)
    gains = {}
    for gw in gameweeks:
        forecast = _forecast_player_points(
            app_data.snapshot,
            app_data.predictions,
            {gw},
            app_data.playing_chance_haircut,
        )

        def contribution(ids, bench):
            return sum(
                forecast[pid] * (app_data.bench_haircut if pid in bench else 1.0)
                for pid in ids
            )

        gains[gw] = contribution(incoming, new_bench) - contribution(
            outgoing, current_bench
        )
    return gains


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

    _render_player_points_chart(app_data, transfer)
    render_squad_forecast(
        app_data,
        {
            "Current team": set(
                app_data.snapshot.current_manager_team_picks.player_ids
            ),
            "Recommended team": squad_ids,
        },
    )
    st.subheader(f"Recommended team — GW{lineup.gameweek}")
    outgoing = transfer.outgoing_player_ids
    render_lineup(app_data, lineup, outgoing)


def build_transfer_forecasts(
    app_data: AppData, transfer
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Compare individual transferred players over eight calendar weeks."""
    ids = tuple(transfer.outgoing_player_ids) + tuple(transfer.incoming_player_ids)
    forecasts, _ = build_player_points(app_data, ids)
    colors = {
        f"{app_data.snapshot.get_player_by_id(pid).web_name} ({pid})": color
        for player_ids, color in (
            (transfer.outgoing_player_ids, "#E53935"),
            (transfer.incoming_player_ids, "#174A8B"),
        )
        for pid in player_ids
    }
    return forecasts, colors


def build_transfer_actuals(app_data: AppData, transfer) -> pd.DataFrame:
    ids = tuple(transfer.outgoing_player_ids) + tuple(transfer.incoming_player_ids)
    _, actuals = build_player_points(app_data, ids)
    return actuals


def _render_player_points_chart(app_data: AppData, transfer) -> None:
    frame, colors = build_transfer_forecasts(app_data, transfer)
    if frame.empty:
        return
    st.subheader("Player points chart — last 3 and next 8 gameweeks")
    st.caption(
        "Outgoing players are red; incoming players are blue. Dashed lines show trailing three-gameweek average actual points for the last three gameweeks, without adjustments. Solid lines show forecasts with player availability adjustments. "
        "Double gameweeks are summed; blanks and missing forecasts count as zero. "
        "No captain multipliers. Fewer weeks are shown at the end of the season."
    )
    ids = tuple(transfer.outgoing_player_ids) + tuple(transfer.incoming_player_ids)
    _render_chart(
        frame,
        "Player",
        _player_fixture_details(app_data, frame.index, ids),
        colors=colors,
        historical=build_transfer_actuals(app_data, transfer),
    )
