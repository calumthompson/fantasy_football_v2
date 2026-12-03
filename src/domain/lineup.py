from pydantic import BaseModel, Field


class LineUp(BaseModel):
    """A current or planned lineup; substitutes retain their substitution order."""

    starting_player_ids: tuple[int, ...]
    substitute_player_ids: tuple[int, ...]
    captain_player_id: int
    vice_captain_player_id: int
    gameweek: int | None = None
    predicted_points: dict[int, float] = Field(default_factory=dict)

    @property
    def player_ids(self) -> tuple[int, ...]:
        return self.starting_player_ids + self.substitute_player_ids
