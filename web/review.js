const past = $('past'), news = $('news'), target = $('target');
let comparisonId = 0;
let reviewInputs = null;
function hasReviewEdits() {
  return !!$('comparison').querySelector('[data-edited]');
}
async function allowReviewReset() {
  if (!hasReviewEdits()) return true;
  const lost = [...$('comparison').querySelectorAll('[data-edited]')].flatMap(card=>card.unrecorded());
  return ask('決定の見直しに、記録していない入力があります',
    '進むと、次の入力が消えます。\n' + lost.map(item=>'・' + item).join('\n') +
    '\n\n残すにはキャンセルして、「決定の見直し」の画面で判断を記録してください。','入力を破棄して進む',true);
}
async function leaveReview() {
  if (!hasReviewEdits()) return true;
  if (!await allowReviewReset()) return false;
  resetComparison();
  return true;
}
function resetComparison() {
  comparisonId++;
  reviewInputs = null;
  resetOutput('comparison');
  $('review-message').replaceChildren();
}

function rememberInputs() {
  reviewInputs = {target:target.value,past:past.value,news:news.value,sample:ui.sample};
}

// Editing the evidence invalidates a comparison immediately. Keep work on the old
// evidence recoverable, without interrupting text composition with a dialog.
function changeInputs() {
  const sampleChanged = ui.sample && past.value !== ui.sample.content;
  if (sampleChanged) ui.sample = null;
  if (hasReviewEdits() && reviewInputs) {
    const changed = reviewInputs.target !== target.value || reviewInputs.news !== news.value || reviewInputs.past !== past.value;
    $('comparison').hidden = changed;
    const message = $('review-message');
    message.replaceChildren();
    if (changed) {
      message.append(el('div','note',el('p','','入力が変わりました。前の比較には、まだ記録していない編集があります。'),
        button('入力を戻して編集を続ける','outline compact',()=>{
          past.value = reviewInputs.past;
          news.value = reviewInputs.news;
          target.value = reviewInputs.target;
          changeInputs();
          reveal($('comparison'),true);
        })));
    } else ui.sample = reviewInputs.sample;
  } else {
    resetComparison();
    if (sampleChanged) message('review-message','決定が編集されたため、架空の連絡先を外しました。');
  }
  showTarget();
}

function updateTargets(preferred = target.value) {
  const eligible = ui.rows.filter(r=>Notebook.active(r));
  target.replaceChildren(new Option('過去の決定を貼り付ける','manual'));
  if (eligible.length) {
    target.add(new Option('追跡中のすべて（' + eligible.length + '件）','all'));
    for (const r of eligible) target.add(new Option(short([r.project,r.content].filter(Boolean).join(' ・ ')),r.id));
  }
  if (preferred === 'manual' || (preferred === 'all' && eligible.length) || eligible.some(r=>r.id === preferred))
    target.value = preferred;
  else if (eligible.length) target.value = 'all';
  showTarget();
  showUntracked();
}

// Without this, a record made yesterday just seems to be missing from the list.
function showUntracked() {
  const panel = $('untracked');
  const decisions = ui.rows.filter(r=>r.content && r.status === 'active' && !r.tracked);
  const tasks = ui.rows.filter(r=>!r.content && r.promises.some(p=>!p.done));
  panel.hidden = !decisions.length && !tasks.length;
  panel.replaceChildren();
  if (decisions.length) panel.append(el('strong','','見直しの対象にしていない決定が' + decisions.length + '件あります'),
    el('p','','「この決定を見直しの対象にする」を選んでいない記録は、比較の候補に出ません。新しい情報と比べたい決定を選んでください。'));
  for (const row of decisions.slice(0,3)) {
    const add = button('見直しの対象にする','outline compact',async()=>{
      if (!await allowReviewReset()) return;
      if (!putChange(row,{...row,tracked:true})) return;
      updateTargets(row.id);
      message('review-message','「' + short(row.content,40) + '」を見直しの対象にしました。');
      news.focus();
    });
    add.setAttribute('aria-label','見直しの対象にする　' + short(row.content,40));
    panel.append(el('div','row spread',el('span','',short([row.project,row.content].filter(Boolean).join(' ・ '),70)),add));
  }
  if (tasks.length) {
    panel.append(el('strong','','約束だけの記録が' + tasks.length + '件あります'),
      el('p','','約束の文を「決定したこと」に写すと、新しい情報と比べられます。約束の記録はそのまま残ります。'));
  }
  for (const row of tasks.slice(0,3)) {
    const content = asDecision(row.promises);
    const add = button('約束を写して見直しの対象にする','outline compact',async()=>{
      if (!await allowReviewReset()) return;
      if (!putChange(row,{...row,content,tracked:true})) return;
      updateTargets(row.id);
      message('review-message','約束の文を「決定したこと」に写し、見直しの対象にしました。文は「記録一覧」で直せます。');
      news.focus();
    });
    add.setAttribute('aria-label','約束を写して見直しの対象にする　' + short(content,40));
    panel.append(el('div','row spread',el('span','',short([row.project,content].filter(Boolean).join(' ・ '),110)),add));
  }
  if (tasks.length > 3 || decisions.length > 3) panel.append(button('記録一覧を開く','link',async()=>{ if (await leaveReview()) go('records'); },'arrow'));
}

// People named in the promises are likely to need the news, but are not contacts yet.
function promisedTo(row) {
  const known = new Set(row.contacts.map(c=>c.to));
  return [...new Set(row.promises.map(p=>p.to).filter(to=>to && !known.has(to)))];
}

