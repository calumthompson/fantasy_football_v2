import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.services import deployment_restart as restart


class DeploymentRestartTests(unittest.TestCase):
    def run_watcher(self, revisions):
        stop = Mock()
        stop.wait.side_effect = [False] * len(revisions) + [True]
        with patch.object(
            restart, "get_main_revision", side_effect=revisions
        ), patch.object(restart, "restart_process") as reboot:
            restart.watch_deployment(Path("."), "old", stop)
        return reboot.call_count

    def test_restarts_only_after_stable_new_commit(self):
        self.assertEqual(self.run_watcher(["old", "new", "new"]), 1)
        self.assertEqual(self.run_watcher(["old", "old"]), 0)
        self.assertEqual(self.run_watcher(["new", "old", "old"]), 0)
        self.assertEqual(self.run_watcher(["new", None, "new"]), 0)
        self.assertEqual(self.run_watcher(["new", "newer", "newer"]), 1)

    def test_reads_main_and_detached_commits_but_ignores_feature_branches(self):
        for branch in ("main", "HEAD", "feature"):
            with self.subTest(branch=branch), patch.object(
                restart.subprocess,
                "check_output",
                side_effect=[branch + "\n", "abc123\n"],
            ):
                self.assertEqual(
                    restart.get_main_revision(Path(".")),
                    None if branch == "feature" else "abc123",
                )

    def test_git_failure_does_not_crash_watcher(self):
        with patch.object(restart.subprocess, "check_output", side_effect=OSError):
            self.assertIsNone(restart.get_main_revision(Path(".")))

    def test_module_reload_does_not_create_duplicate_watcher(self):
        key = "_fantasy_football_deployment_watcher"
        with patch.dict(sys.__dict__):
            sys.__dict__.pop(key, None)
            with patch.object(
                restart, "get_main_revision", return_value="old"
            ), patch.object(restart.threading, "Thread") as thread:
                restart.start_deployment_watcher(Path("."))
                importlib.reload(restart)
                restart.start_deployment_watcher(Path("."))
                thread.assert_called_once()
                thread.return_value.start.assert_called_once()

    def test_exec_reloads_python_in_same_process_and_preserves_arguments(self):
        # Exercise a real exec in an isolated child, never the test runner/app.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            module = root / "sample.py"
            module.write_text("VALUE = 'old'\n")
            script = root / "runner.py"
            script.write_text(
                "import os, sys\n"
                "from pathlib import Path\n"
                "import sample\n"
                "from app.services.deployment_restart import restart_process\n"
                "marker = Path(__file__).with_name('pid')\n"
                "if not marker.exists():\n"
                "    marker.write_text(str(os.getpid()))\n"
                "    Path(sample.__file__).write_text(\"VALUE = 'fresh interpreter'\\n\")\n"
                "    sys.argv = ['rewritten-by-streamlit.py']\n"
                "    restart_process()\n"
                "assert marker.read_text() == str(os.getpid())\n"
                "assert sample.VALUE == 'fresh interpreter'\n"
                "assert sys.argv[1:] == ['--server.port', '9876']\n"
                "print('restarted')\n"
            )
            result = subprocess.run(
                [sys.executable, str(script), "--server.port", "9876"],
                env={
                    **os.environ,
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                },
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "restarted")


if __name__ == "__main__":
    unittest.main()
