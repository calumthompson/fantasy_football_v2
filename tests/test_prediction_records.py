import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd

from prediction.models.ensemble_model import ensemble_model
from prediction.models.in_season_model import (
    ROLLING_FEATURES,
    ROLLING_WINDOWS,
    in_season_model,
)
from prediction.models.pre_season_model import pre_season_model


class RecordPredictionTests(unittest.TestCase):
    def test_saved_models_match_previous_table_input(self):
        for runner in (pre_season_model, in_season_model, ensemble_model):
            with self.subTest(model=runner.artifact.model_name):
                records = []
                for i in range(3):
                    record = {name: float(i + 1) for name in runner.feature_columns}
                    record.update(
                        position="GKP", team="Arsenal", target_gw=i + 1, was_home=True
                    )
                    # Include numeric missing values, as with new players.
                    numeric = next(
                        name
                        for name in runner.feature_columns
                        if name not in runner.categorical_columns
                    )
                    if i == 2:
                        record[numeric] = np.nan
                    records.append(record)
                previous = pd.DataFrame(records)[runner.feature_columns].copy()
                if "position" in previous:
                    previous["position"] = previous["position"].replace({"GKP": "GK"})
                expected = runner.model.predict(previous)
                np.testing.assert_allclose(
                    runner.predict_for_records(records), expected, rtol=0, atol=1e-10
                )

    def test_empty_snapshots_return_empty_predictions(self):
        for runner in (pre_season_model, in_season_model, ensemble_model):
            with self.subTest(model=runner.artifact.model_name):
                result = runner.predict_for_snapshot(SimpleNamespace(players=[]))
                self.assertEqual(result.results, [])

    def test_rolling_records_match_previous_grouped_calculations(self):
        rows = []
        players = []
        for pid in (2, 1):
            history = []
            for i in range(15):
                values = {feature: (pid * 10 + i) / 7 for feature in ROLLING_FEATURES}
                # Test partial windows, all-null windows, last non-null values,
                # a wholly missing feature, and population standard deviation.
                values["minutes"] = None if i >= 10 else i * 10
                values["bonus"] = None
                fixture = SimpleNamespace(
                    fixture_id=pid * 100 + i,
                    kickoff_time=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i),
                    **values,
                )
                history.append(fixture)
                rows.append(
                    {
                        "player_id": pid,
                        "fixture_id": fixture.fixture_id,
                        "kickoff_time": fixture.kickoff_time.date(),
                        **values,
                    }
                )
            players.append(
                SimpleNamespace(
                    player_id=pid, this_season_performance=list(reversed(history))
                )
            )
        players.append(SimpleNamespace(player_id=3, this_season_performance=[]))
        frame = pd.DataFrame(rows).sort_values(["player_id", "kickoff_time"])
        grouping = frame.groupby("player_id", sort=False)
        calculated = {}
        for window in ROLLING_WINDOWS:
            rolling = grouping[list(ROLLING_FEATURES)].rolling(
                window=window, min_periods=1
            )
            for aggregation, values in (
                ("mean", rolling.mean()),
                ("stdev", rolling.std(ddof=0)),
            ):
                values = values.reset_index(level="player_id", drop=True).sort_index()
                for feature in ROLLING_FEATURES:
                    calculated[
                        f"calc_{feature}_{aggregation}_last_{window}_fixtures"
                    ] = values[feature]
        expected = pd.concat(
            [frame, pd.DataFrame(calculated, index=frame.index)], axis=1
        )
        expected = (
            expected.sort_values(["player_id", "kickoff_time"])
            .groupby("player_id")
            .last()
            .reset_index()
        )
        records = in_season_model._generate_records_from_snapshot(
            SimpleNamespace(players=players)
        )
        actual = pd.DataFrame(records)[expected.columns]
        expected["bonus"] = expected["bonus"].astype(float)
        pd.testing.assert_frame_equal(
            actual, expected, check_dtype=False, rtol=1e-10, atol=1e-10
        )
        np.testing.assert_allclose(
            in_season_model.predict_for_records(records),
            in_season_model.model.predict(expected[in_season_model.feature_columns]),
            rtol=0,
            atol=1e-10,
        )