function showTarget() {
  const manual = target.value === 'manual', all = target.value === 'all';
  $('manual-field').hidden = !manual;
  $('sample-contacts').hidden = !manual || !ui.sample;
  if (!ui.sample) $('sample-contacts').replaceChildren();
  else if (!$('sample-contacts').childElementCount) {
    $('sample-contacts').append(summary('架空の連絡履歴　営業は送信済み・サポートは下書き', ...ui.sample.contacts.map(contactInfo)));
  }
  $('selected-record').hidden = manual;
  $('add-past').hidden = !manual;
  const row = getRow(target.value);
  const left = $('selected-record');
  left.replaceChildren();
  if (all) {
    const eligible = ui.rows.filter(r=>Notebook.active(r));
    left.append(el('strong','','追跡中の決定 ' + eligible.length + '件'),
      ...eligible.slice(0,3).map(r=>hint(short(Notebook.title(r),64))));
    if (eligible.length > 3) left.append(hint('ほか' + (eligible.length-3) + '件'));
  } else if (row) {
    left.append(el('strong','preserve',short(row.content,200)));
    if (row.assumption) left.append(hint('前提　' + short(row.assumption,160)));
    const recipients = new Set(row.contacts.map(c=>c.to));
    left.append(hint('宛先 ' + recipients.size + '件 ・ 連絡と下書き ' + row.contacts.length + '件' +
      (row.until ? ' ・ ' + row.until + 'まで' : '')));
    const others = promisedTo(row);
    if (others.length) left.append(hint('約束の相手（連絡先は未登録）　' + short(others.join('、'),70)));
  }
}

async function compareRecord(row) {
  if (!await allowReviewReset()) return;
  resetComparison();
  updateTargets(row.id);
  go('review');
  news.focus();
}

// The original and the news may name others who are affected. Whether they are is the person's call.
function alsoNamed(row, text) {
  const originals = [row.source,...row.history.map(e=>e.before?.source || '')].filter(Boolean);
  // Whoever keeps the promises here is not someone to inform, named in the promise or in the message that gave out the work.
  const own = row.promises.filter(p=>p.mine);
  const self = [...own.map(p=>p.who),...Notebook.owners(originals.join('\n')).filter(({task})=>own.some(p=>PremiseCheck.concerns(task,p.what))).map(({name})=>name)];
  const known = [...[...row.contacts,...row.promises].map(item=>item.to),...self].filter(Boolean);
  return {originals:!!originals.length, names:Notebook.parties([...originals,row.content,row.assumption,text].join('\n'))
    .filter(name=>!known.some(other=>Notebook.sameParty(name,other))).slice(0,6)};
}

// A stated premise comes first. A change of what was decided still counts when the premise is about something else.
function matchRecord(row, text) {
  const stated = PremiseCheck.compare(row,text);
  if (stated.matched || !row.assumption || !row.content) return stated;
  const decided = PremiseCheck.compare({...row,assumption:''},text);
  return decided.matched ? decided : stated;
}

function changeLine(change) {
  const [before,after] = Notebook.changeText(change).slice(change.subject.length + 1).split(' → ');
  return el('div','what moved',el('span','job',change.subject),
    el('div','delta',el('span','',before),el('span','arrow','→'),el('b','',after)));
}

// Before any judgement: which promises the change touches, which the news leaves alone, and which are unclear.
function effectsPanel(row, change, unchanged, control) {
  if (!change && !row.promises.some(task=>task.mine && !task.done)) return null;
  const kinds = [['likely','変わった日時に関わる約束'],['stands','変わらないと書かれている約束'],['unknown','関係が分からない約束']];
  const groups = new Map(kinds.map(([kind])=>[kind,[]])), listed = [];
  let open = false;
  // Without a change there is nothing to relate the other records of the project to.
  for (const owner of change ? sameProject(row) : [row]) for (const [index,task] of owner.promises.entries()) {
    if (task.done) continue;
    const {reasons,stays} = change ? promiseEffect(task,[change],unchanged) : {reasons:[]};
    listed.push(task.what);
    const why = [stays && staysReason(stays),...reasons].filter(Boolean);
    // Only this record's own promises are decided here. Recipient and due date tell equal texts apart.
    const own = owner.id === row.id && task.mine;
    if (own && !stays) open = true;
    const detail = own ? [task.to && task.to + 'へ',task.due && '期限　' + task.due].filter(Boolean).join(' ・ ') : '';
    const waits = own && task.condition ? '条件　' + task.condition : '';
    groups.get(stays ? 'stands' : reasons.length ? 'likely' : 'unknown').push(el('li','',el('span','preserve',short(task.what,80)),
      detail || waits ? el('span','reason muted',short([detail,waits].filter(Boolean).join(' ・ '),160)) : null,
      el('span','reason',(why.length ? why : [unknownReason(task)]).join('　')),
      own ? control({index,name:short(task.what,60) + (detail ? '　' + short(detail,60) : '')}) : null));
  }
  const filled = kinds.filter(([kind])=>groups.get(kind).length);
  if (!filled.length) return null;
  // The person may know which promise such a sentence means. It is shown, and nothing is decided from it.
  const untied = unchanged.filter(name=>!listed.some(what=>PremiseCheck.concerns(name,what)));
  return el('div','note effects',el('strong','','記録した約束との関係'),...filled.flatMap(([kind,label])=>
    [el('p','effect-kind ' + kind,label + '（' + groups.get(kind).length + '件）'),el('ul','',...groups.get(kind))]),
    untied.length && open ? hint('新しい情報には「' + untied.map(name=>short(name,40)).join('」「') +
      '」は変わらないとも書かれています。どの約束のことかは読み取れませんでした。当てはまる約束があれば「そのまま」を選んでください。') : null);
}

