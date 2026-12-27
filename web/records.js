const queueNames = ['見直す決定','自分が返す約束','相手の回答待ち'];
const queueIcons = ['review','reply','clock'];
function reviewCounts(items) {
  return '確認中 ' + items.filter(item=>item.pending).length + '件 ／ 追跡中 全' + items.length + '件';
}
function nextCheck(entry) {
  return entry.reason || (entry.change ? '変更の影響を確認　' + Notebook.changeText(entry.change)
    : entry.news ? '新着の影響を確認　' + entry.news : '新着と決定の前提を確認');
}
// Preserve free-form deadlines, including relative dates, exactly as entered.
let dueHintId = 0;
function dueField(label, control) {
  const help = hint('「明日」もそのまま残ります。日付での入力をおすすめします。');
  help.id = 'due-help-' + (++dueHintId);
  control.setAttribute('aria-describedby',help.id);
  return el('div','due-field',field(label,control),help);
}
function promiseOverview(row) {
  const items = [...row.promises].sort((a,b)=>Number(a.done)-Number(b.done) || Number(b.mine)-Number(a.mine));
  const lines = items.slice(0,3).map(p=>{
    const to = p.to ? short(p.to,40) + 'へ' : '宛先未記入';
    const due = p.due ? '期限　' + short(p.due,40) : '期限未記入';
    return el('span','promise-overview',
      row.content || items.length > 1 ? el('span','',short(p.what,32)) : null,
      el('span','',to),el('span','',due),
      p.condition ? el('span','','条件　' + short(p.condition,40)) : null,p.done ? tag('完了','neutral') : null);
  });
  if (items.length > lines.length) lines.push(el('span','muted','ほか' + (items.length - lines.length) + '件'));
  return lines;
}
// The latest change of a decision, from its own history. A file saved without the
// news still has the change itself, or at least both versions of the decision.
function knownChange(row) {
  const last = decisionChanges(row).at(-1);
  if (!last) return null;
  const reasons = row.history.slice(0,last.index + 1).filter(e=>e.action === 'postponed' || e.action === 'replaced').map(e=>e.reason);
  const review = row.history.slice(0,last.index + 1).findLast(e=>e.action === 'postponed');
  const sender = row.history.findLast((e,i)=>i <= last.index && e.sender !== undefined &&
    (i === last.index || sameChange(e.change,last.change,last.reported)))?.sender;
  return {change:last.change?.subject ? last.change : null, reason:reasons.filter(Boolean).slice(-2).join('\n'), news:review?.news || '', sender};
}
// A sender the person chose counts while a contact still has that name. "Nobody" is a choice too.
function chosenSender(row, name) {
  return name !== undefined && (!name || row.contacts.some(c=>c.to === name)) ? name : undefined;
}
function changeNote(row, contact) {
  const known = knownChange(row);
  if (!known) return '';
  const chosen = chosenSender(row,known.sender);
  const told = chosen !== undefined ? chosen === contact.to : Notebook.informedBy(contact.to,known.reason,known.news);
  return Notebook.instructions({...contact,text:'',followup:undefined},'postponed',row,null,known.change,told).text;
}
const deadlineOf = task => task.due || PremiseCheck.stated(task.what).at(-1) || '';

// What moved, for each time the decision was changed, oldest first. The other dates of
// the decision did not move, so a promise that carries one of them is not affected by it.
function decisionChanges(row) {
  const found = [];
  const versionText = v => v.content + '\n' + v.assumption;
  // With one date only, there is no doubt which one the change was about.
  const only = v => {
    const dates = [...new Set(PremiseCheck.stated(versionText(v)))];
    return dates.length === 1 ? {subject:'',before:dates[0],after:'',state:'',main:true} : null;
  };
  row.history.forEach((e,index)=>{
    const next = row.history.slice(index + 1).find(later=>later.before)?.before || row;
    if (e.action === 'postponed') {
      const change = e.change || (e.news ? matchRecord(next,e.news).change : null) || only(next);
      const unchanged = e.unchanged || (e.news ? PremiseCheck.unchanged(e.news,change?.subject) : []);
      found.push({index,at:e.at,change,unchanged,reported:true});
    } else if (e.action === 'replaced' && e.before.content && PremiseCheck.redated(versionText(e.before),versionText(next))) {
      const moved = [...PremiseCheck.shifts(e.before.content,next.content),...PremiseCheck.shifts(e.before.assumption,next.assumption,false)];
      for (const change of moved.length ? moved : [only(e.before)]) found.push({index,at:e.at,change});
    }
  });
  return found;
}

// How one promise relates to what moved. Only the person who made it can say whether it still holds.
function promiseEffect(task, changes, unchanged) {
  const latest = changes.at(-1), value = [task.due,task.what,task.condition].join('\n');
  const updated = !!latest?.after && PremiseCheck.repeats(latest.after,value).length > 0;
  const dates = new Set(), reasons = [];
  for (const {before} of updated ? [] : changes) {
    const same = before ? PremiseCheck.repeats(before,value) : [];
    if (!same.length) continue;
    for (const part of same) dates.add(part);
    // A replacement that made the reported change repeats its date.
    const reason = '変わる前の日時（' + before + '）と一致しています';
    if (!reasons.includes(reason)) reasons.push(reason);
  }
  const tied = reasons.length > 0;
  if (latest) {
    const due = deadlineOf(task);
    if (!tied && due && latest.before && latest.after) {
      const was = PremiseCheck.order(due,latest.before), now = PremiseCheck.order(due,latest.after);
      if (was !== null && now !== null && (was > 0) !== (now > 0))
        reasons.push('期限（' + due + '）が、新しい日時（' + latest.after + '）より' + (now > 0 ? '後' : '前') + 'になります');
    }
    if (!updated && latest.subject && PremiseCheck.mentions(latest.subject,value)) reasons.push('変わった「' + latest.subject + '」が書かれています');
    const anchor = [task.what,task.due,task.condition].map(part=>PremiseCheck.anchored(part,latest.subject)).find(Boolean);
    if (anchor) reasons.push('「' + anchor + '」は、変わった日時を基準にした表現の可能性があります');
  }
  const stays = unchanged.find(name=>PremiseCheck.concerns(name,task.what));
  return {dates:[...dates],reasons,tied,updated,stays};
}
const unknownReason = task => deadlineOf(task) ? '変わった日時との関係は分かりませんが、期限があります' : '変わった日時との関係は分かりません。期限は未記入です';
const staysReason = name => '新しい情報に「' + name + '」は変わらないと書かれています';
const sameProject = row => ui.rows.filter(owner=>owner.id === row.id || (row.project && owner.project === row.project));

