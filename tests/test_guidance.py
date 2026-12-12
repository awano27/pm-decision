"""Evidence for review prompts and opt-in personal reminders; no live services."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import copy
import json
from pathlib import Path
import tempfile
import unittest

from kimeru import fsutil, guidance, notify
from tests.test_ai_suitability_display import assessment, record
from tests.test_notify import FakeBridge


class ReviewGuidance(unittest.TestCase):
    def test_handoff_with_a_high_level_asks_for_authority_instead_of_choosing(self):
        rec = record(dict(assessment(5, "human", "権限が不明です"), reason_code="human_authority"))
        rec["memo"] = {"options": ["延期する", "予定を維持する"], "next": "影響を確認"}
        before = copy.deepcopy(rec)
        text = notify.format_detail(4, rec)
        self.assertIn("推奨案: 決定権のある人に確認する", text)
        self.assertIn("適性の判定理由: 権限が不明です", text)
        self.assertIn("あなたが決めること: 誰の同意", text)
        self.assertIn("OK の効果", text)
        for part in ["延期する", "予定を維持する", "権限が不明です", "影響を確認"]:
            self.assertEqual(text.count(part), 1)
        self.assertEqual(rec, before)

    def test_an_explicit_next_step_is_shown_once_and_does_not_overrule_a_warning(self):
        rec = record(assessment(4, "ai"))
        rec["memo"] = {"next": "確認先に連絡する", "summary": "確認先に連絡する"}
        text = notify.format_detail(5, rec)
        self.assertIn("推奨案: 確認先に連絡する", text)
        self.assertEqual(text.count("確認先に連絡する"), 1)
        rec["memo_unverified"] = ["12月"]
        text = notify.format_detail(5, rec)
        self.assertIn("推奨案: メモの未確認箇所", text)
        self.assertIn("12月", text)

    def test_unavailable_and_missing_information_do_not_invent_an_answer(self):
        rec = record(dict(assessment(None, "human"), status="unavailable"))
        self.assertIn("元の依頼を読み直す", notify.format_detail(2, rec))
        rec = record(assessment(2, "human"))
        rec["memo"] = {"missing": ["復旧時間"]}
        text = notify.format_detail(2, rec)
        self.assertIn("推奨案: 不足情報", text)
        self.assertEqual(text.count("復旧時間"), 1)
        self.assertNotIn("選択肢", text)


class Preferences(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.ap = notify.Approvals(self.out)

    def add(self, status="approved", **fields):
        rec = record(assessment(5, "ai"))
        rec["event"]["text"] = "PRIVATE CONTENT"
        n = self.ap.add(f"case{self.ap.data['next']}", rec)
        item = self.ap.data["items"][str(n)]
        item.update(status=status, posted=True, **fields)
        return item

    def test_only_an_adopted_rule_is_in_the_matching_detail_and_never_executes(self):
        for _ in range(3):
            self.add(redraft_count=1)
        pending = self.add("pending")
        self.ap.save()
        before = (self.out / "approvals.json").read_bytes()
        key = "teams.revise"
        self.assertIn("[候補] " + key, guidance.preferences(self.out))
        self.assertFalse((self.out / "guidance.json").exists())
        self.assertNotIn("個人の判断基準", notify.format_detail(4, pending["record"], out=self.out))
        guidance.set_preference(self.out, key, True)
        self.assertIn("[採用済み] " + key, guidance.preferences(self.out))
        self.assertEqual((self.out / "approvals.json").read_bytes(), before)
        self.assertEqual(json.loads((self.out / "guidance.json").read_text()), [key])
        self.assertNotIn("PRIVATE CONTENT", guidance.preferences(self.out))
        self.assertFalse(guidance.reminder(self.out, dict(pending["record"], severe_guard="Sev1")))
        self.assertFalse(guidance.reminder(self.out / "different", pending["record"]))
        bridge = FakeBridge(["詳細 4"])
        changes = notify.collect(self.out, bridge, send=True)
        self.assertEqual(changes, [{"id": 4, "status": "detail"}])
        self.assertIn("個人の判断基準", bridge.posts[0][0])
        self.assertEqual(notify.Approvals(self.out).data["items"]["4"]["status"], "pending")
        guidance.set_preference(self.out, key, False)
        self.assertFalse(guidance.reminder(self.out, pending["record"]))
        # A damaged current file must not resurrect an old choice from the backup.
        (self.out / "guidance.json").write_text("[", encoding="utf-8")
        self.assertFalse(guidance.reminder(self.out, pending["record"]))
        with self.assertRaises(ValueError):
            guidance.set_preference(self.out, key, True)

    def test_only_stable_patterns_from_real_decisions_are_candidates(self):
        for _ in range(2):
            self.add("rejected")
        self.add("rejected", measurement={"source": "demo"})
        self.add("rejected", key="kimeru.learn:1")
        self.add("held")
        self.ap.save()
        key = "teams.reject"
        with self.assertRaises(ValueError):
            guidance.set_preference(self.out, key, True)
        self.add("rejected")
        self.add("approved")
        self.ap.save()
        self.assertIn("却下 3/4 件", guidance.preferences(self.out))
        with fsutil.exclusive(self.out / "guidance.lock") as held:
            self.assertTrue(held)
            with self.assertRaises(ValueError):
                guidance.set_preference(self.out, key, True)
        self.add("approved")
        self.ap.save()
        self.assertNotIn(key, guidance.preferences(self.out))
        with self.assertRaises(ValueError):
            guidance.set_preference(self.out, key, True)
        self.assertFalse((self.out / "guidance.json").exists())

    def test_one_reminder_per_context_and_no_silent_replacement(self):
        def sample(rejected=False):
            item = self.add("rejected" if rejected else "approved")
            item["record"]["memo"] = {"missing": ["復旧時刻"]}
            item["record"]["actions"][0]["variant"] = "ask_back"

        for _ in range(3):
            sample()
        self.ap.save()
        guidance.set_preference(self.out, "missing.ask", True)
        for _ in range(6):
            sample(rejected=True)
        self.ap.save()
        listing = guidance.preferences(self.out)
        self.assertIn("[候補] missing.reject", listing)
        self.assertIn("[採用済み] missing.ask", listing)
        with self.assertRaises(ValueError):
            guidance.set_preference(self.out, "missing.reject", True)
        guidance.set_preference(self.out, "missing.ask", False)
        guidance.set_preference(self.out, "missing.reject", True)
        self.assertIn("[採用済み] missing.reject", guidance.preferences(self.out))
