import pandas as pd
import streamlit as st

from app.components.player_lookup.team_colours import player_team_colours
from app.services.app_data import AppData
from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    _get_next_gameweek,
)


def _player_fixture_details(
    app_data: AppData, gameweeks: pd.Index, player_ids=None
) -> pd.DataFrame:
    """Keep double-gameweek fixture details in the same order in each tooltip."""
    rows = []
    for pid in (
        app_data.snapshot.current_manager_team_picks.player_ids
        if player_ids is None
        else player_ids
    ):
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
    frame: pd.DataFrame,
    series: str,
    fixture_details: pd.DataFrame | None = None,
    colors: dict[str, str] | None = None,
    historical: pd.DataFrame | None = None,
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
    color = {"field": series, "type": "nominal"}
    if colors:
        color["scale"] = {"domain": list(colors), "range": list(colors.values())}
    spec = {
        "mark": {"type": "line", "point": True},
        "encoding": {
            "x": {"field": "Gameweek", "type": "ordinal", "sort": None},
            "y": {
                "field": "Expected points",
                "type": "quantitative",
                "scale": {"zero": False},
            },
            "color": color,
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
    }
    if historical is not None and not historical.empty:
        actuals = historical.reset_index().melt(
            id_vars="Gameweek", var_name=series, value_name="Expected points"
        )
        actuals["Measure"] = "Actual (3-GW average)"
        data["Measure"] = "Forecast"
        data = pd.concat([actuals, data], ignore_index=True)
        encoding = spec["encoding"]
        encoding["x"]["sort"] = list(historical.index) + list(frame.index)
        encoding["y"]["title"] = "Points"
        encoding["strokeDash"] = {
            "field": "Measure",
            "type": "nominal",
            "scale": {
                "domain": ["Actual (3-GW average)", "Forecast"],
                "range": [[6, 4], [1, 0]],
            },
        }
        encoding["detail"] = {"field": series, "type": "nominal"}
        encoding["tooltip"].insert(2, {"field": "Measure", "type": "nominal"})
        encoding["tooltip"][3]["title"] = "Points"
    st.vega_lite_chart(data, spec, width="stretch")


def build_player_points(
    app_data: AppData, player_ids
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build individual forecasts and trailing three-gameweek actual averages."""
    first = _get_next_gameweek(app_data.snapshot)
    if first is None:
        return pd.DataFrame(), pd.DataFrame()
    future = [
        gw.number
        for gw in sorted(app_data.snapshot.gameweeks, key=lambda gw: gw.number)
        if gw.number >= first
    ][:8]
    past = list(range(max(1, first - 3), first))
    predictions = {
        (p.player_id, p.fixture_id): p.predicted_points
        for p in app_data.predictions.results
    }
    forecasts, actuals = {}, {}
    for pid in player_ids:
        player = app_data.snapshot.get_player_by_id(pid)
        label = f"{player.web_name} ({pid})"
        points = _forecast_points_by_gameweek(
            player, future, predictions, app_data.playing_chance_haircut
        )
        forecasts[label] = [points[gw] for gw in future]
        history_weeks = list(range(max(1, first - 5), first))
        totals = dict.fromkeys(history_weeks, 0)
        for performance in player.this_season_performance:
            if performance.gameweek_number in totals:
                totals[performance.gameweek_number] += performance.total_points
        actuals[label] = [
            sum(totals[week] for week in range(max(1, gw - 2), gw + 1))
            / len(range(max(1, gw - 2), gw + 1))
            for gw in past
        ]
    return (
        pd.DataFrame(
            forecasts, index=pd.Index([f"GW{gw}" for gw in future], name="Gameweek")
        ),
        pd.DataFrame(
            actuals, index=pd.Index([f"GW{gw}" for gw in past], name="Gameweek")
        ),
    )


def top_player_ids(players, limit: int = 6) -> list[int]:
    """Rank by actual season FPL points, with deterministic ties."""
    return [
        player.player_id
        for player in sorted(
            players,
            key=lambda player: (
                -sum(
                    performance.total_points
                    for performance in player.this_season_performance
                ),
                player.web_name,
                player.player_id,
            ),
        )[:limit]
    ]


def render_player_comparison(app_data: AppData) -> None:
    st.subheader("Player points chart — last 3 and next 8 gameweeks")
    players = {p.player_id: p for p in app_data.snapshot.players}
    selected = st.multiselect(
        "Compare players",
        options=sorted(
            players, key=lambda pid: (players[pid].web_name, players[pid].team_name)
        ),
        format_func=lambda pid: f"{players[pid].web_name} — {players[pid].team_name} ({players[pid].position})",
        default=top_player_ids(players.values()),
        placeholder="Select players to compare…",
        key="player_points_comparison",
    )
    if not selected:
        st.info(
            "Select one or more players to compare their actual and forecast points."
        )
        return
    forecasts, actuals = build_player_points(app_data, selected)
    if forecasts.empty:
        st.info("No upcoming gameweeks are available.")
        return
    st.caption(
        "Dashed lines show trailing three-gameweek average actual points; solid lines show forecasts, using each player's club colour. Players from the same club share a colour. "
        "Player availability adjustments apply to forecasts. No bench or captain multipliers. "
        "Double gameweeks are summed; blanks and missing forecasts count as zero. "
        "Averages use available gameweeks at the start of the season. Fewer weeks are shown near the start or end of the season."
    )
    _render_chart(
        forecasts,
        "Player",
        _player_fixture_details(app_data, forecasts.index, selected),
        historical=actuals,
        colors=player_team_colours(players[pid] for pid in selected),
    )