// The person's open promises in this record, each with the verdict that verdictOf gives it.
function ownTasks(row, change, unchanged, verdictOf) {
  return row.promises.flatMap((task,index)=>{
    if (!task.mine || task.done) return [];
    const effect = change ? promiseEffect(task,[change],unchanged || []) : {reasons:[]};
    return [{index,task,effect,verdict:verdictOf({index,effect})}];
  });
}
// What one recipient is told about: promises made to them, and those made to nobody in particular.
// A promise without a verdict is not mentioned, and keeps any sentence from covering all of them.
function ownFor(tasks, to, change) {
  // One promise is one line of a draft, also when it was written on several.
  const nameOf = (task,verdict)=>promiseSentence(task,verdict === 'revised').replace(/。$/u,'').replace(/\s*[\r\n]+\s*/g,' ');
  return {
    tasks:tasks.filter(({task,verdict})=>verdict && (!task.to || Notebook.sameParty(task.to,to)))
      .map(({task,verdict})=>({verdict,name:nameOf(task,verdict)})),
    nameOf,
    allKept:tasks.every(item=>item.verdict === 'kept'),
    // With no promise to speak of, "unchanged" would be said about the changed decision itself.
    conflict:!tasks.length && change?.main ? '変わったのは、この決定そのものの予定です。' +
      '「そのまま」と書くと新しい情報と食い違うおそれがあるため、文案は出していません。変更を受け取ったことと、約束をどうするかを、ご自身で書いてください。' : ''
  };
}
// Replacing the decision with the reported date is still the change that was judged. Without a new
// date, as after a cancellation or a postponement, no later date is the same change. Two news tell of
// the same change only when they name the same thing: something else can move between the same dates.
// News may name the thing by its schedule: the comparison takes that for the thing, and so does this.
// A replacement may word the thing differently or not at all, so there the dates decide.
function sameChange(later, judged, reported = false) {
  const same = (a,b)=>a === b || PremiseCheck.order(a,b) === 0;
  return !!later?.after && !!judged?.after && same(later.before,judged.before) && same(later.after,judged.after) &&
    (!reported || (!!later.subject && !!judged.subject && PremiseCheck.sameThing(later.subject,judged.subject)));
}

// For each news the latest judgement counts, over the whole history. Newest first.
function judgements(row) {
  const latest = new Map();
  row.history.forEach((e,position)=>{
    if (!e.key) return;
    latest.delete(e.key);
    latest.set(e.key,{position,change:e.change,verdicts:e.tasks ? Notebook.verdictsFor(row.promises,e.tasks) : new Map()});
  });
  return [...latest.values()].reverse();
}
// The verdict in force for each promise: that of the most recent judgement that has one for it.
function verdictsInForce(row) {
  const found = new Map();
  for (const {verdicts} of judgements(row)) for (const [index,t] of verdicts) if (!found.has(index)) found.set(index,t);
  return found;
}
// What was last said about each promise for one change, whichever news reported it.
function verdictsAbout(row, change) {
  const found = new Map();
  for (const r of judgements(row)) {
    if (sameChange(r.change,change,true)) for (const [index,t] of r.verdicts) if (!found.has(index)) found.set(index,t);
  }
  return found;
}
// The same time written another way is the same time.
const sameTime = (a,b)=>a === b || PremiseCheck.order(a,b) === 0;
// Whether the date of a promise was corrected after this news, or the change it reports, was first
// judged, and what the date was. The verdict this gives goes into the texts: it also needs the
// number of promises to have stayed the same.
function correctedSince(row, key, index, change) {
  const first = row.history.findIndex(e=>e.key && (e.key === key || (e.action !== 'unrelated' && sameChange(e.change,change,true))));
  const later = first < 0 ? [] : row.history.slice(first + 1).filter(e=>e.before);
  const steady = later.length && later.every(e=>e.before.promises.length === row.promises.length);
  const lists = [...later.map(e=>e.before.promises),row.promises];
  // The promise that stands at this place now, wherever it stood when the change was first judged.
  const found = steady ? lists[0].map((p,i)=>Notebook.follow(lists,i)).find(f=>f && f.at === index) : null;
  const due = found && deadlineOf(found.now);
  return due && !sameTime(deadlineOf(found.then),due) ? {was:deadlineOf(found.then)} : null;
}
// What the record says about its promises for one news, with nothing assumed: used where no one is judging.
function statedTasks(row, key, change, unchanged) {
  const inForce = verdictsInForce(row);
  return ownTasks(row,change,unchanged,({index,effect})=>inForce.get(index)?.verdict ||
    (correctedSince(row,key,index,change) ? 'revised' : effect.stays ? 'kept' : undefined));
}
// An unsent draft that names a promise, or says about it, what the record no longer holds.
function outdatedDraft(row, c) {
  if (c.state !== 'draft' || !c.text || !c.followup) return false;
  const judged = row.history.flatMap(e=>e.tasks && (!c.reviewKey || e.key === c.reviewKey) ? e.tasks : []);
  if (!judged.length) return false;
  const event = c.reviewKey ? row.history.findLast(e=>e.key === c.reviewKey) : null;
  const tasks = statedTasks(row,c.reviewKey,event?.change,event?.unchanged);
  return Notebook.outdated(c.text,ownFor(tasks,c.to,event?.change),judged);
}

