"""Local month-to-date evidence. Never extrapolate observed minutes to unmeasured cases."""
from datetime import datetime, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path
from statistics import median

from . import learn, review, stats, trial


def _periods(now):
    # Use local calendar boundaries, including the local UTC offset on each date.
    local = now.astimezone().replace(tzinfo=None)
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last = start - timedelta(days=1)
    common = local.replace(day=min(last.day, local.day))
    prior = common.replace(year=last.year, month=last.month)
    return start, common, last.replace(day=1), prior


def _processed(out, start, end):
    events = set()
    try:
        decisions = review.read_jsonl(Path(out) / "decisions.jsonl")
    except (OSError, UnicodeDecodeError):
        return "読取不可"
    for row in decisions:
        if (not isinstance(row, dict) or learn.is_card(row) or stats._sample_or_demo_decision(row)
                or not stats._performance_judge(stats._record_judge_name(row))):
            continue
        at = trial._timestamp(row.get("at"))
        kind, eid = row.get("event_kind"), row.get("event_id")
        if (at is not None and start <= at <= end and isinstance(kind, str) and kind
                and type(eid) in (str, int) and str(eid).strip()):
            events.add((kind, str(eid)))
    return f"{len(events):,} 件"


def _evidence(out, end):
    """Keep only aggregate inputs from current proposals. Delivery uncertainty is never a zero wait."""
    cases, waits = {}, {}
    for number, item in stats._approval_items(out).items():
        if not isinstance(item, dict) or stats._sample_or_demo_item(item):
            continue
        rec, timing = item.get("record"), item.get("measurement")
        if not isinstance(rec, dict) or not stats._performance_judge(stats._record_judge_name(rec)):
            continue
        if not trial.measurement_valid(item, timing, rec.get("measurement")) or timing["source"] != "local":
            continue
        ready = trial._timestamp(timing.get("ready_at"))
        if ready is not None and 0 <= ready <= end:
            cases[number] = (item["key"], timing["generation"], ready, trial._eligible_draft(rec))
        if (item.get("status") == "approved" and timing.get("posting_source") == "bridge_readback"
                and not item.get("delivery_unknown")):
            seconds = trial._interval(timing, "posted_at", "approval_observed_at", end)
            if seconds is not None:
                waits[item["key"]] = (trial._timestamp(timing["approval_observed_at"]), seconds)
    return cases, list(waits.values())


def _observations(out, cases, start, end):
    """Select the latest valid explicit trial record per case, including a correction without a baseline."""
    latest = {}
    for row in trial._read(out)["samples"]:
        if (not isinstance(row, dict) or type(row.get("case")) is not int or row["case"] < 1
                or row.get("measurement_source") != "local" or row.get("judge_group") != "non_jev"
                or type(row.get("proposal_generation")) is not int or row.get("draft") not in ("unchanged", "edited", "unused")
                or row.get("outcome") not in ("correct", "wrong", "unknown")
                or not trial._finite_nonnegative(row.get("after_minutes"))
                or (row.get("before_minutes") is not None and not trial._finite_nonnegative(row["before_minutes"]))
                or not trial._finite_nonnegative(row.get("at")) or not start <= row["at"] <= end):
            continue
        case = cases.get(str(row["case"]))
        if not case:
            continue
        key, generation, ready, draft = case
        if generation != row["proposal_generation"] or ready > row["at"]:
            continue
        if key not in latest or latest[key][0]["at"] <= row["at"]:
            latest[key] = row, draft
    return list(latest.values())


def _wait(values):
    return f"{median(values):,.1f} 秒" if values else "未計測"


def _change(current, previous):
    if not current or not previous:
        return "比較データ不足"
    base = median(previous)
    if base == 0:
        return "前月 0 秒のため算出不可"
    saving = 100 * (base - median(current)) / base
    if saving == 0:
        return "変化なし"
    return f"{abs(saving):,.1f}% {'短縮' if saving > 0 else '延長'}"


def _difference(value, unit, digits):
    direction = "削減" if value > 0 else "増加" if value < 0 else "変化なし"
    return f"{abs(value):,.{digits}f} {unit} {direction}"


