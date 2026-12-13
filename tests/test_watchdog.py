"""No real notifications, scheduler, probes or user data."""
from tests import isolate  # noqa: F401
import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from kimeru import cli, fsutil, watchdog


class TestWatchdog(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.path = self.out / "health.json"
        self.now = datetime(2026, 12, 14, 10, 30)
        self.parser = argparse.ArgumentParser()
        watchdog.add_arguments(self.parser)
        toast = patch.object(watchdog.notify, "show_toast", return_value="shown")
        self.toast = toast.start()
        self.addCleanup(toast.stop)

    def record(self, minutes, **kw):
        at = (self.now - timedelta(minutes=minutes)).astimezone().isoformat()
        self.path.write_text(json.dumps({"at": at, "good": True, "live": True, "interval": 300,
                                         "private": "PRIVATE", **kw}), encoding="utf-8")

    def observe(self, *args, now=None):
        return watchdog.inspect(self.out, self.parser.parse_args(args), now or self.now)

    def invoke(self, *args):
        text = io.StringIO()
        with patch.object(watchdog, "datetime", wraps=datetime) as clock, redirect_stdout(text):
            clock.now.return_value = self.now
            result = cli.main(["--out", str(self.out), "watchdog", *args])
        return result, text.getvalue()

    def loop(self, *args, changes):
        steps = iter(changes)

        def tick(seconds):
            self.assertEqual(seconds, 60)
            step = next(steps, None)
            if step is None:
                raise KeyboardInterrupt()
            step()

        with patch.object(watchdog.time, "sleep", side_effect=tick):
            rc, text = self.invoke("--watch", *args)
        self.assertEqual(rc, 0, text)
        self.assertFalse((self.out / "watchdog.lock").exists())
        return text

    def test_once_never_writes_or_notifies(self):
        rc, message = self.invoke()
        self.assertEqual(rc, 1)
        self.assertIn("運転記録がありません", message)
        self.assertIn("diagnose --no-probe", message)
        self.assertEqual(self.invoke("--notify")[0], 2)
        self.assertEqual(list(self.out.iterdir()), [])
        self.record(4)
        self.assertEqual(self.invoke()[0], 0)
        self.record(15)
        self.assertEqual(self.invoke()[0], 1)
        self.toast.assert_not_called()

    def test_interval_and_user_threshold(self):
        self.record(19, interval=600)
        self.assertEqual(self.observe().status, "recent")
        self.assertEqual(self.observe("--stale-minutes", "19").status, "stale")
        self.record(20, interval=600)
        self.assertEqual(self.observe().status, "stale")
        self.record(2, live=False)
        self.assertEqual(self.observe().status, "dry")
        self.record(2, stopped=True)
        self.assertEqual(self.observe().status, "busy")
        self.record(20, stopped=True)
        self.assertEqual(self.observe().status, "stale")

    def test_malformed_state_and_clock_jump(self):
        for contents in ("[]", "{", '{"at":"PRIVATE"}', '{"at":null}', '{"at":true}'):
            self.path.write_text(contents, encoding="utf-8")
            self.assertEqual(self.observe().status, "invalid")
            self.assertNotIn("PRIVATE", self.observe().message)
        self.record(-20)
        self.assertEqual(self.observe().status, "clock")
        self.record(-0.5)
        self.assertEqual(self.observe().status, "recent")
        self.path.rename(self.out / "health.json.bak")
        self.assertEqual(self.observe().status, "missing")

    def test_grace_hours_and_weekend(self):
        self.record(24 * 60)
        self.assertEqual(self.observe(now=self.now.replace(hour=8, minute=14)).status, "grace")
        self.assertTrue(self.observe(now=self.now.replace(hour=8, minute=15)).alert)
        self.assertEqual(self.observe(now=self.now.replace(hour=18, minute=0)).status, "off")
        saturday = self.now - timedelta(days=2)
        self.assertEqual(self.observe(now=saturday).status, "off")
        self.record(3 * 24 * 60)
        self.assertTrue(self.observe("--weekends", now=saturday).alert)
        self.assertEqual(self.observe("--hours", "10:25-20:40").status, "grace")
        self.assertTrue(self.observe("--hours", "10:25-20:40", "--grace-minutes", "0").alert)

    def test_overnight_uses_start_day(self):
        args = ("--hours", "22:00-07:00")
        monday = self.now.replace(hour=6)
        self.assertEqual(self.observe(*args, now=monday).status, "off")
        self.assertEqual(self.observe(*args, now=monday.replace(hour=22, minute=3)).status, "grace")
        self.assertTrue(self.observe(*args, now=monday - timedelta(days=2)).alert)
        self.assertEqual(self.observe(*args, now=monday.replace(hour=7) - timedelta(days=2)).status, "off")

    def test_stop_and_quiet_disable_alerts_and_corrupt_control_is_not_a_real_stop(self):
        control = self.out / "control.json"
        control.write_text('{"mode":"stop"}', encoding="utf-8")
        self.assertEqual(self.observe().status, "paused")
        self.loop("--notify", changes=[])
        control.write_text('{"mode":"quiet","until":"2026-12-14T12:00"}', encoding="utf-8")
        with patch.dict(os.environ, KIMERU_QUIET_WORDS="1"):
            self.assertTrue(self.observe().muted)
            self.loop("--notify", changes=[])
        self.toast.assert_not_called()
        control.write_text('{"mode":"PRIVATE"', encoding="utf-8")
        self.assertEqual(self.observe().status, "control")

    def test_one_alert_then_recovery_and_next_outage(self):
        self.record(22)
        text = self.loop("--notify", changes=[lambda: self.record(22), lambda: self.record(2, live=False),
                                             lambda: self.record(2, stopped=True),
                                             lambda: self.record(1, states={"pull_teams": "failed", "pull_ado": "PRIVATE"},
                                                                 waiting=2, left=4),
                                             lambda: self.record(1), lambda: self.record(18)])
        self.assertEqual(self.toast.call_count, 3)
        self.assertEqual(text.count("取り込み漏れ"), 1)
        self.assertIn("Teams 取込 異常", text)
        self.assertIn("未処理 2 件 / 次回繰越 4 件", text)
        self.assertIn("照合", self.toast.call_args_list[1].args[1])
        self.assertNotIn("PRIVATE", str(self.toast.call_args_list) + text)

    def test_opt_in_and_retry_failure_without_data_leaks(self):
        self.loop(changes=[])
        with patch.dict(os.environ, KIMERU_TOAST="0"):
            self.loop("--notify", changes=[])
        self.toast.assert_not_called()
        self.toast.side_effect = [RuntimeError("PRIVATE"), "shown"]
        text = self.loop("--notify", changes=[lambda: None, lambda: None])
        self.assertIn("PC 通知に失敗", text)
        self.assertNotIn("PRIVATE", text)
        self.assertEqual(self.toast.call_count, 2)

    def test_duplicate_watch_and_bad_options(self):
        self.assertEqual(self.invoke("--hours", "08:00-08:15")[0], 2)
        with fsutil.exclusive(self.out / "watchdog.lock"):
            self.assertEqual(self.invoke("--watch")[0], 2)
        for args in (["--hours", "22:00-22:00"], ["--hours", "bad"], ["--poll-seconds", "0"],
                     ["--stale-minutes", "-1"], ["--grace-minutes", "-1"]):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.parser.parse_args(args)

    def test_watch_never_changes_demo_or_try_records(self):
        from kimeru import demo, tryout
        with patch.object(watchdog, "_watch") as watch:
            for folder in (demo.MARK, tryout.TRY_MARK):
                marker = self.out / folder
                marker.touch()
                self.assertEqual(self.invoke("--watch")[0], 2)
                self.assertTrue(marker.exists())
                marker.unlink()
            watch.assert_not_called()
