"""Read-only quality evidence from local reviews or comparable, manually labelled events.

Scores never include source text. Approval, the final verdict and agreement with
a specific recommended option are different observations.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from . import impact, learn, review, stats, trial


def add_arguments(parser):
    parser.add_argument("--data", type=Path, metavar="AFTER.jsonl", help="正解と判定を記録した評価用 JSONL")
    parser.add_argument("--compare", type=Path, metavar="BEFORE.jsonl", help="同じ入力・正解での変更前の評価用 JSONL")


# Numerator, denominator and unknown count are distinct. For example, a correctly
# suppressed notification is known but is not part of the notification denominator.
_LABELS = {
    "urgent": ("緊急案件の見逃し率", "見逃した入力の重大事象・期限の表現を確認"),
    "notify": ("通知のうち不要だった割合", "通知対象の条件を確認"),
    "draft": ("下書き採用率", "未使用の理由を確認"),
    "edit": ("採用した下書きの修正率", "文面の修正理由を確認"),
    "answer": ("回答を関連付けたうち誤りの割合", "質問と別件の区別を確認"),
    "risk": ("リスク候補のうち対応が必要だった割合", "共通の案件番号と解消情報を確認"),
    "recommendation": ("推奨案と本人の選択の一致率", "選択肢の前提条件を確認"),
}
_HIGHER = {"draft", "risk", "recommendation"}
_LOCAL = {"kev", "clm"}
_FIELDS = {"urgent", "notify", "answer", "risk", "recommendation"}


def _score(rows):
    """Each row is (truth, prediction, explicit draft use). None means unknown."""
    totals = {key: [0, 0, 0] for key in _LABELS}

    def observe(key, known, eligible, hit):
        if not known:
            totals[key][2] += 1
        elif eligible:
            totals[key][0] += int(hit)
            totals[key][1] += 1

    for truth, pred, draft in rows:
        for key in _FIELDS:
            expected, got = truth.get(key), pred.get(key)
            known = expected is not None and got is not None
            if key == "urgent":
                observe(key, known, expected is True, got is False)
            elif key == "notify":
                observe(key, known, got is True, expected is False)
            elif key == "answer":
                observe(key, known, got != "-", got != expected)
            elif key == "risk":
                observe(key, known, got is True, expected is True)
            else:
                observe(key, known, True, expected == got)
        adopted = draft in ("unchanged", "edited")
        observe("draft", draft is not None, True, adopted)
        observe("edit", draft is not None, adopted, draft == "edited")
    return totals


def _rate(counts):
    hits, total, unknown = counts
    value = f"{hits / total:.1%}（{hits}/{total}）" if total else "未計測（対象 0 件）"
    return value + (f"・不明 {unknown} 件" if unknown else "")


def _display(scores, before=None):
    lines, hints = [], []
    for key, (title, hint) in _LABELS.items():
        if key not in scores:
            lines.append(f"{title}　未計測（個別の正解が必要）")
            continue
        current = scores[key]
        hits, denominator, _ = current
        rate = _rate(current)
        if before:
            previous = before[key]
            rate = _rate(previous) + " → " + rate
            if denominator and previous[1]:
                points = (hits / denominator - previous[0] / previous[1]) * 100
                rate += f"（{points:+.1f} ポイント）"
            else:
                rate += "（比較不可）"
        lines.append(f"{title}　{rate}")
        if denominator and (hits < denominator if key in _HIGHER else hits > 0):
            hints.append(hint)
    if hints:
        lines.append("改善の確認点　" + " / ".join(hints))
    lines.append("分母が 5 件未満の割合は参考値です。不明は分母から除きます。")
    return lines


def _label(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip() == value and value.isprintable()


def _valid(values):
    if not isinstance(values, dict) or values.keys() - _FIELDS:
        return False
    return all(v is None or (_label(v) if k in ("answer", "recommendation") else type(v) is bool)
               for k, v in values.items())


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("同じ項目が重複しています。")
    return data


def _read(path):
    rows, judges = {}, set()
    try:
        with Path(path).open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line, object_pairs_hook=_unique)
                if (not isinstance(row, dict) or row.keys() - {"id", "input_sha256", "judge", "truth", "prediction", "draft"}
                        or not _label(row.get("id")) or row["id"] in rows
                        or not isinstance(row.get("input_sha256"), str)
                        or not re.fullmatch("[0-9a-fA-F]{64}", row["input_sha256"])
                        or not _label(row.get("judge")) or row["judge"].casefold() not in _LOCAL | {"manual"}
                        or not _valid(row.get("truth")) or not _valid(row.get("prediction"))
                        or row.get("draft") not in (None, "unchanged", "edited", "unused")):
                    raise ValueError
                judges.add(row["judge"].casefold())
                rows[row["id"]] = row
    except (OSError, ValueError, RecursionError):
        raise ValueError("評価用 JSONL の読み込みに失敗しました。項目・判定元・ID の重複を確認してください。") from None
    if not rows or len(judges) != 1:
        raise ValueError("各ファイルには同じ判定元の評価データを 1 件以上入れてください。")
    return rows


def _identity(row):
    return (row["input_sha256"].lower(), {k: row["truth"].get(k) for k in _FIELDS},
            {k for k in _FIELDS if row["prediction"].get(k) is not None}, row.get("draft") is not None)


def _benchmark(data, compare):
    after = _read(data)
    before = _read(compare) if compare is not None else None
    if before and (after.keys() != before.keys()
                   or any(_identity(row) != _identity(before[key]) for key, row in after.items())):
        raise ValueError("ID、入力の SHA-256、正解、記録された判定項目が一致しないため比較できません。")

    def scores(rows):
        return _score((row["truth"], row["prediction"], row.get("draft")) for row in rows.values())

    title = "評価用データの比較（変更前 → 変更後）" if before else "評価用データの集計"
    lines = [f"{title}　{len(after)} 件", "入力の識別には記載されたハッシュを使います。モデルの実行は行いません。"]
    if any(rows and next(iter(rows.values()))["judge"].casefold() == "manual" for rows in (after, before)):
        lines.append("手動の判定例を含みます。モデルの性能や実運用での精度は評価できません。")
    lines.extend(_display(scores(after), scores(before) if before else None))
    return lines


def _reviews(out, now):
    """Do not count a verdict if its source decision is ambiguous or its judge or time differs."""
    eligible, ambiguous = {}, set()
    for row in review.read_jsonl(Path(out) / "decisions.jsonl"):
        if (not isinstance(row, dict) or not _label(row.get("graph")) or not _label(row.get("node"))
                or type(row.get("event_id")) not in (str, int) or not str(row["event_id"]).strip()):
            continue
        key, at = review.decision_key(row), stats._parse(row.get("at"))
        judge = stats._record_judge_name(row).casefold()
        if (at is None or at > now or judge not in _LOCAL or learn.is_card(row)
                or stats._sample_or_demo_decision(row) or (key in eligible and eligible[key] != (at, judge))):
            ambiguous.add(key)
        else:
            eligible[key] = (at, judge)
    for key in ambiguous:
        eligible.pop(key, None)
    latest = {}
    for row in review.read_jsonl(review.reviews_path()):
        if not isinstance(row, dict) or not _label(row.get("key")) or row["key"] not in eligible:
            continue
        key, at = row["key"], stats._parse(row.get("at"))
        when, judge = eligible[key]
        if (at is None or not when <= at <= now or stats._normalise_judge_name(row.get("judge")).casefold() != judge
                or row.get("verdict") not in ("yes", "no", "wrong", "unknown")):
            continue
        if key not in latest or latest[key][0] <= at:
            latest[key] = at, row["verdict"]
    good = sum(v == "yes" for _, v in latest.values())
    known = sum(v != "unknown" for _, v in latest.values())
    return good, known, len(eligible) - known


def _local(out, now):
    """Review labels and explicit trial observations have separate units; never pool the two."""
    end = now.timestamp()
    cases = {}
    for number, item in stats._approval_items(out).items():
        if not isinstance(item, dict) or stats._sample_or_demo_item(item):
            continue
        rec, timing = item.get("record"), item.get("measurement")
        if (not isinstance(rec, dict) or stats._record_judge_name(rec).casefold() not in _LOCAL
                or not trial.measurement_valid(item, timing, rec.get("measurement")) or timing["source"] != "local"):
            continue
        ready = trial._timestamp(timing.get("ready_at"))
        if ready is not None and 0 <= ready <= end:
            cases[number] = (item["key"], timing["generation"], ready, trial._eligible_draft(rec))
    observed = impact._observations(out, cases, 0, end)
    known = sum(row["outcome"] != "unknown" for row, _ in observed)
    correct = sum(row["outcome"] == "correct" for row, _ in observed)
    case_count = len({key for key, *_ in cases.values()})
    drafts = [row["draft"] for row, eligible in observed if eligible]
    missing = len({key for key, _, _, eligible in cases.values() if eligible}) - len(drafts)
    adopted = sum(d != "unused" for d in drafts)
    verdicts = _reviews(out, now)
    lines = ["判断品質　保存済みの記録（全期間・Kev と CLM）",
             "レビューで正しいとした割合　" + _rate(verdicts),
             "試行で正しいとした割合　" + _rate((correct, known, case_count - known)),
             "レビューは判断ごと、試行は現在の案の案件ごとに最新の本人記録を集計します。"]
    lines.extend(_display({"draft": (adopted, len(drafts), missing),
                           "edit": (drafts.count("edited"), adopted, missing)}))
    if verdicts[0] < verdicts[1] or correct < known:
        lines.append("誤りの記録があります。該当する判断の入力不足と判定経路を確認してください。")
    lines.append("承認は推奨案への同意とみなしません。個別の正解は quality --data で確認できます。")
    return lines


def render(out, args=None, now=None):
    data, compare = getattr(args, "data", None), getattr(args, "compare", None)
    if compare is not None and data is None:
        raise ValueError("--compare と一緒に --data を指定してください。")
    if data is not None:
        return "\n".join(_benchmark(data, compare))
    try:
        return "\n".join(_local(out, (now or datetime.now()).astimezone()))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise ValueError("判断と評価の記録を読み込めません。保存されたファイルを確認してください。") from None
