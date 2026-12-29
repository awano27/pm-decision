"""Read-only review advice. Only an explicit local choice saves a reminder ID."""
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import ai_suitability, attention, fsutil, learn, stats


def review_lines(rec):
    """Explain a recorded assessment without choosing among the writer's options."""
    assessment = rec["ai_suitability"]
    memo = rec.get("memo") or {}
    lines = [ai_suitability.summary(assessment).replace(" — ", "\n適性の判定理由: ", 1)]
    reason = assessment.get("reason_code")
    if reason == "human_authority":
        proposal, decision = "決定権のある人に確認する", "誰の同意を得て進めるか"
    elif reason == "unclear_request":
        proposal, decision = "依頼者に判断の対象を聞き返す", "どこまで引き受けるか"
    elif reason in ("truncated_input", "low_confidence") or assessment.get("status") == "unavailable":
        proposal, decision = "元の依頼を読み直す", "この情報で方針を決められるか"
    elif rec.get("memo_unverified"):
        proposal, decision = "メモの未確認箇所を原文と照合する", "提案を修正する必要があるか"
    elif memo.get("missing"):
        proposal, decision = "不足情報を担当者に確認する", "回答を待つ必要があるか"
    elif len(memo.get("options") or []) >= 2:
        proposal, decision = "選択肢ごとの影響を比較する", "どの案を採用するか（選択肢の番号は比較用）"
    elif assessment.get("route") != "ai":
        proposal, decision = "現場の前提を確認する", "この条件で対応を進められるか"
    else:
        proposal = memo.get("next") or (rec.get("plan") or {}).get("summary") or rec.get("advice")
        proposal = proposal or "元の依頼と承認後の動作を照合する"
        decision = "承認後の動作と対象が意図どおりか"
    lines.append(f"推奨案: {proposal}")
    lines.append(f"あなたが決めること: {decision}")
    # The proposed action is not the policy for a handoff. Keep it as context only.
    seen = [proposal, assessment.get("reason"), memo.get("summary"), *(memo.get("options") or [])]
    next_step = memo.get("next") or (rec.get("plan") or {}).get("summary")
    for name, value in (("判断", rec.get("advice")), ("次の一手", next_step)):
        if value and value not in seen:
            lines.append(f"{name}: {value}")
            seen.append(value)
    return lines


_SOURCES = {"teams.chat": "teams", "ado.workitem.created": "ado",
            "monitor.alert": "alert", "meeting.item": "minutes"}
_SCOPES = {"urgent": "緊急", "authority": "権限の確認が必要", "missing": "情報不足",
           "teams": "Teams", "ado": "ADO", "alert": "監視アラート", "minutes": "議事録"}
_CHOICES = {
    "ask": ("聞き返し案を承認", "先に依頼者への確認が必要か検討する"),
    "revise": ("修正依頼の後で承認", "返信案の表現と約束している内容を見直す"),
    "reject": ("却下", "対応の必要性と担当範囲を確かめる"),
    "approve": ("その他の承認", "承認前に前提と実行対象を照合する"),
}
_KEYS = {f"{scope}.{action}" for scope in _SCOPES for action in _CHOICES}


def _scope(rec):
    if attention.recorded_urgent(rec):
        return "urgent"
    reason = (rec.get("ai_suitability") or {}).get("reason_code")
    if reason == "human_authority":
        return "authority"
    if reason == "missing_local_context" or (rec.get("memo") or {}).get("missing"):
        return "missing"
    return _SOURCES.get(rec.get("event_kind"))


def _candidates(out):
    try:
        data = json.loads((Path(out) / "approvals.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise ValueError("案件の履歴を読み取れません") from None
    if not isinstance(data, dict):
        raise ValueError("案件の履歴を読み取れません")
    counts = defaultdict(Counter)
    for item in learn.cases(data.get("items")).values():
        if not isinstance(item, dict) or item.get("status") not in ("approved", "rejected"):
            continue
        rec = item.get("record") or {}
        if not isinstance(rec, dict) or stats._sample_or_demo_item(item):
            continue
        scope = _scope(rec)
        if not scope:
            continue
        if item["status"] == "rejected":
            action = "reject"
        elif any(a.get("variant") == "ask_back" for a in rec.get("actions", [])):
            action = "ask"
        elif item.get("redraft_count"):
            action = "revise"
        else:
            action = "approve"
        counts[scope][action] += 1
    return {f"{scope}.{action}": f"{_CHOICES[action][0]} {count}/{rows.total()} 件"
            for scope, rows in counts.items() for action, count in rows.items()
            if count >= 3 and 3 * count >= 2 * rows.total()}


def _enabled(out):
    # Never recover a dismissed reminder from a stale backup.
    try:
        keys = json.loads((Path(out) / "guidance.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except ValueError:
        raise ValueError("判断基準の保存ファイルを確認してください") from None
    if not isinstance(keys, list) or any(not isinstance(key, str) or key not in _KEYS for key in keys):
        raise ValueError("判断基準の保存ファイルを確認してください")
    return set(keys)


def _label(key):
    scope, action = key.split(".")
    return f"{_SCOPES[scope]}の案件では、{_CHOICES[action][1]}"


def preferences(out):
    active = _enabled(out)
    suggestions = _candidates(out)
    lines = ["個人の判断基準（詳細での助言のみ）", "同じ条件で 3 件以上、かつ 3 分の 2 以上を占める対応から提案します。"]
    for key in sorted(active | suggestions.keys()):
        status = "採用済み" if key in active else "候補"
        evidence = suggestions.get(key, "現在の履歴では提案条件を満たしていません")
        lines.append(f"[{status}] {key}  {_label(key)}（{evidence}）")
    if not active and not suggestions:
        lines.append("現在の候補・採用済みの基準はありません。")
    return "\n".join(lines)


def set_preference(out, key, enabled):
    if not isinstance(key, str) or key not in _KEYS or not isinstance(enabled, bool):
        raise ValueError("判断基準の一覧で対象のキーを確認してください")
    out = Path(out)
    with fsutil.exclusive(out / "guidance.lock") as held:
        if not held:
            raise ValueError("判断基準を更新中です。後で再試行してください")
        active = _enabled(out)
        if enabled:
            if key not in _candidates(out):
                raise ValueError("現在の候補にない判断基準は採用できません")
            # Keep one explicit choice per condition. A different choice must be removed first.
            if any(k != key and k.split(".")[0] == key.split(".")[0] for k in active):
                raise ValueError("同じ条件の採用済み基準を先に解除してください")
            active.add(key)
        else:
            if key not in active:
                raise ValueError("採用済みの判断基準を指定してください")
            active.remove(key)
        fsutil.write_atomic(out / "guidance.json", json.dumps(sorted(active)) + "\n")
    return f"{'採用' if enabled else '解除'}しました。{_label(key)}"


def reminder(out, rec):
    """No history, free text or executable data crosses the boundary into a Teams detail."""
    try:
        active = _enabled(out)
    except (ValueError, OSError):
        return ""
    if not active:
        return ""
    scope = _scope(rec)
    return next(("個人の判断基準: " + _label(k) for k in active if k.split(".")[0] == scope), "")
