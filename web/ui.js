// Native controls, text nodes only. All data stays in this document until a user exports it.
const $ = id => document.getElementById(id);
const ui = {rows:[], page:'reply', filter:0, dirty:new Set(), tabOnly:new Map(), awaiting:new Map(), sample:null, keptDates:new Set(), undo:null};
const MAX = 20000;

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  for (const child of children) if (child != null) node.append(child);
  return node;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const use = document.createElementNS(svg.namespaceURI,'use');
  svg.setAttribute('class','ico');
  svg.setAttribute('aria-hidden','true');
  use.setAttribute('href','#i-' + name);
  svg.append(use);
  return svg;
}

function button(text, style, fn, symbol) {
  const b = el('button', style, symbol ? icon(symbol) : null, text);
  b.type = 'button';
  b.addEventListener('click',fn);
  return b;
}

function summary(text, ...items) {
  return el('details','',el('summary','',text),...items);
}

function hint(text) { return el('p','muted',text); }
function tag(text, style = '') { return el('span','tag ' + style,text); }
function short(text, n = 66) {
  const line = text.replace(/\s+/g,' ');
  return line.length > n ? line.slice(0,n) + '…' : line;
}
function timeOf(iso) {
  return new Date(iso).toLocaleString('ja-JP',{year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
}
function reveal(node, start = false) {
  node.hidden = false;
  node.focus({preventScroll:true});
  const rect = node.getBoundingClientRect();
  if (start || rect.top < 0 || rect.bottom > window.innerHeight)
    node.scrollIntoView({block:'start'});
}

let toastTimer;
function dismissNotice() {
  clearTimeout(toastTimer);
  $('toast').hidden = true;
  $('toast').textContent = '';
}
document.addEventListener('click',dismissNotice,true);
document.addEventListener('input',dismissNotice,true);
function notice(message) {
  const toast = $('toast');
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(dismissNotice,4000);
}
function message(id, text, input) {
  $(id).replaceChildren(el('p','feedback',text));
  if (input) input.focus();
}
async function ask(title, text, accept, danger = false, details = null) {
  return await askWhich(title,text,[['yes',accept,danger ? 'danger' : 'primary']],details) === 'yes';
}
// Resolves to the chosen value, or to an empty string if the person cancels.
function askWhich(title, text, options, details = null) {
  const dialog = $('confirm');
  if (dialog.open) return Promise.resolve('');
  return new Promise(resolve => {
    const question = el('h2','',title);
    question.id = 'question';
    const cancel = button('キャンセル','outline',()=>dialog.close(''));
    const answers = options.map(([value,label,style])=>button(label,style,()=>dialog.close(value)));
    const ok = answers.at(-1), danger = ok.className === 'danger';
    const body = el('div','modal-body',question,el('p','preserve',text),details);
    const actions = el('div','row end',cancel,...answers);
    if (details) {
      actions.classList.add('modal-bottom','replace-actions');
      dialog.replaceChildren(body,actions);
    } else {
      body.append(actions);
      dialog.replaceChildren(body);
    }
    dialog.returnValue = '';
    dialog.addEventListener('close',()=>{ dialog.replaceChildren(); resolve(dialog.returnValue); },{once:true});
    dialog.showModal();
    (danger ? cancel : ok).focus({preventScroll:!!details});
    if (details) dialog.scrollTop = 0;
  });
}

function modalHeader(title, id, close) {
  const heading = el('h2','',title);
  heading.id = id;
  const cancel = button('','quiet square',close,'close');
  cancel.setAttribute('aria-label','閉じる');
  return el('div','modal-top row spread',heading,cancel);
}

function input(value = '', placeholder = '', rows = 0) {
  const node = el(rows ? 'textarea' : 'input');
  if (rows) node.rows = rows;
  node.value = value;
  node.maxLength = MAX;
  node.placeholder = placeholder;
  node.autocomplete = 'off';
  node.spellcheck = false;
  return node;
}
function pick(values, selected) {
  const node = el('select');
  for (const [value,label] of Object.entries(values)) node.add(new Option(label,value));
  node.value = selected;
  return node;
}
function field(text, control) { return el('label','field',el('span','',text),control); }
function box(label, checked = false) {
  const control = el('input');
  control.type = 'checkbox';
  control.checked = checked;
  return {control, label:el('label','checkbox',control,el('span','',label))};
}

async function copyText(control, output) {
  if (!control.value.trim()) return;
  function feedback(text) {
    if (output) output.textContent = text;
    else notice(text);
  }
  try {
    await navigator.clipboard.writeText(control.value);
  } catch {
    control.focus();
    control.select();
    let copied = false;
    try { copied = document.execCommand('copy'); } catch { /* leave the selection for manual copy */ }
    if (!copied) {
      feedback('文面を選択しました。端末のコピー操作をお使いください。');
      return;
    }
  }
  feedback('コピーしました。送信状況や作業の記録は変わりません。');
}

// Highlight the actual excerpts without interpreting a single character as markup.
function excerpt(label, body, fragments, style = '', positions = []) {
  const text = el('p','preserve');
  const ranges = [];
  for (const [i,part] of fragments.entries()) {
    if (!part) continue;
    const start = positions[i] ?? body.indexOf(part);
    if (start !== -1) ranges.push([start,start + part.length]);
  }
  let end = 0;
  for (const [left,right] of ranges.sort((a,b)=>a[0]-b[0] || b[1]-a[1])) {
    if (right <= end) continue;
    if (left > end) text.append(body.slice(end,left));
    text.append(el('mark','',body.slice(Math.max(end,left),right)));
    end = right;
  }
  text.append(body.slice(end));
  const block = el('div','excerpt ' + style,el('strong','eyebrow',label),text);
  // Keep long inputs available without pushing the actionable parts below thousands of lines.
  if (body.length > 550 || body.split('\n').length > 8) {
    const long = summary('全文を表示', text);
    const snippets = Array.from(new Set(fragments.filter(Boolean))).map(word => el('mark','',word));
    const preview = el('p','preserve',short(body,150));
    if (snippets.length) preview.append(el('span','row',...snippets));
    block.replaceChildren(block.firstChild,preview,long);
  }
  return block;
}

function go(page, focus = true) {
  ui.page = page;
  for (const panel of document.querySelectorAll('.page')) panel.hidden = panel.id !== page;
  for (const b of document.querySelectorAll('nav button')) {
    if (b.dataset.page === page) b.setAttribute('aria-current','page');
    else b.removeAttribute('aria-current');
  }
  $('overview').hidden = page === 'records';
  if (page === 'records') renderRecords();
  if (focus) {
    $('main').focus({preventScroll:true});
    window.scrollTo(0,0);
  }
}

function namedRecords(rows) {
  const names = rows.slice(0,2).map(row=>{
    const to = !row.content && row.promises[0]?.to;
    return short(to ? to + 'への約束' : row.project || Notebook.title(row),28);
  });
  return rows.length + '件あります（' + names.join('、') + (rows.length > names.length ? ' ほか' : '') + '）';
}
function unsavedSummary() {
  const pending = ui.rows.filter(row=>ui.dirty.has(row.id) && !ui.awaiting.has(row.id));
  return pending.length ? '未保存の記録が' + namedRecords(pending) : '';
}
// A started download is neither unsaved nor known to be saved. Only the person can see the file.
function confirmSaved(ids) {
  for (const id of ids) {
    if (!ui.awaiting.has(id)) continue;
    const left = ui.awaiting.get(id);
    ui.awaiting.delete(id);
    ui.dirty.delete(id);
    ui.tabOnly.delete(id);
    if (left) ui.tabOnly.set(id,left);
  }
  refresh();
}

function refresh() {
  $('record-count').textContent = String(ui.rows.length);
  $('record-count').hidden = !ui.rows.length;
  const waiting = ui.rows.filter(row=>ui.awaiting.has(row.id));
  const warnings = [unsavedSummary(),waiting.length ? 'ダウンロードを始めた記録が' + namedRecords(waiting) +
    '。ファイルができているか確かめてください。' : '',...ui.tabOnly.values()].filter(Boolean);
  $('save-status').replaceChildren(warnings.join(' ／ '));
  if (waiting.length) $('save-status').append(button('ファイルを確かめた','link',()=>confirmSaved([...ui.awaiting.keys()]),'check'));
  $('save-status').hidden = !warnings.length;
  $('files').classList.toggle('dirty', !!warnings.length);
  $('files').title = warnings.length ? warnings.join(' ／ ') : '再開用ファイル（JSON）の保存・読み込みと、閲覧用（Markdown）の書き出し';
  renderCommitment();
  renderQueues();
  updateTargets();
  if (ui.page === 'records') renderRecords();
}

function put(row) {
  Notebook.ensureFits(row);
  const firstTracked = Notebook.active(row) && !ui.rows.some(r => Notebook.active(r));
  ui.rows = [row,...ui.rows.filter(r => r.id !== row.id)];
  ui.dirty.add(row.id);
  ui.tabOnly.delete(row.id);
  ui.awaiting.delete(row.id);
  refresh();
  if (firstTracked && !past.value.trim() && !news.value.trim()) updateTargets('all');
}
function getRow(id) { return ui.rows.find(r => r.id === id); }

function resetOutput(id) {
  $(id).hidden = true;
  $(id).replaceChildren();
}

function confirmExample(edited) {
  return !edited || ask('入力を架空の例に置き換えますか？','編集している文章が置き換わります。すでに記録した内容は変わりません。','例に置き換える',true);
}
