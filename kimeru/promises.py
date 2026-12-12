"""約束の台帳 (R18): what the PM promised a chat, and the decisions asked for this week, with the day each falls due (setting promises=1).

The ledger and reminder views are read-only. Explicit manual receipts use the same approval lock as auto-matching.
No model is asked, and nothing here
changes a rank, a subject or a judgment: the only effect on a judgment is needs_human (and its advice) of a status question from a chat
with an overdue promise (status_guard). Three sources:
  (a) an approved reply (teams.reply) whose sentence says a commitment with a deadline ("金曜までに回答します"). The deadline counts
      from the day the PM's OK was observed (measurement.approval_observed_at); an item without that time is left out.
  (b) a decision_later judgment (graphs/teams_chat.json): a request to decide this week (判断依頼（今週中と判定）), counted from its
      decision day and shown until DECISION_SHOW_DAYS after that day. It is not a promise made to anyone, so it is only in the brief.
  (c) a step of an approved item that is due today or this week (due_level <= 1, not 期限要確認), counted as the brief counts it, and
      not a step that 完了 N k marked done (R30, work.done_steps).
An (a) or (c) promise is closed when the item's work is done, and it is left out PROMISE_KEEP_DAYS after its day (no reply closes it).
Where it shows (promises=1 only): the morning brief's 約束 section, the end of the arrow line of a new post from the same chat, 詳細 N
(the chat's open promises of a and c). With promises=0 nothing here is read.
"""
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import attention, brief, config, fsutil, memory, plan, work

PROMISE_KEEP_DAYS = 7       # an (a) or (c) promise is shown this many days after its day, then left out
DECISION_SHOW_DAYS = 2      # a (b) decision is shown until this many days after its day (the brief drops it on that day)
URGENCY_BAND = (0.5, 1.5)   # decision_later: the urgency score in [0.5, 1.5) (0 = no deadline, 1 = this week, 2 = today)
SHOW_MAX = 5                # lines of the brief's 約束 section
DETAIL_MAX = 3              # lines of 「この相手の約束」 in 詳細 N
NOTE_MAX = 60               # the note at the end of an arrow line
LABEL_MAX = 20              # a promise's label (the words of the reply, cut)
DECISION_LABEL = "判断依頼（今週中と判定）"
ADVICE = "期限を過ぎた約束がある相手からの状況確認"
WEEKDAYS = "月火水木金土日"

# The PM's own commitment: a verb in the polite form (回答します, 返信いたします, 報告致します, 送ります), not a question (ますか).
COMMIT = re.compile(r"(?P<stem>回答|返信|返答|連絡|報告|共有|確認|対応|判断|送付|提出|完了|修正|お知らせ|ご連絡|ご報告|ご回答|お返事"
                    r"|検討|実施|送信|返|送)(?:いた|致)?(?:し|り)ます(?!か)")
MEETING = re.compile(r"会議|打合せ|MTG")       # a sentence about a meeting is not a promise of the PM's
SENTENCE_END = re.compile(r"[。！？!?\r\n；;]")


