"""Representative club colours keyed by FPL's stable team code, not season ID."""

TEAM_COLOURS = {
    1: "#DA291C",  # Manchester United
    2: "#D4AF37",  # Leeds (gold for visibility on a white chart)
    3: "#EF0107",  # Arsenal
    4: "#241F20",  # Newcastle
    6: "#132257",  # Tottenham
    7: "#670E36",  # Aston Villa
    8: "#034694",  # Chelsea
    9: "#6CABDD",  # Coventry City
    11: "#003399",  # Everton
    14: "#C8102E",  # Liverpool
    17: "#DD0000",  # Nottingham Forest
    20: "#9D2235",  # Southampton
    21: "#7A263A",  # West Ham
    31: "#1B458F",  # Crystal Palace
    36: "#0057B8",  # Brighton
    39: "#FDB913",  # Wolves
    40: "#3A64A3",  # Ipswich Town
    43: "#6CABDD",  # Manchester City
    54: "#343434",  # Fulham (dark kit colour for visibility)
    56: "#EB172B",  # Sunderland
    88: "#F5A12D",  # Hull City
    90: "#6C1D45",  # Burnley
    91: "#DA291C",  # Bournemouth
    94: "#E30613",  # Brentford
}


def player_team_colours(players) -> dict[str, str]:
    return {
        f"{player.web_name} ({player.player_id})": TEAM_COLOURS.get(
            player.team_fixed_id, "#64748B"
        )
        for player in players
    }
