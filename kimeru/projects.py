"""Project views use explicit project identifiers and local records, never a model or a write to a remote service."""
import hashlib
import json
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from . import fsutil, link, overview, premise_check, risks, stats


def clean(value, limit=120):
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def normal(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


def _event(record):
    return record["event"] if isinstance(record.get("event"), dict) else {}


def _text(record):
    ev = _event(record)
    return " ".join(str(ev.get(k) or "") for k in link.TEXT_FIELDS).strip()


def project_of(item):
    """Do not infer a project from people, team names, topics or an ambiguous set of tags."""
    rec = item.get("record") or {}
    ev = _event(rec)
    origin = ev.get("origin")
    if (rec.get("event_kind") or ev.get("kind")) == "ado.workitem.created" and isinstance(origin, dict):
        if isinstance(origin.get("project"), str) and origin["project"].strip():
            return clean(origin["project"], 100)
    tags = {normal(m[1]): m[1] for m in risks.TAG.finditer(unicodedata.normalize("NFKC", _text(rec)))}
    return next(iter(tags.values())) if len(tags) == 1 else ""


def title(item):
    rec = item.get("record") or {}
    ev = _event(rec)
    return clean(ev.get("title") or ev.get("item") or ev.get("text") or ev.get("rule")
                 or rec.get("summary") or "件名未記録", 86)


def _binding(item):
    rec = item["record"]
    ident = [item.get("key"), item.get("revision", 1), rec.get("graph"), rec.get("event_id"),
             rec.get("node"), rec.get("at"), (item.get("measurement") or {}).get("generation")]
    return hashlib.sha256(json.dumps(ident, ensure_ascii=False).encode()).hexdigest()


def _read_notes(out):
    path = Path(out) / "project-notes.json"
    if not path.exists() and not path.with_suffix(".json.bak").exists():
        return {}
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
        if (isinstance(notes, dict) and all(k.isdigit() and isinstance(v, dict)
                and all(isinstance(v.get(field), str) for field in ("project", "binding", "at"))
                and stats._parse(v["at"]) and all(isinstance(x, str) for x in v.values())
                for k, v in notes.items())):
            return notes
    except (OSError, ValueError):
        pass
    raise ValueError("project-notes.json を確認してください。読み取れない記録は上書きしません。")


_FIELDS = {"decision": "決定", "reason": "理由", "assumption": "前提", "constraint": "制約", "watch": "注目語",
           "review_until": "見直し期限"}


def _review_date(value):
    if value == "off":
        return None
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    except (TypeError, ValueError):
        pass
    raise ValueError("--review-until は日付（YYYY-MM-DD）または off で指定してください。")


def _explicitly_tracking(note, today):
    until = _review_date(note.get("review_until", "off"))
    return until is not None and today <= until


def save(out, name, number, *, clear=False, now=None, **fields):
    """User-entered notes are separate from source evidence and approval/execution state."""
    name = _name(name)
    n = str(number)
    out = Path(out)
    given = {k: v.strip() for k, v in fields.items() if v is not None}
    if clear and given or not clear and not given:
        raise ValueError("記録する項目か --clear のいずれかを指定してください。")
    for k, v in given.items():
        if k not in _FIELDS or not v or len(v) > 240 or not v.replace("　", " ").isprintable():
            raise ValueError("各項目は 1 行、1〜240 文字で指定してください。")
    with fsutil.exclusive(out / "project-notes.lock") as held:
        if not held:
            raise ValueError("プロジェクトの記録を更新中です。")
        notes = _read_notes(out)
        prev = notes.get(n)
        if prev and normal(prev["project"]) != normal(name):
            raise ValueError("別のプロジェクトに記録済みです。元の記録を確認してください。")
        if clear:
            if not prev:
                raise ValueError("該当する記録はありません。")
            del notes[n]
        else:
            it = overview._items(out).get(n)
            if not it or it.get("status") != "approved" or not (it.get("record") or {}).get("event_id"):
                raise ValueError("承認済み案件の番号を指定してください。")
            explicit = project_of(it)
            if explicit and normal(explicit) != normal(name):
                raise ValueError("案件に記録されたプロジェクトと異なります。")
            if prev and prev["binding"] != _binding(it):
                raise ValueError("案件の版が変わりました。以前のメモを --clear してから記録してください。")
            local = overview._now(now)
            entry = {**(prev or {}), **given, "project": name, "binding": _binding(it),
                     "at": local.isoformat(timespec="seconds")}
            if entry.get("watch") and (not entry.get("assumption") or len(entry["watch"]) < 2
                                       or normal(entry["watch"]) not in normal(entry["assumption"])):
                raise ValueError("--watch は前提に含まれる 2 文字以上の語を指定してください。")
            if "assumption" in given or "watch" in given:
                entry["since"] = entry["at"]
            if "review_until" in given:
                until = _review_date(given["review_until"])
                if not entry.get("assumption"):
                    raise ValueError("見直し期限を指定するには --assumption で前提を記録してください。")
                if until and until < local.date():
                    raise ValueError("見直し期限には本日以降の日付を指定してください。")
                # Starting or resuming is forward-only. Extending a current
                # window must not silently dismiss existing review candidates.
                if until and not _explicitly_tracking(prev or {}, local.date()):
                    entry["since"] = entry["at"]
            notes[n] = entry
        fsutil.write_atomic(out / "project-notes.json", json.dumps(notes, ensure_ascii=False, indent=2) + "\n")
    return f"{name} #{n} のメモを{'解除' if clear else '保存'}しました。承認と送信の状態は変わりません。"


def _name(value):
    if not value or not value.strip() or len(value) > 100 or not value.replace("　", " ").isprintable():
        raise ValueError("プロジェクト名を 1〜100 文字で指定してください。")
    return value.strip()


def notes_for(out, items, now):
    stored = _read_notes(out)
    notes = {}
    for n, item in items.items():
        if item.get("status") != "approved":
            continue
        if n in stored:
            note = stored[n]
            if _binding(item) == note["binding"] and stats._parse(note["at"]) <= now:
                notes[n] = note
            continue
        # A message is not a user-authored decision. Require an explicit premise in
        # the stored excerpt plus the observed approval timestamp, and label its origin.
        approved = stats._parse((item.get("measurement") or {}).get("approval_observed_at"))
        if not approved or approved > now:
            continue
        ev = _event(item.get("record") or {})
        text = risks.TAG.sub("", str(ev.get("text") or ev.get("item") or ev.get("description") or ""))
        premises = re.findall(r"(?:^|[。\n])([^。\n？！?]{2,100}?)を(?:前提|条件)に", text)
        name = project_of(item)
        if len(premises) == 1 and name:
            notes[n] = {"project": name, "assumption": clean(premises[0]), "at": approved.isoformat(),
                        "source": "excerpt"}
    return notes


def membership(items, notes):
    return {n: notes.get(n, {}).get("project") or project_of(it) for n, it in items.items()}


def _matches(items, notes, rows, now):
    """Match only newer observations in the same project. A result is keyed by the approved case."""
    if not notes:
        return {}
    by_project = {}
    for row in rows:
        at = stats._parse(row.get("at"))
        if not at or at > now or stats._sample_or_demo_decision(row):
            continue
        source = risks.SOURCES.get(row.get("event_kind"))
        project = project_of({"record": row})
        if source and project:
            arrived = stats._parse((row.get("measurement") or {}).get("arrived_at"))
            by_project.setdefault(normal(project), []).append((at, arrived, row, source))
    found = {}
    today = now.astimezone().date()
    for n, note in notes.items():
        item = items[n]
        # Existing notes and inferred excerpts still stop with the work.
        active = (_explicitly_tracking(note, today) if "review_until" in note
                  else (item.get("work") or {}).get("state") != "done")
        if not note.get("assumption") or not active:
            continue
        since = stats._parse(note.get("since") or note["at"])
        if not since:
            continue
        decision = dict(note, content=note.get("decision"))
        for at, arrived, row, source in by_project.get(normal(note["project"]), ()):
            if at <= since or (arrived and (arrived <= since or arrived > now)):
                continue
            if overview._key(row) == overview._key(item["record"]):
                continue
            if n in found and found[n]["at"] >= at:
                continue
            ev = _event(row)
            for field in link.TEXT_FIELDS:
                if not ev.get(field):
                    continue
                text = risks.TAG.sub("", str(ev[field]))
                hit = premise_check.compare(decision, text)
                if hit["matched"]:
                    found[n] = {"at": at, "source": source, "evidence": clean(hit["evidence"]),
                                "impact": hit["impact"]}
                    break
    return found


def alert(out, items, rows, now, notes=None):
    """Only case numbers go into the existing brief and daily snapshot."""
    try:
        found = _matches(items, notes_for(out, items, now) if notes is None else notes, rows, now)
    except (ValueError, OSError, TypeError, AttributeError):
        return "判断の前提を照合できません。プロジェクトの記録を確認してください。"
    if not found:
        return ""
    return ("判断の前提に変更の可能性　" + "・".join(f"#{n}" for n in sorted(found, key=int))
            + "（kimeru changes で根拠を確認）")


def brief_alert(out, now=None):
    now = overview._now(now)
    try:
        items = overview._items(out)
        notes = notes_for(out, items, now)
        if not any(note.get("assumption") for note in notes.values()):
            return ""
        return alert(out, items, overview._decisions(out, now), now, notes)
    except (ValueError, TypeError, OSError, AttributeError):
        return "判断の前提を照合できません。記録を確認してください。"


def change_lines(items, notes, rows, now):
    found = _matches(items, notes, rows, now)
    lines = []
    for n in sorted(found, key=lambda i: found[i]["at"], reverse=True):
        hit = found[n]
        note = notes[n]
        source = "依頼文からの前提候補" if note.get("source") == "excerpt" else "記録した前提"
        lines.extend([f"#{n} {note['project']}　{note.get('decision') or title(items[n])}",
                      f"  {source}　{note['assumption']}",
                      f"  新しい情報　{hit['source']} {hit['at'].astimezone():%Y-%m-%d %H:%M}　{hit['evidence']}",
                      f"  {hit['impact']}"])
    return lines


def _section(lines, heading, content):
    lines.extend(["", heading, *(content or ["該当なし"])])


def _decisions(items, notes):
    result = []
    for n, it in items.items():
        if it.get("status") != "approved":
            continue
        note = notes.get(n, {})
        dt = stats._parse((it.get("measurement") or {}).get("approval_observed_at"))
        stamp = f"承認確認 {dt.astimezone():%Y-%m-%d %H:%M}" if dt else "承認時刻未記録"
        result.append(f"#{n} {stamp}　{note.get('decision') or '承認済み案件　' + title(it)}")
        if note.get("source") == "excerpt":
            result.append(f"  依頼文からの前提候補　{note['assumption']}")
        elif note:
            result.append(f"  本人メモ {stats._parse(note['at']).astimezone():%Y-%m-%d %H:%M}")
            for k, label in _FIELDS.items():
                if k not in ("decision", "watch") and note.get(k):
                    value = "照合を停止" if k == "review_until" and note[k] == "off" else note[k]
                    result.append(f"  {label}　{value}")
    return result


def load(out, name=None, now=None):
    now = overview._now(now)
    items = overview._items(out)
    notes = notes_for(out, items, now)
    rows = overview._decisions(out, now)
    if name is not None:
        key = normal(_name(name))
        members = membership(items, notes)
        items = {n: it for n, it in items.items() if normal(members[n]) == key}
        notes = {n: note for n, note in notes.items() if n in items}
        rows = [r for r in rows if normal(project_of({"record": r})) == key]
    return items, notes, rows, now


def recent(rows, start):
    unique = {}
    for r in sorted(rows, key=lambda row: stats._parse(row["at"]), reverse=True):
        at = stats._parse(r["at"])
        if at < start or r.get("event_kind") not in risks.SOURCES:
            continue
        source = risks.SOURCES[r["event_kind"]]
        unique.setdefault((source, str(r.get("event_id"))),
                          f"{at.astimezone():%m/%d %H:%M} {source}　{title({'record': r})}")
    return list(unique.values())


def render(out, name=None, now=None):
    items, notes, rows, now = load(out, name, now)
    if name is None:
        lines = ["判断の前提の変更候補（記録を基にした確認用。承認状態は変わりません）"]
        lines.extend(change_lines(items, notes, rows, now) or ["該当なし"])
        return "\n".join(lines)
    lines = [f"プロジェクト　{name}　{now:%Y-%m-%d %H:%M} 時点"]
    _section(lines, "判断と制約", _decisions(items, notes))
    _section(lines, "前提の変更候補", change_lines(items, notes, rows, now))
    _section(lines, "未解決事項", [f"#{n} {title(it)}" for n, it in items.items() if is_open(it)])
    _section(lines, "直近 7 日の記録", recent(rows, now - timedelta(days=7)))
    return "\n".join(lines)


def is_open(item):
    return (item.get("status") in ("pending", "held", "approved")
            and (item.get("work") or {}).get("state") != "done")


COMMANDS = ("project", "changes", "meeting", "handover", "workload")


def add_arguments(sub):
    notes = sub.add_parser("project", help="プロジェクトの判断、未解決事項と記録を表示")
    notes.add_argument("name", help="プロジェクト名")
    notes.add_argument("--case", type=int, help="本人メモを残す承認済みの案件番号")
    for key, label in _FIELDS.items():
        help_text = ("作業完了後も指定日（YYYY-MM-DD）まで前提を照合。off で停止"
                     if key == "review_until" else label + "を記録")
        notes.add_argument("--" + key.replace("_", "-"), help=help_text)
    notes.add_argument("--clear", action="store_true", help="指定の案件の本人メモを解除")
    sub.add_parser("changes", help="判断の前提と新しい情報を照合して変更候補を表示")
    meeting = sub.add_parser("meeting", help="プロジェクトの会議準備メモを表示")
    meeting.add_argument("name", help="プロジェクト名")
    meeting.add_argument("--since", help="前回の会議日（YYYY-MM-DD）。省略時は直近 7 日")
    meeting.add_argument("--title", help="会議名")
    handover = sub.add_parser("handover", help="引き継ぎ用の Markdown を表示")
    handover.add_argument("--project", help="プロジェクトを限定")
    handover.add_argument("--write", metavar="FILE.md", help="新規の Markdown ファイルにも保存")
    workload = sub.add_parser("workload", help="担当者ごとの未完了作業と期限の集中を確認")
    workload.add_argument("--project", help="プロジェクトを限定")


def dispatch(out, args):
    if args.cmd == "project":
        fields = {key: getattr(args, key) for key in _FIELDS}
        if args.case is not None:
            return save(out, args.name, args.case, clear=args.clear, **fields)
        if args.clear or any(v is not None for v in fields.values()):
            raise ValueError("記録を変更するには --case N が必要です。")
        return render(out, args.name)
    if args.cmd == "changes":
        return render(out)
    from . import planning
    if args.cmd == "meeting":
        return planning.meeting(out, args.name, since=args.since, heading=args.title)
    if args.cmd == "workload":
        return planning.workload(out, args.project)
    return planning.handover(out, args.project, write=args.write)
