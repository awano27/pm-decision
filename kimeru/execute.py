"""Carry out an approved action for real: ADO comments and the priority of a work item, and only for the kinds the PM switched on.

Default: nothing is executed (approving records a plan, as before). `config set execute ado.comment` / `ado.update` turns on the
kinds that are implemented here. The rules:

  - a switched-on kind is never executed by itself: even a decision the graph made automatically waits for an approval;
  - what is written is the text the approval post showed, word for word, signature line included: it is fixed when the post is made
    (`freeze`, saved as exec_text) and a later change of the settings does not change it. An item posted before execution was
    switched on has no such text: an OK does not write, the post is shown again with the text and the target;
  - only the daily and approvals paths execute (`real=True`); the demo, eval scripts, `run` and `watch` only record;
  - the comment is sent as plain text (`<` and `&` escaped); the check for the same text compares what ADO stored, whether it wrapped
    the comment in tags or kept the escapes, with the approved text
  - each action has an idempotency key and a state saved BEFORE the call ("running") and after it: "done" (with the external id),
    "failed" (sure that nothing was written) or "unknown" (a timeout, a dropped connection, 502-504, or a failure to record after
    the write: it may have been written). "running"/"unknown" is never executed again on its own: the PM checks ADO, then answers
    `済 N` (it is there: closed) or `再実行 N` (run again; ADO is asked first whether the same text is already there);
  - a failure never cancels the approval; running it again is the PM's command, and one `再実行 N` reply acts once;
  - the target (organization / project) recorded when the work item was pulled must equal the settings, or nothing is written;
    an item with no recorded origin is shown as "not written" in the post, and OK records the plan only (state "skipped": not a failure);
  - a lock file lets one run at a time change approvals.json (collect, notify, the merge of a follow-up message, purge); its owner is
    known by its process id: a lock of a live process is never taken over, that of a dead one is; the check for the same text reads every page of comments;
    when that read fails on a redo, an unknown result stays unknown (`済 N` still works);
  - the result goes back to the self chat through an outbox (kept until it is really posted), and every attempt, `running`
    included, is written to executions.jsonl;
  - teams.reply is sent only by `送る N` (reply_request), never by an OK: once, within 48 hours of the OK (REPLY_WINDOW), to the 1 対 1
    chat the event came from, with the text and
    the chat fixed when the approval post was made (freeze, reply_text / reply_chat). Without --send the request is only recorded;
    the next --send run sends it. teams.post is never sent: approving one returns a post with the text alone, ready to copy.

ado.update writes one field only, the priority (Microsoft.VSTS.Common.Priority, 1-4); any other field of the action stays a plan.
The post shows the work item, the change (now -> new) and the revision the decision saw (`rev`, recorded by `pull ado`); OK approves
exactly that (`exec_update`, with a digest of target + change + revision). Before writing, ADO is read: a priority that already has
the new value is not written again (done, "existing"); a revision that moved since the post is not written either: the item goes
back to waiting with the new revision and value and is posted again for a new OK ("stale"). The write itself is a JSON Patch that
tests the revision first, so ADO refuses it if the work item changes in between. A response that does not show the new revision and
value is "unknown", never a success; `再実行 N` reads ADO again first. Writing the priority is not the end of the work: the
progress of the case (`work set`) stays the PM's.

Authentication is the PM's own `az` sign-in, the token in memory only; organization and project come from the settings.
Tokens, tenant ids and URL queries never reach a record or a message.
"""
import hashlib
import html
import http.client
import json
import re
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, fsutil, pull

SUPPORTED = ("ado.comment", "ado.update", "teams.reply")
SIGNATURE = "\n\n（kimeru が下書きし、本人が承認した文面です）"
SIGNATURE_FIXED = "\n\n（kimeru の定型文を、本人が承認した文面です）"   # the graph's own sentence: nothing was drafted
_OWN_SIGN_OFF = re.compile(r"\s*(?:—|--?)\s*kimeru\s*$")
SEND_READY = ("teams.reply", "teams.post")
FIELD = {"teams.reply": "text", "teams.post": "text", "ado.comment": "text"}
REPLY_KINDS = ("teams.reply",)   # sent by `送る N` (reply_request), never by an OK
REPLY_KEYS = ("reply_text", "reply_chat", "reply_to", "reply_skip")   # what freeze keeps for a reply
# why a reply is not sent (the record keeps the word; the post says it in words)
NOT_ENABLED, NOT_TARGET, NOT_FROZEN = "not_enabled", "not_target", "not_frozen"
CHAT_ID = re.compile(r"^[0-9A-Za-z:@._\-]{3,120}$")   # the ids a chat list gives: nothing else is passed to the link or the script
PRIORITY = "Microsoft.VSTS.Common.Priority"   # the one field ado.update writes


def requested():
    return [t.strip() for t in config.value("execute").split(",") if t.strip()]


def enabled_types():
    """The kinds that are switched on AND implemented."""
    return {t for t in requested() if t in SUPPORTED}


def unsupported():
    return [t for t in requested() if t not in SUPPORTED]


def signature_on():
    return config.value("execute_signature") != "0"


def is_gated(action):
    return action.get("type") in enabled_types()


def gated_ok(action):
    """Switched on AND carried out by an OK (the ADO comments). A reply is never carried out by an OK: `送る N` sends it."""
    return is_gated(action) and action.get("type") not in REPLY_KINDS


def idem_key(item_key, index, action):
    body = f"{item_key}|{index}|{action.get('type')}|{action.get('id')}|{action.get('exec_text') or action.get(FIELD.get(action.get('type'), 'text'), '')}"
    if action.get("exec_digest"):   # ado.update: the approved change (a new revision after a new OK is a new execution)
        body += "|" + action["exec_digest"]
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]


def frozen(action):
    """True when the approval post fixed what OK carries out (a comment's text, or a priority change)."""
    return bool(action.get("exec_text") or action.get("exec_update"))


