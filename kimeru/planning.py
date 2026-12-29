"""Offline meeting notes, workload signals and handover. No guessing owners or writing to ADO."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from . import attention, overview, projects, promises, work


def _owner(item):
    owner = projects.clean((item.get("work") or {}).get("owner"), 80)
    return "" if owner in ("Unknown", "不明", "未設定") else owner


def _start(since, now):
    if not since:
        return now - timedelta(days=7)
    try:
        day = date.fromisoformat(since)
        if day.isoformat() == since and day <= now.date():
            return datetime.combine(day, datetime.min.time()).astimezone()
    except (ValueError, TypeError):
        pass
    raise ValueError("--since は今日以前の日を YYYY-MM-DD で指定してください。")


def _tasks(items, waits, now):
    """Return self actions, questions for others and postponed work in priority order."""
    def order(entry):
        n, it = entry
        return (not attention.recorded_urgent(it.get("record") or {}), overview._due(it) or date.max, int(n))

    decide, check, postponed = [], [], []
    for n, it in sorted(items.items(), key=order):
        if not projects.is_open(it):
            continue
        rec = it.get("record") or {}
        work_info = it.get("work") or {}
        owner = _owner(it) or "担当未記録"
        due = work._day(work_info.get("due"))
        urgent = "【緊急】" if attention.recorded_urgent(rec) else ""
        label = f"{urgent}#{n} {projects.title(it)}　{owner}"
        if due:
            label += f"　期限 {due}" + ("（超過）" if due < now.date() else "")
        until = overview.deferred_until(it, now)
        if until:
            postponed.append(f"{label}　再表示 {until:%m/%d %H:%M}")
        elif it.get("status") in ("pending", "held"):
            decide.append(f"{label}　判断・文面を確認")
        elif n in waits:
            row = waits[n]
            status = ("回答候補を確認" if row.get("candidate") else "催促を検討" if row.get("ready") else "回答待ち")
            check.append(f"{label}　{status}　{projects.clean(row.get('who'))}　{projects.clean(row.get('text'))}")
        elif work_info.get("state") == "blocked":
            check.append(f"{label}　停止理由と再開見込みを確認")
        else:
            next_step = work._next_action(rec)
            check.append(f"{label}　" + ("進捗を確認" if next_step == "Unknown" else projects.clean(next_step)))
    return decide, check, postponed


def _sections(out, name, now, since=None):
    items, notes, rows, now = projects.load(out, name, now)
    start = _start(since, now)
    # Replies often omit the project tag. Use all recorded answer references, scoped by chat and case.
    waits = {}
    if promises.enabled():
        evidence = overview._decisions(out, now) if name else rows
        waits = {str(r["n"]): r for group in promises._followups(items, evidence, now.date()) for r in group}
    decide, check, postponed = _tasks(items, waits, now)
    untracked = [] if promises.enabled() else ["回答待ちの追跡はオフです。"]
    changes = projects.change_lines(items, notes, rows, now)
    risks = overview._risk_lines(out, now, rows, items)
    return [
        (f"{start:%Y-%m-%d %H:%M} 以降の記録", projects.recent(rows, start)),
        ("判断が必要な案件", decide),
        ("確認事項・進行中の作業", check + untracked),
        ("指定日まで保留", postponed),
        ("判断の前提の変更候補", changes),
        ("横断リスク候補（直近 7 日）", risks),
        ("決定事項・理由・制約", projects._decisions(items, notes)),
    ]


def meeting(out, name, since=None, heading=None, now=None):
    now = overview._now(now)
    lines = [f"会議準備　{projects.clean(heading or name)}　対象 {projects._name(name)}　{now:%Y-%m-%d %H:%M} 時点"]
    for label, entries in _sections(out, name, now, since):
        projects._section(lines, label, entries)
    return "\n".join(lines)


def workload(out, name=None, now=None):
    items, _, _, now = projects.load(out, name, now)
    today = now.date()
    end = today + timedelta(days=6)
    work_by_owner = defaultdict(list)
    unassigned = 0
    for n, item in items.items():
        if item.get("status") != "approved" or not projects.is_open(item):
            continue
        owner = _owner(item)
        if not owner:
            unassigned += 1
            continue
        work_by_owner[owner].append((int(n), work._day((item.get("work") or {}).get("due"))))
    lines = [f"担当別の未完了作業　{name or '全プロジェクト'}　{today} 時点",
             "承認済み案件の明示された担当者・期限を集計。件数から実際の負荷は判断できません。"]
    for owner, cases in sorted(work_by_owner.items(), key=lambda row: (-len(row[1]), row[0])):
        days = defaultdict(list)
        for n, due in cases:
            if due:
                days[due].append(n)
        upcoming = sum(len(ids) for day, ids in days.items() if today <= day <= end)
        late = sum(len(ids) for day, ids in days.items() if day < today)
        unknown = sum(due is None for _, due in cases)
        lines.append(f"{owner}　未完了 {len(cases)} 件 / 本日から 7 日以内 {upcoming} 件 / 期限超過 {late} 件 / 期限未記録 {unknown} 件")
        for day, ids in sorted(days.items()):
            if len(ids) >= 2:
                refs = "・".join(f"#{n}" for n in sorted(ids))
                lines.append(f"  期限の集中　{day}　{refs}　担当や日程の調整が必要か確認")
        if upcoming >= 5:
            lines.append("  7 日間に 5 件以上の期限があります。所要時間と優先順を確認してください。")
    lines.append(f"担当未記録 {unassigned} 件（集中の判定から除外）")
    return "\n".join(lines)


def handover(out, name=None, write=None, now=None):
    now = overview._now(now)
    # Indented code prevents stored Markdown/HTML (including remote images) from becoming active on preview.
    lines = ["# 引き継ぎメモ", "", f"    {name or '全プロジェクト'}　{now:%Y-%m-%d %H:%M} 時点",
             "", "業務情報を含みます。共有前に対象と記載内容を確認してください。"]
    sections = _sections(out, name, now)
    sections.append(("担当と期限の集中", workload(out, name, now).splitlines()))
    for heading, entries in sections:
        lines.extend(["", "## " + heading, ""])
        for entry in entries or ["該当なし"]:
            lines.extend("    " + line for line in entry.splitlines())
    text = "\n".join(lines) + "\n"
    if write is not None:
        path = Path(write)
        if path.suffix.lower() != ".md":
            raise ValueError("保存先には .md ファイルを指定してください。")
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(text)
        except FileExistsError:
            raise ValueError("保存先が既にあります。新しいファイル名を指定してください。") from None
    return text
