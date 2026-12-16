import pandas as pd
import streamlit as st

from app.components.my_team.team_table import (
    _forecast_points_by_gameweek,
    _get_forecast_gameweeks,
    _get_next_gameweek,
)
from app.services.app_data import AppData
from optimiser import forecast_xi_points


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


def render_squad_forecast(app_data: AppData, chart_squads: dict[str, set[int]]) -> None:
    st.markdown("**Expected points over the next 5 gameweeks**")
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
        "predictions count as zero."
    )
