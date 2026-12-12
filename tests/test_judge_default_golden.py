"""R22 golden: the default judge_context=0 keeps earlier chat messages out of the judge's state. The pre-R22 digest is
retained with the later suitability gate bypassed only for that legacy comparison. The current path is checked separately:
it adds suitability questions and a human handoff without altering the original graph questions or unrelated record fields.
Clock-dependent fields (`at`, `measurement`, `perf`) are left out; provenance is checked before removal from the comparison.
No network: the judge is the real Kev class answering from the stub's keywords."""
try:   # isolation from the real state folder, whichever way the tests are started
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from kimeru import ai_suitability, cli
from kimeru.backends import KevBackend, StubBackend
from tests.test_daily import GRAPHS, PBS

NOW = datetime(2026, 10, 12, 3, 0, tzinfo=timezone.utc)
CHAT = "19:synthetic-chat-1@unq.gbl.spaces"
CLOCK = ("at", "measurement", "perf")
GOLDEN = "ac767d1b7dc18498a6e65e034867d2506ca0bf2c512185b18ae57f982cbeade8"   # scenario_digest() at HEAD 776a678, before R22


class RecordingKev(KevBackend):
    """The real Kev class (this PC by default) that records what it is asked."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def ask(self, state, questions):
        self.calls.append([copy.deepcopy(state), copy.deepcopy(questions)])
        return StubBackend().ask(state, questions)


def _event(eid, text, author):
    return {"kind": "teams.chat", "source": "teams", "id": eid, "ts": "2026-10-12T02:59:00+00:00", "chat_id": CHAT,
            "author": author, "mentions_me": True, "text": text}


def _earlier(eid, hours_before, body):
    at = (NOW - timedelta(hours=hours_before)).isoformat(timespec="seconds")
    return {"at": at, "node": "intent", "outcome": "advise",
            "event": {"kind": "teams.chat", "id": eid, "chat_id": CHAT, "author": "Sato", "text": body}}


def scenario_events():
    return [_event("g-1", "至急で判断をお願いします。リリース日を来週に動かしてよいか決めてください", "Sato"),
            _event("g-2", "よろしくお願いします", "Sato"),
            _event("g-3", "本番で決済が通らないと顧客から連絡がありました", "Kato"),
            _event("g-4", "ログイン画面の改修、今どこまで進んでますか？", "Ito")]


def scenario_payload():
    """Record four chat messages after an earlier message of the same chat, excluding clock-dependent fields."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out"
        out.mkdir()
        (out / "decisions.jsonl").write_text(json.dumps(_earlier("g-0", 1, "前の依頼"), ensure_ascii=False) + "\n", encoding="utf-8")
        judge = RecordingKev()
        results = [cli.process(ev, GRAPHS, judge, out, PBS, now=NOW, dedup=True) for ev in scenario_events()]
        rows = [{k: v for k, v in json.loads(line).items() if k not in CLOCK}
                for line in (out / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        payload = {"asked": judge.calls,
                   "results": [[{k: v for k, v in r.items() if k not in CLOCK} for r in rs] for rs in results],
                   "decisions": rows,
                   "processed": (out / "processed.txt").read_text(encoding="utf-8")}
    # Validate provenance separately so the pre-R22 record format remains comparable.
    for result in [r for rs in payload["results"] for r in rs] + payload["decisions"]:
        if "graph" in result:
            assert result.pop("calibration_key").startswith("v1:")
            model = result.get("judge", {}).get("model")
            if model:
                assert result["judge"].pop("model_key") == hashlib.sha256(model.encode("utf-8")).hexdigest()
    return payload


class TestDefaultContextWithSuitability(unittest.TestCase):
    def legacy_payload(self):
        with mock.patch.object(ai_suitability, "apply", side_effect=lambda result, *_args, **_kwargs: result):
            return scenario_payload()

    def test_without_the_later_suitability_gate_the_default_matches_the_legacy_golden(self):
        canonical = json.dumps(self.legacy_payload(), ensure_ascii=False, sort_keys=True, default=str)
        self.assertEqual(hashlib.sha256(canonical.encode("utf-8")).hexdigest(), GOLDEN)

    def test_current_default_adds_only_suitability_handoffs_without_prior_chat_context(self):
        legacy = self.legacy_payload()
        current = scenario_payload()
        assessment_calls = [call for call in current["asked"] if {"ai_context", "ai_suitability"}.intersection(call[1])]
        graph_calls = [call for call in current["asked"] if not {"ai_context", "ai_suitability"}.intersection(call[1])]
        self.assertEqual(graph_calls, legacy["asked"])
        self.assertEqual(current["processed"], legacy["processed"])

        events = {event["id"]: event for event in scenario_events()}
        self.assertEqual([state["id"] for state, _ in assessment_calls], [identifier for identifier in events for _ in range(2)])
        for index, (state, questions) in enumerate(assessment_calls):
            self.assertEqual(state, events[state["id"]])
            expected = ai_suitability.CONTEXT_QUESTIONS if index % 2 == 0 else ai_suitability.DETAIL_QUESTIONS["sufficient"]
            self.assertEqual(questions, expected)

        handoff_fields = {"ai_suitability", "outcome", "needs_human", "review_required", "review_reasons",
                          "notify", "notify_requested", "executed"}
        legacy_records = [r for rs in legacy["results"] for r in rs] + legacy["decisions"]
        current_records = [r for rs in current["results"] for r in rs] + current["decisions"]
        self.assertEqual(len(current_records), len(legacy_records))
        for before, after in zip(legacy_records, current_records):
            with self.subTest(event=after["event"]["id"]):
                if "graph" not in before:  # the earlier message already on disk
                    self.assertEqual(after, before)
                    continue
                self.assertEqual({k: v for k, v in after.items() if k not in handoff_fields},
                                 {k: v for k, v in before.items() if k not in handoff_fields})
                self.assertNotIn("context_used", after)
                self.assertEqual(after["ai_suitability"]["route"], "human")
                self.assertEqual(after["ai_suitability"]["reason_code"], "low_confidence")
                self.assertEqual(after["outcome"], "advise")
                self.assertTrue(after["needs_human"])
                self.assertTrue(after["review_required"])
                self.assertIn(after["ai_suitability"]["reason"], after["review_reasons"])
                self.assertFalse(after["notify"])
                self.assertEqual(after.get("notify_requested", False),
                                 bool(before.get("notify") or before.get("notify_requested")))
                self.assertEqual(after["executed"], [])


if __name__ == "__main__":
    unittest.main()
