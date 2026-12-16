import pandas as pd
import streamlit as st

from app.services.app_data import AppData
from domain.lineup import LineUp
from prediction.availability import adjust_for_availability
from settings import DEFAULT_PLAYING_CHANCE_HAIRCUT


def _get_next_gameweek(snapshot) -> int | None:
    next_gameweek = next(
        (gameweek.number for gameweek in snapshot.gameweeks if gameweek.is_next),
        None,
    )
    if next_gameweek is not None:
        return next_gameweek

    upcoming_gameweeks = sorted(
        {
            fixture.gameweek_number
            for player in snapshot.players
            for fixture in player.upcoming_fixtures
            if fixture.gameweek_number is not None
        }
    )
    return upcoming_gameweeks[0] if upcoming_gameweeks else None


def _get_forecast_gameweeks(snapshot, next_gameweek: int | None) -> list[int]:
    return [
        gameweek.number
        for gameweek in sorted(snapshot.gameweeks, key=lambda gameweek: gameweek.number)
        if next_gameweek is not None and gameweek.number >= next_gameweek
    ][:5]


def _forecast_points_by_gameweek(
    player,
    forecast_gameweeks: list[int],
    predictions: dict[tuple[int, int], float],
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT,
) -> dict[int, float]:
    points = {gameweek: 0.0 for gameweek in forecast_gameweeks}
    for fixture in player.upcoming_fixtures:
        if fixture.gameweek_number in points:
            points[fixture.gameweek_number] += predictions.get(
                (player.player_id, fixture.fixture_id),
                0.0,
            )
    return {
        gameweek: adjust_for_availability(
            score,
            player.status,
            player.chance_of_playing_next_round,
            playing_chance_haircut,
        )
        for gameweek, score in points.items()
    }


def build_team_table(
    app_data, player_ids, captain_id, vice_captain_id, changes=None, bench_ids=()
):
    snapshot = app_data.snapshot
    next_gameweek = _get_next_gameweek(snapshot)
    gameweeks = _get_forecast_gameweeks(snapshot, next_gameweek)
    predictions = {
        (p.player_id, p.fixture_id): p.predicted_points
        for p in app_data.predictions.results
    }
    rows = []
    for player_id in player_ids:
        player = snapshot.get_player_by_id(player_id)
        points = _forecast_points_by_gameweek(
            player, gameweeks, predictions, app_data.playing_chance_haircut
        )
        if player_id in bench_ids:
            points = {
                gw: score * app_data.bench_haircut for gw, score in points.items()
            }
        fixtures = [
            f for f in player.upcoming_fixtures if f.gameweek_number == next_gameweek
        ]
        rows.append(
            {
                "Player": player.web_name,
                "Position": player.position,
                "Team": player.team_name,
                "Status": player.status,
                "Current cost": player.value / 10,
                "Next opp": ", ".join(f.opponent_team_name for f in fixtures)
                or "Blank",
                "Next difficulty": ", ".join(
                    str(f.player_game_difficulty) for f in fixtures
                )
                or "Blank",
                "Change": (changes or {}).get(player_id, ""),
                "Captaincy": (
                    "C"
                    if player_id == captain_id
                    else "VC" if player_id == vice_captain_id else ""
                ),
                "Next week forecast points": points.get(next_gameweek, 0.0),
                "Next 5 weeks avg forecast points": (
                    sum(points.values()) / len(gameweeks) if gameweeks else 0.0
                ),
            }
        )
    return pd.DataFrame(rows)


def render_team_table(
    app_data: AppData,
    starters,
    substitutes,
    captain_id,
    vice_captain_id,
    changes=None,
    outgoing=(),
    combine_lineup=False,
) -> None:
    position_order = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}
    starters = sorted(
        starters,
        key=lambda pid: position_order[
            app_data.snapshot.get_player_by_id(pid).position
        ],
    )
    roles = {player_id: "Starting XI" for player_id in starters}
    bench_number = 0
    for player_id in substitutes:
        if app_data.snapshot.get_player_by_id(player_id).position == "GKP":
            roles[player_id] = "Bench GK"
        else:
            bench_number += 1
            roles[player_id] = f"Bench {bench_number}"
    sections = (
        [("", starters + list(substitutes))]
        if combine_lineup
        else [("Starting XI", starters), ("Bench", substitutes)]
    )
    sections.append(("Transferred out", outgoing))
    for label, player_ids in sections:
        if not player_ids:
            continue
        if label:
            st.markdown(f"**{label}**")
        table = build_team_table(
            app_data,
            player_ids,
            captain_id,
            vice_captain_id,
            changes,
            bench_ids=substitutes,
        )
        if combine_lineup:
            table.insert(
                1, "Role", [roles.get(pid, "Transferred out") for pid in player_ids]
            )
        st.dataframe(
            table,
            hide_index=True,
            use_container_width=True,
            height=(len(table) + 1) * 35 + 3,
            column_config={
                "Current cost": st.column_config.NumberColumn(format="£%.1fm"),
                "Next week forecast points": st.column_config.NumberColumn(
                    format="%.2f pts"
                ),
                "Next 5 weeks avg forecast points": st.column_config.NumberColumn(
                    format="%.2f pts"
                ),
            },
        )
    st.caption(
        "Outfield bench players are listed in substitution order. Double-gameweek fixtures are summed; "
        "blank gameweeks and missing forecasts count as zero. The five-week average uses up to "
        f"five remaining gameweeks, without captain multipliers. Bench forecasts count at {app_data.bench_haircut:.0%} of their value."
    )


def render_lineup(app_data: AppData, lineup: LineUp, outgoing=()) -> None:
    picks = app_data.snapshot.current_manager_team_picks
    current_starters = set(picks.starting_player_ids)
    current_bench = set(picks.substitute_player_ids)
    changes = {}
    for player_id in lineup.starting_player_ids + lineup.substitute_player_ids:
        if player_id not in current_starters | current_bench:
            changes[player_id] = "Transfer in"
        elif player_id in lineup.starting_player_ids and player_id in current_bench:
            changes[player_id] = "From bench"
        elif (
            player_id in lineup.substitute_player_ids and player_id in current_starters
        ):
            changes[player_id] = "To bench"
    changes.update({player_id: "Transfer out" for player_id in outgoing})
    render_team_table(
        app_data,
        lineup.starting_player_ids,
        lineup.substitute_player_ids,
        lineup.captain_player_id,
        lineup.vice_captain_player_id,
        changes,
        outgoing,
        combine_lineup=True,
    )
    captain = app_data.snapshot.get_player_by_id(lineup.captain_player_id)
    vice = app_data.snapshot.get_player_by_id(lineup.vice_captain_player_id)
    st.caption(
        f"Captain: {captain.web_name} · Vice-captain: {vice.web_name}. "
        "Starting XI and captaincy are optimised for the next gameweek."
    )