def _priority(v):
    """A priority ADO accepts (1-4), or None."""
    return v if type(v) is int and 1 <= v <= 4 else None


NO_PRIORITY = "優先度の変更を含まないため（kimeru が書けるのは優先度だけ）"   # e.g. a tag only: recorded, and not reported after each OK


def update_plan(rec, action):
    """(plan, None) for an ado.update that can be carried out, or (None, why not). The plan is what the post shows and OK approves:
    the work item, the priority now and the new one, and the revision the decision saw."""
    fields = action.get("fields") if isinstance(action.get("fields"), dict) else {}
    if PRIORITY not in fields:
        return None, NO_PRIORITY
    to = _priority(fields[PRIORITY])
    if to is None:
        return None, "優先度の値が 1〜4 の整数ではないため"
    wid = str(action.get("id") or "").strip()
    if not wid.isdigit():
        return None, "作業項目の番号が分からないため"
    seen = action.get("ado_seen") if isinstance(action.get("ado_seen"), dict) else None   # what ADO said when the change went stale
    ev = rec.get("event") or {}
    rev = seen["rev"] if seen else ev.get("rev")
    if type(rev) is not int or rev < 1:
        return None, "判断したときの作業項目の改訂番号が記録されていないため"
    now = seen.get("priority") if seen else ev.get("priority")
    return {"work_item": wid, "field": PRIORITY, "from": _priority(now), "to": to, "rev": rev,
            "others": sorted(k for k in fields if k != PRIORITY)}, None


def update_digest(org, project, plan):
    body = json.dumps([str(org).strip().lower(), str(project).strip().lower(), plan.get("work_item"), plan.get("field"),
                       plan.get("from"), plan.get("to"), plan.get("rev")], ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def _clean(text):
    """No token, tenant/guid or URL in anything that is stored or shown."""
    t = re.sub(r"https?://\S+", "<url>", str(text))
    t = re.sub(r"Bearer\s+\S+", "Bearer <token>", t)
    t = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "<id>", t)
    return t[:160]


def comment_text(action):
    text = str(action.get("text", ""))
    if not signature_on():
        return text
    if action.get("drafted_by"):
        return text + SIGNATURE
    return _OWN_SIGN_OFF.sub("", text) + SIGNATURE_FIXED   # a fixed sentence signs itself: one signature line, not two


def current_target():
    """(organization, project) the settings name now."""
    return pull.ado_names(config.value("ado_org"), config.value("ado_project"))


NO_ORIGIN = "取り込み元が記録されていない"


def origin_of(rec):
    """(organization, project) recorded when the work item was pulled, or ("", "") when it is not recorded."""
    o = (rec.get("event") or {}).get("origin") or {}
    return pull.ado_names(o.get("org"), o.get("project"))


def where_of(item, action):
    """{"org", "project"} for a record of executions.jsonl: the origin of the work item, else the target that was fixed / set."""
    o_org, o_project = origin_of(item["record"])
    if o_org and o_project:
        return {"org": o_org, "project": o_project}
    tg = action.get("exec_target") or {}
    if not tg.get("org"):
        org, project = current_target()
        tg = {"org": org, "project": project}
    return {"org": tg.get("org") or "", "project": tg.get("project") or ""}


def reply_target_ok(rec, action):
    """True when a reply may be sent: the event is a teams.chat in a 1 対 1 chat (chat_kind oneOnOne, not through a mention), and the
    action names that same chat id. A new destination is never made."""
    ev = rec.get("event") or {}
    cid = str(action.get("chat_id") or "")
    return (rec.get("event_kind") == "teams.chat" and ev.get("chat_kind") == "oneOnOne" and not ev.get("mentions_me")
            and bool(cid) and cid == str(ev.get("chat_id") or "") and bool(CHAT_ID.match(cid)))


def _counterpart_rec(rec):
    """The other person's name, on one line and at most 40 characters (the author of the message the reply answers); `相手` when the
    record has none."""
    for src in (rec.get("event"), rec.get("material_event")):
        name = " ".join(str(src.get("author") or "").split()) if isinstance(src, dict) else ""
        if name:
            return name if len(name) <= 40 else name[:39] + "…"
    return "相手"


def freeze(rec, real):
    """Called when an approval post is made. Fixes, per switched-on action, the exact text that OK will write and the target it
    will be written to (both are shown in the post). Without `real` (demo, eval, run, watch) nothing is fixed and nothing is
    shown: a stale one is removed. A reply is fixed the same way, but it is sent by `送る N` only: its text, its chat and the
    name of the other person are kept as reply_*; a reply that cannot go to a 1 対 1 chat keeps reply_skip (the post says so)."""
    o_org, o_project = origin_of(rec)
    for a in rec.get("actions", []):
        if real and is_gated(a) and a.get("type") in REPLY_KINDS:
            for k in REPLY_KEYS:
                a.pop(k, None)
            if reply_target_ok(rec, a):
                a["reply_text"] = str(a.get("text") or "")
                a["reply_chat"] = str(a.get("chat_id"))
                a["reply_to"] = _counterpart_rec(rec)
            else:
                a["reply_skip"] = NOT_TARGET
            continue
        if real and is_gated(a):
            org, project = current_target()
            a["exec_target"] = {"org": org, "project": project}
            for k in ("exec_text", "exec_update", "exec_digest"):
                a.pop(k, None)
            if not (o_org and o_project):   # nothing says where the work item came from: OK records the plan and writes nothing
                a.pop("exec_origin", None)
                a["exec_skip"] = NO_ORIGIN
                continue
            a["exec_origin"] = {"org": o_org, "project": o_project}
            a.pop("exec_skip", None)
            if a.get("type") == "ado.update":
                plan, why = update_plan(rec, a)
                if plan:
                    a["exec_update"] = plan
                    a["exec_digest"] = update_digest(o_org, o_project, plan)
                else:   # nothing kimeru can write: OK records the plan only (state "skipped": not a failure)
                    a["exec_skip"] = why
            else:
                a["exec_text"] = comment_text(a)
        else:
            for k in ("exec_text", "exec_update", "exec_digest", "exec_target", "exec_origin", "exec_skip") + REPLY_KEYS:
                a.pop(k, None)


