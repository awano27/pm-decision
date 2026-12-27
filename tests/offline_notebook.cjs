// Run directly with Node. No packages, credentials or browser required.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../web/notebook.js'), 'utf8');
const book = vm.runInNewContext(source + '\nNotebook;', {crypto: require('node:crypto').webcrypto, TextEncoder});
const today = '2030-04-11';
const tomorrow = '2030-04-12';
const sent = {to:'営業', state:'sent', text:'金曜午前に公開予定', done:true, answer:'waiting'};
const draft = {to:'サポート', state:'draft', text:'記事を更新してください', done:false, answer:'none'};
const task = {who:'自分', to:'営業', what:'確認後に回答', due:'', condition:'テスト後', done:false, mine:true};

(async () => {
  const data = {project:'あさぎ', content:'水曜に復旧すれば金曜に公開する', reason:'テストが必要',
    assumption:'QA環境が水曜に復旧', evidence:'定例会', source:'受け取った原文',
    tracked:true, until:today, contacts:[sent,draft], promises:[task]};
  const row = book.create(data);
  const untracked = book.create({...data,tracked:false,project:'選択外'});
  assert.ok(book.active(row, today));
  assert.ok(!book.active(row,tomorrow));
  assert.ok(!book.active(untracked,today));
  assert.deepEqual(Array.from(book.queues([row],today), a=>a.length), [1,1,1]);
  const edited = book.edit(row, {...data, contacts:[{...sent, answer:'answered'},draft],
    promises:[{...task, done:true}]}, 'edited', '');
  assert.deepEqual(Array.from(book.queues([edited],today), a=>a.length), [1,0,0]);
  assert.equal(row.contacts[0].answer, 'waiting');
  assert.ok(!book.active(book.edit(row, data, 'cancelled','案件を中止'),today));
  assert.ok(!book.active(book.edit(row, data, 'ended','期限終了'),today));
  assert.throws(()=>book.create({...data,contacts:[{...draft,answer:'waiting'}]}));
  const news = 'QA環境は木曜に延期されます。';
  const key = await book.key(row,news);
  assert.equal(key,await book.key(row,' ＱＡ環境は木曜に延期されます \n'));
  const another = await book.key(row,'QA環境は金曜に延期されます');
  assert.notEqual(key,another);
  const checked = book.judge(row, {key,news,action:'checking',reason:'試験時間を確認'},today);
  const revisedContacts = book.judge(row,{key,news,action:'checking',reason:''},today,new Map([[0,'営業へ状況説明'],[1,'下書きの修正']]));
  assert.equal(revisedContacts.contacts.length,3);
  assert.equal(revisedContacts.contacts[0].answer,'waiting');
  assert.equal(revisedContacts.contacts[0].done,true);
  assert.equal(revisedContacts.contacts[1].text,'下書きの修正');
  assert.equal(revisedContacts.contacts[2].state,'draft');
  assert.equal(revisedContacts.contacts[2].done,false);
  assert.equal(revisedContacts.contacts[2].answer,'none');
  assert.equal(revisedContacts.history[0].before.contacts[1].text,draft.text);
  const restored = book.read(book.dump([revisedContacts],[row.id],true))[0];
  const plan = book.outreach(restored);
  assert.equal(plan.length,2);
  assert.equal(plan[0].saved.text,'営業へ状況説明');
  assert.equal(plan[0].contact.state,'sent');
  // Two different incoming messages can leave two open reviews of one decision.
  // Emulate an older file with a single open review and no review-to-draft link.
  const legacy = JSON.parse(book.dump([revisedContacts],[row.id],true));
  for (const c of legacy.records[0].contacts) {
    delete c.reviewKey;
    if (c.to === 'サポート') delete c.thread;
  }
  const thursday = book.read(JSON.stringify(legacy))[0];
  assert.equal(book.outreach(thursday,key)[0].saved.text,'営業へ状況説明');
  const fridayReview = {key:another,news:'QA環境は金曜に延期されます',action:'checking',reason:'金曜分の回答待ち'};
  const newPlans = book.outreach(thursday,another);
  assert.equal(newPlans[0].saved,undefined);
  assert.equal(newPlans[1].contact.text,'');
  assert.ok(newPlans[1].separate);
  const both = book.judge(thursday,fridayReview,today,new Map([[0,'金曜案B'],[1,'金曜支援案']]));
  assert.equal(book.pending(both).length,2);
  assert.equal(both.contacts.length,5);
  assert.deepEqual(both.contacts[0],thursday.contacts[0]);
  assert.equal(both.contacts[0].answer,'waiting');
  assert.equal(both.history.at(-2).before.contacts[2].text,'営業へ状況説明');
  assert.equal(book.outreach(both,key)[0].saved.text,'営業へ状況説明');
  assert.equal(book.outreach(both,key)[1].contact.text,'下書きの修正');
  assert.equal(book.outreach(both,another)[0].saved.text,'金曜案B');
  assert.equal(book.outreach(both,another)[1].contact.text,'金曜支援案');
  const selectedPair = new Set([book.draftKey(both,2),book.draftKey(both,3)]);
  const exportedPair = book.dump([both],[row.id],{drafts:selectedPair});
  const linked = book.read(exportedPair)[0];
  assert.equal(book.outreach(linked,key)[0].saved.text,'営業へ状況説明');
  assert.equal(book.outreach(linked,another)[0].saved.text,'金曜案B');
  assert.equal(book.pending(linked).length,2);
  for (const item of [news,fridayReview.news,'金曜支援案','下書きの修正',draft.text,sent.text]) {
    assert.ok(!exportedPair.includes(item));
    assert.ok(!book.markdown([linked]).includes(item));
  }
  const oneOnly = book.read(book.dump([both],[row.id],{drafts:new Set([book.draftKey(both,3)])}))[0];
  assert.equal(book.outreach(oneOnly,key)[0].saved.text,'');
  assert.equal(book.outreach(oneOnly,another)[0].saved.text,'金曜案B');
  const reviseThursday = {key,news:'',action:'checking',progress:true,reason:'木曜の回答待ち'};
  const revisedPair = book.judge(linked,reviseThursday,today,new Map([[0,'木曜案A2']]));
  assert.equal(revisedPair.contacts.length,5);
  assert.equal(book.outreach(revisedPair,key)[0].saved.text,'木曜案A2');
  assert.equal(book.outreach(revisedPair,another)[0].saved.text,'金曜案B');
  assert.equal(book.judge(revisedPair,reviseThursday,today,new Map([[0,'木曜案A2']])),revisedPair);
  const revisedFriday = book.judge(revisedPair,{...fridayReview,news:'',progress:true},today,
    new Map([[0,'金曜案B2'],[1,'金曜支援案2']]));
  assert.equal(revisedFriday.contacts.length,5);
  assert.equal(book.outreach(revisedFriday,key)[0].saved.text,'木曜案A2');
  assert.equal(book.outreach(revisedFriday,another)[0].saved.text,'金曜案B2');
  assert.equal(book.outreach(revisedFriday,another)[1].contact.text,'金曜支援案2');
  const decided = book.judge(revisedFriday,{key,news:'',action:'kept',reason:'木曜の結論'},today,new Map([[0,'予定を維持します']]));
  assert.equal(book.pending(decided).length,1);
  assert.equal(book.outreach(decided,another)[0].saved.text,'金曜案B2');
  assert.equal(book.outreach(decided,key)[0].saved.text,'予定を維持します');
  const replacement = book.edit(decided,{...decided,content:'別の決定'},'replaced');
  const fresh = book.read(book.dump([replacement],[row.id],true))[0];
  assert.equal(book.outreach(fresh,another)[0].saved,undefined);
  assert.ok(fresh.contacts.some(c=>c.text === '金曜案B2'));
  const unlinkedLegacy = JSON.parse(JSON.stringify(legacy));
  unlinkedLegacy.records[0].history.push({...fridayReview,at:new Date().toISOString()});
  const ambiguous = book.read(JSON.stringify(unlinkedLegacy))[0];
  assert.equal(book.outreach(ambiguous,key)[0].saved,undefined);
  assert.equal(book.outreach(ambiguous,another)[0].saved,undefined);
  assert.ok(ambiguous.contacts.some(c=>c.text === '営業へ状況説明'));
  const badKey = JSON.parse(exportedPair);
  badKey.records[0].contacts[2].reviewKey = 'unknown';
  assert.throws(()=>book.read(JSON.stringify(badKey)));
  badKey.records[0].contacts[2].reviewKey = await book.key(row,'まだ記録していない新着');
  assert.throws(()=>book.read(JSON.stringify(badKey)));
  // Continuing a review keeps the original judgement, delivery state and reason.
  const hold = book.judge(row,{key,news,action:'checking',reason:'別環境の回答待ち'},today,
    new Map([[0,'営業向けメモ　代替環境での実施可否を確認中です。']]));
  const update = {key,news,action:'checking',progress:true,reason:'代替環境は確保済み。テスト要員の返答待ち'};
  const note = '  営業向けの続報\n　テスト要員の回答待ちです。  \n';
  const progress = book.judge(hold,update,today,new Map([[0,note]]));
  assert.equal(book.pending(progress).length,1);
  assert.equal(book.pending(progress)[0].reason,update.reason);
  assert.equal(progress.history.at(-1).progress,true);
  assert.equal(progress.history.at(-2).before.contacts[2].text,hold.contacts[2].text);
  assert.equal(progress.history.at(-3).reason,'別環境の回答待ち');
  assert.deepEqual(progress.contacts[0],hold.contacts[0]);
  assert.equal(progress.contacts[2].text,note);
  assert.equal(progress.contacts[2].state,'draft');
  const same = book.judge(progress,update,today,new Map([[0,note]]));
  assert.equal(same,progress);
  assert.equal(book.judge(progress,{...update,reason:' '},today),progress);
  assert.throws(()=>book.judge(row,update,today));
  assert.throws(()=>book.judge(hold,update,tomorrow));
  assert.throws(()=>book.judge(hold,{...update,action:'kept'},today));
  const draftOnly = book.judge(progress,{...update,reason:''},today,new Map([[0,'ほかの文案']]));
  assert.equal(book.pending(draftOnly)[0].reason,update.reason);
  assert.equal(draftOnly.contacts[2].text,'ほかの文案');
  const originalText = book.read(book.dump([progress],[row.id],true))[0];
  assert.equal(originalText.contacts[2].text,note);
  const simplified = book.read(book.dump([progress],[row.id],false))[0];
  assert.equal(simplified.contacts[2].text,'');
  assert.equal(book.pending(simplified)[0].reason,update.reason);
  assert.equal(book.pending(simplified)[0].progress,true);
  assert.equal(book.seen(simplified,await book.key(simplified,news)).action,'checking');
  const freshReview = book.judge(simplified,{...update,progress:false,key:another,news:'別の新着'},today);
  assert.equal(book.pending(freshReview).length,2);
  const monitored = book.create({content:'勉強会の予定',tracked:true});
  const reviewQueue = book.queues([monitored,freshReview],today)[0];
  assert.equal(reviewQueue.length,2);
  assert.equal(reviewQueue[0].row.id,freshReview.id);
  for (const action of ['kept','postponed','unrelated']) {
    const final = book.judge(originalText,{key,news,action,reason:'判断'},today);
    assert.equal(book.pending(final).length,0);
    assert.equal(book.seen(final,key).action,action);
    assert.throws(()=>book.judge(final,update,today));
    assert.equal(final.contacts[0].answer,'waiting');
  }
  assert.throws(()=>book.judge(hold,update,today,new Map([[0,'　 ']])));
  assert.throws(()=>book.judge(hold,update,today,new Map([[0,'x'.repeat(20001)]])));
  const next = new Map();
  for (const {contact,index,saved} of plan) {
    const text = book.instructions(contact,'kept',restored,saved).text;
    assert.match(text,/維持/);
    assert.doesNotMatch(text,/確認中|お待ち|下書きの修正/);
    next.set(index,text);
  }
  const resumed = book.judge(restored,{key,news,action:'kept',reason:'代替あり'},today,next);
  assert.equal(resumed.contacts.length,3);
  assert.equal(resumed.contacts[0].answer,'waiting');
  assert.equal(resumed.contacts[1].followup,'kept');
  assert.equal(resumed.contacts[2].followup,'kept');
  assert.equal(resumed.history.at(-2).before.contacts[2].text,'営業へ状況説明');
  const changeState = state=>book.edit(restored,{...restored,contacts:restored.contacts.map((c,i)=>i===2?{...c,state}:c)});
  assert.equal(book.outreach(changeState('unknown'))[0].contact.state,'unknown');
  assert.equal(book.outreach(changeState('sent')).length,2);
  const named = book.create({...data,contacts:[sent,{...draft,to:sent.to}]});
  assert.equal(book.outreach(named).length,2);
  const removed = book.edit(revisedContacts, {...revisedContacts,source:''});
  assert.ok(!book.dump([removed],[removed.id],true).includes(data.source));
  assert.ok(!book.instructions({...sent,text:''},'postponed',row).text.includes('先にお知らせ'));
  assert.throws(()=>book.ensureFits({...row,content:'長'.repeat(3000000)}));
  assert.equal(book.pending(checked).length,1);
  assert.throws(()=>book.judge(checked,{key,news,action:'checking',reason:''},today));
  assert.throws(()=>book.judge(row,{key,news,action:'kept',reason:''},tomorrow));
  const kept = book.judge(checked,{key,news,action:'kept',reason:'代替環境あり'},today);
  assert.equal(book.pending(kept).length,0);
  assert.equal(book.seen(kept,key).action,'kept');
  assert.equal(book.seen(kept,another),undefined);
  assert.throws(()=>book.judge(kept,{key,news,action:'postponed',reason:''},today));
  assert.ok(!book.active(book.judge(row,{key,news,action:'postponed',reason:'確認済み'},today),today));
  const dismissed = book.judge(row,{key,news,action:'unrelated',reason:'別環境'},today);
  assert.ok(book.seen(dismissed,key));
  const revised = book.edit(kept, {...data, content:'月曜に公開する',reason:'テスト期間を延長'},'replaced','日程変更');
  assert.equal(revised.history.at(-1).before.reason,data.reason);
  assert.equal(revised.history.at(-1).before.content,data.content);
  assert.equal(book.seen(revised,key),undefined);
  assert.equal(book.instructions(sent,'checking',data).label,'状況説明案');
  assert.equal(book.instructions(sent,'postponed',data).label,'訂正案');
  assert.match(book.instructions(draft,'postponed',data).label,/保留/);
  assert.equal(book.instructions({...sent,state:'unknown'},'checking',data).text,'');
  assert.equal(book.instructions(sent,'unrelated',data),null);
  const original = book.dump([revised,untracked], [revised.id], true);
  const trimmed = book.dump([revised,untracked], [revised.id], false);
  for (const phrase of [news,data.source,sent.text,draft.text]) {
    assert.ok(original.includes(phrase));
    assert.ok(!trimmed.includes(phrase));
    assert.ok(!book.markdown(book.read(trimmed)).includes(phrase));
  }
  assert.ok(!original.includes('選択外'));
  assert.equal(book.read(trimmed)[0].history[0].reason,'試験時間を確認');
  const again = book.read(book.dump([dismissed],[dismissed.id],false))[0];
  assert.equal(book.seen(again,await book.key(again,news)).action,'unrelated');
  assert.throws(()=>book.read('{"version":999}'));
  assert.throws(()=>book.read(original.replace('"sent"','"maybe"')));
  assert.throws(()=>book.read(original.replace(today+'\"','2030-02-30\"')));
  const invalid = JSON.parse(original);
  invalid.records.push(invalid.records[0]);
  assert.throws(()=>book.read(JSON.stringify(invalid)));
  const dirty = JSON.parse(original);
  dirty.records[0].content = '<script>alert(1)</script> ![x](https://example.invalid/)';
  dirty.records[0].hidden = 'should not survive';
  const safe = book.read(JSON.stringify(dirty));
  assert.equal(safe[0].hidden,undefined);
  assert.ok(safe[0].content.startsWith('<script>'));
  assert.ok(!book.markdown(safe).includes('<script>'));
  assert.ok(!book.markdown(safe).includes('![x]'));
  assert.ok(book.read(trimmed)[0].contacts.filter(c=>!c.text).every(c=>c.omitted));
  assert.ok(book.read(original)[0].contacts.every(c=>!c.omitted));
  const whole = JSON.parse(original);
  whole.records[0].contacts[0].omitted = true;
  assert.equal(book.read(JSON.stringify(whole))[0].contacts[0].omitted,undefined,'a kept text was not left out');
  whole.records[0].contacts[0].omitted = 'yes';
  assert.throws(()=>book.read(JSON.stringify(whole)));

  {
    const blank = {to:'営業',state:'draft',text:'',done:false}, meeting = {content:'点検は3日の10時から'};
    const move = {subject:'点検',before:'3日10時',after:'5日14時',state:'moved',main:true};
    for (const told of [false,true]) {
      const {text} = book.instructions(blank,'postponed',meeting,null,move,told);
      for (const word of ['点検','3日10時','5日14時']) assert.ok(text.includes(word),text);
      assert.ok(!text.includes('お待ち'),text);
      assert.equal(text.includes('承知しました'),told);
    }
    assert.match(book.instructions(blank,'postponed',meeting,null,{...move,after:'',state:'undecided'}).text,/お待ち/);
    assert.match(book.instructions(blank,'postponed',meeting).text,/（.*記入.*）/,'an unknown change is left for the person to fill in');
  }
  {
    // What changed stays with the judgement when no reason was written and the news is left out.
    const change = {subject:'点検',before:'3日10時',after:'5日14時',state:'moved',main:true,premise:'点検は3日の10時から',evidence:'点検は5日の14時に変わりました'};
    const plain = book.create({...data,content:'点検は3日の10時から'}), sign = 'c'.repeat(64);
    const judged = book.judge(plain,{key:sign,news:'点検は5日の14時に変わりました',action:'checking',reason:'',change,unchanged:['報告書']},today,new Map());
    const event = options => JSON.parse(book.dump([judged],[judged.id],options)).records[0].history.at(-1);
    assert.equal(event({news:true}).change.evidence,change.evidence);
    const bare = event({});
    assert.deepEqual([bare.news,bare.change.evidence,bare.change.subject,bare.change.before,bare.change.after],['','','点検','3日10時','5日14時']);
    assert.deepEqual(bare.unchanged,['報告書']);
    const reread = book.read(book.dump([judged],[judged.id],{}));
    assert.ok(book.markdown(reread).includes('3日10時'));
    // A later step without a comparison keeps it.
    const later = book.judge(reread[0],{key:sign,news:'',action:'checking',reason:'返答待ち',progress:true},today,new Map());
    assert.equal(later.history.at(-1).change.after,'5日14時');
    // Files from before this field are read as they are, and a damaged one is refused.
    const old = JSON.parse(book.dump([judged],[judged.id],{}));
    delete old.records[0].history.at(-1).change;
    delete old.records[0].history.at(-1).unchanged;
    assert.equal(book.read(JSON.stringify(old))[0].history.at(-1).change,undefined);
    for (const broken of [{...change,state:'maybe'},{...change,after:5},{...change,main:'yes'},{...change,subject:''},'moved']) {
      old.records[0].history.at(-1).change = broken;
      assert.throws(()=>book.read(JSON.stringify(old)),'change is validated');
    }
  }
  {
    // A reported change and the person's own promise are separate statements.
    const blank = {to:'受付',state:'draft',text:'',done:false}, plain = {content:'点検は3日の10時から'};
    const move = {subject:'点検',before:'3日10時',after:'5日14時',state:'moved',main:true};
    const kept = own => book.instructions(blank,'kept',plain,null,move,false,own);
    assert.equal(kept({promises:['鍵を返す']}).text,'点検が、3日10時から5日14時に変更になりました。次の約束は、今の予定を維持します。\n・鍵を返す');
    assert.ok(!kept({promises:[]}).text.includes('点検の予定は維持'));
    assert.deepEqual([kept({conflict:'理由'}).text,kept({conflict:'理由'}).hint],['','理由']);
  }
  assert.deepEqual(Array.from(book.parties('受付は警備班、清掃は業者、音響は技術でお願いします。')).sort(),['技術','業者','警備班'].sort());
  assert.deepEqual(Array.from(book.parties('提出は紙でお願いします。')),[],'one pair alone names nobody');
  assert.ok(book.sameParty('営業部','営業'));
  assert.ok(!book.sameParty('営業部','経理部'));
  assert.ok(book.informedBy('営業','営業部から連絡があった',''));
  assert.ok(!book.informedBy('経理','営業部から連絡があった',''));
  console.log('Offline notebook checks passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
