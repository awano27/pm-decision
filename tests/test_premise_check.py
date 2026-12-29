"""Shared offline premise examples and explicit, date-limited project tracking."""
from tests import isolate  # noqa: F401
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kimeru import overview, premise_check, projects
from tests.test_waiting_on import ask_back_item, write_items

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/premise_checks.json").read_text(encoding="utf-8"))


class PremiseCheck(unittest.TestCase):
    def test_shared_examples(self):
        self.assertEqual(len(CASES), len({c["id"] for c in CASES}))
        for case in CASES:
            with self.subTest(example=case["id"]):
                result = premise_check.compare(case, case["news"])
                self.assertIs(result["matched"], case["matched"], result)
                self.assertTrue(result["reason"])
                self.assertIs(result["applied"], case.get("applied", False), result)
                if "change" in case:
                    self.assertEqual(result["change"], case["change"])
                if not case["matched"]:
                    self.assertEqual(result["impact"], "")
                    continue
                self.assertTrue(result["premise"] and result["evidence"] and result["impact"])
                self.assertIn(result["premise"], case.get("assumption") or case["content"])
                self.assertIn(result["evidence"], case["news"])
                self.assertIn(case.get("premise", ""), result["premise"])
                self.assertIn(case.get("evidence", ""), result["evidence"])
                for phrase in case.get("impact", []):
                    self.assertIn(phrase, result["impact"])
                for phrase in case.get("forbid", []):
                    self.assertNotIn(phrase, result["impact"])
                self.assertNotRegex(result["impact"], "延期を決定|延期します|延期が確定|公開できません")

    def test_change_is_quoted_from_the_decision_even_with_a_separate_assumption(self):
        decision = {"content": "社内説明会を4月8日の15時に開く", "assumption": "資料の確認を総務が7日までに終える"}
        result = premise_check.compare(decision, "社内説明会は4月9日の10時に変更になりました。")
        self.assertEqual(result["premise"], decision["content"])
        self.assertEqual((result["change"]["before"], result["change"]["after"]), ("4月8日15時", "4月9日10時"))

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for parity checks")
    def test_js_matches_python_including_quotes_and_explanation(self):
        cases = CASES + [
            {"assumption": "部材は火曜に届く", "watch": "部材", "news": "部材は木曜日に届く見込み"},
            {"content": "「移行」は12月5日の予定", "news": "移行を見送ります。"},
            {"content": "", "news": "復旧延期"},
            {"content": "移行を決定", "news": ""},
            {"content": "X" * 5000 + " QA環境は月曜に復旧", "news": "QA環境の復旧は延期です。"},
            {"content": "復旧。" * 5000, "news": "復旧予定。" * 4000},
        ]
        script = premise_check.browser_source((ROOT / "web/premise.js").read_text(encoding="utf-8"))
        script += "\nconst cases = " + json.dumps(cases) + ";\n"
        script += "process.stdout.write(JSON.stringify(cases.map(c => PremiseCheck.compare(c, c.news))));"
        result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        actual = json.loads(result.stdout)
        self.assertEqual(len(actual), len(cases))
        for case, js in zip(cases, actual):
            with self.subTest(example=case.get("id", case["news"])):
                self.assertEqual(js, premise_check.compare(case, case["news"]))


