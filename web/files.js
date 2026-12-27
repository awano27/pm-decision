// Only user-initiated downloads and file-picker reads cross the tab boundary.
let exportSequence = 0;
function download(text, extension, scope) {
  const type = extension === 'json' ? 'application/json' : 'text/markdown';
  const href = URL.createObjectURL(new Blob([text],{type:type + ';charset=utf-8'}));
  const link = el('a');
  link.href = href;
  const now = new Date();
  const clock = [now.getHours(),now.getMinutes(),now.getSeconds()].map(n=>String(n).padStart(2,'0')).join('');
  const sequence = String(++exportSequence).padStart(2,'0');
  link.download = ['Kimeru',Notebook.today(now),clock,sequence,scope].join('-') + '.' + extension;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),60000);
  return link.download;
}

function exportPanel(preselectedId) {
  const panel = el('div','actions');
  const list = el('div','selections');
  const first = getRow(preselectedId);
  const records = first ? [first,...ui.rows.filter(row=>row !== first)] : ui.rows;
  const controls = records.map(row=>{
    const item = box((row.project ? short(row.project,32) + '　' : '') + short(Notebook.title(row),90),row.id === preselectedId || records.length === 1);
    const names = [...new Set([...row.contacts,...row.promises].map(c=>c.to).filter(Boolean))];
    const state = Notebook.active(row) && Notebook.pending(row).length ? '確認中' : Notebook.status(row);
    const meta = !row.content && !row.contacts.length && row.promises.length <= 3
      ? ['記録作成　' + timeOf(row.created)]
      : [timeOf(row.created),state,names.length ? '宛先　' + short(names.join('、'),70) : ''];
    item.label.lastChild.append(el('br'),el('span','muted',meta.filter(Boolean).join(' ・ ')));
    item.label.lastChild.append(...promiseOverview(row));
    item.control.value = row.id;
    list.append(item.label);
    return {row,control:item.control};
  });
  const bodyNames = {source:'原文',news:'新着',past:'過去の連絡文'};
  const all = box('すべて選択（記録だけ。連絡の文案や原文は、下で別に選びます）');
  const count = el('span','muted');
  const drafts = el('div','draft-options');
  const history = summary('');
  history.className = 'draft-history';
  const extras = {source:box('受け取った原文'),news:box('新着の文（見直しに貼り付けた新しい情報）'),past:box('過去の連絡文')};
  for (const [key,item] of Object.entries(extras)) item.control.id = 'include-' + key;
  const bodies = el('fieldset','subform body-options',el('legend','','追加する本文を選ぶ（任意）'),
    drafts,history,el('div','row',...Object.values(extras).map(item=>item.label)),
    hint('記録に原文を残していても、ファイルに入れるかは保存のたびに選びます。渡す相手や保存先に合わせるためです。'),
    hint('見直しで見つかった変更（何が、いつからいつに）は、判断と一緒にいつも入ります。新着の文は、選んだときだけ入ります。'),
    hint('過去の連絡文は送信確認済み・送信不明の文です。原文と過去の連絡文には変更前の版も含みます。'));
  const scope = el('div','note');
  scope.setAttribute('role','status');
  const summaryLine = el('span','muted');
  const preview = el('pre','preview');
  const notes = el('pre','preview-md');
  const previewPanel = summary('書き出す内容を確認',preview);
  const notesPanel = summary('Markdownを確認',notes);
  const problem = el('div','');
  problem.id = 'file-problem';
  problem.setAttribute('role','alert');
  const confirmation = el('div','');
  confirmation.setAttribute('role','status');
  const json = button('JSONを保存','primary compact',saveJSON,'down');
  const md = button('Markdownを書き出す','outline compact',()=>save('md'),'down');
  let rows = [], choices = [];

  // Rebuild the opt-ins when the record set changes. A newly selected record
  // must never inherit permission to include the previous one's private text.
  function changeRecords() {
    rows = controls.filter(item=>item.control.checked).map(item=>item.row);
    all.control.checked = rows.length === controls.length;
    all.control.indeterminate = rows.length > 0 && rows.length < controls.length;
    count.textContent = rows.length + ' / ' + controls.length + '件を選択';
    for (const {control} of Object.values(extras)) {
      control.checked = false;
      control.disabled = true;
    }
    choices = [];
    drafts.replaceChildren();
    history.open = false;
    history.replaceChildren(history.firstChild);
    function scan(row,fields,reviews,version) {
      const current = version === undefined;
      if (fields.source) extras.source.control.disabled = false;
      fields.contacts.forEach((c,index)=>{
        if (!c.text) return;
        if (c.state !== 'draft') { extras.past.control.disabled = false; return; }
        const item = box(short(c.to,48) + 'への下書き');
        item.control.value = Notebook.draftKey(row,index,version);
        const review = reviews.get(c.reviewKey);
        const parts = [rows.length > 1 && short(row.project || Notebook.title(row),26),
          review && short(review.reason || timeOf(review.at),30),
          !current && timeOf(row.history[version].at) + 'の変更前',short(c.text,56)];
        item.label.lastChild.append(el('br'),el('span','muted',parts.filter(Boolean).join(' ・ ')));
        const details = c.text.length > 56 || c.to.length > 48
          ? summary('宛先と全文を確認',el('strong','',c.to),el('p','preserve',c.text)) : null;
        (current ? drafts : history).append(el('div','',item.label,details));
        choices.push({row,to:c.to,text:c.text,current,control:item.control});
      });
    }
    for (const row of rows) {
      const current = new Map();
      for (const e of row.history) if (e.key) current.set(e.key,e);
      scan(row,row,current);
      const earlier = new Map();
      row.history.forEach((e,i)=>{
        if (e.news) extras.news.control.disabled = false;
        if (e.before) scan(row,e.before,earlier,i);
        if (e.key) earlier.set(e.key,e);
      });
    }
    const old = choices.filter(item=>!item.current).length;
    history.hidden = !old;
    history.firstChild.textContent = '変更前の下書きから選ぶ（' + old + '件）';
    drafts.hidden = !drafts.childElementCount;
    bodies.hidden = !choices.length && Object.values(extras).every(item=>item.control.disabled);
    refreshSelection();
  }
  function selectedJSON() {
    const ids = rows.map(row=>row.id);
    const options = {drafts:new Set(choices.filter(item=>item.control.checked).map(item=>item.control.value))};
    for (const [key,{control}] of Object.entries(extras)) options[key] = control.checked;
    return Notebook.dump(ui.rows,ids,options);
  }
  function markdown(text) { return Notebook.markdown(Notebook.read(text)); }
  function refreshPreviews() {
    preview.textContent = notes.textContent = '';
    if (!previewPanel.open && !notesPanel.open) return;
    try {
      const text = selectedJSON();
      if (previewPanel.open) preview.textContent = text;
      if (notesPanel.open) notes.textContent = markdown(text);
    } catch (e) {
      if (previewPanel.open) preview.textContent = e.message;
      if (notesPanel.open) notes.textContent = e.message;
    }
  }
  function omittedDrafts() { return choices.filter(item=>item.current && !item.control.checked); }
  // Download names are visible outside Kimeru. Never include entered text.
  function fileScope() {
    const selected = choices.filter(item=>item.control.checked);
    const current = selected.filter(item=>item.current).length;
    const previous = selected.length - current;
    const labels = [current && '下書き' + current + '件', previous && '旧下書き' + previous + '件',
      extras.source.control.checked && '原文', extras.news.control.checked && '新着',
      extras.past.control.checked && '過去連絡'].filter(Boolean);
    return '記録' + rows.length + '件-' + (labels.join('-') || '基本のみ');
  }
  function names(items) { return short([...new Set(items.map(item=>item.to))].join('、'),70); }
  let contents = '';
  function refreshSelection() {
    json.disabled = md.disabled = !rows.length;
    problem.replaceChildren();
    confirmation.replaceChildren();
    const omitted = omittedDrafts();
    const previous = choices.filter(item=>!item.current);
    const omittedPrevious = previous.filter(item=>!item.control.checked).length;
    const included = Object.keys(extras).filter(key=>extras[key].control.checked).map(key=>bodyNames[key]);
    const current = choices.length - previous.length;
    const selected = current - omitted.length;
    summaryLine.textContent = rows.length ? '記録' + rows.length + '件を保存' +
      (current ? ' ・ 下書き本文' + selected + '/' + current + '件' : '')
      : '保存する記録を選んでください';
    if (omitted.length) summaryLine.append(el('br'),el('strong','omitted','含めない文案・下書き ' + omitted.length + '件　' + short(names(omitted),16)));
    if (current) included.unshift('下書き' + selected + '件');
    if (previous.length > omittedPrevious) included.push('変更前の下書き' + (previous.length - omittedPrevious) + '件');
    contents = rows.length ? ['記録' + rows.length + '件',...included].join(' ・ ') : '保存する記録を選んでください。';
    scope.replaceChildren(el('strong','',contents));
    if (omitted.length) scope.append(el('p','','含めない下書き本文 ' + omitted.length + '件　' + names(omitted)));
    if (omittedPrevious) scope.append(hint('変更前の下書き本文は' + omittedPrevious + '件含めません。'));
    scope.append(hint('ファイルは平文（暗号化なし。開けば誰でも読める文字）です。決定・理由・前提・根拠・約束・宛先・状態・履歴などの基本欄に転記した文章も含みます。'));
    refreshPreviews();
  }
  // A file without the drafts looks complete until it is opened again. Ask while they are still here.
  async function saveJSON() {
    const omitted = omittedDrafts();
    if (omitted.length) {
      const answer = await askWhich('連絡の文案・下書き' + omitted.length + '件が入っていません',
        'このまま保存すると、次回開いたときに文案は「本文なし」になります。',
        [['without','含めずに保存','outline'],['with','含めて保存','primary']],
        el('ul','omitted-list',...omitted.map(({to,text})=>el('li','',el('strong','',short(to,40)),'　' + short(text,60)))));
      if (!answer || !panel.isConnected) return;
      if (answer === 'with') {
        for (const item of omitted) item.control.checked = true;
        refreshSelection();
      }
    }
    save('json');
  }
  function save(extension) {
    try {
      const text = selectedJSON();
      const savedScope = contents;
      const omitted = omittedDrafts();
      const savedRows = rows;
      const filename = download(extension === 'json' ? text : markdown(text),extension,fileScope());
      // Body consent is for exactly one file, even if this dialog stays open.
      previewPanel.open = notesPanel.open = false;
      changeRecords();
      // What the next file would hold must not read as what this one lacks.
      const next = summary('次に保存する場合の内容を見る',...scope.childNodes);
      scope.replaceChildren(next);
      summaryLine.textContent = '保存を始めました　' + savedScope;
      const name = extension === 'json' ? 'JSON' : 'Markdown';
      const result = el('div','note',el('strong','',name + 'のダウンロードを開始しました'),
        hint('保存名の候補　' + filename),el('p','',savedScope),
        omitted.length ? el('p','omitted','含めなかった下書き本文 ' + omitted.length + '件　' + names(omitted)) : null,
        bodies.hidden ? null : hint('次の書き出しに向けて本文のチェックを外しました。'));
      confirmation.append(result);
      if (extension !== 'json') {
        result.append(hint('Markdownは閲覧用です。再開する場合はJSONも保存してください。'));
        result.tabIndex = -1;
        result.focus({preventScroll:true});
        result.scrollIntoView({block:'center'});
        return;
      }
      const reminders = [];
      for (const row of savedRows) {
        const left = omitted.filter(item=>item.row === row);
        const message = left.length ? names(left) + 'への下書き本文はこのタブのみ（' + left.length + '件）' : null;
        ui.awaiting.set(row.id,message);
        if (message) reminders.push(hint(message));
      }
      refresh();
      const confirm = button('JSONの保存を確認しました','outline compact',()=>{
        confirmSaved(savedRows.map(row=>row.id));
        result.replaceChildren(el('strong','','選んだ記録の保存を確認しました。'),...reminders);
        if (unsavedSummary()) {
          result.append(hint(unsavedSummary()),button('未保存の記録を選ぶ','outline compact',()=>{
            for (const {control,row} of controls) control.checked = ui.dirty.has(row.id) && !ui.awaiting.has(row.id);
            changeRecords();
            all.control.focus();
            list.scrollIntoView({block:'center'});
          }));
        }
        result.tabIndex = -1;
        result.focus({preventScroll:true});
      },'check');
      result.append(hint('ダウンロード先でファイルを確認したら、下のボタンを押してください。'),confirm);
      confirm.focus({preventScroll:true});
      confirm.scrollIntoView({block:'center'});
    } catch (e) {
      message('file-problem',e.message);
      problem.scrollIntoView({block:'center'});
    }
  }
  all.control.onchange = ()=>{ for (const {control} of controls) control.checked = all.control.checked; changeRecords(); };
  list.onchange = changeRecords;
  bodies.onchange = refreshSelection;
  previewPanel.ontoggle = notesPanel.ontoggle = refreshPreviews;
  panel.append(el('div','row spread',all.label,count),list,
    hint('本文はファイルごとに選びます。記録を選び直すとチェックが外れます。'),
    bodies,scope,previewPanel,problem,confirmation,
    el('div','row spread',notesPanel,md),hint('JSON（ジェイソン）は、この画面で続きから再開するためのファイルです。Markdown（マークダウン）は、読むための控えです。再開には使えません。'));
  changeRecords();
  function setBusy(value) {
    panel.inert = value;
    json.disabled = value || !rows.length;
  }
  return {panel,summaryLine,json,setBusy};
}

