from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

import joblib
import numpy as np
from catboost import CatBoost, Pool
from loguru import logger
from pydantic import BaseModel

from domain.snapshot import FPLSnapshot
from prediction.artifacts.schema import CatBoostArtifactSchema


class PlayerFixturePrediction(BaseModel):
    player_id: int
    fixture_id: int | None = None
    predicted_points: float


@dataclass
class ModelResult:
    model_name: str | None
    scored_at: datetime
    results: list[PlayerFixturePrediction]

    def get_score_for_player_id(self, player_id: int, error_on_missing=True) -> float:

        scores = [result for result in self.results if result.player_id == player_id]

        if len(scores) == 0:
            if error_on_missing:
                raise ValueError(
                    f"No {self.model_name} score found for player_id {player_id}"
                )
            return np.nan

        if len(scores) > 1:
            raise ValueError(
                {
                    f"Duplicate scores found for player_id {player_id} for {self.model_name}"
                }
            )

        return scores[0].predicted_points

    def get_score_for_player_and_fixture_id(
        self, player_id: int, fixture_id: int, error_on_missing=True
    ) -> float:

        scores = [
            result
            for result in self.results
            if (result.player_id == player_id) and (result.fixture_id == fixture_id)
        ]

        if len(scores) == 0:
            raise ValueError(
                f"No {self.model_name} score found for player_id {player_id} in fixture {fixture_id}"
            )

        if len(scores) > 1:
            raise ValueError(
                {
                    f"Duplicate scores found for player_id {player_id} at fixture {fixture_id} for {self.model_name}"
                }
            )

        return scores[0].predicted_points


@dataclass(frozen=True)
class PredictionExplanation:
    """SHAP contributions in points for one saved-model prediction."""

    model_name: str | None
    base_value: float
    predicted_points: float
    feature_values: dict
    contributions: dict[str, float]


class BaseCatBoostModel(ABC):
    """Load and validate the artifact shared by CatBoost model runners."""

    artifact_type: ClassVar[type[CatBoostArtifactSchema]] = CatBoostArtifactSchema

    def __init__(self, artifact_path: str | Path) -> None:
        self.artifact_path = Path(artifact_path)
        raw_artifact = joblib.load(self.artifact_path)
        self.artifact = self.artifact_type.model_validate(raw_artifact)

        # Keep this alias for concise use in concrete prediction runners.
        self._model = self.artifact.model

    @property
    def model(self) -> CatBoost:
        return self.artifact.model

    @property
    def feature_columns(self) -> list[str]:
        return self.artifact.feature_columns

    @property
    def categorical_columns(self) -> list[str]:
        return self.artifact.categorical_columns

    @abstractmethod
    def _generate_records_from_snapshot(self, snapshot: FPLSnapshot) -> list[dict]: ...

    def predict_for_snapshot(self, snapshot: FPLSnapshot) -> ModelResult:
        logger.info(f"Generating {self.model} scores")
        start_at = datetime.now(UTC)
        records = self._generate_records_from_snapshot(snapshot)
        scores = self.predict_for_records(records)
        results = [
            PlayerFixturePrediction(
                player_id=record["player_id"],
                fixture_id=record.get("fixture_id"),
                predicted_points=float(score),
            )
            for record, score in zip(records, scores, strict=True)
        ]
        logger.info(
            f"{self.model} scores generated in {(datetime.now(UTC) - start_at).seconds}s"
        )
        return ModelResult(self.artifact.model_name, datetime.now(UTC), results)

    def predict_for_records(self, records: list[dict]) -> np.ndarray:
        """Score records in artifact feature order without changing the inputs."""
        if not records:
            return np.array([], dtype=float)
        return np.asarray(self.model.predict(self._prediction_pool(records)))

    def explain_for_snapshot(
        self, snapshot: FPLSnapshot, player_id: int, fixture_id: int
    ) -> PredictionExplanation:
        records = self._generate_records_from_snapshot(snapshot)
        record = next(
            (
                r
                for r in records
                if r["player_id"] == player_id and r.get("fixture_id") == fixture_id
            ),
            None,
        )
        if record is None:
            raise ValueError(
                "No prediction inputs available for this player and fixture"
            )
        pool = self._prediction_pool([record])
        shap_values = np.asarray(
            self.model.get_feature_importance(pool, type="ShapValues")
        )[0]
        return PredictionExplanation(
            model_name=self.artifact.model_name,
            base_value=float(shap_values[-1]),
            predicted_points=float(self.model.predict(pool)[0]),
            feature_values={
                name: self._feature_value(name, record[name])
                for name in self.feature_columns
            },
            contributions=dict(
                zip(self.feature_columns, map(float, shap_values[:-1]), strict=True)
            ),
        )

    @staticmethod
    def _feature_value(name: str, value):
        if name == "position" and value == "GKP":
            return "GK"
        return np.nan if value is None else value

    def _prediction_pool(self, records: list[dict]) -> Pool:
        """Use identical feature order and normalisation for predictions and SHAP."""
        features = []
        for index, record in enumerate(records):
            missing = [name for name in self.feature_columns if name not in record]
            if missing:
                raise ValueError(
                    f"Record {index} is missing required features: {missing}"
                )
            features.append(
                [
                    self._feature_value(name, record[name])
                    for name in self.feature_columns
                ]
            )
        return Pool(
            features,
            feature_names=self.feature_columns,
            cat_features=self.categorical_columns,
        )
