const source = $('source');
const draft = $('draft');
let revisions = [], personal = null, editStart = null;

function resetReply(clear = false) {
  if (clear) {
    revisions = [];
    editStart = null;
    personal = null;
    accepted = [];
  }
  $('sample').hidden = !!personal;
  $('clear').hidden = !!personal;
  $('own').hidden = !personal;
  $('own').textContent = personal?.source || personal?.draft ? '自分の文に戻る' : '自分の文で試す';
  $('undo').hidden = !revisions.length;
  $('copy').disabled = !draft.value.trim();
  $('remember').hidden = false;
  $('input-message').replaceChildren();
  $('remaining').replaceChildren();
  resetOutput('result');
  renderCommitment();
}

function snapshot(applied = false) {
  // Share the consent object so that a record explicitly saved after applying
  // this sentence can be found later. No snapshot creates a record.
  return {text:draft.value,contacts:accepted.slice(),applied};
}

function recordedContacts(entry) {
  return entry.contacts.filter(c=>c.recordId && c.source === source.value &&
    getRow(c.recordId)?.promises.some(p=>samePromise(p,c.task)));
}

function keepRevision(entry = snapshot()) {
  // Always keep the original. Show the most recent version first, even if it
  // was restored from an older one and has since been used again.
  if (entry.text === revisions.at(-1)?.text) {
    revisions[revisions.length - 1] = entry;
    return;
  }
  const previous = revisions.findIndex((r,i)=>i > 0 && r.text === entry.text);
  if (previous > 0) revisions.splice(previous,1);
  if (revisions.length >= 12) revisions.splice(1,1);
  revisions.push(entry);
}

function onDraftInput(event) {
  // Capture only the start of a manual change, not each IME keystroke.
  if (editStart && draft.value !== editStart.text) {
    keepRevision(editStart);
    editStart = null;
  }
  if (event.inputType === 'historyUndo' || event.inputType === 'historyRedo') {
    const restored = revisions.findLast(r=>r.text === draft.value);
    if (restored) {
      const links = recordedContacts(restored);
      accepted = [...links,...accepted.filter(c=>!links.some(link=>link.sentence === c.sentence))];
    }
  }
  resetReply();
}

function compareDrafts() {
  if (!revisions.length) return;
  const modal = $('restore');
  const choices = el('select');
  // The complete text is shown below. Long native option labels can widen
  // the entire dialog on small WebKit screens.
  for (let i = revisions.length - 1; i >= 0; --i) {
    const entry = revisions[i];
    const label = entry.applied ? '手編集前の返信案 ' + (i + 1) : i === 0 ? '最初の返信案'
      : i === revisions.length - 1 ? '直前の返信案' : '以前の案 ' + i;
    choices.add(new Option(label,String(i)));
  }
  // Keep the before/after comparison of a suggested edit available by default.
  // Once the user has recorded it, prefer the draft that matches that record.
  const latest = revisions.at(-1);
  if (latest.text === draft.value || (latest.applied && !recordedContacts(latest).length)) {
    const earlier = revisions.findLastIndex((r,i)=>i < revisions.length - 1 && r.text !== draft.value);
    if (earlier >= 0) choices.value = String(earlier);
  }
  const before = el('p','preserve');
  const restore = button('この原稿に戻す','primary',()=>{
    const original = revisions[Number(choices.value)];
    keepRevision();
    draft.value = original.text;
    accepted = recordedContacts(original);
    modal.close();
    resetReply();
    editStart = snapshot();
    draft.focus();
    message('input-message','返信案を戻しました。直前の文も「修正前と比較・復元」で確認できます。');
  });
  choices.onchange = ()=>{
    before.textContent = revisions[Number(choices.value)].text;
    restore.disabled = draft.value === before.textContent;
  };
  choices.onchange();
  const close = ()=>modal.close();
  modal.replaceChildren(modalHeader('修正前の原稿と比較','restore-title',close),
    el('div','modal-body',hint('戻しても今の文はこのタブで比較できます。最初の案と直近の原稿を合わせて12件まで保持します。'),
      field('戻す原稿',choices),el('div','pair',
        el('div','excerpt',el('strong','eyebrow','修正前'),before),
        el('div','excerpt changed',el('strong','eyebrow','編集中'),el('p','preserve',draft.value)))),
    el('div','modal-bottom row end',button('編集中の文を残す','outline',close),restore));
  modal.onclose = ()=>modal.replaceChildren();
  modal.showModal();
  choices.focus();
}

