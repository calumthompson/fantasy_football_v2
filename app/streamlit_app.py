import sys
from dataclasses import replace
from pathlib import Path

# Prefer deployed source over any older copy installed in site-packages.
project_dir = Path(__file__).resolve().parents[1]
for import_dir in (project_dir, project_dir / "src"):
    import_path = str(import_dir)
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

from app.services.deployment_restart import start_deployment_watcher

# Start before application/model imports so a broken deployment can recover
# when the next commit arrives, even if rendering fails.
start_deployment_watcher(project_dir)

import streamlit as st
from logging_config import configure_logging

from app.components.fixtures.fixtures import render_fixtures
from app.components.gameweek_header import render_gameweek_header
from app.components.my_team.chips import render_chips
from app.components.my_team.current_team import render_all_players, render_current_team
from app.components.my_team.optimal_team import render_optimal_team
from app.components.my_team.transfer_recommendation import (
    render_transfer_recommendation,
)
from app.components.my_team.transfer_sandbox import render_transfer_sandbox
from app.components.player_lookup.player_lookup import render_player_lookup
from app.components.technical.app_data_inspector import render_app_data_inspector
from app.components.technical.log_viewer import clear_logs, render_log_viewer
from app.components.technical.model_features import render_model_features
from app.services.app_data import load_app_data
from app.services.deployment_restart import get_deployed_revision
from settings import DEFAULT_BENCH_HAIRCUT, DEFAULT_MANAGER_ID, DEFAULT_PLAYING_CHANCE_HAIRCUT

st.set_page_config(layout="wide")

configure_logging()

# Initialise selected manager
if "manager_id" not in st.session_state:
    st.session_state.manager_id = DEFAULT_MANAGER_ID


with st.sidebar:
    manager_selector = st.container()
    optimiser_gameweeks = st.radio(
        "Optimiser forecast horizon",
        options=[5, 1],
        format_func=lambda count: (
            "Next 5 gameweeks" if count == 5 else "Next gameweek only"
        ),
        key="optimiser_gameweeks",
        help="Applies to the recommended transfer and best predicted team.",
    )
    optimiser_transfers = st.number_input(
        "Maximum transfers",
        min_value=0,
        max_value=15,
        value=1,
        step=1,
        help="Maximum players the transfer optimiser may swap. Transfer hits are not deducted.",
    )
    minimum_remaining_bank = round(
        st.number_input(
            "Minimum remaining bank (£m)",
            min_value=0.0,
            value=0.0,
            step=0.1,
            format="%.1f",
            help="Minimum money to keep after transfers. Applies to recommendations and the transfer sandbox.",
        )
        * 10
    )
    playing_chance_haircut = (
        st.slider(
            "Playing chance reduction (%)",
            min_value=0,
            max_value=100,
            value=round(DEFAULT_PLAYING_CHANCE_HAIRCUT * 100),
            step=5,
            help="For players not marked Available: a 75% chance with a 20% reduction becomes 60%. "
            "Missing playing chances count as zero. Applies across the forecast horizon.",
        )
        / 100
    )
    bench_haircut = st.slider(
        "Bench haircut (%)",
        min_value=0,
        max_value=100,
        value=round(DEFAULT_BENCH_HAIRCUT * 100),
        step=5,
        help="Bench forecast = raw forecast × this percentage. At 25%, 4 bench points contribute 1 point. Applies to team selection and weighted squad comparisons. Individual player forecasts and Bench Boost use full player points.",
    ) / 100
    force_refresh = st.button(
        "Refresh FPL data",
        type="primary",
        use_container_width=True,
    )

try:
    revision = get_deployed_revision()
    if force_refresh:
        clear_logs()
        load_app_data.clear(st.session_state.manager_id, revision)

    with st.spinner("Loading FPL data..."):
        app_data = load_app_data(st.session_state.manager_id, revision)
except Exception as error:  # noqa: BLE001
    st.error(f"Unable to load FPL data: {error}")
    st.stop()

app_data = replace(app_data, playing_chance_haircut=playing_chance_haircut, bench_haircut=bench_haircut)

# Manager selector
manager_names = {
    team.manager_id: team.team_name for team in app_data.snapshot.rival_teams
}
manager_names[app_data.snapshot.manager.manager_id] = (
    app_data.snapshot.manager.team_name
)
manager_ids = list(manager_names)

with manager_selector:
    selected_manager_id = st.selectbox(
        "Manager",
        options=manager_ids,
        index=manager_ids.index(st.session_state.manager_id),
        format_func=lambda manager_id: f"{manager_names[manager_id]} ({manager_id})",
    )

if selected_manager_id != st.session_state.manager_id:
    st.session_state.manager_id = selected_manager_id
    st.rerun()

if force_refresh:
    st.success("FPL data refreshed")

render_gameweek_header(app_data.snapshot)

(
    recommendations,
    transfer_sandbox,
    player_lookup,
    chips,
    my_team,
    fixtures,
    technical,
) = st.tabs(
    [
        "Recommendations",
        "Transfer sandbox",
        "Player lookup",
        "Chips",
        "My team",
        "Fixtures",
        "Technical",
    ]
)

with my_team:
    render_current_team(app_data)

with recommendations:
    render_transfer_recommendation(
        app_data,
        number_of_gameweeks=optimiser_gameweeks,
        number_of_transfers=optimiser_transfers,
        minimum_remaining_bank=minimum_remaining_bank,
    )
    render_optimal_team(app_data, number_of_gameweeks=optimiser_gameweeks)

with transfer_sandbox:
    render_transfer_sandbox(
        app_data,
        number_of_gameweeks=optimiser_gameweeks,
        number_of_transfers=optimiser_transfers,
        minimum_remaining_bank=minimum_remaining_bank,
    )

with chips:
    render_chips(app_data)

with player_lookup:
    render_player_lookup(app_data)
    render_all_players(app_data)

with fixtures:
    render_fixtures(app_data)

with technical:
    render_model_features()
    render_app_data_inspector(app_data)
    render_log_viewer(force_refresh)
