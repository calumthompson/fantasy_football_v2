import pandas as pd
import streamlit as st

from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    _get_forecast_gameweeks,
    _get_next_gameweek,
    render_lineup,
)
from app.components.my_team.transfer_recommendation import recommendation_app_data
from app.services.app_data import AppData
from optimiser import forecast_xi_points, recommend_lineup, recommend_transfers


def build_squad_forecast(
    app_data: AppData, squads: dict[str, set[int]]
) -> pd.DataFrame:
    """Compare fixed squads over five calendar gameweeks, including blanks."""
    snapshot = app_data.snapshot
    gameweeks = _get_forecast_gameweeks(snapshot, _get_next_gameweek(snapshot))
    predictions = {
        (p.player_id, p.fixture_id): p.predicted_points
        for p in app_data.predictions.results
    }
    forecasts = {
        player.player_id: _forecast_points_by_gameweek(
            player, gameweeks, predictions, app_data.playing_chance_haircut
        )
        for player in snapshot.players
    }
    return pd.DataFrame(
        {
            name: [
                forecast_xi_points(
                    snapshot,
                    ids,
                    {pid: points[gw] for pid, points in forecasts.items()},
                    app_data.bench_haircut,
                    include_captain=False,
                )
                for gw in gameweeks
            ]
            for name, ids in squads.items()
        },
        index=pd.Index([f"GW{gw}" for gw in gameweeks], name="Gameweek"),
    )


