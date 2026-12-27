// Consent applies to one unambiguous sentence and the exact evidence, in this tab only.
let accepted = [];

function acceptPromise(sentence,action = '連絡',applied = false) {
  if (!accepted.some(item=>item.sentence === sentence)) {
    accepted.unshift({source:source.value,sentence,action,applied,recordId:null,task:null});
  }
  renderCommitment();
}

function coversFinding(f) {
  return f.kind === 'promise' && accepted.some(item=>item.sentence === f.sentence);
}

function samePromise(a,b) {
  return b && ['mine','who','what','to','due','condition'].every(k=>a[k] === b[k]);
}

function renderCommitment() {
  const panel = $('commitment');
  resetOutput('commitment');
  accepted = accepted.filter(c=>c.source === source.value && Revisions.editable(draft.value,c.sentence));
  if (!accepted.length) return;
  for (const contact of accepted) {
    const row = getRow(contact.recordId);
    const task = row?.promises.find(p=>samePromise(p,contact.task));
    const state = !task ? (row ? '記録の内容が変わりました' : '約束は未記録') : task.done ? '記録済み・完了' :
      ui.dirty.has(row.id) ? 'このタブに記録済み・ファイル未保存' : '記録済み';
    const item = el('div','line-item',el('strong','',(contact.applied ? '返信案に反映済み・' : '引き受けると確認済み・') + state),
      el('p','preserve',contact.sentence + '。'));
    const actions = el('div','row');
    if (task) {
      const details = [task.what !== contact.sentence + '。' && '記録した内容　' + task.what,
        task.to && task.to + 'へ',task.due && '期限　' + task.due].filter(Boolean);
      if (details.length) item.append(hint(details.join(' ・ ')));
      actions.append(button('この1件をファイルに保存','outline compact',()=>openFiles(row.id),'down'));
    } else {
      actions.append(button('この' + contact.action + 'を約束に残す','primary compact',()=>quickPromise(contact),'book'));
    }
    if (row) actions.append(button('記録を開く','link',()=>openRecord(row.id),'book'));
    item.append(actions);
    panel.append(item);
  }
  panel.append(hint('ここでは送信しません。コピーしても、作業の完了や回答待ちにはなりません。'));
  panel.hidden = false;
}

function quickPromise(contact) {
  const modal = $('promise');
  if (!accepted.includes(contact) || modal.open) return;
  const sentence = contact.sentence.replace(/^(?:[・●○■◆※*＊\-–—]|[（(]?\d+[.．、）)])\s*/u,'');
  const what = input(sentence + '。','',2);
  const to = input('','未定なら空欄');
  const due = input('','例　4月8日 15時。未定なら空欄');
  const condition = input(sentence.match(/^(.+?確認後)[、,，]/u)?.[1] || '','任意');
  const offers = fieldOffers(what,{due,to,condition},{body:draft.value});
  const problem = el('p','feedback');
  problem.setAttribute('role','alert');
  const matches = el('div','note');
  matches.setAttribute('role','status');
  let changed = false;
  async function cancel() {
    if (!changed || await ask('記録をやめますか？','この画面での編集を破棄します。返信案は残ります。','編集を破棄する',true)) modal.close();
  }
  function values() {
    return {what:what.value.trim(),to:to.value.trim(),due:due.value.trim(),condition:condition.value.trim(),
      who:'',mine:true,done:false};
  }
  function finish(existing) {
    if (save.disabled || !modal.open || !accepted.includes(contact)) return;
    if (!what.value.trim()) {
      problem.textContent = '引き受ける内容を入力してください。';
      what.focus();
      return;
    }
    try {
      const task = values();
      const row = existing || Notebook.create({promises:[task]});
      save.disabled = true;
      if (!existing) put(row);
      contact.recordId = row.id;
      contact.task = task;
      modal.close();
      renderCommitment();
      reveal($('commitment'));
      message('input-message',existing ? '同じ内容の記録を使います。' : '「自分が返す約束」に1件追加しました。');
    } catch (error) {
      save.disabled = false;
      problem.textContent = error.message;
    }
  }
  const save = button('このタブに記録','primary',()=>finish(null),'book');
  // The same words can refer to different customers. Reuse always requires
  // an explicit choice. The normal path and either choice take two actions.
  function duplicates() {
    const task = values();
    const rows = ui.rows.filter(r=>r.promises.some(p=>!p.done && samePromise(p,task)));
    matches.hidden = !rows.length;
    matches.replaceChildren();
    save.lastChild.textContent = rows.length ? '別の約束として記録' : 'このタブに記録';
    save.className = rows.length ? 'outline' : 'primary';
    if (!rows.length) return;
    matches.append(el('strong','','同じ内容の未完了の約束があります'),
      hint('同じ用件なら既存の記録を使えます。別件なら相手や期限で区別できます。'));
    rows.forEach((row,i)=>matches.append(el('div','row spread',
      hint([row.project || '記録 ' + (i+1),timeOf(row.created)].join(' ・ ')),
      button('この記録を使う','primary compact',()=>finish(row)))));
  }
  modal.replaceChildren(modalHeader('自分が返す約束','promise-title',cancel),
    el('div','modal-body',hint('この' + contact.action + 'だけを残します。相手や期限は後から記入できます。'),
      field('引き受ける内容（必須）',what),el('div','pair',field('相手',to),dueField('期限',due)),
      field('条件',condition),offers.node,matches,hint('記録しても相手に送信されません。次回に残すにはJSONで保存してください。')),
    el('div','modal-bottom',problem,el('div','row end',button('キャンセル','quiet',cancel),save)));
  modal.oninput = ()=>{ changed = true; problem.textContent = ''; duplicates(); };
  modal.oncancel = event=>{ event.preventDefault(); cancel(); };
  modal.onclose = ()=>{ modal.replaceChildren(); modal.oninput = modal.oncancel = null; };
  duplicates();
  modal.showModal();
  what.focus({preventScroll:true});
}
