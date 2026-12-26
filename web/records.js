const queueNames = ['見直す決定','自分が返す約束','相手の回答待ち'];
const queueIcons = ['review','reply','clock'];
function reviewCounts(items) {
  return '確認中 ' + items.filter(item=>item.pending).length + '件 ／ 追跡中 全' + items.length + '件';
}
function nextCheck(entry) {
  return entry.reason || (entry.news ? '新着の影響を確認　' + entry.news : '新着と決定の前提を確認');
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
      el('span','',to),el('span','',due),p.done ? tag('完了','neutral') : null);
  });
  if (items.length > lines.length) lines.push(el('span','muted','ほか' + (items.length - lines.length) + '件'));
  return lines;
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

function contactInfo(c) {
  return el('div','line-item',el('div','row',el('strong','',c.to),c.followup ? tag(Notebook.choices[c.followup] + '後の連絡','neutral') : null,
    tag(Notebook.states[c.state], c.state === 'unknown' ? 'warn' : ''),
    tag(c.done ? '作業完了' : '作業未完了','neutral'), c.answer === 'none' ? null : tag(Notebook.answers[c.answer],'neutral')),
    c.text ? el('p','preserve',c.text) : hint('本文なし'));
}

function promiseInfo(p) {
  const parts = [p.who || (p.mine ? '自分' : '担当未記録'), p.to && p.to+'へ', p.due && '期限　'+p.due, p.condition && '条件　'+p.condition];
  return el('div','line-item',el('div','row',el('strong','preserve',p.what),tag(p.done ? '完了' : '未完了',p.done ? 'neutral' : '')),
    hint(parts.filter(Boolean).join(' ・ ')));
}

function historyView(row) {
  const section = summary('変更前の内容と判断履歴（' + row.history.length + '件）');
  for (const e of row.history.slice().reverse()) {
    const entry = el('div','event',el('div','row',el('strong','',e.progress ? '確認中の経過' : Notebook.labels[e.action]),hint(timeOf(e.at))));
    if (e.reason) entry.append(el('p','preserve','理由　' + e.reason));
    if (e.news) entry.append(el('p','preserve','新着　' + e.news));
    else if (e.key) entry.append(hint('新着の原文は保存されていません。'));
    if (e.before) entry.append(summary('変更前を読む',describe(e.before),
      ...e.before.contacts.map(contactInfo),...e.before.promises.map(promiseInfo)));
    section.append(entry);
  }
  return section;
}

