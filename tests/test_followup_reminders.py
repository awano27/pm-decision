"""Local follow-ups use confirmed ask-backs only and never perform an external action."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from kimeru import brief, fsutil, notify, promises
from kimeru.backends import StubBackend
from tests.test_waiting_on import (MON, OTHER_CHAT, answer_row, ask_back_item, items_of, waiting_item,
                                   write_decisions, write_items)


@patch.dict(os.environ, {"KIMERU_PROMISES": "1"})
class TestFollowupReminders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.path = self.out / "approvals.json"

    def test_weekend_and_no_repeat_draft_for_same_chat(self):
        friday = MON + timedelta(days=4)
        items = {"3": waiting_item(), "4": waiting_item(), "5": waiting_item()}
        items["5"]["waiting"]["chat_id"] = OTHER_CHAT
        items["5"]["record"] = ask_back_item(chat=OTHER_CHAT)["record"]
        for item in items.values():
            item["waiting"]["since"] = friday.isoformat()
        write_items(self.out, items)
        before = self.path.read_bytes()
        for delay, expected in ((1, 0), (2, 0), (3, 1), (4, 2), (10, 6)):
            now = friday + timedelta(days=delay)
            text = promises.followup_text(self.out, now)
            self.assertIn(f"#3（{expected} 営業日", text)
            self.assertEqual(text.count("下書き　"), 2 if expected >= 2 else 0)
        summary, _ = brief.build(self.out, StubBackend(), now=friday + timedelta(days=4))
        self.assertIn("再確認候補（チャット別） #3（2 営業日）・#4（2 営業日） / #5（2 営業日）", summary)
        self.assertNotIn("教えていただけますでしょうか", summary)
        self.assertEqual(before, self.path.read_bytes())

    def test_important_or_due_waits_one_weekday_and_explicit_due_wins_over_plan(self):
        items = {str(n): waiting_item() for n in range(1, 7)}
        items["1"]["record"]["attn"] = {"urgent": True}
        items["2"]["record"]["severe_guard"] = "Sev1"
        items["3"]["work"] = {"due": (MON + timedelta(days=1)).date().isoformat()}
        for n in ("4", "5", "6"):
            items[n]["record"]["plan"] = {"steps": [{"id": "q", "due_level": 0, "title": "ask"}]}
        items["5"]["work"] = {"due": (MON + timedelta(days=3)).date().isoformat()}
        items["6"]["work"] = {"steps": {"q": {"done_at": MON.isoformat()}}}
        write_items(self.out, items)
        self.assertNotIn("再確認候補", promises.followup_text(self.out, MON))
        text = promises.followup_text(self.out, MON + timedelta(days=1))
        for n, label in enumerate(("緊急", "緊急", "作業期限は今日", "作業期限超過"), 1):
            self.assertIn(f"再確認候補 #{n}（1 営業日・{label}）", text)
        self.assertIn("回答待ち #5", text)
        self.assertIn("回答待ち #6", text)
        self.assertEqual(text.count("下書き　"), 1)

    def test_no_draft_on_ambiguous_timing_or_missing_send_or_after_receipt(self):
        items = {str(n): waiting_item() for n in range(1, 8)}
        items["1"]["waiting"]["since"] = "unknown"
        items["2"]["waiting"]["since"] = (MON + timedelta(days=4)).isoformat()
        items["3"]["work"] = {"state": "done"}
        items["4"] = ask_back_item(status="approved")
        items["5"]["waiting"]["chat_id"] = OTHER_CHAT
        items["6"]["status"] = "pending"
        write_items(self.out, items)
        write_decisions(self.out, [answer_row(n=7)])
        text = promises.followup_text(self.out, MON + timedelta(days=3))
        self.assertEqual(text.count("経過不明"), 2)
        self.assertNotIn("下書き　", text)
        for n in range(3, 8):
            self.assertNotIn(f"#{n}", text)
            with self.assertRaises(ValueError):
                promises.mark_answered(self.out, str(n))

    def test_manual_reminder_defers_only_eligible_questions_in_one_chat(self):
        items = {"3": waiting_item(), "4": waiting_item(), "5": waiting_item(), "6": waiting_item()}
        items["5"]["waiting"]["chat_id"] = OTHER_CHAT
        items["5"]["record"] = ask_back_item(chat=OTHER_CHAT)["record"]
        now = MON + timedelta(days=2)
        items["6"]["waiting"]["since"] = now.isoformat()
        write_items(self.out, items)
        self.assertIn("#3、#4", promises._mark_wait(self.out, "3", True, now))
        with self.assertRaises(ValueError):
            promises._mark_wait(self.out, "4", True, now)
        self.assertEqual(promises.followup_text(self.out, now).count("下書き　"), 1)
        self.assertEqual(promises.followup_text(self.out, now + timedelta(days=2)).count("下書き　"), 2)
        stored = items_of(self.out)
        for n in ("5", "6"):
            self.assertNotIn("reminded_at", stored[n]["waiting"])
        self.assertEqual(stored["3"]["waiting"]["since"], items["3"]["waiting"]["since"])

    def test_manual_receipt_closes_only_wait_under_lock_with_history(self):
        item = waiting_item()
        item["work"] = {"state": "in_progress"}
        write_items(self.out, {"3": item})
        before = self.path.read_bytes()
        with fsutil.exclusive(notify.lock_path(self.out)) as got:
            self.assertTrue(got)
            with self.assertRaisesRegex(ValueError, "更新中"):
                promises.mark_answered(self.out, "3")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("回答受領", promises.mark_answered(self.out, "3"))
        saved = items_of(self.out)["3"]
        history, = saved.pop("answer_history")
        self.assertEqual(history["since"], item.pop("waiting")["since"])
        self.assertEqual(history["source"], "manual")
        self.assertEqual(item, saved)
        self.assertEqual(promises.answer_lines(self.out, MON + timedelta(days=3)), [])
        with self.assertRaises(ValueError):
            promises.mark_answered(self.out, "3")

    def test_off_and_damaged_current_file_do_not_modify_state(self):
        write_items(self.out, {"3": waiting_item()})
        before = self.path.read_bytes()
        with patch.dict(os.environ, {"KIMERU_PROMISES": "0"}):
            self.assertIn("無効", promises.followup_text(self.out))
            with self.assertRaises(ValueError):
                promises.mark_answered(self.out, "3")
            self.assertEqual(self.path.read_bytes(), before)
        self.path.with_suffix(".json.bak").write_bytes(before)
        self.path.write_bytes(b"{")
        with self.assertRaises(ValueError):
            promises.mark_answered(self.out, "3")
        self.assertEqual(self.path.read_bytes(), b"{")
