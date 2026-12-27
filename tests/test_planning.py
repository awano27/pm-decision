from tests import isolate  # noqa: F401
from tests.test_waiting_on import ask_back_item, write_items
from contextlib import redirect_stdout
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from kimeru import cli, planning, projects


class PlanningTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.now = datetime.now().astimezone().replace(microsecond=0)
        self.items = {}
        for n, proj, state, owner, offset in [
                (1,"Atlas","blocked","田中",0), (2,"Atlas","in_progress","田中",0),
                (3,"Atlas","done","田中",0), (4,"Atlas","in_progress","田中",-1),
                (5,"Atlas","in_progress",None,1), (6,"Orion","in_progress","田中",2),
                (7,"Atlas","pending",None,0), (8,"Atlas","held",None,0)]:
            it = ask_back_item(state if state in ("held","pending") else "approved", eid=f"m{n}")
            it["record"]["at"] = (self.now-timedelta(days=2)).isoformat()
            it["record"]["event"]["text"] = f"[PJ:{proj}] 作業{n}"
            if it["status"] == "approved":
                it["work"] = {"state":state, "owner":owner, "due":str(self.now.date()+timedelta(days=offset))}
            self.items[str(n)] = it
        # Asked earlier today. Before 3:00, three hours ago is the day before, and on a weekday that question is due a reminder.
        asked = max(self.now-timedelta(hours=3), self.now.replace(hour=0, minute=0, second=0))
        self.items["2"]["waiting"] = {"chat_id":self.items["2"]["record"]["event"]["chat_id"],
                                      "since":asked.isoformat()}
        self.items["8"]["held_until"] = (self.now + timedelta(days=2)).replace(tzinfo=None).isoformat()
        write_items(self.out, self.items)
        projects.save(self.out, "Atlas", 1, decision="移行を延期", reason="予算の再確認", now=self.now-timedelta(hours=1))

    def test_filters_workload_and_highlights_shared_date(self):
        text = planning.workload(self.out, "Atlas", self.now)
        self.assertIn("田中　未完了 3 件 / 本日から 7 日以内 2 件 / 期限超過 1 件", text)
        self.assertIn("担当未記録 1 件", text)
        self.assertIn("#1・#2", text)
        self.assertNotIn("#3", text)
        self.assertIn("田中　未完了 4 件", planning.workload(self.out, now=self.now))

    def test_meeting_separates_pending_holds_and_waits(self):
        with patch.dict(os.environ, KIMERU_PROMISES="1"):
            text = planning.meeting(self.out, "Atlas", heading="進捗定例", now=self.now)
        for token in ("進捗定例", "予算の再確認", "移行を延期", "停止理由", "回答待ち", "期限", "超過", "再表示", "#7"):
            self.assertIn(token, text)
        self.assertNotIn("Orion", text)
        self.assertNotIn("#8", text.split("指定日まで保留")[0])
        self.assertNotIn("#3", text.split("決定事項・理由・制約")[0])

    def test_meeting_window_and_cli(self):
        events = []
        for i, age in enumerate((2, 24, 48)):
            events.append({"event_id":str(i), "event_kind":"meeting.item",
                           "at":(self.now-timedelta(days=age)).isoformat(),
                           "event":{"item":f"[PJ:Atlas] 議事録の記録{i}"}})
        (self.out / "decisions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in events), encoding="utf-8")
        since = str(self.now.date()-timedelta(days=25))
        text = planning.meeting(self.out, "Atlas", since=since, now=self.now)
        self.assertIn("議事録の記録1", text)
        self.assertNotIn("議事録の記録2", text)
        with self.assertRaises(ValueError):
            planning.meeting(self.out,"Atlas",since="2999-01-01",now=self.now)
        for cmd in (["meeting","Atlas","--since",since], ["workload"], ["handover","--project","Atlas"]):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(["--out",str(self.out),*cmd]),0)
            self.assertIn("田中",output.getvalue())

    def test_handover_is_offline_markdown_no_overwrite(self):
        self.items["7"]["record"]["event"]["text"] = "[PJ:Atlas] \n![sample](https://example.invalid/test)"
        write_items(self.out, self.items)
        before = (self.out / "approvals.json").read_bytes()
        dest = self.out / "sample.md"
        text = planning.handover(self.out, "Atlas", write=dest, now=self.now)
        self.assertEqual(dest.read_text(encoding="utf-8"), text)
        self.assertTrue(all(line.startswith("    ") for line in text.splitlines() if "example.invalid" in line))
        self.assertIn("予算の再確認", text)
        self.assertNotIn("Orion", text)
        self.assertIn("期限の集中", text)
        with self.assertRaises(ValueError):
            planning.handover(self.out, write=dest)
        with self.assertRaises(ValueError):
            planning.handover(self.out, write=self.out/"approvals.json")
        self.assertEqual((self.out/"approvals.json").read_bytes(), before)
        self.assertEqual(dest.read_text(encoding="utf-8"), text)
