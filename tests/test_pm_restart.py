"""No background processes, prompts or remote actions."""
from tests import isolate  # noqa: F401
import io
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kimeru import cli, fsutil, watchdog


class RestartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.args = ["--out", folder.name, "--backend", "stub", "daily", "--restart-on-error"]
        self.run_child = patch.object(watchdog.subprocess, "run").start()
        self.addCleanup(patch.stopall)

    def test_only_after_hard_idle_exit_once_and_never_add_send(self):
        def crash(command):
            self.assertNotIn("--send", command)
            self.assertNotIn("--restart-on-error", command)
            if "--idle-token" in command:
                watchdog._marker(self.out, uuid.UUID(command[-1])).touch()
            return SimpleNamespace(returncode=9)
        self.run_child.side_effect = crash
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(self.args), 9)
        self.assertEqual(self.run_child.call_count, 2)
        self.assertFalse(list(self.out.iterdir()))

    def test_no_marker_no_restart_and_no_once(self):
        self.run_child.return_value = SimpleNamespace(returncode=1)
        self.assertEqual(cli.main(self.args), 1)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(self.args + ["--once"]), 2)
        self.assertEqual(self.run_child.call_count, 1)

    def test_deliberate_termination_while_idle_never_restarts(self):
        for code in (0, -1, -2, -15, 129, 130, 143, 3221225786):
            def terminate(command):
                watchdog._marker(self.out, uuid.UUID(command[-1])).touch()
                return SimpleNamespace(returncode=code)
            self.run_child.reset_mock()
            self.run_child.side_effect = terminate
            self.assertEqual(cli.main(self.args), code)
            self.run_child.assert_called_once()
            self.assertFalse(list(self.out.iterdir()))

    def test_marker_exists_only_during_clean_sleep(self):
        token = uuid.uuid4()
        marker = watchdog._marker(self.out, token)
        with patch.object(watchdog.time, "sleep", side_effect=lambda _: self.assertTrue(marker.exists())):
            watchdog.idle(self.out, token, 20, {"pull_teams":0, "judge":0, "waiting":0, "approvals":[]})
        self.assertFalse(marker.exists())
        with patch.object(watchdog.time, "sleep", side_effect=lambda _: self.assertFalse(marker.exists())):
            watchdog.idle(self.out, token, 20, {"pull_teams":"error: unavailable"})

    def test_stop_and_duplicate_do_not_start_new_cycle(self):
        def stopped(command):
            watchdog._marker(self.out, uuid.UUID(command[-1])).touch()
            return SimpleNamespace(returncode=9)
        self.run_child.side_effect = stopped
        with patch.object(watchdog.control, "current", return_value="stop"):
            self.assertEqual(cli.main(self.args), 9)
        self.assertEqual(self.run_child.call_count, 1)
        with fsutil.exclusive(self.out/"daily-run.lock"), patch("kimeru.daily.cycle") as cycle, redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(self.args[:-1]+["--once"]), 2)
            cycle.assert_not_called()