// Every open promise that belongs to a changed decision or has a verdict, with the reason it is listed.
function affectedTasks(row) {
  const known = decisionChanges(row), last = known.at(-1);
  const reviews = judgements(row).filter(r=>r.verdicts.size);
  if (!last && !reviews.length) return [];
  const changes = known.map(item=>item.change).filter(Boolean);
  const unchanged = known.findLast(item=>item.unchanged)?.unchanged || [];
  // Someone who revised a promise after the change, or made it later, has already considered the new date.
  // For the person's own promises the change is as old as its first record, also in a judgement
  // that came before the decision was replaced to match it.
  const first = last ? Math.min(last.index,...row.history.flatMap((e,i)=>e.action !== 'unrelated' && sameChange(e.change,last.change,last.reported) ? [i] : []),
    ...known.filter(item=>sameChange(item.change,last.change,item.reported && last.reported)).map(item=>item.index)) : 0;
  function unrevised(owner,task,index) {
    const from = owner === row && task.mine ? {index:first,at:row.history[first].at} : last;
    if (owner !== row && owner.created > from.at) return false;
    const later = owner === row ? row.history.slice(from.index) : owner.history.filter(e=>e.at >= from.at);
    const was = (later.find(e=>e.before)?.before || owner).promises[index];
    return !!was && ['what','due','condition'].every(k=>was[k] === task[k]);
  }
  const items = [];
  for (const owner of sameProject(row)) {
    for (const [index,task] of owner.promises.entries()) {
      const key = JSON.stringify([owner.id,index,task.what,task.to,task.due]);
      if (task.done) continue;
      // Promises of other records have no verdict here.
      const mine = owner === row ? reviews.flatMap(r=>r.verdicts.has(index) ? [{...r,entry:r.verdicts.get(index)}] : []) : [];
      const pending = ['moved','checking'].includes(mine[0]?.entry.verdict) ? {...mine[0],verdict:mine[0].entry.verdict} : null;
      if (pending) {
        const about = changes.length ? changes : [pending.change].filter(Boolean);
        const effect = about.length ? promiseEffect(task,about,unchanged) : {dates:[],reasons:[]};
        items.push({row:owner,task,index,key,dates:effect.dates,position:pending.position,kind:pending.verdict === 'moved' ? 'likely' : 'checking',
          reasons:['見直しで「' + Notebook.verdicts[pending.verdict] + '」にした約束です',
            ...(effect.reasons.length ? effect.reasons : [unknownReason(task)])]});
        continue;
      }
      if (ui.keptDates.has(key)) continue;
      // "Stands" and "changed already" answer the change they were given for. A different change asks
      // again. A conclusion reached later by hand was reached knowing what had been recorded by then.
      const closed = mine.filter(t=>t.entry.verdict === 'kept' || t.entry.verdict === 'revised');
      const left = known.filter(item=>!closed.some(t=>t.position === item.index || sameChange(item.change,t.change,item.reported) ||
        (t.entry.settled && item.at <= t.entry.settled)));
      if (!left.length) continue;
      const effect = promiseEffect(task,left.map(item=>item.change).filter(Boolean),unchanged);
      const base = {row:owner,task,index,key,dates:effect.dates};
      const open = unrevised(owner,task,index);
      if (open && effect.stays) items.push({...base,kind:'unchanged',reasons:[staysReason(effect.stays),...effect.reasons]});
      else if (effect.tied || (open && effect.reasons.length)) items.push({...base,kind:'likely',reasons:effect.reasons});
      else if (open && !effect.updated) items.push({...base,kind:'unknown',reasons:[unknownReason(task)]});
    }
  }
  return items;
}
function hasStaleDate(row,index) {
  return ui.rows.some(r=>affectedTasks(r).some(item=>item.kind === 'likely' && item.row.id === row.id && (index === undefined || item.index === index)));
}
// Closes an open item for good, and says so with a way back while nothing else has changed.
function settleItem(row, item, show) {
  try {
    if (getRow(row.id) !== row) throw new Error('記録が更新されました。もう一度確認してください。');
    const next = Notebook.settle(row,item.position,item.index);
    ui.undo = {row:next,before:row,text:'「' + short(item.task.what,40) + '」を「' + Notebook.verdicts.kept + '」にして記録しました。'};
    put(next);
    show(next);
  } catch (error) { notice(error.message); }
}
function staleNotice(row, changed = null) {
  const items = affectedTasks(row);
  const undo = ui.undo?.row === row ? ui.undo : null;
  if (!items.length && !undo) return null;
  const [likely,unchanged,others,open] = ['likely','unchanged','unknown','checking'].map(kind=>items.filter(item=>item.kind === kind));
  const known = knownChange(row)?.change || currentChange(row);
  const wrap = el('div','actions');
  // Outside the record, whatever else shows the judgement is told that it changed.
  const show = next => {
    if (ui.page === 'records') return openRecord(next.id);
    const fresh = staleNotice(next,changed);
    wrap.replaceWith(fresh || '');
    changed?.(next);
    // The button that was pressed went with the old notice. Go on from the way back, or from the list.
    (fresh?.querySelector('.settled .link') || fresh?.querySelector('button'))?.focus();
  };
  if (undo) {
    const said = hint(undo.text);
    said.setAttribute('role','status');
    wrap.append(el('div','note settled',said,button('元に戻す','link',()=>{
      if (getRow(row.id) !== row) { notice('記録が更新されたため、元に戻せません。'); return; }
      ui.undo = null;
      put(undo.before);
      show(undo.before);
    })));
  }
  function list(box,members,keep) {
    for (const item of members) {
      const {row:owner,task,index,key,dates,reasons,position} = item;
      box.append(el('div','line-item',el('strong','preserve',short(task.what,80)),
        hint([task.to && task.to + 'へ',task.due ? '期限　' + task.due : '期限未記入',dates.length ? '前の日時　' + dates.join('・') : ''].filter(Boolean).join(' ・ ')),
        ...reasons.map(reason=>el('p','reason',reason)),
        el('div','row',button('この約束を開いて直す','outline compact',()=>openEditor({row:owner,openPromise:index}),'pencil'),
          button(keep,'link',()=>{
            if (position !== undefined) return settleItem(row,item,show);
            ui.keptDates.add(key);
            refresh();
            show(row);
          }))));
    }
    wrap.append(box);
  }
  if (likely.length) list(el('div','note stale',el('strong','','期限も見直してください（' + likely.length + '件の約束）'),
    el('p','',(known ? '変わったこと　' + Notebook.changeText(known) + '。' : '決定の日時が変わりました。') + 'これに関わる約束を、理由と一緒に挙げています。期限や担当は自動では変えません。')),likely,'この日時のままでよい');
  if (unchanged.length) list(el('div','note steady',el('strong','','変わらないと書かれている約束（' + unchanged.length + '件）'),
    el('p','','新しい情報に書かれていることをそのまま示しています。')),unchanged,'確認しました');
  if (open.length) list(el('div','note related open',el('strong','','確認中の約束（' + open.length + '件）'),
    el('p','','見直しで「確認中」にした約束です。結論が出たら期限や担当を直してください。')),open,'影響なし');
  if (others.length) list(el('div','note related',el('strong','',(items.length > others.length ? 'ほかに' : '同じ案件に') + others.length + '件の約束があります。影響がないか確認してください'),
    el('p','','変わった日時との関係は、この画面では判断できません。')),others,'影響なし');
  return wrap;
}
// A decision can be compared with news. Copy the promises as they stand; the person can edit the result.
function asDecision(promises) {
  return promises.filter(p=>!p.done && p.what.trim()).map(p=>promiseSentence(p)).join('\n');
}
// One promise as a sentence. The words of a promise are the person's own and may still give the date
// it had, so where its date was corrected, the due date is written as the new one and never as a
// second date beside the first.
function promiseSentence(p, revised = false) {
  const what = p.what.trim().replace(/[。.]$/u,'');
  const due = PremiseCheck.covers(what,p.due) ? '' : p.due.trim(), condition = what.includes(p.condition.trim()) ? '' : p.condition.trim();
  const limit = revised ? '新しい期限' : '期限';
  // A name alone is not a sentence that news can be compared with. Say what is due and on what condition.
  if (/[一-龠々ァ-ヶーA-Za-z0-9]$/u.test(what) && (due || condition))
    return [due && what + 'の' + limit + 'は' + due,condition && what + 'は、' + condition].filter(Boolean).join('。') + '。';
  return what + (due ? '（' + limit + '　' + due + '）' : '') + (condition ? '（条件　' + condition + '）' : '') + '。';
}
function renderQueues() {
  const queues = Notebook.queues(ui.rows);
  $('queues').replaceChildren(...queues.map((items, index)=>{
    const head = el('div','row',icon(queueIcons[index]),el('h3','',queueNames[index]), el('span','number',String(items.length)));
    const group = el('div','queue',head);
    if (!items.length) group.append(hint('該当する記録はありません'));
    else if (index === 0) group.append(hint(reviewCounts(items)));
    for (const {row,item,pending} of items.slice(0,3)) {
      if (pending) {
        const entry = Notebook.pending(row)[0];
        const link = button(short([row.project,row.content].filter(Boolean).join('　'),46),'entry',()=>resumeReview(row,entry));
        link.append(el('br'), el('span','muted','次に確認　' + short(nextCheck(entry),45)),el('br'),
          tag('確認中','warn'),'　判断を続ける');
        group.append(link);
        continue;
      }
      const text = index === 0 ? '追跡中　' + row.content
        : index === 1 ? [item.to && item.to+'へ',item.what].filter(Boolean).join(' ・ ')
        : item.to + '　' + (row.status !== 'active' ? '【' + Notebook.status(row) + '】' : '') + Notebook.title(row);
      const link = button(short(text,46),'entry',()=>openRecord(row.id));
      if (index === 1 && item.due) link.append(el('br'),el('span','muted',
        '期限　' + short(item.due,40) + '（記録作成 ' + Notebook.today(new Date(row.created)) + '）'));
      if (index === 1 && hasStaleDate(row,row.promises.indexOf(item))) link.append(el('br'),tag('変わった日時に関わる約束です。期限を確認','warn'));
      link.title = text + (index === 1 && item.due ? ' ・ ' + item.due : '');
      group.append(link);
    }
    if (items.length > 3) group.append(button('すべて見る','link',async()=>{
      if (!await leaveReview()) return;
      ui.filter = index+1;
      go('records');
    }));
    return group;
  }));
}

