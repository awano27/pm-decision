"""kimeru CLI.

  python -m kimeru validate [--graphs DIR]
  python -m kimeru run FILE... [--backend stub|jev] [--out DIR]
  python -m kimeru watch INBOX [--backend ...] [--interval 5]
  python -m kimeru digest [--out DIR]
  python -m kimeru notify [--send]      # queue -> Teams self chat
  python -m kimeru approvals            # OK/NG/保留 replies -> execute approved
  python -m kimeru brief [--post [--send]]  # today's top 3 (+ pending approvals)
  python -m kimeru pull ado --org O --project P [--inbox inbox]   # uses `az login`
  python -m kimeru pull alerts --subscription S [--inbox inbox]
  python -m kimeru pull teams [--inbox inbox]      # Teams chat list on screen: 1:1 + mentions
  python -m kimeru --backend kev daily [--once] [--send]   # the whole day's loop
  python -m kimeru --backend kev schedule install [--minutes 5]   # every N min, no admin
  python -m kimeru diagnose [--write FILE] [--no-probe]   # unknown deliveries, judgment paths, cycle errors (numbers only)
"""
import argparse
import copy
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import actions, paths, attention, config, events, execute, fsutil, graph, learn, memory, prefilter, promises, pull
from . import writer as writer_mod
from . import plan as planner
from .backends import BackendUnavailable, ClmBackend, JevBackend, KevBackend, StubBackend, is_local_judge, judge_name

HERE = paths.base()
DEFAULT_GRAPHS = HERE / "graphs"
DEFAULT_PLAYBOOKS = HERE / "playbooks"


def _backend(name, model):
    if name == "jev":
        return JevBackend(model=model)
    if name == "kev":
        return KevBackend()
    if name == "clm":
        return ClmBackend()
    return StubBackend()