def _ymd(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _friday(day):
    """今週中: the Friday of the day's week, the day itself on a weekend (the same rule as brief.due_date with due_level 1)."""
    return day + timedelta(days=max(0, 4 - day.weekday()))


def _monday(day):
    return day - timedelta(days=day.weekday())


def _weekday_deadline(m, day):
    i = WEEKDAYS.index(m.group("wd"))
    wk = m.group("wk") or ""
    if wk.startswith("来週"):
        return _monday(day) + timedelta(days=7 + i)
    if wk.startswith("今週"):
        return _monday(day) + timedelta(days=i)
    if re.search("今週|来週|今月|来月", m.string):   # 「来週の件、金曜までに」: the week of the 金曜 is not said, so no date (a safe miss)
        return None
    return day + timedelta(days=(i - day.weekday()) % 7)   # a bare weekday: the next one on or after the day


def _month_day_deadline(m, day):
    due = _ymd(day.year, int(m.group("m")), int(m.group("d")))
    if due is not None and due < day:
        due = _ymd(day.year + 1, int(m.group("m")), int(m.group("d")))
    return due


def _day_deadline(m, day):
    """「5日まで」: the 5th of this month, or of the next month when that day has passed."""
    n = int(m.group("d"))
    due = _ymd(day.year, day.month, n)
    if due is not None and due < day:
        year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
        due = _ymd(year, month, n)
    return due


DEADLINES = (
    (re.compile(r"本日中|今日中"), lambda m, day: day),
    (re.compile(r"明日(?:中|まで)"), lambda m, day: day + timedelta(days=1)),
    (re.compile(r"今週中"), lambda m, day: _friday(day)),
    (re.compile(r"(?P<wk>今週の?|来週の?)?(?P<wd>[月火水木金土日])曜日?(?:まで|までに)"), _weekday_deadline),
    (re.compile(r"(?<![\d/])(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:まで|までに)"), _month_day_deadline),
    (re.compile(r"(?<![\d/年])(?P<m>\d{1,2})月(?P<d>\d{1,2})日(?:まで|までに)"), _month_day_deadline),   # 「12月3日」; a year before it is a safe miss
    (re.compile(r"(?<![\d/月])(?P<d>\d{1,2})日(?:まで|までに)"), _day_deadline),   # 「3日」; 「12月3日」 and 「来月15日」 are not this form
)


def _clip(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def commitment(text, day):
    """(due date, label) of the first sentence of `text` in which the PM commits to a deadline, or None. The sentence needs the PM's
    commitment verb and a deadline term; a sentence about a meeting, a question or a negation is not one. `day` is the local day of
    the OK. The label is the words from the deadline to the verb: 金曜までに回答."""
    for sentence in SENTENCE_END.split(unicodedata.normalize("NFKC", str(text or ""))):
        verb = COMMIT.search(sentence)
        if verb is None or MEETING.search(sentence):
            continue
        hits = []
        for pattern, due_of in DEADLINES:
            for m in pattern.finditer(sentence):
                due = due_of(m, day)
                if due is not None:
                    hits.append((m, due))
        if not hits:
            continue
        m, due = min(hits, key=lambda h: h[0].start())
        return due, _clip(sentence[min(m.start(), verb.start()):max(m.end(), verb.end("stem"))], LABEL_MAX)
    return None


def enabled():
    """promises=1: the brief, the posts, 詳細 N and a status question use the open promises. 0 (the default): none of them is read."""
    return config.value("promises") == "1"


def _when(value):
    """An aware time from a record's ISO text (a naive one is taken as local time); None when it cannot be read."""
    try:
        t = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.astimezone()


def _urgency(rec):
    """The urgency score of a decision_later row (its trace), or None. A trace that is not a list is no trace."""
    path = rec.get("path")
    for step in path if isinstance(path, list) else []:
        if isinstance(step, dict) and step.get("node") == "urgency":
            score = (step.get("answer") or {}).get("score")
            return float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else None
    return None


def _who(ev):
    return str(ev.get("chat_title") or ev.get("author") or "").strip()[:30]


def _entry(src, n, chat, who, label, due, made):
    return {"src": src, "n": n, "chat": chat, "who": who, "label": label, "due": due, "made": made}


def _from_item(n, item, rec, ev):
    """The (a) and (c) promises of one approved item."""
    rows, chat, who = [], ev.get("chat_id"), _who(ev)
    measurement = item.get("measurement") if isinstance(item.get("measurement"), dict) else {}
    observed = _when(measurement.get("approval_observed_at")) if measurement.get("approval_observed_at") else None
    if observed is not None:
        for a in rec.get("actions") or []:
            if isinstance(a, dict) and a.get("type") == "teams.reply":
                hit = commitment(a.get("text"), observed.astimezone().date())
                if hit:
                    rows.append(_entry("a", n, a.get("chat_id") or chat, who, hit[1], hit[0], observed.astimezone().date()))
                    break
    at = _when(rec.get("at"))
    if at is not None:
        done = work.done_steps(item)   # R30: a step that 完了 N k marked is no promise any more (empty at promises=0)
        for s in (rec.get("plan") or {}).get("steps") or []:
            if isinstance(s, dict) and s.get("due_level", 2) <= 1 and s.get("due") != plan.DUE_UNSURE and s.get("id") not in done:
                rows.append(_entry("c", n, chat, who, _clip(s.get("title"), LABEL_MAX),
                                   brief.due_date(rec["at"], s["due_level"]), at.astimezone().date()))
    return rows


def _from_decisions(out, today):
    """The (b) rows: the newest decision_later judgment of each event, with a this-week urgency, until DECISION_SHOW_DAYS after its day.
    Reads the bounded tail of decisions.jsonl (memory._tail_rows, as the memory and link readers do): a torn line or a line that is
    not an object is skipped, so one damaged line cannot stop the ledger, the post, 詳細 N or a status question."""
    rows, seen = [], set()
    for rec in reversed(memory._tail_rows(Path(out) / "decisions.jsonl")):
        if rec.get("event_kind") != "teams.chat" or rec.get("node") != "decision_later" or rec.get("outcome") != "decide":
            continue
        if rec.get("event_id") in seen:
            continue
        seen.add(rec.get("event_id"))
        at, score = _when(rec.get("at")), _urgency(rec)
        if at is None or score is None or not URGENCY_BAND[0] <= score < URGENCY_BAND[1]:
            continue
        due = brief.due_date(rec["at"], 1)
        if today >= due + timedelta(days=DECISION_SHOW_DAYS):
            continue
        ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
        rows.append(_entry("b", None, ev.get("chat_id"), _who(ev), DECISION_LABEL, due, at.astimezone().date()))
    return rows


def snapshot(out, now=None):
    """The open promises at `now`: {"today": the local day, "rows": [entry, ...]}, the earliest due first. An entry is {src: a|b|c,
    n: the approval's number (None for b), chat, who, label, due, made}. Reads approvals.json and decisions.jsonl; writes nothing."""
    out = Path(out)
    today = (now or datetime.now(timezone.utc)).astimezone().date()
    data = fsutil.read_json(out / "approvals.json", {"items": {}})
    items = data.get("items") if isinstance(data, dict) and isinstance(data.get("items"), dict) else {}
    rows = []
    for n, item in items.items():
        if not isinstance(item, dict) or item.get("status") != "approved":
            continue
        if isinstance(item.get("work"), dict) and item["work"].get("state") == "done":   # the work is done: the promise is closed
            continue
        rec = item.get("record") if isinstance(item.get("record"), dict) else {}
        ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
        rows.extend(_from_item(str(n), item, rec, ev))
    rows.extend(_from_decisions(out, today))
    rows = [r for r in rows if (today - r["due"]).days <= PROMISE_KEEP_DAYS]
    rows.sort(key=lambda r: (r["due"], r["src"]))
    return {"today": today, "rows": rows}


def _state(row, today):
    days = (row["due"] - today).days
    if days < 0:
        return f"期限切れ {-days} 日"
    return "今日まで" if days == 0 else f"{row['due'].month}/{row['due'].day} まで"


def _bucket(row, today):
    days = (row["due"] - today).days
    return "超過" if days < 0 else "今日" if days == 0 else "今週" if days <= 7 else None


def _name(row):
    return f"#{row['n']}「{row['label']}」" if row["n"] is not None else row["label"]


def _md(day):
    return f"{day.month}/{day.day}"


def _of_chat(snap, rec, n=None):
    """The open promises (a and c) of the record's chat, the earliest first, without the item's own (number n). A (b) decision is
    not a promise made to anyone, so it is in the brief only and never at the end of a post or in 詳細 N."""
    ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
    chat = ev.get("chat_id")
    if not snap or not chat:
        return []
    return [r for r in snap["rows"] if r["chat"] == chat and r["src"] != "b" and (n is None or r["n"] != str(n))]


def brief_section(out, now=None):
    """The brief's 約束 section: 「約束: 超過 1 件 / 今日 1 件 / 今週 2 件」 and a line per promise (the earliest first, SHOW_MAX lines,
    then ほか N 件). 「閉じたもの」 and the ones not due within the week are left out. "" when there are none."""
    snap = snapshot(out, now)
    today = snap["today"]
    rows = [r for r in snap["rows"] if _bucket(r, today)]
    if not rows:
        return ""
    counts = {}
    for r in rows:
        counts[_bucket(r, today)] = counts.get(_bucket(r, today), 0) + 1
    lines = ["約束: " + " / ".join(f"{k} {counts[k]} 件" for k in ("超過", "今日", "今週") if k in counts)]
    for r in rows[:SHOW_MAX]:
        lines.append(f"・{_name(r)}: {_state(r, today)}" + (f"（{r['who']}）" if r["who"] else ""))
    if len(rows) > SHOW_MAX:
        lines.append(f"ほか {len(rows) - SHOW_MAX} 件")
    return "\n".join(lines)


def post_note(snap, rec, n=None):
    """The end of the arrow line of a new post from the same chat: （約束: 10/7 #2「金曜までに回答」 期限切れ 3 日）, for the chat's first
    open promise (the most overdue first). None when there is none, or when promises=0 (snap is None)."""
    mine = _of_chat(snap, rec, n)
    if not mine:
        return None
    return _clip(f"（約束: {_md(mine[0]['made'])} {_name(mine[0])} {_state(mine[0], snap['today'])}）", NOTE_MAX)


def detail_lines(snap, rec, n=None):
    """「この相手の約束」 in 詳細 N: the chat's open promises, the earliest first (DETAIL_MAX lines). None when there are none."""
    mine = _of_chat(snap, rec, n)
    if not mine:
        return None
    return [f"・{_md(r['made'])} {_name(r)}: {_state(r, snap['today'])}" for r in mine[:DETAIL_MAX]]


def status_guard(res, event, out, now=None):
    """promises=1: a status question (node reply_status) from a chat with an overdue promise goes to the PM. Only needs_human and the
    advice change; the node, the actions and the rest stay as they are. res comes back unchanged when promises is 0, when the node is
    not reply_status, when it already goes to the PM, or when the chat has no overdue promise. A (b) decision is not a promise here."""
    if not enabled() or res.get("node") != "reply_status" or res.get("outcome") != "decide" or res.get("needs_human"):
        return res
    chat = event.get("chat_id") if isinstance(event, dict) else None
    if not chat:
        return res
    snap = snapshot(out, now)
    if not any(r["chat"] == chat and r["src"] != "b" and (snap["today"] - r["due"]).days > 0 for r in snap["rows"]):
        return res
    return {**res, "needs_human": True, "advice": ADVICE}


# --- R31 (promises=1): the answer to an approved ask-back (`聞き返し N`, then `OK N`). The wait is item.waiting = {chat_id, since} in
# approvals.json (opened on confirmed send and ended by a collect that holds the lock); the answer is decisions.jsonl's answers_case.
# The judgment never reads the wait: answer_for only annotates the record after the judgment is made.
ANSWER_SHOW_DAYS = 1                  # 「返事が来ました」 is shown in the brief of the day the answer came and of this many days after it
ANSWER_LINE = "返事が来ました: #{n}"
_FRACTION = re.compile(r"(\.\d{6})\d+")   # Microsoft Graph sends seven fraction digits; datetime.fromisoformat reads six


def _stamp(value):
    """An aware time from an ISO text, also in the form Microsoft Graph sends (a trailing Z, more than six fraction digits). A naive
    text is local time. None when it cannot be read."""
    text = str(value or "").strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        t = datetime.fromisoformat(_FRACTION.sub(r"\1", text))
    except ValueError:
        return None
    return t if t.tzinfo else t.astimezone()


def _answer_no(rec):
    """The item number a decisions row answers (answers_case, an int), or None."""
    n = rec.get("answers_case")
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def _chat_of_row(rec):
    ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
    return ev.get("chat_id")


def _waits(items):
    """[(number, item)] of the items that carry a wait (any status: a wait is only ever opened on an approved item)."""
    return [(str(n), it) for n, it in (items or {}).items()
            if str(n).isdigit() and isinstance(it, dict) and isinstance(it.get("waiting"), dict)]


def _ask_back_chat(item):
    """The chat of an item's approved ask-back reply (teams.reply with variant ask_back), or None."""
    rec = item.get("record") if isinstance(item.get("record"), dict) else {}
    ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
    for a in rec.get("actions") or []:
        if isinstance(a, dict) and a.get("type") == "teams.reply" and a.get("variant") == "ask_back":
            return a.get("chat_id") or ev.get("chat_id") or None
    return None


def note_approval(item):
    """Arm one send confirmation for this revision. An OK alone never starts a wait."""
    if enabled():
        item.pop("waiting", None)
        item.pop("ask_pending_send", None)
        if _ask_back_chat(item):
            item["ask_pending_send"] = True


def open_waiting(item, when, chat):
    """Consume the flag once, inside the same approval lock/save as the confirmed send."""
    if (not item.get("ask_pending_send") or not enabled() or item.get("status") != "approved"
            or not chat or chat != _ask_back_chat(item)):
        return
    item["waiting"] = {"chat_id": chat, "since": when.astimezone().isoformat(timespec="seconds")}
    item.pop("ask_pending_send")


_CLOCK = re.compile(r"(?:本日|今日|明日|明後日)?(?:午前|午後)?(?:[01]?\d|2[0-3])(?:時(?:半|[0-5]?\d分)?|:[0-5]\d)")
_TIME_WORDS = re.compile(r"予定|見込み|します|です|[がはをにの]")


def _answers_question(item, ev):
    """Only accept explicit choices and a single clock time for the same subject. Unrecognized replies leave the wait open."""
    from . import fulltext
    actions = item["record"].get("actions") or []
    questions = [a.get("text") for a in actions if isinstance(a, dict) and a.get("type") == "teams.reply"
                 and a.get("variant") == "ask_back"]
    text = ev.get("text")
    if len(questions) != 1 or not isinstance(questions[0], str) or not isinstance(text, str) or fulltext.truncated(text):
        return False
    question, answer = (unicodedata.normalize("NFKC", s).strip().replace(" ", "") for s in (questions[0], text))
    question = question.rstrip("?。")
    answer = answer.rstrip("。!")
    if re.search(r"[・と]|および", question) or SENTENCE_END.search(question):
        return False
    if re.fullmatch(r"(?:[^、,]+の件[、,])?(?:どの案|何案|どちらの案)[^、,]*", question):
        return bool(re.fullmatch(r"(?:[A-Za-z]|\d+)案(?:です|でお願いします|で進めます)", answer))
    if not re.search(r"何時|いつ|時刻|予定|見込み", question):
        return False
    # Discard only the time and known grammatical parts. Keep additional topics, negations and uncertainty
    # so e.g. 復旧会議 at 15:00, or 復旧できません, cannot answer a question about 復旧 at 15:00.
    body, count = _CLOCK.subn("", answer)
    topic = _TIME_WORDS.sub("", re.sub(r"何時|いつ|時刻|教えてください|教えていただけますか|か$", "", question))
    return count == 1 and len(topic) >= 2 and topic == _TIME_WORDS.sub("", body)


def answer_for(out, ev, now=None, *, arrival=None):
    """Return the unique unanswered ask-back matching this later message. Never use processing time as evidence
    of when the other person replied. For Teams UI, accept a clock label verified by pull.arrival_of()."""
    if not enabled() or ev.get("kind") != "teams.chat" or not ev.get("chat_id"):
        return None
    when = _stamp(ev.get("ts"))
    if when is None and arrival and arrival.get("arrival_source") == "label":
        when = _stamp(arrival.get("arrived_at"))
    if when is None:
        return None
    data = fsutil.read_json(Path(out) / "approvals.json", {"items": {}})
    items = data.get("items") if isinstance(data, dict) and isinstance(data.get("items"), dict) else {}
    chat = ev["chat_id"]
    open_ = [(int(n), it) for n, it in _waits(items)
             if it.get("status") == "approved" and (it.get("work") or {}).get("state") != "done"
             and it["waiting"].get("chat_id") == chat
             and (since := _stamp(it["waiting"].get("since"))) and when > since and _ask_back_chat(it) == chat]
    if not open_:
        return None
    answered = {_answer_no(r) for r in memory._tail_rows(Path(out) / "decisions.jsonl") if _chat_of_row(r) == chat}
    matches = [n for n, it in open_ if n not in answered and _answers_question(it, ev)]
    return matches[0] if len(matches) == 1 else None


def close_waiting(out, items):
    """promises=1: a wait ends when decisions.jsonl holds the answer of its chat (a row with answers_case = the item's number, in the same
    chat). The wait is removed from `items` (the caller saves approvals.json). Returns True when a wait ended. A wait with no answer yet
    stays open: the next collect that holds the lock reads the file again."""
    if not enabled():
        return False
    waits = _waits(items)
    if not waits:
        return False
    rows = memory._tail_rows(Path(out) / "decisions.jsonl")
    ended = False
    for n, it in waits:
        chat = it["waiting"].get("chat_id")
        if any(_answer_no(r) == int(n) and _chat_of_row(r) == chat for r in rows):
            it.pop("waiting", None)
            ended = True
    return ended


def answer_mark(rec):
    """promises=1: 「（#3 への返事？）」 for a post whose record is the answer to the ask-back #3 (its first line, after the number); "" when
    it is not, or when promises is 0."""
    n = _answer_no(rec) if enabled() else None
    return f"（#{n} への返事？）" if n is not None else ""


def _business_days(start, today):
    """Local weekdays after the send date, through today. No company holiday calendar."""
    weeks, rest = divmod(max(0, (today - start).days), 7)
    return weeks * 5 + sum((start.weekday() + i) % 7 < 5 for i in range(1, rest + 1))


def _followups(items, rows, today):
    """Group unanswered questions by stable chat ID. Only the CLI sees names and question text."""
    answered = {(_answer_no(r), _chat_of_row(r)) for r in rows if isinstance(_chat_of_row(r), str)}
    groups = {}
    for n, it in _waits(items):
        progress = it.get("work") if isinstance(it.get("work"), dict) else {}
        chat = it["waiting"].get("chat_id")
        if (it.get("status") != "approved" or progress.get("state") == "done"
                or not isinstance(chat, str) or not chat.strip() or _ask_back_chat(it) != chat
                or (int(n), chat) in answered):
            continue
        rec = it["record"]
        ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
        sent = _stamp(it["waiting"].get("since"))
        day = sent.astimezone().date() if sent else None
        elapsed = _business_days(day, today) if day and day <= today else None
        reminded = _stamp(it["waiting"].get("reminded_at"))
        since_reminder = _business_days(reminded.astimezone().date(), today) if reminded else elapsed
        urgent = attention.recorded_urgent(rec)
        due = work._day(progress.get("due"))
        if due is None:
            due = min((r["due"] for r in _from_item(n, it, rec, ev) if r["src"] == "c"), default=None)
        reason = "緊急" if urgent else "作業期限超過" if due and due < today else "作業期限は今日" if due == today else ""
        question = next((a.get("text") for a in rec.get("actions", []) if isinstance(a, dict)
                         and a.get("type") == "teams.reply" and a.get("variant") == "ask_back"), "")
        groups.setdefault(chat, []).append({
            "n": int(n), "who": _clip(_who(ev), 30) if ev.get("chat_id") == chat else "",
            "text": _clip(question, 100), "sent": day, "days": elapsed, "reason": reason,
            "ready": elapsed is not None and min(elapsed, since_reminder) >= (1 if reason else 2),
        })
    return list(groups.values())


def _label(row):
    days = f"{row['days']} 営業日" if row["days"] is not None else "経過不明"
    reason = f"・{row['reason']}" if row["reason"] else ""
    return f"#{row['n']}（{days}{reason}）"


def followup_text(out, now=None):
    """Local review only. No reminder is sent or recorded as sent."""
    if not enabled():
        return "回答待ちの追跡は無効です（promises=0）。"
    today = (now or datetime.now(timezone.utc)).astimezone().date()
    data = fsutil.read_json(Path(out) / "approvals.json", {"items": {}})
    groups = _followups(data["items"], memory._tail_rows(Path(out) / "decisions.jsonl"), today)
    if not groups:
        return "聞き返しの回答待ちはありません。"
    lines = ["聞き返しの回答待ち（下書きのみ。送信前に Teams で回答の有無と宛先を確認してください）"]
    for group in groups:
        lines.append("■ " + (group[0]["who"] or "相手名未記録"))
        for row in group:
            label = "再確認候補" if row["ready"] else "回答待ち"
            lines.append(f"  {label} {_label(row)} {row['text']}")
        ready = [row for row in group if row["ready"]]
        if ready:
            target = (f"{_md(ready[0]['sent'])} にお伺いした件" if len(ready) == 1
                      else f"先日お伺いした {len(ready)} 件")
            lines.append(f"  下書き　{target}について、その後の状況を教えていただけますでしょうか。"
                         "お忙しいところ恐れ入りますが、よろしくお願いいたします。")
    return "\n".join(lines)


def mark_answered(out, number):
    """Manually acknowledge a received answer, independently of approval, delivery and work state."""
    return _mark_wait(out, number, False)


def mark_reminded(out, number):
    """Record a manually sent reminder for the eligible questions in the same consolidated draft."""
    return _mark_wait(out, number, True)


def _mark_wait(out, number, reminder, now=None):
    from . import notify
    now = (now or datetime.now(timezone.utc)).astimezone()
    if not enabled():
        raise ValueError("回答待ちの追跡は無効です（promises=0）。")
    if not re.fullmatch(r"[1-9][0-9]*", str(number)):
        raise ValueError("案件番号を指定してください。")
    with fsutil.exclusive(notify.lock_path(out)) as got:
        if not got:
            raise ValueError("別の処理が案件を更新中です。後で再試行してください。")
        ap = notify.Approvals(out)
        # Never modify an older backup when the current file is missing or damaged.
        try:
            ap.data = json.loads(ap.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("案件の記録を読み取れません。") from None
        if not isinstance(ap.data, dict) or not isinstance(ap.data.get("items"), dict):
            raise ValueError("案件の記録が不正です。")
        item = ap.data["items"].get(str(number))
        groups = _followups(ap.data["items"], memory._tail_rows(Path(out) / "decisions.jsonl"), now.date())
        group = next((g for g in groups if any(r["n"] == int(number) for r in g)), None)
        if not group:
            raise ValueError(f"#{number} は回答待ちではありません。")
        if reminder:
            ready = [str(row["n"]) for row in group if row["ready"]]
            if str(number) not in ready:
                raise ValueError(f"#{number} は現在の再確認候補ではありません。")
            for n in ready:
                ap.data["items"][n]["waiting"]["reminded_at"] = now.isoformat(timespec="seconds")
            ap.save()
            return "同じチャットの再確認を記録しました。対象 " + "、".join("#" + n for n in ready)
        if not isinstance(item.get("answer_history", []), list):
            raise ValueError("回答受領履歴が不正です。")
        receipt = {"at": now.isoformat(timespec="seconds"), "source": "manual",
                   "since": item.pop("waiting").get("since"), "revision": item.get("revision")}
        item.setdefault("answer_history", []).append(receipt)
        try:
            ap.save()
        except OSError:
            raise ValueError("回答受領を保存できませんでした。") from None
    return f"#{number} の回答受領を記録しました。作業の進捗は変更していません。"


def answer_lines(out, now=None):
    """Open ask-backs by number, then recent answers that did not already go to the PM."""
    today = (now or datetime.now(timezone.utc)).astimezone().date()
    data = fsutil.read_json(Path(out) / "approvals.json", {"items": {}})
    items = data.get("items") if isinstance(data, dict) and isinstance(data.get("items"), dict) else {}
    lines = []
    rows = memory._tail_rows(Path(out) / "decisions.jsonl")
    groups = _followups(items, rows, today)
    waiting = [r["n"] for group in groups for r in group]
    for rec in rows:
        n = _answer_no(rec)
        if n is None or rec.get("needs_human") or rec.get("notify"):
            continue
        at = _stamp(rec.get("at"))
        if at is None or not 0 <= (today - at.astimezone().date()).days <= ANSWER_SHOW_DAYS:
            continue
        if ANSWER_LINE.format(n=n) not in lines:
            lines.append(ANSWER_LINE.format(n=n))
    if waiting:
        cases = "、".join(f"#{n}" for n in sorted(waiting)[:SHOW_MAX])
        more = f" ほか {len(waiting) - SHOW_MAX} 件" if len(waiting) > SHOW_MAX else ""
        lines.insert(0, f"聞き返しの回答待ち {len(waiting)} 件（{cases}{more}）")
        if enabled():
            candidates = [[_label(r) for r in group if r["ready"]] for group in groups]
            targets = ["・".join(group[:SHOW_MAX]) + (" ほか" if len(group) > SHOW_MAX else "")
                       for group in candidates if group]
            if targets:
                more = f" ほか {len(targets) - SHOW_MAX} チャット" if len(targets) > SHOW_MAX else ""
                lines.insert(1, "再確認候補（チャット別） " + " / ".join(targets[:SHOW_MAX]) + more)
    return lines
