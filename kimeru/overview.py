"""Local daily handover. Read existing evidence only and never call a model or a bridge."""
from datetime import date, datetime
from pathlib import Path

from . import attention, autorun, brief, fsutil, hold, learn, plan, promises, risks as risk_scan, stats, work


def _now(now):
    return (now or datetime.now()).astimezone()


def _decisions(out, now):
    rows = autorun._rows(Path(out) / "decisions.jsonl")
    return [r for r in rows if r.get("event_id") is not None and not stats._sample_or_demo_decision(r)
            and (at := stats._parse(r.get("at"))) and at <= now]


def _key(row):
    return (row.get("graph"), str(row.get("event_id")))


def _items(out):
    path = Path(out) / "approvals.json"
    data = fsutil.read_json(path, None)
    if data is None and not path.exists():
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise ValueError("承認記録を読み取れません。")
    return {n: it for n, it in learn.cases(data["items"]).items()
            if n.isdigit() and isinstance(it, dict) and not stats._sample_or_demo_item(it)}


def _risk_lines(out, now, rows, items):
    # A merged decision is history. Only the current open case may contribute a signal.
    closed = set()
    stable = {it.get("key"): it for it in items.values() if it.get("key")}
    for it in items.values():
        if it.get("status") in ("rejected", "expired") or (it.get("work") or {}).get("state") == "done":
            closed.add(_key(it.get("record") or {}))
    for alias in autorun._rows(Path(out) / "merged.jsonl"):
        item = stable.get(alias.get("into"))
        if item:
            record = item.get("record") or {}
            key = (record.get("graph"), str(alias.get("event_id")))
            if key != _key(record):
                closed.add(key)
    for row in rows:
        item = stable.get(f"{row.get('graph')}:{row.get('event_id')}:{row.get('node')}")
        if item and _key(row) != _key(item.get("record") or {}):
            closed.add(_key(row))
    return risk_scan.candidates((r for r in rows if _key(r) not in closed), now)


def risks(out, now=None):
    now = _now(now)
    found = _risk_lines(out, now, _decisions(out, now), _items(out))
    title = f"横断リスク候補（直近 7 日の記録） {len(found)} 件"
    return "\n".join([title, *found] if found else [title, "複数の情報源で条件が一致した記録はありません。"])


def _due(it):
    explicit = work._day((it.get("work") or {}).get("due"))
    if explicit:
        return explicit
    rec = it.get("record") or {}
    at = stats._parse(rec.get("at"))
    if not at:
        return None
    done = work.done_steps(it)
    return min((brief.due_date(at.isoformat(), s["due_level"]) for s in work._steps(it)
                if s.get("due_level") in (0, 1) and s.get("due") != plan.DUE_UNSURE
                and s.get("id") not in done), default=None)


def deferred_until(item, now):
    """The same local clock as hold.resurface, without changing approval state."""
    until = hold._parse(item.get("held_until")) if item.get("status") == "held" else None
    if until and hold._local(until) > hold._local(now):
        return hold._local(until)
    return None


