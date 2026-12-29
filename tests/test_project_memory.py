"""Local PM memory and premise changes, without any remote service."""
from tests import isolate  # noqa: F401
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import io
import json

from kimeru import brief, cli, overview, projects
from kimeru.backends import StubBackend
from tests.test_waiting_on import ask_back_item, write_items


class ProjectMemory(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.at = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
        self.items = {"1": ask_back_item("approved"), "2": ask_back_item(eid="m2")}
        for n, it in self.items.items():
            it["record"]["at"] = (self.at-timedelta(days=1)).isoformat()
            it["record"]["event"]["text"] = "[PJ:Atlas] 変更審査" if n == "1" else "[PJ:別件] 非対象"
        self.commit()

    def commit(self):
        write_items(self.out, self.items)

    def cmd(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            actual = cli.main(["--out", str(self.out), *args])
        self.assertEqual(actual, code, output.getvalue())
        return output.getvalue()

    def add(self, text, hours=1, **extra):
        row = dict(graph="teams_chat", event_id=f"event-{hours}", event_kind="teams.chat",
                   event={"kind": "teams.chat", "text": text}, at=(self.at+timedelta(hours=hours)).isoformat(), **extra)
        with (self.out / "decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row)+"\n")

    def note(self):
        projects.save(self.out, "Atlas", 1, decision="金曜日リリース", reason="工程の合意",
                      assumption="QA環境が水曜日に復旧", constraint="追加予算なし", now=self.at)

    def test_approved_note_bound_to_case_no_approval_or_execution_effect(self):
        ap = self.out / "approvals.json"
        before = ap.read_bytes()
        self.note()
        text = projects.render(self.out, "atlas", self.at)
        for s in ("金曜日リリース", "追加予算なし", "工程の合意", "#1", "本人メモ"):
            self.assertIn(s, text)
        self.assertNotIn("非対象", text)
        self.assertEqual(ap.read_bytes(), before)
        self.items["1"]["revision"] += 1
        self.commit()
        self.assertNotIn("追加予算なし", projects.render(self.out, "Atlas", self.at))
        with self.assertRaises(ValueError):
            self.note()
        self.cmd("project", "Atlas", "--case", "1", "--clear")
        self.assertNotIn("追加予算なし", self.cmd("project", "Atlas"))

    def test_monday_decision_wednesday_change_one_hint_no_content_in_brief(self):
        self.note()
        self.add("[PJ:Atlas] 復旧予定は来週月曜日に変更。", 48)
        now = self.at + timedelta(days=3)
        text = projects.render(self.out, now=now)
        for s in ("#1", "金曜日リリース", "水曜日", "来週月曜日", "Teams"):
            self.assertIn(s, text)
        for small in (overview.evening(self.out, now), brief.build(self.out, StubBackend(), now=now)[0]):
            self.assertIn("前提に変更の可能性", small)
            self.assertNotIn("来週月曜日", small)
            self.assertNotIn("追加予算なし", small)
        self.items["1"]["work"] = {"state": "done"}
        self.commit()
        self.assertIn("該当なし", projects.render(self.out, now=now))

    def test_ambiguous_other_old_unchanged_demo_and_future_are_not_evidence(self):
        self.note()
        self.add("[PJ:Atlas] 復旧延期", -1)
        self.add("[PJ:別件] 復旧延期", 1)
        self.add("[PJ:Atlas][PJ:別件] 復旧延期", 2)
        self.add("[PJ:Atlas] 復旧予定に変更はありません", 3)
        self.add("[PJ:Atlas] 復旧予定は変更ですか？", 4)
        self.add("[PJ:Atlas] 復旧延期", 5, measurement={"source":"demo"})
        self.add("[PJ:Atlas] 復旧延期", 6, measurement={"arrived_at":(self.at-timedelta(days=1)).isoformat()})
        self.add("[PJ:Atlas] 復旧延期", 10)
        self.assertIn("該当なし", projects.render(self.out, now=self.at+timedelta(hours=8)))

    def test_custom_watch_and_date_difference(self):
        projects.save(self.out, "Atlas", 1, assumption="部材が火曜日に届く", watch="部材", now=self.at)
        self.add("[PJ:Atlas] 部材は木曜日に届く見込み", 6)
        self.assertIn("木曜日", projects.render(self.out, now=self.at+timedelta(days=1)))
        projects.save(self.out, "Atlas", 1, reason="日程を再確認", now=self.at+timedelta(hours=8))
        self.assertIn("木曜日", projects.render(self.out, now=self.at+timedelta(days=1)))
        projects.save(self.out, "Atlas", 1, assumption="部材が木曜日に届く", now=self.at+timedelta(hours=9))
        self.assertIn("該当なし", projects.render(self.out, now=self.at+timedelta(days=1)))

    def test_cli_notes_validate_approved_project_and_preserve_corrupt_file(self):
        self.cmd("project", "Atlas", "--decision", "A", code=2)
        self.cmd("project", "Atlas", "--case", "2", "--decision", "A", code=2)
        self.cmd("project", "No", "--case", "1", "--decision", "A", code=2)
        self.cmd("project", "Atlas", "--case", "1", "--decision", "A", "--watch", "QA", code=2)
        self.cmd("project", "Atlas", "--case", "1", "--decision", "公開する")
        self.assertIn("公開する", self.cmd("project", "Atlas"))
        self.assertIn("該当なし", self.cmd("changes"))
        path = self.out / "project-notes.json"
        path.write_text("broken", encoding="utf-8")
        self.cmd("project", "Atlas", "--case", "1", "--decision", "B", code=2)
        self.assertEqual(path.read_bytes(), b"broken")
        self.assertIn("照合できません", overview.evening(self.out, self.at))

    def test_project_from_ado_origin_and_tag_conflict(self):
        rec = self.items["1"]["record"]
        rec.update(event_kind="ado.workitem.created")
        rec["event"]["origin"] = {"project": "開発 A"}
        self.assertEqual(projects.project_of(self.items["1"]), "開発 A")

    def test_explicit_condition_in_approved_record_is_a_hint_only(self):
        case = self.items["1"]
        case["record"]["event"]["text"] = "[PJ:Atlas] QA環境が水曜日に復旧することを前提に、金曜に移行"
        case["measurement"] = {"approval_observed_at": self.at.isoformat()}
        self.commit()
        self.add("[PJ:Atlas] DB環境が復旧延期", 1)
        until = self.at+timedelta(days=2)
        self.assertIn("該当なし", projects.render(self.out, now=until))
        self.add("[PJ:Atlas] QA環境の復旧予定は来週月曜日に変更", 2)
        text = projects.render(self.out, now=until)
        self.assertIn("依頼文からの前提候補", text)
        self.assertIn("来週月曜日", text)
        self.assertNotIn("本人メモ", text)
        self.assertFalse((self.out/"project-notes.json").exists())
        case["status"] = "pending"
        self.commit()
        self.assertIn("該当なし", projects.render(self.out, now=until))
