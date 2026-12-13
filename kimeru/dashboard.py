"""The offline case board for the HTML report. Keep all case data in escaped markup."""
from datetime import date
from html import escape

from . import attention, autorun, overview, projects, promises, stats, work


COUNTS = (("urgent", "緊急"), ("late", "期限超過"), ("pending", "判断待ち"),
          ("waiting", "回答待ち"), ("active", "作業中"), ("today", "本日完了"))
FILTERS = (("mine", "自分待ち"), ("other", "相手待ち"), ("candidate", "回答候補あり"),
           ("held", "保留"), ("blocked", "作業停止中"), ("open", "未完了"),
           ("done", "作業完了"), ("closed", "却下・期限切れ"))


def _finished(out, now):
    return {str(row.get("case")) for row in autorun._rows(out / "work-state.jsonl")
            if row.get("to") == "done" and row.get("from") != "done"
            and (at := stats._parse(row.get("at"))) and at <= now and at.astimezone().date() == now.date()}


def _classify(item, wait, finished, now):
    """Return tags, action, due and priority. A wait may overlap an active work state."""
    status = item.get("status")
    progress = item.get("work") if isinstance(item.get("work"), dict) else {}
    state = progress.get("state")
    if status in ("rejected", "expired"):
        return {"closed"}, "却下" if status == "rejected" else "期限切れ", None, 6
    if status == "approved" and state == "done":
        return ({"done", "today"} if finished else {"done"}), "作業完了", None, 5
    if status not in ("approved", "pending", "held"):
        return set(), "状態を確認", None, 4
    tags = {"open"}
    if status == "held":
        tags.add("held")
    deferred = overview.deferred_until(item, now)
    due = None
    if status == "approved":
        due = overview._due(item)
        if state == "in_progress":
            tags.add("active")
        elif state == "blocked":
            tags.add("blocked")
    if deferred:
        action, rank = f"保留　{deferred:%m/%d %H:%M} 再表示", 4
    elif wait and not wait.get("candidate"):
        tags.update(("waiting", "other"))
        action, rank = ("回答の有無を確認", 2) if wait["ready"] else ("相手の回答待ち", 3)
    else:
        tags.add("mine")
        rank = 2
        if wait:
            tags.update(("waiting", "candidate"))
            action = "回答候補を確認"
        elif status != "approved":
            tags.add("pending")
            action = "保留を再確認" if status == "held" else "判断・文面を確認"
        elif state == "blocked":
            action = "停止理由を確認"
        elif state == "in_progress":
            action = "作業中"
        elif state == "approved":
            action = "未着手"
        else:
            action = "進捗を確認"
    if due and due < now.date():
        tags.add("late")
        rank = 1
    if attention.recorded_urgent(item.get("record") or {}):
        tags.add("urgent")
        rank = 0
    return tags, action, due, rank


def _row(number, item, flow, tags, action, due, project, owner):
    short = projects.clean((item.get("record") or {}).get("summary"), 80) or projects.title(item)
    flags = "".join(f"<span class='board-{tag}'>{label}</span>" for tag, label in COUNTS[:2] if tag in tags)
    when = due.isoformat() if due else ""
    date_text = "—" if not due else ("作業期限 " if work._day((item.get("work") or {}).get("due")) else "手順の目安 ") + when
    return (f"<details class='board-row' data-tags='{' '.join(sorted(tags))}' data-due='{when}'"
            f" data-project='{escape(project)}' data-owner='{escape(owner)}'>"
            "<summary><span class='board-name'>"
            f"<span class='board-line'>#{escape(number)} {flags}</span> <strong>{escape(short)}</strong>"
            f"<span class='board-meta'>{escape(project or 'プロジェクト未記録')} ・ {escape(owner or '担当未記録')}</span></span>"
            f"<span class='board-date'>{date_text}</span><span class='board-next'>{escape(action)}</span></summary>"
            + flow + "</details>")


def _select(key, label, options):
    opts = "".join(f"<option value='{escape(value)}'>{escape(text)}</option>" for value, text in options)
    return f"<label>{label}<select id='board-{key}'>{opts}</select></label>"


def _values(key, label, values):
    # A blank value means all. The label for missing data is not a project or a person's name.
    return _select(key, label, [("", "すべて")] + [(s, s) for s in sorted(values) if s])