function replacementPreview(duplicates) {
  const labels = {drafts:'現在の下書き本文',previous:'変更前の下書き本文',decisions:'判断',
    progress:'確認中の経過',promises:'約束',other:'原文・新着・過去の連絡文'};
  const totals = {};
  const section = el('div','replacement-preview');
  function counts(changes) {
    const list = el('dl','change-counts');
    for (const [key,{before,after,removed}] of Object.entries(changes)) {
      if (!before && !after) continue;
      const value = el('dd','',before + '件 → ' + after + '件');
      if (removed) value.append(el('strong','missing-count','残らない分 ' + removed + '件'));
      list.append(el('dt','',labels[key]),value);
    }
    return list;
  }
  const updates = summary('記録ごとの更新日時と内訳');
  for (const [i,{current,incoming}] of duplicates.entries()) {
    const diff = Notebook.replacementChanges(current,incoming);
    for (const [key,item] of Object.entries(diff)) {
      const sum = totals[key] ??= {before:0,after:0,removed:0};
      for (const field of ['before','after','removed']) sum[field] += item[field];
    }
    const latest = row=>new Date(row.history.at(-1)?.at || row.created).toLocaleString('ja-JP',
      {year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
    const dates = el('div','change-dates',el('strong','','記録の最終更新'),
      hint('このタブ　' + latest(current)),hint('ファイル　' + latest(incoming)));
    if (duplicates.length === 1) section.append(dates);
    else updates.append(el('div','line-item',el('strong','','記録 ' + (i+1) +
      (current.project ? '　' + short(current.project,24) : '')),dates,counts(diff)));
  }
  section.prepend(el('strong','','このタブ → 読み込むファイル'),counts(totals));
  if (Object.values(totals).some(item=>item.removed)) {
    section.append(hint('「残らない分」は、同じ欄に同じ内容で残らない件数です。変更された文案や理由も含みます。'));
  }
  if (duplicates.length > 1) section.append(updates);
  return section;
}

function openFiles(preselectedId) {
  const modal = $('data');
  const inner = el('div','modal-body');
  const quick = typeof preselectedId === 'string' && getRow(preselectedId);
  const picker = el('input');
  picker.type = 'file';
  picker.accept = '.json,application/json';
  picker.id = 'file-input';
  const readStatus = el('div','');
  readStatus.setAttribute('role','status');
  function close() { modal.close(); }
  const output = ui.rows.length ? exportPanel(preselectedId) : null;
  const footer = el('div','modal-bottom row ' + (output ? 'spread' : 'end'),output?.summaryLine,
    el('div','row',output?.json,button('閉じる','outline compact',close)));
  const load = [el('h3','','前回の続きから始める'),field('KimeruのJSONを読み込む（8 MBまで）',picker),readStatus,
    hint('この画面で保存したファイル（JSON）だけを読み込めます。コマンドで使うKimeruの記録は読み込めません。')];
  // Someone with unsaved records came to save them.
  const saveFirst = quick || ui.dirty.size > 0;
  if (!saveFirst) inner.append(...load);
  picker.onchange = async ()=>{
    const file = picker.files[0];
    if (!file) return;
    picker.disabled = true;
    erase.disabled = true;
    output?.setBusy(true);
    try {
      if (file.size > Notebook.maxBytes) throw new Error('8 MB以下のファイルを選んでください。');
      let text;
      try { text = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer()); }
      catch { throw new Error('ファイルを読み取れません。端末に保存したKimeruのJSONを選び直してください。'); }
      const records = Notebook.read(text);
      if (!modal.open || !picker.isConnected) return;
      const byId = new Map(ui.rows.map(row=>[row.id,row]));
      const overlap = records.filter(r=>byId.has(r.id)).map(incoming=>({current:byId.get(incoming.id),incoming}));
      if (overlap.length && !await ask('同じ記録が' + overlap.length + '件あります',
        '同じ記録はこのタブの変更も含めて、ファイルの内容に置き換わります。ほかの記録は残ります。',
        '置き換えて読み込む',true,replacementPreview(overlap))) return;
      if (!await allowReviewReset() || !modal.open || !picker.isConnected) return;
      const ids = new Set(records.map(r=>r.id));
      ui.rows = [...records,...ui.rows.filter(r=>!ids.has(r.id))];
      for (const id of ids) {
        ui.dirty.delete(id);
        ui.tabOnly.delete(id);
        ui.awaiting.delete(id);
      }
      resetComparison();
      refresh();
      if (!past.value.trim() && !news.value.trim()) updateTargets('all');
      close();
      ui.filter = 0;
      go('records');
      notice(records.length + '件の記録を読み込みました。');
    } catch (e) { readStatus.replaceChildren(el('p','feedback',e.message)); }
    finally {
      picker.disabled = erase.disabled = false;
      picker.value = '';
      output?.setBusy(false);
    }
  };
  inner.append(el('h3','','次回に残す記録を選ぶ'));
  if (!ui.rows.length) inner.append(hint('書き出せる記録はありません。「決定・約束を記録」から必要な内容を追加してください。'));
  else inner.append(output.panel);
  if (saveFirst) inner.append(...load);
  inner.append(hint('ファイルはブラウザのダウンロード先に残ります。削除するには保存先とごみ箱を確認してください。'));
  const erase = button('このタブの入力・記録を全消去','link remove', async()=>{
    if (!await ask('このタブの内容を消去しますか？','入力中の文章とすべての記録が消えます。すでに書き出したファイルは残ります。','全消去する',true)) return;
    ui.rows = [];
    ui.dirty.clear();
    ui.tabOnly.clear();
    ui.awaiting.clear();
    ui.keptDates.clear();
    ui.sample = null;
    ui.filter = 0;
    past.value = news.value = source.value = draft.value = '';
    $('sample-contacts').replaceChildren();
    $('record-list').replaceChildren();
    resetReply(true);
    resetComparison();
    refresh();
    close();
    go('reply');
    notice('このタブの入力と記録を消去しました。');
  });
  inner.append(el('div','row',erase));
  modal.replaceChildren(modalHeader('保存・読込','data-title',close),inner,footer);
  modal.onclose = ()=>modal.replaceChildren();
  modal.showModal();
  modal.scrollTop = 0;
}
$('files').onclick = $('open-data').onclick = openFiles;
