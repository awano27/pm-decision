const past = $('past'), news = $('news'), target = $('target');
let comparisonId = 0;
function resetComparison() {
  comparisonId++;
  resetOutput('comparison');
  $('review-message').replaceChildren();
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
    left.append(hint('連絡先 ' + row.contacts.length + '件' + (row.until ? ' ・ ' + row.until + 'まで' : '')));
  }
}

function compareRecord(row) {
  resetComparison();
  updateTargets(row.id);
  go('review');
  news.focus();
}

function contactAdvice(row, action, edits = null) {
  const group = el('div','advice');
  if (action === 'unrelated') {
    group.append(hint('別件として扱います。今回の情報による連絡の変更はありません。'));
    return group;
  }
  if (!row.contacts.length) {
    group.append(hint('連絡先が未記録です。実際に連絡した相手と下書きの宛先を追加すると、相手別の案が出ます。'));
    return group;
  }
  for (const {contact:c,index,saved} of Notebook.outreach(row)) {
    const guide = Notebook.instructions(c,action,row,saved);
    const section = el('div','advice-item', el('div','row',el('h4','',c.to),
      tag(Notebook.states[c.state],c.state === 'unknown' ? 'warn' : 'neutral'),
      c.done ? tag('前回の作業完了','neutral') : null), el('strong','',guide.label),hint(guide.hint));
    if (c.text) section.append(summary('元の連絡文',el('p','preserve',c.text)));
    if (saved) section.append(summary('前回の下書き',el('p','preserve',saved.text || '文面は保存されていません。')));
    if (guide.text) {
      const proposal = input(guide.text,'',3);
      const output = el('span','muted');
      output.setAttribute('role','status');
      section.append(field(c.to + 'への文案',proposal),
        el('div','row spread',output,button('文案をコピー','outline compact',()=>copyText(proposal,output),'copy')));
      if (edits) {
        const save = box(c.state === 'sent' && !saved ? '別の下書きとして残す' : '元の下書きを更新する');
        section.append(save.label);
        edits.set(index,{save:save.control,proposal});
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
  const card = el('article','sheet result review-result',
    el('div','row',tag(previous ? '確認を再開' : '見直し候補','warn'),
      row.project ? el('strong','',row.project) : null, manual ? tag('未記録','neutral') : null),
    el('h2','preserve',short(row.content,200)));
  if (row.content.length > 200) card.append(summary('決定の全文を表示',el('p','preserve',row.content)));
  if (match?.matched) {
    card.append(el('div','pair',excerpt('決定の前提',row.assumption || row.content,[match.premise]),
      excerpt('新しい情報',text,[match.evidence],'changed')),
      el('div','note',el('strong','',match.reason),el('p','',match.impact)));
  } else {
    if (row.assumption) card.append(hint('前提　' + row.assumption));
    card.append(hint(text || '原文は保存されていません。判断前に新着を手元でご確認ください。'));
  }
  if (previous) card.append(hint('前回は「確認中」で記録しています。結論が出たら判断を選び直してください。' + (previous.reason ? '理由　' + previous.reason : '')));
  const reason = input('', '判断した理由や、次に確認すること',2);
  const choices = el('div','row choices');
  choices.setAttribute('role','group');
  choices.setAttribute('aria-label','この変更をどう扱いますか');
  const advice = el('div','');
  const alternatives = new Map();
  const error = el('p','feedback');
  error.setAttribute('role','alert');
  let selected = previous?.action || 'checking';
  const save = button(manual ? '決定と判断をこのタブに記録' : 'この判断を記録','primary',async()=>{
    const fresh = getRow(row.id);
    if (!manual && row !== fresh) { error.textContent = '記録が更新されました。もう一度比較してください。'; return; }
    if (selected === 'postponed' && !await ask('延期を決定しますか？',
      'この決定の追跡を終了し、前の内容と判断理由を残します。新しい日付は設定されません。','延期を記録')) return;
    try {
      const drafts = new Map();
      for (const [index,edit] of alternatives.get(selected).edits) {
        if (edit.save.checked) {
          if (!edit.proposal.value.trim()) { edit.proposal.focus(); throw new Error('残したい下書きを入力してください。'); }
          drafts.set(index,edit.proposal.value);
        }
      }
      const result = Notebook.judge(row,{action:selected,key,news:text,reason:reason.value},Notebook.today(),drafts);
      Notebook.ensureFits(result);
      if (manual) {
        past.value = '';
        ui.sample = null;
        $('sample-contacts').replaceChildren();
      }
      put(result);
      if (manual && Notebook.active(result)) updateTargets(result.id);
      const done = el('div','row',tag(Notebook.choices[selected]),el('strong','','このタブに記録しました'),
        button('記録を開く','link',()=>openRecord(result.id),'arrow'));
      actions.replaceChildren(done);
      if (reason.value.trim()) actions.append(hint('理由　' + reason.value.trim()));
      if (drafts.size) actions.append(hint('下書き' + drafts.size + '件を記録しました。JSONに文面を含めるには、保存時に「連絡文も含める」を選んでください。'));
      advice.querySelectorAll('.checkbox, .link, .draft-help').forEach(item=>item.remove());
      for (const area of advice.querySelectorAll('textarea')) area.readOnly = true;
      controls.remove();
      alternatives.clear();
      reveal(card);
    } catch (e) { error.textContent = e.message; }
  },'book');
  function choose(action) {
    selected = action;
    for (const b of choices.children) b.setAttribute('aria-pressed',String(b.value === action));
    save.disabled = action === previous?.action;
    if (!alternatives.has(action)) {
      const edits = new Map();
      const node = contactAdvice(row,action,action === previous?.action ? null : edits);
      alternatives.set(action,{node,edits});
    }
    const {node,edits} = alternatives.get(action);
    advice.replaceChildren(el('div','section-bar',el('h3','','相手ごとの対応案'),
      button('連絡先を編集','link',()=>rememberPast(row,text),'pencil')),node);
    if (edits.size) advice.append(el('p','muted draft-help',
      '送信はご自身で行ってください。今の選択でチェックした文案だけを、判断と一緒に下書きとして記録します。'));
    else if (action === previous?.action && row.contacts.length) advice.append(hint('「確認中」は記録済みです。ここで編集した文案はコピー用です。'));
  }
  for (const [key,label] of Object.entries(Notebook.choices)) {
    const buttonEl = button(label,'outline',()=>choose(key));
    buttonEl.value = key;
    choices.append(buttonEl);
  }
  const actions = el('div','actions',el('h3','','この変更をどう扱いますか？'),choices,
    field('判断の理由（任意）',reason));
  const controls = el('div','actions',
    manual ? hint('記録すると、決定と表示中の連絡先をこのタブで追跡します。期限は記録一覧から設定できます。') : null,
    el('div','row end',save),error);
  card.tabIndex = -1;
  card.append(actions,advice,controls);
  choose(selected);
  return card;
}

async function resumeReview(row,e,supplied = '') {
  const text = supplied || e.news;
  if (news.value.trim() && news.value.trim() !== text && !await ask('確認中の新着に切り替えますか？',
    '入力中の新着を閉じて、以前の判断を開きます。','切り替える')) return;
  resetComparison();
  updateTargets(row.id);
  go('review');
  news.value = text;
  $('comparison').append(reviewCard(row, text ? PremiseCheck.compare(row,text) : null,text,e.key,e));
  reveal($('comparison'),true);
}

async function compare() {
  resetComparison();
  const epoch = comparisonId, text = news.value.trim();
  const manual = target.value === 'manual';
  if (manual && !past.value.trim()) { message('review-message','過去の決定を入力してください。',past); return; }
  if (!text) { message('review-message','新しい情報を入力してください。',news); return; }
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

target.onchange = ()=>{ resetComparison(); showTarget(); };
$('compare').onclick = compare;
$('add-past').onclick = ()=>rememberPast(null,news.value.trim());
for (const n of [past,news]) n.addEventListener('input',()=>{
  resetComparison();
  if (n === past && ui.sample) {
    ui.sample = null;
    $('sample-contacts').replaceChildren();
    showTarget();
    message('review-message','決定が編集されたため、架空の連絡先を外しました。');
  }
});
$('review-clear').onclick = ()=>{
  resetComparison();
  past.value = news.value = '';
  ui.sample = null;
  $('sample-contacts').replaceChildren();
  showTarget();
  (target.value === 'manual' ? past : news).focus();
};
$('review-sample').onclick = async ()=>{
  if (!await confirmExample(past.value || news.value)) return;
  past.value = 'QA環境が水曜中に復旧し、木曜に終日テストできれば金曜午前に公開する';
  news.value = 'QA環境の復旧は木曜夕方に延期されます';
  ui.sample = Notebook.create({project:'架空の案件',content:past.value,tracked:true,
    reason:'公開前に終日テストが必要',assumption:'QA環境が水曜中に復旧し、木曜に終日テストできる',evidence:'月曜の打ち合わせ',
    contacts:[
      {to:'営業',text:'金曜午前に公開予定。木曜のテスト結果で確定',state:'sent',done:true,answer:'none'},
      {to:'サポート',text:'金曜午前の公開に合わせてヘルプ記事を更新してください',state:'draft',done:false,answer:'none'}
    ]});
  $('sample-contacts').replaceChildren(summary('架空の連絡履歴　営業は送信済み・サポートは下書き', ...ui.sample.contacts.map(contactInfo)));
  updateTargets('manual');
  compare();
};
