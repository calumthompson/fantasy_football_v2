import pandas as pd
import streamlit as st

from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    _get_next_gameweek,
)
from app.services.app_data import AppData
from optimiser import optimal_starting_xi


def build_chip_forecasts(app_data: AppData) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Forecast the current picks and optimise a separate XI for each future GW."""
    snapshot = app_data.snapshot
    first = _get_next_gameweek(snapshot)
    available = {
        f.gameweek_number
        for p in snapshot.players
        for f in p.upcoming_fixtures
        if f.gameweek_number is not None
        and (first is None or f.gameweek_number >= first)
    }
    if not available:
        return pd.DataFrame(), pd.DataFrame()
    gameweeks = list(
        range(first if first is not None else min(available), max(available) + 1)
    )
    lookup = {
        (p.player_id, p.fixture_id): p.predicted_points
        for p in app_data.predictions.results
    }
    forecasts = {
        p.player_id: _forecast_points_by_gameweek(
            p, gameweeks, lookup, app_data.playing_chance_haircut
        )
        for p in snapshot.players
    }
    picks = snapshot.current_manager_team_picks
    squad_ids = picks.player_ids
    index = pd.Index([f"GW{gw}" for gw in gameweeks], name="Gameweek")
    players = pd.DataFrame(
        {
            f"{snapshot.get_player_by_id(pid).web_name} ({pid})": [
                forecasts[pid][gw]
                * (app_data.bench_haircut if pid in picks.substitute_player_ids else 1)
                for gw in gameweeks
            ]
            for pid in squad_ids
        },
        index=index,
    )
    totals = pd.DataFrame(
        {
            "Current bench": [
                app_data.bench_haircut
                * sum(forecasts[pid][gw] for pid in picks.substitute_player_ids)
                for gw in gameweeks
            ],
            "Current starting XI": [
                sum(forecasts[pid][gw] for pid in picks.starting_player_ids)
                for gw in gameweeks
            ],
        },
        index=index,
    )
    optimal_points = []
    for gw in gameweeks:
        forecast = {pid: points[gw] for pid, points in forecasts.items()}
        xi = optimal_starting_xi(
            snapshot, forecast, gameweek=gw, bench_haircut=app_data.bench_haircut
        )
        optimal_points.append(
            sum(forecast[pid] for pid in xi.starting_player_ids)
            + app_data.bench_haircut
            * sum(forecast[pid] for pid in xi.substitute_player_ids)
        )
    totals["Optimal weighted squad"] = optimal_points
    totals["Current weighted squad"] = (
        totals["Current starting XI"] + totals["Current bench"]
    )
    return players, totals


def _player_fixture_details(app_data: AppData, gameweeks: pd.Index) -> pd.DataFrame:
    """Keep double-gameweek fixture details in the same order in each tooltip."""
    rows = []
    for pid in app_data.snapshot.current_manager_team_picks.player_ids:
        player = app_data.snapshot.get_player_by_id(pid)
        for gameweek in gameweeks:
            fixtures = [
                f
                for f in player.upcoming_fixtures
                if f"GW{f.gameweek_number}" == gameweek
            ]
            rows.append(
                {
                    "Gameweek": gameweek,
                    "Player": f"{player.web_name} ({pid})",
                    "Opponent": ", ".join(f.opponent_team_name for f in fixtures)
                    or "Blank",
                    "Game difficulty": ", ".join(
                        str(f.player_game_difficulty) for f in fixtures
                    )
                    or "—",
                    "Home/away": ", ".join(
                        "Home" if f.is_home else "Away" for f in fixtures
                    )
                    or "—",
                }
            )
    return pd.DataFrame(rows)


def _render_chart(
    frame: pd.DataFrame, series: str, fixture_details: pd.DataFrame | None = None
) -> None:
    data = frame.reset_index().melt(
        id_vars="Gameweek", var_name=series, value_name="Expected points"
    )
    extra_tooltips = []
    if fixture_details is not None:
        data = data.merge(
            fixture_details, on=["Gameweek", series], validate="one_to_one"
        )
        extra_tooltips = [
            {"field": field, "type": "nominal"}
            for field in ("Opponent", "Game difficulty", "Home/away")
        ]
    st.vega_lite_chart(
        data,
        {
            "mark": {"type": "line", "point": True},
            "encoding": {
                "x": {"field": "Gameweek", "type": "ordinal", "sort": None},
                "y": {
                    "field": "Expected points",
                    "type": "quantitative",
                    "scale": {"zero": False},
                },
                "color": {"field": series, "type": "nominal"},
                "tooltip": [
                    {"field": "Gameweek", "type": "ordinal"},
                    {"field": series, "type": "nominal"},
                    {
                        "field": "Expected points",
                        "type": "quantitative",
                        "format": ".2f",
                    },
                    *extra_tooltips,
                ],
            },
        },
        width="stretch",
    )


def render_chips(app_data: AppData) -> None:
    st.subheader("Chips")
    st.caption(
        "Forecasts use your current starting XI and bench, held fixed across forthcoming "
        "gameweeks with fixtures available in the data. Availability adjustments apply. Bench forecasts use the sidebar multiplier. "
        "Double gameweeks are summed; blanks and missing predictions count as zero. "
        "Points are shown before captain multipliers and transfer hits."
    )
    try:
        with st.spinner("Forecasting chip opportunities..."):
            players, totals = build_chip_forecasts(app_data)
    except ValueError as error:
        st.info(f"Chip forecasts unavailable: {error}")
        return
    if players.empty:
        st.info("No forthcoming gameweeks are available.")
        return
    st.subheader("Triple captain")
    st.caption(
        "Compare each current squad player's forecast to find high-scoring captain opportunities."
    )
    _render_chart(players, "Player", _player_fixture_details(app_data, players.index))
    st.subheader("Bench boost")
    st.caption(
        "Expected points from your current four bench players, without changing your lineup."
    )
    _render_chart(totals[["Current bench"]], "Team")
    st.subheader("Free hit / Wildcard")
    st.caption(
        "Compare your fixed current squad with a squad optimised separately for each gameweek. "
        "The optimal squad maximises starter points plus weighted bench points within a legal 15-player £100m squad "
        "and the three-player club limit. This shows a weekly Free Hit benchmark; "
        "a Wildcard keeps one squad across subsequent gameweeks."
    )
    _render_chart(totals[["Current weighted squad", "Optimal weighted squad"]], "Team")
