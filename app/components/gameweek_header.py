from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from domain.snapshot import FPLSnapshot


def _format_time(value: datetime) -> str:
    return value.astimezone(ZoneInfo("Europe/London")).strftime("%a %d %b %Y, %H:%M %Z")


def _format_countdown(
    deadline: datetime,
    now: datetime,
    expired_text: str = "Deadline passed — refresh FPL data",
) -> str:
    remaining = int((deadline - now).total_seconds())
    if remaining <= 0:
        return expired_text
    days, remaining = divmod(remaining, 86400)
    hours, remaining = divmod(remaining, 3600)
    minutes, seconds = divmod(remaining, 60)
    return f"{days}d {hours:02d}h {minutes:02d}m {seconds:02d}s"


@st.fragment(run_every="1s")
def _render_countdown(label: str, target: datetime, expired_text: str) -> None:
    """Update only this timer, without rerunning data loading or optimisers."""
    st.metric(label, _format_countdown(target, datetime.now(UTC), expired_text))


def render_gameweek_header(snapshot: FPLSnapshot) -> None:
    """Show gameweek timing using the fixtures in the loaded FPL snapshot."""
    current = next((week for week in snapshot.gameweeks if week.is_current), None)
    upcoming = next((week for week in snapshot.gameweeks if week.is_next), None)

    if current and any(
        fixture.gameweek_number == current.number and not fixture.finished
        for fixture in snapshot.fixtures
    ):
        st.warning(
            f"Gameweek {current.number} is still in progress. "
            "Some fixtures have not finished; forecasts use completed matches only."
        )
    end_column, deadline_column = st.columns(2)
    with end_column:
        label = f"Gameweek {current.number}" if current else "Current gameweek"
        fixtures = [
            fixture
            for fixture in snapshot.fixtures
            if current and fixture.gameweek_number == current.number
        ]
        end = None
        if fixtures and all(f.kickoff_time is not None for f in fixtures):
            end = max(f.kickoff_time for f in fixtures) + timedelta(hours=2)
        if fixtures and all(f.finished for f in fixtures):
            st.metric(label, "Finished")
        elif end is not None:
            _render_countdown(label, end, "Awaiting full-time confirmation")
        else:
            st.markdown(f"**{label}**")
            st.write("End time to be confirmed" if current else "No current gameweek")
        if end is not None:
            st.caption(
                f"Estimated last game ends: {_format_time(end)} (kickoff + 2 hours)"
            )

    with deadline_column:
        if upcoming:
            _render_countdown(
                f"Gameweek {upcoming.number} deadline",
                upcoming.deadline,
                "Deadline passed — refresh FPL data",
            )
            st.caption(_format_time(upcoming.deadline))
        else:
            st.markdown("**Next gameweek deadline**")
            st.write("No upcoming gameweek")
    st.divider()
