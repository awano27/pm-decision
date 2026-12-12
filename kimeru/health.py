"""Local daily-cycle health. No probes or message content, including in alerts."""
import json
from datetime import datetime, timedelta
from pathlib import Path

from . import fsutil, learn, notify
from .backends import judge_name


ALERT_AFTER = 3
LABELS = {"pull_teams": "Teams 取込", "pull_ado": "ADO 取込", "pull_alerts": "監視取込",
          "judge": "判断処理", "approvals": "承認読取", "other": "その他の処理"}
STATES = {"ok": "正常", "failed": "異常", "deferred": "延期", "idle": "処理なし",
          "off": "対象外", "unknown": "不明", "empty": "変更なし（読取の有無は不明）"}


def _count(n):
    return n if type(n) is int and n >= 0 else None


def _time(value):
    try:
        return datetime.fromisoformat(value).astimezone()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _snapshot(report, now):
    errors = {k for k, v in report.items() if isinstance(v, str) and v.startswith("error:")}
    waiting = _count(report.get("waiting"))
    left = _count(report.get("left_for_next_cycle", 0))
    judged = _count(report.get("judge"))
    perf = report.get("perf") if isinstance(report.get("perf"), dict) else {}
    if waiting or "waiting" in errors or _count(perf.get("invalid_files")):
        errors.add("judge")
        errors.discard("waiting")
    if report.get("brief_source_incomplete"):
        errors.discard("brief")  # the failing source already has its own status
    if report.get("full_text_delete_failed"):
        errors.add("other")
    if errors - LABELS.keys():
        errors.add("other")
    busy = report.get("busy") if isinstance(report.get("busy"), dict) else {}
    states = {}
    for step in LABELS:
        if step in errors:
            states[step] = "failed"
        elif step in busy or (step == "approvals" and report.get("approvals_deferred")):
            states[step] = "deferred"
        elif step == "approvals" and isinstance(report.get(step), list):
            states[step] = "ok" if report[step] else "empty"
        elif _count(report.get(step)) is not None:
            states[step] = "idle" if step == "judge" and not judged else "ok"
        elif step not in report and step in ("pull_ado", "pull_alerts", "other"):
            states[step] = "off"
        else:
            states[step] = "unknown"
    stopped = report.get("mode") in ("stop", "busy")
    good = not (stopped or busy or errors or report.get("approvals_screen") or report.get("brief_source_incomplete")
                or {"unknown", "deferred"}.intersection(states.values()) or waiting is None)
    calls = _count(perf.get("calls"))
    return {"at": now.isoformat(), "good": good, "states": states, "stopped": stopped,
            "judge": judged, "calls": calls, "waiting": None if stopped else waiting, "left": left}


def record(out, report, now, *, backend, interval, send, toaster):
    """Called only by daily. A broken status file or Windows toast must not stop the cycle."""
    path = Path(out) / "health.json"
    try:
        with fsutil.exclusive(path.with_suffix(".lock")) as held:
            if not held:
                return
            old = fsutil.read_json(path, {})
            if not isinstance(old, dict):
                old = {}
            at = now.astimezone()
            prior = _time(old.get("at"))
            if prior and at < prior:
                return
            snap = _snapshot(report, at)
            name = judge_name(backend)
            snap["backend"] = name if name in ("Kev", "Jev", "CLM", "StubBackend") else None
            snap["interval"] = _count(interval)
            snap["live"] = bool(send)
            last = _time(old.get("last_ok"))
            snap["last_ok"] = snap["at"] if snap["good"] else last.isoformat() if last else None
            previous = _count(old.get("today")) if prior and prior.date() == at.date() else 0
            snap["today"] = (previous or 0) + (snap["judge"] or 0)
            # Count consecutive live failures, with ALERT_AFTER reserved for an
            # announced incident. Failed toasts can be retried on the next cycle.
            counts = old.get("streak") or {}
            snap["streak"] = streak = {}
            due = []
            if send:
                for key, status in snap["states"].items():
                    if status == "failed":
                        n = (_count(counts.get(key)) or 0) + 1
                        streak[key] = min(n, ALERT_AFTER)
                        if n == ALERT_AFTER:
                            due.append(key)
            shown = "off"
            if due and toaster and notify.toast_enabled():
                try:
                    shown = toaster("Kimeru の稼働状況", "・".join(LABELS[k] for k in due)
                                    + f" が {ALERT_AFTER} 回以上連続で異常です。稼働状況を確認してください。")
                except Exception:
                    shown = "off"
            if shown == "off":
                for key in due:
                    streak[key] -= 1
            fsutil.write_atomic(path, json.dumps(snap))
    except (OSError, TypeError, ValueError, AttributeError, OverflowError):
        return


