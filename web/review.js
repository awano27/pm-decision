const past = $('past'), news = $('news'), target = $('target');
let comparisonId = 0;
let reviewInputs = null;
function hasReviewEdits() {
  return !!$('comparison').querySelector('[data-edited]');
}
async function allowReviewReset() {
  return !hasReviewEdits() || ask('未記録の編集を破棄しますか？',
    '編集中の判断、経過、文案はまだ記録されていません。続けるにはキャンセルして、必要な編集をこのタブに記録してください。',
    '編集を破棄して進む',true);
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
  }
}

async function compareRecord(row) {
  if (!await allowReviewReset()) return;
  resetComparison();
  updateTargets(row.id);
  go('review');
  news.focus();
}

function contactAdvice(row, action, edits = null, key) {
  const group = el('div','advice');
  if (action === 'unrelated') {
    group.append(hint('別件として扱います。今回の情報による連絡の変更はありません。'));
    return group;
  }
  if (!row.contacts.length) {
    group.append(hint('連絡先が未記録です。実際に連絡した相手と下書きの宛先を追加すると、相手別の案が出ます。'));
    return group;
  }
  for (const {contact:c,index,saved,separate} of Notebook.outreach(row,key)) {
    const guide = Notebook.instructions(c,action,row,saved);
    const section = el('div','advice-item', el('div','row',el('h4','',c.to),
      tag((c.state === 'sent' ? '元の連絡は' : '') + Notebook.states[c.state],c.state === 'unknown' ? 'warn' : 'neutral'),
      c.done ? tag('前回の作業完了','neutral') : null), el('strong','',guide.label),hint(guide.hint));
    if (c.text) section.append(summary('元の連絡文',el('p','preserve',c.text)));
    const previousDraft = saved || (c.state === 'draft' && !separate ? c : null);
    if (separate) section.append(hint('ほかの新着に対する下書きは変更せず、今回の文案を別に残せます。'));
    if (saved?.text) section.append(summary('前回の下書き（未送信）',el('p','preserve',saved.text)));
    if (previousDraft && !previousDraft.text) {
      section.append(el('div','note',el('strong','','下書きは本文なし'),
        el('p','',guide.text ? '以下は新しい例文です。前回の文案は復元されていません。' : '前回の文案は復元されていません。')));
    }
    if (guide.text || previousDraft) {
      const proposal = input(guide.text,'',3);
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
        const save = box(separate || (c.state === 'sent' && !saved) ? '別の下書きとして残す' : '元の下書きを更新する');
        section.append(save.label);
        const original = previousDraft?.text.replace(/\r\n?/g,'\n');
        edits.set(index,{save:save.control,proposal,initial:proposal.value,original,section});
      }
    }
    group.append(section);
  }
  return group;
}

function rememberPast(row, text) {
  const seed = row || ui.sample || {content:past.value.trim(),tracked:true};
  const existing = getRow(seed.id);
  openEditor({row:existing,seed,onSave:saved=>{
    if (!existing) {
      past.value = '';
      ui.sample = null;
      $('sample-contacts').replaceChildren();
    }
    if (Notebook.active(saved)) {
      updateTargets(saved.id);
      go('review');
      if (text && news.value.trim() === text) compare();
      else news.focus();
    } else openRecord(saved.id);
  }});
}