async function openRecord(id) {
  if (hasReviewEdits() && !await leaveReview()) return;
  ui.filter = 0;
  go('records');
  const card = $('r-' + id);
  if (card) {
    card.open = true;
    reveal(card.firstChild,true);
  }
}

function describe(row) {
  const info = el('dl','facts');
  for (const [name,value] of [['案件',row.project],['決定',row.content],['理由',row.reason],['前提',row.assumption],
    ['根拠',row.evidence],['受け取った文章',row.source],['見直し期限',row.until]]) {
    if (value) info.append(el('dt','',name),el('dd','preserve',value));
  }
  return info;
}

function contactInfo(c, row) {
  const judged = Notebook.judgedApart(row,c);
  return el('div','line-item',el('div','row',el('strong','',c.to),c.followup ? tag('「' + Notebook.choiceName(c.followup,judged) + '」を選んだときの連絡','neutral') : null,
    tag(Notebook.states[c.state], c.state === 'unknown' ? 'warn' : ''),
    tag(c.done ? '作業完了' : '作業未完了','neutral'), c.answer === 'none' ? null : tag(Notebook.answers[c.answer],'neutral')),
    c.text ? el('p','preserve',c.text) : hint(c.omitted ? '本文なし（文案は保存時に含めませんでした）' : '本文なし'));
}

function promiseInfo(p) {
  const parts = [p.who || (p.mine ? '自分' : '担当未記録'), p.to && p.to+'へ', p.due && '期限　'+p.due, p.condition && '条件　'+p.condition];
  return el('div','line-item',el('div','row',el('strong','preserve',p.what),tag(p.done ? '完了' : '未完了',p.done ? 'neutral' : '')),
    hint(parts.filter(Boolean).join(' ・ ')));
}

// What a review found, kept with the judgement whether or not a reason was written.
function verdictList(tasks, since = ()=>'') {
  if (!tasks?.length) return null;
  // Promises with the same words are told apart by recipient and due date.
  const apart = t=>{
    const detail = tasks.some(other=>other !== t && other.what === t.what) ? [t.to && t.to + 'へ',t.due].filter(Boolean).join(' ・ ') : '';
    return detail ? '（' + short(detail,60) + '）' : '';
  };
  return el('div','recorded-verdicts',el('p','muted','約束の判断'),el('ul','',...tasks.map(t=>
    el('li','preserve',Notebook.verdicts[t.verdict] + '　' + short(t.what,80) + apart(t) +
      (t.was ? '（「' + Notebook.verdicts[t.was] + '」から変更　' + timeOf(t.settled) + '）' : '') + since(t)))));
}
// What became of a recorded verdict whose promise was edited, completed or removed since. Without
// it, a list of what was judged reads as how things stand. The promise is held against what it was
// when this judgement was recorded: a date corrected before it did not change after it. Where the
// lists since do not say which promise is the judged one, only an edit is said.
function sinceThen(row, e) {
  const held = new Set(Notebook.verdictsFor(row.promises,e?.tasks || []).values());
  // The list before each later edit, and the list now.
  const lists = [...row.history.slice(row.history.indexOf(e) + 1).flatMap(x=>x.before ? [x.before.promises] : []),row.promises];
  return t=>{
    if (held.has(t)) return '';
    const found = Notebook.follow(lists,t.index);
    // The first list holds the promise as it was judged.
    const now = found && ['what','to','due','condition'].every(k=>found.then[k] === t[k]) ? found.now : null;
    if (!now) return '（その後、約束を編集）';
    const due = deadlineOf(now), moved = !!due && !sameTime(deadlineOf(t),due);
    const said = [moved ? '期限を' + short(due,40) + 'に変更' : now.due !== t.due || now.condition !== t.condition ? '約束を編集' : '',
      now.done ? '完了' : ''].filter(Boolean);
    return '（その後、' + (said.join('・') || '約束を編集') + '）';
  };
}
// The judgement whose change a replacement made, where promises were judged with it.
function carriedOut(row, replaced) {
  const at = row.history.indexOf(replaced);
  const judged = row.history.slice(0,at).findLast(e=>e.key || e.action === 'replaced');
  if (!judged?.key || judged.action === 'unrelated' || !judged.tasks?.length) return null;
  return decisionChanges(row).some(item=>item.index === at && sameChange(item.change,judged.change)) ? judged : null;
}
function changeRecord(e, since) {
  if (!e.change) return [verdictList(e.tasks,since)].filter(Boolean);
  const quotes = [e.change.premise && '決定「' + short(e.change.premise,90) + '」',e.change.evidence && '新着「' + short(e.change.evidence,90) + '」'].filter(Boolean);
  return [el('p','changed-fact',el('strong','','変わったこと　' + Notebook.changeText(e.change))),quotes.length ? hint('根拠　' + quotes.join('　')) : null,
    e.unchanged?.length ? hint('変わらないと書かれていること　' + e.unchanged.join('、')) : null,verdictList(e.tasks,since)].filter(Boolean);
}
// The last change that still belongs to this version of the decision.
function currentChange(row) {
  const last = row.history.slice(row.history.findLastIndex(e=>e.action === 'replaced') + 1).findLast(e=>e.key && e.action !== 'unrelated');
  return last?.change || null;
}

function historyView(row) {
  const section = summary('変更前の内容と判断履歴（' + row.history.length + '件）');
  for (const e of row.history.slice().reverse()) {
    const entry = el('div','event',el('div','row',el('strong','',e.progress ? '確認中の経過' : Notebook.choiceName(e.action,e.tasks)),hint(timeOf(e.at))));
    entry.append(...changeRecord(e));
    if (e.sender) entry.append(hint('知らせてきた相手　' + e.sender));
    if (e.reason) entry.append(el('p','preserve','理由　' + e.reason));
    else if (e.key) entry.append(hint('理由は未記入です。'));
    if (e.news) entry.append(el('p','preserve','新着　' + e.news));
    else if (e.key) entry.append(hint('新着の原文は保存されていません。'));
    if (e.before) entry.append(summary('変更前を読む',describe(e.before),
      ...e.before.contacts.map(c=>contactInfo(c,row)),...e.before.promises.map(promiseInfo)));
    section.append(entry);
  }
  return section;
}

