from dataclasses import dataclass

import pulp

from domain.lineup import LineUp
from domain.player import Player
from domain.snapshot import FPLSnapshot
from prediction.availability import adjust_for_availability
from prediction.models.base_model import ModelResult
from settings import DEFAULT_BENCH_HAIRCUT, DEFAULT_PLAYING_CHANCE_HAIRCUT

SQUAD_POSITION_COUNTS = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
STARTING_POSITION_LIMITS = {"GKP": (1, 1), "DEF": (3, 5), "MID": (2, 5), "FWD": (1, 3)}
SQUAD_BUDGET = 1000  # Prices are stored in tenths of a million pounds.
MAX_PLAYERS_PER_CLUB = 3


def _build_squad_problem(
    name: str, candidates: list[Player], budget: int
) -> tuple[pulp.LpProblem, dict[int, pulp.LpVariable]]:
    """Create the shared legal 15-player squad model; callers set the objective."""
    problem = pulp.LpProblem(name, pulp.LpMaximize)
    selected = {
        p.player_id: pulp.LpVariable(f"squad_{p.player_id}", cat="Binary")
        for p in candidates
    }
    problem += pulp.lpSum(selected[p.player_id] * p.value for p in candidates) <= budget
    for position, count in SQUAD_POSITION_COUNTS.items():
        problem += (
            pulp.lpSum(
                selected[p.player_id] for p in candidates if p.position == position
            )
            == count
        )
    for club in {p.team_season_id for p in candidates}:
        problem += (
            pulp.lpSum(
                selected[p.player_id] for p in candidates if p.team_season_id == club
            )
            <= MAX_PLAYERS_PER_CLUB
        )
    return problem, selected


def _add_starting_constraints(
    problem: pulp.LpProblem,
    positions: dict[int, str],
    starters: dict[int, pulp.LpVariable],
) -> None:
    """Require eleven starters in a legal formation."""
    problem += pulp.lpSum(starters.values()) == 11
    for position, (minimum, maximum) in STARTING_POSITION_LIMITS.items():
        count = pulp.lpSum(
            starters[pid] for pid in starters if positions[pid] == position
        )
        problem += count >= minimum
        problem += count <= maximum


def _solve(problem: pulp.LpProblem, description: str) -> None:
    status = problem.solve(pulp.HiGHS(msg=False))
    if pulp.LpStatus[status] != "Optimal":
        raise ValueError(f"No valid {description} found: {pulp.LpStatus[status]}")


def _get_upcoming_gameweeks(snapshot: FPLSnapshot) -> list[int]:
    next_gameweek = next(
        (gameweek.number for gameweek in snapshot.gameweeks if gameweek.is_next),
        None,
    )
    return sorted(
        {
            fixture.gameweek_number
            for player in snapshot.players
            for fixture in player.upcoming_fixtures
            if fixture.gameweek_number is not None
            and (next_gameweek is None or fixture.gameweek_number >= next_gameweek)
        }
    )


def _forecast_player_points(
    snapshot: FPLSnapshot,
    predictions: ModelResult,
    gameweeks: set[int],
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT,
) -> dict[int, float]:
    prediction_lookup = {
        (prediction.player_id, prediction.fixture_id): prediction.predicted_points
        for prediction in predictions.results
    }
    return {
        player.player_id: adjust_for_availability(
            sum(
                prediction_lookup.get((player.player_id, fixture.fixture_id), 0.0)
                for fixture in player.upcoming_fixtures
                if fixture.gameweek_number in gameweeks
            ),
            player.status,
            player.chance_of_playing_next_round,
            playing_chance_haircut,
        )
        for player in snapshot.players
    }


def _add_weekly_xi_score(
    problem,
    players,
    selected,
    forecast,
    prefix,
    bench_haircut=0.0,
    include_captain=True,
):
    """Score the XI, discounted bench, and one extra captain forecast."""
    _validate_bench_haircut(bench_haircut)
    starters = {
        p.player_id: pulp.LpVariable(f"{prefix}_start_{p.player_id}", cat="Binary")
        for p in players
    }
    captains = {
        pid: pulp.LpVariable(f"{prefix}_captain_{pid}", cat="Binary")
        for pid in starters
    }
    _add_starting_constraints(
        problem, {p.player_id: p.position for p in players}, starters
    )
    problem += pulp.lpSum(captains.values()) == 1
    for pid, starter in starters.items():
        problem += starter <= selected[pid]
        problem += captains[pid] <= starter
    return pulp.lpSum(
        (
            starters[pid]
            + captains[pid] * include_captain
            + (selected[pid] - starters[pid]) * bench_haircut
        )
        * forecast[pid]
        for pid in starters
    )


def _validate_bench_haircut(bench_haircut):
    if not 0 <= bench_haircut <= 1:
        raise ValueError("bench_haircut must be between 0 and 1")