def render(out, items, flows, now=None):
    """Reuse each existing case flow exactly once. Keep samples separate from the operational counts."""
    now = overview._now(now)
    live = {n: it for n, it in items.items() if n.isdecimal() and not stats._sample_or_demo_item(it)}
    if not live:
        return ""
    tracking = promises.enabled()
    waiting = {str(r["n"]): r for group in promises._followups(live, overview._decisions(out, now), now.date())
               for r in group} if tracking else {}
    finished = _finished(out, now)
    warning = ""
    try:
        notes = projects.notes_for(out, live, now)
    except ValueError:
        notes = {}
        warning = "<p class='notice'>プロジェクトメモを読み取れないため、依頼に記載されたプロジェクトのみ表示しています。</p>"
    membership = projects.membership(live, notes)
    names, owners, rows = {}, set(), []
    counts = dict.fromkeys((key for key, _ in COUNTS), 0)
    for n, item in live.items():
        tags, action, due, rank = _classify(item, waiting.get(n), n in finished, now)
        for key in counts:
            counts[key] += int(key in tags)
        raw = membership[n]
        project = names.setdefault(projects.normal(raw), raw)
        progress = item.get("work") if isinstance(item.get("work"), dict) else {}
        owner = " ".join(str(progress.get("owner") or "").split())
        if owner == "Unknown":
            owner = ""
        owners.add(owner)
        rows.append(((rank, due or date.max, int(n)), _row(n, item, flows[n], tags, action, due, project, owner)))
    cards = []
    for key, text in COUNTS:
        off = key == "waiting" and not tracking
        value = "追跡オフ" if off else str(counts[key])
        cards.append(f"<button type='button' data-filter='{key}' aria-pressed='false' disabled>"
                     f"{text}<strong>{value}</strong></button>")
    statuses = [(k, v) for k, v in FILTERS + COUNTS if tracking or k not in ("candidate", "waiting", "other")]
    filters = ("<label>検索<input type='search' id='board-search' placeholder='番号・件名・本文' autocomplete='off'></label>"
               + _values("project", "プロジェクト", names.values()) + _values("owner", "担当者", owners)
               + _select("status", "状態", [("", "すべて")] + statuses)
               + _select("sort", "並び順", [("priority", "優先順"), ("due", "期限が早い順")]))
    other = "".join(flow for n, flow in flows.items() if n not in live)
    if other:
        other = "<h2>その他の記録（一覧の集計対象外）</h2>" + other
    return ("<section id='board' aria-labelledby='board-title'><h2 id='board-title'>案件一覧</h2>"
            f"<p class='note'>{now.year:04d}年{now.month:02d}月{now.day:02d}日 作成時点の全件集計 ・ 各件数には重なりがあります</p>"
            + warning + "<div class='board-stats'>" + "".join(cards) + "</div>"
            "<div id='board-controls' hidden><div class='board-fields'>" + filters + "</div>"
            f"<div class='board-tools'><output aria-live='polite' id='board-count'>{len(rows)} 件</output>"
            "<button type='button' id='board-reset'>絞り込みを解除</button></div></div>"
            "<noscript><p>案件を開くと詳細を読めます。検索とコピーには JavaScript が必要です。</p></noscript>"
            "<div id='board-list'>" + "".join(row for _, row in sorted(rows)) + "</div>"
            "<p id='board-empty' class='empty' hidden>該当する案件はありません。検索条件を変更してください。</p>"
            "</section>" + SCRIPT + other)


# No data interpolation, storage, requests or bridge. Filtering only changes the local view.
SCRIPT = r"""<script>
(() => {
  const byId = name => document.getElementById("board-" + name);
  const list = byId("list"), rows = [...list.children];
  const [query, project, owner, status, sort] = ["search", "project", "owner", "status", "sort"].map(byId);
  const cards = [...document.querySelectorAll("#board .board-stats button")];
  const normalize = text => text.normalize("NFKC").toLowerCase();
  const cache = new Map(rows.map(row => [row, normalize([...row.querySelectorAll("summary, .case blockquote")]
    .map(part => part.textContent).join(" "))]));
  function filter() {
    const words = normalize(query.value).trim().split(/\s+/u);
    let found = 0;
    for (const row of rows) {
      const data = row.dataset;
      row.hidden = Boolean((project.value && data.project !== project.value)
        || (owner.value && data.owner !== owner.value)
        || (status.value && !data.tags.split(" ").includes(status.value))
        || !words.every(word => cache.get(row).includes(word)));
      if (!row.hidden) found++;
    }
    for (const card of cards) card.setAttribute("aria-pressed", card.dataset.filter === status.value);
    byId("count").textContent = found + " / " + rows.length + " 件";
    byId("empty").hidden = found > 0;
  }
  function reorder() {
    const date = row => row.dataset.due || "9999-99-99";
    const sorted = sort.value === "due" ? [...rows].sort((a,b) => date(a).localeCompare(date(b))) : rows;
    for (const row of sorted) list.append(row);
  }
  for (const card of cards) {
    const value = card.dataset.filter;
    card.disabled = ![...status.options].some(option => option.value === value);
    card.addEventListener("click", () => {
      status.value = status.value === value ? "" : value;
      filter();
    });
  }
  query.addEventListener("input", filter);
  for (const select of [project, owner, status]) select.addEventListener("change", filter);
  sort.addEventListener("change", reorder);
  byId("reset").addEventListener("click", () => {
    for (const control of [query, project, owner, status]) control.value = "";
    filter();
    query.focus();
  });
  for (const draft of list.querySelectorAll("blockquote.board-draft")) {
    if (!draft.textContent.trim()) continue;
    const button = document.createElement("button"), feedback = document.createElement("span");
    button.type = "button";
    button.className = "board-copy";
    button.textContent = "返信案をコピー";
    feedback.setAttribute("role", "status");
    draft.after(button, feedback);
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(draft.textContent);
        feedback.textContent = "コピーしました。送信はしていません。";
      } catch {
        const range = document.createRange(), selection = window.getSelection();
        range.selectNodeContents(draft);
        selection.removeAllRanges();
        selection.addRange(range);
        feedback.textContent = "選択した文面を手動でコピーしてください。";
      }
    });
  }
  byId("controls").hidden = false;
  reorder();
  filter();
})();
</script>"""


