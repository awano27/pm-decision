"""A possible reply is neither a receipt nor permission to resend an ask-back."""
from tests import isolate  # noqa: F401

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from kimeru import cli, notify, promises
from tests.test_notify import TimelineBridge
from tests.test_waiting_on import (MON, OTHER_CHAT, answer_event, answer_row, graph_time, items_of, judge,
                                   waiting_item, write_decisions, write_items)

QUESTION = "QA環境の復旧は何時ですか？"
MAYBE = "15時に戻せそうです。確認できたらまた連絡します。"
AFTER = graph_time(MON + timedelta(hours=1))
LATER = MON + timedelta(days=2)


@patch.dict(os.environ, {"KIMERU_PROMISES": "1"})
class AnswerReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.item = waiting_item()
        self.item["record"]["actions"][0]["text"] = QUESTION
        write_items(self.out, {"3": self.item})

    def collect(self, lines, send=True):
        bridge = TimelineBridge(lines)
        changes = notify.collect(self.out, bridge, real=True, send=send, now=LATER)
        return changes, [body for body, _ in bridge.posts if body.startswith("[kimeru 回答候補")]

    def card(self):
        judge(self.out, answer_event(AFTER, text=MAYBE))
        changes, posts = self.collect(["R:回答 3"])
        self.assertEqual(changes, [])
        token = items_of(self.out)["3"]["waiting"]["candidate_notice"]
        self.assertEqual(len(posts), 1)
        self.assertIn(f"[kimeru 回答候補 #3 {token}]", posts[0])
        self.assertIn(QUESTION, posts[0])
        self.assertIn(MAYBE, posts[0])
        return f"Q:3:{token}"

    def test_candidate_does_not_close_wait_or_count_as_ready(self):
        before = items_of(self.out)
        answer = judge(self.out, answer_event(AFTER, text=MAYBE))
        self.assertNotIn("answers_case", answer)
        self.assertEqual(answer["answer_candidate"]["case"], 3)
        self.assertEqual(before, items_of(self.out))
        text = promises.followup_text(self.out, LATER)
        self.assertIn("回答候補あり #3", text)
        self.assertIn(MAYBE, text)
        self.assertNotIn("下書き　", text)
        summary = "\n".join(promises.answer_lines(self.out, LATER))
        self.assertIn("回答候補あり　#3", summary)
        self.assertNotIn(MAYBE, summary)
        with self.assertRaisesRegex(ValueError, "再確認候補"):
            promises._mark_wait(self.out, "3", True, LATER)
        self.assertFalse(promises.close_waiting(self.out, before))

    def test_unverified_messages_do_not_block_a_reminder(self):
        event = answer_event(AFTER, text=MAYBE)
        for other in (dict(event, ts="10:00"), dict(event, ts=MON.isoformat()), dict(event, chat_id=OTHER_CHAT),
                      dict(event, ts=(LATER + timedelta(days=1)).isoformat()), dict(event, author="別人"),
                      dict(event, text="会議は15時です。"), dict(event, text="15時に戻せますか？"),
                      dict(event, text="QA環境の復旧会議は15時です。"), dict(event, chat_kind="group"),
                      dict(event, text="15時に戻せそう…"), dict(event, text="15時か16時に戻せそうです。")):
            self.assertEqual(promises.answer_fields(self.out, other, LATER), {})
        write_items(self.out, {"3": self.item, "4": self.item})
        self.assertEqual(promises.answer_fields(self.out, event, LATER), {})
        self.assertIn("下書き　", promises.followup_text(self.out, LATER))

    def test_verified_label_and_uncertain_choice_are_also_reviewable(self):
        event = answer_event("10:00", text=MAYBE)
        arrival = {"arrived_at": AFTER, "arrival_source": "label"}
        self.assertIn("answer_candidate", promises.answer_fields(self.out, event, LATER, arrival=arrival))
        arrival["arrival_source"] = "observed"
        self.assertEqual(promises.answer_fields(self.out, event, LATER, arrival=arrival), {})
        write_items(self.out, {"3": waiting_item()})
        self.assertIn("answer_candidate", promises.answer_fields(self.out, answer_event(AFTER, text="B案が良さそうです。"), LATER))

    def test_even_an_exact_match_requires_a_distinct_received_message_from_the_same_contact(self):
        event = answer_event(AFTER, text="QA環境の復旧は15時予定です。")
        self.assertEqual(promises.answer_fields(self.out, event, LATER)["answers_case"], 3)
        for change in ({"ts": (LATER + timedelta(seconds=1)).isoformat()}, {"id": "m-7"}, {"id": None},
                       {"author": "別人"}, {"author": ""}, {"chat_kind": "self"}, {"chat_kind": "group"},
                       {"mentions_me": True}):
            with self.subTest(change=change):
                self.assertEqual(promises.answer_fields(self.out, dict(event, **change), LATER), {})
        self.item["record"]["event"]["chat_kind"] = "group"
        write_items(self.out, {"3": self.item})
        self.assertEqual(promises.answer_fields(self.out, event, LATER), {})

    def test_review_marker_does_not_reassign_test_approval_replies(self):
        marker = self.card()
        timeline = ["T:3", marker, "R:回答 3", "R:OK 3"]
        self.assertEqual(notify.scoped_timeline({"timeline": timeline}, test=False), [marker, "R:回答 3"])
        self.assertEqual(notify.scoped_timeline({"timeline": timeline}, test=True), ["P:3", "R:OK 3"])
        self.assertEqual(self.collect(timeline), ([{"id": 3, "status": "answer_received"}], []))

    def test_an_older_answer_cannot_silence_a_new_wait_or_hide_its_answer(self):
        original = judge(self.out, answer_event(AFTER, text="QA環境の復旧は15時予定です。"))
        self.assertEqual(original["answer_wait"]["since"], self.item["waiting"]["since"])
        self.assertEqual(original["answer_wait"]["revision"], 1)
        for old, since, revision in ((original, MON, 2), (original, MON + timedelta(minutes=10), 1),
                                     (answer_row(3, MON + timedelta(hours=2)), LATER, 2)):
            self.item["revision"] = revision
            self.item["waiting"]["since"] = since.isoformat(timespec="seconds")
            write_items(self.out, {"3": self.item})
            write_decisions(self.out, [old])
            self.assertIn("#3（", promises.followup_text(self.out, LATER))
            self.assertFalse(promises.close_waiting(self.out, {"3": self.item}))
            fresh = answer_event(graph_time(LATER + timedelta(hours=1)), eid="m-new", text="QA環境の復旧は16時予定です。")
            result = judge(self.out, fresh, now=LATER + timedelta(hours=2))
            self.assertEqual(result["answers_case"], 3)
            self.assertTrue(promises.close_waiting(self.out, items_of(self.out)))

    def test_cli_dismissal_restores_reminder_and_preserves_original_question(self):
        since = datetime.now().astimezone() - timedelta(days=7)
        self.item["waiting"]["since"] = since.isoformat()
        self.item["work"] = {"state": "in_progress", "due": str(since.date())}
        write_items(self.out, {"3": self.item})
        judge(self.out, answer_event(graph_time(since + timedelta(hours=1)), text=MAYBE), now=since + timedelta(days=1))
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(cli.main(["--out", str(self.out), "followup", "--unrelated", "3"]), 0)
        self.assertIn("回答待ちは継続", stream.getvalue())
        saved = items_of(self.out)["3"]
        self.assertEqual(saved["waiting"]["since"], since.isoformat())
        self.assertEqual(saved["work"], self.item["work"])
        with self.assertRaisesRegex(ValueError, "候補"):
            promises.mark_unrelated(self.out, 3)
        draft = promises.followup_text(self.out).split("下書き　")[1]
        self.assertIn(QUESTION, draft)
        self.assertIn(str(since.date()), draft)
        self.assertNotIn(MAYBE, draft)
        self.assertNotIn("リリース", draft)

    def test_clear_answer_takes_precedence_and_revision_ignores_stale_card(self):
        marker = self.card()
        self.item["revision"] = 2
        write_items(self.out, {"3": self.item})
        self.assertNotIn("回答候補", promises.followup_text(self.out, LATER))
        judge(self.out, answer_event(graph_time(MON + timedelta(hours=2)), eid="m-22", text="QA環境の復旧は15時予定です。"), now=LATER)
        self.assertEqual(self.collect([marker, "R:別件 3"]), ([], []))
        self.assertNotIn("waiting", items_of(self.out)["3"])

    def test_only_a_fresh_response_below_this_card_can_end_the_wait(self):
        marker = self.card()
        for trial in (["R:回答 3", marker], ["P:3", "R:回答 3"], ["Q:3:0000000000000000", "R:回答 3"],
                      [marker, "R:回答 4"], [marker, "R:回答 3", "R:別件 3"], [marker, "T:3", "R:回答 3"],
                      [marker, "R:回答 3 コメント"], [marker, "R:OK 3"]):
            self.assertEqual(self.collect(trial), ([], []), trial)
        self.assertEqual(self.collect([marker, "R:回答 3"], send=False), ([], []))
        with patch.dict(os.environ, {"KIMERU_PROMISES": "0"}):
            self.assertEqual(self.collect([marker, "R:回答 3"]), ([], []))
        changes, posts = self.collect([marker, "R:回答　３"])
        self.assertEqual(posts, [])
        self.assertEqual(changes, [{"id": 3, "status": "answer_received"}])
        item = items_of(self.out)["3"]
        self.assertNotIn("waiting", item)
        self.assertNotIn("work", item)
        self.assertEqual(item["status"], "approved")
        self.assertEqual(item["answer_history"][0]["source"], "self_chat")
        self.assertEqual(self.collect([marker, "R:回答 3"]), ([], []))

    def test_dismissing_one_card_cannot_dismiss_the_next(self):
        marker = self.card()
        judge(self.out, answer_event(graph_time(MON + timedelta(hours=2)), eid="m-22", text="16時に戻せそうです。"), now=LATER)
        changes, posts = self.collect([marker, "R:別件 3"])
        self.assertEqual(changes, [{"id": 3, "status": "answer_unrelated"}])
        self.assertEqual(posts, [])
        changes, posts = self.collect([marker, "R:別件 3"])
        self.assertEqual(changes, [])
        self.assertIn("16時", posts[0])
        self.assertEqual(self.collect([marker, "R:回答 3"]), ([], []))
        self.assertIn("waiting", items_of(self.out)["3"])

    def test_no_delayed_card_after_clear_answer_arrives(self):
        judge(self.out, answer_event(AFTER, text=MAYBE))
        bridge = TimelineBridge([])
        bridge.post = lambda text, send: {"ok": False, "typed": False, "sent": False}
        notify.collect(self.out, bridge, real=True, send=True, now=LATER)
        self.assertTrue(notify.Approvals(self.out).data["outbox"])
        judge(self.out, answer_event(graph_time(MON + timedelta(hours=2)), eid="m-22", text="QA環境の復旧は15時予定です。"), now=LATER)
        self.assertEqual(self.collect([]), ([], []))
        self.assertNotIn("waiting", items_of(self.out)["3"])
        self.assertEqual(notify.Approvals(self.out).data["outbox"], [])

    def test_consolidated_draft_has_questions_without_invented_dates(self):
        write_items(self.out, {"3": self.item, "4": waiting_item()})
        draft = promises.followup_text(self.out, LATER).split("下書き　")[1]
        self.assertIn(QUESTION, draft)
        self.assertIn("どの案", draft)
        self.assertNotIn("作業期限", draft)
        self.assertNotIn("リリース", draft)