def forecast_xi_points(
    snapshot, squad_ids, forecast, bench_haircut=0.0, include_captain=True
):
    """Return the best weekly XI plus weighted bench forecast, including captaincy."""
    problem = pulp.LpProblem("current_xi", pulp.LpMaximize)
    players = [p for p in snapshot.players if p.player_id in squad_ids]
    score = _add_weekly_xi_score(
        problem,
        players,
        dict.fromkeys(squad_ids, 1),
        forecast,
        "baseline",
        bench_haircut,
        include_captain=include_captain,
    )
    problem += score
    _solve(problem, "lineup")
    return float(pulp.value(score) or 0.0)


@dataclass(frozen=True)
class TransferPlan:
    """A jointly optimised set of transfers, using at most the requested limit."""

    outgoing_player_ids: tuple[int, ...]
    incoming_player_ids: tuple[int, ...]
    predicted_points_gain: float
    remaining_bank: int
    gameweeks: tuple[int, ...]


def recommend_transfers(
    snapshot: FPLSnapshot,
    predictions: ModelResult,
    number_of_transfers: int = 1,
    number_of_gameweeks: int = 5,
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT,
    forced_outgoing_ids: set[int] | None = None,
    forced_incoming_ids: set[int] | None = None,
    minimum_remaining_bank: int = 0,
    bench_haircut: float = DEFAULT_BENCH_HAIRCUT,
) -> TransferPlan:
    """Maximise weekly XI plus discounted bench forecasts within a shared budget and transfer limit.

    Forced players must leave or join the squad within the transfer limit.
    Sale values use current prices. Weighted squad gains include captaincy but not transfer hits.
    Minimum remaining bank is expressed in tenths of a million pounds.
    Among equally scoring squads, prefer the one requiring fewer transfers.
    """
    _validate_bench_haircut(bench_haircut)
    if type(minimum_remaining_bank) is not int or minimum_remaining_bank < 0:
        raise ValueError("minimum_remaining_bank must be a non-negative integer")
    if not 0 <= number_of_transfers <= 15:
        raise ValueError("number_of_transfers must be between 0 and 15")
    if number_of_gameweeks < 1:
        raise ValueError("number_of_gameweeks must be at least 1")
    gameweeks = tuple(_get_upcoming_gameweeks(snapshot)[:number_of_gameweeks])
    if not gameweeks:
        raise ValueError("No upcoming gameweeks are available")
    picked_ids = set(snapshot.current_manager_team_picks.player_ids)
    if len(picked_ids) != 15:
        raise ValueError("A valid squad must contain exactly 15 players")
    forced_outgoing_ids = set(forced_outgoing_ids or ())
    forced_incoming_ids = set(forced_incoming_ids or ())
    candidate_ids = {player.player_id for player in snapshot.players}
    if not forced_outgoing_ids <= picked_ids:
        raise ValueError("Forced outgoing players must belong to your current squad")
    if not forced_incoming_ids <= candidate_ids - picked_ids:
        raise ValueError(
            "Forced incoming players must be available players outside your squad"
        )
    if max(len(forced_outgoing_ids), len(forced_incoming_ids)) > number_of_transfers:
        raise ValueError(
            "Forced selections exceed the maximum transfers; increase the sidebar limit"
        )
    squad_value = sum(snapshot.get_player_by_id(pid).value for pid in picked_ids)
    weekly_forecasts = {
        gw: _forecast_player_points(snapshot, predictions, {gw}, playing_chance_haircut)
        for gw in gameweeks
    }
    baseline = sum(
        forecast_xi_points(snapshot, picked_ids, forecast, bench_haircut)
        for forecast in weekly_forecasts.values()
    )
    problem, selected = _build_squad_problem(
        "recommended_transfers",
        snapshot.players,
        squad_value + snapshot.manager.bank - minimum_remaining_bank,
    )
    for pid in forced_outgoing_ids:
        problem += selected[pid] == 0
    for pid in forced_incoming_ids:
        problem += selected[pid] == 1
    score = pulp.lpSum(
        _add_weekly_xi_score(
            problem, snapshot.players, selected, forecast, f"gw_{gw}", bench_haircut
        )
        for gw, forecast in weekly_forecasts.items()
    )
    transfers = pulp.lpSum(selected[pid] for pid in selected if pid not in picked_ids)
    problem += score
    problem += transfers <= number_of_transfers
    _solve(problem, "transfers")
    best_score = pulp.value(score)
    problem += score >= best_score - 1e-7
    problem.setObjective(-transfers)
    _solve(problem, "transfers")
    final_ids = {pid for pid, variable in selected.items() if variable.value() > 0.5}
    return TransferPlan(
        outgoing_player_ids=tuple(sorted(picked_ids - final_ids)),
        incoming_player_ids=tuple(sorted(final_ids - picked_ids)),
        predicted_points_gain=float(best_score) - baseline,
        remaining_bank=snapshot.manager.bank
        + squad_value
        - sum(snapshot.get_player_by_id(pid).value for pid in final_ids),
        gameweeks=gameweeks,
    )


