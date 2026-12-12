try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kimeru import brief, notify
from kimeru.backends import StubBackend


def case(n, status="pending", state=None, draft=False):
    record = {"graph": "g", "event_id": str(n), "node": "n", "advice": f"案件 {n}"}
    if draft:
        record["held_reason"] = "draft"
    return {"key": f"g:{n}:n", "status": status, "record": record, "work": {"state": state}}


class BriefOverview(unittest.TestCase):
    def build(self, cases, mark=False):
        items = {str(n): it for n, it in enumerate(cases, 1)}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"KIMERU_POST_KIND_MARK": str(int(mark))}):
            out = Path(d)
            (out / "approvals.json").write_text(json.dumps({"items": items}), encoding="utf-8")
            text, ranked = brief.build(out, StubBackend(), date="2026-12-12")
            self.assertFalse(any(notify.REPLY.match(line.strip()) for line in text.splitlines()))
            return text.splitlines(), ranked

    def test_default_uses_one_waiting_count_and_separates_unrecorded_progress(self):
        lines, ranked = self.build([case(1), case(2, draft=True), case(3, "approved", "in_progress"),
                                    case(4, "approved"), case(5, "approved", "done"), case(6, "rejected")])
        self.assertEqual(lines[:2], ["[kimeru brief 2026-12-12] 今日の進め方",
                                     "確認待ち 2 件 / 承認済み・未完了 1 件 / 進捗未記録 1 件"])
        self.assertEqual(len(ranked), 2)
        self.assertEqual(sum("OK 番号" in line for line in lines), 1)
        self.assertNotIn("下書き", "".join(lines))

    def test_opt_in_splits_waiting_once_before_the_ranked_items(self):
        lines, _ = self.build([case(1), case(2, draft=True), case(3, "approved", "blocked")], mark=True)
        self.assertEqual(lines[1], "判断が必要 1 / 下書きの確認 1 / 承認済み・未完了 1 件")
        self.assertTrue(lines[2].startswith("1. "))
        self.assertEqual(sum("下書きの確認" in line for line in lines), 1)

    def test_human_handoff_is_not_counted_as_a_draft(self):
        item = case(1, draft=True)
        item["record"]["ai_suitability"] = {"level": 4, "route": "human"}
        lines, _ = self.build([item], mark=True)
        self.assertIn("判断が必要 1 / 下書きの確認 0", lines[1])

    def test_only_approved_work_has_no_approval_commands(self):
        lines, _ = self.build([case(1, "approved", "in_progress")])
        self.assertEqual(lines[1], "承認済み・未完了 1 件")
        self.assertNotIn("OK 番号", "".join(lines))

    def test_full_counts_beyond_the_ranking_limit(self):
        cases = [case(n) for n in range(1, brief.MAX_ITEMS + 1)] + [case(brief.MAX_ITEMS + 1, draft=True)]
        lines, ranked = self.build(cases, mark=True)
        self.assertEqual(len(ranked), brief.MAX_ITEMS)
        self.assertIn(f"判断が必要 {brief.MAX_ITEMS} / 下書きの確認 1", lines[1])
        self.assertIn(f"ほか {len(cases) - brief.TOP} 件", lines)
