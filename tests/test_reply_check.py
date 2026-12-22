"""The offline reply checker must give the same evidence in Python and in a browser."""
from tests import isolate  # noqa: F401
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from kimeru import reply_check, writer

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/reply_checks.json").read_text(encoding="utf-8"))
KINDS = {"target", "certainty", "date", "owner", "condition", "completion", "promise"}


def check(case):
    return reply_check.check(case["source"], case["reply"])


def in_node(cases):
    script = reply_check.browser_source((ROOT / "web/reply.js").read_text(encoding="utf-8"))
    script += "\nconst cases = " + json.dumps(cases) + ";\n"
    script += "process.stdout.write(JSON.stringify(cases.map(c => ReplyCheck.check(c.source, c.reply))));"
    result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=20)
    if result.returncode:
        raise AssertionError(result.stderr[-1500:])
    return json.loads(result.stdout)


class ReplyCheck(unittest.TestCase):
    def test_written_examples(self):
        self.assertEqual(len(CASES), len({c["id"] for c in CASES}))
        for case in CASES:
            with self.subTest(example=case["id"]):
                self.assertLessEqual(set(case["expect"] + case["forbid"]), KINDS)
                self.assertTrue(set(case["expect"]).isdisjoint(case["forbid"]))
                result = check(case)
                kinds = {item["kind"] for item in result["findings"]}
                self.assertLessEqual(set(case["expect"]), kinds, result)
                self.assertTrue(kinds.isdisjoint(case["forbid"]), result)
                if "unknown" in case:
                    self.assertIs(result["unknown"], case["unknown"])
                for item in result["findings"]:
                    self.assertIn(item["source"], case["source"])
                    if not item["reply"]:
                        self.assertIn(item["kind"], ("condition", "owner"))
                        self.assertTrue(item["source"])
                    self.assertIn(item["reply"], case["reply"])
                    self.assertTrue(item["detail"] and item["title"])

    def test_evidence_and_suggestions(self):
        example = next(c for c in CASES if c["id"] == "same-time-new-action")
        result = check(example)
        items = {f["kind"]: f for f in result["findings"]}
        self.assertIn("復旧", items["target"]["source"])
        self.assertIn("リリース", items["target"]["reply"])
        self.assertIn("見込", items["certainty"]["source"])
        self.assertIn("します", items["certainty"]["reply"])
        self.assertEqual([(s["text"], s["commitment"]) for s in result["suggestions"]], [
            ("QA環境は15時に復旧する見込みとのこと、承知しました。", False),
            ("QA環境の復旧を確認後、リリース可否をご連絡します。", True),
        ])
        acknowledgement = result["suggestions"][0]["text"]
        self.assertFalse(reply_check.check(example["source"], acknowledgement)["findings"])
        additions = check(next(c for c in CASES if c["id"] == "unfounded-approval-and-deadline"))
        evidence = {f["kind"]: f for f in additions["findings"]}
        self.assertIn("承認済み", evidence["completion"]["reply"])
        self.assertIn("本日中", evidence["date"]["reply"])
        self.assertIn("対応", evidence["promise"]["reply"])

    def test_daypart_compares_to_daypart(self):
        result = check(next(c for c in CASES if c["id"] == "time-of-day"))
        date = next(f for f in result["findings"] if f["kind"] == "date")
        self.assertEqual((date["source"], date["reply"]), ("午前", "午後"))

    def test_multiple_completions_and_missing_fields(self):
        examples = {c["id"]: c for c in CASES}
        completed = check(examples["multiple-completions"])
        self.assertEqual([f["reply"] for f in completed["findings"]], ["承認済み", "反映済み"])
        for name in ("omitted-owner", "condition-missing"):
            self.assertEqual(check(examples[name])["findings"][0]["reply"], "")

    def test_limits_and_unsolicited_commitment(self):
        many = "、".join(word + "済み" for word in reply_check._TOPICS)
        result = reply_check.check("内容を確認してください。", many)
        self.assertTrue(result["unknown"])
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["findings"]), 12)
        result = reply_check.check("その件、よろしく。", "17時までに送ります。")
        self.assertIn("送ります", [f["reply"] for f in result["findings"]])
        result = reply_check.check("関係者に連絡しますが、QAは午後に復旧する予定です。", "15時に公開します。")
        acknowledgement = result["suggestions"][0]
        self.assertFalse(acknowledgement["commitment"])
        self.assertNotIn("連絡します", acknowledgement["text"])

    def test_conditions_and_inclusions_preserve_evidence(self):
        examples = {c["id"]: c for c in CASES}
        target = check(examples["activity-changed-under-same-condition"])["findings"][0]
        self.assertEqual((target["source"], target["reply"]), ("リリース", "納品"))
        scope = check(examples["excluded-in-original"])["findings"][0]
        self.assertEqual((scope["source"], scope["reply"]),
                         ("請求書の一括出力は対象外です", "請求書の一括出力も含めます"))

    def test_no_writer_or_user_settings_needed(self):
        with patch.object(writer.config, "value", side_effect=AssertionError("settings")), \
             patch.object(writer, "get_writer", side_effect=AssertionError("writer")):
            result = reply_check.check("火曜の見込みです。", "水曜に連絡します。")
            self.assertIn("date", [f["kind"] for f in result["findings"]])

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for parity checks")
    def test_js_has_identical_evidence_and_copy(self):
        extra = [
            {"source": "あ" * 18000 + "。検証環境は9時に復旧の見込みです。", "reply": "9時に公開します。"},
            {"source": "<img src=x onerror=alert(1)>", "reply": "承認済み。<script>example</script>"},
            {"source": "田中さんが明日までに確認します。", "reply": ""},
            {"source": "その件、よろしく。", "reply": "17時までに送ります。"},
            {"source": "内容を確認してください。", "reply": "、".join(w + "済み" for w in reply_check._TOPICS)},
        ]
        cases = CASES + extra
        results = in_node(cases)
        self.assertEqual(len(results), len(cases))
        for case, actual in zip(cases, results):
            with self.subTest(example=case.get("id")):
                self.assertEqual(check(case), actual)