function renderCard(row) {
  const active = Notebook.active(row);
  const pending = active ? Notebook.pending(row) : [];
  const head = el('summary','',el('span','card-title',
    el('span','row',pending.length ? tag('確認中','warn') : tag(Notebook.status(row)),row.project ? el('strong','',short(row.project,50)) : null,
      el('span','muted',(row.promises.length ? '記録作成　' : '') + timeOf(row.created)), ui.awaiting.has(row.id) ? tag('保存の確認待ち','warn') : ui.dirty.has(row.id) ? tag('未保存','warn') : null,
      hasStaleDate(row) ? tag('期限の見直しあり','warn') : null,
      affectedTasks(row).some(item=>item.kind === 'checking') ? tag('確認中の約束あり','warn') : null),
    el('strong','',short(Notebook.title(row),115)),
    currentChange(row) ? el('span','changed-fact','変わったこと　' + short(Notebook.changeText(currentChange(row)),90)) : null,
    ...promiseOverview(row),
    ui.tabOnly.has(row.id) ? tag(ui.tabOnly.get(row.id),'warn') : null));
  const block = el('div','card-body',staleNotice(row),describe(row));
  const card = el('details',pending.length ? 'record' : 'sheet record',head,block);
  card.id = 'r-' + row.id;
  const actionRow = el('div','row',button('内容・連絡先を編集','outline compact',()=>openEditor({row}),'pencil'));
  if (active) actionRow.prepend(button('新着と比較','primary compact',()=>compareRecord(row),'review'));
  if (row.content) actionRow.append(button('決定を置き換える','link',()=>openEditor({row,action:'replaced'})));
  block.append(actionRow);
  for (const e of pending) {
    block.append(el('div','note',el('strong','','確認中　' + timeOf(e.at)),
      ...changeRecord(e,sinceThen(row,e)),e.news || !e.change ? el('p','preserve',e.news || '新着の原文は保存されていません。') : null,e.reason ? hint(e.reason) : null,
      button('判断を続ける','outline compact',()=>resumeReview(row,e))));
  }
  let advised = false;
  const latestEvent = row.history.findLast(e => e.key || e.action === 'replaced');
  // A replacement that made the judged change ends the review of the decision. The promises judged
  // with it may still have to be dealt with and told, so what the record says of them stays in reach.
  const carried = latestEvent?.action === 'replaced' ? carriedOut(row,latestEvent) : null;
  const recent = carried || latestEvent;
  if (recent?.key && recent.action !== 'unrelated' && (active || row.status === 'postponed')) {
    if (recent.action !== 'checking' || carried) {
      if (!carried) block.append(el('div','row',tag(Notebook.choiceName(recent.action,recent.tasks)), recent.reason ? hint(recent.reason) : null));
      const decided = verdictList(recent.tasks,sinceThen(row,recent));
      if (decided) block.append(decided);
    }
    if (row.contacts.length) {
      const change = recent.change || (recent.news ? matchRecord(row,recent.news).change : null);
      // Only what was decided, what was corrected since, or what the news says stays, is said here.
      const sender = chosenSender(row,recent.sender);
      // The replacement moved the decision: whatever was chosen before it, that is what is told now.
      const advice = contactAdvice(row,carried ? 'postponed' : recent.action,null,recent.key,null,
        {change,unchanged:recent.unchanged,reason:recent.reason,news:recent.news,
          sender:sender === undefined ? undefined : ()=>sender,apart:!carried,
          tasks:()=>statedTasks(row,recent.key,change,recent.unchanged)});
      advised = true;
      const checking = recent.action === 'checking' && !carried;
      // Keep one editable version of an open review. A second, copy-only editor
      // would lose a user's changes when they choose to resume the judgement.
      if (checking) for (const area of advice.querySelectorAll('textarea')) area.readOnly = true;
      block.append(summary('相手ごとの対応案を見る',hint(checking
        ? '「判断を続ける」から文案を編集し、経過と一緒に記録できます。'
        : 'ここでの編集はコピー用で、画面を移動すると消えます。記録は「内容・連絡先を編集」から変更できます。'),advice));
    }
  }
  if (row.contacts.length) block.append(el('h3','','連絡と回答'));
  row.contacts.forEach((c,i)=>{
    const area = contactInfo(c,row);
    if (outdatedDraft(row,c)) area.append(el('p','reason','この下書きのあとに、約束や判断が変わりました。' +
      (advised ? '「相手ごとの対応案を見る」で今の文案を確認してください。' : '送る前に内容を確認してください。')));
    const actions = el('div','row');
    function change(patch) {
      const contacts = row.contacts.map((contact,n)=>i===n ? {...c,...patch} : contact);
      if (!putChange(row,{...row,contacts})) return;
      openRecord(row.id);
    }
    actions.append(button(c.done ? '連絡作業を未完了に戻す' : '連絡作業を完了にする','link',()=>change({done:!c.done})));
    if (c.state === 'sent') {
      if (c.answer === 'waiting') actions.append(button('回答を受領','link',()=>change({answer:'answered'})));
      else actions.append(button(c.answer === 'answered' ? '回答待ちに戻す' : '回答を待つ','link',()=>change({answer:'waiting'})));
    } else if (c.state === 'unknown') actions.append(hint('送信履歴を確認し、「内容・連絡先を編集」で更新してください。'));
    const unwritten = !c.text && !c.done && c.state === 'draft';
    const alone = c.state === 'sent' && !row.contacts.some(other=>other.state === 'draft' && other.to === c.to);
    const note = unwritten || alone ? changeNote(row,c) : '';
    if (note) actions.append(button('変更の連絡文を作る','outline compact',()=>openEditor(unwritten
      ? {row,compose:{index:i,text:note}} : {row,contact:{to:c.to,text:note}}),'pencil'));
    area.append(actions);
    // That text says what changed. What becomes of the promises is in the texts made from the judgement.
    if (note && advised && recent.tasks?.length) area.append(hint('約束の扱いを書いた文案は、上の「相手ごとの対応案を見る」にあります。'));
    block.append(area);
  });
  if (row.promises.length) block.append(el('h3','','約束'));
  row.promises.forEach((p,i)=>{
    const area = promiseInfo(p);
    area.append(button(p.done ? '未完了に戻す' : '約束を完了にする','link',()=>{
      const promises = row.promises.map((item,n)=>i===n ? {...p,done:!p.done} : item);
      if (!putChange(row,{...row,promises})) return;
      openRecord(row.id);
    }));
    block.append(area);
  });
  if (row.history.length) block.append(historyView(row));
  const meta = el('div','row housekeeping');
  if (row.content && row.status === 'active') {
    for (const [action,label] of [['ended','期限を終了'],['cancelled','決定を取り消す']]) {
      meta.append(button(label,'quiet',()=>openEditor({row,action})));
    }
  }
  if (meta.childElementCount) block.append(hint('「期限を終了」は、この決定を新しい情報と見比べるのをやめる操作です。記録と約束は残ります。'));
  meta.append(button('記録を削除','remove link',async ()=>{
    if (!await ask('この記録を削除しますか？','このタブの判断履歴・連絡・約束も削除します。書き出し済みのファイルは残ります。','削除する',true)) return;
    ui.rows = ui.rows.filter(r=>r.id !== row.id);
    ui.dirty.delete(row.id);
    ui.tabOnly.delete(row.id);
    resetComparison();
    refresh();
    notice('このタブから記録を削除しました。');
  }));
  block.append(meta);
  if (pending.length) {
    const group = el('article','sheet pending-record',card);
    for (const entry of pending) {
      group.append(el('div','row spread resume-row',hint('次に確認　' + short(nextCheck(entry),90)),
        button('判断を続ける','primary compact',()=>resumeReview(row,entry),'review')));
    }
    return group;
  }
  return card;
}