function contactAdvice(row, action, edits = null, key, addContact = null, {change = null, unchanged = [], reason = '', news:text = '', tasks = ()=>[], sender, apart = true} = {}) {
  const group = el('div','advice');
  if (action === 'unrelated') {
    group.append(hint('別件として扱います。今回の情報による連絡の変更はありません。'));
    return group;
  }
  const others = addContact ? promisedTo(row) : [];
  if (addContact) {
    const {names,originals} = alsoNamed(row,text);
    const picks = list => el('div','row',...list.map(to=>button(short(to,40) + 'を連絡先に加える','outline compact',()=>addContact(to),'add')));
    const panel = el('div','note candidates');
    if (others.length) panel.append(el('strong','','約束の相手にも連絡しますか'),
      hint('約束の「誰に」にある相手です。選ぶと連絡先の入力欄を開きます。自動では追加も送信もしません。'),picks(others));
    if (names.length) panel.append(el('strong','','ほかに関係しそうな相手'),
      hint((originals ? '残した原文、決定、新しい情報' : '決定や新しい情報') + 'に名前が出てくる相手です。関係があるかはご自身で判断してください。'),picks(names));
    // With verdicts on screen, the sender is chosen right below. Say which candidates are meant.
    const only = row.promises.some(p=>p.mine && !p.done) ? '連絡先に加える候補は、約束の相手だけです。' : '候補は約束の相手だけです。';
    if (!originals) panel.append(hint('受け取った文章がこの記録にないため、' + (names.length ? '原文にだけ出てくる相手は挙げられません。' : only) +
      'ほかに知らせる相手がいないかご確認ください。'));
    if (panel.childElementCount) group.append(panel);
  }
  if (!row.contacts.length) {
    if (!others.length) group.append(hint('連絡先が未記録です。実際に連絡した相手と下書きの宛先を追加すると、相手別の案が出ます。'));
    return group;
  }
  for (const {contact:c,index,saved,separate} of Notebook.outreach(row,key)) {
    // The card asks once who sent the news. A record view can only infer it.
    const write = ()=>Notebook.instructions(c,action,row,saved,change,
      sender ? sender() === c.to : Notebook.informedBy(c.to,reason,text),ownFor(tasks(action),c.to,change));
    const guide = write();
    const heading = el('strong','',guide.label), advice = hint(guide.hint);
    const section = el('div','advice-item', el('div','row',el('h4','',c.to),
      tag((c.state === 'sent' ? '元の連絡は' : '') + Notebook.states[c.state],c.state === 'unknown' ? 'warn' : 'neutral'),
      c.done ? tag('前回の作業完了','neutral') : null), heading,advice);
    if (c.text) section.append(summary('元の連絡文',el('p','preserve',c.text)));
    const previousDraft = saved || (c.state === 'draft' && !separate ? c : null);
    if (separate && apart) section.append(hint('ほかの新着に対する下書きは変更せず、今回の文案を別に残せます。'));
    if (saved?.text) section.append(summary('前回の下書き（未送信）',el('p','preserve',saved.text)));
    else if (!edits && previousDraft?.text && previousDraft.followup === action && guide.text !== previousDraft.text)
      section.append(summary('前回の下書き（未送信）',el('p','preserve',previousDraft.text)));
    if (previousDraft && !previousDraft.text) {
      section.append(el('div','note without-text',el('strong','','下書きは本文なし'),
        el('p','',[guide.text && '以下は新しい例文です。',(saved || c.omitted || !guide.text) && '前回の文案は復元されていません。'].filter(Boolean).join(''))));
    }
    if (guide.text || guide.blank || previousDraft) {
      const proposal = input(guide.text,guide.blank ? '伝える内容を書いてください。' : '',3);
      const output = el('span','muted');
      output.setAttribute('role','status');
      const copy = button('文案をコピー','outline compact',()=>copyText(proposal,output),'copy');
      copy.disabled = !proposal.value.trim();
      proposal.oninput = () => {
        copy.disabled = !proposal.value.trim();
        output.textContent = '';
      };
      section.append(field(c.to + 'への文案',proposal),
        el('div','row spread',output,copy));
      if (edits) {
        const save = box(separate || (c.state === 'sent' && !saved) ? '別の下書きとして残す'
          : previousDraft?.text ? 'この文案で前の下書きを更新する' : 'この文案を下書きとして記録する');
        section.append(save.label);
        const original = previousDraft?.text.replace(/\r\n?/g,'\n');
        const edit = {to:c.to,save:save.control,proposal,initial:proposal.value,original,section};
        edits.set(index,edit);
        // A recorded text that a new verdict replaces stays readable.
        let earlier = null;
        const keepEarlier = ()=>{
          if (earlier || saved?.text || previousDraft?.followup !== action || !previousDraft.text || edit.initial === previousDraft.text) return;
          earlier = summary('前回の下書き（未送信）',el('p','preserve',previousDraft.text));
          section.append(earlier);
        };
        keepEarlier();
        const kind = next => {
          edit.recorded = next.label === '記録済みの下書き';
          edit.own = next.label === '下書きを再確認';
        };
        const apply = next => {
          proposal.value = edit.initial = next.text;
          heading.textContent = next.label;
          advice.textContent = next.hint;
          copy.disabled = !proposal.value.trim();
          edit.stale(false);
          keepEarlier();
        };
        // A text edited by hand is replaced only when the person asks for it.
        const redo = button('今の判断で作り直す','outline compact redo',()=>{
          const next = write();
          kind(next);
          apply(next);
          proposal.dispatchEvent(new Event('input',{bubbles:true}));
          proposal.focus();
        });
        section.append(redo);
        edit.stale = value=>{
          edit.outdated = value;
          redo.hidden = !value;
          output.textContent = value ? '編集した文案はそのままです。今の判断とは合っていません。' : '';
        };
        edit.stale(false);
        kind(guide);
        edit.rewrite = ()=>{
          const next = write();
          kind(next);
          if (next.text === edit.initial) edit.stale(false);
          else if (proposal.value !== edit.initial) edit.stale(true);
          else apply(next);
        };
      }
    }
    group.append(section);
  }
  return group;
}

function rememberPast(row, text, contact) {
  const seed = row || ui.sample || {content:past.value.trim(),tracked:true};
  const existing = getRow(seed.id);
  // Adding a contact is part of the review. Keep the judgement, reason and drafts entered so far.
  const card = [...$('comparison').querySelectorAll('.review-result')].find(item=>item.review?.row.id === seed.id) ||
    (existing ? null : $('comparison').querySelector('.review-result[data-edited]'));
  const review = card?.review;
  openEditor({row:existing,seed,contact,keepReview:!!review,onSave:async saved=>{
    if (!existing) {
      past.value = '';
      ui.sample = null;
      $('sample-contacts').replaceChildren();
    }
    if (review && Notebook.active(saved)) {
      const key = saved.id === review.row.id ? review.key : await Notebook.key(saved,review.text);
      const match = review.text ? matchRecord(saved,review.text) : null;
      const next = reviewCard(saved,match,review.text,key,Notebook.seen(saved,key) || null,review.state());
      if (!existing) updateTargets(saved.id);
      rememberInputs();
      go('review',false);
      card.replaceWith(next);
      reveal(next.querySelector('.advice'),true);
    } else if (Notebook.active(saved)) {
      updateTargets(saved.id);
      go('review');
      if (text && news.value.trim() === text) compare();
      else news.focus();
    } else openRecord(saved.id);
  }});
}

