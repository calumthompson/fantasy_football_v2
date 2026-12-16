import pandas as pd
import streamlit as st

from app.services.app_data import AppData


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
        actuals["Measure"] = "Actual"
        data["Measure"] = "Forecast"
        data = pd.concat([actuals, data], ignore_index=True)
        encoding = spec["encoding"]
        encoding["x"]["sort"] = list(historical.index) + list(frame.index)
        encoding["y"]["title"] = "Points"
        encoding["strokeDash"] = {
            "field": "Measure",
            "type": "nominal",
            "scale": {"domain": ["Actual", "Forecast"], "range": [[6, 4], [1, 0]]},
        }
        encoding["detail"] = {"field": series, "type": "nominal"}
        encoding["tooltip"].insert(2, {"field": "Measure", "type": "nominal"})
        encoding["tooltip"][3]["title"] = "Points"
    st.vega_lite_chart(data, spec, width="stretch")