def _same_target(a, b):
    return [str(x).strip().lower() for x in a] == [str(x).strip().lower() for x in b]


def _target(action):
    return f"作業項目 {action.get('id')}"


class _Refused(RuntimeError):
    """Stopped before anything was sent: a definite failure."""


class _AmbiguousResponse(RuntimeError):
    """The write may have reached ADO, but its response did not identify the created comment."""


def ambiguous(e):
    """True when the write may have reached ADO although the call did not come back cleanly."""
    if isinstance(e, _AmbiguousResponse):
        return True
    if isinstance(e, (TimeoutError, ConnectionError, http.client.HTTPException, OSError)):   # URLError and socket.timeout are OSErrors
        return True
    msg = str(e)
    m = re.match(r"HTTP (\d{3})\b", msg)
    if m:
        return m.group(1) in ("502", "503", "504")
    if msg.startswith("network error for"):
        return True
    m = re.search(r"not a JSON answer \(HTTP (\d+)\)", msg)
    if m:
        return m.group(1) != "203"     # 203 is the sign-in page: nothing was written
    return False


# a tag opens with a name (`<div>`, `</p>`, `<br/>`, `<a href="…">`): a `<` followed by a space, a digit or a symbol is text, so a
# sentence such as "a < 3 or b > 5" is never cut between its `<` and a later `>`
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")


def _fold(text):
    return " ".join(str(text or "").split())


def _plain(text):
    """The form of a comment AS ADO STORES IT, for the comparison: tags removed (ADO may wrap the comment in `<div>`…), HTML escapes
    resolved (`&lt;` is a `<`), white space folded. The text we send is escaped first (see `_escaped`), so every `<` of the
    approved text is an escape here and is never taken for a tag: `<b>` and `List<String>` keep what they say, and two sentences that
    differ between a `<` and a later `>` stay different."""
    return _fold(html.unescape(_TAG.sub(" ", str(text or ""))))


def _plain_approved(text):
    """The approved text for the same comparison: escapes resolved and white space folded, and no tag removed (a `<b>` the PM
    approved is text)."""
    return _fold(html.unescape(str(text or "")))


def _wanted(text):
    """The forms of the approved text that a stored comment may have after _plain: as typed, or with its escapes resolved."""
    return {_fold(text), _plain_approved(text)}


def _escaped(text):
    """What is sent to ADO: the comment is shown as plain text, so a `<` and a `&` are escaped (a `<b>` must not become bold text,
    or vanish as a tag). Line breaks are sent as they are."""
    return html.escape(str(text), quote=False)


MAX_PAGES = 100


def _existing_comment(base, wid, text, http, token):
    """The id of a comment on the work item that already has this text (read only, every page), or None."""
    want = _wanted(text)
    cont, seen = None, set()
    for _ in range(MAX_PAGES):
        fsutil.heartbeat()
        url = f"{base}/{wid}/comments?api-version=7.1-preview.4&$top=200"
        if cont:
            url += "&continuationToken=" + urllib.parse.quote(str(cont), safe="")
        res = http("GET", url, token, None) or {}
        for c in res.get("comments", res.get("value", [])) or []:
            if _plain(c.get("text")) in want:
                return c.get("id") or "?"
        cont = res.get("continuationToken")
        if not cont or cont in seen:
            return None
        seen.add(cont)
    raise RuntimeError("too many pages of comments")


def inspect_comment(wid, marker, text, http=None, token_fn=None):
    """For the check on a real PC (tools/check.ps1 T22): how ADO stored the comment that was written (read only, every page).
    The comment is found by `marker`, a phrase of the text. Returns counts and booleans only, never text:
    {"found": n comments with the marker, "wrapped_in_tags": ADO put tags around it, "escaped": it kept the `<` as `&lt;`,
    "same_text_check": the check for the same text (_existing_comment) finds it}."""
    http = http or pull.http_json
    org, project = current_target()
    token = (token_fn or _token)(org)
    base = f"https://dev.azure.com/{urllib.parse.quote(org)}/{urllib.parse.quote(project)}/_apis/wit/workItems"
    stored, cont, seen = [], None, set()
    for _ in range(MAX_PAGES):
        url = f"{base}/{wid}/comments?api-version=7.1-preview.4&$top=200"
        if cont:
            url += "&continuationToken=" + urllib.parse.quote(str(cont), safe="")
        res = http("GET", url, token, None) or {}
        stored += [str(c.get("text") or "") for c in (res.get("comments", res.get("value", [])) or []) if marker in str(c.get("text") or "")]
        cont = res.get("continuationToken")
        if not cont or cont in seen:
            break
        seen.add(cont)
    return {"found": len(stored), "wrapped_in_tags": any(_TAG.search(t) for t in stored),
            "escaped": any("&lt;" in t or "&amp;" in t for t in stored),
            "same_text_check": any(_plain(t) in _wanted(text) for t in stored)}


class _CheckFailed(_Refused):
    """The read that asks whether the same text is already there failed: nothing was sent, and nothing more is known."""


class _Stale(_Refused):
    """ado.update: the work item changed since the approval post (another revision). Nothing was sent; a new OK is needed."""

    def __init__(self, rev, priority):
        super().__init__(f"承認の後に作業項目が更新されていました（改訂 {rev}）")
        self.rev, self.priority = rev, priority


def _check_target(action, item, org, project):
    """The work item's recorded origin, the settings and the target the approval post showed must be one place."""
    o_org, o_project = origin_of(item["record"])
    if not o_org or not o_project:
        raise _Refused("この作業項目の取り込み元（組織・プロジェクト）が記録されていないため、書きません")
    if not _same_target((o_org, o_project), (org, project)):
        raise _Refused(f"作業項目の取り込み元（{o_org}/{o_project}）と、設定の宛先（{org}/{project}）が違うため、書きません")
    fz = action.get("exec_target") or {}
    if fz and not _same_target((fz.get("org"), fz.get("project")), (org, project)):
        raise _Refused("承認の投稿に示した宛先と、今の設定が違うため、書きません")