// What a card asks about the selected answer, in terms of who moved what.
const choiceEffects = {
  checking:'結論を出さず、この変更を「確認中」として残します。記録しても、決定は見直しの対象のままです。',
  postponed:'知らせを受けて、自分の側の決定・約束の日時も変えるときに選びます。記録すると、この決定の見直し（追跡）を終えます。約束の記録は残ります。',
  kept:'相手が知らせた変更は受け取り、自分の側の決定・約束は変えないときに選びます。記録しても、決定は見直しの対象のままです。',
  unrelated:'この決定には関係のない情報として残します。連絡の文案は出しません。'
};
// Where each promise has its own verdict, the choice is about the decision only.
const decisionEffects = {...choiceEffects,
  postponed:'知らせを受けて、自分の決定の日時も変えるときに選びます。記録すると、この決定の見直し（追跡）を終えます。',
  kept:'相手が知らせた変更は受け取り、自分の決定は変えないときに選びます。記録しても、決定は見直しの対象のままです。'
};

function reviewCard(row, match, text, key, previous = null, entered = null) {
  const manual = !getRow(row.id);
  // The file may leave out the news. The change that was found is still in the record.
  const change = match?.change ? {...match.change,premise:match.premise,evidence:match.evidence} : previous?.change || null;
  const unchanged = match?.change ? PremiseCheck.unchanged(text,match.change.subject) : previous?.unchanged || [];
  const project = row.project ? el('strong','',row.project) : null;
  const status = el('div','row review-status',tag(previous ? '確認を再開' : '見直し候補','warn'),
    project, manual ? tag('未記録','neutral') : null);
  const card = el('article','sheet result review-result',status,
    el('h2','preserve',short(row.content,200)));
  if (row.content.length > 200) card.append(summary('決定の全文を表示',el('p','preserve',row.content)));
  if (match?.matched) {
    const assumed = row.assumption.includes(match.premise);
    card.append(changeLine(match.change));
    const pair = el('div','pair',excerpt(assumed ? '決定の前提' : '記録した決定',assumed ? row.assumption : row.content,[match.premise]),
      excerpt('新しい情報',text,[match.evidence],'changed'));
    const impact = el('div','note',el('strong','',match.reason),el('p','',match.impact));
    if (previous) card.append(summary('前提と新着を見比べる',el('div','actions',pair,impact)));
    else card.append(pair,impact);
  } else {
    if (change) card.append(changeLine(change));
    if (row.assumption) card.append(hint('前提　' + row.assumption));
    card.append(hint(text || '原文は保存されていません。判断前に新着を手元でご確認ください。'));
  }
  const storedSender = previous?.sender ?? null;
  let sender = entered ? entered.sender : storedSender;
  // A continued review starts from the verdicts in force. News that reports a change already judged
  // starts from what was said about that change.
  const before = previous ? verdictsInForce(row) : verdictsAbout(row,change);
  const corrected = new Map(row.promises.flatMap((task,index)=>{
    const since = correctedSince(row,key,index,change);
    return since || before.get(index)?.verdict === 'revised' ? [[index,since]] : [];
  }));
  // What an earlier judgement left each promise with, where it is not taken over. This news asks again,
  // with that in view.
  const earlier = new Map();
  if (!previous) for (const r of judgements(row)) for (const [index,t] of r.verdicts) {
    if (!before.has(index) && !earlier.has(index)) earlier.set(index,{verdict:t.verdict,at:row.history[r.position].at});
  }
  // The card is rebuilt when the record is edited. A verdict follows its promise only while that
  // promise is as it was, and never moves to another one.
  const restored = Notebook.verdictsFor(row.promises,entered?.verdicts);
  const byHand = new Map([...restored].filter(([,t])=>t.hand).map(([index,t])=>[index,t.verdict]));
  const lost = byHand.size < (entered?.verdicts.filter(t=>t.hand).length || 0);
  const decide = hand=>({index,effect})=>hand.get(index) || before.get(index)?.verdict || Notebook.defaultVerdict(effect,corrected.has(index));
  const tasksFor = ()=>ownTasks(row,change,unchanged,decide(byHand));
  // A conclusion closed by hand stays one, with what it was, while nothing else is said about it.
  const snapshots = tasks=>tasks.map(({index,task,verdict})=>{
    const {was,settled} = verdict === 'kept' && before.get(index) || {};
    return {...Notebook.snapshot(task,index,verdict),...(was ? {was,settled} : {})};
  });
  const plain = tasks=>JSON.stringify(tasks.map(t=>Notebook.snapshot(t,t.index,t.verdict)));
  const verdictControls = new Map();
  const effects = effectsPanel(row,change,unchanged,({index,name})=>{
    const group = el('span','verdict');
    group.setAttribute('role','group');
    group.setAttribute('aria-label','約束の判断　' + name);
    // A promise that already has its new date is not one to change again.
    for (const value of [corrected.has(index) ? 'revised' : 'moved','kept','checking']) {
      const label = Notebook.verdicts[value];
      const pick = button(label,'outline compact',()=>{
        byHand.set(index,value);
        showVerdicts();
        rewriteDrafts();
      });
      pick.value = value;
      // The bulk choice has a button with the same word. The name says which promise this one is about.
      pick.setAttribute('aria-label',label + '　' + name);
      group.append(pick);
    }
    verdictControls.set(index,group);
    const since = corrected.get(index), last = earlier.get(index);
    const notes = [since && el('span','reason','この知らせを見直した後に、日時を直した約束です' +
      (since.was ? '（前の日時　' + short(since.was,40) + '）' : '')),
      last && el('span','reason muted','前の見直しでは「' + Notebook.verdicts[last.verdict] + '」（' + timeOf(last.at) + '）')].filter(Boolean);
    return notes.length ? el('span','',...notes,group) : group;
  });
  if (effects) card.append(effects);
  if (lost) {
    const note = hint('約束が変わったため、手で選んだ判断の一部は引き継がず、既定の判断にしています。');
    note.setAttribute('role','status');
    card.append(note);
  }
  if (previous) {
    const progress = el('div','note',el('strong','','前回の判断　確認中　' + timeOf(previous.at)),
      el('p','preserve',previous.reason || '前回の理由は未記入です。'),
      match?.matched ? hint('新着　' + short(text,78)) : null);
    const earlier = [];
    for (const e of row.history.slice().reverse()) {
      if (e.action === 'replaced') break;
      if (e.key === key && e !== previous) earlier.push(el('p','preserve',timeOf(e.at) + '　' + (e.reason || '理由なし')));
    }
    if (earlier.length) progress.append(summary('これまでの経過',...earlier));
    card.append(progress);
  }
  const reason = input('', previous ? '例　代替環境は確保済み。テスト要員の返答待ち' : '判断した理由や、次に確認すること',2);
  const own = verdictControls.size > 0;
  const question = own ? '知らされた変更を受けて、自分の決定をどう扱いますか？' : '知らされた変更を、自分の側でどう扱いますか？';
  const nameOf = action=>Notebook.choiceName(action,own);
  const choices = el('div','row choices');
  choices.setAttribute('role','group');
  choices.setAttribute('aria-label',own ? question : 'この変更をどう扱いますか');
  const advice = el('div','');
  advice.tabIndex = -1;
  const alternatives = new Map();
  const error = el('p','feedback');
  error.setAttribute('role','alert');
  let selected = entered?.selected || previous?.action || 'checking';
  const progressHint = hint('');
  const choiceHint = el('p','choice-effect');
  choiceHint.setAttribute('role','status');
  const continuing = () => previous?.action === selected;
  const senderChoice = el('select');
  const names = [...new Set(row.contacts.map(c=>c.to))];
  senderChoice.add(new Option('選んでいません',''));
  for (const name of names) senderChoice.add(new Option(short(name,40),name));
  const senderField = field('この変更を知らせてきた相手',senderChoice);
  const senderNote = hint('');
  senderNote.setAttribute('role','status');
  const currentSender = ()=>chosenSender(row,sender ?? undefined) ?? (names.find(name=>Notebook.informedBy(name,reason.value,text)) || '');
  function showVerdicts() {
    for (const entry of tasksFor()) {
      const group = verdictControls.get(entry.index);
      if (!group) continue;
      group.hidden = selected === 'unrelated';
      for (const b of group.children) b.setAttribute('aria-pressed',String(b.value === entry.verdict));
    }
  }
  function rewriteDrafts() {
    senderChoice.value = currentSender();
    for (const {edits} of alternatives.values()) for (const edit of edits.values()) edit.rewrite();
    updateEdits();
  }
  // Why the choice of a sender left a text as it was.
  function unmoved(edit) {
    const kept = edit.proposal.value !== edit.initial ? '手で編集した文案' : edit.recorded ? '記録済みの下書き'
      : edit.own ? 'ご自身の下書き' : '';
    if (kept) return edit.to + 'への文案は、' + kept + 'のままです。作り直していません。';
    return edit.proposal.value ? edit.to + 'への文案は、相手を変えても同じ文面です。'
      : edit.to + 'には文案を出していないため、文面は変わりません。';
  }
  senderChoice.onchange = ()=>{
    const was = currentSender();
    const edits = [...alternatives.get(selected).edits.values()];
    const texts = new Map(edits.map(edit=>[edit,edit.proposal.value]));
    sender = senderChoice.value;
    rewriteDrafts();
    const notes = was === sender ? [] : [was,sender].filter(Boolean).flatMap(to=>{
      const theirs = edits.filter(edit=>edit.to === to);
      if (!theirs.length) return [to + 'には文案を出していないため、文面は変わりません。'];
      return theirs.filter(edit=>edit.proposal.value === texts.get(edit)).map(unmoved);
    });
    senderNote.textContent = [...new Set(notes)].join('');
  };
  function updateEdits() {
    const changedReason = !!reason.value.trim() && (!continuing() || reason.value.trim() !== previous.reason);
    let changedDrafts = 0, changedText = false;
    for (const [action,{edits}] of alternatives) {
      for (const {save,proposal,initial,original} of edits.values()) {
        if (proposal.value !== initial || (save.checked && proposal.value !== original)) changedText = true;
        if (action === selected && save.checked && proposal.value !== original) changedDrafts++;
      }
    }
    // Against what was recorded. A promise corrected or closed since then is a difference too.
    const changedTasks = continuing() && (byHand.size > 0 || !!previous.tasks) && plain(snapshots(tasksFor())) !==
      plain(previous.tasks || snapshots(ownTasks(row,change,unchanged,decide(new Map()))));
    const changedSender = continuing() && sender !== storedSender;
    card.toggleAttribute('data-edited',changedReason || changedText || byHand.size > 0 || sender !== storedSender ||
      selected !== (previous?.action || 'checking'));
    save.disabled = continuing() && !changedReason && !changedDrafts && !changedTasks && !changedSender;
    progressHint.hidden = !continuing();
    if (!continuing()) return;
    if (changedTasks && !changedDrafts) progressHint.textContent = '約束の判断の変更を追記します。文案も残すには下で選んでください。';
    else if (changedSender && !changedDrafts && !changedReason) progressHint.textContent = '知らせてきた相手の変更を追記します。文案も残すには下で選んでください。';
    else if (!alternatives.get(selected).edits.size) progressHint.textContent = '「確認中」のまま経過を追記できます。';
    else if (save.disabled) progressHint.textContent = '「確認中」のまま経過を入力するか、下で変更した文案を選んでください。';
    else if (changedDrafts) progressHint.textContent = '下書き' + changedDrafts + '件を更新します。経過が空欄なら前回の理由が残ります。';
    else progressHint.textContent = '経過だけを追記します。文案も残すには下で選んでください。';
  }
  function unselectedChanges() {
    for (const [action,{edits}] of alternatives) {
      for (const {save,proposal,initial} of edits.values()) {
        if ((action !== selected || !save.checked) && (proposal.value !== initial || save.checked)) return true;
      }
    }
    return false;
  }
  const save = button(manual ? '決定と判断をこのタブに記録' : 'この判断を記録','primary',async()=>{
    const fresh = getRow(row.id);
    if (!manual && row !== fresh) { error.textContent = '記録が更新されました。もう一度比較してください。'; return; }
    try {
      const drafts = new Map();
      for (const [index,edit] of alternatives.get(selected).edits) {
        if (edit.save.checked) {
          if (!edit.proposal.value.trim()) { edit.proposal.focus(); throw new Error('残したい下書きを入力してください。'); }
          if (!continuing() || edit.proposal.value !== edit.original) drafts.set(index,edit.proposal.value);
        }
      }
      if (unselectedChanges() && !await ask('記録されない編集があります',
        '今の判断でチェックした文案だけが残ります。チェックしていない文案の編集と、別の判断での編集は記録されません。',
        '選んだ内容だけ記録',true)) return;
      if (selected === 'postponed' && !await ask(own ? '自分の決定の日時も変えますか？' : '自分の決定・約束の日時も変えますか？',
        'この決定の見直し（追跡）を終了し、前の内容と判断理由を残します。新しい日時は設定されません。決まっている場合は、記録した後に「新しい日時で決定を置き換える」を選んでください。','変更・延期を記録')) return;
      // The list as shown, never one copied from an earlier judgement.
      const decided = selected === 'unrelated' ? [] : snapshots(tasksFor());
      // The sender on the screen is stored, chosen or found: a file without the news cannot find one again.
      // Nothing is asked about an unrelated news.
      const result = Notebook.judge(row,{action:selected,key,news:text,reason:reason.value,progress:continuing(),change:change || undefined,
        unchanged:unchanged.length ? unchanged : undefined,tasks:selected === 'unrelated' ? undefined : decided,
        sender:selected === 'unrelated' ? undefined : sender ?? (currentSender() || undefined)},Notebook.today(),drafts);
      if (result === row) { updateEdits(); return; }
      Notebook.ensureFits(result);
      if (manual) {
        past.value = '';
        ui.sample = null;
        $('sample-contacts').replaceChildren();
      }
      put(result);
      status.replaceChildren(tag(nameOf(selected)),tag('このタブに記録済み','neutral'));
      if (project) status.append(project);
      if (manual && Notebook.active(result)) updateTargets(result.id);
      card.removeAttribute('data-edited');
      const done = el('div','row',tag(nameOf(selected)),el('strong','',continuing() ? '経過をこのタブに追記しました' : 'このタブに記録しました'),
        button('この1件をファイルに保存','outline compact',()=>openFiles(result.id),'folder'),
        button('記録を開く','link',()=>openRecord(result.id),'arrow'));
      done.tabIndex = -1;
      actions.replaceChildren(done);
      if (selected === 'postponed') {
        actions.append(hint('新しい日時が決まっていれば、決定を置き換えて見直しを続けられます。'),
          el('div','row',button('新しい日時で決定を置き換える','outline compact',()=>openEditor({row:getRow(result.id) || result,action:'replaced'}),'pencil')));
      }
      // An item closed in the notice changes this judgement. The list follows; the texts below stay as recorded.
      const at = result.history.length - 1, listed = el('div',''), moved = hint('');
      moved.setAttribute('role','status');
      const showList = now=>{
        const e = now.history[at];
        listed.replaceChildren(...[verdictList(e?.tasks,sinceThen(now,e))].filter(Boolean));
        moved.textContent = JSON.stringify(e?.tasks) === JSON.stringify(result.history[at].tasks) || !advice.querySelector('textarea') ? ''
          : '約束の判断が変わりました。下の文案は記録したときのままです。今の文案は、記録の「相手ごとの対応案を見る」で確認できます。';
      };
      const stale = selected === 'postponed' || decided.length ? staleNotice(result,showList) : null;
      if (stale) actions.append(stale);
      showList(result);
      actions.append(listed,moved);
      effects?.remove();
      senderChoice.disabled = true;
      if (change) actions.append(el('p','changed-fact','記録した変更　' + Notebook.changeText(change)));
      if (reason.value.trim()) actions.append(hint((continuing() ? '経過　' : '理由　') + reason.value.trim()));
      if (drafts.size) actions.append(hint('下書き' + drafts.size + '件を記録しました。次回も文案を使うには、保存画面で残したい下書きを選び、ファイル（JSON）に保存してください。'));
      advice.querySelectorAll('.checkbox, .link, .redo, .draft-help').forEach(item=>item.remove());
      for (const [index,{proposal,original,section}] of alternatives.get(selected).edits) {
        proposal.readOnly = true;
        if (drafts.has(index) || proposal.value === original) {
          section.querySelector('.without-text')?.remove();
          section.append(tag('下書きに記録済み・未送信'));
        } else section.append(hint('この文案はコピー用です。下書きには記録していません。'));
      }
      controls.remove();
      card.review = null;
      alternatives.clear();
      reveal(done,true);
    } catch (e) { error.textContent = e.message; }
  },'book');
  function choose(action) {
    selected = action;
    choiceHint.textContent = (own ? decisionEffects : choiceEffects)[action];
    if (promiseHint) promiseHint.hidden = action === 'unrelated';
    for (const b of choices.children) b.setAttribute('aria-pressed',String(b.value === action));
    save.replaceChildren(icon('book'),continuing() ? '確認中の経過を追記' : manual ? '決定と判断をこのタブに記録' : 'この判断を記録');
    error.textContent = '';
    senderNote.textContent = '';
    if (!alternatives.has(action)) {
      const edits = new Map();
      const node = contactAdvice(row,action,edits,key,to=>rememberPast(row,text,{to}),
        {change,unchanged,reason:reason.value,news:text,tasks:tasksFor,sender:currentSender});
      alternatives.set(action,{node,edits});
    }
    const {node,edits} = alternatives.get(action);
    advice.replaceChildren(el('div','section-bar',el('h3','','相手ごとの対応案'),
      button('連絡先を編集','link',()=>rememberPast(row,text),'pencil')),node);
    // Right above the contact cards, after whatever is said about who else to add.
    if (edits.size) node.querySelector('.advice-item').before(senderField,senderNote);
    senderChoice.value = currentSender();
    showVerdicts();
    if (edits.size) advice.append(el('p','muted draft-help',
      '送信はご自身で行ってください。今の選択でチェックした文案だけを、判断と一緒に下書きとして記録します。'));
    if (continuing()) {
      actions.after(controls);
      if (edits.size) advice.append(button('記録の確認へ','link',()=>reveal(controls,true)));
    } else advice.after(controls);
    updateEdits();
  }
  for (const key of Object.keys(Notebook.choices)) {
    const buttonEl = button(nameOf(key),'outline',()=>choose(key));
    buttonEl.value = key;
    choices.append(buttonEl);
  }
  const promiseHint = own ? hint('約束は、上の「記録した約束との関係」で選んだとおりに扱います。') : null;
  const actions = el('div','actions',el('h3','',question),choices,choiceHint,promiseHint,
    field(previous ? '判断の理由・経過（任意）' : '判断の理由（任意）',reason));
  const controls = el('div','actions',
    manual ? hint('記録すると、決定と表示中の連絡先をこのタブで追跡します。期限は記録一覧から設定できます。') : null,
    progressHint,el('div','row end',save),error);
  controls.tabIndex = -1;
  reason.oninput = ()=>{
    // "営業から連絡があった" in the reason tells who brought the news, unless the person has said so already.
    if (sender === null) rewriteDrafts();
    else updateEdits();
  };
  advice.oninput = updateEdits;
  // What this card holds and no record does, by recipient, because editing contacts can reorder them.
  function drafts() {
    return [...alternatives].flatMap(([action,{edits}])=>{
      const seen = new Map();
      return [...edits.values()].map(edit=>{
        const nth = seen.get(edit.to) || 0;
        seen.set(edit.to,nth + 1);
        return {action,to:edit.to,nth,text:edit.proposal.value !== edit.initial ? edit.proposal.value : null,
          checked:edit.save.checked,base:edit.initial};
      });
    });
  }
  // Every promise, so that promises with the same words can still be told apart by their order.
  const held = ()=>tasksFor().map(({index,task,verdict})=>({...Notebook.snapshot(task,index,verdict),hand:byHand.has(index)}));
  card.review = {row,text,key,state:()=>({selected,reason:reason.value,drafts:drafts(),
    verdicts:held(),sender})};
  card.unrecorded = ()=>{
    const base = previous?.action || 'checking';
    const items = [];
    if (selected !== base) items.push('選んだ判断「' + nameOf(selected) + '」');
    if (reason.value.trim()) items.push('判断の理由「' + short(reason.value.trim(),30) + '」');
    if (byHand.size) items.push('約束ごとの判断');
    if (sender !== storedSender) items.push('知らせてきた相手の選択');
    for (const to of new Set(drafts().filter(d=>d.text !== null || d.checked).map(d=>d.to))) items.push(short(to,30) + 'への文案の編集・選択');
    return items.length ? items.map(item=>short(row.project || row.content,20) + '　' + item) : ['判断と文案の入力'];
  };
  card.tabIndex = -1;
  card.append(actions,advice,controls);
  if (entered) {
    reason.value = entered.reason;
    const wanted = entered.selected;
    for (const action of new Set(entered.drafts.map(d=>d.action))) {
      choose(action);
      for (const {to,nth,text:body,checked,base} of entered.drafts.filter(d=>d.action === action)) {
        const edit = [...alternatives.get(action).edits.values()].filter(e=>e.to === to)[nth];
        if (!edit) continue;
        edit.save.checked = checked;
        if (body === null) continue;
        // A text written by hand is held against what the card said when it was written. When the
        // record changed under it, it is then known to say something else than the card does now.
        edit.proposal.value = body;
        edit.initial = base;
        edit.rewrite();
      }
    }
    selected = wanted;
  }
  choose(selected);
  return card;
}

