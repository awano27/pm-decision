"""Local evidence for possible cross-source risks. No routing, writes, or model calls."""
import re
import unicodedata
from collections import defaultdict
from datetime import timedelta

from . import attention, link, stats

SOURCES = {"teams.chat": "Teams", "meeting.item": "議事録",
           "ado.workitem.created": "ADO", "monitor.alert": "監視"}
TAG = re.compile(r"\[(?:PJ|Project|プロジェクト)\s*:\s*([\w.-]{1,40})\]", re.I)
BLOCK = re.compile(r"遅延|遅れ|未解決|間に合わ|停止中|未復旧|障害|ブロック|見込み不明|未完了|"
                   r"\b(?:blocked|blocker|delayed|outage|unresolved|overdue)\b", re.I)
RESOLVED = re.compile(r"解消済|復旧済|対応済|解決済|遅延なし|遅れなし|障害なし|問題なし|"
                      r"\b(?:resolved|restored|no delay)\b", re.I)
RELEASE = re.compile(r"リリース|本番移行|納期|公開予定|納品|締切|\b(?:release|go.live|deadline)\b", re.I)


def _signal(row, text):
    ev = row.get("event") or {}
    if str(ev.get("condition")).lower() == "resolved":
        return "解消の記載"
    if attention.recorded_urgent(row):
        return "緊急"
    if RESOLVED.search(text):
        if any(BLOCK.search(part) and not RESOLVED.search(part) for part in re.split(r"[。、「」,;\n]", text)):
            return "遅延・障害の記載"
        return "解消の記載"
    if BLOCK.search(text):
        return "遅延・障害の記載"
    if RELEASE.search(text):
        return "日程の記載"
    return "関連記録"


def candidates(rows, now):
    """Require a shared explicit anchor and distinct sources. No guessed project from a common keyword."""
    recent, known = [], defaultdict(set)
    for row in rows:
        at = stats._parse(row.get("at"))
        kind = row.get("event_kind")
        if not at or not now - timedelta(days=link.DAYS) <= at <= now or kind not in SOURCES:
            continue
        ev = row.get("event")
        if not isinstance(ev, dict):
            continue
        text = unicodedata.normalize("NFKC", " ".join(str(ev.get(k) or "") for k in link.TEXT_FIELDS))
        origin = ev.get("origin") if isinstance(ev.get("origin"), dict) else {}
        source = SOURCES[kind]
        tags = {m[1].casefold() for m in TAG.finditer(text)}
        if kind == "ado.workitem.created":
            project = str(origin.get("project") or "").strip().casefold()
            if project and re.fullmatch(r"[\w.-]{1,40}", project):
                tags.add(project)
                source = f"ADO（{project}）"
            number = str(row.get("event_id"))
            if re.fullmatch(r"[0-9]{1,9}", number):
                known[number].add((str(origin.get("org") or ""), project))
        recent.append((at, row, ev, text, tags, source))
    unique = {key for key, origins in known.items() if len(origins) == 1}
    groups = defaultdict(dict)
    for at, row, ev, text, tags, source in sorted(recent, key=lambda r: r[0]):
        kind = row["event_kind"]
        keys = {"PJ " + tag for tag in tags}
        refs = set(link.refs_of(ev, unique))
        if kind == "ado.workitem.created" and str(row.get("event_id")) in unique:
            refs.add(f"ado:{row['event_id']}")
        keys.update("ADO #" + ref[4:] for ref in refs)
        for key in keys:
            groups[key][(source, str(row.get("event_id")))] = (
                source, at.astimezone(), _signal(row, text), bool(RELEASE.search(text)))
    result = []
    seen = set()
    for key, evidence in sorted(groups.items()):
        identities = frozenset(evidence)
        active = [r for r in evidence.values() if r[2] != "解消の記載"]
        if len({r[0] for r in active}) < 2 or identities in seen:
            continue
        signals = [r for r in active if r[2] in ("緊急", "遅延・障害の記載")]
        if not signals:
            continue
        seen.add(identities)
        # Show one trace per source, prioritising the actual risk over a neutral mention.
        traces = {}
        for source, at, signal, _ in [*active, *signals]:
            traces[source] = f"{source} {at:%m/%d %H:%M}（{signal}）"
        release = any(r[3] for r in active)
        title = "リリース・納期への影響" if release else "作業の停滞・他チームへの影響"
        advice = "担当者に復旧見込みと日程変更の要否を確認" if release else "担当者に現在の状況と依存先を確認"
        if len(active) < len(evidence):
            advice = "解消の記載もあります。現在の状況を確認"
        result.append(f"{key}　{title}の可能性\n  " + " / ".join(traces.values()) + f"\n  推奨　{advice}")
    return result