def _write_ado_update(action, item, http, token_fn):
    """ado.update: the approved priority change, only while ADO still has the revision the post showed. ADO is always read first,
    so a run again (`再実行`) after an unknown result needs no other check. Returns the result, or
    raises _Refused (nothing sent; _Stale when the work item moved on), _AmbiguousResponse (it may have been written)."""
    org, project = current_target()
    if not org or not project:
        raise _Refused("ADO の組織とプロジェクトが設定されていません（config set ado_org / ado_project）")
    plan = action.get("exec_update")
    if not isinstance(plan, dict):
        raise _Refused("承認の投稿で確定した変更内容がありません（書きません）")
    _check_target(action, item, org, project)
    wid = str(plan.get("work_item") or "")
    if (not wid.isdigit() or wid != str(action.get("id") or "").strip() or plan.get("field") != PRIORITY
            or _priority(plan.get("to")) is None or action.get("exec_digest") != update_digest(org, project, plan)):
        raise _Refused("承認の投稿に示した変更内容と、記録が一致しないため、書きません")
    to, rev = plan["to"], plan["rev"]
    try:
        token = token_fn(org)
    except Exception as e:
        raise _CheckFailed("作業項目の今の状態を確かめられなかったため、書きません: " + _clean(e)) from None
    url = f"https://dev.azure.com/{urllib.parse.quote(org)}/{urllib.parse.quote(project)}/_apis/wit/workitems/{wid}"
    try:   # a read first: the revision and the priority as they are now
        fsutil.heartbeat()
        cur = http("GET", f"{url}?fields={PRIORITY}&api-version=7.1", token, None)
    except Exception as e:
        raise _CheckFailed("作業項目の今の状態を確かめられなかったため、書きません: " + _clean(e)) from None
    if not isinstance(cur, dict) or type(cur.get("rev")) is not int:
        raise _CheckFailed("作業項目の今の状態を確かめられなかったため、書きません: 応答に改訂番号がありません")
    now = (cur.get("fields") or {}).get(PRIORITY) if isinstance(cur.get("fields"), dict) else None
    if _priority(now) == to:   # already so (an earlier try, or someone else): nothing to write
        return {"existing": True, "work_item": wid, "to": to, "rev": cur["rev"], "org": org, "project": project}
    if cur["rev"] != rev:
        raise _Stale(cur["rev"], _priority(now))
    patch = [{"op": "test", "path": "/rev", "value": rev},   # ADO refuses the whole patch if the work item changed meanwhile
             {"op": "add", "path": f"/fields/{PRIORITY}", "value": to}]
    fsutil.heartbeat()
    res = http("PATCH", f"{url}?api-version=7.1", token, patch, retries=1, content_type="application/json-patch+json")
    if (not isinstance(res, dict) or res.get("id") != int(wid) or type(res.get("rev")) is not int or res["rev"] <= rev
            or not isinstance(res.get("fields"), dict) or res["fields"].get(PRIORITY) != to):
        raise _AmbiguousResponse("ADO の更新応答を確認できませんでした")
    return {"work_item": wid, "from": plan.get("from"), "to": to, "rev": res["rev"], "org": org, "project": project}


def _write_ado_comment(action, item, http, token_fn, check_existing=False):
    org, project = current_target()
    if not org or not project:
        raise _Refused("ADO の組織とプロジェクトが設定されていません（config set ado_org / ado_project）")
    wid = str(action.get("id") or "").strip()
    if not wid.isdigit():
        raise _Refused("作業項目の番号が分かりません")
    text = action.get("exec_text")
    if not text:
        raise _Refused("承認の投稿で確定した文面がありません（書きません）")
    _check_target(action, item, org, project)
    try:
        token = token_fn(org)
    except Exception as e:
        if check_existing:
            raise _CheckFailed("同じ文面のコメントがすでにあるか確かめられなかったため、書きません: " + _clean(e)) from None
        raise
    base = f"https://dev.azure.com/{urllib.parse.quote(org)}/{urllib.parse.quote(project)}/_apis/wit/workItems"
    if check_existing:   # before running it again: is the same text already there? (a read)
        try:
            found = _existing_comment(base, wid, text, http, token)
        except Exception as e:
            raise _CheckFailed("同じ文面のコメントがすでにあるか確かめられなかったため、書きません: " + _clean(e)) from None
        if found:
            return {"comment_id": found, "existing": True, "org": org, "project": project}
    url = f"{base}/{wid}/comments?api-version=7.1-preview.4"
    fsutil.heartbeat()
    res = http("POST", url, token, {"text": _escaped(text)}, retries=1)   # one try: a retry could write it twice
    if not isinstance(res, dict):
        raise _AmbiguousResponse("ADO の投稿応答を確認できませんでした")
    has_id, has_comment_id = "id" in res, "commentId" in res
    ids = [res[key] for key, present in (("id", has_id), ("commentId", has_comment_id)) if present]
    if not ids or any(type(value) is not int or not 1 <= value <= 2**31 - 1 for value in ids):
        raise _AmbiguousResponse("ADO の投稿応答を確認できませんでした")
    if len(ids) == 2 and ids[0] != ids[1]:
        raise _AmbiguousResponse("ADO の投稿応答を確認できませんでした")
    if "workItemId" in res and (type(res["workItemId"]) is not int or res["workItemId"] != int(wid)):
        raise _AmbiguousResponse("ADO の投稿応答を確認できませんでした")
    return {"comment_id": ids[0], "org": org, "project": project}


def _token(org):
    return pull.az_token(pull.ADO_RESOURCE, pull.ado_tenant(org))


def _log(out, rec):
    p = Path(out) / "executions.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), **rec}, ensure_ascii=False) + "\n")