// The decision was replaced already, so the same news has nothing left to change in it.
function appliedCard(row, match, text) {
  const note = row.contacts.filter(c=>!c.text && !c.done && c.state === 'draft').length && knownChange(row);
  const assumed = row.assumption.includes(match.premise);
  return el('div','sheet result applied',el('h2','',match.reason),
    hint('記録した決定の日時は、新しい情報と同じです。'),
    el('div','pair',excerpt(assumed ? '決定の前提' : '記録した決定',assumed ? row.assumption : row.content,[match.premise]),
      excerpt('新しい情報',text,[match.evidence],'changed')),
    note ? hint('文案のない連絡先があります。記録の「変更の連絡文を作る」から用意できます。') : null,
    staleNotice(row),el('div','row',button('記録を開く','outline compact',()=>openRecord(row.id),'arrow')));
}

async function resumeReview(row,e,supplied = '') {
  const text = supplied || e.news;
  if (!await allowReviewReset()) return;
  if (news.value.trim() && news.value.trim() !== text && !await ask('確認中の新着に切り替えますか？',
    '入力中の新着を閉じて、以前の判断を開きます。','切り替える')) return;
  resetComparison();
  updateTargets(row.id);
  go('review');
  news.value = text;
  rememberInputs();
  $('comparison').append(reviewCard(row, text ? matchRecord(row,text) : null,text,e.key,e));
  reveal($('comparison'),true);
}

