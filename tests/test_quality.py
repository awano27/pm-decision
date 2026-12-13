"""Local review evidence is separate from manually authored before/after pairs."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import argparse
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from kimeru import quality, review, trial
from tests.test_measurement import record


def event(number, **fields):
    labels = {"urgent": True, "notify": True, "risk": True, "answer": "link-A", "recommendation": "choice-B"}
    row = {"id": f"private-{number}", "judge": "Kev", "input_sha256": f"{number:064x}",
           "truth": labels, "prediction": dict(labels), "draft": "unchanged"}
    return {**row, **fields}


class TestQuality(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.now = datetime(2026, 12, 14, 12).astimezone()
        self.parser = argparse.ArgumentParser()
        quality.add_arguments(self.parser)

    def write(self, name, *rows):
        path = self.out / name
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8-sig" if name.endswith("-data") else "utf-8")
        return path

    def run_quality(self, *flags):
        args = self.parser.parse_args([str(x) for x in flags])
        return quality.render(self.out, args, now=self.now)

    def test_explicit_pairs_show_only_eligible_denominators_and_no_raw_labels(self):
        first, second, third = event(1), event(2, draft="edited"), event(3, draft="unused")
        first["truth"].update(notify=False, risk=False, answer="different", recommendation="C")
        second["prediction"].update(urgent=False, notify=False, risk=False, answer="-")
        third["truth"].update(urgent=False)
        missing = event(4, truth={}, prediction={"risk": True}, draft=None)
        path = self.write("after-data", first, second, third, missing)
        page = self.run_quality("--data", path)
        for label in ("緊急案件の見逃し率　50.0%（1/2）・不明 1 件", "通知のうち不要だった割合　50.0%（1/2）",
                      "下書き採用率　66.7%（2/3）", "採用した下書きの修正率　50.0%（1/2）",
                      "回答を関連付けたうち誤りの割合　50.0%（1/2）", "リスク候補のうち対応が必要だった割合　50.0%（1/2）",
                      "推奨案と本人の選択の一致率　66.7%（2/3）", "改善の確認点", "参考値"):
            self.assertIn(label, page)
        for raw in ("private-", "different", "choice-B", "link-A", first["input_sha256"], path.name):
            self.assertNotIn(raw, page)

    def test_comparison_checks_identical_ids_inputs_truth_and_label_coverage_before_scoring(self):
        path = self.write("after", event(1), event(2))
        first = event(1, judge="manual", draft="unused")
        first["prediction"]["urgent"] = False
        before = self.write("before", event(2, judge="manual"), first)
        page = self.run_quality("--data", path, "--compare", before)
        self.assertIn("手動の判定例", page)
        self.assertIn("緊急案件の見逃し率　50.0%（1/2） → 0.0%（0/2）（-50.0 ポイント）", page)
        self.assertIn("下書き採用率　50.0%（1/2） → 100.0%（2/2）（+50.0 ポイント）", page)
        for bad in [[], [event(3)], [event(1, input_sha256="a" * 64)], [event(1, truth={})],
                    [event(1, prediction={"urgent": None})], [event(1, draft=None)]]:
            before = self.write("before", event(2), *bad)
            with patch.object(quality, "_score", side_effect=AssertionError), self.assertRaises(ValueError):
                self.run_quality("--data", path, "--compare", before)
        with self.assertRaises(ValueError):
            self.run_quality("--compare", path)

    def test_rejects_bad_inputs_without_echoing_them_or_judging_partial_files(self):
        for row in [None, {}, event(2, judge=" jEv "), event(2, judge="Jev"), event(2, judge="unknown"),
                    event(2, judge="CLM"), event(2, judge="StubBackend"), event(2, judge=None),
                    event(2, prediction={"urgent": 1}), event(2, truth={"answer": True}), event(2, message="PRIVATE"),
                    event(2, draft="PRIVATE"), event(2, truth={"wrong_key": True}), event(1), event(2, input_sha256="bad")]:
            with self.assertRaises(ValueError) as error:
                self.run_quality("--data", self.write("private-name", event(1), row))
            self.assertNotIn("private", str(error.exception).lower())
        path = self.out / "private-name"
        for text in ("", "{", '{"id":"a","id":"a"}', "123"):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.run_quality("--data", path)

    def test_comparison_does_not_score_zero_denominators(self):
        row = event(1, truth={"urgent": False}, prediction={"urgent": False}, draft="unused")
        path = self.write("after", row)
        page = self.run_quality("--data", path, "--compare", path)
        self.assertIn("緊急案件の見逃し率　未計測", page)
        self.assertIn("採用した下書きの修正率　未計測", page)
        self.assertIn("比較不可", page)
        self.assertIn("下書き採用率　0.0%（0/1）", page)

    def test_reviews_match_judge_key_time_and_latest_verdict(self):
        start = self.now - timedelta(days=2)
        rows = [dict(record(), event_id=n, at=start.isoformat()) for n in range(1, 8)]
        rows[3]["judge"]["name"] = "Jev"
        rows[4]["measurement"]["source"] = "demo"
        rows[5].pop("judge")
        rows[6].update(event_kind="ado.workitem.created", event_id="999001")
        self.write("decisions.jsonl", *rows, rows[0])
        def verdict(index, answer, minutes=1):
            return review.review_row(rows[index], answer, (start + timedelta(minutes=minutes)).isoformat())
        labels = self.write("labels", *(verdict(i, "yes") for i in [0, 1, 3, 4, 5, 6]),
                            verdict(1, "wrong", 2), verdict(1, "yes"), verdict(0, "wrong", 9000),
                            verdict(2, "wrong", -5), dict(verdict(2, "yes"), judge="CLM"), verdict(2, "unknown"))
        with patch.object(review, "reviews_path", return_value=labels):
            page = self.run_quality()
        self.assertIn("レビューで正しいとした割合　50.0%（1/2）・不明 1 件", page)
        self.assertIn("推奨案と本人の選択の一致率　未計測", page)
        self.assertNotIn("PRIVATE", page)

    def test_local_read_error_does_not_echo_record_contents(self):
        with patch.object(review, "read_jsonl", side_effect=OSError("PRIVATE")):
            with self.assertRaises(ValueError) as error:
                self.run_quality()
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_trial_is_read_only_deduplicated_and_excludes_invalid_sources_and_old_generations(self):
        cases = {}
        for number, source in enumerate(["Kev", "CLM", "unknown", "Jev", "StubBackend", "Kev", "Kev"], 1):
            rec = record("demo" if number == 6 else "local")
            rec["measurement"]["ready_at"] = (self.now - timedelta(days=1)).isoformat()
            rec["judge"]["name"] = source
            rec["event_id"] = str(number)
            key = review.decision_key(rec)
            cases[str(number)] = dict(key=key, record=rec, status="approved",
                                      measurement=dict(rec["measurement"], case_key=key))
        self.write("approvals.json", {"items": cases})
        for n in range(1, 8):
            args = ["record", "--case", str(n), "--after-minutes", "1", "--draft", "edited", "--outcome", "correct"]
            self.assertEqual(trial.dispatch(args, self.out, print_fn=lambda *_: None, now=self.now.timestamp()-100), 0)
        data = trial._read(self.out)
        data["samples"][-1]["proposal_generation"] = 2
        data["samples"].append(dict(data["samples"][0], draft="unused", outcome="unknown", at=self.now.timestamp()))
        trial._write(self.out, data)
        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        page = self.run_quality()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.out.iterdir()})
        self.assertIn("試行で正しいとした割合　100.0%（1/1）・不明 2 件", page)
        self.assertIn("下書き採用率　50.0%（1/2）・不明 1 件", page)
        self.assertIn("採用した下書きの修正率　100.0%（1/1）", page)
        self.assertNotIn("PRIVATE", page)