function reviewCard(row, match, text, key, previous = null) {
  const manual = !getRow(row.id);
  const project = row.project ? el('strong','',row.project) : null;
  const status = el('div','row review-status',tag(previous ? '確認を再開' : '見直し候補','warn'),
    project, manual ? tag('未記録','neutral') : null);
  const card = el('article','sheet result review-result',status,
    el('h2','preserve',short(row.content,200)));
  if (row.content.length > 200) card.append(summary('決定の全文を表示',el('p','preserve',row.content)));
  if (match?.matched) {
    const pair = el('div','pair',excerpt('決定の前提',row.assumption || row.content,[match.premise]),
      excerpt('新しい情報',text,[match.evidence],'changed'));
    const impact = el('div','note',el('strong','',match.reason),el('p','',match.impact));
    if (previous) card.append(summary('前提と新着を見比べる',el('div','actions',pair,impact)));
    else card.append(pair,impact);
  } else {
    if (row.assumption) card.append(hint('前提　' + row.assumption));
    card.append(hint(text || '原文は保存されていません。判断前に新着を手元でご確認ください。'));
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
  const choices = el('div','row choices');
  choices.setAttribute('role','group');
  choices.setAttribute('aria-label','この変更をどう扱いますか');
  const advice = el('div','');
  const alternatives = new Map();
  const error = el('p','feedback');
  error.setAttribute('role','alert');
  let selected = previous?.action || 'checking';
  const progressHint = hint('');
  const continuing = () => previous?.action === selected;
  function updateEdits() {
    const changedReason = !!reason.value.trim() && (!continuing() || reason.value.trim() !== previous.reason);
    let changedDrafts = 0, changedText = false;
    for (const [action,{edits}] of alternatives) {
      for (const {save,proposal,initial,original} of edits.values()) {
        if (proposal.value !== initial || (save.checked && proposal.value !== original)) changedText = true;
        if (action === selected && save.checked && proposal.value !== original) changedDrafts++;
      }
    }
    card.toggleAttribute('data-edited',changedReason || changedText || selected !== (previous?.action || 'checking'));
    save.disabled = continuing() && !changedReason && !changedDrafts;
    progressHint.hidden = !continuing();
    if (!continuing()) return;
    if (!alternatives.get(selected).edits.size) progressHint.textContent = '「確認中」のまま経過を追記できます。';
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
      if (selected === 'postponed' && !await ask('延期を決定しますか？',
        'この決定の追跡を終了し、前の内容と判断理由を残します。新しい日付は設定されません。','延期を記録')) return;
      const result = Notebook.judge(row,{action:selected,key,news:text,reason:reason.value,progress:continuing()},Notebook.today(),drafts);
      if (result === row) { updateEdits(); return; }
      Notebook.ensureFits(result);
      if (manual) {
        past.value = '';
        ui.sample = null;
        $('sample-contacts').replaceChildren();
      }
      put(result);
      status.replaceChildren(tag(Notebook.choices[selected]),tag('このタブに記録済み','neutral'));
      if (project) status.append(project);
      if (manual && Notebook.active(result)) updateTargets(result.id);
      card.removeAttribute('data-edited');
      const done = el('div','row',tag(Notebook.choices[selected]),el('strong','',continuing() ? '経過をこのタブに追記しました' : 'このタブに記録しました'),
        button('この1件をファイルに保存','outline compact',()=>openFiles(result.id),'folder'),
        button('記録を開く','link',()=>openRecord(result.id),'arrow'));
      done.tabIndex = -1;
      actions.replaceChildren(done);
      if (reason.value.trim()) actions.append(hint((continuing() ? '経過　' : '理由　') + reason.value.trim()));
      if (drafts.size) actions.append(hint('下書き' + drafts.size + '件を記録しました。次回も文案を使うには、保存画面で残したい下書きを選び、JSONを保存してください。'));
      advice.querySelectorAll('.checkbox, .link, .draft-help').forEach(item=>item.remove());
      for (const [index,{proposal,original,section}] of alternatives.get(selected).edits) {
        proposal.readOnly = true;
        if (drafts.has(index) || proposal.value === original) section.append(tag('下書きに記録済み・未送信'));
        else section.append(hint('この文案はコピー用です。下書きには記録していません。'));
      }
      controls.remove();
      alternatives.clear();
      reveal(done,true);
    } catch (e) { error.textContent = e.message; }
  },'book');
  function choose(action) {
    selected = action;
    for (const b of choices.children) b.setAttribute('aria-pressed',String(b.value === action));
    save.replaceChildren(icon('book'),continuing() ? '確認中の経過を追記' : manual ? '決定と判断をこのタブに記録' : 'この判断を記録');
    error.textContent = '';
    if (!alternatives.has(action)) {
      const edits = new Map();
      const node = contactAdvice(row,action,edits,key);
      alternatives.set(action,{node,edits});
    }
    const {node,edits} = alternatives.get(action);
    advice.replaceChildren(el('div','section-bar',el('h3','','相手ごとの対応案'),
      button('連絡先を編集','link',()=>rememberPast(row,text),'pencil')),node);
    if (edits.size) advice.append(el('p','muted draft-help',
      '送信はご自身で行ってください。今の選択でチェックした文案だけを、判断と一緒に下書きとして記録します。'));
    if (continuing()) {
      actions.after(controls);
      if (edits.size) advice.append(button('記録の確認へ','link',()=>reveal(controls,true)));
    } else advice.after(controls);
    updateEdits();
  }
  for (const [key,label] of Object.entries(Notebook.choices)) {
    const buttonEl = button(label,'outline',()=>choose(key));
    buttonEl.value = key;
    choices.append(buttonEl);
  }
  const actions = el('div','actions',el('h3','','この変更をどう扱いますか？'),choices,
    field(previous ? '判断の理由・経過（任意）' : '判断の理由（任意）',reason));
  const controls = el('div','actions',
    manual ? hint('記録すると、決定と表示中の連絡先をこのタブで追跡します。期限は記録一覧から設定できます。') : null,
    progressHint,el('div','row end',save),error);
  controls.tabIndex = -1;
  reason.oninput = advice.oninput = updateEdits;
  card.tabIndex = -1;
  card.append(actions,advice,controls);
  choose(selected);
  return card;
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
  $('comparison').append(reviewCard(row, text ? PremiseCheck.compare(row,text) : null,text,e.key,e));
  reveal($('comparison'),true);
}

async function compare() {
  if (!await allowReviewReset()) return;
  resetComparison();
  const epoch = comparisonId, text = news.value.trim();
  const manual = target.value === 'manual';
  if (manual && !past.value.trim()) { message('review-message','過去の決定を入力してください。',past); return; }
  if (!text) { message('review-message','新しい情報を入力してください。',news); return; }
  rememberInputs();
  const rows = manual ? [ui.sample || Notebook.create({content:past.value.trim(),tracked:true})]
    : ui.rows.filter(r=>Notebook.active(r) && (target.value === 'all' || target.value === r.id));
  const out = $('comparison');
  const cards = [], skipped = [];
  let explanation = '';
  try {
    for (const row of rows) {
      const match = PremiseCheck.compare(row,text);
      explanation = match.reason;
      if (!match.matched) continue;
      const key = await Notebook.key(row,text);
      if (epoch !== comparisonId) return;
      const previous = Notebook.seen(row,key);
      if (previous) {
        skipped.push(el('div','row',hint('記録済み（' + Notebook.choices[previous.action] + '）　' + short(row.content)),
          previous.action === 'checking' ? button('判断を続ける','link',()=>resumeReview(row,previous,text)) : button('記録を開く','link',()=>openRecord(row.id))));
        continue;
      }
      cards.push(reviewCard(row,match,text,key));
    }
    if (!cards.length && !skipped.length) {
      out.append(el('div','sheet result',el('h2','','未確認　見直し候補は見つかりませんでした'),
        hint(!rows.length ? '追跡中の決定がありません。' : rows.length === 1 ? explanation : '対象と日程の変化を確認できませんでした。'),
        hint('関係がないとは限りません。前提と新着の内容を直接ご確認ください。')));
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
