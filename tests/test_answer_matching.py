"""A later message in the same Teams chat need not answer the approved question."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from kimeru import promises
from tests.test_waiting_on import MON, answer_event, graph_time, judge, waiting_item, write_items


QUESTION = "QA環境は何時に復旧しますか？"
ANSWER = "QA環境は15時に復旧予定です。"
AFTER = graph_time(MON + timedelta(hours=1))


@patch.dict(os.environ, {"KIMERU_PROMISES": "1"})
class TestAnswerMatching(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = tmp.name
        self.item = waiting_item()
        self.action = self.item["record"]["actions"][0]
        self.action["text"] = QUESTION
        write_items(self.out, {"3": self.item})

    def test_unrelated_message_does_not_consume_the_real_answer(self):
        other = judge(self.out, answer_event(AFTER, text="会議室が変更になりました。"))
        self.assertNotIn("answers_case", other)
        self.assertFalse(promises.close_waiting(self.out, {"3": self.item}))
        result = judge(self.out, answer_event(graph_time(MON + timedelta(hours=2)), eid="m-22", text=ANSWER),
                       now=MON + timedelta(hours=2, seconds=1))  # Graph timestamp includes fractional seconds.
        self.assertEqual(result["answers_case"], 3)
        self.assertTrue(promises.close_waiting(self.out, {"3": self.item}))

    def test_brief_shows_open_numbers_until_matched_and_ignores_done_work(self):
        write_items(self.out, {"3": self.item, "4": dict(self.item, work={"state": "done"})})
        self.assertEqual(promises.answer_lines(self.out, MON), ["聞き返しの回答待ち 1 件（#3）"])
        result = judge(self.out, answer_event(AFTER, text=ANSWER))
        self.assertEqual(result["answers_case"], 3)
        self.assertEqual(promises.answer_lines(self.out, datetime.fromisoformat(result["at"])), ["返事が来ました: #3"])

    def test_uncertain_replies_leave_the_wait_open(self):
        for text in ("", "了解です", "確認中です", "会議は15時です", "本番環境は15時に復旧予定です。",
                     "QA環境は15時に復旧しますか？", "QA環境は15時に復旧しますか", "QA環境は15時に復旧できません", "QA環境は15時に復旧予定…",
                     "QA環境の復旧会議は15時です", "QA環境の復旧は未定です", "QA環境は15時か16時に復旧します"):
            with self.subTest(text=text):
                self.assertIsNone(promises.answer_for(self.out, answer_event(AFTER, text=text), now=MON + timedelta(hours=2)))

    def test_missing_question_or_incomplete_answer(self):
        for text in ("", None, "復旧見込みと影響範囲を教えてください。", "QA環境は何時に復旧しますか？担当者は？"):
            self.action["text"] = text
            write_items(self.out, {"3": self.item})
            self.assertIsNone(promises.answer_for(self.out, answer_event(AFTER, text=ANSWER), now=MON + timedelta(hours=2)))

    def test_no_tiebreak_by_most_recent_case(self):
        write_items(self.out, {"3": self.item, "4": self.item})
        self.assertIsNone(promises.answer_for(self.out, answer_event(AFTER, text=ANSWER), now=MON + timedelta(hours=2)))

    def test_label_time_requires_a_verified_arrival_window(self):
        ev = answer_event("10:00", text=ANSWER)
        self.assertIsNone(promises.answer_for(self.out, ev, now=MON + timedelta(hours=2)))
        ev["_kimeru"] = {"last_seen_at": (MON + timedelta(minutes=58)).isoformat(),
                         "observed_at": (MON + timedelta(minutes=62)).isoformat()}
        self.assertEqual(judge(self.out, ev)["answers_case"], 3)

    def test_time_variants(self):
        self.action["text"] = "QA環境の復旧見込みを教えてください。"
        write_items(self.out, {"3": self.item})
        ev = answer_event(AFTER, text="ＱＡ環境の復旧は本日１５：３０の予定です。")
        self.assertEqual(promises.answer_for(self.out, ev, now=MON + timedelta(hours=2)), 3)