function editByHand(sentence) {
  const range = Revisions.editable(draft.value,sentence);
  editStart = snapshot();
  draft.focus();
  if (range) draft.setSelectionRange(range.start,range.end);
  else draft.setSelectionRange(0,0);
  draft.scrollIntoView({block:'center'});
}

function showRemaining() {
  const remaining = $('result').querySelectorAll('.findings li').length;
  if (!remaining) return false;
  const action = button('残りの' + remaining + '件を確認','link',()=>reveal($('result'),true),'arrow');
  $('remaining').replaceChildren(el('strong','','修正後も確認したい点があります。'),action);
  return true;
}

function suggestionRow(suggestion,change,primary,recheck) {
  const {commitment,corrected,label} = suggestion;
  const dateAction = suggestion.title?.includes('時刻') ? '時刻だけ直す' : '日付だけ直す';
  const apply = button(corrected ? dateAction : commitment ? '連絡を引き受ける' : 'この一文だけ差し替える',
    (primary ? 'primary' : 'outline') + ' compact',async()=>{
      if (commitment && !await ask('連絡を引き受けますか？',
        '新たに、確認後の連絡を約束します。前後の文は残ります。\n\n修正前\n' + change.before +
        '\n\n修正後\n' + change.after,'この一文だけ差し替える')) return;
      if (!apply.isConnected || draft.value.slice(change.start,change.end) !== change.before) return;
      if (draft.value.length + change.after.length - change.before.length > MAX) {
        notice('2万文字を超えるため反映できません。文章を短くしてください。');
        return;
      }
      keepRevision();
      draft.setRangeText(change.after,change.start,change.end,'end');
      resetReply();
      if (commitment) acceptPromise(change.sentence);
      if (recheck) checkReply(false);
      editStart = snapshot(true);
      if (!showRemaining() && !commitment) {
        message('input-message',corrected ? '日時だけを直しました。ほかの文はそのままです。'
          : '一文を差し替えました。ほかの文はそのままです。');
      }
      if (commitment && accepted.length) {
        reveal($('commitment'));
      } else {
        draft.focus();
        draft.scrollIntoView({block:'center'});
      }
    });
  const note = el('div','',el('strong','',label),commitment ? tag('新しい約束あり','warn') : null,
    el('p','preserve',change.after));
  return el('div','suggestion' + (primary ? ' preferred' : ''),note,apply);
}

