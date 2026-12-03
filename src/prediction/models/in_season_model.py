import numpy as np

from domain.snapshot import FPLSnapshot
from prediction.artifacts.io import IN_SEASON_ARTIFACT_PATH
from prediction.models.base_model import BaseCatBoostModel

ROLLING_WINDOWS = (1, 3, 6, 9, 12)

ROLLING_FEATURES = (
    "total_points",
    "minutes",
    "goals_scored",
    "assists",
    "clean_sheets",
    "goals_conceded",
    "own_goals",
    "penalties_saved",
    "penalties_missed",
    "yellow_cards",
    "red_cards",
    "saves",
    "bonus",
    "bps",
    "influence",
    "creativity",
    "threat",
    "ict_index",
    "starts",
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
    "transfers_balance",
    "selected",
    "value",
    "player_game_difficulty",
    "opponent_game_difficulty",
)


class InSeasonModelRunner(BaseCatBoostModel):

    def _generate_records_from_snapshot(self, snapshot: FPLSnapshot) -> list[dict]:
        records = []
        completed_fixture_ids = {
            fixture.fixture_id for fixture in snapshot.fixtures if fixture.finished
        }
        for player in sorted(snapshot.players, key=lambda p: p.player_id):
            history = sorted(
                (
                    performance
                    for performance in player.this_season_performance
                    if performance.fixture_id in completed_fixture_ids
                ),
                key=lambda f: f.kickoff_time,
            )
            if not history:
                continue
            # Use only completed performances; unfinished rows must not enter
            # either the latest stats or rolling form features.
            latest = history[-1]
            record = {
                "player_id": player.player_id,
                "fixture_id": latest.fixture_id,
                "kickoff_time": latest.kickoff_time.date(),
            }
            for feature in ROLLING_FEATURES:
                values = np.array(
                    [
                        np.nan if getattr(f, feature) is None else getattr(f, feature)
                        for f in history
                    ],
                    dtype=float,
                )
                valid = values[~np.isnan(values)]
                record[feature] = float(valid[-1]) if valid.size else np.nan
                for window in ROLLING_WINDOWS:
                    # The old groupby.last() selected the last non-null rolling
                    # value, even when the most recent window was entirely null.
                    for end in range(len(values), 0, -1):
                        sample = values[max(0, end - window) : end]
                        sample = sample[~np.isnan(sample)]
                        if sample.size:
                            break
                    record[f"calc_{feature}_mean_last_{window}_fixtures"] = (
                        float(sample.mean()) if sample.size else np.nan
                    )
                    record[f"calc_{feature}_stdev_last_{window}_fixtures"] = (
                        float(sample.std(ddof=0)) if sample.size else np.nan
                    )
            records.append(record)
        return records


in_season_model = InSeasonModelRunner(artifact_path=IN_SEASON_ARTIFACT_PATH)
