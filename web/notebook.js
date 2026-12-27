// Records are deliberately independent of CLI approvals and of any browser storage.
const Notebook = (() => {
  'use strict';

  const format = 'kimeru-notebook';
  const maxBytes = 8 * 1024 * 1024;
  const states = {draft:'下書き', sent:'送信確認済み', unknown:'送信不明'};
  const answers = {none:'回答を待たない', waiting:'回答待ち', answered:'回答受領済み'};
  const choices = {checking:'確認中', postponed:'自分の決定・約束の日時も変える', kept:'自分の決定・約束はそのまま', unrelated:'別件'};
  const edits = {edited:'記録を更新', replaced:'決定を置き換え', cancelled:'決定を取り消し', ended:'有効期限を終了'};
  const labels = {...choices, ...edits};
  // A judgement with verdicts on promises is about the decision only, and is named that way.
  const decisionChoices = {...choices, postponed:'自分の決定の日時も変える', kept:'自分の決定はそのまま'};
  const choiceName = (action, judged) => (judged ? decisionChoices : choices)[action] || edits[action];
  // Whether promises were judged apart from the decision when this draft was written. A replacement takes
  // the key of a draft away; its judgement is then known by the choice the draft was written for.
  const judgedApart = (row, c) => !!row?.history?.some(e=>e.tasks && e.key && (c.reviewKey ? e.key === c.reviewKey : e.action === c.followup));
  // What the person decided about one promise. The record keeps it apart from the judgement of the decision.
  const verdicts = {moved:'変える', kept:'そのまま', checking:'確認中', revised:'変更済み'};
  // Only an open verdict can be closed by hand later.
  const openVerdicts = {moved:verdicts.moved, checking:verdicts.checking};
  const statuses = {active:'有効', postponed:'変更・延期決定', cancelled:'取り消し済み', ended:'期限終了'};

  function today(now = new Date()) {
    return [now.getFullYear(), String(now.getMonth()+1).padStart(2,'0'), String(now.getDate()).padStart(2,'0')].join('-');
  }
  function requireThat(value, message = '記録の形式が正しくありません。Kimeruから書き出したJSONを選んでください。') {
    if (!value) throw new Error(message);
  }
  function object(value) {
    requireThat(value && typeof value === 'object' && !Array.isArray(value));
    return value;
  }
  function string(value = '', required = false) {
    requireThat(typeof value === 'string' && value.length <= 20000 && (!required || value.trim()));
    return value.trim();
  }
  function contactText(value = '', required = false) {
    string(value,required);
    return value; // Indentation, blank lines and trailing spaces belong to the user's draft.
  }
  function yesNo(value) {
    requireThat(typeof value === 'boolean');
    return value;
  }
  function oneOf(value, options) {
    requireThat(typeof value === 'string' && Object.prototype.hasOwnProperty.call(options, value));
    return value;
  }
  function day(value) {
    if (value === '') return value;
    requireThat(typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
      Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value, '日付を確認してください。');
    return value;
  }
  function timestamp(value) {
    requireThat(typeof value === 'string' && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value);
    return value;
  }
  function reviewKey(value) {
    requireThat(typeof value === 'string' && /^[a-f0-9]{64}$/.test(value));
    return value;
  }
  function contact(raw) {
    const c = object(raw);
    const state = oneOf(c.state, states);
    const answer = oneOf(c.answer, answers);
    requireThat(state === 'sent' || answer === 'none', '回答を追跡するには、まず送信履歴を確認してください。');
    const result = {to:string(c.to,true), text:contactText(c.text), state, done:yesNo(c.done), answer};
    // The file says when a text was left out on purpose. Without this, it looks as if it was never written.
    if (c.omitted !== undefined && yesNo(c.omitted) && !result.text) result.omitted = true;
    if (c.followup) result.followup = oneOf(c.followup, choices);
    if (c.reviewKey !== undefined) {
      requireThat(result.followup);
      result.reviewKey = reviewKey(c.reviewKey);
    }
    if (c.thread !== undefined) {
      requireThat(typeof c.thread === 'string' && /^[a-f0-9]{32}$/.test(c.thread));
      result.thread = c.thread;
    }
    return result;
  }
  function promise(raw) {
    const p = object(raw);
    return {who:string(p.who), to:string(p.to), what:string(p.what,true), due:string(p.due),
      condition:string(p.condition), done:yesNo(p.done), mine:yesNo(p.mine)};
  }
  function list(items, parse) {
    requireThat(Array.isArray(items));
    return items.map(parse);
  }
  // Parse known fields only, including historical snapshots. Never merge untrusted JSON into a model.
  function fields(raw) {
    const r = object(raw);
    const row = {project:string(r.project), content:string(r.content), reason:string(r.reason),
      assumption:string(r.assumption), evidence:string(r.evidence), source:string(r.source),
      until:day(r.until), tracked:yesNo(r.tracked), status:oneOf(r.status,statuses),
      contacts:list(r.contacts,contact), promises:list(r.promises,promise)};
    requireThat(row.content || row.contacts.length || row.promises.length, '決定・連絡・約束を少なくとも1つ入力してください。');
    requireThat(!row.tracked || row.content, '追跡する決定を入力してください。');
    return row;
  }
  const changeStates = {moved:'', cancelled:'取りやめ', undecided:'新しい日時は未定', '':'新しい日時の記載なし'};
  // What the comparison found. The premise comes from the decision, the evidence from the news.
  function changeFields(raw) {
    const c = object(raw);
    return {subject:string(c.subject,true), before:string(c.before), after:string(c.after), state:oneOf(c.state,changeStates),
      main:yesNo(c.main), premise:string(c.premise), evidence:string(c.evidence)};
  }
  function changeText(change) {
    return change.subject + '　' + (change.before || '変更前の日時は決定に記載なし') + ' → ' + (change.after || changeStates[change.state]);
  }
  // One rule, used wherever a verdict is read back, for which promise it is about: only while
  // that promise is still as it was. An edited promise has been revised by its owner.
  const identity = ['what','to','due','condition'];
  const alikePromise = (a,b)=>identity.every(k=>a[k] === b[k]);
  function snapshot(task, index, verdict) {
    return {index,what:task.what,to:task.to,due:task.due,condition:task.condition,verdict};
  }
  const openAlike = (promises, t) => promises.flatMap((p,i)=>p.mine && !p.done && alikePromise(p,t) ? [i] : []);
  // Maps the index of each open promise of mine to the saved verdict that is still about it.
  // Promises alike in every field are one group: paired in order while their number is the same.
  // With fewer left, which one is left cannot be told, so only a shared verdict stays.
  function verdictsFor(promises, judged = []) {
    const found = new Map();
    for (const [n,t] of judged.entries()) {
      if (judged.findIndex(other=>alikePromise(other,t)) !== n) continue;
      const group = judged.filter(other=>alikePromise(other,t)).sort((a,b)=>a.index - b.index);
      const open = openAlike(promises,t);
      if (open.length === group.length || (open.length < group.length && group.every(other=>other.verdict === t.verdict)))
        open.forEach((index,i)=>found.set(index,group[i]));
    }
    return found;
  }
  // The history has no identity for a promise, only the list before each edit. The editor removes
  // promises, adds them at the end and changes them where they stand: none moves down. So through
  // each edit, a promise that the edit left as it was is the one that reads the same, at its place
  // or before it. One that the edit changed is the one at its place, unless the list got shorter:
  // a removed promise moves the later ones up. It keeps its words and recipient, and no other
  // promise has them: two such cannot be told apart. Gives that promise of mine as it stood in the
  // first list and as it stands now, with its place now, or nothing where the lists do not say.
  const asWritten = p=>JSON.stringify([...identity,'who','done','mine'].map(k=>p[k]));
  function follow(lists, index) {
    const then = lists[0][index];
    if (!then) return null;
    const named = p=>p.what === then.what && p.to === then.to;
    let at = index;
    for (const [n,list] of lists.entries()) {
      if (n) {
        const before = lists[n - 1], same = list.slice(0,at + 1).findIndex(p=>asWritten(p) === asWritten(before[at]));
        at = same >= 0 ? same : list.length >= before.length ? at : -1;
      }
      if (at < 0 || !named(list[at]) || list.filter(named).length !== 1) return null;
    }
    const now = lists.at(-1)[at];
    return then.mine && now.mine ? {then,now,at} : null;
  }
  // The person's conclusion on an open verdict. It is written where the verdict is, with what it was.
  function settle(row, position, index) {
    const tasks = row.history[position]?.tasks || [];
    const entry = verdictsFor(row.promises,tasks).get(index);
    requireThat(entry && entry.verdict in openVerdicts, '記録が更新されました。もう一度確認してください。');
    const group = tasks.filter(t=>alikePromise(t,entry));
    const closed = new Set(openAlike(row.promises,entry).length < group.length ? group : [entry]);
    const settled = new Date().toISOString();
    return {...row, history:row.history.map((e,i)=>i !== position ? e
      : {...e, tasks:tasks.map(t=>closed.has(t) ? {...t,verdict:'kept',was:t.verdict,settled} : t)})};
  }
  function taskVerdict(raw) {
    const t = object(raw);
    requireThat(Number.isSafeInteger(t.index) && t.index >= 0);
    const result = snapshot({what:string(t.what,true), to:string(t.to), due:string(t.due), condition:string(t.condition)},
      t.index, oneOf(t.verdict,verdicts));
    if (t.was === undefined && t.settled === undefined) return result;
    requireThat(result.verdict === 'kept');
    return {...result, was:oneOf(t.was,openVerdicts), settled:timestamp(t.settled)};
  }
  function logEntry(raw) {
    const e = object(raw);
    const item = {at:timestamp(e.at), action:oneOf(e.action,labels), reason:string(e.reason)};
    if (item.action in choices) {
      if (e.progress !== undefined && yesNo(e.progress)) {
        requireThat(item.action === 'checking');
        item.progress = true;
      }
      const review = {...item, key:reviewKey(e.key), news:string(e.news)};
      if (e.change !== undefined) review.change = changeFields(e.change);
      if (e.unchanged !== undefined) review.unchanged = list(e.unchanged,name=>string(name,true));
      // Who brought the news, as the person chose it. Empty means nobody; absent means not chosen.
      if (e.sender !== undefined) {
        requireThat(typeof e.sender === 'string');
        review.sender = string(e.sender);
      }
      if (e.tasks !== undefined) {
        requireThat(item.action !== 'unrelated');
        const tasks = list(e.tasks,taskVerdict);
        // No verdict and an empty list mean the same. Records without own promises stay as they were.
        if (tasks.length) review.tasks = tasks;
      }
      return review;
    }
    return {...item, before:fields(e.before)};
  }
  function parseRecord(raw) {
    const r = object(raw);
    requireThat(typeof r.id === 'string' && /^[a-f0-9]{32}$/.test(r.id));
    const row = {id:r.id, created:timestamp(r.created), ...fields(r), history:list(r.history,logEntry)};
    if (row.contacts.some(c=>c.reviewKey)) {
      const known = latest(row);
      requireThat(row.contacts.every(c=>!c.reviewKey || known.has(c.reviewKey)),
        '下書きに対応する判断が見つかりません。別のJSONを確認してください。');
      return row;
    }
    // Older files only identified the contact thread and action. Infer the
    // missing link once, and only with one possible incoming message. Never
    // choose a draft by its position in the history or its recipient alone.
    if (row.contacts.some(c=>c.followup) && !row.history.some(e=>e.action === 'replaced')) {
      const reviews = row.history.filter(e=>e.key);
      if (new Set(reviews.map(e=>e.key)).size === 1) {
        const actions = new Set(reviews.map(e=>e.action));
        for (const c of row.contacts) {
          if (c.state === 'draft' && actions.has(c.followup)) c.reviewKey = reviews[0].key;
        }
      }
    }
    return row;
  }
  const hex = bytes => Array.from(bytes, n=>n.toString(16).padStart(2,'0')).join('');
  const newId = () => hex(crypto.getRandomValues(new Uint8Array(16)));
  function create(input) {
    return {id:newId(), created:new Date().toISOString(),
      ...fields({project:'',content:'',tracked:false,until:'',contacts:[],promises:[],...input,status:'active'}), history:[]};
  }
  function active(row, date = today()) {
    return !!row.content && row.tracked && row.status === 'active' && (!row.until || row.until >= date);
  }
  function status(row, date = today()) {
    if (!row.content) return '連絡・約束';
    if (row.status !== 'active') return statuses[row.status];
    if (row.until && row.until < date) return '期限終了';
    return row.tracked ? '追跡中' : '見直しの対象外';
  }
  function title(row) {
    return row.content || row.promises[0]?.what || (row.contacts[0].to + 'への連絡');
  }
  function edit(row, input, action = 'edited', reason = '', forgetOriginal = action === 'edited') {
    oneOf(action,edits);
    const next = fields({...input, status:action === 'replaced' ? 'active' : action === 'edited' ? row.status : action});
    // A replacement reuses the row id, so identical news can have the same key.
    // Retain existing drafts as records without reusing them for a new decision.
    if (action === 'replaced') for (const c of next.contacts) delete c.reviewKey;
    const before = fields(row);
    if (JSON.stringify(next) === JSON.stringify(before) && action === 'edited') return row;
    const history = [...row.history,{at:new Date().toISOString(),action,reason:string(reason),before}];
    // Clearing the original must not leak it through a previous version on a later full export.
    const clear = forgetOriginal && before.source && !next.source;
    return {...row, ...next, history:clear ? history.map(e=>e.before?.source === before.source
      ? {...e,before:{...e.before,source:''}} : e) : history};
  }
  // A comparison key lets a notebook omit the incoming text without losing "already reviewed".
  async function key(row, news) {
    const normalized = news.normalize('NFKC').replace(/\s+/gu,'').replace(/[。.!！]+$/u,'');
    requireThat(normalized, '新着の内容を入力してください。');
    const bytes = new TextEncoder().encode(row.id + '\n' + normalized);
    return hex(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)));
  }
  function latest(row) {
    const actions = new Map();
    for (const e of row.history) {
      if (e.action === 'replaced') actions.clear();
      else if (e.key) {
        actions.delete(e.key);
        actions.set(e.key,e);
      }
    }
    return actions;
  }
  const seen = (row, key) => latest(row).get(key);
  const pending = row => Array.from(latest(row).values()).filter(e => e.action === 'checking').reverse();
  // A thread identifies one contact, not a particular incoming message.
  // Never combine independent contacts just because their display names are equal.
  function outreach(row, key) {
    if (key === undefined) {
      const reviews = latest(row);
      if (reviews.size === 1) key = reviews.keys().next().value;
    }
    const groups = new Map();
    for (const [index,c] of row.contacts.entries()) {
      const key = c.thread ? c.thread + ':' + c.to : index;
      if (!groups.has(key)) groups.set(key,[]);
      groups.get(key).push({contact:c,index});
    }
    const result = [];
    for (const items of groups.values()) {
      const uncertain = items.find(item=>item.contact.state === 'unknown');
      const sent = items.slice().reverse().find(item=>item.contact.state === 'sent');
      if (uncertain) { result.push(uncertain); continue; }
      const drafts = items.filter(item=>item.contact.state === 'draft');
      const matches = drafts.filter(({contact:c})=>!c.followup || (key && c.reviewKey === key));
      const match = matches.length === 1 ? matches[0] : null;
      const separate = !!drafts.length && !match;
      if (sent) {
        result.push({...sent,saved:match?.contact,draftIndex:match?.index,separate});
      } else if (match) {
        result.push({index:items[0].index,contact:match.contact,draftIndex:match.index});
      } else {
        // A draft-only thread still needs a new proposal, without exposing a
        // different review's text or overwriting its slot on confirmation.
        const {contact:c,index} = items[0];
        result.push({index,separate:true,contact:{to:c.to,thread:c.thread,text:'',state:'draft',done:false,answer:'none'}});
      }
    }
    return result;
  }
  function judge(row, review, date = today(), drafts = new Map()) {
    requireThat(active(row,date), 'この決定は追跡の対象外です。');
    const action = oneOf(review.action,choices);
    const previous = seen(row, review.key);
    // Only an explicit update to an existing, still open review can append progress.
    if (review.progress) {
      requireThat(previous?.action === 'checking' && action === 'checking','確認中の判断を開き直してください。');
    } else {
      requireThat(!previous || (previous.action === 'checking' && action !== 'checking'), '同じ新着をすでに確認しています。');
    }
    const event = logEntry({...review, action, at:new Date().toISOString()});
    if (event.progress && !event.reason) event.reason = previous.reason;
    // The news itself may be missing from the file. What it changed is not.
    if (!event.change && previous?.change) event.change = previous.change;
    if (!event.unchanged && previous?.unchanged) event.unchanged = previous.unchanged;
    let updated = row;
    if (drafts.size) {
      requireThat(action !== 'unrelated');
      const contacts = [...row.contacts];
      const plans = new Map(outreach(row,event.key).map(item=>[item.index,item]));
      for (const [index,text] of drafts) {
        const plan = plans.get(index);
        requireThat(plan && plan.contact.state !== 'unknown');
        const old = plan.contact;
        const draft = {to:old.to, state:'draft', text:contactText(text,true), followup:action,
          reviewKey:event.key, thread:old.thread || newId(), done:false, answer:'none'};
        if (event.progress && plan.draftIndex !== undefined && contacts[plan.draftIndex].text === draft.text) continue;
        // Keep previous sends and other reviews intact, including any open wait.
        if (!old.thread) contacts[index] = {...contacts[index],thread:draft.thread};
        contacts[plan.draftIndex ?? contacts.length] = draft;
      }
      updated = edit(row,{...row,contacts},'edited','見直し後の下書きを記録');
    }
    if (event.progress && updated === row && event.reason === previous.reason && event.sender === previous.sender &&
      JSON.stringify(event.tasks) === JSON.stringify(previous.tasks)) return row;
    return {...updated, status:action === 'postponed' ? 'postponed' : row.status, history:[...updated.history,event]};
  }
  function queues(rows, date = today()) {
    const review = [], mine = [], waiting = [];
    for (const row of rows) {
      if (active(row,date)) review.push({row, pending:pending(row).length});
      row.promises.forEach((p,i) => { if (p.mine && !p.done) mine.push({row, item:p, index:i}); });
      row.contacts.forEach((c,i) => { if (c.state === 'sent' && c.answer === 'waiting') waiting.push({row,item:c,index:i}); });
    }
    return [review.sort((a,b) => b.pending-a.pending),mine,waiting];
  }
  // What to write where the texts do not say. Never leave a gap that reads as a finished sentence.
  const blanks = {what:'（何が、いつからいつに変わったかを記入）', date:'（新しい日時を記入。未定ならその旨）'};
  // The facts as far as the comparison found them. A new date never becomes a request to stop work.
  function facts(change, wait = true) {
    const {subject,before,after,state} = change;
    const from = before ? before + 'から' : '';
    if (state === 'moved') return subject + 'が、' + from + after + 'に変更になりました。';
    const was = subject + (before ? '（' + before + '）' : '');
    if (state === 'cancelled') return was + 'は取りやめになりました。';
    if (state === 'undecided') return was + 'が延期になりました。新しい日時は未定です。' +
      (wait ? '決まるまで、この日時に合わせた作業はいったんお待ちください。' : '');
    return was + 'の日時が変更になりました。' + blanks.date;
  }
  // Before the person says otherwise, nothing is assumed to stand or to move. A date that was corrected
  // after the news was judged is a fact of the record, and so is what the news says stays.
  const defaultVerdict = (effect, corrected) => corrected ? 'revised' : effect.stays ? 'kept' : 'checking';
  const promiseHeads = {kept:'次の約束は、今の予定を維持します。', moved:'次の約束は、日時を変更します。',
    revised:'次の約束は、日時を変更しました。', checking:'次の約束は、影響を確認中です。'};
  const unnamedWork = 'こちらで引き受けた作業は、今の予定を維持します。';
  // Promises are always named, grouped by what was decided about each.
  function promiseBlocks(tasks) {
    return Object.entries(promiseHeads).flatMap(([verdict,head])=>{
      const lines = tasks.filter(t=>t.verdict === verdict).map(t=>'・' + t.name + (verdict === 'moved' ? blanks.date : ''));
      return lines.length ? [head,...lines] : [];
    }).join('\n');
  }
  // A recorded text is the person's own, unless a line the tool wrote now says something that was not
  // decided. "judged" holds the promises as they were judged when the text was recorded: a line that
  // names one of them, which is no longer open as it was (edited, completed or deleted), makes the text
  // outdated too. Words after the name, such as a date filled in, are the person's own, and so is a
  // line that names no promise the record knows.
  function outdated(text, {tasks = [], allKept = true, nameOf}, judged = []) {
    if (!allKept && text.includes(unnamedWork)) return true;
    const then = nameOf ? judged.map(t=>nameOf(t,t.verdict)) : [];
    let said = '';
    for (const line of text.split(/\r?\n/u)) {
      const head = Object.keys(promiseHeads).find(verdict=>line.endsWith(promiseHeads[verdict]));
      if (head) { said = head; continue; }
      // Another sentence ends the list. A later list of the person's own names no promise.
      if (!line.startsWith('・')) { if (line.trim()) said = ''; continue; }
      if (!said) continue;
      const name = line.slice(1).replace(blanks.date,'');
      // The longest name that fits is the promise the line is about. A promise as it was judged that
      // fits further than any open one is what the line speaks of, and it is not open as it was.
      const fits = tasks.filter(t=>name.startsWith(t.name)), length = Math.max(0,...fits.map(t=>t.name.length));
      if (then.some(was=>was.length > length && name.startsWith(was))) return true;
      if (fits.length && fits.filter(t=>t.name.length === length).every(t=>t.verdict !== said)) return true;
    }
    return false;
  }
  // The change that someone reported and the person's own promises are two statements. "own" holds
  // the promises that concern this recipient with their verdicts, and whether every promise stands.
  function instructions(c, action, row, saved, change = null, told = false, own = {}) {
    if (action === 'unrelated') return null;
    if (c.state === 'unknown') return {label:'先に送信履歴を確認', text:'', hint:'送信の有無が分かるまで、再送や訂正を控えてください。'};
    const tasks = own.tasks || [];
    const topic = !change?.main && row.content.match(/公開|リリース|納品|出荷|移行|検収|提供開始/)?.[0];
    const schedule = topic ? topic + 'の予定' : 'こちらの予定';
    const sent = c.state === 'sent';
    const previous = saved || (!sent && c);
    const judged = row.history?.flatMap(e=>e.tasks && (!previous?.reviewKey || e.key === previous.reviewKey) ? e.tasks : []) || [];
    if (previous?.followup === action && previous.text && !outdated(previous.text,own,judged))
      return {label:'記録済みの下書き', hint:'前の文案です。今回の状況と合っているか確認してください。', text:previous.text};
    const received = !told ? '' : (!change ? '変更の件' : change.subject + (change.state === 'moved'
      ? 'を' + (change.before ? change.before + 'から' : '') + change.after + 'に変更する件'
      : change.state === 'cancelled' ? 'を取りやめる件' : 'の日時変更の件')) + '、承知しました。' + (change ? '' : blanks.what);
    const check = '対象と日時が合っているか確認し、（ ）が残っていれば書き換えてください。';
    const reply = text => ({label:'承知の返事',text,hint:'変更を知らせてきた相手への返事です。' + check});
    const original = !sent && c.text && !c.followup;
    // A date that was already changed corrects whatever was sent before, under any choice.
    const corrected = tasks.some(t=>t.verdict === 'revised');
    const correction = text => ({label:'訂正案',text,hint:'前回の連絡に日程が含まれていたか確認し、必要な場合だけ訂正してください。' + check});
    if (action === 'kept') {
      if (original && tasks.every(t=>t.verdict === 'kept'))
        return {label:'下書きを再確認', hint:'日付・条件を確かめてから、ご自身で送信してください。', text:c.text};
      if (own.conflict) return {label:'文案は用意していません', text:'', blank:true, hint:own.conflict};
      const kept = tasks.length ? promiseBlocks(tasks) : own.allKept === false ? '' : unnamedWork;
      const text = (received || (change ? facts(change,false) : blanks.what)) + kept;
      if (sent && corrected && !told) return correction(text);
      return sent
        ? {label:'状況説明案', text, hint:'こちらの約束に変更がなければ訂正は不要です。必要な場合のみお使いください。' + check}
        : {label:told ? '承知の返事' : original ? '下書きを保留・修正' : '状況説明案', text,
          hint:'相手が知らせた変更と、こちらの約束を分けて書いています。' + check};
    }
    const changed = action === 'postponed';
    // Do not ask anyone to wait for a date while saying that a promise to them stands or has its new date.
    const wait = !tasks.some(t=>t.verdict === 'kept' || t.verdict === 'revised');
    // A premise moved and the decision's own date did not: what was decided needs its own sentence.
    const premise = !!change && !change.main;
    let text;
    if (tasks.length && !premise) text = received || (change ? facts(change,wait) : blanks.what);
    else if (told) text = received + (changed ? '' : (change?.main ? '' : schedule + 'への') + '影響を確認しています。');
    else if (!changed) {
      text = change ? facts(change,wait) + (change.main ? '影響を確認中です。' : schedule + 'への影響を確認中です。')
        : schedule + 'について、変更の影響を確認中です。' + blanks.what;
    } else if (!change) text = schedule + 'を変更することにしました。' + blanks.what;
    else if (change.main) text = facts(change,wait);
    // The premise moved. The new date of the decision itself is not in either text.
    else text = facts(change,wait) + 'これに伴い、' + schedule + 'を変更することにしました。' + blanks.date;
    text += promiseBlocks(tasks);
    if (told) return reply(text);
    // An earlier message may need correcting unless every promise to this recipient stands.
    const moves = premise || !tasks.length || tasks.some(t=>t.verdict !== 'kept');
    if (sent) return corrected || (changed && moves) ? correction(text)
      : {label:'状況説明案',text,hint:'日時の変更や延期を決める前に、どの条件を伝えていたか確認してください。' + check};
    return c.text ? {label:'下書きを保留・修正',text,hint:'元の下書きは送らず、必要なら次の文案に差し替えてください。' + check}
      : {label:'状況説明案',text,hint:'まだ何も送っていない相手への文案です。' + check};
  }

  const role = '(?:チーム|グループ|事業部|部門|担当者?|窓口)';
  const baseName = name => name.normalize('NFKC').replace(new RegExp('(?:' + role + '|さん|様|部|課|係)+$','u'),'');
  const sameParty = (a,b) => baseName(a) === baseName(b);
  // People and teams that a text names. Candidates to consider, never recipients by themselves.
  // A list such as "…はX、…はY" gives each job its owner. One pair alone may as well be a date or a material.
  function owners(text) {
    const pair = /([^、，,はも]{1,30})は([一-龠々ァ-ヶーA-Za-z]{2,12})(?=[、，,]|(?:で|に)(?:お願|対応|進め|担当))/gu;
    return text.split(/[。\n]/u).flatMap(sentence=>{
      const listed = Array.from(sentence.matchAll(pair),([,task,name])=>({task:task.trim(),name}))
        .filter(({name})=>!/[日曜時月週年分]|午前|午後|正午|未定/u.test(name));
      return listed.length > 1 ? listed : [];
    });
  }
  function parties(text) {
    const found = new Map();
    const pattern = new RegExp('[一-龠々ァ-ヶーA-Za-z0-9]{1,14}?' + role + '|[一-龠々ァ-ヶーA-Za-z]{2,14}?(?:さん|様)(?![々一-龠])|[一-龠々ァ-ヶーA-Za-z]{2,10}?部(?![一-龠々ァ-ヶー])','gu');
    for (const [name] of text.matchAll(pattern)) {
      const base = baseName(name);
      if (!base || /^(?:客|皆|各|御?担当|貴社|弊社|一|全|別|同|両)$/u.test(base)) continue;
      if (!found.has(base)) found.set(base,name);
    }
    for (const {name} of owners(text)) if (!found.has(baseName(name))) found.set(baseName(name),name);
    return [...found.values()];
  }
  // Whether the reason or the news itself says that this person brought the news.
  function informedBy(name, reason, news) {
    const base = baseName(name).replace(/[.*+?^$\{}()|[\]\\]/g,'\\$&');
    if (!base) return false;
    const who = base + '(?:' + role + '|部|課|係)?(?:の[^。、\\s]{1,10}?)?(?:さん|様)?';
    return new RegExp(who + '(?:から|より)','u').test(reason.normalize('NFKC')) ||
      new RegExp('(?:^|[。\\n])[^。\\n]{0,12}?' + who + '(?:です|でございます)[。\\n]','u').test(news.normalize('NFKC'));
  }

  function read(text) {
    requireThat(new TextEncoder().encode(text).length <= maxBytes, 'JSONは8 MB以内に分けてください。');
    let data;
    try { data = JSON.parse(text.replace(/^\uFEFF/,'')); }
    catch { throw new Error('JSONを読み取れません。ファイルの内容をご確認ください。'); }
    requireThat(object(data).format === format && data.version === 1);
    const records = list(data.records, parseRecord);
    requireThat(records.length > 0 && new Set(records.map(r => r.id)).size === records.length);
    for (const row of records) ensureFits(row);
    return records;
  }
  function ensureFits(row) {
    const json = JSON.stringify({format,version:1,records:[row]},null,2) + '\n';
    requireThat(new TextEncoder().encode(json).length <= maxBytes,
      'この記録だけで8 MBを超えます。今の記録を書き出し、新規の記録に分けてください。');
  }
  // A name (or thread) can occur more than once. A selection is scoped to the
  // exact record, version and contact shown in this export dialog.
  function draftKey(row, index, version = 'current') {
    return row.id + ':' + version + ':' + index;
  }
  // Compare the same record in two files. Equal totals can hide a different
  // selection. Match repeated copies once each and keep old snapshots separate
  // from the drafts available to resume work. Only counts leave this function.
  function replacementChanges(current, incoming) {
    requireThat(current.id === incoming.id);
    function inventory(row) {
      const groups = {drafts:[], previous:[], decisions:[], progress:[], other:[], promises:[]};
      function bodies(fields, at) {
        if (fields.source) groups.other.push(['source',at,fields.source]);
        for (const c of fields.contacts) {
          if (!c.text) continue;
          const group = c.state === 'draft' ? (at ? groups.previous : groups.drafts) : groups.other;
          group.push([c.state,at,c.to,c.thread,c.reviewKey,c.followup,c.text]);
        }
      }
      bodies(row);
      for (const p of row.promises) groups.promises.push([p.who,p.to,p.what,p.due,p.condition,p.mine,p.done]);
      for (const e of row.history) {
        if (e.before) bodies(e.before,e.at);
        if (e.key) {
          (e.progress ? groups.progress : groups.decisions).push([e.at,e.key,e.action,e.reason,e.change && changeText(e.change),e.tasks,e.sender]);
          if (e.news) groups.other.push(['news',e.at,e.key,e.news]);
        }
      }
      return groups;
    }
    const tab = inventory(current), file = inventory(incoming);
    const changes = {};
    for (const name of Object.keys(tab)) {
      const available = new Map();
      for (const part of file[name]) {
        const key = JSON.stringify(part);
        available.set(key,(available.get(key) || 0) + 1);
      }
      let removed = 0;
      for (const part of tab[name]) {
        const key = JSON.stringify(part);
        if (available.get(key)) available.set(key,available.get(key) - 1);
        else removed++;
      }
      changes[name] = {before:tab[name].length, after:file[name].length, removed};
    }
    return changes;
  }
  function dump(rows, selected, options = {}) {
    const ids = new Set(selected);
    const records = rows.filter(row => ids.has(row.id)).map(parseRecord);
    requireThat(records.length, '書き出す記録を選んでください。');
    function filterBody(row, fields, version) {
      if (options?.source !== true) fields.source = '';
      fields.contacts.forEach((c,index) => {
        const keep = c.state === 'draft'
          ? options?.drafts?.has(draftKey(row,index,version)) === true
          : options?.past === true;
        if (!keep && c.text) {
          c.text = '';
          c.omitted = true;
        }
      });
    }
    // Keep the old explicit "true" for full exports by existing callers.
    if (options !== true) for (const row of records) {
      filterBody(row,row);
      row.history.forEach((e,version) => {
        if (e.before) filterBody(row,e.before,version);
        if (e.key && options?.news !== true) {
          e.news = '';
          if (e.change) e.change.evidence = '';
        }
      });
    }
    const text = JSON.stringify({format,version:1,records},null,2) + '\n';
    requireThat(new TextEncoder().encode(text).length <= maxBytes, '8 MBを超えます。記録を分けて書き出してください。');
    return text;
  }
  // Escape user-provided Markdown too. A rendered note must not introduce embedded images or HTML.
  function markdown(rows) {
    const lines = ['# Kimeru の記録',''];
    const escape = text => text.replace(/[\\\x60*_[\]{}()#+.!|~<>$&=-]/g,'\\$&').replace(/[\r\n]+/g,' ');
    const line = (name,value) => { if (value) lines.push('- **' + name + '**　' + escape(value)); };
    let owner = null;
    function describe(row) {
      line('案件',row.project);
      line('決定',row.content);
      line('理由',row.reason);
      line('前提',row.assumption);
      line('根拠',row.evidence);
      line('受け取った文章',row.source);
      line('見直し期限',row.until);
      for (const c of row.contacts) {
        line('連絡', [c.to,c.followup && '「' + choiceName(c.followup,judgedApart(owner,c)) + '」を選んだときの連絡',states[c.state],c.done ? '作業完了' : '作業未完了',answers[c.answer],c.text].filter(Boolean).join(' ・ '));
      }
      for (const p of row.promises) {
        line('約束',[p.done ? '完了' : '未完了', p.mine ? '自分が返す' : '',p.who,
          p.to && p.to+'へ',p.what,p.due && '期限 '+p.due,p.condition && '条件 '+p.condition].filter(Boolean).join(' ・ '));
      }
    }
    for (const [i,row] of rows.entries()) {
      lines.push('## ' + (i+1) + '　' + status(row),'');
      owner = row;
      line('記録日時',row.created);
      describe(row);
      for (const e of row.history) {
        lines.push('', '### ' + (e.progress ? '確認中の経過' : choiceName(e.action,e.tasks)) + '　' + e.at, '');
        if (e.change) line('変わったこと',changeText(e.change));
        for (const name of e.unchanged || []) line('変わらないと書かれていること',name);
        if (e.change) line('決定の側の根拠',e.change.premise);
        if (e.change) line('新着の側の根拠',e.change.evidence);
        for (const t of e.tasks || []) line('約束の判断',
          [verdicts[t.verdict],t.what,t.to && t.to + 'へ',t.due && '期限 ' + t.due,
            t.was && '「' + verdicts[t.was] + '」から変更 ' + t.settled].filter(Boolean).join(' ・ '));
        line('知らせてきた相手',e.sender);
        line('判断の理由',e.reason);
        line('新着',e.news);
        if (e.before) { lines.push('', '**変更前**', ''); describe(e.before); }
      }
      lines.push('');
    }
    return lines.join('\n');
  }
  return {today,states,answers,choices,choiceName,judgedApart,labels,verdicts,defaultVerdict,snapshot,verdictsFor,follow,settle,outdated,create,edit,active,status,title,key,
    latest,seen,pending,judge,queues,
    outreach,instructions,changeText,owners,parties,sameParty,informedBy,read,draftKey,dump,markdown,maxBytes,ensureFits,replacementChanges};
})();
