const source = $('source');
const draft = $('draft');
function resetReply(clearUndo = true) {
  if (clearUndo) ui.undo = null;
  $('undo').hidden = ui.undo == null;
  $('copy').disabled = !draft.value.trim();
  $('remember').hidden = false;
  $('input-message').replaceChildren();
  resetOutput('result');
}

function suggestionRow(suggestion) {
  const apply = button(suggestion.commitment ? '引き受けて使う' : 'この案を使う','outline compact', async () => {
    if (suggestion.commitment && !await ask('連絡を引き受けますか？',
      '確認後にご自身から連絡するという新しい約束が加わります。\n\n' + suggestion.text,'引き受けて返信案に反映')) return;
    ui.undo = draft.value;
    draft.value = suggestion.text;
    resetReply(false);
    draft.focus();
    message('input-message',suggestion.commitment
      ? '連絡を引き受ける案に変更しました。必要なら「決定・約束を記録」から追跡できます。'
      : '返信案に反映しました。内容を編集して、もう一度確認できます。');
  });
  return el('div','suggestion',el('div','',
    el('strong','',suggestion.label),suggestion.commitment ? tag('新しい約束あり','warn') : null,
    el('p','preserve',suggestion.text)),apply);
}

function checkReply() {
  const a = source.value.trim(), b = draft.value.trim();
  resetReply(false);
  if (!a || !b) {
    message('input-message','未確認です。' + (!a ? '受け取った文章' : '返信案') + 'を入力してください。', !a ? source : draft);
    return;
  }
  const {findings,unknown,suggestions,truncated} = ReplyCheck.check(a,b);
  $('remember').hidden = true;
  const output = $('result');
  const header = findings.length ? '送信前に確認したい点が' + findings.length + '件あります'
    : unknown ? '未確認の内容があります' : '明確な約束の追加は見つかりませんでした';
  const section = el('div','sheet result',el('h2','',header));
  if (findings.length) {
    const sources = findings.map(f=>f.source), replies = findings.map(f=>f.reply);
    section.append(el('div','pair',
      excerpt('受け取った文章',a,sources),
      excerpt('返信案',b,replies,'changed')));
    const list = el('ol','findings');
    for (const f of findings) {
      list.append(el('li','',el('div','',el('strong','', f.title),
        el('div','delta',el('span','',f.source || '原文に根拠なし'),icon('arrow'),el('b','',f.reply || '返信案では省略')),
        hint(f.detail))));
    }
    section.append(list);
  }
  if (truncated) section.append(el('p','note','未確認　指摘は先頭の' + findings.length + '件までです。文章を分けてご確認ください。'));
  else if (unknown) section.append(el('p','note','未確認　文脈や対象を特定できない箇所があります。原文や担当者にご確認ください。'));
  if (!findings.length) section.append(hint('ルールで拾えない表現もあります。送信前に日時・条件・宛先をもう一度ご確認ください。'));
  if (suggestions.length) {
    section.append(el('h3','', '返信案を修正する'),...suggestions.map(suggestionRow));
  }
  section.append(el('div','row end',
    button('自分で修正する','link',()=>{draft.focus(); draft.setSelectionRange(0,0);},'pencil'),
    button('決定・約束を記録','outline compact',rememberReply,'book')));
  output.append(section);
  reveal(output);
}

function rememberReply() {
  openEditor({reply:draft.value.trim(),source:source.value.trim()});
}
$('sample').onclick = async () => {
  if (!await confirmExample(source.value || draft.value)) return;
  source.value = 'QA環境は15時に復旧する見込みです。';
  draft.value = '承知しました。15時にリリースします。';
  resetReply();
  checkReply();
};
$('clear').onclick = () => {
  source.value = draft.value = '';
  resetReply();
  source.focus();
};
$('undo').onclick = () => {
  if (ui.undo == null) return;
  draft.value = ui.undo;
  resetReply();
  draft.focus();
};
$('check').onclick = checkReply;
$('copy').onclick = () => copyText(draft,$('input-message'));
$('remember').onclick = rememberReply;
for (const node of [source,draft]) {
  node.addEventListener('input',()=>resetReply());
  node.addEventListener('keydown', e=>{
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !e.isComposing) { e.preventDefault(); checkReply(); }
  });
}
for (const b of document.querySelectorAll('nav button')) b.onclick = () => {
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
    if (field.closest('dialog')) message('edit-problem',problem);
    else notice(problem);
  }
});
document.addEventListener('visibilitychange',()=>{
  if (!document.hidden && ui.day !== Notebook.today()) {
    ui.day = Notebook.today();
    resetComparison();
    refresh();
  }
});
window.addEventListener('beforeunload', e=>{
  if (ui.dirty.size) { e.preventDefault(); e.returnValue = ''; }
});
// Avoid restoring text from browser form history, including the back/forward cache.
window.addEventListener('pageshow', e => {
  if (e.persisted) window.location.reload();
});
for (const node of document.querySelectorAll('textarea')) node.value = '';
ui.day = Notebook.today();
resetReply();
refresh();
go('reply',false);
