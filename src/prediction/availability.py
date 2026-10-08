"""Apply availability probabilities to forecast scores."""

from settings import DEFAULT_PLAYING_CHANCE_HAIRCUT


def adjust_for_availability(
    score: float,
    status: str,
    chance_of_playing_next_round: int | None = None,
    playing_chance_haircut: float = DEFAULT_PLAYING_CHANCE_HAIRCUT,
) -> float:
    """Discount flagged players; unknown chances conservatively count as zero.

    The haircut is relative: a 75% chance with a 20% haircut becomes 60%.
    Available players retain their full forecast.
    """
    if not 0 <= playing_chance_haircut <= 1:
        raise ValueError("Playing chance haircut must be between 0 and 1")
    if status == "Available":
        return score
    chance = max(0, min(100, chance_of_playing_next_round or 0)) / 100
    return score * chance * (1 - playing_chance_haircut)
