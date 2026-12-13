"""Integrated offline PM views and end-of-day workflow."""
from tests import isolate  # noqa: F401
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, Mock

from kimeru import cli, daily, overview, report
from kimeru.backends import StubBackend
from tests.test_daily import FakeTeams, GRAPHS, PBS
from tests.test_waiting_on import waiting_item, write_items, ask_back_item


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.now = datetime.now().astimezone().replace(hour=18, minute=0)
        self.at = self.now.isoformat()
        self.env = patch.dict(os.environ, KIMERU_PROMISES="1")
        self.env.start()
        self.addCleanup(self.env.stop)

    def log(self, file, *rows):
        with (self.out / file).open("a", encoding="utf8") as stream:
            for row in rows:
                stream.write(json.dumps({"at": self.at, **row}) + "\n")

    def event(self, kind, eid, **ev):
        return {"graph": kind, "event_kind": kind, "event_id": eid, "event": {"kind": kind, "id": eid, **ev}}

    def run_cli(self, *args, rc=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            result = cli.main(["--out", str(self.out), *args])
        self.assertEqual(result, rc, stream.getvalue())
        return stream.getvalue()

    def test_cross_project_risk_has_traceable_sources_and_no_message_text(self):
        self.log("decisions.jsonl",
                 self.event("teams.chat", "c", text="QA 環境で障害。ADO 4812 PRIVATE"),
                 self.event("ado.workitem.created", 4812, origin={"project": "Infra"}, title="環境復旧"),
                 self.event("meeting.item", "m", item="金曜にリリース予定 #4812"),
                 self.event("ado.workitem.created", 920, origin={"project": "App"}, title="依存先 #4812"),
                 self.event("teams.chat", "x", text="別件で遅延"))
        text = overview.risks(self.out, self.now)
        for fragment in ("1 件", "ADO #4812", "リリース・納期", "Teams", "議事録", "推奨"):
            self.assertIn(fragment, text)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("PRIVATE", overview.evening(self.out, self.now))

    def test_distinct_ado_projects_sharing_a_dependency(self):
        self.log("decisions.jsonl",
                 self.event("ado.workitem.created", 77, origin={"project": "Infra"}, title="移行遅延"),
                 self.event("ado.workitem.created", 88, origin={"project": "App"}, title="リリースは #77 に依存"))
        text = overview.risks(self.out, self.now)
        self.assertIn("ADO #77", text)
        self.assertIn("ADO（infra）", text)
        self.assertIn("ADO（app）", text)

    def test_project_tag_needs_multiple_sources_live_and_specific_signal(self):
        self.log("decisions.jsonl", self.event("meeting.item", "1", item="[PJ:QA] リリース予定"),
                 self.event("meeting.item", "2", item="[PJ:QA] 未解決"),
                 self.event("teams.chat", "3", text="[PJ:Other] 遅延"),
                 dict(self.event("teams.chat", "4", text="[PJ:QA] 遅延"), measurement={"source": "demo"}),
                 dict(self.event("teams.chat", "5", text="[PJ:QA] 障害"), at=(self.now-timedelta(days=8)).isoformat()),
                 dict(self.event("teams.chat", "6", text="[PJ:QA] 障害"), at=(self.now+timedelta(days=1)).isoformat()))
        self.assertIn("0 件", overview.risks(self.out, self.now))
        alert = self.event("monitor.alert", "7", rule="[PJ:qa] 停止中")
        self.log("decisions.jsonl", alert)
        self.assertIn("PJ qa", overview.risks(self.out, self.now))
        write_items(self.out, {"7": {"record": alert, "status": "approved", "work": {"state": "done"}}})
        self.assertIn("0 件", overview.risks(self.out, self.now))

    def test_no_false_alarm_for_resolved_or_ambiguous_work_item_number(self):
        self.log("decisions.jsonl", self.event("teams.chat", "a", text="障害は解消済 #22"),
                 self.event("ado.workitem.created", 22, title="本番移行", origin={"project": "A"}))
        self.assertIn("0 件", overview.risks(self.out, self.now))
        self.log("decisions.jsonl", self.event("teams.chat", "b", text="障害 #22"),
                 self.event("ado.workitem.created", 22, title="本番移行", origin={"project": "B"}))
        self.assertIn("0 件", overview.risks(self.out, self.now))

    def test_evening_separates_decision_send_and_done(self):
        waiting = waiting_item()
        waiting["work"] = {"state": "in_progress", "due": str(self.now.date() - timedelta(days=1))}
        pending = ask_back_item()
        pending["record"]["attn"] = {"urgent": True}
        write_items(self.out, {"1": waiting, "2": pending, "3": dict(ask_back_item("approved"), work={"state": "done"})})
        event = self.event("teams.chat", "1", text="PRIVATE")
        self.log("decisions.jsonl", event, event, dict(event, event_id="2", measurement={"source":"demo"}))
        self.log("approvals.log.jsonl", {"id":1,"status":"approved"}, {"id":3,"status":"approved"})
        self.log("executions.jsonl", {"id":1,"type":"teams.reply","state":"done"},
                 {"id":3,"type":"teams.reply","state":"unknown"})
        self.log("work-state.jsonl", {"case":"3","to":"done","from":"approved"})
        text = overview.evening(self.out, self.now)
        for fragment in ("判断した入力 1 件", "承認・却下 2 件", "返信確認 1 件", "作業完了 1 件",
                         "回答待ち 1 件", "1. 【緊急】#2", "2. 【期限超過】#1", "日報案"):
            self.assertIn(fragment, text)
        self.assertNotIn("PRIVATE", text)

    def test_evening_keeps_all_urgent_and_respects_hold_until(self):
        later = (self.now + timedelta(days=4)).replace(tzinfo=None).isoformat()
        cases = {"1": dict(ask_back_item("held"), held_until=later), "2": ask_back_item()}
        write_items(self.out, cases)
        text = overview.evening(self.out, self.now)
        self.assertIn("次回は「#2", text)
        self.assertIn("指定日まで保留 1 件", text)
        self.assertNotIn("次回は「#1", text)
        write_items(self.out, {"1": cases["1"]})
        held = overview.evening(self.out, self.now)
        self.assertNotIn("から着手", held)
        self.assertNotIn("持ち越しはありません", held)
        self.assertIn("次回は「#1", overview.evening(self.out, self.now + timedelta(days=4)))
        for n in range(3, 8):
            item = ask_back_item()
            item["record"]["attn"] = {"urgent": True}
            cases[str(n)] = item
        cases["3"].update(status="held", held_until=later)
        write_items(self.out, cases)
        text = overview.evening(self.out, self.now)
        for n in range(3, 8):
            self.assertIn(f"【緊急】#{n}", text)
        self.assertIn("次回は「【緊急】#4", text)
        self.assertIn("#2", text)
        self.assertNotIn("次回は「【緊急】#3", text)

    def test_mixed_messages_preserve_positive_urgent_evidence(self):
        self.log("decisions.jsonl", self.event("meeting.item", "meeting", item="[PJ:Alpha] 納期は来週"),
                 dict(self.event("teams.chat", "QA", text="[PJ:Alpha] 前件は解消済、別の障害で停止中"),
                      severe_guard="Sev1"))
        self.assertIn("緊急", overview.risks(self.out, self.now))

    def test_evening_uses_finished_cycle_time_when_clock_is_not_injected(self):
        class Clock(datetime):
            count = 0

            @classmethod
            def now(cls, tz=None):
                cls.count += 1
                hour = 16 if cls.count == 1 else 17
                return datetime(2026, 12, 2, hour, 1).astimezone(tz)

        event = self.event("teams.chat", "clock")
        event["at"] = datetime(2026, 12, 2, 17, 0).astimezone().isoformat()
        self.log("decisions.jsonl", event)
        with patch("kimeru.daily.datetime", Clock):
            daily.cycle(self.out, self.out / "inbox", GRAPHS, StubBackend(), PBS, cli.process,
                        bridge=FakeTeams(), real=True, send=True, brief_hour=23, budget=300)
        self.assertIn("判断した入力 1 件", (self.out / "evening.txt").read_text(encoding="utf8"))

    def test_cycle_generates_only_local_snapshot_after_hours(self):
        bridge = FakeTeams()
        def run(hour, send=True):
            return daily.cycle(self.out, self.out / "inbox", GRAPHS, StubBackend(), PBS, cli.process,
                               bridge=bridge, real=True, send=send, now=self.now.replace(hour=hour),
                               brief_hour=23, budget=300)
        run(16)
        path = self.out / "evening.txt"
        self.assertFalse(path.exists())
        run(17, False)
        self.assertFalse(path.exists())
        run(18)
        self.assertIn("日報案", path.read_text(encoding="utf8"))
        self.assertFalse(bridge.posts)
        self.assertIn("判断モデル  StubBackend", self.run_cli("health"))
        self.run_cli("report", "--hourly-yen", "4800")
        html = (self.out / "report.html").read_text(encoding="utf8")
        for fragment in ("日報案", "稼働状況", "横断リスク候補", "業務効果", "4,800"):
            self.assertIn(fragment, html)

    def test_three_failed_pulls_notice_once_no_contents(self):
        bridge = FakeTeams()
        toast = Mock(return_value="shown")
        with patch("kimeru.pull.pull_teams", side_effect=RuntimeError("PRIVATE")):
            for n in range(4):
                daily.cycle(self.out, self.out / "inbox", GRAPHS, StubBackend(), PBS, cli.process, bridge=bridge,
                            send=True, real=True, now=self.now + timedelta(minutes=n), toaster=toast)
        self.assertEqual(toast.call_count, 1)
        self.assertNotIn("PRIVATE", str(toast.call_args))
        self.assertNotIn("PRIVATE", self.run_cli("health"))
        self.assertIn("未完了", (self.out / "evening.txt").read_text(encoding="utf8"))

    def test_commands_and_explicit_local_mutations(self):
        for name in ("health","risks","impact","evening","preferences","followup"):
            self.assertTrue(self.run_cli(name))
        self.assertEqual(list(self.out.iterdir()), [])
        items = {str(i): ask_back_item("rejected", eid=str(i)) for i in range(1,4)}
        items["4"] = waiting_item()
        write_items(self.out, items)
        self.assertIn("teams.reject", self.run_cli("preferences"))
        self.assertIn("採用", self.run_cli("preferences","--enable","teams.reject"))
        self.assertIn("解除", self.run_cli("preferences","--disable","teams.reject"))
        self.assertIn("受領", self.run_cli("followup","--answered","4"))
        self.run_cli("followup","--answered","4", rc=2)
        self.run_cli("impact","--hourly-yen","nan", rc=2)
        self.assertNotIn("業務の状況", report.build(self.out, GRAPHS, mode="try"))