// The news is about something the record never states. Say so, and let the person add it and compare again.
function missingPremise(rows, text, manual) {
  const stated = rows.map(row=>[row.content,row.assumption].join('\n'));
  const names = PremiseCheck.unlisted(text,rows.length === 1 ? stated[0] : '');
  if (!names.length) return null;
  const box = el('div','note missing-premise',el('strong','',names.map(name=>'「' + name + '」').join('と') +
    'は、' + (rows.length === 1 ? 'この記録の決定・前提にありません' : 'どの記録とも結び付けられませんでした')),
    el('p','','記録にない項目は、変わっても候補に出せません。決めたときの予定を前提に足すと、もう一度比べられます。'));
  const where = el('select');
  for (const row of rows) where.add(new Option(short(Notebook.title(row),40),row.id));
  if (rows.length > 1) box.append(field('前提を足す記録',where));
  const fields = names.map(name=>{
    const control = input('','',2);
    box.append(field('「' + name + '」の、変わる前の予定（日時が分からなければそのまま）',control));
    return {name,control,suggested:''};
  });
  // The original message may still say when it was planned.
  function suggest() {
    const row = rows.find(item=>item.id === where.value);
    for (const item of fields) {
      if (item.control.value !== item.suggested) continue;
      const known = PremiseCheck.facts([row.source],'').find(fact=>PremiseCheck.concerns(item.name,fact));
      item.control.value = item.suggested = known ? known + '。' : item.name + 'は';
    }
  }
  where.onchange = suggest;
  suggest();
  const problem = el('p','feedback');
  problem.setAttribute('role','alert');
  box.append(problem,button('前提に足して、もう一度比べる','primary compact',()=>{
    const added = fields.map(({control})=>control.value.trim()).filter(Boolean)
      .map(line=>/は$/u.test(line) ? line + '日時未記入。' : line).join('\n');
    if (!added) { problem.textContent = '前提に足す予定を書いてください。'; fields[0].control.focus(); return; }
    if (manual) {
      if (past.value.length + added.length >= MAX) { problem.textContent = '2万文字を超えるため足せません。'; return; }
      past.value = past.value.trimEnd() + '\n' + added;
      changeInputs();
    } else {
      const row = getRow(where.value);
      if (!putChange(row,{...row,assumption:[row.assumption,added].filter(Boolean).join('\n')})) return;
      updateTargets(row.id);
    }
    compare();
  },'review'));
  return box;
}