function renderCard(row) {
  const active = Notebook.active(row);
  const pending = active ? Notebook.pending(row) : [];
  const head = el('summary','',el('span','card-title',
    el('span','row',pending.length ? tag('確認中','warn') : tag(Notebook.status(row)),row.project ? el('strong','',short(row.project,50)) : null,
      el('span','muted',(row.promises.length ? '記録作成　' : '') + timeOf(row.created)), ui.dirty.has(row.id) ? tag('未保存','warn') : null),
    el('strong','',short(Notebook.title(row),115)),
    ...promiseOverview(row),
    ui.tabOnly.has(row.id) ? tag(ui.tabOnly.get(row.id),'warn') : null));
  const block = el('div','card-body',describe(row));
  const card = el('details',pending.length ? 'record' : 'sheet record',head,block);
  card.id = 'r-' + row.id;
  const actionRow = el('div','row',button('内容・連絡先を編集','outline compact',()=>openEditor({row}),'pencil'));
  if (active) actionRow.prepend(button('新着と比較','primary compact',()=>compareRecord(row),'review'));
  if (row.content) actionRow.append(button('決定を置き換える','link',()=>openEditor({row,action:'replaced'})));
  block.append(actionRow);
  for (const e of pending) {
    block.append(el('div','note',el('strong','','確認中　' + timeOf(e.at)),
      el('p','preserve',e.news || '新着の原文は保存されていません。'),e.reason ? hint(e.reason) : null,
      button('判断を続ける','outline compact',()=>resumeReview(row,e))));
  }
  const recent = row.history.slice().reverse().find(e => e.key || e.action === 'replaced');
  if (recent?.key && recent.action !== 'unrelated' && (active || row.status === 'postponed')) {
    if (recent.action !== 'checking') block.append(el('div','row',tag(Notebook.choices[recent.action]), recent.reason ? hint(recent.reason) : null));
    if (row.contacts.length) {
      const advice = contactAdvice(row,recent.action,null,recent.key);
      const checking = recent.action === 'checking';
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
    const area = contactInfo(c);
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
    area.append(actions);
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
  $('record-filter').replaceChildren(...['すべて',...queueNames].map((name,i)=>{
    const b = button(name + ' ' + groups[i].length, 'outline compact',()=>{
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
    hint('決定や約束を追加するか、前回保存したJSONを読み込めます。'),button('JSONを読み込む','outline',openFiles,'folder')));
}

function subform(title, container, fields, values) {
  const group = el('fieldset','subform',el('legend','',title),...fields);
  group.append(button('この欄を外す','quiet remove',()=>{ group.remove(); container.dispatchEvent(new Event('input',{bubbles:true})); }));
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
  ],()=>({to:to.value.trim(),state:state.value,text:body.value,done:done.control.checked,answer:answer.value,
    thread:sameContact && !(initial.state === 'sent' && state.value === 'draft') ? initial.thread : undefined,
    reviewKey:sameContact && !(initial.state === 'sent' && state.value === 'draft') ? initial.reviewKey : undefined,
    followup:sameContact ? initial.followup : undefined}));
}

function addPromise(container, initial = {}) {
  const who = input(initial.who,'例　佐藤さん'), to = input(initial.to,'例　営業');
  const what = input(initial.what,'例　公開可否を連絡する',2);
  what.required = true;
  const due = input(initial.due,'例　4月8日 15時。未定なら空欄');
  const condition = input(initial.condition,'例　復旧を確認後');
  const done = box('この約束は完了',initial.done);
  const mine = box('自分が返す約束に表示',initial.mine ?? true);
  return subform('約束',container,[
    field('何をするか（必須）',what),el('div','pair',field('誰が',who),field('誰に',to)),
    el('div','pair',dueField('いつまでに',due),field('条件',condition)),el('div','row',mine.label,done.label)
  ],()=>({who:who.value,to:to.value,what:what.value,due:due.value,condition:condition.value,done:done.control.checked,mine:mine.control.checked}));
}

// Optional fields are explicit. Starting an editor never saves the text or changes delivery status.
function openEditor({row, seed = {}, reply = '', source = '', action = 'edited', onSave} = {}) {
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
  track.control.onchange = trackingOptions;
  trackingOptions();
  const keep = box(r.source ? '受け取った文章を残す（外すと同じ原文を履歴からも除きます）' : '受け取った文章を根拠として残す',!!r.source && !replacing);
  const original = replacing ? '' : r.source || source;
  const contacts = el('div','subforms'), promises = el('div','subforms');
  const inner = el('div','modal-body');
  function addLine(type, initial) {
    const group = type === 'contact' ? addContact(contacts,initial) : addPromise(promises,initial);
    modified = true;
    group.querySelector('textarea,input').focus();
  }
  if (closing) {
    inner.append(el('p','preserve',row.content),hint('この決定の見直しを止めます。連絡の記録、約束、以前の判断は残ります。'),field('理由',change));
  } else {
    inner.append(hint('必要な欄だけ入力してください。次回使うには「保存・読込」からJSONを書き出します。'));
    if (reply) inner.append(el('div','note',el('strong','','今の返信案を使う'),el('p','preserve',short(reply,120)),
      el('div','row',
        button('約束に使う','outline compact',()=>addLine('promise',{what:reply,mine:true})),
        button('連絡文に使う','outline compact',()=>addLine('contact',{text:reply})),
        button('決定に使う','outline compact',async ()=>{
          if (content.value && !await ask('決定の欄を置き換えますか？', '編集中の決定を返信案に置き換えます。','置き換える',true)) return;
          content.value = reply;
          modified = true;
          content.focus();
        }))));
    inner.append(field('案件名',project), field(replacing ? '新しい決定' : '決定したこと',content),
      field('前提・条件',assumption),el('div','pair',field('決定の理由',reason),field('根拠のメモ',evidence)));
    if (original) inner.append(keep.label,summary('受け取った文章を確認',el('p','preserve',original)));
    inner.append(el('div','note',track.label,field('見直し期限（当日を含む）',until),trackingHint));
    for (const c of r.contacts || []) addContact(contacts,c);
    for (const p of r.promises || []) addPromise(promises,p);
    inner.append(el('h3','','相手ごとの連絡'),hint('「送信確認済み」は実際の送信を確かめた場合だけ選びます。'),
      contacts,button('連絡先を追加','outline compact',()=>addLine('contact',{}),'add'),
      el('h3','','約束'),promises,button('約束を追加','outline compact',()=>addLine('promise',{}),'add'));
    if (row) inner.append(field('変更理由',change),hint(inactive ? '以前の記録は履歴に残ります。この編集で追跡は再開しません。'
      : '以前の記録は履歴に残ります。決定や前提を書き換えると、置き換え後の決定として新たに照合します。'));
  }
  const close = async () => {
    if (!modified || await ask('編集をやめますか？','この画面の変更は記録されません。','編集をやめる',true)) modal.close();
  };
  const submit = el('button',closing ? 'danger' : 'primary',closing ? title : row ? '変更を記録' : 'このタブに記録');
  submit.type = 'submit';
  const footer = el('div','modal-bottom',problem,el('div','row end',button('キャンセル','quiet',close),submit));
  form.append(modalHeader(title,'edit-title',close),inner,footer);
  form.oninput = () => {modified = true; problem.replaceChildren();};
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
      const changed = row && !closing && !inactive && (row.content !== content.value.trim() || row.assumption !== assumption.value.trim());
      const saved = row ? Notebook.edit(row,inputRow,changed ? 'replaced' : action,change.value,
        !closing && !replacing && !keep.control.checked) : Notebook.create(inputRow);
      Notebook.ensureFits(saved);
      if (hasReviewEdits() && !await allowReviewReset()) return;
      modal.close();
      resetComparison();
      put(saved);
      if (onSave) onSave(saved);
      else openRecord(saved.id);
      notice('このタブに記録しました。閉じる前にJSONで保存できます。');
    } catch (error) { message('edit-problem',error.message); }
  };
  modal.oncancel = e => { e.preventDefault(); close(); };
  modal.onclose = () => modal.replaceChildren();
  modal.replaceChildren(form);
  modal.showModal();
  (closing ? change : content).focus({preventScroll:true});
}
$('create-record').onclick = ()=>openEditor();
