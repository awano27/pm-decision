"""Monthly evidence uses local dates and explicit case-level observations."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import json
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from kimeru import impact, trial
from tests.test_measurement import record


NOW = datetime(2026, 3, 31, 12).astimezone()


class ImpactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.cases, self.decisions = {}, []

    def add(self, number, day=10, seconds=120, judge="Kev", month=3, source="local", hour=11):
        at = datetime(2026, month, day, hour).astimezone()
        ready = (at - timedelta(seconds=seconds + 15)).isoformat()
        rec = record(source)
        rec.update(event_id=str(number), judge={"name": judge}, at=ready, summary="<script>PRIVATE</script>")
        rec["measurement"]["ready_at"] = ready
        key = f"g:{number}:n"
        timing = dict(rec["measurement"], case_key=key, posting_source="bridge_readback",
                      posted_at=(at - timedelta(seconds=seconds)).isoformat(), approval_observed_at=at.isoformat())
        self.cases[str(number)] = item = dict(key=key, record=rec, measurement=timing, status="approved")
        self.decisions.append(rec)
        return item

    def save(self):
        (self.out / "decisions.jsonl").write_text("".join(json.dumps(d) + "\n" for d in self.decisions), encoding="utf8")
        (self.out / "approvals.json").write_text(json.dumps({"items": self.cases}), encoding="utf8")

    def observe(self, number, before, after, use, day=20):
        args = ["record", "--case", str(number), "--after-minutes", str(after), "--draft", use, "--outcome", "correct"]
        if before is not None:
            args.extend(["--before-minutes", str(before)])
        self.assertEqual(trial.dispatch(args, self.out, print_fn=lambda *_: None,
                                        now=datetime(2026, 3, day, 12).timestamp()), 0)

    def test_only_latest_paired_minutes_not_approval_wait_or_extrapolation(self):
        self.add(1, seconds=60)
        self.add(2, seconds=90)
        self.add(3, seconds=180)
        self.add(4, seconds=180, month=2)
        self.decisions.append(self.decisions[0])
        self.save()
        self.observe(1, 100, 1, "unused", day=19)
        self.observe(1, 20, 5, "edited")
        self.observe(2, 10, 7, "unchanged", day=19)
        self.observe(2, None, 8, "unused")
        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        text = impact.render(self.out, NOW, 6000)
        self.assertIn("処理件数　3 件", text)
        self.assertIn("下書き採用率　50.0%", text)
        self.assertIn("承認待ち中央値　90.0 秒", text)
        self.assertIn("50.0% 短縮", text)
        self.assertIn("確認時間の差　15.0 分 削減", text)
        self.assertIn("推定金額差　1,500 円 削減", text)
        page = impact.html(self.out, NOW, 6000)
        self.assertEqual(page.count("<meter "), 2)
        self.assertIn("1,500 円", page)
        self.assertNotIn("PRIVATE", page + text)
        self.assertNotIn("<script>", page)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.out.iterdir()})

    def test_matched_cutoffs_even_for_shorter_month_and_negative_savings(self):
        self.add(1, seconds=60, month=2)
        self.add(2, seconds=80, month=2, day=28, hour=13)
        self.add(3, seconds=120)
        self.add(4, day=29, seconds=10)
        self.save()
        self.observe(3, 2, 8, "unchanged")
        text = impact.render(self.out, NOW, 1000)
        self.assertIn("承認待ち中央値　65.0 秒", text)
        self.assertIn("100.0% 延長", text)
        self.assertIn("両月 28 日 12:00", text)
        self.assertIn("6.0 分 増加", text)
        self.assertIn("100 円 増加", text)

    def test_synthetic_unattributed_and_stale_evidence_is_not_a_saving(self):
        self.add(1, source="demo")
        self.add(2, judge=" jEv  ")
        self.add(3, judge=" ")
        self.add(4)["record"].update(event_id="999001", event_kind="ado.workitem.created")
        self.add(5)["measurement"]["generation"] = 2
        self.add(6)["delivery_unknown"] = True
        self.add(7)["measurement"]["posting_source"] = "user_confirmation"
        self.add(8, day=31, hour=13)
        self.add(9)["record"]["graph"] = "kimeru.learn"
        self.save()
        for n in range(1, 6):
            self.observe(n, 100, 1, "edited")
        self.observe(6, 100, 1, "edited")
        rows = trial._read(self.out)
        rows["samples"][-1]["proposal_generation"] = 2
        rows["samples"].extend([None, {}, dict(rows["samples"][-1], proposal_generation=1, judge_group="unknown")])
        trial._write(self.out, rows)
        text = impact.render(self.out, NOW, 6000)
        self.assertIn("処理件数　3 件", text)
        self.assertIn("下書き採用率　未計測", text)
        self.assertIn("承認待ち中央値　未計測", text)
        self.assertIn("推定金額差　前後の記録不足", text)

    def test_zero_baseline_absent_hourly_and_invalid_prices(self):
        self.assertIn("比較データ不足", impact.render(self.out, NOW))
        self.assertNotIn("<meter", impact.html(self.out, NOW))
        self.add(1, seconds=0, month=2)
        self.add(2)
        self.save()
        text = impact.render(self.out, NOW)
        self.assertIn("前月 0 秒のため算出不可", text)
        self.assertIn("時間単価未指定", text)
        for invalid in (float("nan"), -1, float("inf"), True, "123"):
            with self.assertRaises(ValueError):
                impact.render(self.out, NOW, invalid)

    def test_damaged_decisions_do_not_look_like_zero_or_break_the_report(self):
        (self.out / "decisions.jsonl").write_bytes(b"\xff")
        self.assertIn("読取不可", impact.html(self.out, NOW))

    def test_january_compares_with_the_previous_year(self):
        now = datetime(2027, 1, 2, 12).astimezone()
        start, common, previous, prior = impact._periods(now)
        self.assertEqual(start, datetime(2027, 1, 1))
        self.assertEqual(common, datetime(2027, 1, 2, 12))
        self.assertEqual(previous, datetime(2026, 12, 1))
        self.assertEqual(prior, datetime(2026, 12, 2, 12))