def _values(out, now, hourly_yen):
    if hourly_yen is not None and not trial._finite_nonnegative(hourly_yen):
        raise ValueError("時間単価は 0 以上の有限の金額を入力してください。")
    now = now or datetime.now().astimezone()
    start, common, prev, prior = _periods(now)
    first, end = start.timestamp(), now.timestamp()
    cases, waits = _evidence(out, end)
    observed = _observations(out, cases, first, end)
    drafts = [row for row, draft in observed if draft]
    adopted = sum(row["draft"] != "unused" for row in drafts)
    pairs = [row for row, _ in observed if row["before_minutes"] is not None]
    minutes = sum(Decimal(str(r["before_minutes"])) - Decimal(str(r["after_minutes"])) for r in pairs)
    current = [seconds for at, seconds in waits if first <= at <= end]
    until = common.timestamp() if common.day != now.astimezone().day else end
    recent = [seconds for at, seconds in waits if first <= at <= until]
    previous_start, previous_end = prev.timestamp(), prior.timestamp()
    older = [seconds for at, seconds in waits if previous_start <= at <= previous_end]
    change = _change(recent, older)
    rate = f"{adopted / len(drafts):.1%}" if drafts else "未計測"
    cost = "時間単価未指定"
    if hourly_yen is not None:
        cost = _difference(minutes * Decimal(str(hourly_yen)) / 60, "円", 0) if pairs else "前後の記録不足"
    title = f"業務効果　{start:%Y/%m/%d} 〜 {now.astimezone():%m/%d %H:%M}"
    rows = [
        ("処理件数", _processed(out, first, end), "記録したイベントの重複を除外"),
        ("下書き採用率", rate, f"本人記録 {len(drafts)} 件中 {adopted} 件（修正後の採用を含む）"),
        ("承認待ち中央値", _wait(current), f"投稿確認から承認までの実測 {len(current)} 件"),
        ("前月同期間比", change, f"両月 {common.day} 日 {common:%H:%M} までの中央値"),
        ("確認時間の差", _difference(minutes, "分", 1) if pairs else "前後の記録不足",
         f"本人記録 {len(observed)} 件中 {len(pairs)} 件で導入前と比較"),
        ("推定金額差", cost, f"時間単価 {hourly_yen:,} 円で換算" if hourly_yen is not None else "任意の時間単価で換算"),
    ]
    comparison = [("前月", older), ("当月", recent)]
    return title, rows, comparison


NOTE = ("5 件未満は参考値です。本人記録は当月の案件別の最新分だけを使用し、未計測の案件には換算しません。"
        "承認待ちは作業時間に含めません。Jev、判定元不明、デモ、試行用サンプルは対象外です。")


def render(out, now=None, hourly_yen=None):
    title, rows, comparison = _values(out, now, hourly_yen)
    lines = [title]
    for label, value, note in rows:
        lines.append(f"{label}　{value}　{note}")
        if label == "前月同期間比":
            lines.append("  " + " / ".join(f"{name} {_wait(v)}（{len(v)} 件）" for name, v in comparison))
    return "\n".join([*lines, NOTE])


def html(out, now=None, hourly_yen=None):
    """Static fragment using the local report's responsive tiles, without source content."""
    title, rows, comparison = _values(out, now, hourly_yen)
    parts = [f"<section class='impact'><h2>{escape(title)}</h2><div class='tiles'>"]
    for label, value, note in rows:
        parts.append(f"<div class='tile'><span>{escape(label)}</span><b>{escape(value)}</b><span>{escape(note)}</span></div>")
    parts.append("</div><h3>承認待ちの比較（同期間）</h3>")
    maximum = max([1] + [median(v) for _, v in comparison if v])
    for name, values in comparison:
        bar = f"<meter max='{maximum}' value='{median(values)}' aria-label='{name}の中央値（秒）'></meter>" if values else ""
        parts.append(f"<div>{name} {bar} {_wait(values)}（{len(values)} 件）</div>")
    return "".join([*parts, f"<p class='plan'>{escape(NOTE)}</p></section>"])
