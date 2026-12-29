"""Review prompts use the stored suitability decision and never change an approval."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import copy
import os
import unittest
from unittest.mock import patch

from kimeru import notify
from tests.test_ai_suitability_display import assessment, record


class TestNotificationGuidance(unittest.TestCase):
    def test_each_level_names_a_review_step_and_keeps_the_commands(self):
        for level, cue in enumerate(("担当者", "不足している条件", "影響", "依頼内容と照合", "OK の効果"), 1):
            with self.subTest(level=level):
                rec = record(assessment(level, "human" if level < 4 else "ai"))
                original = copy.deepcopy(rec)
                lines = notify.format_post(8, rec).splitlines()
                self.assertTrue(lines[0].startswith("[kimeru #8] "))
                self.assertIn(cue, next(line for line in lines if line.startswith("確認点: ")))
                self.assertEqual(lines[-1], "OK 8 / NG 8 / 保留 8 / 詳細 8")
                self.assertEqual(rec, original)

    def test_high_score_never_overrides_a_human_handoff(self):
        for code, cue in (("human_authority", "決定権"), ("unclear_request", "依頼者"),
                          ("low_confidence", "自分で判断"), ("truncated_input", "元の依頼")):
            with self.subTest(reason=code):
                rec = record(dict(assessment(5, "human", "人が判断"), reason_code=code))
                post = notify.format_post(8, rec)
                self.assertIn(cue, post)
                self.assertNotIn("OK の効果", post)

    def test_missing_material_stays_in_detail_until_enabled(self):
        rec = record(assessment(2, "human"))
        rec["memo"] = {"missing": ["復旧予定", "影響範囲"], "next": "担当者に質問"}
        post = notify.format_post(8, rec)
        self.assertNotIn("復旧予定", post)
        self.assertIn("「詳細 8」で不足情報 2 件", post)
        detail = notify.format_detail(8, rec)
        for text in ("復旧予定", "担当者に質問", rec["advice"]):
            self.assertEqual(detail.count(text), 1)
        with patch.dict(os.environ, KIMERU_POST_REASON="1"):
            self.assertIn("確認点: 復旧予定 / 影響範囲", notify.format_post(8, rec))
            with patch.object(notify.explain, "open_question", return_value="迷った点"):
                self.assertEqual(notify.format_post(8, rec).count("復旧予定"), 1)

    def test_choices_are_only_counted_when_available_and_numbered_in_detail(self):
        rec = record(assessment(3, "human"))
        rec["memo"] = {"options": ["延期する", "対象を限定する"]}
        rec["memo_unverified"] = ["15時"]
        post = notify.format_post(8, rec)
        self.assertIn("「詳細 8」で 2 案を比較", post)
        self.assertNotIn("延期する", post)
        self.assertIn("⚠", post)
        detail = notify.format_detail(8, rec)
        self.assertIn("・選択肢 1　延期する\n・選択肢 2　対象を限定する", detail)
        self.assertIn("15時", detail)

    def test_urgent_label_requires_positive_evidence_and_keeps_the_post_number(self):
        rec = record()
        self.assertIn("【緊急】", notify.format_post(8, dict(rec, severe_guard="severity=Sev1")))
        for attn in (None, {"urgent": False}, {"urgent": "yes"}):
            self.assertNotIn("【緊急】", notify.format_post(8, dict(rec, attn=attn)))
        self.assertTrue(notify.format_post(8, dict(rec, attn={"urgent": True})).startswith("[kimeru #8] 【緊急】"))
