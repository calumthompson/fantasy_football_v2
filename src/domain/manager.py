from pydantic import BaseModel


class Manager(BaseModel):
    manager_id: int
    team_name: str
    most_recent_gameweek: int
    current_points: int
    bank: int
    entered_leagues: list[int]


class RivalTeam(BaseModel):
    manager_id: int
    team_name: str