def _legacy(out, now):
    """For an existing install, report only what the retained log still proves."""
    from . import daily
    try:
        rows = daily._tail_rows(out / "daily.log.jsonl")
    except OSError:
        return {}
    latest, last_ok, today = {}, None, 0
    for row in rows:
        if not isinstance(row, dict) or row.get("step") != "cycle" or not isinstance(row.get("report"), dict):
            continue
        at = _time(row.get("at"))
        if not at:
            continue
        latest = _snapshot(row["report"], at)
        if latest["good"]:
            last_ok = latest["at"]
        if at.date() == now.date():
            today += latest["judge"] or 0
        latest.update(last_ok=last_ok, today=today)
    return latest


def render(out, now=None):
    """Read-only. Report the last observation, never a live connection guarantee."""
    out, now = Path(out), (now or datetime.now()).astimezone()
    data = fsutil.read_json(out / "health.json", {})
    if not isinstance(data, dict) or not _time(data.get("at")):
        data = _legacy(out, now)
    at, last = _time(data.get("at")), _time(data.get("last_ok"))
    interval = _count(data.get("interval"))
    expected = at + timedelta(seconds=interval) if at and interval and interval <= 86400 else None
    stamp = lambda t: t.strftime("%Y-%m-%d %H:%M:%S") if t else "不明"
    amount = lambda n: f"{n} 件" if _count(n) is not None else "不明"
    lines = ["Kimeru 稼働状況（直近の記録）", f"最終サイクル  {stamp(at)}"]
    if data.get("live") is False:
        lines.append("直近は送信なしの実行です。")
    if data.get("stopped"):
        lines.append("停止中または他の処理が実行中")
    if expected and now > expected + timedelta(seconds=max(interval, 60)):
        lines.append("更新が遅れています。運転状況を確認してください。")
    states = data.get("states") if isinstance(data.get("states"), dict) else {}
    for key, label in LABELS.items():
        state = states.get(key)
        if key == "other" and state != "failed":
            continue
        lines.append(f"{label}  {STATES.get(str(state), '不明')}")
    backend = data.get("backend")
    if backend in ("Kev", "Jev", "CLM", "StubBackend"):
        status = "呼び出しあり" if _count(data.get("calls")) else "応答未確認"
        if states.get("judge") == "failed":
            status = "判断処理に異常・接続状態は未確認"
        lines.append(f"判断モデル  {backend}（{status}）")
    else:
        lines.append("判断モデル  不明")
    lines.extend([f"最終正常  {stamp(last)}", f"次回目安（継続運転時）  {stamp(expected)}"])
    today = data.get("today") if at and at.date() == now.date() else None
    approvals = fsutil.read_json(out / "approvals.json", {})
    items = approvals.get("items") if isinstance(approvals, dict) else None
    pending = None
    if isinstance(items, dict) and all(isinstance(it, dict) for it in items.values()):
        pending = sum(it.get("status") in ("pending", "held") for it in learn.cases(items).values())
    lines.extend([f"本日の処理（記録分）  {amount(today)}", f"確認待ち（保留を含む）  {amount(pending)}",
                  f"未処理ファイル  {amount(data.get('waiting'))} / 次回繰越  {amount(data.get('left'))}"])
    return "\n".join(lines)
