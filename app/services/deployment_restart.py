"""Restart the interpreter after Community Cloud updates the deployed checkout."""

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

POLL_SECONDS = 5
logger = logging.getLogger(__name__)


def get_deployed_revision() -> str:
    """Read the checked-out commit on every rerun to detect deployments."""
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        cwd=Path(__file__).resolve().parents[2],
        text=True,
        timeout=5,
    ).strip()


def get_main_revision(project_dir: Path) -> str | None:
    """Allow main and Cloud's detached HEAD checkouts, but not feature branches."""
    try:
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
        if branch not in {"main", "HEAD"}:
            return None
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=project_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def restart_process() -> None:
    # Streamlit rewrites sys.argv to contain only the app's arguments.
    # orig_argv retains the launcher, interpreter options, port and server flags.
    os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def watch_deployment(
    project_dir: Path, baseline: str | None, stop: threading.Event
) -> None:
    """Require two identical readings so a transient checkout does not restart us."""
    pending = None
    while not stop.wait(POLL_SECONDS):
        revision = get_main_revision(project_dir)
        if revision is None:
            pending = None
            continue
        if baseline is None:
            baseline = revision
        if revision == baseline:
            pending = None
            continue
        if revision != pending:
            pending = revision
            continue
        logger.warning(
            "Deployed main changed from %s to %s; restarting Streamlit",
            baseline,
            revision,
        )
        try:
            restart_process()
        except OSError:
            logger.exception("Unable to restart Streamlit; will retry on the next poll")
            continue
        return  # execv does not return; useful for injected test restarters.


def start_deployment_watcher(project_dir: Path) -> None:
    """Start once per process, even across reruns, sessions and module reloads."""
    # Streamlit may evict application modules on source changes. Keep the guard
    # on sys so a new import cannot discard the original commit or spawn twins.
    state = sys.__dict__.setdefault(
        "_fantasy_football_deployment_watcher",
        {"lock": threading.Lock(), "thread": None},
    )
    with state["lock"]:
        if state["thread"] is not None and state["thread"].is_alive():
            return
        thread = threading.Thread(
            target=watch_deployment,
            args=(project_dir, get_main_revision(project_dir), threading.Event()),
            name="fantasy-football-deployment-watcher",
            daemon=True,
        )
        state["thread"] = thread
        thread.start()