function putChange(row, content) {
  try { put(Notebook.edit(row,content)); resetComparison(); return true; }
  catch (error) { notice(error.message); return false; }
}

function renderRecords() {
  const queues = Notebook.queues(ui.rows);
  const checking = new Set(queues[0].filter(item=>item.pending).map(item=>item.row));
  const ordered = [...checking,...ui.rows.filter(row=>!checking.has(row))];
  const groups = [ordered,...queues.map(items=>Array.from(new Set(items.map(v=>v.row))))];
  // One record can hold several promises. Count them as the reply check and the overview do.
  const counts = [ordered.length,...queues.map(items=>items.length)];
  $('record-filter').replaceChildren(...['すべて',...queueNames].map((name,i)=>{
    const b = button(name + ' ' + counts[i], 'outline compact',()=>{
      ui.filter = i;
      renderRecords();
      $('record-filter').children[i].focus();
    });
    b.setAttribute('aria-pressed',String(ui.filter === i));
    return b;
  }));
  const rows = groups[ui.filter];
  const list = $('record-list');
  list.replaceChildren(...rows.map(renderCard));
  if (queues[0].length && ui.filter < 2) list.prepend(el('div','section-bar',el('strong','',reviewCounts(queues[0]))));
  if (!rows.length) list.append(el('div','sheet empty',el('h3','',ui.rows.length ? '該当する記録はありません' : 'まだ記録はありません'),
    hint('決定や約束を追加するか、前回保存したファイル（JSON）を読み込めます。'),button('JSONを読み込む','outline',openFiles,'folder')));
}

const narrow = () => window.matchMedia('(max-width: 760px)').matches;
// On a narrow screen, two open forms already fill several screens. Keep one open
// and say in one line what the others hold and lack.
function foldOthers(container, keep) {
  for (const group of container.children) group.fold(narrow() && container.childElementCount > 1 && group !== keep);
}
function subform(title, container, fields, values, line) {
  const body = el('div','subform-fields',...fields);
  const text = el('span','');
  const open = button('開いて編集','outline compact',()=>{ foldOthers(container,group); group.querySelector('textarea,input').focus(); });
  const folded = el('div','row spread folded',text,open);
  const group = el('fieldset','subform',el('legend','',title),folded,body);
  group.fold = value=>{
    folded.hidden = !value;
    body.hidden = value;
    text.textContent = line();
    open.setAttribute('aria-label','開いて編集　' + text.textContent);
  };
  group.fold(false);
  body.append(button('この欄を外す','quiet remove',()=>{ group.remove(); container.dispatchEvent(new Event('input',{bubbles:true})); }));
  group.readValues = values;
  container.append(group);
  return group;
}

function addContact(container, initial = {}) {
  const to = input(initial.to,'例　営業');
  to.required = true;
  const state = pick(Notebook.states, initial.state || 'draft');
  const body = input(initial.text,'連絡文は省略できます',2);
  const done = box('連絡作業は完了',initial.done);
  const answer = pick(Notebook.answers,initial.answer || 'none');
  const warning = el('div','muted');
  warning.setAttribute('role','status');
  let sameContact = true;
  function revise() {
    sameContact = to.value.trim() === initial.to;
    if (state.value === 'draft' && !done.control.checked) return;
    state.value = 'draft';
    done.control.checked = false;
    reflect();
    warning.textContent = '宛先または文面が変わったため、未完了の下書きに戻しました。送信と回答は改めて確認してください。';
  }
  to.oninput = body.oninput = revise;
  function reflect() {
    answer.disabled = state.value !== 'sent';
    if (answer.disabled) answer.value = 'none';
  }
  state.onchange = ()=>{ warning.textContent = ''; reflect(); };
  reflect();
  return subform('連絡先',container,[
    field('相手（必須）',to),field('連絡文',body),warning,
    el('div','pair',field('送信状況',state),field('相手の回答',answer)),done.label
  ],()=>({to:to.value.trim(),state:state.value,text:body.value,omitted:(!body.value && initial.omitted) || undefined,done:done.control.checked,answer:answer.value,
    thread:sameContact && !(initial.state === 'sent' && state.value === 'draft') ? initial.thread : undefined,
    reviewKey:sameContact && !(initial.state === 'sent' && state.value === 'draft') ? initial.reviewKey : undefined,
    followup:sameContact ? initial.followup : undefined}),
  ()=>[to.value.trim() || '相手未記入',Notebook.states[state.value],body.value.trim() ? short(body.value,30) : '本文なし'].join(' ・ '));
}

// Words of the text that may belong in an empty field. The person picks them; nothing is filled in by itself.
// "body" is the whole reply: another sentence about the same task may hold its condition.
function fieldOffers(what, fields, {sentence = '', body = ''} = {}) {
  const node = el('div','row offers');
  const names = {due:'期限',to:'宛先',condition:'条件'};
  function context() {
    const task = what.value.trim().replace(/。$/u,'');
    const clause = sentence.split(/[、，,]/u).find(part=>task && part.includes(task)) || '';
    return [what.value,clause,...PremiseCheck.related(what.value,body)].join('。');
  }
  const find = {
    due:text=>PremiseCheck.stated(text).filter(date=>/\d|曜|日/u.test(date)),
    to:PremiseCheck.recipients,
    condition:PremiseCheck.conditions
  };
  function refresh() {
    const text = context();
    node.replaceChildren(...Object.entries(fields).flatMap(([key,control])=>control.value.trim() ? []
      : [...new Set(find[key](text))].slice(0,2).map(found=>button('文にある「' + found + '」を' + names[key] + 'に入れる','link',()=>{
        control.value = found;
        control.dispatchEvent(new Event('input',{bubbles:true}));
        control.focus();
      }))));
    node.hidden = !node.childElementCount;
  }
  for (const control of [what,...Object.values(fields)]) control.addEventListener('input',refresh);
  refresh();
  // A condition that only another sentence states is easy to leave behind.
  return {node,condition:()=>fields.condition.value.trim() ? '' : PremiseCheck.conditions(context()).find(found=>!what.value.includes(found)) || ''};
}

