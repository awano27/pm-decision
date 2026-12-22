// Only user-initiated downloads and file-picker reads cross the tab boundary.
function download(text, extension) {
  const type = extension === 'json' ? 'application/json' : 'text/markdown';
  const href = URL.createObjectURL(new Blob([text],{type:type + ';charset=utf-8'}));
  const link = el('a');
  link.href = href;
  link.download = 'Kimeru-' + Notebook.today() + '.' + extension;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),60000);
}

function openFiles() {
  const modal = $('data');
  const inner = el('div','modal-body');
  const picker = el('input');
  picker.type = 'file';
  picker.accept = '.json,application/json';
  picker.id = 'file-input';
  const problem = el('div','');
  problem.id = 'file-problem';
  problem.setAttribute('role','alert');
  const readStatus = el('div','');
  readStatus.setAttribute('role','status');
  function close() { modal.close(); }
  inner.append(el('p','note','このタブだけで作業できます。書き出したファイルはブラウザのダウンロード先に平文で残ります。削除するには保存先とごみ箱を確認してください。'),
    el('h3','','前回の続きから始める'),field('KimeruのJSONを読み込む（8 MBまで）',picker),readStatus,
    hint('この画面で書き出したJSONが対象です。CLIの業務記録は読み込みません。'));
  picker.onchange = async ()=>{
    const file = picker.files[0];
    if (!file) return;
    picker.disabled = true;
    erase.disabled = true;
    const previous = Array.from(modal.querySelectorAll('.call button:not(:disabled)'));
    for (const b of previous) b.disabled = true;
    try {
      if (file.size > Notebook.maxBytes) throw new Error('8 MB以下のファイルを選んでください。');
      const records = Notebook.read(await file.text());
      if (!modal.open || !picker.isConnected) return;
      const overlap = records.filter(r=>getRow(r.id));
      if (overlap.length && !await ask('同じ記録が' + overlap.length + '件あります',
        '同じ記録はこのタブの変更も含めて、ファイルの内容に置き換わります。ほかの記録は残ります。','置き換えて読み込む',true)) return;
      if (!modal.open || !picker.isConnected) return;
      const ids = new Set(records.map(r=>r.id));
      ui.rows = [...records,...ui.rows.filter(r=>!ids.has(r.id))];
      for (const id of ids) ui.dirty.delete(id);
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
      for (const b of previous) b.disabled = false;
    }
  };
  inner.append(el('h3','','次回に残す記録を選ぶ'));
  if (!ui.rows.length) inner.append(hint('書き出せる記録はありません。「決定・約束を記録」から必要な内容を追加してください。'));
  else {
    const list = el('div','selections');
    const controls = ui.rows.map(r=>{
      const item = box((r.project ? short(r.project,32) + '　' : '') + short(Notebook.title(r),90));
      const names = [...new Set([...r.contacts,...r.promises].map(item=>item.to).filter(Boolean))];
      const meta = [timeOf(r.created),Notebook.status(r),names.length ? '宛先　' + short(names.join('、'),70) : ''];
      item.label.lastChild.append(el('br'),el('span','muted',meta.filter(Boolean).join(' ・ ')));
      item.control.value = r.id;
      list.append(item.label);
      return item.control;
    });
    const all = box('すべて選択');
    const full = box('受け取った原文・新着・相手別の連絡文も含める');
    const count = el('span','muted');
    const preview = el('pre','preview');
    const previewPanel = summary('書き出す内容を確認',preview);
    function selected() { return controls.filter(c=>c.checked).map(c=>c.value); }
    function makeText() { return Notebook.dump(ui.rows,selected(),full.control.checked); }
    function refreshSelection() {
      const n = selected().length;
      all.control.checked = n === controls.length;
      all.control.indeterminate = n > 0 && n < controls.length;
      count.textContent = n + ' / ' + controls.length + '件を選択';
      json.disabled = md.disabled = !n || picker.disabled;
      problem.replaceChildren();
      if (previewPanel.open) {
        try { preview.textContent = n ? makeText() : '書き出したい記録を選択してください。'; }
        catch (e) { preview.textContent = e.message; }
      } else preview.replaceChildren();
    }
    function save(extension) {
      try {
        const text = makeText();
        download(extension === 'json' ? text : Notebook.markdown(Notebook.read(text)),extension);
        problem.replaceChildren(el('p','muted','ダウンロード先を確認してください。' +
          (extension === 'md' ? '再開するにはJSONも保存してください。' : '次回はこのJSONを読み込めます。')));
        if (extension === 'json' && selected().some(id=>ui.dirty.has(id))) {
          const ids = selected();
          const confirm = button('JSONの保存を確認しました','outline compact',()=>{
            for (const id of ids) ui.dirty.delete(id);
            refresh();
            problem.replaceChildren(hint('選んだ記録の未保存表示を解除しました。'));
          },'check');
          problem.append(confirm);
          confirm.focus();
        }
      } catch (e) { message('file-problem',e.message); }
    }
    const json = button('JSONを保存','primary',()=>save('json'),'down');
    const md = button('Markdownを書き出す','outline',()=>save('md'),'down');
    all.control.onchange = ()=>{ for (const c of controls) c.checked = all.control.checked; refreshSelection(); };
    list.onchange = full.control.onchange = previewPanel.ontoggle = refreshSelection;
    inner.append(el('div','row spread',all.label,count),list,full.label,
      hint('選択した決定・理由・前提・根拠メモ、宛先、送信状況、約束、変更履歴と照合用の識別値が入ります。これらの欄に転記した文章も残ります。下書きの本文は「連絡文も含める」を選んだ場合に限り残ります。'),
      previewPanel,el('div','row call',json,md),problem);
    refreshSelection();
  }
  const erase = button('このタブの入力・記録を全消去','link remove', async()=>{
    if (!await ask('このタブの内容を消去しますか？','入力中の文章とすべての記録が消えます。すでに書き出したファイルは残ります。','全消去する',true)) return;
    ui.rows = [];
    ui.dirty.clear();
    ui.sample = null;
    ui.filter = 0;
    past.value = news.value = source.value = draft.value = '';
    $('sample-contacts').replaceChildren();
    $('record-list').replaceChildren();
    resetReply();
    resetComparison();
    refresh();
    close();
    go('reply');
    notice('このタブの入力と記録を消去しました。');
  });
  modal.replaceChildren(modalHeader('保存・読込','data-title',close),inner,el('div','modal-bottom row spread',erase,button('閉じる','outline compact',close)));
  modal.onclose = ()=>modal.replaceChildren();
  modal.showModal();
}
$('files').onclick = $('open-data').onclick = openFiles;