CSS = """
#board{--accent:#076860;--tint:#e5f4ef;--border:#c0cbc9;--quiet:#536762}
@media(prefers-color-scheme:dark){#board{--accent:#7de4cb;--tint:#13342f;--border:#525f59;--quiet:#b3c7c2}}
#board-title{margin-bottom:2px;font-size:20px;letter-spacing:.04em}
#board .note{margin-top:0}
#board button,#board input,#board select{font:inherit;color:var(--ink);background:var(--card);
border:1px solid var(--border);border-radius:7px;padding:8px 10px;max-width:100%;min-width:0}
#board button,#board select{cursor:pointer}
#board button:disabled{cursor:default}
#board button:enabled:hover,#board .board-row>summary:hover{background:var(--tint)}
#board .board-stats{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin:14px 0 18px}
#board [data-filter]{padding:10px 14px;text-align:left;font-weight:600;font-size:13px;color:var(--quiet);border-color:var(--line)}
#board [data-filter][aria-pressed=true]{background:var(--tint);border-color:var(--accent);box-shadow:inset 0 -3px var(--accent)}
#board [data-filter] strong{display:block;font-size:25px;line-height:1.4;color:var(--ink);font-variant-numeric:tabular-nums}
#board [data-filter=urgent] strong{color:var(--rule)}
#board [data-filter=late] strong{color:var(--safe)}
#board [data-filter=today] strong{color:var(--accent)}
#board [data-filter=waiting]:disabled strong{font-size:14px;line-height:2.5;color:var(--quiet)}
.board-fields{display:grid;grid-template-columns:1.65fr 1.25fr 1fr 1.15fr 1.15fr;gap:10px}
.board-fields label{min-width:0;font-size:13px;color:var(--quiet);font-weight:600}
#board input,#board select{display:block;font-size:14px;font-weight:400;width:100%;margin-top:4px;height:42px}
#board input::placeholder{color:var(--quiet)}
.board-tools{display:flex;justify-content:space-between;align-items:center;font-size:13px;font-weight:600;margin:6px 0}
#board #board-reset{color:var(--accent);border:0;background:transparent;text-decoration:underline;text-underline-offset:3px}
.board-row{margin:0;padding:0;background:var(--card);border:1px solid var(--line);border-bottom:0;overflow-wrap:anywhere}
.board-row:last-child{border-bottom:1px solid var(--line)}
.board-row>summary{color:var(--ink);display:grid;grid-template-columns:minmax(0,1fr) 11em 12em 1em;
padding:13px 16px;align-items:center;gap:10px}
.board-row>summary::-webkit-details-marker{display:none}
.board-row>summary::after{content:"";width:7px;height:7px;border:solid var(--quiet);border-width:0 2px 2px 0;transform:rotate(45deg)}
.board-row[open]>summary{background:var(--tint)}
.board-row[open]>summary::after{transform:rotate(225deg)}
.board-name strong{font-size:15px}
.board-line,.board-meta,.board-date{color:var(--quiet);font-size:13px;font-variant-numeric:tabular-nums}
.board-meta{display:block;margin-top:3px}
.board-next{font-weight:600;color:var(--accent)}
.board-urgent,.board-late{display:inline-block;border-radius:4px;font-weight:600;padding:1px 6px;margin:0 5px 0 1px}
.board-urgent{background:var(--rule-bg);color:var(--rule)}
.board-late{background:var(--safe-bg);color:var(--safe)}
.board-row .case{margin:0;border:0;border-radius:0}
.board-draft{white-space:pre-wrap}
#board .board-copy{color:var(--accent);font-size:13px;margin:6px 8px 0 0}
#board .board-copy+span{font-size:13px;color:var(--quiet)}
@media(max-width:820px){
  .board-fields{grid-template-columns:repeat(4,minmax(0,1fr))}
  .board-fields label:first-child{grid-column:1/-1}
  .board-row>summary{grid-template-columns:minmax(0,1fr) minmax(0,1fr) 12px;gap:6px 8px;padding:12px}
  .board-name{grid-column:1/3}.board-row>summary::after{grid-column:3;grid-row:1/3}
}
@media(max-width:660px){
  #board .board-stats{grid-template-columns:repeat(3,1fr);gap:5px;margin-bottom:12px}
  #board [data-filter]{padding:7px 9px}
  .board-fields{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
  #board input,#board select{font-size:16px}
}
@media print{#board-controls,#board .board-copy{display:none}}
"""