def render_transfer_sandbox(
    app_data: AppData,
    number_of_gameweeks: int = 5,
    number_of_transfers: int = 1,
    minimum_remaining_bank: int = 0,
) -> None:
    st.subheader("Transfer sandbox")
    if app_data.snapshot.recommendation_team_picks is None:
        st.info("No team from a gameweek without an active Free Hit is available.")
        return
    app_data = recommendation_app_data(app_data)
    snapshot = app_data.snapshot
    picks = snapshot.current_manager_team_picks
    current_ids = set(picks.player_ids)
    players = {p.player_id: p for p in snapshot.players}

    def player_label(pid):
        p = players[pid]
        return f"{p.web_name} · {p.position} · {p.team_name} · £{p.value / 10:.1f}m"

    st.caption(
        f"Based on your GW{snapshot.recommendation_gameweek} team (no Free Hit active). "
        f"Up to {number_of_transfers} total transfers, optimised over the next "
        f"{number_of_gameweeks} gameweek(s), using the sidebar settings. "
        "Select either or both sides; the optimiser completes the remaining moves."
    )
    columns = st.columns(2)
    # Scope widget state to the manager and squad so stale selections cannot leak
    # across manager changes or refreshed picks.
    scope = f"{snapshot.manager.manager_id}_{'_'.join(map(str, sorted(current_ids)))}"
    forced_out = columns[0].multiselect(
        "Players who must transfer out",
        options=sorted(current_ids, key=player_label),
        format_func=player_label,
        key=f"sandbox_out_{scope}",
    )
    forced_in = columns[1].multiselect(
        "Players who must transfer in",
        options=sorted(players.keys() - current_ids, key=player_label),
        format_func=player_label,
        key=f"sandbox_in_{scope}",
    )
    settings = {
        "number_of_transfers": number_of_transfers,
        "minimum_remaining_bank": minimum_remaining_bank,
        "number_of_gameweeks": number_of_gameweeks,
        "playing_chance_haircut": app_data.playing_chance_haircut,
        "bench_haircut": app_data.bench_haircut,
    }
    try:
        sandbox = recommend_transfers(
            snapshot,
            app_data.predictions,
            forced_outgoing_ids=set(forced_out),
            forced_incoming_ids=set(forced_in),
            **settings,
        )
        recommended = recommend_transfers(snapshot, app_data.predictions, **settings)
    except ValueError as error:
        st.warning(
            f"Cannot complete these transfers: {error}. "
            "Try changing your selections, increasing Maximum transfers, or lowering the minimum remaining bank in the sidebar. "
            "The completed squad must fit the budget, position quotas and three-player club limit."
        )
        return

    sandbox_ids = (current_ids - set(sandbox.outgoing_player_ids)) | set(
        sandbox.incoming_player_ids
    )
    recommended_ids = (current_ids - set(recommended.outgoing_player_ids)) | set(
        recommended.incoming_player_ids
    )
    st.markdown("**Completed sandbox transfers**")
    if not sandbox.incoming_player_ids:
        st.info("No transfers needed; keep your current squad.")
    else:
        columns = st.columns(2)
        for column, label, ids, forced in (
            (columns[0], "Transfer out", sandbox.outgoing_player_ids, forced_out),
            (columns[1], "Transfer in", sandbox.incoming_player_ids, forced_in),
        ):
            column.markdown(f"**{label}**")
            for pid in ids:
                source = "Required" if pid in forced else "Optimiser"
                column.write(f"{player_label(pid)} — {source}")
    st.caption(
        f"{len(sandbox.incoming_player_ids)} of {number_of_transfers} transfers used · "
        f"Remaining bank £{sandbox.remaining_bank / 10:.1f}m · "
        f"Weighted squad forecast gain including captaincy over selected horizon {sandbox.predicted_points_gain:+.2f} pts. "
        "Sale values use current prices. Transfer hits are not deducted."
    )
    st.markdown("**Expected points over the next 5 gameweeks**")
    chart_squads = {
        "Current team": current_ids,
        "Recommended team": recommended_ids,
    }
    if forced_out or forced_in:
        chart_squads["Forced-transfer team"] = sandbox_ids
    forecast = build_squad_forecast(app_data, chart_squads)
    if not forecast.empty:
        minimum = float(forecast.min().min())
        maximum = float(forecast.max().max())
        padding = max((maximum - minimum) * 0.1, 1.0)
        chart_data = forecast.reset_index().melt(
            id_vars="Gameweek", var_name="Team", value_name="Expected points"
        )
        st.vega_lite_chart(
            chart_data,
            {
                "mark": {"type": "line", "point": True},
                "encoding": {
                    "x": {"field": "Gameweek", "type": "ordinal", "sort": None},
                    "y": {
                        "field": "Expected points",
                        "type": "quantitative",
                        "title": "Expected squad points",
                        "scale": {
                            "zero": False,
                            "domain": [minimum - padding, maximum + padding],
                        },
                    },
                    "color": {
                        "field": "Team",
                        "type": "nominal",
                        "scale": {
                            "domain": list(chart_squads),
                            "range": ["#87CEFA", "#174A8B", "#E53935"][
                                : len(chart_squads)
                            ],
                        },
                    },
                    "tooltip": [
                        {"field": "Gameweek", "type": "ordinal"},
                        {"field": "Team", "type": "nominal"},
                        {
                            "field": "Expected points",
                            "type": "quantitative",
                            "format": ".2f",
                        },
                    ],
                },
            },
            use_container_width=True,
        )
    st.caption(
        "Each line scores the best weekly XI plus the weighted bench, without captain multipliers or transfer hits, "
        f"with bench forecasts counted at {app_data.bench_haircut:.0%}, and holds that squad fixed across the next five remaining gameweeks. "
        "Availability adjustments apply; double gameweeks are summed, blanks and missing "
        "predictions count as zero. Recommended team uses the same transfer limit and "
        "forecast horizon without forced selections."
    )
    try:
        lineup = recommend_lineup(
            snapshot, app_data.predictions, sandbox_ids, app_data.playing_chance_haircut
        )
    except ValueError as error:
        st.info(f"No lineup recommendation available: {error}")
        return
    st.subheader(f"Sandbox team — GW{lineup.gameweek}")
    render_lineup(app_data, lineup, sandbox.outgoing_player_ids)