def unresolved(st):
    """An execution state that still waits for the PM: a failure (`再実行`), or a result that is not known (`済` / `再実行`)."""
    return (st or {}).get("state") in ("failed", "running", "unknown")


def not_known(st):
    return (st or {}).get("state") in ("running", "unknown")


def redo_hint(num, k, text):
    """The sentence added to a result post (count k) that offers `再実行`: the exact reply for this result, and the two kinds of reply
    that are lost. "" for a post that offers no redo."""
    if f"再実行 {num}" not in text:
        return ""
    return (f" もう一度やり直すには「再実行 {num}-{k}」と返信してください（この結果 {k} の件に 1 回だけ効きます）。"
            f"「再実行 {num}」だけの返信は、この投稿が画面に見えていて、この投稿より後に送ったときだけ効きます。"
            f"この投稿より前に送った返信と、この投稿が画面から流れたあとの「再実行 {num}」は効きません")


def _unknown_text(num, action):
    if action.get("type") in REPLY_KINDS:
        return _reply_result_text(num, "unknown", action.get("reply_to") or "相手")
    if action.get("type") == "ado.update":
        to = (action.get("exec_update") or {}).get("to")
        return (f"[kimeru 実行 #{num}] {_target(action)} の優先度の変更は、反映されたかどうか分かりません。"
                f"ADO で優先度を確かめてください。{to} になっていれば「済 {num}」、なっていなければ「再実行 {num}」と返信してください"
                "（再実行の前に、kimeru も今の優先度と改訂番号を確かめます）")
    return (f"[kimeru 実行 #{num}] {_target(action)} へのコメントは、書けたかどうか分かりません。"
            f"ADO を確かめてください（作業項目を開いて、コメントがあるかどうか）。"
            f"あれば「済 {num}」、無ければ「再実行 {num}」と返信してください"
            "（再実行の前に、kimeru も同じ文面がすでに書かれていないか確かめます）")


def run_approved(out, ap, num, item, post, http=None, token_fn=None, retry_only=False):
    """Execute the switched-on actions of an approved item. `post(text)` returns messages to the self chat.
    Returns [{"index", "type", "state"}]. Each action is saved before and after its call; one failing never stops the others.
    retry_only: the PM's `再実行 N` (failed / unknown ones run again, after ADO was asked whether the text is already there)."""
    token_fn = token_fn or _token
    http = http or pull.http_json   # looked up now, so a test (or a caller) can replace it
    state = item.setdefault("exec", {})
    results, stale = [], False
    for i, action in enumerate(item["record"].get("actions", [])):
        t = action.get("type")
        if not gated_ok(action):                       # a reply is never sent by an OK (see reply_request)
            continue
        key = idem_key(item.get("key"), i, action)
        cur = state.get(str(i))
        if cur and cur.get("state") in ("done", "closed", "skipped"):
            continue                                   # written (or closed by the PM, or never to be written) already: never again
        where = where_of(item, action)
        # nothing says where it came from, or (ado.update) nothing kimeru can write: recorded only, nothing to close
        skip = NO_ORIGIN + "ため" if not all(origin_of(item["record"])) else action.get("exec_skip")
        if skip:
            state[str(i)] = {"key": key, "state": "skipped", "at": _now()}
            _log(out, {"id": num, "key": key, "type": t, "target": str(action.get("id")), "state": "skipped",
                       "reason": NO_ORIGIN if skip == NO_ORIGIN + "ため" else skip, **where})
            ap.save()
            if skip != NO_PRIORITY:
                _tell(post, f"[kimeru 実行 #{num}] {_target(action)} には書いていません（{skip}）。承認は記録しました")
            results.append({"index": i, "type": t, "state": "skipped"})
            continue
        was_unknown = bool(cur and not_known(cur))
        if cur and not_known(cur) and not retry_only:
            if not cur.get("told"):
                cur["state"], cur["told"] = "unknown", True
                _tell(post, _unknown_text(num, action))
                ap.save()
            results.append({"index": i, "type": t, "state": "unknown"})
            continue
        if cur and cur.get("state") == "failed" and not retry_only:
            continue                                   # a failure waits for the PM's command
        state[str(i)] = {"key": key, "state": "running", "at": _now()}
        ap.save()                                      # before the call: a crash leaves a trace that says "not sure"
        _log(out, {"id": num, "key": key, "type": t, "target": str(action.get("id")), "state": "running", "retry": bool(retry_only), **where})
        try:
            if t == "ado.update":
                res = _write_ado_update(action, item, http, token_fn)
            else:
                res = _write_ado_comment(action, item, http, token_fn, check_existing=bool(retry_only))
        except _Stale as e:                            # the work item moved on: nothing written, the change is shown again for a new OK
            action["ado_seen"] = {"rev": e.rev, "priority": e.priority}
            state[str(i)] = {"key": key, "state": "stale", "at": _now(), "rev_seen": e.rev}
            _log(out, {"id": num, "key": key, "type": t, "target": str(action.get("id")), "state": "stale", "rev_seen": e.rev, **where})
            stale = True
            ap.save()
            _tell(post, f"[kimeru 実行 #{num}] {_target(action)} は、承認の投稿のあとに更新されていました"
                        f"（改訂 {(action.get('exec_update') or {}).get('rev')} → {e.rev}）。優先度は変更していません。"
                        f"今の内容で #{num} を出し直すので、確かめてもう一度 OK と返信してください")
        except _Refused as e:                          # nothing was sent (the check failed, or the target changed): if the earlier try may
            # have written, that stays unknown (`済 N` keeps working); only a run that had no earlier try is a sure failure
            _finish(out, ap, state, i, num, key, t, action, post, "unknown" if was_unknown else "failed", error=_clean(e),
                    where=where, unchecked=was_unknown)
        except Exception as e:                         # any other failure: a sure failure, or one whose result is not known
            _finish(out, ap, state, i, num, key, t, action, post, "unknown" if ambiguous(e) else "failed", error=_clean(e), where=where)
        else:
            try:                                       # the write is done: a failure to record it must not look like a failure to write
                _finish(out, ap, state, i, num, key, t, action, post, "done", result=res, where=where)
            except Exception:
                state[str(i)] = {"key": key, "state": "unknown", "at": _now(), "told": True, "result": res}
                try:
                    ap.save()
                except Exception:
                    pass
                _tell(post, _unknown_text(num, action) + "（書き込みは通りましたが、記録に失敗しました）")
        results.append({"index": i, "type": t, "state": state[str(i)]["state"]})
    if stale:
        reopen_for_approval(item)
        ap.save()
    return results