async function compare() {
  if (!await allowReviewReset()) return;
  resetComparison();
  const epoch = comparisonId, text = news.value.trim();
  const manual = target.value === 'manual';
  if (manual && !past.value.trim()) { message('review-message','過去の決定を入力してください。' + ($('untracked').hidden ? '' : '記録と比べるには、上の一覧から見直しの対象を選びます。'),past); return; }
  if (!text) { message('review-message','新しい情報を入力してください。',news); return; }
  rememberInputs();
  const rows = manual ? [ui.sample || Notebook.create({content:past.value.trim(),tracked:true})]
    : ui.rows.filter(r=>Notebook.active(r) && (target.value === 'all' || target.value === r.id));
  const out = $('comparison');
  const cards = [], skipped = [], applied = [];
  let explanation = '';
  try {
    for (const row of rows) {
      const match = matchRecord(row,text);
      explanation = match.reason;
      if (match.applied) applied.push(appliedCard(row,match,text));
      if (!match.matched) continue;
      const key = await Notebook.key(row,text);
      if (epoch !== comparisonId) return;
      const previous = Notebook.seen(row,key);
      if (previous) {
        skipped.push(el('div','row',hint('記録済み（' + Notebook.choiceName(previous.action,previous.tasks) + '）　' + short(row.content)),
          previous.action === 'checking' ? button('判断を続ける','link',()=>resumeReview(row,previous,text)) : button('記録を開く','link',()=>openRecord(row.id))));
        continue;
      }
      cards.push(reviewCard(row,match,text,key));
    }
    if (!cards.length && !skipped.length && applied.length) out.append(...applied);
    else if (!cards.length && !skipped.length) {
      out.append(el('div','sheet result',el('h2','','未確認　見直し候補は見つかりませんでした'),
        hint(!rows.length ? '追跡中の決定がありません。' : rows.length === 1 ? explanation : '対象と日程の変化を確認できませんでした。'),
        hint('関係がないとは限りません。前提と新着の内容を直接ご確認ください。'),rows.length ? missingPremise(rows,text,manual) : null));
    } else {
      if (cards.length > 1) out.append(el('h2','',cards.length + '件の決定を見直してください'));
      out.append(...cards);
      if (skipped.length) out.append(el('div','sheet result',el('h3','','同じ新着はすでに記録されています'),...skipped));
    }
    reveal(out);
  } catch (error) { message('review-message','照合できませんでした。' + error.message); }
}

