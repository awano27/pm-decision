// A suggestion may edit one complete sentence, never a substring found by chance.
// Offsets here and in HTMLTextAreaElement are UTF-16 code units.
const Revisions = (() => {
  const bullet = /^(?:[・●○■◆※*＊\-–—]|(?:[（(]?\d+[.．、）)]))[\t 　]*/u;
  const signature = /(?:^|[\r\n])[\t 　]*(?:[-－―─━—–]{2,}|[_＿=＝*＊~～〜◆◇]{3,}|(?:署名|引用|転送)\s*[:：]|[>＞]|From:|差出人[:：])/iu;
  const quoted = /[「」『』“”‘’"'<>＜＞]|(?:引用|転送)[:：]/u;
  const newline = /\r\n|[\r\n]/u;
  const actor = /が|(?:さん|様|氏|部長|課長|担当者?|先方|こちら|私|社|部|課|側|チーム|営業|開発|運用|QA|サポート)(?:は|で|にて|から|より)/u;

  function locate(body, sentence) {
    if (!sentence) return null;
    let found;
    for (const match of body.matchAll(/[^。\r\n!?！？；;]+[?？]?/gu)) {
      const text = match[0].trim();
      if (text !== sentence) continue;
      if (found) return null;
      const start = match.index + match[0].indexOf(text);
      const end = start + text.length;
      const prefix = bullet.exec(text)?.[0] || '';
      found = {start, end, prefix};
    }
    return found;
  }

  function evidence(body, finding, original) {
    const part = original ? finding.source : finding.reply;
    if (!part) return -1;
    const sentence = original ? finding.sourceSentence : finding.sentence;
    const range = locate(body, sentence);
    if (!range) return body.indexOf(part) === body.lastIndexOf(part) ? body.indexOf(part) : -1;
    const offset = (original ? finding.sourceAt : finding.at) ??
      (sentence.indexOf(part) === sentence.lastIndexOf(part) ? sentence.indexOf(part) : -1);
    return offset >= 0 && sentence.startsWith(part,offset) ? range.start + offset : -1;
  }

  // The range a person would retype. A finding names the word that carries the
  // state (「決定」); 「済み」 belongs to the same word and goes with it.
  function span(body, finding, original) {
    const start = evidence(body,finding,original);
    if (start < 0) return null;
    const part = original ? finding.source : finding.reply;
    let end = start + part.length;
    if (!/済み?$/u.test(part)) end += /^済み?/u.exec(body.slice(end))?.[0].length || 0;
    return {start, end, text:body.slice(start,end)};
  }

  // Before and after of a suggested sentence, split around the words that differ.
  function difference(before, after) {
    const a = Array.from(before), b = Array.from(after);
    const inWord = c => c !== undefined && !/[ぁ-ん\s、。,.!?！？・]/u.test(c);
    let head = 0, tail = 0;
    while (head < a.length && head < b.length && a[head] === b[head]) head++;
    while (tail < a.length - head && tail < b.length - head && a.at(-1 - tail) === b.at(-1 - tail)) tail++;
    while (head && inWord(a[head - 1])) head--;
    while (tail && inWord(a[a.length - tail])) tail--;
    const parts = list => [list.slice(0,head), list.slice(head,list.length - tail), list.slice(list.length - tail)]
      .map(x=>x.join(''));
    return {before:parts(a), after:parts(b)};
  }

  // Several separate edits read better when matching sentences are compared one by one.
  function comparison(before, after) {
    const split = text => text.match(/[^。\n]*[。\n]|[^。\n]+$/gu) || [];
    const a = split(before), b = split(after);
    const pairs = a.length === b.length ? a.map((part,i)=>[part,b[i]]) : [[before,after]];
    return pairs.map(([left,right])=>left === right ? {before:[left,'',''],after:[right,'','']} : difference(left,right));
  }

  // Mail clients can wrap one sentence across lines. A fragment such as
  // 「木曜の承認後、」 must not be left behind or accepted as a separate task.
  function wrapped(left,right) {
    if (!left || !right || bullet.test(right) || signature.test(right) || /[。！？!?；;]$/u.test(left)) return false;
    if (/^(?:との|と(?:いう|言|聞|伺|思)|ので|が[、,，])/u.test(right)) return true;
    return !/(?:です|ます|でした|ました|ません|ください|様|御中|各位|先生)$/u.test(left);
  }

  function editable(body, sentence) {
    const range = locate(body,sentence);
    if (!range || quoted.test(sentence) || signature.test(body.slice(0,range.end))) return null;
    // A quote or a mail header can run across several sentences.
    const lead = body.slice(0,range.start);
    if (/[「『“‘][^」』”’]*$/u.test(lead) || /(?:引用|転送)[:：][^\n]*$/u.test(lead) ||
        lead.split('"').length % 2 === 0 || lead.split("'").length % 2 === 0) return null;
    const before = lead.split(newline);
    const after = body.slice(range.end).split(newline,2);
    if (!before.at(-1).trim() && wrapped(before.at(-2)?.trim(),sentence)) return null;
    if (!after[0].trim() && wrapped(sentence,after[1]?.trim())) return null;
    return range;
  }

  // A sentence boundary alone does not make a rewrite safe. In particular,
  // unpunctuated clauses like 「参加し…」「共有して…」 can be independent work.
  // Accept a short nominal phrase with particles, and one final predicate.
  function nominal(text) {
    return text.length <= 90 && !/も|および|及び|兼|並び|又は|同時|後に|次第|条件|前提/u.test(text) &&
      /^(?:[一-龠々ァ-ヶーA-Za-zＡ-Ｚａ-ｚ0-9０-９_/／:：-]|まで|から|さん|あす|あした|きょう|この|の|を|は|に|が|で|へ)*$/u.test(text);
  }
  function singleAction(text) {
    const end = /(?:いたします|致します|します|する|です|送ります|お送りします)$/u.exec(text);
    return !!end && end.index > 0 && !actor.test(text) && !/[^午]後(?!日)/u.test(text) && nominal(text.slice(0,end.index));
  }
  function singleContact(sentence) {
    const text = sentence.replace(bullet,'');
    if (actor.test(text)) return false;
    const parts = text.split(/[、,，]/u);
    if (parts.length > 2 || (parts.length === 2 && (!/確認後$/u.test(parts[0]) || !nominal(parts[0])))) return false;
    const main = parts.at(-1).replace(/^改めて/u,'');
    const end = /(?:ご?連絡|ご?報告|お知らせ|通知)(?:いた|致)?します$/u.exec(main);
    return !!end && nominal(main.slice(0,end.index));
  }
  function singleWork(sentence) {
    const text = sentence.replace(bullet,'');
    if (!singleAction(text) || /さん|様|担当者/u.test(text)) return '';
    return text.match(/(提出|送付|出荷|発送|納品|反映|提供|申請|作成|修正|共有)(?:いた|致)?します$/u)?.[1] || '';
  }

  function replacement(body, suggestion) {
    const {sentence,corrected,text} = suggestion;
    const range = editable(body,sentence);
    if (!range) return null;
    const {start,end,prefix} = range;
    const stop = body[end] === '。' ? '。' : '';
    const old = sentence.slice(prefix.length);
    // Date-only edits are safe in a compound sentence. For a free-form rewrite,
    // keep clauses with separate requests, greetings or signatures for manual editing.
    if (!corrected && (!singleAction(old) || /[:：／/](?![0-9０-９])/u.test(old))) return null;
    const next = corrected ? corrected.slice(prefix.length) : text.replace(/。$/u,'');
    if (!next || next === old || (corrected && !corrected.startsWith(prefix))) return null;
    if (!corrected && body.includes(next)) return null;
    return {start:start + prefix.length, end:end + stop.length, before:old + stop, after:next + stop,
      sentence:prefix + next};
  }
  // A new day immediately followed by a new time is one added deadline.
  // Keep the comparison's separate offsets and all editable differences intact.
  function forDisplay(findings) {
    const rows = [];
    for (const f of findings) {
      const day = rows.at(-1);
      if (day?.kind === 'date' && f.kind === 'date' && !day.source && !f.source &&
          !day.corrected && !f.corrected && day.sentence === f.sentence && day.sourceSentence === f.sourceSentence &&
          day.at + day.reply.length === f.at && day.title.endsWith('日を確認してください') &&
          day.title.replace(/日を確認してください$/u,'時刻を確認してください') === f.title) {
        rows[rows.length-1] = {...day,reply:day.reply+f.reply,
          title:day.title.replace(/日を確認してください$/u,'日時を確認してください')};
      } else rows.push(f);
    }
    return rows;
  }
  return {locate,evidence,span,difference,comparison,editable,replacement,singleContact,singleWork,forDisplay};
})();
