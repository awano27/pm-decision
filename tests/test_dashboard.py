"""Offline case board. No connection or external execution needed."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from kimeru import dashboard, overview, projects, report
from tests.test_waiting_on import ask_back_item, waiting_item, write_items


@patch.dict(os.environ, {"KIMERU_PROMISES": "1"})
class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.now = datetime(2026, 12, 14, 18).astimezone()

    def board(self, items):
        return dashboard.render(self.out, items, {n: f"DETAILS-{n}" for n in items}, now=self.now)

    def test_japanese_date_with_ascii_only_strftime(self):
        class AsciiDateTime(datetime):
            def strftime(self, fmt):
                fmt.encode("ascii")
                return super().strftime(fmt)

        self.now = AsciiDateTime(2026, 2, 5, 12).astimezone()
        self.assertIn("2026年02月05日", self.board({"8": ask_back_item("approved")}))

    def test_urgency_precedes_overdue_and_hold_while_done_and_closed_do_not_contribute(self):
        overdue = dict(ask_back_item("approved"), work={"state": "in_progress", "due": "2026-12-12"})
        urgent = ask_back_item()
        urgent["record"]["attn"] = {"urgent": True}
        held = dict(urgent, status="held", held_until="2026-12-18T08:00")
        done = dict(urgent, status="approved", work={"state": "done", "due": "2026-12-12"})
        items = {"1": overdue, "2": urgent, "3": held, "4": done, "5": dict(urgent, status="rejected"),
                 "6": dict(urgent, status="expired"), "7": dict(urgent, measurement={"source": "demo"})}
        page = self.board(items)
        self.assertIn("判断待ち<strong>1</strong>", page)
        self.assertIn("緊急<strong>2</strong>", page)
        self.assertIn("作業中<strong>1</strong>", page)
        self.assertIn("期限超過<strong>1</strong>", page)
        self.assertIn("保留　12/18 08:00 再表示", page)
        self.assertLess(page.index("DETAILS-2"), page.index("DETAILS-1"))
        self.assertLess(page.index("DETAILS-1"), page.index("DETAILS-4"))
        self.assertIn("data-due='2026-12-12'", page)
        for n in items:
            self.assertEqual(page.count(f"DETAILS-{n}"), 1)
        self.assertGreater(page.index("DETAILS-7"), page.index("集計対象外"))

    def test_completion_is_unique_and_requires_a_transition_today_and_current_done_state(self):
        done = dict(ask_back_item("approved"), work={"state": "done"})
        item = {"1": done, "2": done, "3": done, "4": ask_back_item("approved"), "5": done}
        rows = [{"at": (self.now + timedelta(hours=hours)).isoformat(), "case": n,
                 "from": "done" if n == 5 else "in_progress", "to": "done"}
                for n, hours in [(1, -1), (1, -2), (2, -24), (3, 1), (4, -1), (5, -1)]]
        (self.out / "work-state.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
        self.assertIn("本日完了<strong>1</strong>", self.board(item))

    def test_approved_draft_is_not_a_wait_and_candidate_needs_review(self):
        wait = waiting_item()
        page = self.board({"8": ask_back_item("approved"), "9": wait})
        self.assertIn("回答待ち<strong>1</strong>", page)
        self.assertIn("data-tags='open other waiting'", page)
        self.assertIn("data-tags='mine open'", page)
        tags, action, *_ = dashboard._classify(wait, {"candidate": {"text": "private"}}, False, self.now)
        self.assertEqual(tags, {"candidate", "mine", "waiting", "open"})
        self.assertEqual(action, "回答候補を確認")
        with patch.dict(os.environ, {"KIMERU_PROMISES": "0"}):
            off = self.board({"9": wait})
        self.assertIn("回答待ち<strong>追跡オフ</strong>", off)
        self.assertNotIn("value='other'", off)

    def test_project_tags_and_confirmed_notes_filter_together_without_exposing_note_content(self):
        first = ask_back_item("approved", eid="a")
        second = ask_back_item("approved", eid="b")
        second["record"]["event"]["text"] = "[PJ:Atlas] 進捗を確認"
        second["work"] = {"owner": "田中", "state": "blocked"}
        items = {"1": first, "2": second}
        write_items(self.out, items)
        projects.save(self.out, "Atlas", 1, decision="private-decision", now=self.now)
        page = self.board(items)
        self.assertEqual(page.count("data-project='Atlas'"), 2)
        self.assertEqual(page.count("<option value='Atlas'>"), 1)
        self.assertIn("data-owner='田中'", page)
        self.assertIn("停止理由を確認", page)
        self.assertNotIn("private-decision", page)
        (self.out / "project-notes.json").write_text("{bad", encoding="utf8")
        page = self.board(items)
        self.assertIn("プロジェクトメモを読み取れない", page)
        self.assertEqual(page.count("data-project='Atlas'"), 1)

    def test_untrusted_fields_are_escaped_and_case_flow_used_only_once(self):
        attack = "</script><img src=x onerror='alert(1)'>"
        item = ask_back_item("approved", number_text="一行目\n二行目 " + attack)
        item["record"]["summary"] = "PRIVATE-TITLE " + attack
        item["work"] = {"owner": attack}
        write_items(self.out, {"1": item})
        (self.out / "approvals.log.jsonl").write_text(json.dumps({"id": 1, "status": "approved",
            "at": self.now.isoformat()}) + "\n", encoding="utf8")
        before = (self.out / "approvals.json").read_bytes()
        page = report.build(self.out, {})
        self.assertEqual((self.out / "approvals.json").read_bytes(), before)
        self.assertIn("id='board-list'", page)
        self.assertIn("確認の履歴", page)
        self.assertEqual(page.count("<section class='case'>"), 1)
        self.assertIn("class='board-draft'>一行目\n二行目 &lt;/script&gt;", page)
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("</script>"), 1)
        self.assertIn(dashboard.SCRIPT, page)
        for unsafe in ("PRIVATE-TITLE", "innerHTML", "eval(", "localStorage", "fetch(", "http:"):
            self.assertNotIn(unsafe, dashboard.SCRIPT)
        self.assertNotIn("id='board-list'", report.build(self.out, {}, mode="try"))

    def test_board_failure_keeps_case_history_and_reports_problem(self):
        write_items(self.out, {"1": ask_back_item("approved")})
        with patch.object(overview, "_due", side_effect=ValueError):
            page = report.build(self.out, {})
        self.assertIn("案件一覧の集計", page)
        self.assertIn("<section class='case'>", page)