target.onchange = changeInputs;
$('compare').onclick = compare;
$('add-past').onclick = ()=>rememberPast(null,news.value.trim());
for (const n of [past,news]) n.addEventListener('input',changeInputs);
$('review-clear').onclick = async()=>{
  if (!await allowReviewReset()) return;
  resetComparison();
  past.value = news.value = '';
  ui.sample = null;
  $('sample-contacts').replaceChildren();
  showTarget();
  (target.value === 'manual' ? past : news).focus();
};
$('review-sample').onclick = async ()=>{
  if (!await allowReviewReset()) return;
  if (!await confirmExample(past.value || news.value)) return;
  resetComparison();
  past.value = 'QA環境が水曜中に復旧し、木曜に終日テストできれば金曜午前に公開する';
  news.value = 'QA環境の復旧は木曜夕方に延期されます';
  ui.sample = Notebook.create({project:'架空の案件',content:past.value,tracked:true,
    reason:'公開前に終日テストが必要',assumption:'QA環境が水曜中に復旧し、木曜に終日テストできる',evidence:'月曜の打ち合わせ',
    contacts:[
      {to:'営業',text:'金曜午前に公開予定。木曜のテスト結果で確定',state:'sent',done:true,answer:'none'},
      {to:'サポート',text:'金曜午前の公開に合わせてヘルプ記事を更新してください',state:'draft',done:false,answer:'none'}
    ]});
  updateTargets('manual');
  compare();
};
