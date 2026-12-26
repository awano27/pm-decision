'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/revisions.js'), 'utf8');
const edit = vm.runInNewContext(source + '\nRevisions;');
const sentence = '15時にリリースします';
const newSentence = 'QA環境の復旧を確認後、リリース可否をご連絡します';
const proposal = {sentence,text:newSentence + '。'};
function apply(body,suggestion = proposal) {
  const change = edit.replacement(body,suggestion);
  if (!change) return null;
  const {start,end,before,after} = change;
  assert.equal(body.slice(start,end),before);
  return body.slice(0,start) + after + body.slice(end);
}
for (const prefix of ['', '  \n😀ありがとうございます。\n\t', '会議の件です。　']) {
  for (const tail of ['', '。  ', '\n\n-- \n担当者', '。\n> 議事録の保存先はこの中です。']) {
    assert.equal(apply(prefix+sentence+tail),prefix+newSentence+tail);
    assert.equal(apply(prefix+'・ '+sentence+tail,{...proposal,sentence:'・ '+sentence}),prefix+'・ '+newSentence+tail);
  }
}
for (const draft of [sentence+'。'+sentence+'。','> '+sentence,'「'+sentence+'。」', '会議\n--\n'+sentence,
    '「以前の返信。'+sentence+'。」','別件ですが、'+sentence,'署名：'+sentence,
    '引用：\n'+sentence+'。', '"以前の返信。\n'+sentence+'。\n"', '転送:\n\n'+sentence,
    '先の連絡です。\n'+newSentence+'。\n'+sentence+'。']) {
  assert.equal(apply(draft),null);
}
for (const compound of ['ご挨拶、'+sentence, '別の資料も出します '+sentence,'確認できれば'+sentence,
    '「'+sentence+'」','> '+sentence, '議事録を共有して'+sentence,'私も会議に参加し'+sentence,
    'このまま進めつつ'+sentence, '会議に出てから'+sentence,'別件の対応も兼ねて'+sentence]) {
  assert.equal(apply(compound,{...proposal,sentence:compound}),null);
}
for (const simple of [newSentence,'復旧を確認後、リリース可否をご連絡します','営業に予定をご報告します',
    '・ 状況を確認後、改めてご連絡します','ご連絡いたします']) {
  assert.equal(edit.singleContact(simple), true, simple);
}
for (const complex of ['QA環境の復旧を確認後、見積も更新しリリース可否をご連絡します',
    '議事録を共有してご連絡します', '別の会議も設定してからお知らせします',
    '私も参加し予定をご報告します','金曜に出荷します','営業に伝えて、顧客にも連絡します']) {
  assert.equal(edit.singleContact(complex), false, complex);
}
const repeated = '火曜に審査を通過したら、火曜に出荷します';
assert.equal(edit.singleWork('見積書は金曜に提出します'),'提出');
assert.equal(edit.singleWork('契約書を送り見積書は金曜に提出します'),'');
assert.equal(edit.singleWork('森さんが火曜に送付します'),'');
const corrected = '火曜に審査を通過したら、金曜に出荷します';
const heading = '😀火曜は会議です。\n';
assert.equal(apply(heading+repeated+'。',{sentence:repeated,corrected}),heading+corrected+'。');
assert.equal(edit.evidence(heading+repeated,{sentence:repeated,reply:'火曜',at:repeated.lastIndexOf('火曜')},false),
  heading.length+repeated.lastIndexOf('火曜'));

// Hard-wrapped mail is not a series of independent promises. Neither half
// of an incomplete line is a safe target, even for a date-only suggestion.
for (const br of ['\n','\r\n','\r']) {
  for (const lead of ['木曜17時に','南原さんが','営業の承認後、','相談した結果、','契約書は','QA環境の']) {
    const body = 'お疲れさまです。'+br+lead+'  '+br+'　'+sentence+'。';
    assert.equal(edit.editable(body,sentence),null,lead);
    assert.equal(edit.editable(body,lead),null,lead);
    assert.equal(apply(body),null,lead);
  }
  const wrapped = '木曜17時に'+br+'リリースします。';
  assert.equal(apply(wrapped,{sentence:'木曜17時に',corrected:'水曜17時に'}),null);
  assert.equal(apply(wrapped,{...proposal,sentence:'リリースします'}),null);
  assert.equal(apply(sentence+br+'とのことです。'),null);
  assert.equal(apply('――――'+br+sentence),null);
  for (const line of ['ご確認ありがとうございます','開発部 各位','森野様','前の用件です。','井上です']) {
    assert.equal(apply(line+br+sentence),line+br+newSentence,line);
  }
  assert.equal(apply('議事録の件'+br+br+sentence), '議事録の件'+br+br+newSentence);
  assert.equal(apply('・会議室'+br+'・'+sentence+br+'・次の議題',{...proposal,sentence:'・'+sentence}),
    '・会議室'+br+'・'+newSentence+br+'・次の議題');
}
for (const actor of ['南原さんが','佐藤氏は','長谷川様が','田中部長から','開発チームで','営業部は','先方が','担当者は','別会社にて']) {
  assert.equal(apply(actor+sentence,{...proposal,sentence:actor+sentence}),null,actor);
  assert.equal(edit.singleContact(actor+'ご連絡します'),false,actor);
  assert.equal(edit.singleWork(actor+'見積書を提出します'),'',actor);
}
for (const lead of ['承認後','動作確認後','検収後','試験完了後','今週の審査を条件に']) {
  const line = lead+sentence;
  assert.equal(apply(line,{...proposal,sentence:line}),null,line);
}
for (const when of ['明後日','木曜午後','来週火曜']) {
  assert.equal(apply(when+sentence,{...proposal,sentence:when+sentence}),newSentence);
}
for (const separator of ['――――','－－－－','━━━━','────','＝＝＝＝','＿＿＿','＊＊＊','～～～','◆◇◆◇']) {
  const note = '※毎週木曜17時に更新します';
  const body = 'ご連絡ありがとうございます。\n　'+separator+'\n移行窓口　川内\n'+note+'。';
  assert.equal(edit.editable(body,note),null,separator);
  assert.equal(apply(body,{...proposal,sentence:note}),null,separator);
  assert.equal(apply(sentence+'。\n'+body),newSentence+'。\n'+body,separator);
}
assert.equal(edit.singleContact('南原さんにご連絡します'),true);
assert.equal(apply('南原さんが木曜に提出します。',{sentence:'南原さんが木曜に提出します',corrected:'南原さんが金曜に提出します'}),
  '南原さんが金曜に提出します。');
const day = {kind:'date',title:'復旧日を確認してください',source:'',reply:'本日',at:0,sentence:'本日17時に復旧します'};
const hour = {...day,title:'復旧時刻を確認してください',reply:'17時',at:2};
const [joined] = edit.forDisplay([Object.freeze(day),Object.freeze(hour)]);
assert.equal(joined.title,'復旧日時を確認してください');
assert.equal(joined.reply,'本日17時');
assert.equal(edit.evidence(day.sentence,joined,false),0);
for (const change of [{source:'15時'}, {at:3}, {title:'開会時刻を確認してください'}, {sentence:'17時に出荷します'}]) {
  assert.equal(edit.forDisplay([day,{...hour,...change}]).length,2);
}
console.log('Sentence boundaries, repeated dates and quotation safeguards passed');
