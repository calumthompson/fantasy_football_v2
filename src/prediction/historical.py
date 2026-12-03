"""Draft deadline-aware forecasts reconstructed from a same-season snapshot.

This is a retrospective estimate, not an archived prediction. Position and
fixture difficulty use the source snapshot's values. Actual final-whistle times
are unavailable: a finished fixture is admitted only when kickoff + three hours
is at or before the cutoff. No target-fixture performance enters model inputs.
"""

from datetime import UTC, datetime, timedelta

from domain.player import UpcomingFixture
from domain.snapshot import FPLSnapshot
from prediction.models.base_model import BaseCatBoostModel, ModelResult

COMPLETION_ALLOWANCE = timedelta(hours=3)


class HistoricalForecastUnavailable(ValueError):
    """The snapshot lacks the information needed for a historical forecast."""


def build_historical_snapshot(
    snapshot: FPLSnapshot, player_id: int, gameweek_number: int
) -> FPLSnapshot:
    """Reconstruct one player's inputs at a GW deadline, without mutating source."""
    gameweek = next(
        (g for g in snapshot.gameweeks if g.number == gameweek_number), None
    )
    if gameweek is None:
        raise HistoricalForecastUnavailable("Gameweek deadline unavailable")
    cutoff = gameweek.deadline
    if cutoff >= snapshot.retrieved_at:
        raise HistoricalForecastUnavailable(
            "The deadline had not passed when data was loaded"
        )
    player = snapshot.get_player_by_id(player_id)
    fixtures = {f.fixture_id: f for f in snapshot.fixtures}
    targets = [
        p
        for p in player.this_season_performance
        if p.gameweek_number == gameweek_number
    ]
    if not targets:
        raise HistoricalForecastUnavailable("No historical fixtures for this gameweek")
    completed_ids = {
        f.fixture_id
        for f in snapshot.fixtures
        if f.finished
        and f.kickoff_time is not None
        and f.kickoff_time + COMPLETION_ALLOWANCE <= cutoff
    }
    target_ids = {p.fixture_id for p in targets}
    # Explicitly exclude the whole target GW, including both legs of a double.
    history = sorted(
        (
            p
            for p in player.this_season_performance
            if p.fixture_id in completed_ids
            and p.fixture_id not in target_ids
            and p.kickoff_time + COMPLETION_ALLOWANCE <= cutoff
        ),
        key=lambda p: p.kickoff_time,
    )
    teams = {t.team_season_id: t for t in snapshot.teams}
    upcoming = []
    team_ids = set()
    for target in targets:
        fixture = fixtures.get(target.fixture_id)
        if fixture is None or fixture.kickoff_time is None:
            raise HistoricalForecastUnavailable(
                "Historical fixture metadata unavailable"
            )
        # A prediction does not require the target match to have finished.
        # Only the pre-deadline performance history must be completed.
        if fixture.kickoff_time < cutoff:
            raise HistoricalForecastUnavailable(
                "Fixture was played before its recorded GW deadline"
            )
        own_id = (
            fixture.home_team_season_id
            if target.was_home
            else fixture.away_team_season_id
        )
        opponent_id = (
            fixture.away_team_season_id
            if target.was_home
            else fixture.home_team_season_id
        )
        if own_id not in teams or opponent_id not in teams:
            raise HistoricalForecastUnavailable("Historical team metadata unavailable")
        team_ids.add(own_id)
        upcoming.append(
            UpcomingFixture(
                fixture_id=fixture.fixture_id,
                gameweek_number=gameweek_number,
                kickoff_time=fixture.kickoff_time,
                is_home=target.was_home,
                player_team_season_id=own_id,
                opponent_team_season_id=opponent_id,
                opponent_team_name=teams[opponent_id].name,
                player_game_difficulty=(
                    fixture.home_team_difficulty
                    if target.was_home
                    else fixture.away_team_difficulty
                ),
                opponent_game_difficulty=(
                    fixture.away_team_difficulty
                    if target.was_home
                    else fixture.home_team_difficulty
                ),
            )
        )
    if len(team_ids) != 1:
        raise HistoricalForecastUnavailable(
            "Player represented different teams within the gameweek"
        )
    team = teams[team_ids.pop()]
    historical_player = player.model_copy(
        update={
            "this_season_performance": history,
            "upcoming_fixtures": upcoming,
            "team_season_id": team.team_season_id,
            "team_fixed_id": team.team_fixed_id,
            "team_name": team.name,
            "value": history[-1].value if history else player.value,
            # Availability is not archived; these forecasts are unadjusted model scores.
            "status": "Unknown",
            "chance_of_playing_next_round": None,
            "news": "",
        }
    )
    return snapshot.model_copy(
        update={
            "started_at": cutoff,
            "retrieved_at": cutoff,
            "time_to_complete": timedelta(0),
            "players": [historical_player],
            "fixtures": [
                f.model_copy(
                    update={
                        "finished": f.fixture_id in completed_ids,
                        "started": f.kickoff_time is not None
                        and f.kickoff_time < cutoff,
                    }
                )
                for f in snapshot.fixtures
            ],
            "gameweeks": [
                g.model_copy(
                    update={
                        "is_next": g.number == gameweek_number,
                        "is_current": False,
                        "is_previous": g.deadline < cutoff,
                    }
                )
                for g in snapshot.gameweeks
            ],
        }
    )


class HistoricalForecastRunner:
    """Reuse live feature generation and saved models on reconstructed inputs."""

    def __init__(self, model: BaseCatBoostModel):
        self.model = model

    def predict_player_history(
        self, snapshot: FPLSnapshot, player_id: int
    ) -> tuple[ModelResult, dict[int, str]]:
        player = snapshot.get_player_by_id(player_id)
        results = []
        unavailable = {}
        gameweeks = sorted({p.gameweek_number for p in player.this_season_performance})
        for gameweek in gameweeks:
            try:
                historical = build_historical_snapshot(snapshot, player_id, gameweek)
            except HistoricalForecastUnavailable as error:
                for performance in player.this_season_performance:
                    if performance.gameweek_number == gameweek:
                        unavailable[performance.fixture_id] = str(error)
                continue
            results.extend(self.model.predict_for_snapshot(historical).results)
        return (
            ModelResult(
                model_name=self.model.artifact.model_name,
                scored_at=datetime.now(UTC),
                results=results,
            ),
            unavailable,
        )
