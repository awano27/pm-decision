// Run with Node only. Each marker belongs to one synthetic source, contact or version.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../web/notebook.js'), 'utf8');
const book = vm.runInNewContext(source + '\nNotebook;', {crypto: require('node:crypto').webcrypto, TextEncoder});
const contact = (to, state, text) => ({to, state, text, done:state === 'sent', answer:state === 'sent' ? 'waiting' : 'none'});

(async () => {
  const reason = '別環境の回答待ち';
  const news = '新着固有文';
  const selected = '営業向けメモ　代替環境での実施可否を確認中です。';
  const original = book.create({content:'金曜に公開',tracked:true,source:'旧原文固有文',
    contacts:[contact('営業','sent','送信済固有文'), contact('サポート','draft','旧支援固有文'),
      contact('営業','draft','同名別件固有文'), contact('広報','unknown','不明固有文')]});
  const updated = book.edit(original, {...original,source:'現原文固有文',
    contacts:original.contacts.map((c,i)=>i === 1 ? {...c,text:'現支援固有文'} : c)});
  const key = await book.key(updated,news);
  const checked = book.judge(updated,{action:'checking',key,reason,news},book.today(),new Map([[0,'旧営業固有文']]));
  const row = book.edit(checked, {...checked,contacts:checked.contacts.map((c,i)=>i === 4 ? {...c,text:selected} : c)});
  const other = book.create({content:'別案件固有文',contacts:[contact('営業','draft','別案件営業固有文')]});
  const rows = [row,other], snapshot = JSON.stringify(rows);
  const dump = settings => book.dump(rows,[row.id],settings);
  const all = dump(true);
  const allMarkers = [news,selected,'旧原文固有文','現原文固有文','送信済固有文','旧支援固有文','現支援固有文',
    '同名別件固有文','不明固有文','旧営業固有文'];
  function verify(settings, allowed) {
    const json = dump(settings);
    const restored = book.read(json);
    for (const text of [json,book.markdown(restored)]) {
      assert.ok(text.includes(reason));
      assert.ok(!text.includes('別案件'));
      for (const marker of allMarkers) assert.equal(text.includes(marker), allowed.includes(marker), marker);
    }
    return restored[0];
  }
  assert.equal(dump(),dump(false));
  verify(false,[]);
  verify(true,allMarkers);
  verify({},[]);
  verify({source:true},['旧原文固有文','現原文固有文']);
  verify({news:true},[news]);
  verify({past:true},['送信済固有文','不明固有文']);
  verify({drafts:new Set([book.draftKey(other,0)])},[]);
  verify({drafts:new Set([book.draftKey(row,1,0)])},['旧支援固有文']);
  const drafts = new Set([book.draftKey(row,4)]);
  const restored = verify({drafts},[selected]);
  assert.equal(restored.contacts[0].state,'sent');
  assert.equal(restored.contacts[0].answer,'waiting');
  assert.equal(restored.contacts[4].state,'draft');
  assert.equal(restored.contacts[4].done,false);
  assert.equal(restored.contacts[4].answer,'none');
  assert.equal(restored.contacts[4].text,selected);
  assert.equal(book.outreach(restored)[0].saved.text,selected);
  assert.equal(book.seen(restored,await book.key(restored,news)).reason,reason);
  verify({drafts,news:true,past:true},[selected,news,'送信済固有文','不明固有文']);
  const repeated = book.edit(row,{...row,reason:'基本欄に書いた内容'});
  const limited = book.read(book.dump([repeated],[row.id],{drafts}))[0];
  assert.equal(limited.contacts[4].text,selected);
  assert.equal(limited.history.at(-1).before.contacts[4].text,'');
  assert.equal(limited.reason,'基本欄に書いた内容');
  const both = book.read(book.dump(rows,rows.map(item=>item.id),{drafts:new Set([book.draftKey(other,0)])}));
  assert.ok(both[0].contacts.every(c=>!c.text));
  assert.equal(both[1].contacts[0].text,'別案件営業固有文');
  const progress = book.judge(row,{action:'checking',progress:true,key,reason:'要員の返答待ち',news});
  const changed = book.read(book.dump([progress],[row.id],{drafts}));
  assert.equal(changed[0].contacts[4].text,selected);
  // Match the actual selected bodies rather than subtracting the totals.
  const replaced = book.read(dump({drafts:new Set([book.draftKey(row,2)])}))[0];
  const sameCount = book.replacementChanges(changed[0],replaced);
  assert.equal(sameCount.drafts.before,1);
  assert.equal(sameCount.drafts.after,1);
  assert.equal(sameCount.drafts.removed,1);
  assert.equal(sameCount.progress.removed,1);
  assert.equal(sameCount.decisions.removed,0);
  const redacted = book.replacementChanges(row,restored);
  assert.equal(redacted.drafts.removed,2);
  assert.ok(redacted.previous.removed > 0);
  assert.equal(redacted.decisions.removed,0);
  assert.ok(redacted.other.removed > 0);
  assert.ok(!JSON.stringify(redacted).includes('固有文'));
  const twin = contact('共通','draft','同じ下書き');
  const duplicate = book.create({contacts:[twin,twin]});
  const single = {...duplicate,contacts:[twin]};
  assert.equal(book.replacementChanges(duplicate,single).drafts.removed,1);
  assert.equal(book.replacementChanges(single,duplicate).drafts.removed,0);
  const revised = {...progress,history:progress.history.map(e=>e.progress ? {...e,reason:'他の経過'} : e)};
  assert.equal(book.replacementChanges(progress,revised).progress.removed,1);
  assert.equal(book.replacementChanges(progress,progress).progress.removed,0);
  assert.throws(()=>book.replacementChanges(row,other));
  const reading = book.markdown(changed);
  for (const marker of ['確認中の経過',reason,'要員の返答待ち']) assert.ok(reading.includes(marker));
  assert.ok(!reading.includes(news));
  assert.equal(all,dump(true));
  assert.equal(JSON.stringify(rows),snapshot);
  console.log('Offline selective export checks passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