def reopen_for_approval(item):
    """An approved change no longer matches ADO: the item waits again and is posted again (execute.freeze shows the new revision
    and value); the earlier OK, above the new post, does not count. What was already carried out stays done."""
    from . import notify
    item["status"], item["posted"], item["request_posted"] = "pending", False, False
    notify.next_measurement(item)   # a new proposal generation, as for a post made again before execution was switched on
    item["record"]["redraft_note"] = ("承認のあとに作業項目が更新されていたため、優先度を変更していません。"
                                      "今の改訂と優先度で出し直します。確かめて、もう一度 OK と返信してください")


def _finish(out, ap, state, i, num, key, t, action, post, outcome, error=None, result=None, where=None, unchecked=False):
    rec = {"key": key, "state": outcome, "at": _now()}
    if error:
        rec["error"] = error
    if result:
        rec["result"] = result
    if outcome == "unknown":
        rec["told"] = True
    state[str(i)] = rec
    log = {"id": num, "key": key, "type": t, "target": str(action.get("id")), "state": outcome}
    log.update(where or {})
    if error:
        log["error"] = error
    if result:
        log["result"] = result
    _log(out, log)
    ap.save()
    if outcome == "done" and t == "ado.update":
        r = result or {}
        where_text = f"（{r['org']}/{r['project']}）" if r.get("org") else ""
        if r.get("existing"):
            _tell(post, f"[kimeru 実行 #{num}] {_target(action)} の優先度はすでに {r.get('to')} だったため、変更していません{where_text}")
        else:
            _tell(post, f"[kimeru 実行 #{num}] 実行しました。{_target(action)} の優先度を "
                        f"{r.get('from') if r.get('from') is not None else '不明'} → {r.get('to')} に変更（改訂 {r.get('rev')}）{where_text}。"
                        "作業の完了は別に記録してください")
    elif outcome == "unknown" and unchecked and t == "ado.update":
        _tell(post, f"[kimeru 実行 #{num}] {_target(action)} の今の優先度を確かめられませんでした（{error}）。"
                    f"前の試行が反映されたかは分からないままです。ADO を確かめて、変わっていれば「済 {num}」、"
                    f"変わっていなければ「再実行 {num}」と返信してください")
    elif outcome == "done":
        if (result or {}).get("existing"):
            _tell(post, f"[kimeru 実行 #{num}] {_target(action)} には、同じ文面のコメント（{result.get('comment_id')}）がすでにあったため、書いていません")
        else:
            _tell(post, f"[kimeru 実行 #{num}] 実行しました。{_target(action)} にコメント"
                        + (f"（コメント {result['comment_id']}）" if (result or {}).get("comment_id") else "")
                        + (f"（{result['org']}/{result['project']}）" if (result or {}).get("org") else ""))
    elif outcome == "unknown" and unchecked:
        _tell(post, f"[kimeru 実行 #{num}] {_target(action)} に、前の試行が書いたかどうか（同じ文面のコメントがすでにあるか）、確かめられませんでした（{error}）。"
                    f"結果は分からないままです。ADO を確かめて、あれば「済 {num}」、無ければ「再実行 {num}」と返信してください")
    elif outcome == "unknown":
        _tell(post, _unknown_text(num, action) + f"（{error}）")
    else:
        what = "変更していません" if t == "ado.update" else "書けていません"
        _tell(post, f"[kimeru 実行 #{num}] 実行できませんでした（{what}）。{_target(action)}: {error}。直したら「再実行 {num}」と返信してください（承認は残っています）")


def report_unknown(ap, post):
    """An approved item whose execution was left "running" (the program stopped in the middle) or "unknown": tell the PM once that
    the result is not known. Nothing is executed again."""
    told = 0
    for num, item in ap.data["items"].items():
        for i, st in (item.get("exec") or {}).items():
            if not_known(st) and not st.get("told"):
                action = item["record"].get("actions", [])[int(i)]
                st["state"] = "unknown"
                st["told"] = True
                _tell(post, _unknown_text(num, action))
                told += 1
    if told:
        ap.save()
    return told


def redo(out, ap, num, item, post, http=None, token_fn=None, bridge=None, send=False):
    """`再実行 N`: run again the actions that failed or whose result is unknown (only on the PM's command). A reply goes again
    through reply_request when a bridge is given (the real run); without one a reply is left alone."""
    res = run_approved(out, ap, num, item, post, http=http, token_fn=token_fn, retry_only=True)
    if bridge is not None:
        res += reply_request(out, ap, num, item, post, bridge, send, retry_only=True)
    return res


def reply_requested(item):
    """True for an approved item whose `送る N` was read on a run without --send: the next run with --send sends it once."""
    return (item or {}).get("status") == "approved" and any(
        (v or {}).get("state") == "requested" for v in ((item or {}).get("exec") or {}).values())


REPLY_WINDOW = timedelta(hours=48)   # how long after the OK the self chat is read for a `送る N` (only with execute teams.reply)


def reply_pending(item):
    """True for an item with a reply that `送る N` is answered for: the reply is switched on now, and either its text is fixed (it may
    be sent) or it is not a target (the `送る N` is recorded as such). notify sets reply_open_at on the OK of such an item."""
    return any(is_gated(a) and a.get("type") in REPLY_KINDS and (a.get("reply_text") or a.get("reply_skip"))
               for a in ((item or {}).get("record") or {}).get("actions", []))