def recommend_lineup(
    snapshot: FPLSnapshot,
    predictions: ModelResult,
    squad_ids: set[int],
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT,
) -> LineUp:
    """Optimise next-gameweek starters and captaincy for any 15-player squad."""
    upcoming_gameweeks = _get_upcoming_gameweeks(snapshot)
    if not upcoming_gameweeks:
        raise ValueError("No upcoming gameweeks are available")
    gameweek = upcoming_gameweeks[0]
    forecast = _forecast_player_points(
        snapshot, predictions, {gameweek}, playing_chance_haircut
    )

    squad = [snapshot.get_player_by_id(player_id) for player_id in squad_ids]
    if len(squad) != 15:
        raise ValueError("A valid squad must contain exactly 15 players")

    problem = pulp.LpProblem("recommended_lineup", pulp.LpMaximize)
    selected = {
        player.player_id: pulp.LpVariable(f"start_{player.player_id}", cat="Binary")
        for player in squad
    }
    problem += pulp.lpSum(
        selected[player.player_id] * forecast[player.player_id] for player in squad
    )
    _add_starting_constraints(
        problem, {p.player_id: p.position for p in squad}, selected
    )
    _solve(problem, "lineup")

    starting_ids = {
        player.player_id for player in squad if selected[player.player_id].value() > 0.5
    }
    return _build_lineup(snapshot, squad_ids, starting_ids, forecast, gameweek)


def _build_lineup(
    snapshot: FPLSnapshot,
    squad_ids: set[int],
    starting_ids: set[int],
    forecast: dict[int, float],
    gameweek: int | None,
) -> LineUp:
    """Assign captaincy and bench order consistently for every optimised lineup."""
    squad = [snapshot.get_player_by_id(pid) for pid in squad_ids]
    starters = sorted(
        (player for player in squad if player.player_id in starting_ids),
        key=lambda player: (-forecast[player.player_id], player.web_name),
    )
    substitute_goalkeepers = sorted(
        (
            player
            for player in squad
            if player.player_id not in starting_ids and player.position == "GKP"
        ),
        key=lambda player: (-forecast[player.player_id], player.web_name),
    )
    substitute_outfielders = sorted(
        (
            player
            for player in squad
            if player.player_id not in starting_ids and player.position != "GKP"
        ),
        key=lambda player: (-forecast[player.player_id], player.web_name),
    )

    return LineUp(
        gameweek=gameweek,
        starting_player_ids=tuple(player.player_id for player in starters),
        substitute_player_ids=tuple(
            player.player_id
            for player in substitute_goalkeepers + substitute_outfielders
        ),
        captain_player_id=starters[0].player_id,
        vice_captain_player_id=starters[1].player_id,
        predicted_points=forecast,
    )


def create_optimal_team(
    snapshot: FPLSnapshot,
    forecast: dict[int, float],
    excluded_player_ids: set[int] | None = None,
    bench_haircut: float = DEFAULT_BENCH_HAIRCUT,
) -> tuple[int, ...]:
    """Return IDs for the highest-scoring legal 15-player squad within £100m."""
    excluded = excluded_player_ids or set()
    players = [p for p in snapshot.players if p.player_id not in excluded]
    problem, selected = _build_squad_problem("the_draft", players, SQUAD_BUDGET)
    problem += _add_weekly_xi_score(
        problem,
        players,
        selected,
        forecast,
        "squad",
        bench_haircut,
        include_captain=False,
    )
    _solve(problem, "team")
    return tuple(
        sorted(pid for pid, variable in selected.items() if variable.value() > 0.5)
    )


def optimal_starting_xi(
    snapshot: FPLSnapshot,
    forecast: dict[int, float],
    budget: int = SQUAD_BUDGET,
    gameweek: int | None = None,
    bench_haircut: float = DEFAULT_BENCH_HAIRCUT,
) -> LineUp:
    """Maximise XI points with a legal, affordable 15-player supporting squad."""
    candidates = snapshot.players
    problem, squad = _build_squad_problem("optimal_starting_xi", candidates, budget)
    starters = {
        p.player_id: pulp.LpVariable(f"start_{p.player_id}", cat="Binary")
        for p in snapshot.players
    }
    _validate_bench_haircut(bench_haircut)
    problem += pulp.lpSum(
        (starters[pid] + (squad[pid] - starters[pid]) * bench_haircut) * forecast[pid]
        for pid in starters
    )
    for pid, selected in squad.items():
        problem += starters[pid] <= selected
    _add_starting_constraints(
        problem, {p.player_id: p.position for p in candidates}, starters
    )
    _solve(problem, "optimal XI")
    return _build_lineup(
        snapshot,
        {pid for pid, variable in squad.items() if variable.value() > 0.5},
        {pid for pid, variable in starters.items() if variable.value() > 0.5},
        forecast,
        gameweek,
    )
