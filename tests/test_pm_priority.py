from tests import isolate  # noqa: F401
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from kimeru import brief
from kimeru.backends import StubBackend
from tests.test_brief_overview import case


class TestMorningPriority(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.items = {str(i): case(i) for i in range(1, 31)}
        self.now = datetime.now(timezone.utc)
        self.judge = StubBackend()

    def build(self, style="rank", **kw):
        (self.out / "approvals.json").write_text(json.dumps({"items": self.items}), encoding="utf-8")
        with patch.dict(os.environ, KIMERU_BRIEF_STYLE=style, KIMERU_BRIEF_DELTA="1"):
            return brief.build(self.out, self.judge, now=self.now, **kw)

    def test_emergencies_beyond_cap_and_top_never_fold_or_reach_judge(self):
        for n in range(31, 36):
            row = self.items[str(n)] = case(n)
            row["record"]["attn"] = {"urgent": n != 35}
        self.items["35"]["record"]["severe_guard"] = "Sev1"
        self.items["30"]["record"]["attn"] = {"urgent": "false"}
        with patch.object(self.judge, "ask", wraps=self.judge.ask) as ask:
            text, ranked = self.build(top=1)
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(len(ask.call_args.args[0]["items"]), 30)
        self.assertEqual(text.count("【緊急】"), 5)
        self.assertIn("ほか 30 件", text)
        self.assertEqual(len(ranked), 35)
        self.assertEqual([i["rank"] for i in ranked], list(range(1, 36)))
        for n in range(31, 36):
            self.assertIn(f"確認待ち #{n}:", text)
        for day in range(6, 0, -1):
            date = (self.now.astimezone().date() - timedelta(days=day)).isoformat()
            brief.record_history(self.out, date, self.judge, ranked)
        self.assertEqual(self.build()[0].count("【緊急】"), 5)
        self.assertEqual(self.build("desk")[0].count("【緊急】"), 5)

    def test_overdue_step_beats_ordinary_at_the_cap_and_explicit_due_first(self):
        for i in range(31, 36):
            self.items[str(i)] = case(i, "approved", "in_progress")
        yesterday = self.now - timedelta(days=1)
        self.items["35"]["work"]["due"] = yesterday.astimezone().date().isoformat()
        self.items["34"]["record"].update(at=yesterday.isoformat(), plan={
            "title": "復旧", "playbook": "incident", "steps": [{"id": "p1", "title": "報告", "due_level": 0}]})
        for style in ("rank", "desk"):
            text, ranked = self.build(style)
            self.assertTrue(ranked[0]["overdue"])
            self.assertIn("【期限超過】#35", text)
            self.assertTrue(ranked[1]["overdue"])
            self.assertIn("復旧: 報告", text)

    def test_manual_postponement_replaces_old_plan_and_unknown_date_never_expires(self):
        self.items = {"1": case(1, "approved", "in_progress"), "2": case(2, "approved", "blocked")}
        self.items["1"]["work"]["due"] = (self.now.astimezone().date() + timedelta(days=5)).isoformat()
        for key, item in self.items.items():
            item["record"].update(at=(self.now - timedelta(days=9)).isoformat(), plan={
                "title": "復旧", "playbook": "incident", "steps": [
                    {"id": "p1", "title": "報告", "due_level": 1, "due": "期限要確認" if key == "2" else "今週"}]})
        text, ranked = self.build()
        self.assertFalse(any(row["overdue"] for row in ranked))
        self.assertNotIn("超過", text)

    def test_auto_notice_without_approval_and_no_plan_is_visible_once(self):
        rec = {"graph": "alert", "event_id": "s1", "node": "page", "at": self.now.isoformat(),
               "advice": "重大障害", "severe_guard": "Sev1"}
        (self.out / "decisions.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
        text, ranked = self.build()
        self.assertTrue(ranked[0]["urgent"])
        self.assertEqual(text.count("重大障害"), 1)
        (self.out / "queue.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
        self.assertEqual(self.build()[0].count("重大障害"), 1)