function addPromise(container, initial = {}, origin = {}) {
  const who = input(initial.who,'例　佐藤さん'), to = input(initial.to,'例　営業');
  const what = input(initial.what,'例　公開可否を連絡する',2);
  what.required = true;
  const due = input(initial.due,'例　4月8日 15時。未定なら空欄');
  const condition = input(initial.condition,'例　復旧を確認後');
  const done = box('この約束は完了',initial.done);
  const mine = box('自分が返す約束に表示',initial.mine ?? true);
  const offers = fieldOffers(what,{due,to,condition},origin);
  const group = subform('約束',container,[
    field('何をするか（必須）',what),el('div','pair',field('誰が',who),field('誰に',to)),
    el('div','pair',dueField('いつまでに',due),field('条件',condition)),offers.node,el('div','row',mine.label,done.label)
  ],()=>({who:who.value,to:to.value,what:what.value,due:due.value,condition:condition.value,done:done.control.checked,mine:mine.control.checked}),
  ()=>[short(what.value,40) || '内容未記入',to.value.trim() ? short(to.value,20) + 'へ' : '宛先未記入',
    due.value.trim() ? '期限　' + short(due.value,20) : '期限未記入',
    condition.value.trim() ? '条件　' + short(condition.value,24) : offers.condition() ? '条件未記入' : ''].filter(Boolean).join(' ・ '));
  group.openCondition = offers.condition;
  return group;
}