function corrections(findings,suggestions) {
  const sections = [];
  for (const sentence of new Set(findings.map(f=>f.sentence))) {
    const issues = findings.filter(f=>f.sentence === sentence);
    const group = el('div','corrections');
    // An invitation to confirm a request isn't an instruction to rewrite it.
    const numbers = issues.filter(f=>!f.requested).map(f=>findings.indexOf(f)+1).join('・');
    const actions = [];
    const dates = issues.filter(f=>f.corrected).map((f,i,all)=>({...f,
      label:all.length === 1 ? '原文の日時に戻す'
        : f.title.replace(/を確認してください$/u,'') + '　' + f.reply + ' → ' + f.source}));
    // A rewrite in our voice could remove or change the person responsible.
    const candidates = issues.some(f=>f.kind === 'owner') ? [] : suggestions.filter(s=>s.sentence === sentence);
    const contact = issues.find(f=>f.kind === 'promise' && /連絡|報告|お知らせ|通知/u.test(f.reply));
    const range = Revisions.editable(draft.value,sentence);
    const direct = contact && candidates.some(s=>s.commitment) && Revisions.singleContact(sentence)
      ? '連絡' : issues.length === 1 && issues[0].kind === 'promise' && Revisions.singleWork(sentence);
    if (range && direct && !issues.some(f=>['ambiguous','owner','completion'].includes(f.kind))) {
      actions.push(button('この' + direct + 'を引き受ける','outline compact',async()=>{
        if (!await ask('この' + direct + 'を引き受けますか？','新しい約束です。返信案の文は変わりません。\n\n' + sentence,'引き受ける')) return;
        acceptPromise(sentence,direct);
        checkReply(false);
        showRemaining();
        reveal($('commitment'));
      }));
    }
    if (range && !issues.some(f=>f.kind === 'ambiguous')) {
      for (const suggestion of [...dates,...candidates]) {
        if (contact && suggestion.commitment) continue;
        const change = Revisions.replacement(draft.value,suggestion);
        if (change) actions.push(suggestionRow(suggestion,change,!actions.length,
          findings.length > issues.length || (suggestion.corrected && issues.length > 1)));
      }
    }
    const onlyRequest = issues.every(f=>f.requested);
    group.append(el('div','row spread',el('h3','',onlyRequest ? '引き受ける内容の確認' : '指摘 ' + numbers + ' の修正'),
      button('自分で修正する','link',()=>editByHand(sentence),'pencil')));
    if (sentence) group.append(el('div','original',el('span','eyebrow','今の一文'),el('p','preserve',sentence)));
    if (onlyRequest) group.append(hint('引き受ける前に、対象・期限・条件が依頼と合っているか原文でご確認ください。'));
    if (actions.length) group.append(...actions);
    else if (onlyRequest) group.append(hint('引き受けた仕事は「決定・約束を記録」から残せます。'));
    else {
      const how = {
        completion:'完了・承認を確認できる記録を見て、この一文を自分で直してください。',
        availability:'対応できることを確認するまでは、引き受ける表現を避けてください。',
        owner:'担当する人やチームを確かめて、名前を残したまま修正してください。',
        date:issues.some(f=>f.windowEdge) ? '開始と終了を見比べ、変わった時刻だけを修正してください。' :
          issues.some(f=>f.deadline) ? '期限を伝えるなら、日付の後に「までに」を残してください。' :
          '複数の作業にかかる日時を変えるときは、作業ごとに文を分けてください。'
      };
      const issue = issues.find(f=>Object.hasOwn(how, f.kind) &&
        (f.kind !== 'date' || (issues.length === 1 && f.source && !f.corrected)));
      group.append(hint(range && issue ? how[issue.kind] :
        '自動で差し替える範囲を絞れません。引用や別の用件を残し、返信案を直接編集してください。'));
    }
    sections.push(group);
  }
  return sections;
}

function checkReply(focus = true) {
  const a = source.value, b = draft.value;
  resetReply();
  if (!a.trim() || !b.trim()) {
    message('input-message','未確認です。' + (!a.trim() ? '受け取った文章' : '返信案') + 'を入力してください。', !a.trim() ? source : draft);
    return;
  }
  const result = ReplyCheck.check(a,b);
  editStart = snapshot();
  const {unknown,suggestions,truncated} = result;
  const findings = Revisions.forDisplay(result.findings.filter(f=>!coversFinding(f)));
  const confirmed = result.findings.some(coversFinding);
  $('remember').hidden = true;
  const output = $('result');
  const requested = findings.length > 0 && findings.every(f=>f.requested);
  const header = requested ? 'この返信で引き受ける約束が' + findings.length + '件あります'
    : findings.length ? '送信前に確認したい点が' + findings.length + '件あります'
    : unknown ? '未確認の内容があります' : confirmed ? '引き受けると確認済み' : '明確な約束の追加は見つかりませんでした';
  const section = el('div','sheet result',el('h2','',header));
  if (confirmed && findings.length) section.append(tag('選んだ約束は引き受けると確認済み'));
  if (findings.length) {
    section.append(el('div','pair',
      excerpt('受け取った文章',a,findings.map(f=>f.source),'',findings.map(f=>Revisions.evidence(a,f,true))),
      excerpt('返信案',b,findings.map(f=>f.reply),'changed',findings.map(f=>Revisions.evidence(b,f,false)))));
    const list = el('ol','findings');
    for (const f of findings) {
      const perspective = f.kind === 'owner' && f.source === '私' && f.reply === f.source;
      const before = perspective ? '受信文の「私」' : f.source || (f.requested ? '受信文では依頼' : '原文に根拠なし');
      const after = perspective ? '返信案の「私」' : f.reply || '返信案では省略';
      list.append(el('li','',el('div','',el('strong','',f.title),
        f.kind === 'ambiguous' ? null : el('div','delta',el('span','',before),
          el('span','arrow','→'),el('b','',after)),hint(f.detail))));
    }
    section.append(list);
  }
  if (truncated) section.append(el('p','note','未確認　指摘は先頭の12件までです。文章を分けてご確認ください。'));
  else if (unknown) section.append(el('p','note','未確認　文脈や対象を特定できない箇所があります。原文や担当者にご確認ください。'));
  if (!findings.length) section.append(hint('ルールで拾えない表現もあります。送信前に日時・条件・宛先をもう一度ご確認ください。'));
  section.append(...corrections(findings,suggestions));
  section.append(el('div','row end',
    personal ? button($('own').textContent,'link',returnToPersonal) : null,
    button('決定・約束を記録','outline compact',rememberReply,'book')));
  output.append(section);
  if (focus) reveal(output);
  else output.hidden = false;
}

