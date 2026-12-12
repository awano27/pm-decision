"""Daily health is an observation of the last cycle, not a model/Teams probe."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kimeru import fsutil, health


class TestHealth(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.clock = datetime(2026, 12, 12, 9, 0)
        self.toast = Mock(return_value="shown")
        self.report = dict(pull_teams=2, judge=2, waiting=0, approvals=[], perf={"calls": 2})

    def record(self, send=True, **extra):
        health.record(self.out, {**self.report, **extra}, self.clock,
                      backend=SimpleNamespace(NAME="Kev"), interval=300, send=send, toaster=self.toast)
        self.clock += timedelta(minutes=5)

    def test_pending_and_daily_counts_and_age(self):
        (self.out / "approvals.json").write_text(json.dumps({"items": {
            "1": {"status": "pending"}, "2": {"status": "held"}, "3": {"status": "approved"}}}))
        self.record()
        self.record(approvals_deferred="sensitive reason", pull_ado=0, left_for_next_cycle=3)
        text = health.render(self.out, self.clock)
        for value in ("最終正常  2026-12-12 09:00", "次回目安（継続運転時）  2026-12-12 09:10",
                      "判断モデル  Kev（呼び出しあり）", "本日の処理（記録分）  4 件", "確認待ち（保留を含む）  2 件",
                      "未処理ファイル  0 件 / 次回繰越  3 件", "承認読取  延期", "ADO 取込  正常"):
            self.assertIn(value, text)
        self.assertNotIn("sensitive", text)
        self.assertNotIn("更新が遅れ", text)
        self.clock += timedelta(days=1)
        self.assertIn("更新が遅れ", health.render(self.out, self.clock))
        self.record(judge=1, perf={})
        text = health.render(self.out, self.clock)
        self.assertIn("本日の処理（記録分）  1 件", text)
        self.assertIn("応答未確認", text)
        self.assertIn("ADO 取込  対象外", text)
        self.toast.assert_not_called()

    def test_faults_alert_once_rearm_after_recovery_and_do_not_leak(self):
        for _ in range(2):
            self.record(pull_teams="error: PRIVATE", waiting=3)
        self.toast.assert_not_called()
        for _ in range(4):
            self.record(pull_teams="error: PRIVATE", waiting=3)
        self.toast.assert_called_once()
        self.assertIn("Teams", self.toast.call_args.args[1])
        self.assertIn("判断処理", self.toast.call_args.args[1])
        self.assertIn("Teams 取込  異常", health.render(self.out, self.clock))
        self.record()
        for _ in range(3):
            self.record(pull_teams="error: PRIVATE")
        self.assertEqual(self.toast.call_count, 2)
        self.assertNotIn("PRIVATE", str(self.toast.call_args_list) + health.render(self.out, self.clock)
                         + (self.out / "health.json").read_text())

    def test_budget_defer_stop_and_dry_runs_never_alert(self):
        for _ in range(4):
            self.record(approvals_deferred="busy", left_for_next_cycle=3)
        for _ in range(4):
            self.record(send=False, pull_teams="error: offline")
        self.assertIn("送信なし", health.render(self.out, self.clock))
        self.record(mode="stop")
        self.assertIn("停止中", health.render(self.out, self.clock))
        self.toast.assert_not_called()

    def test_disabled_or_failed_toast_retries_only_while_fault_persists(self):
        with patch.object(health.notify, "toast_enabled", return_value=False):
            for _ in range(4):
                self.record(approvals="error: offline")
            self.toast.assert_not_called()
        self.toast.side_effect = [RuntimeError("PRIVATE"), "shown"]
        for _ in range(3):
            self.record(approvals="error: offline")
        self.assertEqual(self.toast.call_count, 2)

    def test_empty_or_legacy_state_and_busy_lock(self):
        self.assertIn("最終正常  不明", health.render(self.out, self.clock))
        self.assertFalse(list(self.out.iterdir()))
        with fsutil.exclusive(self.out / "health.lock"):
            self.record()
        self.assertFalse((self.out / "health.json").exists())
        cycle = {"at": self.clock.isoformat(), "step": "cycle", "report": self.report}
        failed = {**cycle, "report": {**self.report, "pull_ado": "error: PRIVATE"}}
        (self.out / "daily.log.jsonl").write_text(json.dumps(cycle) + "\ninvalid\n" + json.dumps(failed))
        text = health.render(self.out, self.clock)
        self.assertIn("ADO 取込  異常", text)
        self.assertIn("本日の処理（記録分）  4 件", text)
        self.assertIn("判断モデル  不明", text)
        self.assertNotIn("PRIVATE", text)