def evening(out, now=None, report=None):
    """Count unique events/cases. An OK, a sent reply and finished work are independent facts."""
    now = _now(now)
    today = now.date()
    out = Path(out)
    items = _items(out)
    rows = _decisions(out, now)

    def this_day(value):
        at = stats._parse(value)
        return at and at <= now and at.astimezone().date() == today

    def cases(file, field, matches):
        return {str(r.get(field)) for r in autorun._rows(out / file)
                if str(r.get(field)) in items and this_day(r.get("at")) and matches(r)}

    judged = {(r.get("event_kind"), str(r["event_id"])) for r in rows if this_day(r.get("at"))}
    decided = cases("approvals.log.jsonl", "id", lambda r: r.get("status") in ("approved", "rejected"))
    replied = cases("executions.jsonl", "id", lambda r: r.get("type") == "teams.reply"
                    and r.get("state") in ("done", "closed"))
    replied.update(n for n, it in items.items() if this_day((it.get("sent_confirmed") or {}).get("at")))
    done = cases("work-state.jsonl", "case", lambda r: r.get("to") == "done" and r.get("from") != "done")
    done = {n for n in done if (items[n].get("work") or {}).get("state") == "done"}
    pending = {n for n, it in items.items() if it.get("status") in ("pending", "held")}
    open_work = {n for n, it in items.items() if it.get("status") == "approved"
                 and (it.get("work") or {}).get("state") != "done"}
    waits = ({str(r["n"]): r for group in promises._followups(items, rows, today) for r in group}
             if promises.enabled() else None)
    priorities = []
    deferred = []
    urgent_holds = []
    overdue = 0
    for n in pending | open_work:
        item = items[n]
        record = item.get("record") or {}
        due = _due(item) if n in open_work else None
        urgent = attention.recorded_urgent(record)
        until = deferred_until(item, now)
        if until:
            deferred.append((until, int(n)))
            if urgent:
                urgent_holds.append((until, int(n)))
            continue
        late = bool(due and due < today)
        overdue += int(late)
        action = ("判断・文面を確認" if n in pending else "回答候補を確認" if waits and waits.get(n, {}).get("candidate")
                  else "回答の有無を確認" if waits and n in waits
                  else "障害要因を確認" if (item.get("work") or {}).get("state") == "blocked" else "進捗を確認")
        kind = risk_scan.SOURCES.get(record.get("event_kind"), "案件")
        label = ("【緊急】" if urgent else "") + ("【期限超過】" if late else "")
        when = f"（期限 {due}）" if due else ""
        priorities.append(((not urgent, not late, due or date.max, n not in pending, int(n)),
                           f"{label}#{n} {kind}　{action}{when}"))
    lines = [f"業務まとめ　{now:%Y-%m-%d %H:%M} 時点（記録分）"]
    if report and (report.get("waiting") or report.get("left_for_next_cycle") or report.get("busy")
                   or report.get("approvals_deferred") or (report.get("perf") or {}).get("invalid_files")
                   or any(str(v).startswith("error:") for v in report.values())):
        lines.append("一部の処理が未完了です。稼働状況も確認してください。")
    answer = f"{len(waits)} 件" if waits is not None else "追跡オフ"
    lines.extend([f"本日　判断した入力 {len(judged)} 件 / 承認・却下 {len(decided)} 件 / 返信確認 {len(replied)} 件 / 作業完了 {len(done)} 件",
                  f"持ち越し　確認待ち {len(pending)} 件 / 承認後の完了未確認 {len(open_work)} 件（期限超過 {overdue} 件） / 回答待ち {answer}",
                  "次の優先事項"])
    priorities.sort()
    limit = sum(not key[0] for key, _ in priorities) + 3
    lines.extend(f"{index}. {text}" for index, (_, text) in enumerate(priorities[:limit], 1))
    if not priorities:
        lines.append("現在着手できる案件はありません。" if deferred else "登録案件に持ち越しはありません。")
    if deferred:
        first, number = min(deferred)
        lines.append(f"指定日まで保留 {len(deferred)} 件（次の再表示 #{number} {first:%m/%d %H:%M}）")
        lines.extend(f"【緊急】#{n}　保留中（再表示 {dt:%m/%d %H:%M}）" for dt, n in sorted(urgent_holds))
    flags = _risk_lines(out, now, rows, items)
    if flags:
        lines.extend([f"横断リスク候補 {len(flags)} 件（全件は kimeru risks）", *flags[:2]])
    from . import projects
    change = projects.alert(out, items, rows, now)
    if change:
        lines.append(change)
    lines.extend(["日報案", f"本日は {len(judged)} 件の入力を処理し、{len(done)} 件の作業完了を記録しました。",
                  f"次回は「{priorities[0][1]}」から着手します。" if priorities else "次回は新着の確認から始めます。"])
    if flags:
        lines.append("複数の情報源で気になる兆候があり、担当者に状況を確認する予定です。")
    return "\n".join(lines)


def save_evening(out, now, report):
    """Refresh one local snapshot at the end of each evening cycle. Do not post or reschedule."""
    path = Path(out) / "evening.txt"
    with fsutil.exclusive(path.with_suffix(".lock")) as held:
        if held:
            fsutil.write_atomic(path, evening(out, now, report) + "\n")