def reply_window_closed(item, now):
    """True when the OK of an item with a reply was more than REPLY_WINDOW before `now`, or its time cannot be read. A `送る N` on such
    an item is ignored (nothing is sent and nothing is answered), whatever else made the run read the self chat. An item with no
    reply_open_at (its switch was off at the OK) is never closed by this: its `送る N` keeps the answer it always had."""
    opened = (item or {}).get("reply_open_at")
    if not opened:
        return False
    try:
        return now - datetime.fromisoformat(opened) > REPLY_WINDOW
    except (TypeError, ValueError):   # a time that cannot be compared: the window is treated as closed (nothing is sent)
        return True


def reply_open(item, now):
    """True while an approved item still has a reply that `送る N` may send (not sent, not closed, not skipped) and its OK is at most
    REPLY_WINDOW old. Only then is the self chat read for the item for this reason. After REPLY_WINDOW a `送る N` is ignored
    (reply_window_closed), even when the chat is read for another reason, and nothing answers it: the PM sends the text by hand from
    the 送信用 post (the approval stays)."""
    if (item or {}).get("status") != "approved" or not (item or {}).get("reply_open_at") or reply_window_closed(item, now):
        return False
    st = item.get("exec") or {}
    return any(a.get("type") in REPLY_KINDS and (a.get("reply_text") or a.get("reply_skip"))
               and (st.get(str(i)) or {}).get("state") in (None, "requested")
               for i, a in enumerate(((item or {}).get("record") or {}).get("actions", [])))


def _restore_note(answer):
    """The sentence for a chat that could not be put back (the script's `restore`): "" when it was put back."""
    return "（開いていたチャットへ戻せませんでした。Teams を確かめてください）" if (answer or {}).get("restore") == "failed" else ""


def _sent_outcome(bridge, chat_id, text):
    """(outcome, error, note) of one send: "done", "failed" (nothing was pasted or sent: a definite failure) or "unknown" (the send
    may have happened). The script answers with `result`; one that does not say what happened is unknown, so nothing is sent twice
    because of it. `note` is the sentence for a chat that could not be put back, whatever the outcome ("" when it was)."""
    try:
        res = bridge.sendto(chat_id, text) or {}
    except Exception as e:   # the script's own answer (BridgeError carries its JSON), a timeout, a script that cannot start
        data = getattr(e, "data", None) or {}
        outcome = "failed" if data.get("result") == "failed" else "unknown"
        return outcome, _clean(data.get("error") or e), _restore_note(data)
    note = _restore_note(res)
    if res.get("result") == "done":
        return "done", None, note
    return ("failed" if res.get("result") == "failed" else "unknown"), _clean(res.get("error") or res.get("result") or "no answer"), note


def _why_not_sent(error):
    """The words of a failed send for the PM: the script's `wrong chat` and a draft in the box are said in Japanese."""
    if error == "wrong chat":
        return "相手のチャットを確かめられず、何も貼っていません"
    if str(error or "").startswith("the input box"):   # the script's words for a draft of the person's own in that box
        return "相手の入力欄に下書きがあるため、何も貼っていません"
    return error or "理由は不明"


def _reply_result_text(num, outcome, to, error=None):
    """The result post of a reply (the count `k` is added by notify.count_result). A failure says it can be redone; an unknown result
    names the two words that settle it (`済` / `再実行`)."""
    if outcome == "done":
        return f"[kimeru 実行 #{num}] 送りました（{to} とのチャット）"
    if outcome == "failed":
        why = _why_not_sent(error)
        return f"[kimeru 実行 #{num}] 送れませんでした（{why}）。承認は残っています。直したら「再実行 {num}」と返信してください"
    return (f"[kimeru 実行 #{num}] {to} とのチャットへ送れたか分かりません。Teams で、自分の送った文がそのチャットにあるか見てください。"
            f"あれば「済 {num}」、無ければ「再実行 {num}」と返信してください")