def _append(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _save_full(out, key, ev, **kw):
    """fulltext.save that never parks the file: a full text that cannot be kept (the lock cannot be made in a folder that cannot be
    written to, the file is in use) is noted in warnings.jsonl, and the item is judged and posted from the preview (the caller marks it
    read_full = preview_only). The file is not sent to .error, and it is not left for the next cycle either: the item is decided
    once and posted once. Returns True when the text was kept."""
    from . import fulltext
    try:
        fulltext.save(out, key, ev, **kw)
        return True
    except (OSError, RuntimeError) as e:
        try:
            _append(out / "warnings.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                             "full_text": f"save failed: {type(e).__name__}; the item is decided from the preview"})
        except OSError:
            pass
        return False


SAVE_FAILED = {"state": "preview_only", "why": "全文を保存できなかったため（保存先に書けません）"}


EVENT_KEEP = ("kind", "id", "author", "text", "item", "meeting", "title", "description", "work_item_type",
              "repro_steps", "acceptance_criteria", "test_steps", "area", "type", "created_by", "rule", "severity", "condition", "mentions_me", "context", "date", "chat_id", "chat_title", "origin")
EVENT_KEEP_REPLY = ("chat_kind",)   # kept only with execute teams.reply (S2): the check that a reply goes to a 1 対 1 chat reads it; without it the records are unchanged


EVENT_TEXT = ("text", "description", "repro_steps", "acceptance_criteria", "test_steps", "item", "title", "meeting", "condition", "context")   # free text: cut in the records
EVENT_TEXT_SUMMARY = 120     # what the records kept before the event was recorded at all: the length of `summary`
EVENT_TEXT_FULL = 2000       # with the setting record_event_full=1


def _recorded_event(ev):
    """The event as decisions.jsonl keeps it. By default its free text is cut to the length of a summary (SECURITY.md);
    record_event_full=1 keeps up to 2,000 characters, which makes `kimeru review` examples better and the record more sensitive."""
    limit = EVENT_TEXT_FULL if config.value("record_event_full") == "1" else EVENT_TEXT_SUMMARY
    keep = EVENT_KEEP + (EVENT_KEEP_REPLY if "teams.reply" in execute.requested() else ())
    out = {}
    for k, v in ev.items():
        if k not in keep or v in (None, ""):
            continue
        if isinstance(v, str) and k in EVENT_TEXT and len(v) > limit:
            v = v[:limit - 1] + "…" if limit == EVENT_TEXT_SUMMARY else v[:limit]
        out[k] = v
    return out


def _record_limit():
    return EVENT_TEXT_FULL if config.value("record_event_full") == "1" else EVENT_TEXT_SUMMARY


def _cut(v, limit):
    return v[:limit - 1] + "…" if limit == EVENT_TEXT_SUMMARY else v[:limit]


def _short(text, limit=EVENT_TEXT_SUMMARY):
    """One line of text, cut to `limit` characters the way the records cut their text (120 characters by default)."""
    text = " ".join(str(text or "").split())
    return _cut(text, limit) if len(text) > limit else text


def _seal_material(res, held, out, key, ev_run, merged):
    """A writer works from the whole text, but the records that stay (decisions.jsonl, queue.jsonl) keep a summary-length
    excerpt like everything else (SECURITY.md). The longer text of the free-text fields, and the request built from it, wait in
    full_text.json while the item waits for the PM. Returns (res, held) as the records may keep them."""
    from . import fulltext
    limit = _record_limit()
    mat = res.get("material_event") or {}
    long = {k: v for k, v in mat.items() if k in EVENT_TEXT and isinstance(v, str) and len(v) > limit}
    if not long:
        return res, held
    keep = {**mat, **{k: _cut(v, limit) for k, v in long.items()}}
    request = res.get("copilot_request")
    for k, v in long.items():
        res, held = fulltext.scrub(res, v, keep[k]), fulltext.scrub(held, v, keep[k])
    res["material_event"] = keep
    if request:
        res["copilot_request"] = writer_mod.human_request(res, keep)
    if res.get("needs_human") and not merged:
        if not _save_full(out, key, {"text": long.get("text", ""), "thread": ev_run.get("thread", []),
                                     "author": mat.get("author", "")}, request=request,
                          material={k: v for k, v in long.items() if k != "text"}):
            res["read_full"] = dict(SAVE_FAILED)
    return res, held


class Meter:
    """Counts what one event costs the judge: calls, questions and seconds. Everything else is passed through."""

    def __init__(self, inner):
        self.inner, self.calls, self.questions, self.seconds = inner, 0, 0, 0.0
        self.profile = getattr(inner, "profile", None)

    def ask(self, state, questions):
        t = time.perf_counter()
        try:
            return self.inner.ask(state, questions)
        finally:
            self.seconds += time.perf_counter() - t
            self.calls += 1
            self.questions += len(questions)

    def __getattr__(self, name):   # NAME, model, ... of the wrapped backend
        return getattr(self.__dict__["inner"], name)


def _judge_info(backend):
    """Which judge answered, seen through the wrappers that time or record it (Timed, Recording)."""
    seen = 0
    while hasattr(backend, "inner") and seen < 5:
        backend, seen = backend.inner, seen + 1
    model = getattr(backend, "model", "")
    info = {"name": judge_name(backend), "model": model[:60] if isinstance(model, str) and model.strip() else ""}
    if isinstance(model, str) and model.strip():
        info["model_key"] = hashlib.sha256(model.encode("utf-8")).hexdigest()
    return info


def _graph_version(g):
    return graph.version(g)


def _processed(out):
    p = out / "processed.txt"
    return set(p.read_text(encoding="utf-8").split()) if p.exists() else set()


def _no_action(res):
    """Decided as needing nothing from anyone: no notice, and every action is only a log line."""
    return (res.get("outcome") == "decide" and not res.get("notify") and not res.get("needs_human")
            and all(a.get("type") == "log.only" for a in res.get("actions") or []))


def _acknowledgement(res):
    """The rule `ack_only` took the message: a thanks, OK, greeting or emoji only, which needs no reply (graphs/teams_chat.json)."""
    return any(s.get("node") == "ack_only" and s.get("edge") == "yes" for s in res.get("path") or [])


def _merge_into_pending(out, ev, res, source_event=None, source_request=None, source_key=None, source_material=None):
    """Explicit Teams corrections replace one matching pending source. Ordinary replies do not replace a case.
    Recurring alerts retain the opt-in public-main folding contract (same case, no severity rise, never Sev0/1)."""
    from . import link as linking
    recurring = ev.get("kind") == "monitor.alert"
    if recurring:
        if not linking.recurring_enabled():
            return False
    elif ev.get("kind") != "teams.chat" or not ev.get("chat_id") or not ev.get("author") or res.get("notify"):
        return False
    from . import notify
    try:
        with fsutil.exclusive(notify.lock_path(out)) as got:
            if not got:   # another run holds approvals.json: nothing is changed; the message stays a matter of its own (noted in warnings.jsonl)
                _append(out / "warnings.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                 "merge": "skipped: approvals.json is in use by another run", "event_id": ev.get("id")})
                return False
            if recurring:
                return notify.fold_recurring(out, notify.Approvals(out), res, source_key=source_key) is not None
            return _merge_locked(out, ev, res, notify, source_event=source_event,
                                 source_request=source_request, source_key=source_key,
                                 source_material=source_material)
    except fsutil.LockFolderError as e:   # the lock cannot be created (the folder cannot be written): the message is a matter of its own, not a parked file
        try:
            _append(out / "warnings.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                             "merge": f"skipped: {str(e)[:120]}", "event_id": ev.get("id")})
        except OSError:
            pass
        return False


def _severity_rank(value):
    word = str(value or "").strip().lower()
    for token, rank in (("sev0", 4), ("critical", 4), ("sev1", 3), ("high", 3),
                        ("sev2", 2), ("medium", 2), ("sev3", 1), ("low", 1)):
        if token in word:
            return rank
    return None


FOLLOWUPS_MAX = 20   # the newest followup lines an item keeps


def _fold_acknowledgement(out, it, ev, ap):
    """A thanks or OK joins the waiting item as one more followup line (cut like every followup: 120 characters by default,
    the newest 20 kept). The record, the revision, the posting, the status, the measurement and the full text stay as they
    are, and nothing is asked or written except the approval file and one merge line, which keeps the item's current
    revision. Returns True."""
    rec = it["record"]
    limit = _record_limit()
    text = " ".join(str(ev.get("text", "")).split())
    if len(text) > limit:
        text = _cut(text, limit)
    rows = (rec.get("followups") or []) + [{"text": text, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}]
    rec["followups"] = rows[-FOLLOWUPS_MAX:]
    revision = int(it.get("revision") or rec.get("revision") or 1)
    ap.save()   # a thanks or OK replaces no sensitive text, so the backup of the previous file is kept as usual
    _append(out / "merged.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                   "into": it["key"], "event_id": ev.get("id"), "revision": revision})
    return True


def _merge_locked(out, ev, res, notify, source_event=None, source_request=None, source_key=None, source_material=None):
    supersedes = ev.get("supersedes_event_id")
    if not isinstance(supersedes, str) or not supersedes.strip():
        return False
    graph_name = res.get("graph")
    if not isinstance(graph_name, str) or not graph_name.strip():
        return False
    matches = []
    ap = notify.Approvals(out)
    for it in ap.data["items"].values():
        rec = it["record"]
        old = rec.get("event") or {}
        old_id = rec.get("event_id") if "event_id" in rec else old.get("id")
        if it.get("status") not in ("pending", "held"):
            continue
        if (old_id != supersedes or not old.get("chat_id") or old.get("chat_id") != ev.get("chat_id")
                or not old.get("author") or old.get("author") != ev.get("author")):
            continue
        if not isinstance(rec.get("graph"), str) or not rec.get("graph") or rec.get("graph") != graph_name:
            continue
        old_severity = _severity_rank(old.get("severity"))
        new_severity = _severity_rank((res.get("event") or {}).get("severity") or ev.get("severity"))
        if old_severity is not None and new_severity is not None and new_severity > old_severity:
            continue
        if not (_no_action(res) or res.get("node") == rec.get("node")):
            continue
        matches.append(it)
    if len(matches) != 1:
        return False
    it = matches[0]
    rec = it["record"]
    old = rec.get("event") or {}
    if res.get("node") != rec.get("node") and _acknowledgement(res):
        return _fold_acknowledgement(out, it, ev, ap)
    revision = int(it.get("revision") or rec.get("revision") or 1)
    updated = copy.deepcopy(res)
    updated["revision"] = revision + 1
    followup_limit = _record_limit()
    def safe_followup(row):
        if not isinstance(row, dict):
            return row
        text = " ".join(str(row.get("text", "")).split())
        if len(text) > followup_limit:
            text = _cut(text, followup_limit)
        return {**row, "text": text} if "text" in row else row
    followup_text = " ".join(str(ev.get("text", "")).split())
    if len(followup_text) > followup_limit:
        followup_text = _cut(followup_text, followup_limit)
    updated["followups"] = [safe_followup(row) for row in (rec.get("followups") or [])] + [{
        "text": followup_text,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")
    }]
    # R08: the first request stays with the item (120 characters, when it was judged), and a held item says so until the PM answers
    updated["first_message"] = rec.get("first_message") or {"text": _short(old.get("text")), "at": rec.get("at")}
    if it.get("status") == "held" or rec.get("held_before"):
        updated["held_before"] = True
    key = it["key"]
    if source_event is not None:
        from . import fulltext
        fulltext.drop_safe(out, key)
        fulltext.save(out, key, source_event, request=source_request, material=source_material)
    elif source_key and source_key != key:
        from . import fulltext
        latest = fulltext.load(out, source_key)
        fulltext.drop_safe(out, key)  # remove the superseded source even if no new full text was staged
        if latest:
            fulltext.save(out, key, latest, request=latest.get("request"), material=latest.get("material"))
        fulltext.drop_safe(out, source_key)
    preserve = {name: it[name] for name in notify.FOLLOWUP_KEEP if name in it}   # R09: the hold marks carry over (notify.FOLLOWUP_KEEP)
    if it.get("delivery_unknown") and "delivery_unknown_revision" not in preserve:
        preserve["delivery_unknown_revision"] = revision
    it.clear()
    it.update(preserve)
    it.update({"revision": revision + 1, "status": "pending", "posted": False, "toasted": False,
               "request_posted": False, "record": updated})
    notify.next_measurement(it, ready_at=res.get("measurement", {}).get("ready_at"),
                            source=res.get("measurement", {}).get("source"))
    res["measurement"] = dict(it["measurement"])
    ap.save(compact=True)  # no backup of the stale draft or frozen execution body
    _append(out / "merged.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                   "into": key, "event_id": ev.get("id"), "revision": revision + 1})
    return True


CONTEXT_HOURS = 72          # R22: how far back the earlier messages of a chat are taken from decisions.jsonl
CONTEXT_MESSAGES = 2        # the newest of them, given oldest first
CONTEXT_EXCERPT = 120       # characters of one earlier message
CONTEXT_TAIL = 256 * 1024   # bytes read from the end of decisions.jsonl (a bounded read, never the whole file)


def _judge_context(backend, out, ev, at):
    """R22 (setting judge_context=1, a judge on this PC, a teams.chat with its chat_id): the chat's earlier messages (see
    _earlier_messages) and today's date, for the judge's state. None in every other case, and then the judge sees the event
    alone, as before. Computed once per event, so the preview and the full text are judged with the same context."""
    if config.value("judge_context") != "1" or ev.get("kind") != "teams.chat" or not ev.get("chat_id"):
        return None
    if not is_local_judge(backend):
        return None
    at = at or datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.astimezone()
    return {"earlier": events.fit_earlier(_earlier_messages(out, ev, at), events.context_budget(events.text_cap())),
            "today": at.astimezone().date().isoformat()}


def _earlier_messages(out, ev, at):
    """The messages this chat had before `ev`, from decisions.jsonl: other events of the same chat, decided within CONTEXT_HOURS
    before `at`, the newest CONTEXT_MESSAGES of them, oldest first, each `author: text` cut to CONTEXT_EXCERPT characters (the
    record may keep more with record_event_full=1; this never sends more). A damaged or unexpected line is skipped. Nothing else is
    read: not the chat, not full_text.json."""
    try:
        with (Path(out) / "decisions.jsonl").open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - CONTEXT_TAIL))
            lines = f.read().split(b"\n")
    except OSError:
        return []
    if size > CONTEXT_TAIL:
        lines = lines[1:]   # the first line may begin before the part that was read
    since, seen, found = at - timedelta(hours=CONTEXT_HOURS), {ev.get("id")}, []
    for line in lines:
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        e = row.get("event") if isinstance(row, dict) else None
        if not isinstance(e, dict) or e.get("kind") != "teams.chat" or e.get("chat_id") != ev.get("chat_id") or e.get("id") in seen:
            continue
        try:
            when = datetime.fromisoformat(str(row.get("at")))
        except ValueError:
            continue
        if when.tzinfo is None or not since <= when <= at:
            continue
        seen.add(e.get("id"))
        author = " ".join(str(e.get("author") or "").split())
        text = " ".join(str(e.get("text") or "").split())
        found.append(_short(f"{author}: {text}" if author else text, CONTEXT_EXCERPT))
    return found[-CONTEXT_MESSAGES:]


def _judge(g, ev, meter, playbooks, context=None, out=None, now=None, batch=None):
    """The graph only: no writer is called. `context` is what _judge_context made (None: the event alone)."""
    if context is None:
        res = graph.run(g, ev, meter, playbooks=playbooks)
    else:
        res = graph.run(g, ev, meter, playbooks=playbooks, state=events.state_of(ev, context))
    res["judge"] = _judge_info(meter)
    res["calibration_key"] = graph.calibration_key(g, playbooks)
    # R33 (learn=1 only): a minutes line that a rule names is recorded only (learn.demote); `out` is the state folder
    return res if out is None else learn.demote(out, g, res, ev, now=now, batch=batch)


def _draft(res, ev, meter, writer, out=None, now=None):
    """The writer, once, for the judgment that stands. Returns (res, held). `out` (R36, writer_precedent=1 only) is the state folder
    the case's earlier decisions are read from; nothing is read without it or at 0."""
    held = []
    t_writer = time.perf_counter()
    precedent = None
    # R36: the first draft of a case gets its earlier decisions (writer_precedent=1); nothing is read for an event with nothing to draft
    if out is not None and writer is not None and writer_mod.targets(res) and memory.writer_enabled():
        probe = {"event_kind": res.get("event_kind"), "event_id": res.get("event_id"), "event": _recorded_event(ev)}
        precedent = memory.writer_lines(out, probe, now=now, text=ev.get("text"), writer_name=getattr(writer, "NAME", ""))
    replies = None
    if out is not None and writer is not None and writer_mod.targets(res):   # K03: nothing is read without a writer or for an event with nothing to draft
        replies = writer_mod.self_replies(out, now, ev.get("thread"))
    drafted_any = writer_mod.apply(res, ev, writer, precedent=precedent, today=writer_mod.today_of(now), self_replies=replies)
    res["perf"] = {"calls": meter.calls, "questions": meter.questions, "judge_sec": round(meter.seconds, 2),
                   "writer_sec": round(time.perf_counter() - t_writer, 2)}
    if drafted_any:
        res["material_event"] = writer_mod.event_material(ev, cut=False)
        # LLM text goes out only after the PM approves its exact wording
        held = [a for a in res["actions"] if a.get("drafted_by") or a.get("held_for")]
    # a kind the PM switched on for real execution never runs by itself, decided by the graph or not
    held += [a for a in res["actions"] if execute.is_gated(a) and a not in held]
    if held and res["outcome"] == "decide":
        # R12: the reason the decision waits for the PM. A draft is the reason only when nothing held it before (no queue, no
        # severe or unsure rule), so the post, brief and toast can say "only the text needs a look" (setting post_kind_mark)
        if (not res.get("needs_human") and not res.get("severe_guard") and not res.get("via_unsure")
                and any(a.get("drafted_by") for a in held)):
            res["held_reason"] = "draft"
        res["needs_human"] = True
    return res, held


def _ends_at_pm(res, writer):
    """Would this judgment end at the PM (a confirmation, a notice, or a draft that waits for approval)? Known before the
    writer is called, so that the chat can be read first and the draft written once."""
    if res.get("needs_human") or res.get("notify"):
        return True
    if res.get("outcome") != "decide":
        return False
    return bool(writer is not None and writer_mod.targets(res)) or any(execute.is_gated(a) for a in res["actions"])


class _PreviewJudgments:
    """Events whose chat could not be read yet (the cycle's opening budget was used up, the person was at the PC, Teams was in use):
    the next cycle continues from the reading. Holds the preview's judgment (what the records keep anyway; None for an event that
    was not judged yet) and how many times the event was put off. KEEP runs from the first time it was put off (a later delay does
    not extend it); after `read_max_defer` delays the preview decides. Dropped when the event is finished."""

    KEEP = 24 * 3600

    def __init__(self, out):
        self.path = Path(out) / "read_pending.json"
        self.data = fsutil.read_json(self.path, {})

    def _live(self, e):
        return isinstance(e, dict) and time.time() - e.get("t", 0) < self.KEEP

    def get(self, key):
        e = self.data.get(key)
        return e.get("res") if self._live(e) else None

    def deferrals(self, key):
        e = self.data.get(key)
        return int(e.get("n", 1)) if self._live(e) else 0

    def put(self, key, res=None):
        self.data = {k: e for k, e in self.data.items() if self._live(e)}
        old = self.data.get(key) or {}
        self.data[key] = {"t": old.get("t", time.time()), "n": int(old.get("n", 0)) + 1, "res": res if res is not None else old.get("res")}
        fsutil.write_atomic(self.path, json.dumps(self.data, ensure_ascii=False))

    def drop(self, key):
        if key in self.data:
            del self.data[key]
            fsutil.write_atomic(self.path, json.dumps(self.data, ensure_ascii=False))


def process(payload, graphs, backend, out, playbooks=None, writer=None, dedup=False, reader=None, measurement_source="local", now=None):
    """Judge every event in `payload`. dedup=True (inbox/daily) skips an event already decided
    by the same graph version, so a retried or re-dropped file does not decide twice.
    `reader` (fulltext.Reader) opens a chat to read it in full, only when needed (see fulltext.py).
    `now` (R18, promises.status_guard) is the time the open promises are counted at; None is the current time."""
    from . import ai_suitability, fulltext
    from . import link as linking
    link_at = now   # R19: the windows of the links are counted from this time (`now` is reused below for the actions)
    context_at = now   # R22: the earlier messages are taken from the 72 hours before this time (None: the current time)
    if playbooks is None:
        playbooks = planner.load_playbooks(DEFAULT_PLAYBOOKS)
    if writer is None:
        writer = writer_mod.get_writer()   # a misspelled KIMERU_WRITER reads as unset: decide without a writer, say so, never park the file
        for key, msg in config.not_allowed():
            if key != "writer":
                continue
            _append(out / "warnings.jsonl", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), key: msg})
    seen = _processed(out) if dedup else set()
    batch = uuid.uuid4().hex[:12]   # R33 (learn=1): the bullets of this payload are one batch (learn.demote: no follow-up of its own)
    results = []
    # the pull's note on when the PC saw the event (R01) is read here and kept out of the event: a measurement, not a judgment input
    note = payload.get("_kimeru") if isinstance(payload, dict) else None
    body = {k: v for k, v in payload.items() if k != "_kimeru"} if isinstance(payload, dict) else payload
    for ev in events.normalize(body):
        arrival = pull.arrival_of(ev, note)
        context = _judge_context(backend, out, ev, context_at) if graphs.get(ev["kind"]) else None   # R22: once per event
        for g in graphs.get(ev["kind"], []):
            key = f"{g['name']}@{_graph_version(g)}:{ev['kind']}:{ev.get('id')}".replace(" ", "_")
            if key in seen:
                continue
            sieve = prefilter.check(g, ev)   # T10: after the graph's own safety rules, before the judge; None unless a rule names the event
            skip = bool(sieve and sieve["applied"])   # prefilter=1: not judged, the graph's record-only (or request-for-information) node takes it
            can_read = reader is not None and ev["kind"] == "teams.chat" and bool(ev.get("chat_id")) and not skip
            read_info, ev_run = None, ev
            meter = Meter(backend)
            pend = _PreviewJudgments(out) if can_read else None
            # put off too often (the person was at the PC, Teams in use, the cycle's limit): the preview decides
            max_defer = fulltext.max_defer()
            # read_max_defer=0: never put off. The chat is tried once; when it cannot be read now, the preview decides (no waiting)
            tired = bool(pend) and max_defer > 0 and pend.deferrals(key) >= max_defer
            if skip:
                res = _judge({**g, "start": sieve["start"]}, ev, meter, playbooks, context, out=out, now=now, batch=batch)
            elif can_read and fulltext.truncated(ev.get("text")):        # the preview is cut off: read before judging
                if tired:
                    read_info = fulltext.gave_up(fulltext.max_defer())
                else:
                    try:
                        ev_run, read_info = fulltext.deepen(reader, ev)   # (over the limit: nothing has been judged yet)
                    except fulltext.BudgetExhausted:
                        if max_defer > 0:
                            pend.put(key)                              # counted: the next cycle tries again, up to read_max_defer times
                            raise
                        read_info = fulltext.gave_up(0)
                res = _judge(g, ev_run, meter, playbooks, context, out=out, now=now, batch=batch)
            else:
                res = pend.get(key) if pend else None                 # a preview judged in an earlier cycle: continue from the reading
                if (res is not None and ai_suitability.requires_assessment(res, meter)
                        and (not isinstance(res.get("ai_suitability"), dict)
                             or res["ai_suitability"].get("assessment_version") != ai_suitability.ASSESSMENT_VERSION)):
                    res = None  # older previews must pass the current evidence gate before continuing
                if res is None:
                    res = _judge(g, ev, meter, playbooks, context, out=out, now=now, batch=batch)
                if can_read and _ends_at_pm(res, writer):              # a decision that ends at the PM: look at the whole chat
                    if tired:
                        read_info = fulltext.gave_up(fulltext.max_defer())
                    else:
                        try:
                            ev_run, read_info = fulltext.deepen(reader, ev)
                        except fulltext.BudgetExhausted:
                            if max_defer > 0:
                                pend.put(key, res)                     # the next cycle reads; it does not judge again
                                raise
                            read_info = fulltext.gave_up(0)
                    if read_info["state"] == "full":
                        res = _judge(g, ev_run, meter, playbooks, context, out=out, now=now, batch=batch)      # the whole text may change the judgment
            if pend:
                pend.drop(key)
            res = promises.status_guard(res, ev_run, out, now)        # R18 (promises=1): a status question from a chat with an overdue promise goes to the PM
            res, held = _draft(res, ev_run, meter, writer, out=out, now=now)   # the draft is written once, for the judgment that stands
            if read_info:
                res["read_full"] = read_info
            # decide runs now; advise actions are only proposed until approved (see notify.collect)
            run_now = [a for a in res["actions"] if a not in held] if res["outcome"] == "decide" else []   # not `now`: the time above
            res["executed"] = [actions.execute(a, dry_run=True) for a in run_now]
            res["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            res["measurement"] = {"schema": 1, "source": measurement_source, "generation": 1,
                                  "ready_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **arrival}
            res["summary"] = events.summary(ev_run)
            kept = fulltext.persistable(ev_run)   # a full text is kept only while the item waits (full_text.json)
            res["event"] = _recorded_event(kept)   # local only: lets `kimeru review` build a labeled example
            if ev_run.get("full") and res.get("material_event"):
                res["material_event"] = {**res["material_event"], "text": kept["text"]}
                res["material_event"].pop("直前のやり取り", None)
            res["graph_key"] = key
            if sieve:   # T10: a new field only on a hit
                res["prefilter"] = {"rule": sieve["rule"], "applied": sieve["applied"]}
            if context is not None:   # R22: the record keeps how many earlier messages the judge was given, never their text
                res["context_used"] = {"earlier": len(context["earlier"])}
            res.update(promises.answer_fields(out, ev, now, arrival=arrival))
            if linking.enabled():   # R19 (link_related=1): the record's link and dup_of; the judge and the writer never see it
                linking.attach(res, ev_run, out, now=link_at)
            elif linking.recurring_enabled():   # R32 (merge_recurring=1): the case's fingerprint, which a recurrence is matched by
                linking.attach_case(res, ev_run)
            if attention.recording():   # R17: whether this item may reach the PC and the phone at once (off: no field, the records are unchanged; R27: also while 休み is read)
                res["attn"] = attention.judge(g, res, ev_run)
            source_key = f"{res.get('graph')}:{res.get('event_id')}:{res.get('node')}"
            source_request = None
            source_material = {}
            if ev_run.get("full"):
                # Seal the approval material before trying a follow-up merge. The merge may
                # then replace the pending case with this scrubbed revision under its old key.
                source_request = fulltext.redact_request(res, ev_run)
                res_keep = fulltext.scrub(res, ev_run["text"], kept["text"])
                held = fulltext.scrub(held, ev_run["text"], kept["text"])
                res = res_keep
                limit = _record_limit()
                for field in EVENT_TEXT:
                    value = (res.get("material_event") or {}).get(field)
                    if isinstance(value, str) and len(value) > limit:
                        excerpt = kept["text"] if field == "text" else _cut(value, limit)
                        source_material[field] = value
                        res = fulltext.scrub(res, value, excerpt)
                        held = fulltext.scrub(held, value, excerpt)
            else:
                # This also stages long material under the new event key. A successful merge
                # moves that short-lived entry to the unchanged case key and removes the old key.
                res, held = _seal_material(res, held, out, source_key, ev_run, merged=False)
            # A follow-up is merged only after all permanent material has been sealed/scrubbed.
            merged = dedup and _merge_into_pending(out, ev, res, source_event=ev_run if ev_run.get("full") else None,
                                                  source_request=source_request, source_key=source_key,
                                                  source_material=source_material)
            if ev_run.get("full") and not merged and res["needs_human"]:
                if not _save_full(out, source_key, ev_run, request=source_request, material=source_material):
                    res["read_full"] = dict(SAVE_FAILED)
            _append(out / "decisions.jsonl", res)
            if merged:
                res["merged"] = True
            else:
                if res["needs_human"]:
                    _append(out / "queue.jsonl", {**res, "actions": held} if held and res["outcome"] == "decide" else res)
                if res.get("notify"):   # the PM should know (paging, P1, today's decision), also when a draft waits for approval
                    _append(out / "notices.jsonl", res)
            if dedup:
                with (out / "processed.txt").open("a", encoding="utf-8") as f:
                    f.write(key + "\n")
                seen.add(key)
            results.append(res)
    return results


def _fmt(r):
    path = " → ".join(f"{s['node']}[{s['edge']}]" for s in r["path"])
    head = f"[{r['outcome'].upper()}{'/人の確認' if r['needs_human'] else ''}] {r['graph']} #{r['event_id']}"
    lines = [head, f"  path: {path} → {r['node']}"]
    if r.get("ai_suitability"):
        from .ai_suitability import summary
        lines.append("  " + summary(r["ai_suitability"]))
    if r["advice"]:
        lines.append(f"  advice: {r['advice']}")
    if r.get("plan"):
        lines.append(f"  plan: {r['plan']['title']} / {r['plan']['summary']}")
    for e in r["executed"]:
        lines.append(f"  {e['status']}: {e['action'].get('type')} {json.dumps({k: v for k, v in e['action'].items() if k != 'type'}, ensure_ascii=False)}")
    return "\n".join(lines)


def _safe_streams():
    """Output must never crash the run: a piped stdout on Windows is cp1252 / cp932 and cannot encode "→" or Japanese.
    Piped output (a scheduler, another program) is UTF-8; a console keeps its encoding but substitutes what it cannot show."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _brief_hour():
    return config.int_value("brief_hour")


class _Parser(argparse.ArgumentParser):
    """No abbreviated options (`--back` for `--backend`): config.apply() reads the command line by the full names,
    so an abbreviation would work for argparse and not reach the settings."""

    def __init__(self, *a, **k):
        k["allow_abbrev"] = False
        super().__init__(*a, **k)

    def error(self, message):
        if self.prog == "kimeru" and "required: cmd" in message:   # only global options, no command
            message += "\n初めてなら: python -m kimeru try（設定なしで、架空の相談 1 件を最後まで見られます）"
        super().error(message)


UNREACHABLE = ("kimeru: 判断モデルに接続できません: {}。Kev を起動する（docs/kev-bundle.md）か、"
               "--backend stub（キーワードの簡易判定）で試してください")
NOT_A_PAYLOAD = "kimeru: {} はイベントの形式ではありません（対応: Teams・監視アラート・ADO・議事録）"


def main(argv=None):
    """The command line. A judge that cannot be reached ends in one line, not a traceback (KIMERU_DEBUG=1 shows it)."""
    try:
        return _main(argv)
    except BackendUnavailable as e:
        if os.environ.get("KIMERU_DEBUG") == "1":
            raise
        print(UNREACHABLE.format(e), file=sys.stderr)
        return 1


def _command_word(argv):
    """The first word that is not a global option or its value."""
    i = 0
    while i < len(argv):
        if argv[i] in ("--graphs", "--playbooks", "--out", "--backend", "--model"):
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return argv[i]
    return None


def _main(argv=None):
    _safe_streams()
    argv_list = list(sys.argv[1:] if argv is None else argv)
    if not argv_list:   # nothing at all: where a first-time user starts (argparse would print 28 commands in English)
        print("kimeru: コマンドがありません。初めてなら python -m kimeru try（設定なしで、架空の相談 1 件を最後まで見られます）。"
              "コマンドの一覧は python -m kimeru -h", file=sys.stderr)
        return 2
    if _command_word(argv_list) is None and "--version" in argv_list:   # before any setting is read; no command is needed
        from . import __version__, stats
        commit = stats.build_id()   # the same functions `config show --share` uses for its first line
        print(f"kimeru {__version__}" + ("" if commit == "unknown" else f" ({commit})"))
        return 0
    if _command_word(argv_list) == "try":   # before any setting is read: the try run reads none of them (tryout.py)
        from . import tryout
        return tryout.main(argv_list)
    # Global options remain usable on either side of a pass-through command.
    normalized, out_value = [], None
    i = 0
    while i < len(argv_list):
        if argv_list[i] == "--out" and i + 1 < len(argv_list):
            out_value = argv_list[i + 1]
            i += 2
            continue
        normalized.append(argv_list[i])
        i += 1
    if out_value is not None:
        argv_list = ["--out", out_value, *normalized]
    broken = None
    try:   # settings: argument > environment > config file > default (read once, here)
        for w in config.apply(argv_list):
            print(f"kimeru: warning: {w}", file=sys.stderr)
    except config.ConfigError as e:
        broken = e   # decided after parsing: some commands must work without a readable config file
    ap = _Parser(prog="kimeru")
    ap.add_argument("--graphs", default=str(DEFAULT_GRAPHS))
    ap.add_argument("--playbooks", default=str(DEFAULT_PLAYBOOKS))
    ap.add_argument("--out", default=None, help="records folder (default: out; the demo uses out\\demo)")
    ap.add_argument("--backend", type=lambda v: v.strip().lower(), choices=["stub", "jev", "kev", "clm"], default=config.value("backend"))
    ap.add_argument("--model", default="jev-latest")
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    sub.add_parser("validate")
    sub.add_parser("health", help="直近の稼働状況と未処理件数を表示")
    from . import watchdog
    watchdog.add_arguments(sub.add_parser("watchdog", help="別プロセスで業務時間中の運転停止を検知"))
    sub.add_parser("evening", help="本日の実績、持ち越しと日報案を表示")
    sub.add_parser("risks", help="直近 7 日の複数の情報源にまたがるリスク候補を表示")
    from . import projects
    projects.add_arguments(sub)
    follow = sub.add_parser("followup", help="回答待ちと再確認の下書きを表示")
    follow_action = follow.add_mutually_exclusive_group()
    follow_action.add_argument("--answered", type=int, metavar="N", help="案件 N の回答受領を記録")
    follow_action.add_argument("--unrelated", type=int, metavar="N", help="案件 N の回答候補を別件として除外")
    follow_action.add_argument("--reminded", type=int, metavar="N", help="案件 N と同じチャットの再確認候補をまとめて催促済みにする")
    prefs = sub.add_parser("preferences", help="履歴から提案された個人の判断基準を確認")
    choice = prefs.add_mutually_exclusive_group()
    choice.add_argument("--enable", metavar="KEY", help="指定した候補を採用")
    choice.add_argument("--disable", metavar="KEY", help="採用済みの基準を解除")
    impact = sub.add_parser("impact", help="今月の処理件数・待ち時間・作業時間の変化を表示")
    from . import quality
    quality.add_arguments(sub.add_parser("quality", help="記録済みの正誤や同じ入力での評価結果を比較"))
    impact.add_argument("--hourly-yen", type=float, help="推定額の計算に使う 1 時間あたりの円単価")
    p_run = sub.add_parser("run")
    p_run.add_argument("files", nargs="+")
    p_w = sub.add_parser("watch")
    p_w.add_argument("inbox")
    p_w.add_argument("--interval", type=float, default=5)
    p_w.add_argument("--once", action="store_true")
    p_dg = sub.add_parser("digest", help="summary of the decisions; --week for the last 7 days in numbers")
    p_dg.add_argument("--week", action="store_true", help="the last 7 days: counts, shares, approvals, agreement")
    p_dg.add_argument("--share", action="store_true", help="with --week: numbers and environment only, safe to paste into an issue")
    p_mem = sub.add_parser("memory", help="the earlier decisions on the same chat, person or work item as #N (read only; the setting memory is not needed)")
    p_mem.add_argument("n", type=int)
    sub.add_parser("owed", help="the replies the PM owes a chat, and how the closed ones ended (sent_watch=1; read only)")
    p_rv = sub.add_parser("review", help="say in the terminal whether automatic decisions were right (Teams is not used)")
    p_rv.add_argument("--limit", type=int, default=20)
    p_cal = sub.add_parser("calibrate", help="tune the threshold coefficients on your reviewed decisions (the model is not called)")
    p_cal.add_argument("--min-questions", type=int, default=100)
    p_cal.add_argument("--allow-wider", action="store_true", help="also propose changes that decide more automatically")
    p_cal.add_argument("--apply", action="store_true", help="write the proposal to the local thresholds file")
    p_cal.add_argument("--revert", action="store_true", help="remove the judge coefficients from the local thresholds file (question entries stay)")
    p_rp = sub.add_parser("replay", help="run your reviewed cases again on today's graphs with the recorded answers (the model is not called; nothing is posted)")
    p_rp.add_argument("--result", default=None, help="folder for replay.json (default: replay under the state folder; --out is the records folder that is read)")
    p_n = sub.add_parser("notify", help="post human-queue items to Teams self chat")
    p_n.add_argument("--send", action="store_true", help="actually press Enter (default: paste only)")
    p_ap = sub.add_parser("approvals", help="read OK/NG/保留/再実行/済 replies from Teams self chat; carries out approved kinds that are switched on")
    p_ap.add_argument("--send", action="store_true", help="send the results and texts ready to copy, and write the ADO comments of OKs given "
                      "without it (default: paste only; those OKs are written by the first run with --send)")
    p_b = sub.add_parser("brief", help="rank today's work; print or post to Teams self chat")
    p_b.add_argument("--top", type=int, default=3)
    p_b.add_argument("--post", action="store_true", help="paste into Teams self chat")
    p_b.add_argument("--send", action="store_true", help="with --post: press Enter")
    p_demo = sub.add_parser("demo", help="replay a scripted PM day (simulated Teams; keyword judge unless --backend kev/jev); writes to out/demo")
    p_demo.add_argument("--scenario", default=str(HERE / "examples" / "demo_day.json"))
    p_demo.add_argument("--pace", type=float, default=1.5, help="seconds between lines (0 = no pauses)")
    p_demo.add_argument("--record", help="also save the run (lines + report) to this file, for --replay")
    p_demo.add_argument("--replay", help="print a recorded run with the same pacing; no model needed")
    p_demo.add_argument("--step", action="store_true", help="presenter mode: wait for Enter before each event")
    p_demo.add_argument("--fresh", action="store_true",
                        help="if --out holds real records, move them to before-demo-<time>/ (never deleted) instead of stopping")
    sub.add_parser("try", help="one fictional case from arrival to the record; reads no setting, starts no process, opens no "
                               "connection; writes to out/try (handled before this parser: see tryout.py)")
    p_rep = sub.add_parser("report", help="HTML page of the decisions in --out")
    p_rep.add_argument("--html", help="output file (default: <out>/report.html)")
    p_rep.add_argument("--hourly-yen", type=float, help="業務効果の推定額に使う時間単価（円）")
    p_d = sub.add_parser("daily", help="pull -> judge -> self-chat queue -> approvals -> morning brief")
    p_d.add_argument("--inbox", default="inbox")
    p_d.add_argument("--once", action="store_true", help="one cycle and exit (for the scheduler)")
    p_d.add_argument("--interval", type=int, default=300, help="seconds between cycles when looping")
    p_d.add_argument("--restart-on-error", action="store_true", help="正常周期後の待機中に異常終了した場合のみ 1 回再起動")
    p_d.add_argument("--idle-token", type=uuid.UUID, help=argparse.SUPPRESS)
    p_d.add_argument("--send", action="store_true", help="actually send self-chat posts (default: paste only)")
    p_d.add_argument("--ado-org", default=config.value("ado_org") or None)
    p_d.add_argument("--ado-project", default=config.value("ado_project") or None)
    p_d.add_argument("--subscription", default=config.value("subscription") or None)
    p_d.add_argument("--brief-hour", type=int, default=_brief_hour())
    p_s = sub.add_parser("schedule", help="register/remove `daily --once --send` every N minutes (Task Scheduler, no admin)")
    p_s.add_argument("action", choices=["install", "remove", "status", "trial-start", "report"])
    p_s.add_argument("--minutes", type=int, default=5)
    p_s.add_argument("--keep-settings", action="store_true", help="remove: leave the settings that install saved as they are")
    p_s.add_argument("--hours", type=float, default=8, help="trial-start: how long the trial runs")
    p_s.add_argument("--sample", action="store_true", help="trial-start: drop one fictional ADO work item that lacks information")
    p_s.add_argument("--since", default=None, help="report: start of the period (ISO local time; default: the trial window)")
    p_s.add_argument("--end-trial", choices=["timer", "manual"], default=None, help="report: record first that the trial is over, and how it ended")
    p_s.add_argument("--write", default=None, help="report: also write the sheet to this file (UTF-8 with BOM)")
    p_s.add_argument("--extra", default="", help="extra args for daily, e.g. \"--subscription s\"")
    p_s.add_argument("--ado-org", default=config.value("ado_org"))
    p_s.add_argument("--ado-project", default=config.value("ado_project"))
    p_push = sub.add_parser("push", help="notification routes for the phone (counts and numbers only)")
    p_push.add_argument("action", choices=["test", "status"])
    p_c = sub.add_parser("config", help="show / set / unset the settings that are not secret, and where each comes from")
    p_c.add_argument("action", choices=["show", "set", "unset", "path"])
    p_c.add_argument("key", nargs="?")
    p_c.add_argument("value", nargs="?")
    p_c.add_argument("--share", action="store_true", help="with show: no path, organization, subscription or address; safe to paste into an issue")
    p_r = sub.add_parser("retry", help="put inbox/done/*.error files back into the inbox (after fixing what parked them)")
    p_r.add_argument("--inbox", default="inbox")
    p_p = sub.add_parser("pull", help="poll ADO / Azure Monitor with your az login into an inbox")
    p_p.add_argument("source", choices=["ado", "alerts", "teams"])
    p_p.add_argument("--include-existing", action="store_true", help="teams: also emit chats already on screen at the first poll")
    p_p.add_argument("--inbox", default="inbox")
    p_p.add_argument("--org")
    p_p.add_argument("--project")
    p_p.add_argument("--subscription")
    p_p.add_argument("--login", action="store_true", help="ado: first `az login` into the organization's tenant")
    p_att = sub.add_parser("attention", help="the senders whose waiting items are announced at once after a chase (interrupt=sittings): list | remove NAME")
    att_sub = p_att.add_subparsers(dest="attention_action", required=True, parser_class=_Parser)
    att_sub.add_parser("list", help="list the senders (read only)")
    p_att_rm = att_sub.add_parser("remove", help="take one sender off the list (the name as list shows it)")
    p_att_rm.add_argument("name")
    p_work = sub.add_parser("work", help="track progress separately from approval and execution")
    work_sub = p_work.add_subparsers(dest="work_action", required=True, parser_class=_Parser)
    work_sub.add_parser("list", help="list approved cases and their explicit progress")
    p_work_set = work_sub.add_parser("set")
    p_work_set.add_argument("case", type=int)
    p_work_set.add_argument("state", choices=["approved", "in_progress", "done", "blocked"])
    p_work_set.add_argument("--owner")
    p_work_set.add_argument("--due")
    p_work_set.add_argument("--completion-condition")
    p_delivery = sub.add_parser("delivery", help="inspect and explicitly resolve an ambiguous self-chat delivery")
    delivery_sub = p_delivery.add_subparsers(dest="delivery_action", required=True, parser_class=_Parser)
    delivery_sub.add_parser("list", help="list ambiguous deliveries without showing their bodies")
    p_reconcile = delivery_sub.add_parser("reconcile", help="settle every ambiguous delivery from one read of the self chat (no questions)")
    p_reconcile.add_argument("--write")
    p_reconcile.add_argument("--drive", action="store_true")
    for action in ("show", "retry", "confirm"):
        p_delivery_action = delivery_sub.add_parser(action)
        p_delivery_action.add_argument("kind", choices=["case", "notice", "outbox", "brief"])
        p_delivery_action.add_argument("target")
        if action == "retry":
            p_delivery_action.add_argument("--confirm-not-sent", action="store_true")
        elif action == "confirm":
            p_delivery_action.add_argument("--confirm-delivered", action="store_true")
    # These handlers own their command-specific parser; forward the remainder before
    # loading graphs, a backend or a writer.
    helps = {"onboarding": "first-week setup checklist (docs/trial-week.md)",
             "trial": "record and report the one-week trial (before/after minutes; docs/trial-week.md)",
             "requirements": "build / approve / status of a local requirements draft (docs/requirements.md)"}
    helps["diagnose"] = "one sheet on unknown deliveries, judgment paths and cycle errors (numbers only; sends nothing)"
    helps["learn"] = "list the threshold cards, the not-needed rules and the writing preferences (learn=1) and their adoptions; revert L<n>, A<n> or S<sig> takes one back (learn.py)"
    helps["dataset"] = "local anonymization candidates and traceable evaluation datasets"
    for name in ("onboarding", "trial", "requirements", "diagnose", "learn", "dataset"):
        passthrough = sub.add_parser(name, help=helps[name])
        passthrough.add_argument("args", nargs=argparse.REMAINDER)
    diag_args = None   # `diagnose` takes its own options (argparse.REMAINDER does not take a first word that starts with --)
    i = 0
    while i < len(argv_list):   # the command is the first word that is not a global option or its value
        if argv_list[i] in ("--graphs", "--playbooks", "--out", "--backend", "--model"):
            i += 2
            continue
        if argv_list[i].startswith("-"):
            i += 1
            continue
        if argv_list[i] == "diagnose":
            argv_list, diag_args = argv_list[:i + 1], argv_list[i + 1:]
        break
    a = ap.parse_args(argv_list)
    if diag_args is not None:
        a.args = diag_args
    if a.out is None:   # the demo gets a folder of its own, so it never meets the records of run / daily / schedule
        a.out = str(Path("out") / "demo") if a.cmd == "demo" else "out"
    out = Path(a.out)
    lists_only = ((a.cmd == "attention" and a.attention_action == "list") or (a.cmd == "work" and a.work_action == "list")
                  or (a.cmd == "followup" and a.answered is None and a.reminded is None and a.unrelated is None)
                  or (a.cmd == "preferences" and a.enable is None and a.disable is None)
                  or (a.cmd == "project" and a.case is None)
                  or (a.cmd == "delivery" and a.delivery_action in ("list", "show"))
                  or (a.cmd == "learn" and a.args in ([], ["list"])) or (a.cmd == "trial" and a.args[:1] == ["report"]))
    if a.cmd not in READ_ONLY and not (a.cmd == "schedule" and a.action in ("remove", "status", "report")) \
            and not lists_only:   # R37: a list writes nothing
        from . import demo as _demo, tryout as _tryout
        used = [f for f in (out, Path(getattr(a, "inbox", None) or "")) if str(f) not in ("", ".") and _tryout.is_try_folder(f)]
        if used:   # the try run's fictional records (an approved case #1) never become real ones
            print(f"kimeru: {used[0]} は体験（python -m kimeru try）の記録フォルダです。架空の記録に本物の記録を混ぜないよう、"
                  "止めました。別の --out を指定するか、このフォルダを消してから実行してください", file=sys.stderr)
            return 2
        try:   # a command that writes real records here: this folder is no longer the demo's to clear
            (out / _demo.MARK).unlink(missing_ok=True)
        except OSError:
            pass
    exempt = (a.cmd in ("config", "delivery", "diagnose", "health") or (a.cmd == "schedule" and a.action in ("remove", "status", "report"))
              or (a.cmd == "watchdog" and not a.watch)
              or (a.cmd == "demo" and a.replay))   # these must work when the file is broken or a value is wrong
    file_ok = exempt and not (a.cmd == "config" and a.action != "path")   # `config show/set/unset` need a readable file
    if broken is not None and not file_ok:
        print(f"kimeru: the config file is broken: {broken}", file=sys.stderr)
        return 2
    if not exempt:
        bad = config.problems()
        if bad:
            for b in bad:
                print(f"kimeru: {b}", file=sys.stderr)
            print("kimeru: fix it with `kimeru config set <setting> <value>` (or unset the environment variable)", file=sys.stderr)
            return 2

    if a.cmd == "watchdog":
        return watchdog.run(out, a)

    if a.cmd == "daily" and a.restart_on_error:
        if a.once or a.idle_token or a.interval < 1 or argv_list.count("--restart-on-error") != 1:
            print("自動再起動は継続運転で --restart-on-error を 1 回だけ指定してください。", file=sys.stderr)
            return 2
        return watchdog.supervise(out, argv_list)

    if a.cmd in ("health", "evening", "risks", "impact", "quality", "followup", "preferences", *projects.COMMANDS):
        from . import guidance, health, impact, overview, promises
        try:
            if a.cmd in projects.COMMANDS:
                text = projects.dispatch(out, a)
            elif a.cmd == "health":
                text = health.render(out)
            elif a.cmd == "evening":
                text = overview.evening(out)
            elif a.cmd == "risks":
                text = overview.risks(out)
            elif a.cmd == "impact":
                text = impact.render(out, hourly_yen=a.hourly_yen)
            elif a.cmd == "quality":
                text = quality.render(out, a)
            elif a.cmd == "followup" and a.reminded is not None:
                text = promises.mark_reminded(out, str(a.reminded))
            elif a.cmd == "followup" and a.unrelated is not None:
                text = promises.mark_unrelated(out, str(a.unrelated))
            elif a.cmd == "followup":
                text = (promises.followup_text(out) if a.answered is None
                        else promises.mark_answered(out, str(a.answered)))
            elif a.enable is None and a.disable is None:
                text = guidance.preferences(out)
            else:
                text = guidance.set_preference(out, a.enable if a.enable is not None else a.disable, a.enable is not None)
        except ValueError as e:
            print(f"kimeru {a.cmd}: {e}", file=sys.stderr)
            return 2
        except (OSError, TypeError, KeyError, AttributeError) as e:
            print(f"kimeru {a.cmd}: 記録を確認してください（{type(e).__name__}）", file=sys.stderr)
            return 1
        print(text)
        return 0

    if a.cmd == "demo":
        from . import demo
        try:
            demo.require_empty_output(out, fresh=a.fresh and not a.replay)
        except ValueError as e:
            print(f"kimeru demo: {e}", file=sys.stderr)
            return 2
        if a.replay:   # fallback for a live talk: same output, no model
            rec = json.loads(Path(a.replay).read_text(encoding="utf-8"))
            demo.replay(a.replay, pace=a.pace, step=a.step)
            if rec.get("report_html"):
                out.mkdir(parents=True, exist_ok=True)
                page = out / "report.html"
                page.write_text(rec["report_html"], encoding="utf-8")
                print(f"    レポート: {page}")
            return 0

    if a.cmd == "diagnose":
        from . import diagnose
        return diagnose.dispatch(a.args, Path(a.out))

    if a.cmd == "learn":   # R21: the cards' adoptions (learn.py); nothing here reads Teams or the judge
        from . import learn
        return learn.dispatch(a.args, out)

    if a.cmd == "attention":   # R37: the senders listed after a chase (attention.py); nothing here reads Teams or the judge
        if a.attention_action == "list":
            rows = attention.listed(out)
            if not rows:
                print("すぐ知らせる送信者はありません")
            for name, why, since in rows:
                reason = {"minutes": "時間が経ってから", "words": "催促の語"}.get(why, "不明")
                print(f"{name} / 理由: {reason} / {since} から")
            return 0
        taken = attention.unlist(out, a.name)
        if taken is None:
            print("kimeru: approvals.json is in use; nothing was changed (try again)", file=sys.stderr)
            return 1
        if not taken:
            print("kimeru: 一致する送信者はありません（kimeru attention list で名前を確かめてください）", file=sys.stderr)
            return 1
        print(f"{a.name} を外しました（次からは、まとめの時刻を待ちます）")
        return 0

    if a.cmd in ("onboarding", "trial", "requirements", "dataset"):
        from . import dataset, onboarding, requirements, trial
        handler = {"onboarding": onboarding, "trial": trial, "requirements": requirements, "dataset": dataset}[a.cmd]
        return handler.dispatch(a.args, Path(a.out))

    if a.cmd == "work":
        from . import work
        if a.work_action == "list":
            rows = work.list_work(out)
            if not rows:
                print("承認済みの作業項目はありません")
            for row in rows:
                print(f"#{row['case']} 改訂 {row['revision']} / 進捗 {row['state']} / 次: {row['next_action']} / "
                      f"担当: {row['owner']} / 期限: {row['due']} / 完了条件: {row['completion_condition']}")
            return 0
        try:
            work.set_state(out, a.case, a.state, owner=a.owner, due=a.due,
                           completion_condition=a.completion_condition)
        except work.WorkError as e:
            print(f"work failed: {e}", file=sys.stderr)
            return 2
        print(f"#{a.case}: 進捗を {a.state} にしました")
        return 0

    if a.cmd == "schedule":
        return schedule(a, out)

    if a.cmd == "config":
        return config_cmd(a)

    if a.cmd == "delivery":
        from . import notify as nt
        if a.delivery_action == "reconcile":
            from . import reconcile
            return reconcile.dispatch([*(["--write", a.write] if a.write else []), *(["--drive"] if a.drive else [])], out)
        if a.delivery_action == "list":
            rows = nt.delivery_pending(out)
            if getattr(rows, "busy", False):
                print("delivery list: another approvals operation is in progress")
                return 1
            print(json.dumps(rows, ensure_ascii=False))
            return 0
        if a.delivery_action == "show":
            text = nt.delivery_show(out, a.kind, a.target)
            if text is None:
                print("not_pending")
                return 1
            print(text)
            return 0
        if a.delivery_action == "retry":
            result = nt.retry_delivery(out, a.kind, a.target, confirm_not_sent=a.confirm_not_sent)
        else:
            result = nt.confirm_delivery(out, a.kind, a.target, confirm_delivered=a.confirm_delivered)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("status") in ("released", "confirmed", "confirmation_required", "not_pending") else 1

    if a.cmd == "push":
        from . import push
        if a.action == "status":
            print("\n".join(push.status_lines(out)))
            return 0
        res = push.test()
        for route, r in res.items():
            print(f"{route}: {r}")
        return 1 if any(v.startswith("failed") or v.startswith("no route") for v in res.values()) else 0

    if a.cmd == "retry":
        from . import daily
        n = daily.retry_errors(a.inbox)
        print(f"retry: {n} file(s) moved back to {a.inbox}")
        return 0

    if a.cmd == "pull":
        from . import pull
        if a.source == "ado" and not all(pull.ado_names(a.org or "", a.project or "")):
            ap.error("pull ado needs --org and --project (or --org with the project URL)")
        if a.source == "alerts" and not a.subscription:
            ap.error("pull alerts needs --subscription")
        try:
            if a.source == "teams":
                n = pull.pull_teams(a.inbox, out, include_existing=a.include_existing)
            elif a.source == "ado":
                if a.login and pull.ado_login(a.org) != 0:
                    print("pull ado failed: az login for the organization's tenant did not finish", file=sys.stderr)
                    return 1
                n = pull.pull_ado(a.org, a.project, a.inbox, out)
            else:
                n = pull.pull_alerts(a.subscription, a.inbox, out)
        except (pull.PullError, RuntimeError) as e:
            print(f"pull {a.source} failed: {e}", file=sys.stderr)
            return 1
        print(f"{a.source}: {n} new -> {a.inbox}")
        return 0

    if a.cmd == "brief":
        from . import brief as br
        built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        since = fsutil.read_json(out / "daily_state.json", {}).get("brief_at")   # unknown: the last 24 hours
        text, _ = br.build(out, _backend(a.backend, a.model), top=a.top, since=since)
        print(text)
        if a.post:
            from . import notify as nt
            delivery = nt.deliver_brief(out, nt.PowerShellBridge(), text, a.send,
                                        datetime.now().astimezone().date().isoformat(), built_at=built_at)
            status = delivery["status"]
            if status == "delivered":
                print("sent (verified self-chat readback)")
            elif status == "pasted":
                print("pasted (not sent)")
            elif status == "already_delivered":
                print("already delivered today")
            elif status == "delivery_unknown":
                print("delivery unknown; inspect with `kimeru delivery show brief brief` and resolve explicitly")
                return 1
            else:
                print(f"brief delivery {status}; no sent confirmation was recorded")
                return 1
        return 0

    if a.cmd in ("notify", "approvals"):
        from . import notify as nt
        bridge = nt.PowerShellBridge()
        try:
            busy = "another approvals run is in progress (the daily cycle, or another window): {}. Try again in a minute."
            if a.cmd == "notify":
                ids = nt.notify(out, bridge, send=a.send, real=True)
                if getattr(ids, "busy", False):   # nothing was posted: say so and fail, so that no check reads it as a post
                    print(busy.format("nothing was posted"))
                    return 1
                print(f"{'posted' if a.send else 'pasted (not sent)'}: {list(ids)}")
            else:
                res = nt.collect(out, bridge, real=a.send, send=a.send, interactive=True)   # without --send an OK records only; the write waits for --send
                if getattr(res, "busy", False):
                    print(busy.format("nothing was read or applied"))
                    return 1
                if getattr(res, "deferred", None):   # not "no replies": nothing was read
                    print(f"approval replies were not read ({res.deferred}); nothing was applied. Try again in a minute.")
                    return 1
                for ch in res:
                    print(f"#{ch['id']} -> {ch['status']}" + (f" ({len(ch['executed'])} actions planned)" if "executed" in ch else ""))
        except Exception as e:  # one readable line instead of a traceback (the check script records it)
            print(f"{a.cmd} failed: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
        return 0

    missing = [p for p in (a.graphs, a.playbooks) if not Path(p).is_dir()]
    if missing:   # neither a clone nor an install with the shared data (paths.py), and no --graphs / --playbooks given
        print(f"kimeru: 判断グラフ／進め方の型のフォルダが見つかりません（{', '.join(missing)}）。"
              "clone したフォルダで python -m kimeru を実行するか、pip / uv tool install で入れ直すか、--graphs と --playbooks を指定してください",
              file=sys.stderr)
        return 2
    if a.cmd == "validate" and any(not any(Path(d).glob("*.json")) for d in (a.graphs, a.playbooks)):
        print(f"kimeru: 検査するものがありません（{a.graphs} と {a.playbooks} を確かめてください）", file=sys.stderr)
        return 2
    try:
        pbs = planner.load_playbooks(a.playbooks)
    except (OSError, ValueError) as e:
        print(f"kimeru: cannot load playbooks: {e}", file=sys.stderr)
        return 2
    if a.cmd == "validate":
        try:
            gs = graph.load_dir(a.graphs, pbs)
        except (OSError, ValueError) as e:
            print(f"kimeru: cannot load graphs: {e}", file=sys.stderr)
            return 2
        if not gs or not pbs:
            print(f"kimeru: 検査するものがありません（判断グラフ {sum(len(v) for v in gs.values())} 件、進め方の型 {len(pbs)} 件。"
                  f"{a.graphs} と {a.playbooks} を確かめてください）", file=sys.stderr)
            return 2
        for pid, pb in pbs.items():
            print(f"ok  playbook {pid} ({len(pb['steps'])} steps)")
        for kind, lst in gs.items():
            for g in lst:
                print(f"ok  {g['name']} ({kind}, {len(g['nodes'])} nodes)")
                for w in graph.lint(g):   # R38: warnings about how a question is written; the graph still passes
                    print(f"warn  {g['name']}: {w}")
        for pid, pb in pbs.items():   # T11: the same warnings for the check questions of a playbook; the exit code stays 0
            for w in graph.lint_playbook(pb):
                print(f"warn  playbook {w}")
        return 0

    if a.cmd == "memory":   # R16: the earlier decisions of #N, in the terminal (nothing is written, nothing is posted)
        from . import memory
        print(memory.show(out, a.n))
        return 0

    if a.cmd == "owed":   # R29: the replies the PM owes a chat (owed.py; read only, nothing is written or posted)
        from . import owed
        print(owed.cli_text(out))
        return 0

    if a.cmd == "digest":
        if a.week or a.share:
            from . import stats
            print(stats.week(out, share=a.share))
            return 0
        return digest(out)

    if a.cmd == "calibrate" and a.revert:
        from . import calibrate
        print("removed the judge coefficients (the question entries from kimeru learn are kept)" if calibrate.revert()
              else "there were no judge coefficients to remove")
        return 0

    if a.cmd == "report":
        from . import report, tryout
        tried = out / "try"
        if out.is_dir() and not any((out / f).exists() for f in ("decisions.jsonl", "approvals.json")) \
                and tryout.is_try_folder(tried):
            print(f"kimeru: {out} には判断の記録がありません。体験の記録は {tried} にあります: "
                  f"python -m kimeru --out {tried} report", file=sys.stderr)
            return 2
        if not out.is_dir():
            print(f"kimeru: 記録フォルダ {out} がありません。--out で記録のあるフォルダを指定してください"
                  f"（体験の記録は python -m kimeru try で {tryout.DEFAULT_OUT} にできます）", file=sys.stderr)
            return 2
        page = Path(a.html) if a.html else out / "report.html"
        if not page.parent.is_dir():
            print(f"kimeru: {page.parent} がありません（--html の書き出し先）", file=sys.stderr)
            return 2
        mode = "try" if tryout.is_try_folder(out) else None
        try:
            if a.hourly_yen is not None:
                import math
                if not math.isfinite(a.hourly_yen) or a.hourly_yen < 0:
                    ap.error("時間単価は 0 以上の有限の金額を入力してください。")
            html = report.build(out, graph.load_dir(a.graphs, pbs), tryout.TITLE if mode else "kimeru 判断レポート",
                                mode=mode, hourly_yen=a.hourly_yen)
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError) as e:
            print(f"kimeru: {out} の記録を読めませんでした（{type(e).__name__}）。KIMERU_DEBUG=1 で詳しく出ます", file=sys.stderr)
            if os.environ.get("KIMERU_DEBUG") == "1":
                raise
            return 1
        page.write_text(html, encoding="utf-8")
        print(page)
        return 0

    try:
        gs = graph.load_dir(a.graphs, pbs)
    except (OSError, ValueError) as e:
        print(f"kimeru: cannot load graphs: {e}", file=sys.stderr)
        return 2
    if a.cmd == "review":
        if not sys.stdin.isatty():
            print("kimeru: review は対話用のコマンドです。端末（PowerShell など）で実行し、1 件ずつ答えてください", file=sys.stderr)
            return 2
        from . import review
        review.run(out, gs, pbs, limit=a.limit)
        return 0
    if a.cmd == "calibrate":
        from . import calibrate
        calibrate.run(out, gs, playbooks=pbs, min_questions=a.min_questions, allow_wider=a.allow_wider, do_apply=a.apply)
        return 0
    if a.cmd == "replay":
        from . import replay
        replay.run(out, gs, pbs, result=a.result)
        return 0
    be = _backend(a.backend, a.model)
    if a.cmd in ("run", "watch"):   # the demo records them only after it has checked the folder and the judge
        _record_warnings(out)
    if a.cmd == "demo":
        from . import demo, report
        page = out / "report.html"
        if not Path(a.scenario).is_file():
            print(f"kimeru: デモの台本が見つかりません（{a.scenario}）。clone したフォルダで python -m kimeru demo を実行するか、"
                  "--scenario を指定してください", file=sys.stderr)
            return 2
        run = lambda: demo.run(a.scenario, gs, be, pbs, process, out, pace=a.pace, step=a.step, fresh=a.fresh)
        try:
            demo.record_to(a.record, run) if a.record else run()
        except (demo.RecordsInTheWay, ValueError) as e:
            print(e, file=sys.stderr)
            return 2
        except BackendUnavailable as e:
            print(UNREACHABLE.format(e), file=sys.stderr)
            return 1
        _record_warnings(out)
        page.write_text(report.build(out, gs, "kimeru デモ: PM の 1 日"), encoding="utf-8")
        print(f"    レポート: {page}")
        if a.record:   # keep the report with the recording so a replay can show it too
            rec = json.loads(Path(a.record).read_text(encoding="utf-8"))
            rec["report_html"] = page.read_text(encoding="utf-8")
            Path(a.record).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            print(f"    記録: {a.record}（当日は --replay {a.record} で再生）")
        return 0
    if a.cmd == "daily":
        from . import daily
        ado = (a.ado_org, a.ado_project) if a.ado_org and a.ado_project else None
        from . import tryout
        with fsutil.exclusive(out / "daily-run.lock", stale_sec=max(86400, a.interval * 2)) as locked:
            if not locked:
                print("同じ記録先で daily が実行中です。重複起動を中止しました。", file=sys.stderr)
                return 2
            while True:
                fsutil.refresh(out / "daily-run.lock")
                if tryout.is_try_folder(out) or tryout.is_try_folder(Path(a.inbox)):
                    print(f"kimeru: 体験（try）の記録フォルダになったので止めました（{out}）", file=sys.stderr)
                    return 2
                r = daily.cycle(out, a.inbox, gs, be, pbs, process, send=a.send, ado=ado,
                                subscription=a.subscription, brief_hour=a.brief_hour, budget=a.interval, real=True)
                print(datetime.now().strftime("%H:%M"), json.dumps(r, ensure_ascii=False), flush=True)
                if a.once:
                    failed = any(isinstance(v, str) and v.startswith("error:") for v in r.values())
                    return 1 if failed or r.get("waiting") else 0
                fsutil.refresh(out / "daily-run.lock")
                if a.idle_token:
                    watchdog.idle(out, a.idle_token, a.interval, r)
                else:
                    time.sleep(a.interval)
    if a.cmd == "run":
        rc = 0
        for f in a.files:   # a file that is not an event is named and skipped: the other files are still judged
            try:
                results = process(json.loads(Path(f).read_text(encoding="utf-8")), gs, be, out, pbs)
            except events.NotAPayload:
                print(NOT_A_PAYLOAD.format(f), file=sys.stderr)
                rc = 1
                continue
            for r in results:
                print(_fmt(r))
        return rc

    inbox = Path(a.inbox)
    done = inbox / "done"
    done.mkdir(parents=True, exist_ok=True)
    from . import tryout
    while True:
        if tryout.is_try_folder(out) or tryout.is_try_folder(inbox):   # a try run wrote here while the loop ran
            print(f"kimeru: 体験（try）の記録フォルダになったので止めました（{out}）", file=sys.stderr)
            return 2
        for f in events.inbox_files(inbox):
            try:
                for r in process(events.read_inbox_file(f), gs, be, out, pbs, dedup=True):
                    print(_fmt(r), flush=True)
                f.replace(done / f.name)
            except BackendUnavailable as e:   # keep the file; retried next round (decided events are skipped)
                print(f"waiting: {e}", file=sys.stderr, flush=True)
                break
            except events.NotAPayload:   # not an event file: named in one line and parked like the other bad files
                print(NOT_A_PAYLOAD.format(f.name), file=sys.stderr, flush=True)
                f.replace(done / (f.name + ".error"))
            except Exception as e:  # keep the loop alive; park the bad file
                print(f"error {f.name}: {e}", file=sys.stderr, flush=True)
                f.replace(done / (f.name + ".error"))
        if a.once:
            return 0
        time.sleep(a.interval)


def _record_warnings(out):
    """Values that were not allowed (and so replaced by their default) are also kept in warnings.jsonl: run, watch and demo
    would otherwise show them on the screen only (daily writes them to daily.log.jsonl)."""
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        for w in config.WARNINGS:
            _append(out / "warnings.jsonl", {"at": at, "config": w})
    except OSError:
        pass


def digest(out):
    """Daily summary: counts by outcome and the human queue."""
    p = out / "decisions.jsonl"
    if not p.exists():
        print("no decisions yet")
        return 0
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    n = len(rows)
    dec = sum(r["outcome"] == "decide" for r in rows)
    q = [r for r in rows if r["needs_human"]]
    print(f"判断 {n} 件: 自動決定 {dec} / アドバイス {n - dec}（うち人の確認 {len(q)}）")
    from . import stats
    line = stats.perf_line(rows)
    if line and not any((r.get("judge") or {}).get("name") == "Jev" for r in rows):
        print(line)
    for r in q:
        print(f"- [{r['event_kind']} #{r['event_id']}] {r['advice']}")
    return 0


def config_cmd(a):
    if a.share and a.action != "show":
        print("kimeru: --share goes with `config show` only", file=sys.stderr)
        return 2
    if a.action == "path":
        print(config.path())
        return 0
    if a.action == "show" and a.share:
        from . import stats
        print(stats.config_share())
        return 0
    if a.action == "show":
        print(f"config file: {config.path()}" + ("" if config.path().exists() else "  (not created yet)"))
        width = max(len(k) for k in config.SETTINGS)
        print(f"{'setting'.ljust(width)}  {'value':<40}  source")
        for k, v, src in config.rows():
            print(f"{k.ljust(width)}  {(v or '-'):<40}  {src}")
        print("secrets (environment variables; the value is never shown): "
              + ", ".join(f"{n}={'set' if on else 'not set'}" for n, on in config.secrets_status().items()))
        from . import push
        for line in push.status_lines(Path(a.out)):   # includes why a route is resting
            print(line)
        return 0
    try:
        if a.action == "set":
            if not a.key or a.value is None:
                print("kimeru: config set needs a setting and a value", file=sys.stderr)
                return 2
            val = a.value
            if a.key == "push_webhook_body" and val.startswith("@"):   # quotes do not survive every shell: the body comes from a file
                try:
                    val = Path(val[1:]).read_text(encoding="utf-8-sig").strip()
                except (OSError, UnicodeDecodeError) as e:
                    raise config.ConfigError(f"cannot read {val[1:]} ({type(e).__name__})") from None
            config.set_value(a.key, val)
            print(f"set {a.key} in {config.path()}")
            if a.key == "execute":
                from . import execute
                for t in execute.unsupported():
                    print(f"kimeru: '{t}' は未対応です（実行できるのは {', '.join(execute.SUPPORTED)} だけ）。この種類は、これまでどおり記録のみです")
        else:
            if not a.key:
                print("kimeru: config unset needs a setting", file=sys.stderr)
                return 2
            print(("unset " if config.unset_value(a.key) else "was not set: ") + a.key)
    except config.ConfigError as e:
        print(f"kimeru: {e}", file=sys.stderr)
        return 2
    return 0


TASK = "kimeru-daily"
# commands that never write records into --out (the demo manages its own mark)
READ_ONLY = ("demo", "validate", "config", "report", "digest", "push", "diagnose", "memory", "owed", "replay",
             "health", "watchdog", "evening", "risks", "impact", "quality", "changes", "meeting", "handover", "workload", "--help")
SCHEDULE_SENDS_NOTE = ("note: このタスクは自分とのチャットへ実際に投稿します（daily --once --send）。"
                       "貼り付けだけにしたいときは手動で daily --once を使ってください。"
                       "止めるときは python -m kimeru schedule remove")


def _trial_command(a, out):
    """`schedule trial-start` (record the window, optional fictional item) and `schedule report` (the result sheet). The task itself
    is registered by tools/setup-managed.ps1; nothing here touches the Task Scheduler."""
    from . import autorun
    if a.action == "trial-start":
        ado = bool(getattr(a, "ado_org", "") and getattr(a, "ado_project", ""))
        rec = autorun.start_trial(out, hours=a.hours, minutes=a.minutes, ado=ado, sample=a.sample,
                                  org=getattr(a, "ado_org", "") or "", project=getattr(a, "ado_project", "") or "",
                                  inbox=out / "inbox")
        print("end=" + rec["end"])
        for line in autorun.start_notes(rec):
            print(line)
        return 0
    if a.end_trial:
        autorun.mark_ended(out, a.end_trial)
    since = None
    if a.since:
        since = autorun._local(a.since)
        if since is None:
            print(f"kimeru: --since is not a time: {a.since}", file=sys.stderr)
            return 2
    for line in autorun.write_report(out, dest=a.write, since=since):
        print(line)
    return 0


def _install_record():
    return config.state_dir() / "schedule_install.json"


def _read_raw_or_empty():
    try:
        return config.read_raw()
    except config.ConfigError:
        return {}


def _remember_install_settings(before, after):
    """`schedule install`: keep the names it changed and their values from before the first install, so `remove` can put them back.
    A name already in the record keeps its first value (a second install must not take the first install's value as the original)."""
    p = _install_record()
    try:
        rec = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
        rec = rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        rec = {}
    for k in config.SETTINGS:
        if after.get(k) == before.get(k):
            continue
        if k not in rec:
            rec[k] = {"was": before[k]} if k in before else {}   # no "was" = there was no such setting
        rec[k]["set"] = after.get(k)   # what install wrote: remove puts back only a value the PM has not changed since
    if rec:
        try:
            fsutil.write_atomic(p, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
        except OSError as e:
            print(f"note: install 前の設定を記録できませんでした（remove で戻せません）: {type(e).__name__}")


def _restore_install_settings():
    """`schedule remove`: put back what install changed (a setting that did not exist before is removed), then drop the record.
    No record = nothing to do. A failure is reported and never stops the removal; the record stays so it can be tried again."""
    p = _install_record()
    if not p.exists():
        return []
    try:
        rec = json.loads(p.read_text(encoding="utf-8-sig"))
        values = config.read_raw()
        names, changed = [], []
        for k, v in (rec.items() if isinstance(rec, dict) else []):
            if k in config.SETTINGS and isinstance(v, dict):
                if "set" in v and values.get(k) != v["set"]:   # changed by hand after install: the PM's value stays
                    changed.append(k)
                    continue
                if "was" in v:
                    values[k] = v["was"]
                else:
                    values.pop(k, None)
                names.append(k)
        config._write(values)
        if changed:
            print(f"install のあとに変えた設定は、そのままにしました: {' / '.join(changed)}")
        p.write_text("{}\n", encoding="utf-8")   # a file cannot always be deleted here: an empty record is the same as none
        try:
            p.unlink()
        except OSError:
            pass
        return names
    except (OSError, ValueError, config.ConfigError) as e:
        print(f"note: 設定を戻せませんでした（{type(e).__name__}）。python -m kimeru config unset <名前> で戻せます")
        return []


def schedule(a, state_out=None):
    """Windows Task Scheduler entry that runs one daily cycle every N minutes as the
    current user (no admin). The task calls a tiny hidden VBS runner in the data folder,
    so no console window flashes and the /TR command stays short whatever the repo path."""
    import subprocess
    _safe_streams()   # the notes below are Japanese: a cp1252 pipe (Task Scheduler, CI) must not crash on them
    if a.action in ("trial-start", "report"):
        return _trial_command(a, Path(a.out))
    if a.action == "remove":
        rc = subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"]).returncode
        out = Path(a.out).resolve()
        restored = []
        if getattr(a, "keep_settings", False):
            pass
        elif rc == 0:
            restored = _restore_install_settings()
        elif _install_record().exists():   # the task is still there: the settings it runs with stay, and so does the record
            print("タスクを消せなかったので設定は戻していません（記録は残してあります。消せたあとにもう一度 schedule remove）")
        kept = [k for k in ("backend", "ado_org", "ado_project") if config.SOURCES.get(k) == "file" and k not in restored]
        print(f"残るもの: {out / 'run-daily.vbs'}（自動運転の起動用。手で消せます）")
        if restored:
            print(f"install で保存した設定を、install より前に戻しました: {' / '.join(restored)}（残したいときは schedule remove --keep-settings）")
        print(f"保存した設定: {config.path()}" + (f" の {' / '.join(kept)}（python -m kimeru config unset <名前> で戻せます）" if kept else "（install で保存したものはありません）"))
        print(f"記録: {out}（同僚のメッセージの抜粋と取り込んだ原本を含みます。消し方は docs/usage.md の「止める・消す」）")
        return rc
    if a.action == "status":
        rc = subprocess.run(["schtasks", "/Query", "/TN", TASK, "/FO", "LIST"]).returncode
        from . import daily
        for line in daily.status_lines(Path(a.out)):
            print(line)
        return rc
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    runner = pyw if pyw.exists() else exe
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    backend = f"--backend {a.backend}"   # always: the environment must not change the judge of a scheduled run
    ado = getattr(a, "ado_org", ""), getattr(a, "ado_project", "")
    extra = (f'--ado-org "{ado[0]}" --ado-project "{ado[1]}" ' if all(ado) else "") + (a.extra or "")
    # the settings in effect now are kept in the config file: the scheduled runs read it (a task has no shell profile)
    before = _read_raw_or_empty()
    saved = config.save_effective({"backend": a.backend, "ado_org": ado[0], "ado_project": ado[1]})
    _remember_install_settings(before, _read_raw_or_empty())
    # the state folder is carried over (the task has no shell profile, and the config file lives there); the other
    # machine-specific variables (KIMERU_WRITER_CMD, KIMERU_*_EXE) are not: set them as user environment variables
    state = f'set "KIMERU_STATE_DIR={os.environ["KIMERU_STATE_DIR"]}" && ' if os.environ.get("KIMERU_STATE_DIR") else ""
    # a clone runs from its own folder; an install (pip / uv tool) has no folder of its own to write in (its share folder can be
    # read-only and goes away on uninstall): the task works in the state folder, where setup-managed keeps its files
    workdir = HERE if paths.is_clone() else config.state_dir()
    if workdir != HERE:
        workdir.mkdir(parents=True, exist_ok=True)
    line = (f'cmd /c {state}cd /d "{workdir}" && "{runner}" -m kimeru --out "{out}" {backend} daily --once --send '
            f'--inbox "{out / "inbox"}" {extra}').strip()
    vbs = out / "run-daily.vbs"
    # VBS string literal: double every quote; window style 0 = hidden, wait for completion
    # window style 0 = hidden, wait for completion; WScript.Quit passes the exit code on, so the task's "last result" is real
    vbs.write_text('WScript.Quit CreateObject("WScript.Shell").Run("' + line.replace('"', '""') + '", 0, True)\n', encoding="utf-16")  # WSH reads UTF-8 as ANSI: Japanese paths break
    tr = f'wscript.exe "{vbs}"'
    r = subprocess.run(["schtasks", "/Create", "/TN", TASK, "/SC", "MINUTE", "/MO", str(a.minutes),
                        "/TR", tr, "/F", "/RL", "LIMITED"])
    print(("installed: " if r.returncode == 0 else "failed: ") + tr)
    print("runs: " + line)
    if workdir != HERE:
        print(f"note: pip / uv tool install で入れているため、自動運転の作業フォルダは状態フォルダ {workdir} です（記録は {out}）")
    print(f"settings kept in {config.path()}: {', '.join(saved) or '(none)'}")
    # the task always runs with --send (unlike a manual daily, which only pastes): say so where the user sees it
    print(SCHEDULE_SENDS_NOTE)
    from . import daily as _daily
    keep = _daily.inbox_done_keep_days()
    print(f"note: 取り込んだ原本（{out / 'inbox' / 'done'}、全文を含む）は "
          + (f"{keep} 日で消します（設定 inbox_done_keep_days。0 で消さない）" if keep else "自動では消しません（設定 inbox_done_keep_days=0）"))
    return r.returncode