function rememberReply() {
  openEditor({reply:draft.value.trim(),source:source.value.trim()});
}

const exampleSource = 'QA環境は15時に復旧する見込みです。';
const exampleDraft = 'ご連絡ありがとうございます。\n15時にリリースします。\n議事録の保存先は共有フォルダーです。';
$('sample').onclick = async () => {
  if ((source.value || draft.value || revisions.length) && !await ask('架空の例を開きますか？',
    '今の入力はこのタブに残します。「自分の文に戻る」で再開できます。','例を開く')) return;
  personal = {source:source.value,draft:draft.value,revisions,accepted,editStart};
  revisions = [];
  accepted = [];
  source.value = exampleSource;
  draft.value = exampleDraft;
  checkReply();
};
async function returnToPersonal() {
  if (!personal) return;
  if ((source.value !== exampleSource || draft.value !== exampleDraft || revisions.length) &&
      !await ask('例の編集を終了しますか？','例に加えた編集と修正前の案を破棄します。このタブの記録は残ります。','編集を終了する',true)) return;
  source.value = personal.source;
  draft.value = personal.draft;
  revisions = personal.revisions;
  accepted = personal.accepted;
  editStart = personal.editStart;
  personal = null;
  resetReply();
  source.focus();
}
$('own').onclick = returnToPersonal;
$('clear').onclick = async () => {
  if (personal) return returnToPersonal();
  if ((source.value || draft.value || revisions.length) && !await ask('返信の入力を消しますか？',
    '受け取った文章、返信案、修正前の原稿を消します。記録一覧の内容は残ります。','入力を消す',true)) return;
  source.value = draft.value = '';
  resetReply(true);
  source.focus();
};
$('undo').onclick = compareDrafts;
$('check').onclick = ()=>checkReply();
$('copy').onclick = () => copyText(draft,$('input-message'));
$('remember').onclick = rememberReply;
draft.addEventListener('input',onDraftInput);
source.addEventListener('input',()=>{
  // Changed evidence requires fresh confirmation, even if a previous text is restored.
  if (editStart) editStart.contacts = [];
  for (const entry of revisions) entry.contacts = [];
  resetReply();
});
for (const node of [source,draft]) {
  node.addEventListener('keydown', e=>{
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      checkReply();
    }
  });
}
for (const b of document.querySelectorAll('nav button')) b.onclick = async () => {
  if (ui.page === 'review' && b.dataset.page !== ui.page && !await leaveReview()) return;
  if (b.dataset.page === 'records') ui.filter = 0;
  go(b.dataset.page);
};

document.addEventListener('paste', event => {
  const field = event.target;
  if (!event.clipboardData || !['TEXTAREA','INPUT'].includes(field.tagName) || !(field.maxLength > 0)) return;
  const pasted = event.clipboardData.getData('text/plain').replace(/\r\n?/g,'\n');
  if (field.value.length - (field.selectionEnd - field.selectionStart) + pasted.length > field.maxLength) {
    event.preventDefault();
    const problem = '文字数の上限を超えています。文章を分けて貼り付けてください。';
    const alert = field.closest('dialog')?.querySelector('[role=alert]');
    if (alert) alert.textContent = problem;
    else notice(problem);
  }
});
document.addEventListener('visibilitychange',()=>{
  if (!document.hidden && ui.day !== Notebook.today()) {
    ui.day = Notebook.today();
    if (!hasReviewEdits()) resetComparison();
    refresh();
  }
});
window.addEventListener('beforeunload', e=>{
  if (ui.dirty.size || ui.tabOnly.size || hasReviewEdits()) { e.preventDefault(); e.returnValue = ''; }
});
// Avoid restoring text from browser form history, including the back/forward cache.
window.addEventListener('pageshow', e => {
  if (e.persisted) window.location.reload();
});
for (const node of document.querySelectorAll('textarea')) node.value = '';
ui.day = Notebook.today();
resetReply(true);
refresh();
go('reply',false);