// Optional fields are explicit. Starting an editor never saves the text or changes delivery status.
function openEditor({row, seed = {}, reply = '', source = '', taken = [], contact, compose, openPromise, action = 'edited', onSave, keepReview = false} = {}) {
  const modal = $('editor'), r = row || seed;
  const closing = ['cancelled','ended'].includes(action), replacing = action === 'replaced';
  const inactive = row && !replacing && (row.status !== 'active' || (row.until && row.until < Notebook.today()));
  const title = !row ? '決定・連絡・約束を記録' : action === 'edited' ? '記録を編集' : Notebook.labels[action];
  const form = el('form','editor-form');
  form.autocomplete = 'off';
  let modified = false;
  const problem = el('div','');
  problem.id = 'edit-problem';
  problem.setAttribute('role','alert');
  const project = input(r.project,'例　春の新機能');
  const content = input(r.content,'例　木曜に終日テストできれば金曜午前に公開する',2);
  const reason = input(replacing ? '' : r.reason,'この判断にした理由');
  const assumption = input(r.assumption,'例　QA環境が水曜中に復旧する',2);
  const evidence = input(replacing ? '' : r.evidence,'会議名、発言者、確認日など');
  const change = input('','変更の背景や判断の理由',2);
  const track = box('この決定を見直しの対象にする',!!r.tracked);
  const until = input(replacing ? '' : r.until);
  until.type = 'date';
  until.max = '9999-12-31';
  const trackingHint = hint('');
  function trackingOptions() {
    track.control.disabled = !!inactive;
    until.disabled = !!inactive || !track.control.checked;
    trackingHint.textContent = inactive ? '追跡を終了した決定です。再開するには「決定を置き換える」を選んでください。'
      : track.control.checked ? '期限が空欄なら手動で終了するまで追跡します。連絡作業が終わっても、決定は有効です。'
        : '見直す決定に追加するにはチェックしてください。期限は任意です。';
  }
  track.control.onchange = ()=>{ trackingOptions(); review(); };
  trackingOptions();
  const keep = box(replacing ? '受け取った文章を、置き換えた後の記録にも残す' : r.source ? '受け取った文章を残す（外すと同じ原文を履歴からも除きます）' : '受け取った文章を根拠として残す',!!r.source && !replacing);
  const original = r.source || source;
  const contacts = el('div','subforms'), promises = el('div','subforms');
  const inner = el('div','modal-body');
  function addLine(type, initial, origin, focus = true) {
    const group = type === 'contact' ? addContact(contacts,initial) : addPromise(promises,initial,origin);
    modified = true;
    foldOthers(group.parentElement,group);
    if (focus) group.querySelector('textarea,input').focus();
    review();
    return group;
  }
  // A record with promises only cannot be compared tomorrow, which is too late to find out.
  function trackContent() {
    track.control.checked = true;
    trackingOptions();
    modified = true;
    review();
  }
  const copyPromises = el('div','actions',el('strong','','翌日、新しい情報と見比べるには'),
    hint('「決定したこと」を入力し、見直しの対象にしておく必要があります。約束だけの記録は比べられません。文に日時があれば、写した後に前提へ入れるか選べます。'),
    button('約束を「決定したこと」に写して見直しの対象にする','outline compact',()=>{
      content.value = asDecision(Array.from(promises.children,g=>g.readValues()));
      trackContent();
      if (factList.hidden) content.focus();
      else {
        factList.focus({preventScroll:true});
        factList.scrollIntoView({block:'center'});
      }
    }));
  const trackNote = el('div','actions',el('strong','','この決定は、まだ見直しの対象になっていません'),
    hint('このまま記録すると、翌日の新しい情報と比べる候補に出ません。'),button('見直しの対象にする','outline compact',trackContent));
  const following = el('div','note follow-up',copyPromises,trackNote);
  // Dates in the texts that neither the decision nor its promises carry. News about them would find nothing to compare.
  const factList = el('div','note facts-offer');
  factList.tabIndex = -1;
  const texts = [[original,'受け取った文章'],[reply,'返信案']].filter(([text])=>text);
  function openFacts() {
    if (closing || inactive || !content.value.trim()) return [];
    const tasks = Array.from(promises.children,g=>g.readValues());
    return PremiseCheck.facts(texts.map(([text])=>text),[content.value,assumption.value,...tasks.map(p=>p.what),...taken.map(t=>t.sentence)].join('\n')).slice(0,4);
  }
  function offerFacts() {
    const found = openFacts();
    factList.hidden = !found.length;
    factList.replaceChildren(el('strong','','前提に入れる日時を選んでください（候補 ' + found.length + '件）'),
      hint('文に書かれている日時で、決定・前提にまだないものです。入れておくと、翌日その日時が変わったときに見直しの候補に出ます。選ばないものは記録しません。'),
      ...found.map(fact=>{
        const add = button('前提に入れる','outline compact',()=>{
          assumption.value = [assumption.value.trimEnd(),fact + '。'].filter(Boolean).join('\n');
          modified = true;
          review();
          assumption.focus({preventScroll:true});
        },'add');
        add.setAttribute('aria-label','前提に入れる　' + short(fact,60));
        return el('div','row spread fact',el('div','',el('span','preserve',fact + '。'),
          hint(texts.find(([text])=>text.includes(fact))?.[1] || '')),add);
      }));
    return found.length;
  }
  const gaps = el('p','gaps');
  gaps.setAttribute('role','status');
  function review() {
    const tasks = Array.from(promises.children,g=>g.readValues());
    copyPromises.hidden = !!content.value.trim() || !asDecision(tasks);
    trackNote.hidden = !content.value.trim() || track.control.checked;
    following.hidden = inactive || (copyPromises.hidden && trackNote.hidden);
    const waiting = offerFacts();
    const open = tasks.filter(p=>!p.done);
    const to = open.filter(p=>!p.to.trim()).length, due = open.filter(p=>!p.due.trim()).length;
    const condition = Array.from(promises.children).filter(g=>!g.readValues().done && g.openCondition()).length;
    const text = [to || due || condition ? '約束の空欄　' + [to && '宛先未記入 ' + to + '件',due && '期限未記入 ' + due + '件',
      condition && '文にある条件が未記入 ' + condition + '件'].filter(Boolean).join(' ・ ') + '（このままでも記録できます）' : '',
      waiting ? '前提に入れる日時の候補　' + waiting + '件' : ''].filter(Boolean).join('　');
    if (gaps.textContent !== text) gaps.textContent = text;
  }
  // The reply check already told the tasks apart. Offer each one; add only what the person picks.
  function takenList() {
    const list = el('div','actions',el('strong','','返信案で引き受ける約束（' + taken.length + '件）'),
      hint('自分の側で引き受けるものだけ選んでください。選ばない約束は記録しません。追加した約束は、下の「約束」の欄で宛先・期限・条件を入れられます。'));
    for (const {what,sentence,who} of taken) {
      let group;
      const add = button('約束に追加','outline compact',()=>{ group = addLine('promise',{what,who,mine:true},{sentence,body:reply},false); reflect(); },'add');
      const reflect = ()=>{
        const added = !!group?.isConnected;
        add.disabled = added;
        add.replaceChildren(icon(added ? 'check' : 'add'),added ? '追加済み' : '約束に追加');
      };
      add.setAttribute('aria-label','約束に追加　' + short(what,60));
      promises.addEventListener('input',reflect);
      list.append(el('div','row spread taken',el('div','',el('span','preserve',what),who ? hint('返信案に書かれた担当　' + who) : null,
        what.replace(/。$/u,'') === sentence ? null : hint('返信案　' + short(sentence,90))),add));
    }
    return list;
  }
  if (closing) {
    inner.append(el('p','preserve',row.content),hint('この決定の見直しを止めます。連絡の記録、約束、以前の判断は残ります。'),field('理由',change));
  } else {
    inner.append(hint('必要な欄だけ入力してください。次回使うには「保存・読込」から再開用のファイル（JSON）を保存します。'));
    if (reply) inner.append(el('div','note',el('strong','','今の返信案を使う'),el('p','preserve',short(reply,120)),
      el('div','row',
        taken.length ? null : button('約束に使う','outline compact',()=>addLine('promise',{what:reply,mine:true},{body:reply})),
        button('連絡文に使う','outline compact',()=>addLine('contact',{text:reply})),
        button('決定に使う','outline compact',async ()=>{
          if (content.value && !await ask('決定の欄を置き換えますか？', '編集中の決定を返信案に置き換えます。','置き換える',true)) return;
          content.value = reply;
          modified = true;
          content.focus();
        })),taken.length ? takenList() : null));
    inner.append(field('案件名',project), field(replacing ? '新しい決定' : '決定したこと',content),
      field('前提・条件',assumption),factList,el('div','pair',field('決定の理由',reason),field('根拠のメモ',evidence)));
    if (original && replacing) inner.append(el('div','note',el('p','','決定を置き換えると、受け取った文章は今の内容から外れ、変更前の履歴に残ります。今の内容にも残すには、次を選んでください。'),keep.label));
    else if (original) inner.append(keep.label,hint('ここで残しても、ファイルに原文を入れるかは保存のたびに改めて選びます。'),summary('受け取った文章を確認',el('p','preserve',original)));
    inner.append(el('div','note',track.label,field('見直し期限（当日を含む）',until),trackingHint));
    for (const [i,c] of (r.contacts || []).entries()) addContact(contacts,i === compose?.index ? {...c,text:compose.text} : c);
    for (const p of r.promises || []) addPromise(promises,p,{body:reply});
    foldOthers(contacts,contacts.children[compose?.index]);
    foldOthers(promises,promises.children[openPromise]);
    inner.append(el('h3','','相手ごとの連絡'),hint('「送信確認済み」は実際の送信を確かめた場合だけ選びます。'),
      contacts,button('連絡先を追加','outline compact',()=>addLine('contact',{}),'add'),
      el('h3','','約束'),promises,following,button('約束を追加','outline compact',()=>addLine('promise',{},{body:reply}),'add'));
    if (row) inner.append(field('変更理由',change),hint(inactive ? '以前の記録は履歴に残ります。この編集で追跡は再開しません。'
      : '以前の記録は履歴に残ります。決定や前提を書き換えると、置き換え後の決定として新たに照合します。'));
  }
  const close = async () => {
    if (!modified || await ask('編集をやめますか？','この画面の変更は記録されません。','編集をやめる',true)) modal.close();
  };
  const submit = el('button',closing ? 'danger' : 'primary',closing ? title : row ? '変更を記録' : 'このタブに記録');
  submit.type = 'submit';
  const footer = el('div','modal-bottom',problem,closing ? null : gaps,el('div','row end',button('キャンセル','quiet',close),submit));
  form.append(modalHeader(title,'edit-title',close),inner,footer);
  form.oninput = () => {modified = true; problem.replaceChildren(); review();};
  // The browser cannot point at a required field inside a folded form.
  form.addEventListener('invalid',event=>event.target.closest('.subform')?.fold(false),true);
  review();
  form.onsubmit = async e=>{
    e.preventDefault();
    try {
      const inputRow = closing ? row : {project:project.value,content:content.value,reason:reason.value,assumption:assumption.value,
        evidence:evidence.value,source:keep.control.checked ? original : '',until:track.control.checked || inactive ? until.value : '',tracked:track.control.checked,
        contacts:Array.from(contacts.children,g=>g.readValues()),promises:Array.from(promises.children,g=>g.readValues())};
      if (!closing && (track.control.checked || replacing || r.content) && !content.value.trim())
        throw new Error('決定したことを入力してください。');
      if (!closing && !content.value.trim() && (reason.value || assumption.value || inputRow.until))
        throw new Error('理由・前提・期限に対応する決定を入力してください。');
      if (!closing && (inputRow.contacts.some(c=>!c.to) || inputRow.promises.some(p=>!p.what.trim())))
        throw new Error('追加した連絡先と約束の必須欄をご確認ください。');
      const changed = row?.content && !closing && !inactive && (row.content !== content.value.trim() || row.assumption !== assumption.value.trim());
      const saved = row ? Notebook.edit(row,inputRow,changed ? 'replaced' : action,change.value,
        !closing && !replacing && !keep.control.checked) : Notebook.create(inputRow);
      Notebook.ensureFits(saved);
      if (!keepReview && !await allowReviewReset()) return;
      modal.close();
      if (!keepReview) resetComparison();
      put(saved);
      // A postponed decision leaves the comparison list. Once replaced, it is the one to compare next.
      if (replacing && Notebook.active(saved) && !past.value.trim()) updateTargets(saved.id);
      if (onSave) onSave(saved);
      else openRecord(saved.id);
      notice('このタブに記録しました。閉じる前にファイル（JSON）に保存できます。');
    } catch (error) { message('edit-problem',error.message); }
  };
  modal.oncancel = e => { e.preventDefault(); close(); };
  modal.onclose = () => modal.replaceChildren();
  modal.replaceChildren(form);
  modal.showModal();
  // The dialog keeps the scroll position of the last record it showed.
  modal.scrollTop = 0;
  (closing ? change : content).focus({preventScroll:true});
  if (contact) addLine('contact',contact);
  if (compose) {
    modified = true;
    contacts.children[compose.index].querySelector('textarea').focus();
  }
  const task = promises.children[openPromise];
  if (task) {
    task.querySelector('.due-field input').focus({preventScroll:true});
    task.scrollIntoView({block:'center'});
  }
}
$('create-record').onclick = ()=>openEditor();