def reply_request(out, ap, num, item, post, bridge, send, retry_only=False):
    """`送る N` (and `再実行 N` for a reply that failed or is unknown): the approved text goes to its 1 対 1 chat, ONCE. Never by an
    OK. The text and the chat are the ones fixed when the approval post was made (freeze). Read without --send, the request is only
    recorded ("requested"), and the next run with --send sends it. Each send is saved before the call ("running") and after it
    ("done", "failed" or "unknown"), and the result goes back to the self chat (post). The chat id is not kept in a record.
    Returns [{"index", "type", "state"}] for what was done or recorded (nothing for a request that waits)."""
    state = item.setdefault("exec", {})
    results = []
    for i, action in enumerate(item["record"].get("actions", [])):
        if action.get("type") not in REPLY_KINDS:
            continue
        prev = state.get(str(i)) or {}
        cur = prev.get("state")
        if retry_only and cur not in ("failed", "running", "unknown"):
            continue                                   # `再実行 N` sends a reply only when its earlier send failed or is unknown: never a first send
        if cur in ("done", "closed") or (cur == "skipped" and prev.get("reason") == NOT_TARGET):
            continue                                   # sent or closed already, or not a target (never to be sent): never again
        # a skip for the switch (not_enabled) or for a text that was not fixed (not_frozen) is answered by each later `送る N` (a new
        # line on the screen): the PM is told what is still missing, and nothing is sent by it
        if cur in ("failed", "running", "unknown") and not retry_only:
            continue                                   # a failure or an unknown result waits for the PM's `再実行` / `済`
        if cur == "requested" and not send:
            continue                                   # recorded on an earlier run without --send: the next --send run sends it
        key = idem_key(item.get("key"), i, action)
        base = {"id": num, "key": key, "type": action.get("type"), "retry": bool(retry_only)}
        to = action.get("reply_to") or "相手"
        if not is_gated(action):                       # the switch is off: recorded, and the PM is told once
            state[str(i)] = {"key": key, "state": "skipped", "reason": NOT_ENABLED, "at": _now()}
            _log(out, {**base, "state": "skipped", "reason": NOT_ENABLED})
            ap.save()
            _tell(post, f"[kimeru 実行 #{num}] 送りません（相手への返信は、execute に teams.reply を入れていないため、記録だけです）")
            results.append({"index": i, "type": action.get("type"), "state": "skipped"})
            continue
        if action.get("reply_skip"):                   # a group, a mention, or no 1 対 1 chat: never sent (the post said so)
            state[str(i)] = {"key": key, "state": "skipped", "reason": NOT_TARGET, "at": _now()}
            _log(out, {**base, "state": "skipped", "reason": NOT_TARGET})
            ap.save()
            results.append({"index": i, "type": action.get("type"), "state": "skipped"})
            continue
        if not action.get("reply_text") or not action.get("reply_chat"):   # the switch was turned on after the post: no text was shown
            state[str(i)] = {"key": key, "state": "skipped", "reason": NOT_FROZEN, "at": _now()}
            _log(out, {**base, "state": "skipped", "reason": NOT_FROZEN})
            ap.save()
            _tell(post, f"[kimeru 実行 #{num}] 送りません（この承認は、返信を有効にする前に出されたため、送る文面を固定していません）。"
                        f"相手へは、承認のときの送信用の投稿の文面を、手で送ってください")
            results.append({"index": i, "type": action.get("type"), "state": "skipped"})
            continue
        if not send:                                   # a `--send` 無しの実行: only the request is recorded (R13)
            state[str(i)] = {"key": key, "state": "requested", "at": _now()}
            ap.save()
            results.append({"index": i, "type": action.get("type"), "state": "requested"})
            continue
        text, chat = str(action["reply_text"]), str(action["reply_chat"])
        state[str(i)] = {"key": key, "state": "running", "at": _now()}
        ap.save()                                      # before the call: a crash leaves "running" (not sure), never sent again on its own
        _log(out, {**base, "state": "running", "excerpt": text[:120]})
        outcome, error, note = _sent_outcome(bridge, chat, text)
        rec = {"key": key, "state": outcome, "at": _now()}
        if error:
            rec["error"] = error
        if outcome == "unknown":
            rec["told"] = True
        state[str(i)] = rec
        if outcome == "done" and action.get("variant") == "ask_back":
            from . import promises
            promises.open_waiting(item, datetime.fromisoformat(rec["at"]), chat)
        _log(out, {**base, "state": outcome, "excerpt": text[:120], **({"error": error} if error else {})})
        ap.save()
        _tell(post, _reply_result_text(num, outcome, to, error) + note)
        results.append({"index": i, "type": action.get("type"), "state": outcome})
    return results


def close_unknown(out, ap, num, item):
    """`済 N`: the PM saw the comment in ADO. The actions whose result was not known are closed: nothing is executed, and
    Teams is not read for them any more. Returns how many were closed."""
    n = 0
    for i, st in (item.get("exec") or {}).items():
        if not_known(st):
            st["state"], st["closed_at"] = "closed", _now()
            act = item["record"]["actions"][int(i)]
            if act.get("type") in REPLY_KINDS:       # a reply: nothing about the other chat is read or written
                if act.get("variant") == "ask_back":
                    from . import promises
                    promises.open_waiting(item, datetime.fromisoformat(st["closed_at"]), act.get("reply_chat"))
                _log(out, {"id": num, "key": st.get("key"), "type": act.get("type"), "state": "closed"})
            else:
                _log(out, {"id": num, "key": st.get("key"), "type": act.get("type") or "ado.comment", "target": str(act.get("id")), "state": "closed",
                           **where_of(item, act)})
            n += 1
    if n:
        ap.save()
    return n


def _shown_text(action):
    """The text a ready-to-copy post shows. For a reply that `送る N` will send, it is the text fixed at the approval (reply_text), so
    the shown text is the sent text; otherwise the action's own text, as it always was."""
    if action.get("type") in REPLY_KINDS and is_gated(action) and action.get("reply_text"):
        return str(action["reply_text"])
    return action["text"]


def send_ready_posts(num, item, post, link=False, split=False):
    """teams.reply / teams.post are not sent. The text goes back to the self chat, alone, ready to copy. With split (S1,
    send_ready_split=1) it comes as two posts: the heading (to whom, and the chat link) and the body alone under its own marker
    line `[kimeru 本文 #N]`, so that a long press copies the body after one line is removed."""
    for action in item["record"].get("actions", []):
        if action.get("type") in SEND_READY and str(action.get("text", "")).strip():
            tail = ""
            if link and action.get("chat_id"):
                tail = "\n\n相手とのチャットを開く（実験的）: https://teams.microsoft.com/l/chat/" \
                       + urllib.parse.quote(str(action["chat_id"]), safe="") + "/conversations"
            ask = _send_line(num, item, action)
            body = _shown_text(action)
            if split:
                _tell(post, f"[kimeru 送信用 #{num}] {_counterpart(item)}へ。次の投稿をそのまま送ってください" + tail + ask)
                _tell(post, f"[kimeru 本文 #{num}]\n{body}")
            else:
                _tell(post, f"[kimeru 送信用 #{num}]\n{body}" + tail + ask)


def _send_line(num, item, action):
    """The last line of the ready-to-copy post of a reply that `送る N` will send: only when the reply is switched on, its text was
    fixed at the approval post and it goes to a 1 対 1 chat. "" otherwise, so with the switch off the post is unchanged."""
    if action.get("type") not in REPLY_KINDS or not is_gated(action) or not action.get("reply_text"):
        return ""
    return f"\n\n送る {num} で、この文面をそのまま {action.get('reply_to') or _counterpart(item)} とのチャットへ送ります（PC の Teams から 1 回）"


def _counterpart(item):
    return _counterpart_rec(item.get("record") or {})


def _tell(post, text):
    try:
        post(text)
    except Exception:   # a message that cannot be posted is still in executions.jsonl
        pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