class ProjectTracking(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.now = datetime(2027, 2, 1, 9).astimezone()
        self.item = ask_back_item("approved")
        self.item["record"]["event"]["text"] = "[PJ:Lime] 日程の相談"
        self.item["record"]["at"] = self.now.isoformat()
        self.item["work"] = {"state": "done"}
        write_items(self.out, {"1": self.item})
        self.approvals = self.out / "approvals.json"
        self.notes = self.out / "project-notes.json"
        news = {"graph": "teams_chat", "event_kind": "teams.chat", "event_id": "status-2",
                "at": (self.now + timedelta(hours=3)).isoformat(),
                "event": {"text": "[PJ:Lime] QA環境の復旧は木曜夕方に延期されます。"}}
        (self.out / "decisions.jsonl").write_text(json.dumps(news) + "\n", encoding="utf-8")

    def save(self, hours=0, **kwargs):
        projects.save(self.out, "Lime", 1, now=self.now + timedelta(hours=hours), **kwargs)

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for browser checks")
    def test_browser_reads_what_the_news_says_stays(self):
        stays = {
            "点検は15日に変わりました。報告書の期限は20日のままです。": ["報告書"],
            "搬入は水曜に変わりました。請求書の締め切りは月末のままとします。": ["請求書の締め切り"],
            "発表会は来月に延期です。会場の予約は変更なしです。": ["会場の予約"],
            "説明会は来週に延びました。会場は第2会議室のままではありません。": [],
            "設置は金曜になりました。配線工事の日程は今のままでよいか確認中です。": [],
            "検査は来週に延期です。出荷日は15日のままになるとは限りません。": [],
        }
        script = premise_check.browser_source((ROOT / "web/premise.js").read_text(encoding="utf-8"))
        script += "\nconst news = " + json.dumps(list(stays)) + ";\n"
        script += "process.stdout.write(JSON.stringify(news.map(n => PremiseCheck.unchanged(n))));"
        result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        for (text, expected), actual in zip(stays.items(), json.loads(result.stdout)):
            self.assertEqual(bool(actual), bool(expected), text)
            for name in expected:
                self.assertTrue(any(name in found for found in actual), (text, actual))

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for browser checks")
    def test_browser_tells_whether_two_names_are_one_thing(self):
        one = [("講習会", "講習会の日程"), ("機材の点検", "機材点検"), ("支店の備品の点検", "支店の備品点検"),
               ("支店の備品の点検", "支店備品の点検"), ("倉庫の在庫の確認の会", "倉庫の在庫確認の会"),
               ("本社への報告", "本社の報告"), ("本社への報告", "本社報告"), ("支社からの回答", "支社よりの回答"),
               ("支社への当日の連絡", "支社への連絡")]
        other = [("講習会", "懇親会"), ("講習会", "講習会の懇親会"), ("講習会", "新人の講習会"),
                 ("新人研修の会", "新人の研修会"), ("支店長の会議の資料", "支店の長会議の資料"),
                 ("本社への報告", "本社からの報告"), ("取引先への連絡の確認", "取引先からの連絡確認"),
                 ("支社への当日の連絡", "支社からの当日の連絡"), ("工場への予定の通知", "工場よりの予定の通知")]
        pairs = [(a, b, True) for a, b in one] + [(a, b, False) for a, b in other]
        script = premise_check.browser_source((ROOT / "web/premise.js").read_text(encoding="utf-8"))
        script += "\nconst pairs = " + json.dumps([[a, b] for a, b, _ in pairs]) + ";\n"
        script += "process.stdout.write(JSON.stringify(pairs.map(([a, b]) => "
        script += "[PremiseCheck.sameThing(a, b), PremiseCheck.sameThing(b, a)])));"
        result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        for (a, b, same), actual in zip(pairs, json.loads(result.stdout)):
            self.assertEqual(actual, [same, same], (a, b))

    def test_cli_explicit_tracking_of_completed_case_expires_after_local_day(self):
        before = self.approvals.read_bytes()
        parser = argparse.ArgumentParser()
        projects.add_arguments(parser.add_subparsers(dest="cmd"))
        args = parser.parse_args(["project", "Lime", "--case", "1", "--decision", "木曜に終日テストできれば金曜に公開",
                                  "--assumption", "QA環境は水曜に復旧", "--review-until", "2027-02-04"])
        with patch.object(overview, "_now", return_value=self.now):
            projects.dispatch(self.out, args)
        end = self.now.replace(day=4, hour=23, minute=59, second=59)
        view = projects.render(self.out, now=end)
        for phrase in ("#1", "木曜夕方", "木曜の終日テスト", "QA環境は水曜に復旧"):
            self.assertIn(phrase, view)
        self.assertIn("2027-02-04", projects.render(self.out, "Lime", now=end))
        alert = projects.brief_alert(self.out, now=end)
        self.assertIn("#1", alert)
        self.assertNotIn("木曜夕方", alert)
        after = end + timedelta(seconds=1)
        self.assertIn("該当なし", projects.render(self.out, now=after))
        self.assertEqual("", projects.brief_alert(self.out, now=after))
        self.assertEqual(self.approvals.read_bytes(), before)

    def test_old_note_does_not_reopen_done_work_and_opt_in_is_forward_only(self):
        self.save(assumption="QA環境が水曜に復旧")
        self.assertNotIn("review_until", json.loads(self.notes.read_text(encoding="utf-8"))["1"])
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(hours=4)))
        self.save(4, review_until="2027-02-04")
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(hours=5)))

    def test_extend_pause_restart_and_expire_are_independent_of_work(self):
        self.item["work"]["state"] = "doing"
        write_items(self.out, {"1": self.item})
        self.save(assumption="QA環境が水曜に復旧", review_until="2027-02-01")
        self.save(4, review_until="2027-02-03")
        self.assertIn("木曜夕方", projects.render(self.out, now=self.now + timedelta(hours=26)))
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(days=3)))
        self.save(27, review_until="off")
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(hours=28)))
        self.assertIn("QA環境が水曜に復旧", projects.render(self.out, "Lime", now=self.now + timedelta(hours=28)))
        self.save(29, review_until="2027-02-06")
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(hours=30)))

    def test_restarting_expired_tracking_does_not_resurface_old_information(self):
        self.save(assumption="QA環境が水曜に復旧", review_until="2027-02-01")
        self.save(24, review_until="2027-02-05")
        self.assertIn("該当なし", projects.render(self.out, now=self.now + timedelta(hours=26)))

    def test_bad_dates_no_premise_wrong_revision_and_nonapproved_cases_are_refused(self):
        with self.assertRaises(ValueError):
            self.save(decision="公開", review_until="2027-02-04")
        self.save(assumption="QA環境が水曜に復旧")
        before = self.notes.read_bytes()
        for date in ("2027-01-31", "2027-02-30", "20270204", "2027-2-4", "on", ""):
            with self.subTest(date=date), self.assertRaises(ValueError):
                self.save(review_until=date)
        self.item["revision"] += 1
        write_items(self.out, {"1": self.item})
        with self.assertRaises(ValueError):
            self.save(review_until="2027-02-03")
        self.item["revision"] -= 1
        self.item["status"] = "pending"
        write_items(self.out, {"1": self.item})
        with self.assertRaises(ValueError):
            self.save(review_until="2027-02-03")
        self.assertEqual(before, self.notes.read_bytes())
