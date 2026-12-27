const source = $('source');
const draft = $('draft');
let revisions = [], personal = null, editStart = null;
// The previous check, in this tab only, to tell what an edit has settled.
let lastCheck = null;

function resetReply(clear = false) {
  if (clear) {
    revisions = [];
    editStart = null;
    personal = null;
    accepted = [];
    lastCheck = null;
  }
  $('sample').hidden = !!personal;
  $('clear').hidden = !!personal;
  $('own').hidden = !personal;
  $('own').textContent = personal?.source || personal?.draft ? '自分の文に戻る' : '自分の文で試す';
  $('undo').hidden = !revisions.length;
  $('copy').disabled = !draft.value.trim();
  $('remember').hidden = false;
  $('input-message').replaceChildren();
  resetOutput('result');
  showUnchecked();
  renderCommitment();
}

const issueName = f => [f.job,f.aspect].filter(Boolean).join('　') || f.title.replace(/を確認してください$/u,'');
function issueCounts(issues) {
  return FINDING_GROUPS.map(({key,heading})=>[heading,issues.filter(f=>groupOf(f) === key).length])
    .filter(([,n])=>n).map(([heading,n])=>heading + n + '件').join(' ・ ');
}

// Hiding the results after an edit must not look as if every point were settled.
// List what the last check left open, without positions that the edit has moved.
function showUnchecked(copied = false) {
  const panel = $('remaining');
  panel.replaceChildren();
  if (!source.value.trim() || !draft.value.trim() || !$('result').hidden) return;
  if (!lastCheck) {
    if (copied) panel.append(el('p','','コピーした返信案は、まだ確認していません。'));
    return;
  }
  const {left,uncertain} = lastCheck;
  panel.append(el('strong','',(copied ? 'コピーした返信案は、' : '今の返信案は、') + '直した後の確認がまだです。'));
  if (left.length || uncertain) {
    panel.append(el('p','','前回の確認で残っていた点（直す前の結果です）　' +
      [issueCounts(left),uncertain ? 'ほかに未確認の内容あり' : ''].filter(Boolean).join(' ・ ')));
    const list = el('ul','',...left.slice(0,6).map(f=>el('li','',issueName(f) +
      (f.kind === 'ambiguous' ? '' : '　' + (f.source || '原文になし') + ' → ' + (f.reply || '返信案では省略')))));
    if (left.length > 6) list.append(el('li','','ほか' + (left.length - 6) + '件'));
    if (left.length) panel.append(list);
  }
  panel.append(button('もう一度確認する','outline compact',()=>checkReply(),'search'));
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
  const before = el('p','preserve'), after = el('p','preserve');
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
    const text = revisions[Number(choices.value)].text;
    before.replaceChildren();
    after.replaceChildren();
    for (const part of Revisions.comparison(text,draft.value)) {
      for (const [node,[head,middle,tail],tagName] of [[before,part.before,'del'],[after,part.after,'ins']]) {
        node.append(head);
        if (middle) node.append(el(tagName,'',middle));
        node.append(tail);
      }
    }
    restore.disabled = draft.value === text;
  };
  choices.onchange();
  const close = ()=>modal.close();
  modal.replaceChildren(modalHeader('修正前の原稿と比較','restore-title',close),
    el('div','modal-body',hint('変わった部分に、修正前は取り消し線、編集中は下線を付けています。'),hint('戻しても今の文はこのタブで比較できます。最初の案と直近の原稿を合わせて12件まで保持します。'),
      field('戻す原稿',choices),el('div','pair',
        el('div','excerpt',el('strong','eyebrow','修正前'),before),
        el('div','excerpt changed',el('strong','eyebrow','編集中'),after))),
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

// Scrolling the page does not scroll the text inside the field, so measure how
// far down the selection sits with a copy of the field.
function revealInField(field, position) {
  const probe = field.cloneNode();
  probe.removeAttribute('id');
  probe.value = field.value.slice(0,position);
  probe.style.height = probe.style.minHeight = '0';
  field.after(probe);
  const depth = probe.scrollHeight;
  probe.remove();
  field.scrollTop = Math.max(0,depth - field.clientHeight / 2);
}

function selectInDraft(range,whole) {
  editStart = snapshot();
  draft.focus({preventScroll:true});
  draft.setSelectionRange(range.start,range.end);
  revealInField(draft,range.start);
  draft.scrollIntoView({block:'center'});
  message('input-message','返信案の' + (whole ? 'この一文' : '「' + short(draft.value.slice(range.start,range.end),24) + '」') +
    'を選びました。直すときは、前後の助詞（「も」「は」「が」など）も文に合うか確かめてください。直したら「約束を確認する」で再確認できます。');
}

// What the reader has to do differs, so each group has its own heading and place.
const FINDING_GROUPS = [
  {key:'change', heading:'変わった点', note:''},
  {key:'added', heading:'原文にない約束',
    note:'受け取った文章に根拠がない約束です。変わった点の件数には含みません。約束してよいか確認し、約束しない場合は返信案から外してください。'},
  {key:'unclear', heading:'比較できなかった箇所',
    note:'どの件の話か決めきれず、比較できていません。原文や担当者にご確認ください。'},
  {key:'confirm', heading:'依頼どおり引き受けるかの確認',
    note:'食い違いの指摘ではなく、引き受けてよいかをご本人が確かめる欄です。変わった点の件数には含みません。担当・対象・期限・条件が合っていることを確かめた表示ではないので、受け取った文章と見比べてください。'}
];
function groupOf(f) {
  return f.requested ? 'confirm' : f.kind === 'ambiguous' || f.unknown ? 'unclear' : f.kind === 'promise' ? 'added' : 'change';
}

// One sentence with the matched words emphasized. Not <mark>, which belongs to the full texts.
function quoted(label, body, sentence, range) {
  const text = el('span','preserve');
  const at = Revisions.locate(body,sentence);
  if (at && range && range.start >= at.start && range.end <= at.end) {
    const left = range.start - at.start, right = range.end - at.start;
    text.append(sentence.slice(0,left),el('em','hit',sentence.slice(left,right)),sentence.slice(right));
  } else text.append(sentence);
  return el('p','basis',el('span','eyebrow',label),text);
}

function original(sentence, range) {
  const block = quoted('返信案の該当箇所',draft.value,sentence,range);
  const text = block.lastChild;
  return el('div','original',block.firstChild,el('p','preserve',...text.childNodes));
}

function findingItem(f, correction, first) {
  const perspective = f.kind === 'owner' && f.source === '私' && f.reply === f.source;
  const before = perspective ? '受信文の「私」' : f.source || (f.requested ? '受信文では依頼' : '原文に根拠なし');
  const after = perspective ? '返信案の「私」' : f.reply || '返信案では省略';
  const group = groupOf(f);
  const original = Revisions.span(source.value,f,true);
  const reply = Revisions.span(draft.value,f,false);
  const body = el('div','issue',
    el('div','what',f.job ? el('span','job',f.job) : null,f.aspect ? el('span','aspect',f.aspect) : null,
      f.kind === 'ambiguous' ? null : el('div','delta',el('span','',before),el('span','arrow','→'),el('b','',perspective ? after : reply?.text || after))),
    el('strong','',f.title),hint(f.detail));
  if (f.sourceSentence) {
    body.append(quoted(group === 'unclear' ? '原文の一文（対応は未確定）' : '原文の根拠',
      source.value,f.sourceSentence,original));
  }
  // The repair below quotes the same sentence with the same words emphasized.
  if (f.sentence && !correction) body.append(quoted('返信案の該当箇所',draft.value,f.sentence,reply));
  const sentence = Revisions.locate(draft.value,f.sentence);
  const target = reply || (sentence && {start:sentence.start + sentence.prefix.length, end:sentence.end});
  if (target) {
    const action = button(reply ? '返信欄で「' + short(reply.text,16) + '」を選ぶ' : '返信欄でこの一文を選ぶ',
      'outline compact locate',()=>selectInDraft(target,!reply),'pencil');
    body.append(action);
  }
  if (group === 'confirm') {
    // Taking on a request as asked needs a decision, not a repair.
    const evidence = [...body.querySelectorAll('.basis, .locate'),...correction?.detail || []];
    if (evidence.length) body.append(summary('原文と返信案の文を見る',...evidence));
  }
  if (correction) body.append(correction);
  else if (first) body.append(hint('直し方は、同じ文を扱う指摘 ' + first + ' にまとめています。'));
  return el('li','',body);
}

function findingLists(findings,suggestions) {
  const repairs = corrections(findings,suggestions);
  const owner = f => findings.findIndex(other=>other.sentence === f.sentence);
  return FINDING_GROUPS.flatMap(group=>{
    const members = findings.filter(f=>groupOf(f) === group.key);
    if (!members.length) return [];
    const list = el('ol','findings',...members.map(f=>{
      const first = owner(f), own = findings[first] === f;
      return findingItem(f,own ? repairs.get(f.sentence) : null,own || !repairs.has(f.sentence) || group.key === 'confirm' ? 0 : first + 1);
    }));
    return [el('div','finding-group ' + group.key,el('h3','',group.heading + '（' + members.length + '件）'),
      group.note ? hint(group.note) : null,list)];
  });
}

// Compare by task and aspect. A second wrong value for the same task is not settled.
function settledFindings(previous,current) {
  const topic = f => JSON.stringify([f.kind,f.job,f.aspect]);
  const left = current.map(topic);
  return previous.filter(f=>{
    if (f.requested || current.some(c=>groupOf(c) === 'unclear' && c.job && c.job === f.job)) return false;
    const at = left.indexOf(topic(f));
    if (at < 0) return true;
    left.splice(at,1);
    return false;
  });
}

function settledNote(findings,total) {
  const note = el('div','settled');
  if (findings.length) note.append(el('strong','','解消した点（' + findings.length + '件）'),
    el('ul','',...findings.map(f=>el('li','',issueName(f) + '　の指摘は解消しました'))));
  if (total.length > findings.length) note.append(hint('この返信案では、これまでに合わせて' + total.length + '件が解消しました（' +
    short(total.map(issueName).join('、'),90) + '）。'));
  return note;
}

// The work this reply takes on, one entry per task, for the record screen.
function takenOn() {
  if (!lastCheck || lastCheck.source !== source.value || lastCheck.draft !== draft.value) return [];
  const seen = new Set();
  // A sentence about several tasks would bring someone else's work into this promise.
  const several = f => /(?:し|して|行い|行って|送り|作り)[、,，]/u.test(f.sentence) ||
    /[、,，]/u.test(f.sentence) && (f.party || /[はも][^、,，]{1,14}[、,，][^、,，]*[はもが]/u.test(f.sentence)) ||
    lastCheck.raw.some(other=>other.sentence === f.sentence && other.job && other.job !== f.job);
  return lastCheck.raw.filter(f=>f.kind === 'promise' && f.sentence)
    .map(f=>({sentence:f.sentence, who:f.party || '', what:f.job && several(f) ? f.job : f.sentence + '。'}))
    .filter(({what})=>!seen.has(what) && seen.add(what));
}

function showRemaining(edited = true) {
  if ($('result').hidden) return false;
  const issues = lastCheck.left;
  if (!issues.length) return false;
  const action = button('残りの' + issues.length + '件を確認','link',()=>reveal($('result'),true),'arrow');
  $('remaining').replaceChildren(el('strong','',(edited ? '修正後も' : 'ほかに') + '確認したい点があります。'),
    ' ' + issueCounts(issues),action);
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
      if (commitment) acceptPromise(change.sentence,'連絡',true);
      if (recheck) checkReply(false);
      else if (lastCheck) {
        // Every open point was about the sentence just replaced.
        lastCheck.left = [];
        showUnchecked();
      }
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
  const diff = Revisions.difference(change.before,change.after);
  const line = (name,[head,middle,tail],tagName) => el('p','preserve diff',el('span','eyebrow',name),
    head,middle ? el(tagName,'',middle) : null,tail);
  const note = el('div','',el('strong','',label),commitment ? tag('新しい約束あり','warn') : null,
    line('変更前',diff.before,'del'),line('変更後',diff.after,'ins'));
  return el('div','suggestion' + (primary ? ' preferred' : ''),note,apply);
}

function corrections(findings,suggestions) {
  const sections = new Map();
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
        showRemaining(false);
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
    const onlyUnclear = issues.every(f=>groupOf(f) === 'unclear');
    const heading = onlyRequest ? '引き受ける内容の確認' : '指摘 ' + numbers + (onlyUnclear ? ' を原文で確認' : issues.every(f=>groupOf(f) === 'added') ? ' の約束を確認' : ' の修正');
    const lead = [el('div','row spread',el('h4','',heading),
      button('この一文を自分で直す','link',()=>editByHand(sentence),'pencil'))];
    if (sentence) lead.push(original(sentence,Revisions.span(draft.value,issues[0],false)));
    // Nothing here is known to be wrong, so the sentence and the ways to change it stay folded.
    if (onlyRequest) group.detail = [...lead,hint('引き受ける前に、対象・期限・条件が依頼と合っているか原文でご確認ください。')];
    else group.append(...lead);
    if (onlyRequest && actions.length) {
      // The reply already does what was asked. Other wordings are a choice, not a repair.
      const others = actions.filter(node=>node.classList.contains('suggestion'));
      group.append(...actions.filter(node=>!others.includes(node)));
      if (others.length) group.append(summary('引き受けない場合の別の文を見る（' + others.length + '件）',...others));
    } else if (actions.length) group.append(...actions);
    else if (!onlyRequest) {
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
    sections.set(sentence,group);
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
  const order = f => FINDING_GROUPS.findIndex(g=>g.key === groupOf(f));
  const findings = Revisions.forDisplay(result.findings.filter(f=>!coversFinding(f)))
    .sort((x,y)=>order(x) - order(y));
  const confirmed = result.findings.some(coversFinding);
  // Text that can no longer be compared has not been shown to be settled.
  const same = lastCheck?.source === a, lost = truncated || (unknown && !lastCheck?.unknown);
  const settled = !same ? [] : lastCheck.draft === b ? lastCheck.settled
    : lost ? [] : settledFindings(lastCheck.findings,result.findings);
  // A point that came back is open again.
  const total = !same || (lost && lastCheck.draft !== b) ? [] : lastCheck.draft === b ? lastCheck.total
    : settledFindings([...lastCheck.total,...settled],result.findings);
  const left = findings.filter(f=>groupOf(f) !== 'confirm');
  lastCheck = {source:a,draft:b,findings,raw:result.findings,unknown,settled,total,left,
    uncertain:truncated || (unknown && !left.some(f=>groupOf(f) === 'unclear'))};
  $('remember').hidden = true;
  const output = $('result');
  // The headline counts only what differs. A request taken on as asked is not a change.
  const count = key => findings.filter(f=>groupOf(f) === key).length;
  const changes = count('change'), added = count('added'), confirmations = count('confirm'), unclear = count('unclear');
  const header = changes ? '受け取った文章から変わった点が' + changes + '件あります'
    : added ? '原文にない約束が' + added + '件あります'
    : confirmations ? 'この返信で引き受ける約束が' + confirmations + '件あります'
    : unclear || unknown ? '未確認の内容があります'
    : confirmed ? '引き受けると確認済み' : 'ルールで拾えた新しい約束はありません';
  // Say so when nothing differs. A promise the person accepted is still not in the original.
  const clear = !unknown && !truncated && result.findings.every(f=>f.requested);
  const texts = () => {
    // Work taken on as asked is not a difference, so it does not share the colour of one.
    const open = findings.filter(f=>groupOf(f) !== 'confirm'), shown = open.length ? open : findings;
    const marked = (label,body,original,style) => {
      const found = shown.map(f=>Revisions.span(body,f,original));
      return excerpt(label,body,shown.map((f,i)=>found[i]?.text ?? (original ? f.source : f.reply)),style,
        found.map(range=>range ? range.start : -1));
    };
    const pair = el('div','pair',marked('受け取った文章',a,true,''),marked('返信案',b,false,'changed'));
    // Each finding quotes its own sentences. On a narrow screen the full texts repeat them at length.
    if (!window.matchMedia('(max-width: 760px)').matches) return pair;
    const folded = summary('受け取った文章と返信案の全文を見比べる',pair);
    folded.className = 'full-texts';
    return folded;
  };
  const section = el('div','sheet result' + (clear ? ' clear' : ''),
    clear ? el('div','no-difference',el('strong','','ルールで比べられた範囲では、食い違いは見つかっていません'),
      el('p','','担当・条件・確度の言い換えは見逃すことがあります。送信前に、担当・日時・条件を受け取った文章と見比べてください。')) : null,
    clear ? texts() : null,el('h2','',header));
  if (changes) section.append(el('p','scope-note','ルールで見つけた分だけの件数です。ほかの用件の担当・日時・条件も、受け取った文章と見比べてください。'));
  if (changes && added) section.append(el('p','also','ほかに、原文にない約束が' + added + '件あります。'));
  if (total.length) section.append(settledNote(settled,total));
  if (confirmed && findings.length) section.append(tag('選んだ約束は引き受けると確認済み'));
  if (findings.length) {
    section.append(...findingLists(findings,suggestions));
    if (!clear) section.append(texts());
  }
  if (truncated) section.append(el('p','note','未確認　指摘は先頭の12件までです。文章を分けてご確認ください。'));
  else if (unknown) section.append(el('p','note','未確認　文脈や対象を特定できない箇所があります。原文や担当者にご確認ください。'));
  if (!findings.length || clear) section.append(hint('ルールで拾えない表現もあります。送信前に日時・担当・条件・宛先をもう一度ご確認ください。'));
  section.append(el('div','row end',
    personal ? button($('own').textContent,'link',returnToPersonal) : null,
    button('決定・約束を記録','outline compact',rememberReply,'book')));
  output.append(section);
  $('remaining').replaceChildren();
  if (focus) reveal(output);
  else output.hidden = false;
}

function rememberReply() {
  openEditor({reply:draft.value.trim(),source:source.value.trim(),taken:takenOn()});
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
$('copy').onclick = async () => {
  await copyText(draft,$('input-message'));
  if ($('result').hidden) showUnchecked(true);
};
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
