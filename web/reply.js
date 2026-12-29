// Static patterns, aliases and wording come from kimeru/reply_check.py.
// No DOM, writer, network, storage, or environment access.
const ReplyCheck = (() => {
  "use strict";
  const rules = __KIMERU_REPLY_RULES__;
  // The same short texts are read by many rules. Answers are kept for one check only.
  const kept = new Set();
  function remember(read) {
    const known = new Map();
    return text => {
      let value = known.get(text);
      if (value === undefined) {
        if (!known.size) kept.add(known);
        known.set(text, value = read(text));
      }
      return value;
    };
  }
  // One compiled expression per rule, whether it is asked for one match or for all.
  // Texts without any word that the rule needs never reach it.
  const LONG = " ".repeat(1000);
  function pattern(source, needs) {
    const every = new RegExp(source, "gu");
    let used = false;
    function ready(text) {
      if (needs && !needs.some(word => text.includes(word))) return false;
      // V8 compiles an expression twice, for the first text and again for the second,
      // unless the first is long. Compiling is most of the time a short message takes.
      if (!used) used = every.test(LONG) || true;
      every.lastIndex = 0;
      return true;
    }
    return {every, exec: remember(text => ready(text) ? every.exec(text) : null), test: remember(text => ready(text) && every.test(text))};
  }
  const rx = Object.fromEntries(Object.entries(rules.patterns).map(([k, v]) => [k, pattern(v, rules.needs[k])]));
  const all = (key, text) => {
    if (!rx[key].test(text)) return [];
    rx[key].every.lastIndex = 0;
    return text.matchAll(rx[key].every);
  };
  const first = (key, text) => rx[key].exec(text)?.[0].trim() || "";
  const sub = (key, text, value) => rx[key].test(text) ? text.replace(rx[key].every, value) : text;
  const blank = (key, text, space) => sub(key, text, m => space.repeat(m.length));
  const known = word => Object.hasOwn(rules.topics, word);
  const topic = remember(text => {
    const found = Array.from(all("topic", text));
    // 「解体する手配」 prepares the dismantling: the work is the verb before the preparation.
    while (found.length > 1 && rules.groundwork.includes(found.at(-1)[0]) &&
      rules.groundworkLinks.includes(text.slice(found.at(-2).index + found.at(-2)[0].length, found.at(-1).index))) found.pop();
    const hits = found.map(m => m[0]).reverse();
    return hits.find(h => !rules.generic.includes(h)) || hits[0] || "";
  });
  // Spell a name one way before comparing it.
  const spelled = new RegExp(rules.synonyms.map(([word]) => word).join("|"), "u");
  const plain = remember(text => {
    const name = text.normalize("NFKC");
    return spelled.test(name) ? rules.synonyms.reduce((t, [word, usual]) => t.replaceAll(word, usual), name) : name;
  });
  const contents = text => Array.from(all("content", text), m => m[0]);

  // Characters shared by two spellings of a name, e.g. 作業計画 and 計画.
  const termsOf = remember(text => {
    const result = new Set();
    for (const run of contents(plain(text).toLowerCase())) {
      if (run.length === 1) result.add(run);
      for (let i = 0; i < run.length - 1; i++) result.add(run.slice(i, i + 2));
    }
    return result;
  });
  const common = (a, b) => [...a].filter(t => b.has(t));

  function condition(text) {
    const limit = rx.threshold.exec(text), party = ":" + first("party", text);
    const rate = rx.percent.exec(text);
    if (rate && rx.thresholdEnding.test(text.slice(rate.index + rate[0].length))) return text.slice(0, rate.index) + "#%" + party;
    if (rx.pairComplete.test(text) && !rx.gateWord.test(text)) return sub("pairTail", text, "") + party;
    if (limit && rx.thresholdEnding.test(text.slice(limit.index + limit[0].length))) {
      const subject = text.slice(0, limit.index);
      return (rules.topics[topic(subject)] || contents(plain(subject)).join("")) + "#" + limit[2] + party;
    }
    if (/届い|届けば|到着/u.test(text)) return "到着" + party;
    // 「停電があったとき」 and 「停電がある場合」 name the same event.
    const event = contents(sub("notCondition", plain(text), " ")).join("");
    const key = rx.budgetExceeded.test(text) ? "予算超過" : rx.recovered.test(text) ? "復旧" :
      rules.topics[topic(text)] || event || text;
    return (rx.negativeGate.test(text) ? "!" : "") + key + party;
  }
  // What has to happen for a condition to hold, and whether it must not happen.
  function eventOf(value) {
    // 「支障がなければ」 and 「平気なら」 are one condition; neither denies anything.
    const text = plain(value).replace(/(?:問題|支障)[がはも]?な(?:ければ|い場合)/gu, "大丈夫なら"), denied = [words("gateDenied", text).length % 2, has("gateBefore", text), has("gateEvery", text)].join();
    const found = words("eventWord", sub("date", sub("gateEnd", text, ""), "、")).map(w => sub("gateAll", w, ""));
    const named = found.filter(w => !has("gateLight", w));
    return [(named.length ? named : found).at(-1) || "", denied];
  }
  // Whether two conditions wait for the same thing. 「増えた」 and 「減った」 share their
  // subject only, so a verb that differs is a different condition whatever it means.
  function sameEvent(a, b) {
    const [[one, denied], [two, other]] = [eventOf(a), eventOf(b)];
    const ways = [a, b].map(t => rules.needs.contactMethod.filter(w => t.includes(w)));
    if (denied !== other || (ways.every(w => w.length) && ways[0].join() !== ways[1].join())) return false;
    if (one === two) return true;
    const heads = [one, two].map(w => has("content", w.slice(0, 1)) ? first("content", w) : "");
    if (heads.every(Boolean)) {
      // 「機械がとまる」 and 「機械がうごく」: a verb in kana follows its subject.
      const verbs = [one, two].map((w, i) => first("gateVerb", w.slice(heads[i].length)).slice(1)).map(v => has("gateLight", v) ? "" : v.slice(0, 2));
      if (heads[0] === heads[1] && verbs[0] !== verbs[1]) return false;
      const [short, long] = heads[1].length < heads[0].length ? [heads[1], heads[0]] : heads;
      if (long.startsWith(short) || (short.length > 1 && long.endsWith(short))) return true;
    } else if (!heads.some(Boolean) && one.slice(0, 2) === two.slice(0, 2)) return true;
    const counts = [a, b].map(t => (plain(t).match(/[0-9]+/g) || []).join());
    return [...ideasOf(one)].some(x => [...ideasOf(two)].some(y => near(x, y))) ||
      ([a, b].every(t => has("remaining", t)) && counts[0] === counts[1] && counts[0] !== "");
  }

  // 「採点前」 in a reply to 「採点が終わったら」.
  function tooEarly(condition, text) {
    const [event, denied] = eventOf(condition), noun = first("content", event);
    return noun && denied.split(",")[1] === "false" ? new RegExp(escaped(noun) + "(?:する|の)?前(?![日回提])", "u").exec(text)?.[0] || "" : "";
  }
  function sameCondition(a, b) {
    const [left, right] = [condition(a), condition(b)];
    // The subject alone may agree, as in 「予約が埋まったら」 and 「予約が空いたら」.
    return left === right && (!a || !b || left.includes("#") || /^!?(?:復旧|予算超過):/u.test(left) || sameEvent(a, b));
  }
  const completion = (fact, claim) => claim === "お願いしてあります" ? "依頼:false" :
    (rules.topics[topic(claim)] || fact.topic) + ":" + /^(決定|確定)$/u.test(claim.slice(0, 2));
  const objectKey = value => value.normalize("NFKC").toLowerCase().replace(/ /g, "").replace(/見積(?:も?り)?書?$/u, "見積");
  function environmentKey(value) {
    const key = objectKey(value).replace(/環境$/u, "");
    return Object.hasOwn(rules.environments, key) ? rules.environments[key] : key;
  }
  function documentName(value) {
    const name = sub("datePrefix", value, "");
    return name && first("object", name) === name ? name : value;
  }

  function scope(text) {
    const claims = new Map();
    for (const [sentence] of all("sentence", text)) {
      const hit = rx.scope.exec(sentence.trim());
      if (hit) {
        const item = hit[2].normalize("NFKC").trim().toLowerCase();
        claims.set(item, { text: hit[1], excluded: Boolean(hit[3]), sentence: sentence.trim() });
      }
    }
    return claims;
  }

  function* limits(text) {
    for (const [line] of all("sentence", text)) {
      const sentence = line.trim();
      if (rx.negative.test(sentence) || rx.question.test(sentence) || rx.date.test(sentence)) continue;
      const pair = rx.approvalPair.exec(sentence);
      if (pair) {
        const work = rx.approvalWork.exec(sentence.replace(pair[0], ""));
        if (work && pair[1] !== pair[2]) {
          const key = ["condition", work[1], pair[4], ...[pair[1], pair[2]].sort()];
          yield [key, {sentence, token: pair[3], value: rx.both.test(pair[3])}];
        }
      } else if (rx.upperBound.test(sentence)) {
        const unit = rx.perGroup.exec(sentence);
        const count = unit && rx.headcount.exec(sentence.replace(unit[0], ""));
        if (count) {
          const key = ["target", count[1], unit[1] || unit[2]];
          yield [key, {sentence, token: count[2], value: Number(count[2].slice(0,-1).normalize("NFKC"))}];
        }
      }
    }
  }

  const dateKey = remember(token => {
    const value = token.normalize("NFKC").replace(/\s+/g, "")
      .replace(/(\d{1,2})月(\d{1,2})日?/, "$1/$2")
      .replace("曜日", "曜").replace("本日", "今日").replace("週の", "週").replace(/中$/, "");
    if (Object.hasOwn(rules.days, value)) return rules.days[value];
    if (value === "正午") return "12:00";
    if (["翌営業日", "次の営業日", "次営業日"].includes(value)) return "1営業日";
    const time = rx.clock.exec(value);
    if (time && time[0] === value) {
      const [, period, hour, minute, half, colon] = time;
      const h = period ? Number(hour) % 12 + (period === "午後" ? 12 : 0) : Number(hour);
      return h + ":" + (minute || colon || (half ? "30" : "0")).padStart(2, "0");
    }
    return value.replace(/(^|\/)0(?=[0-9])/g, "$1");
  });

  function dateType(key) {
    if (key.includes(":")) return "clock";
    return rules.periods.includes(key) ? "period" : "date";
  }

  // Noun phrases with the particle that states their role, as written.
  const phrasesOf = text => Array.from(all("phrase", text)).filter(m => !rx.vagueNoun.test(m[1]) || m[1].length > 3)
    // 「英語版だけ公開」 omits を after だけ.
    .map(m => [m[2] || !rx.content.test(text.slice(m.index + m[0].length, m.index + m[0].length + 1)) ? m[2] : "を", m[1]]);

  function verbOf(text) {
    // The last predicate, including one outside the listed vocabulary.
    let found = ["", "", -1], covered = 0;
    for (const m of all("deed", text)) {
      covered = m.index + m[0].length;
      if (!rx.supportNoun.test(m[1])) found = [m[1], m[1], m.index];
    }
    for (const m of all("verb", text)) {
      if (m.index >= covered && (!rx.supportVerb.test(m[1]) || rx.putIn.test(m[1] + m[2])))
{
        // In 「全巻移します」 only the last character begins the verb.
        const word = m[1].length > 1 && rx.kanji.test(text.slice(Math.max(0, m.index - 1), m.index)) ? m[1].slice(-1) : m[1];
        found = [word + (m[2].replace(/[っん]$/u, "") || (m[0].endsWith("し") ? "し" : "")), rules.stems[word] || word, m.index + m[1].length - word.length];
      }
    }
    return found;
  }

  function clausesOf(sentence) {
    // A request may also list its tasks with と.
    const result = [];
    for (const m of all("clause", sentence)) {
      let start = 0;
      if (!rx.joint.test(sentence)) {
        for (const item of all("listJoin", m[0])) {
          const end = item.index + item[0].length;
          result.push({index: m.index + start, text: m[0].slice(start, end)});
          start = end;
        }
      }
      result.push({index: m.index + start, text: m[0].slice(start)});
    }
    return result;
  }

  const premiseOf = text => first("beforeApproval", text) || first("beforeWork", text) || first("condition", text);

  function boundary(left, right) {
    // Two complete statements ("work") or items that share a verb ("list").
    const premise = premiseOf(left), after = premiseOf(right);
    // 「霧なら欠航、晴れなら運航」 states one outcome for each case.
    if (premise && after && left.startsWith(premise) && right.startsWith(after) &&
        [left.slice(premise.length), right.slice(after.length)].every(t => topic(t) || verbOf(t)[0])) return "work";
    if ((premise && left.endsWith(premise)) || (after && right.endsWith(after))) return "";
    if (rx.nominalList.test(left) && first("nominalList", left) !== left) return "list";
    const one = rx.listItem.exec(left), two = rx.listItem.exec(right);
    if (!one || rx.destination.test(left) || rx.awaiting.test(right) || rx.adverbial.test(left) ||
        rx.forecastObject.test(left) || rx.exception.test(left)) return "";
    if (rx.statusTail.test(left)) return two ? "work" : "";
    if (rx.continued.test(left) || rx.contrast.test(left)) {
      // A bare 「集計し、報告します」 is one flow. Two tasks each name their object.
      if (rx.date.test(left) && rx.date.test(right)) return "work";
      return [left, right].every(t => phrasesOf(t).some(([role]) => role && "はをもが".includes(role)) ||
        premiseOf(t) || rx.regardless.test(t) || rx.topical.test(t)) ? "work" : "";
    }
    if (!two || rx.firm.test(left) || rx.question.test(left)) return "";
    // 「貸出は24日まで、返却先は相談中」: the first item already has its value.
    if (rx.date.test(one[2]) && !rx.date.test(right) && rx.statusOnly.test(two[2])) return "work";
    return (one[1] === two[1] || two[1] === "も") && (one[2].trim() || one[1] === "を") ? "list" : "";
  }

  function actOf(text) {
    // The action that a predicate names, if it names one: 印刷 in 「総務で印刷します」.
    const word = topic(text) || verbOf(text)[0];
    return rx.supportNoun.test(word) ? "" : word;
  }

  const bareTails = ["", "が", "で", "に", "にて", "です"];

  function postOf(clause) {
    // Read 「(work)は(worker)」. Whether the value is a worker depends on the whole list.
    const m = rx.post.exec(clause);
    if (!m) return null;
    const work = sub("postLead", m[1], ""), tail = m[5] || "", adverb = m[3] || "";
    let who = sub("postOwn", m[4], ""), start = m[1].length + m[2].length + adverb.length;
    if (rx.nameStem.test(adverb)) {
      start -= adverb.length;
      who = adverb + who;
    }
    const known = /^(?:さん|くん)/u.test(clause.slice(start + who.length)) ||
      who.split(rx.postJoin.every).some(name => rx.crew.test(name) || rx.crewName.test(name));
    if (!work || premiseOf(clause) || rx.date.test(who) || rx.roomName.test(who) || rules.nonOwners.includes(who) ||
        /(?:さん|くん|様|氏|先)$/u.test(work) || wholeDate.test(work) || rx.self.test(work) || rx.other.test(work) ||
        (/^に(?!て|$)/u.test(tail) && !rx.entrusted.test(tail))) return null;
    if (!known && (rx.statusWord.test(who) || topic(who) || rx.vagueNoun.test(who) || (rx.placeName.test(who) && !topic(work)) ||
        /[0-9０-９A-Za-zＡ-Ｚａ-ｚ]/u.test(who) || (!bareTails.includes(tail) && !rx.lightVerb.test(tail)))) return null;
    // 「総務が受付」 puts the worker first.
    if (rx.crew.test(work) || (m[2] === "が" ? rx.crewName.test(work) : !known && rx.crewUnit.test(work))) return null;
    // 「総務の佐藤さん」 is shown as 佐藤, as elsewhere.
    const full = who.replace(/(?<!皆)(?:様|氏|部長|課長)$/u, "");
    const name = rx.postJoin.test(full) ? full : full.split("の").at(-1);
    return {work, full, who: name, at: start + full.length - name.length, tail, bare: bareTails.includes(tail),
      known: known || rx.postHint.test(tail)};
  }

  const postsOf = remember(sentence => {
    // The entries of a list that gives each task its worker, by the offset of their clause.
    // Values in one list are of one kind. One recognizable worker tells what the others are.
    // An entry that stands alone is kept for comparison with a list, and must be recognizable itself.
    const found = new Map();
    let run = [];
    const close = () => {
      if (run.some(([, post]) => post.known)) {
        let act = "";
        for (const [start, post] of [...run].reverse()) {
          act = actOf(post.tail) || (post.bare ? act : "");
          found.set(start, {...post, act, listed: run.length > 1});
        }
      }
      run = [];
    };
    for (const m of all("clause", sentence)) {
      const post = postOf(m[0].trim());
      if (post && !(post.tail === "に" && !rx.entrusted.test(sentence)))
        run.push([m.index, {...post, at: m.index + m[0].length - m[0].trimStart().length + post.at}]);
      else close();
    }
    close();
    return found;
  });

  function sameCrew(a, b) {
    // 「総務」 and 「総務部」, or 「佐藤」 and 「総務の佐藤」, are one worker. The reply (b) may shorten a name.
    const one = (x, y) => {
      const left = x.split("の"), right = y.split("の");
      return x === y || right.includes(x) || left.includes(y) || left.at(-1) === right.at(-1) ||
        sub("crewUnit", x, "") === y || sub("crewUnit", y, "") === x || (y.length > 1 && x.startsWith(y));
    };
    const [left, right] = [a, b].map(t => objectKey(t).split(rx.postJoin.every));
    return left.length === right.length && left.every(x => right.some(y => one(x, y)));
  }

  function workParts(sentence) {
    // Read right to left to carry the shared predicate in a parallel list
    // (「原稿は火曜、資料は金曜に提出」), keeping original sentence offsets.
    const clauses = clausesOf(sentence), posts = postsOf(sentence), parts = [];
    let end = sentence.length, inherited = "";
    for (let i = clauses.length - 1; i > 0; i--) {
      const left = clauses[i - 1].text.trim(), right = clauses[i].text.trim();
      const predicate = inherited || right;
      let independent = rx.noContact.test(left) || rx.noContact.test(right) ||
        (rx.cancelled.test(left) && rx.date.test(left) && rx.date.test(right)) ||
        (rx.timeSpan.test(left) && rx.negative.test(right)) ||
        ([left, right].every(t => rx.env.test(t) && rx.date.test(t)) && (rx.fixed.test(left) || rx.tentative.test(left))) ||
        (rx.unavailable.test(right) && (rx.firm.test(left) || rx.capability.test(left))) ||
        ([left, right].every(t => rx.duration.test(t) && !rx.clock.test(t))) ||
        ([left, right].every(t => rx.eventName.test(t) && rx.date.test(t))) ||
        ([left, right].every(t => rx.env.test(t) && rx.date.test(t)) && !topic(predicate)) ||
        (topic(left) && rx.assigned.test(left) && topic(right) && (rx.owner.test(right) || rx.assigned.test(right))) ||
        (rx.otherCase.test(right) && topic(left) && topic(right));
      if (!independent && (rx.linkedWork.test(left) || rx.nominal.test(left)) &&
          (rx.owner.test(left) || rx.date.test(left)) &&
          (rx.owner.test(right) || rx.addressee.test(right)) && topic(right) && !rx.condition.test(right)) independent = true;
      if (rx.namedService.test(left) && rx.namedService.test(right) &&
          topic(left) && topic(right) && !rx.condition.test(left)) independent = true;
      if ((rx.eventName.test(left) && rx.date.test(left) && left.endsWith("は") && rx.passiveRequest.test(right)) ||
          (rx.passiveRequest.test(left) && rx.scheduleTask.test(right)) ||
          (rx.joinedAction.test(left) && rx.date.test(left) && rx.object.test(right) && rx.contactMethod.test(right) && topic(right)))
        independent = true;
      if (!independent && !rx.condition.test(left)) {
        independent = (rx.statusEnd.test(left) && rx.namedClause.test(right) &&
          ["fixed", "tentative", "unsettled"].some(k => rx[k].test(right))) ||
          (rx.distinctScope.test(left) && topic(right) && ["extent", "site", "object"].some(k => rx[k].test(left) && rx[k].test(right))) ||
          (rx.platform.test(left) && rx.platformEnd.test(left) && topic(left) && topic(right) && rules.topics[topic(left)] !== rules.topics[topic(right)]) ||
          (rx.referredActions.test(left) && rx.owner.test(left) && (rx.owner.test(right) || rx.assigned.test(right)) && topic(right));
      }
      if (([left, right].every(t => rx.platform.test(t) && rx.date.test(t)) ||
           [left, right].every(t => rx.component.test(t) && rx.effort.test(t))) &&
          ["fixed", "tentative", "provisional"].some(k => rx[k].test(left))) independent = true;
      if (!independent && !rx.condition.test(left) && (topic(right) || rx.finding.test(right))) {
        independent = (rx.anotherStatus.test(left) && topic(left) && rx.echo.test(right) &&
          ["fixed", "tentative", "underway", "established"].some(k => rx[k].test(right))) ||
          (rx.date.test(left) && rx.date.test(right) && rx.headline.test(right) &&
          (topic(left) || rx.edition.test(left)) && !rx.edition.test(right)) ||
          (rx.additionalSubject.test(left) && topic(left) && !rx.heading.test(left) && ((rx.date.test(right) && !rx.date.test(left)) || rx.threshold.test(right)));
      }
      if (!independent && rx.joinedAction.test(left)) {
        if ((rx.date.test(left) || rx.contactMethod.test(left)) && topic(right) && !rx.condition.test(left)) {
          independent = rules.topics[topic(left)] !== rules.topics[topic(right)];
        } else if (rx.owner.test(left)) {
          const tail = sentence.slice(clauses[i].index, end);
          independent = rx.owner.test(tail) && topic(tail);
        }
      }
      const above = posts.get(clauses[i - 1].index), listed = above?.listed && posts.has(clauses[i].index);
      if (listed) independent = false;
      const kind = listed ? (above.bare ? "list" : "work") : independent ? "" : boundary(left, right);
      if (kind) independent = kind === "work";
      else if (!independent) {
        if (!rx.date.test(left) || !rx.date.test(right) || rx.condition.test(left)) continue;
        independent = (rx.conjunction.test(left) && topic(left)) || rx.nominal.test(left) ||
          (rx.headline.test(left) && topic(left) !== topic(right));
        const parallel = ["object", "edition", "env", "owner"].some(k => rx[k].test(left) && rx[k].test(right));
        const editions = rx.edition.test(left) && rx.edition.test(right) && rx.handIn.test(predicate);
        if (!(independent || parallel) || !(topic(predicate) || editions)) continue;
      }
      const start = clauses[i].index;
      parts.push([start, sentence.slice(start, end), inherited]);
      end = clauses[i - 1].index + clauses[i - 1].text.length;
      inherited = independent ? "" : predicate;
    }
    parts.push([0, sentence.slice(0, end), inherited]);
    return parts.reverse();
  }

  function facts(text, source = false) {
    const result = [];
    let speaker = "", intro = "";
    for (const match of all("sentence", text)) {
      const sentence = match[0].trim();
      const named = rx.speaker.exec(sentence);
      if (named) {
        speaker = named[1];
        intro = sentence;
        continue;
      }
      const ending = rx.commits.exec(sentence);
      const firmEnding = (rx.firm.test(sentence) || (ending && !rx.notCommit.test(ending[1]))) && !rx.question.test(sentence);
      let editionDocument = "", near = {owner: "", dates: new Set()};
      const body = blank("greeting", sentence, " ");
      const posts = postsOf(body), opening = posts.size ? Math.min(...posts.keys()) : 0;
      for (const [offset, part, inherited] of workParts(body)) {
        const post = posts.get(offset) || (!offset && opening < part.length && posts.get(opening)) || null;
        const inList = Boolean(post?.listed);
        const raw = sub("negativeLead", part.trim(), "").trim();
        // Blank out where a decision was made and the span of data, keeping offsets.
        const s = blank("period", blank("decidedAt", raw, "　"), "　");
        // 「挿絵を直して、目次を確認してください」 asks for both.
        const request = rx.question.test(inherited || s) || (rx.continued.test(s) && rx.question.test(sentence));
        const phrase = s + inherited;
        const unavailable = rx.assurance.test(phrase) ? "" : first("unavailable", phrase);
        const withoutQualifier = sub("unsettled", phrase, "");
        const disclaimerOnly = withoutQualifier !== phrase && !rx.tentative.test(withoutQualifier);
        const unfinished = first("uncompleted", phrase);
        const denial = sub("requirement", sub("uncompleted", withoutQualifier, ""), "");
        const negative = rx.negative.test(denial.replace(/て(?:も|は)?(?:構い|かまい)ません/gu, "").replaceAll("かもしれません", ""));
        const gate = rx.waitAction.test(s) ? first("pendingGate", s) : "";
        const refused = unavailable || gate || rx.condition.test(s) || rx.requirement.test(s) ? "" : first("refusal", s);
        if (!s || (request && !source) || (disclaimerOnly && !(rx.echo.test(s) && topic(s)) &&
            (!source || !(rx.date.test(s) || rx.listItem.test(s)))) ||
            (negative && !unavailable && !gate && !refused) || rx.noContact.test(phrase)) continue;
        // Prerequisite dates and activity dates are disjoint, even for the
        // same token. Offsets refer to the unmodified text of this sentence.
        const premise = sub("beforePremise", gate || premiseOf(s), "").trim();
        const start = s.indexOf(premise), end = start + premise.length;
        const main = premise ? s.slice(0, start) + " " + s.slice(end) : s;
        const predicate = inherited || main;
        // In 「更新は木曜まで、印刷は土曜までに頼みます」 only the
        // request is shared. Each item keeps its own action.
        let own = "";
        if (inherited) {
          const item = rx.listItem.exec(main.trim()), shared = rx.listItem.exec(inherited.trim());
          const [value, rest] = [item ? item[2] : "", shared ? shared[2] : inherited].map(t =>
            sub("interval", sub("date", t, ""), "").replace(/^(?:まで|から|に|で|の)+/u, ""));
          const bare = rx.bareAction.exec(value.trim());
          if (topic(value) || (bare && !rx.crew.test(bare[1]) && rx.bareAction.test(rest.trim()))) own = topic(value) || bare[1];
          else if (!topic(rest) && !verbOf(rest)[0]) {
            const head = item ? main.trim().slice(0, item[0].length - item[2].length - item[1].length) : main.trim().replace(/と$/u, "");
            const plainHead = sub("object", head, " ");
            own = topic(plainHead) || verbOf(plainHead + "お願い")[0];
          }
          if (rx.supportNoun.test(own)) own = "";
        }
        const activity = sub("reported", sub("organization", sub("object", predicate, " "), " ")
          .split(rx.reportedRequest.every, 1)[0], " ");
        let word = (unavailable && topic(activity.split(unavailable)[0])) || topic(activity);
        const [verb, verbTopic, verbAt] = verbOf(blank("date", activity, " "));
        if (own) word = own;
        else if (verb && !(topic(verb) && verb.endsWith(topic(verb))) && (!word ||
            (verb.length > 1 && verb === verbTopic && verbAt + verb.length > activity.lastIndexOf(word) + word.length))) word = verb;
        if (word && first("statusWork", activity).startsWith(word))
          word = topic(sub("statusWork", activity, "")) || word;
        const starting = rx.startActivity.exec(activity);
        if (starting && rules.topics[word] === "開始") word = starting[1];
        if (word === "開始" && ["テスト", "会議"].includes(rules.topics[first("headline", main)]))
          word = first("headline", main);
        const delivery = rx.replyDelivery.exec(activity);
        if (delivery) word = delivery[1];
        if (word === "追加" && rx.namedService.test(main)) word = topic(activity.replaceAll("追加", "")) || word;
        if (!word || rules.generic.includes(word)) word = first("headline", premise) || word || topic(premise);
        if (!word && rx.edition.test(s) && (s.includes("出します") || sentence.includes("締め"))) {
          word = predicate.includes("出します") ? "出します" : sentence.includes("締めです") ? "締めです" : "";
        }
        word ||= first("install", main);
        let scopeClaim = rx.platform.test(main) || rx.object.test(main) ? first("scopeLabel", main) : "";
        if (word && !known(word) && rx.supportNoun.test(word)) word = "";
        const finding = first("finding", predicate);
        const established = finding ? first("established", predicate) : "";
        if (finding && (established || rx.provisional.test(predicate) ||
            (predicate.includes("調査中") && finding === "影響"))) {
          word = "";
          scopeClaim = finding;
        }
        if (!word && !scopeClaim && (predicate.includes("候補") || rx.fixed.test(predicate))) {
          const names = [...all("namedOption", predicate)];
          if (names.length === 1) scopeClaim = names[0][0];
        }
        word ||= scopeClaim;
        if (inList || (post && rx.crewUnit.test(post.full) && (!word || post.full.includes(word)))) {
          // The worker's own name, or the next entry's task, is not this task.
          word = post.act || topic(post.work) || verbOf(post.work + "お願い")[0];
          word = own = rx.supportNoun.test(word) ? "" : word;
          scopeClaim = "";
        }
        const dates = new Map(), requirements = new Map();
        const base = offset + part.trimEnd().length - raw.length;
        for (const hit of all("date", s)) {
          const token = hit[0].trim(), key = dateKey(token);
          const target = start <= hit.index && hit.index < end ? requirements : dates;
          if (!target.has(key)) target.set(key, []);
          target.get(key).push([token, base + hit.index]);
        }
        let who = rx.destination.test(main) && !rx.firm.test(main) ? null :
          rx.roleNote.exec(main) || rx.assigned.exec(main) || rx.namedWorker.exec(main) || rx.owner.exec(main) || rx.sends.exec(main) ||
          rx.senderName.exec(main) || rx.teamContext.exec(main) ||
          (inherited && (rx.owner.test(inherited) || rx.agent.test(inherited)) ? rx.listOwner.exec(main) : null) ||
          rx.agent.exec(main);
        if (request && who && rx.earlierWork.test(main.slice(who.index + who[0].length))) who = null;
        let owner = who?.slice(1).find(Boolean) || "";
        owner = owner.replace(/(?<!皆)(?:様|氏|部長|課長)$/u, "");
        const matches = [...all("object", s)];
        const documents = [...new Set(matches.map(m => documentName(m[0])))];
        let document = documents.length === 1 ? documents[0] : "";
        if (!documents.length) document = first("namedService", s) || first("phase", s) || first("scheduleTask", s);
        if (!word && document && request) word = first("requestDelivery", predicate);
        const handIn = document && !word ? first("handIn", predicate) : "";
        word ||= handIn || (owner ? first("assignment", main) : "");
        const edition = first("edition", s);
        if (edition && !documents.length && !rx.otherCase.test(s)) document = editionDocument;
        editionDocument = edition ? document : "";
        if (Object.hasOwn(rules.topics, owner) || owner.endsWith("環境") ||
            rules.nonOwners.includes(owner) || owner === document || topic(owner) || rx.statusWord.test(owner) ||
            (owner === "QA" && rules.topics[word] === "復旧") ||
            (owner === "運用" && rx.channelOwner.test(main))) owner = "";
        if (owner && rx.passiveSubject.test(main.slice(who.index +
            (who[0].endsWith(owner) ? who[0].length : who[0].indexOf(owner) + owner.length)))) owner = "";
        let ownerAt = null;
        if (owner) {
          const position = who.index + who[0].indexOf(owner);
          ownerAt = base + position + (premise && position > start ? premise.length - 1 : 0);
        }
        if (inList) [owner, ownerAt] = [post.who, post.at];
        const tentative = request || unavailable || rx.forecastObject.test(predicate) ? "" :
          first("tentative", predicate) || first("unsettled", predicate) || first("approximate", predicate) ||
          first("provisional", predicate) || (finding && predicate.includes("調査中") && "調査中") ||
          first("capability", predicate);
        const done = request || unfinished ? [] : Array.from(all("done", predicate))
          .filter(m => predicate[m.index - 1] !== "未").map(m => m[0]);
        let firm = established || first("firm", predicate) || handIn || scopeClaim || (dates.size ? first("nominal", predicate) : "");
        if (documents.length && main.includes("するのは") && main.endsWith("です") && word) firm ||= word;
        if (word && !firm && (rx.commitScope.test(predicate) || rx.destination.test(predicate))) firm = word;
        if (!firm && (word || rx.listItem.test(main.trim()))) firm = (dates.size && first("scheduled", predicate)) || first("fixed", predicate);
        if (!firm && firmEnding && !inherited && base + s.length < sentence.length)
          firm = first("joinedAction", predicate);
        if (!firm && (word || inList)) {
          const commits = rx.commits.exec(predicate);
          if (commits && !rx.notCommit.test(commits[1])) firm = commits[0].trim();
          else if (firmEnding && !inherited && rx.continued.test(s) && !rx.statusTail.test(s)) firm = word;
        }
        // 「…とのこと、待機します」 promises the last clause itself.
        const report = rx.reported.exec(predicate);
        const tail = report ? predicate.slice(report.index + report[0].length) : "";
        const reported = report && !(firm && /^[、,，]/u.test(tail) && tail.includes(firm));
        if (refused || request || unavailable || tentative || unfinished || gate || reported || rx.delegated.test(predicate) || rx.relying.test(predicate)) firm = "";
        // The verb after the last entry of a list is what the replier does. The others
        // have a worker of their own, unless that worker is the replier.
        if (inList && inherited && !rx.self.test(owner)) firm = "";
        let actions = [word];
        if (rx.joint.test(activity)) {
          const named = new Map();
          for (const [t] of all("topic", activity)) {
            if (!rules.generic.includes(t)) named.set(rules.topics[t], t);
          }
          if (named.size > 1) actions = [...named.values()];
        }
        const environments = [...new Set(Array.from(all("env", s), m => m[0].trim()))];
        const weeks = [...dates.keys()].filter(k => rx.weekName.test(k));
        const days = [...dates.keys()].filter(k => rx.dayName.test(k));
        const separatedWeek = weeks.length === 1 && days.length === 1;
        if (separatedWeek) {
          dates.delete(weeks[0]);
          dates.set(weeks[0] + days[0], dates.get(days[0]));
          dates.delete(days[0]);
        }
        const shared = actions.length > 1 || environments.length > 1 || documents.length > 1 || separatedWeek;
        let nouns = main;
        for (const value of [owner, word, ...Array.from(dates.values(), t => t[0][0])])
          if (value) nouns = nouns.replaceAll(value, " ");
        for (const key of ["statusWord", "supportUse", ...rules.directFields]) nouns = sub(key, nouns, " ");
        const phrases = phrasesOf(main);
        const listed = inherited || rx.echo.test(s) ? rx.listItem.exec(s) : null;
        let value = (listed && rx.bareValue.exec(listed[2])?.[1]) || "";
        if (value && (["date", "statusWord", "interval"].some(k => rx[k].test(value)) || topic(value))) value = "";
        const valueAt = value ? base + listed[0].length - listed[2].length : null;
        let namedWork = nouns;
        for (const [role, p] of phrases)
          if (role && "でにへ".includes(role)) namedWork = namedWork.replaceAll(p, " ");
        let label = phrases.filter(([role, p]) => role && "はをもが".includes(role) && !rx.vagueNoun.test(p) &&
          first("date", p) !== p && p !== owner).at(-1)?.[1] || "";
        let terms = [namedWork, label, nouns].map(termsOf).find(t => t.size) || new Set();
        if (inList) [label, terms] = [post.work, termsOf(post.work)];
        if (!(word || label || dates.size || done.length || owner || firm || rx.duration.test(main) ||
            rx.quantity.test(main) || rx.exception.test(main))) continue;
        let pairs = actions.map(action => [action, document]);
        if (actions.length === 1 && documents.length > 1 && dates.size <= 1 &&
            matches.slice(1).every((m, i) => rx.join.test(
              s.slice(matches[i].index + matches[i][0].length, m.index).trim()))) {
          pairs = documents.map(name => [word, name]);
        }
        for (let [action, name] of pairs) {
          const generic = Boolean(action) && action === word && (word === verb || word === own) && !known(word);
          let category = rules.topics[action] || (generic ? (word === verb ? verbTopic : own) : handIn || action === "出します" ? "提出" : action && !scopeClaim ? "担当" : scopeClaim);
          if (rx.install.test(action)) category = "導入";
          if (rx.requestDelivery.test(action)) category = "送付";
          if (["調査", "確認", "検討"].includes(category) && rx.feasibility.test(main)) category = "可否確認";
          if (category === "依頼" && rx.assignmentRequest.test(main)) {
            const work = topic(sub("assignmentRequest", main, ""));
            if (work) { category = rules.topics[work]; action = work; }
          }
          result.push({
            post, line: match.index, text: raw, base: s, whole: raw === body.trim(), generic, label, refused, value, valueAt, terms, phrases, near, inherited,
            sentence, word: action, topic: category,
            context: first("platform", main) || (rx.effort.test(main) ? first("component", main) : ""),
            established, separatedWeek,
            echo: first("echo", predicate), unit: sub("countPrefix", first("quantity", s), ""),
            cancelled: dates.size ? first("cancelled", s) : "", event: first("eventName", main),
            sequence: first("sequence", s).replaceAll("の", ""),
            env: environments[0] || "", environments, shared,
            dates, requirements, owner, ownerAt, offset: base, condition: premise, tentative, done, firm, request, document: name, documents,
            other: rx.otherCase.test(s), edition, unavailable, speaker, intro, underway: unfinished || first("underway", main)
          });
        }
        near = {owner: owner || near.owner, dates: new Set([...near.dates, ...dates.keys()])};
      }
    }
    return result;
  }

  function statements(found) {
    const items = found.filter(f => !f.refused);
    if (items.length !== 2) return items;
    const [work, note] = items;
    if (work.word && work.sentence !== note.sentence && !work.owner && note.owner &&
        rx.endOfName.test(note.text) && !note.other && work.topic === "有効化" && note.text.startsWith("設定変更")) {
      Object.assign(work, {speaker: note.owner, intro: note.text});
    }
    if (rx.note.test(note.text) && work.word && note.word && work.sentence !== note.sentence &&
        !work.condition && !note.other && !note.condition && !work.shared) {
      return [{...work, condition: note.text, conditionLine: note.sentence, requirements: note.dates}];
    }
    return items;
  }

  const subjects = ["document", "edition", "env", "context", "sequence", "event", "owner", "condition"];
  const subjectKey = (key, value) => key + ":" +
    (key === "condition" ? condition(value) : key === "env" ? environmentKey(value) :
      key === "context" ? rules.aliases[objectKey(value)] || objectKey(value) : objectKey(value));

  function indexFacts(before) {
    const groups = new Map([["", before]]), index = new Map();
    for (const fact of before) {
      if (fact.topic) {
        if (!groups.has(fact.topic)) groups.set(fact.topic, []);
        groups.get(fact.topic).push(fact);
      }
    }
    for (const [name, facts] of groups) {
      const evidence = facts.filter(f => f.firm || f.tentative || f.request || f.owner ||
        f.done.length || f.dates.size || f.unavailable || f.condition || f.underway || f.unit);
      const group = evidence.length ? evidence : facts, bySubject = new Map();
      for (const f of group) {
        for (const field of subjects) {
          if (!f[field]) continue;
          const key = subjectKey(field, f[field]);
          if (!bySubject.has(key)) bySubject.set(key, []);
          bySubject.get(key).push(f);
        }
      }
      index.set(name, {group, bySubject});
    }
    return index;
  }

  const alike = (a, b) => Boolean(a && b) && (a.endsWith(b) || b.endsWith(a));
  const sameWork = (old, next) => old.topic === next.topic || ((old.generic || next.generic) && alike(old.topic, next.topic));
  const overlaps = (fact, next) => !fact.terms.size || common(fact.terms, next.terms).length > 0;

  function countTerms(items) {
    const seen = new Map();
    for (const f of items) for (const t of f.terms) seen.set(t, (seen.get(t) || 0) + 1);
    return seen;
  }

  function narrow(options, next) {
    // Prefer the task whose nouns the reply repeats. Common nouns decide nothing.
    if (options.length < 2 || !next.terms.size) return options;
    const seen = countTerms(options);
    const scores = options.map(f => {
      const counts = common(next.terms, f.terms).map(t => seen.get(t)).filter(n => n < options.length).sort((a, b) => a - b);
      return Math.floor(counts.reduce((sum, n) => sum + 1 / n, 0) * 1e6 + 0.5);
    });
    const best = Math.max(...scores);
    return best ? options.filter((_, i) => scores[i] === best) : options;
  }

  function distribute(before, after) {
    // 「錨も網も処分します」 speaks about two tasks when the message lists them apart.
    const seen = countTerms(before);
    return after.flatMap(next => {
      const pair = rx.alsoPair.exec(next.base) || rx.andPair.exec(next.base), tasks = [];
      for (const name of pair && next.documents.length < 2 ? pair.slice(1) : []) {
        const terms = termsOf(name);
        const found = before.filter(f => common(terms, f.terms).some(t => seen.get(t) === 1));
        if (found.length === 1) tasks.push([name, terms, found[0]]);
      }
      if (tasks.length !== 2 || tasks[0][2] === tasks[1][2]) return [next];
      return tasks.map(([name, terms], i) => ({...next, post: next.post && {...next.post, work: name}, label: name, terms, shared: true, whole: false,
        document: first("object", name), phrases: next.phrases.filter(([, p]) => p !== tasks[1 - i][0])}));
    });
  }

  // The worker that a statement names, also one that only its place in the sentence tells.
  const workerOf = fact => fact.owner || (fact.post && rx.crewUnit.test(fact.post.who) ? fact.post.who : "");
  const entryOf = fact => [fact.line, fact.post.at, fact.post.work].join(":");

  function matchPosts(before, after) {
    // Tie each task of a list of workers to the task of the same name in the message.
    // Returns the statements of the message by the entry of the reply.
    const tasks = found => [...new Map(found.filter(f => f.post && workerOf(f)).map(f => [entryOf(f), f])).values()]
      .flatMap(f => f.post.work.split(rx.postWorks.every).map(name => [name, f]));
    const told = tasks(after), asked = tasks(before);
    const result = new Map(), named = new Map(), taken = new Set(), holding = new Map(), rest = [];
    const tie = (next, i) => {
      const key = entryOf(next);
      result.set(key, [...result.get(key) || [], asked[i][1]]);
    };
    asked.forEach(([name], i) => {
      const key = objectKey(name);
      named.set(key, named.has(key) ? null : i);
      for (const term of termsOf(name)) {
        if (!holding.has(term)) holding.set(term, []);
        holding.get(term).push(i);
      }
    });
    for (const [name, next] of told) {
      const i = named.get(objectKey(name)) ?? null;
      if (i === null) rest.push([name, next]);
      else {
        taken.add(i);
        tie(next, i);
      }
    }
    for (const [name, next] of rest) {
      const sizes = new Map();
      for (const term of termsOf(name)) {
        // A word that many tasks share tells none of them.
        const found = holding.get(term) || [];
        if (found.length < 9) for (const i of found) if (!taken.has(i)) sizes.set(i, (sizes.get(i) || 0) + 1);
      }
      const most = Math.max(...sizes.values()), best = [...sizes.keys()].filter(i => sizes.get(i) === most);
      if (best.length === 1) tie(next, best[0]);
    }
    const sided = f => rx.self.test(workerOf(f)) || rx.other.test(workerOf(f));
    for (const [, next] of told) {
      const key = entryOf(next), found = result.get(key);
      if (found && (sided(next) || found.some(f => sided(f) || !(f.post.listed || next.post.listed)))) result.delete(key);
    }
    return result;
  }

  function bindValues(before, after) {
    // In 「説明は経理」 the bare value is an owner if the message uses it as one.
    const owners = new Set(before.map(f => f.owner).filter(Boolean));
    for (const fact of [...before, ...after]) {
      const {value} = fact;
      if (!value || fact.owner) continue;
      if (owners.has(value) || rx.crew.test(value)) {
        const own = termsOf(value);
        Object.assign(fact, {owner: value, ownerAt: fact.valueAt, terms: new Set([...fact.terms].filter(t => !own.has(t)))});
      } else if (fact.phrases.every(([, p]) => p !== value)) fact.phrases = [...fact.phrases, ["で", value]];
    }
  }

  function namedTask(before, options, next, after) {
    // Follow the named object when the reply gives it another task's verb,
    // unless another statement already accounts for that object.
    if (options.length !== 1) return options;
    // The name a sentence gives its task outweighs a verb that another task also uses.
    if (next.label && options[0].label !== next.label) {
      const named = before.filter(f => f.label === next.label);
      if (named.length === 1 && after.filter(r => r.label === next.label).length === 1) return named;
    }
    if (!next.terms.size) return options;
    const old = options[0], seen = countTerms(before);
    const unique = fact => common(fact.terms, next.terms).some(t => seen.get(t) === 1);
    if (unique(old) || ["document", "edition", "env"].some(k => next[k] && subjectKey(k, next[k]) === subjectKey(k, old[k]))) return options;
    const others = before.filter(f => f !== old && unique(f));
    if (others.length !== 1) return options;
    const claimed = after.some(r => r !== next && sameWork(others[0], r) && common(r.terms, others[0].terms).length);
    return claimed ? options : others;
  }

  function candidates(index, next) {
    // Never break a tie with a matching date or relative order in the source.
    const {group, bySubject} = index.get(next.topic) || index.get("");
    let options = group;
    if (next.topic && !index.has(next.topic) && next.firm && rx.extraAction.test(next.text) &&
        !next.shared && !next.environments.length && !next.document && !next.condition) return [];
    if (!index.has(next.topic) && ["連絡", "共有"].includes(next.topic)) {
      const name = first("reportName", next.text);
      if (name) {
        const same = group.filter(f => ["連絡", "共有"].includes(f.topic) && first("reportName", f.text) === name);
        if (same.length) options = same;
      }
    }
    if (next.dates.size && next.topic && index.has(next.topic)) {
      for (const field of ["document", "env"]) {
        const key = subjectKey(field, next[field]);
        if (next[field] && !bySubject.has(key)) {
          const omitted = (index.get("").bySubject.get(key) || []).filter(f => !f.topic && f.dates.size);
          if (omitted.length) { options = omitted; break; }
        }
      }
    }
    if (options.length > 1 && next.dates.size) {
      if (next.echo && (!index.has(next.topic) || rx.accepted.test(next.text))) {
        const scheduled = options.filter(f => f.dates.size);
        if (scheduled.length === 1) options = scheduled;
      }
      const same = options.filter(f => Boolean(f.cancelled) === Boolean(next.cancelled));
      if (same.length) options = same;
    }
    if (options.length > 1 && next.unit) {
      const counted = options.filter(f => f.unit === next.unit);
      if (counted.length) options = counted;
    }
    if (options.length > 1 && rx.regardless.test(next.text)) {
      const conditional = options.filter(f => f.condition && (f.request || f.firm));
      if (conditional.length === 1) options = conditional;
    }
    for (const field of subjects) {
      if (field === "owner") options = narrow(options, next);
      if (options.length < 2) break;
      if (next[field]) {
        const key = subjectKey(field, next[field]);
        const matches = options === group ? bySubject.get(key) : options.filter(f => subjectKey(field, f[field]) === key);
        if (matches?.length) options = matches;
      }
    }
    if (next.other || !index.has(next.topic)) {
      options = options.filter(f => f.other === next.other ||
        ["document","env"].some(k => next[k] && objectKey(next[k]) === objectKey(f[k])));
    }
    return options;
  }

  function restriction(text, next, pattern) {
    for (const [line] of all("sentence", text)) {
      const clause = line.trim();
      if (!rx[pattern].test(clause)) continue;
      if (rx.otherCase.test(clause) && !rx.otherCase.test(next.text)) continue;
      if (pattern === "noSend" && !rx.otherCase.test(clause) && next.other) continue;
      const different = [["object", "document"], ["env", "env"]].some(([key, field]) => {
        const value = first(key, clause);
        return value && next[field] && objectKey(documentName(value)) !== objectKey(next[field]);
      });
      if (!different) return clause;
    }
    return "";
  }

  function alternatives(source, old, next, blocked) {
    let ack = rules.copy.receipt;
    if (old.tentative && !rx.firm.test(old.text) && Array.from(source).length <= 90 &&
        /^[^。、,，\r\n!?！？<>]+。?$/u.test(source)) {
      const statement = old.text.replace(/です$/, "");
      if (/(見込み|予定|想定|見通し)$/u.test(statement)) ack = statement + "とのこと、承知しました。";
    }
    const sentence = next.sentence;
    const options = [{ text: ack, commitment: false, label: rules.copy.receiptLabel, sentence }];
    if (!blocked) {
      let offer = rules.copy.offer;
      if (old.topic === "復旧" && next.topic === "公開") {
        offer = (old.env ? old.env + "の" : "") + "復旧を確認後、" + next.word + "可否をご連絡します。";
      }
      options.push({ text: offer, commitment: true, label: rules.copy.offerLabel, sentence });
    }
    return options;
  }

  function dateTitle(next, key, requirement = false) {
    let word = requirement ? topic(next.condition) : next.word;
    let document = [next.document, next.edition].filter(Boolean).join("の");
    if (first("audienceOnly", document)) {
      // 「乗客向け」 is no document. What is meant for them follows it.
      const rest = first("nameRest", next.text.slice(next.text.indexOf(document) + document.length));
      document = rest && document + rest;
    }
    const prefix = requirement ? "" : document || next.env;
    if (!requirement && rx.periodLength.test(next.text) && key.endsWith("日"))
      return (prefix ? prefix + "の" : "") + "日数";
    const suffix = dateType(key) === "date" ? "日" : "時刻";
    if (word === "出します") word = "提出";
    else if (first("kanaEnd", word)) {
      // 「送る日」 and 「添え日」 read badly after a name. The usual noun does not.
      word = known(word) ? rules.topics[word] : "";
      if (first("kanaEnd", word)) word = "";
    }
    word = [word, next.topic || ""].find(w => w.length > 1 && !first("kanaEnd", w)) || "";
    return (prefix ? prefix + "の" : "") + (word || "作業") + suffix;
  }

  function compareDates(old, next, field, editable, add) {
    const previous = old[field] || new Map();
    const grouped = new Map(), counts = new Map();
    for (const k of next[field].keys()) {
      const type = dateType(k);
      counts.set(type, (counts.get(type) || 0) + 1);
    }
    for (const [k, group] of previous) {
      const type = dateType(k);
      if (!grouped.has(type)) grouped.set(type, []);
      grouped.get(type).push(group[0]);
    }
    const span = [];
    for (const [pattern, edge, unit] of [["timeSpan", "clock", "時刻"], ["daySpan", "date", "日"]]) {
      const keys = [...next[field].keys()].filter(k => dateType(k) === edge);
      if (field !== "dates" || !rx[pattern].test(old.text || "") || !rx[pattern].test(next.text) ||
          keys.length !== 2 || grouped.get(edge)?.length !== 2) continue;
      span.push(...keys);
      for (const [i, key] of keys.entries()) {
        const [before, sourceAt] = grouped.get(edge)[i], [token, at] = next[field].get(key)[0];
        if (dateKey(before) !== key)
          add("date", before, token, {title: (i === 0 ? "開始" : "終了") + unit + "を確認してください", sourceAt, at, windowEdge: true});
      }
    }
    // A day stated once for two steps of a sentence covers both of them.
    const nearby = (field === "dates" && old.near?.dates) || new Set();
    for (const [key, tokens] of next[field]) {
      if (span.includes(key) || (nearby.has(key) && !grouped.has(dateType(key)))) continue;
      if (previous.has(key)) {
        if (field === "dates" && editable && !old.shared && old.firm && next.firm &&
            previous.size === 1 && next[field].size === 1 && tokens.length === 1 && previous.get(key).length === 1) {
          const [was, sourceAt] = previous.get(key)[0], [now, at] = tokens[0];
          if (old.sentence.startsWith(was + "までに", sourceAt) && next.sentence.startsWith(now + "に", at))
            add("date", was + "までに", now + "に", {sourceAt, at, deadline: true, ...rules.scopeChanges.deadline});
        }
        continue;
      }
      const [token, at] = tokens[0];
      const title = dateTitle(next, key, field === "requirements");
      let choices = grouped.get(dateType(key)) || [];
      if (choices.length > 1) {
        // A value the reply also keeps is not the one that changed.
        const dropped = choices.filter(c => !next[field].has(dateKey(c[0])));
        if (dropped.length) choices = dropped;
      }
      if (choices.length > 1) {
        add("ambiguous", "", token, {
          title: "どの" + title + "のことか確認してください",
          detail: rules.ambiguity + "　" + choices.slice(0, 4).map(v => v[0]).join(" ／ "), candidates: choices.map(v => v[0])
        });
        continue;
      }
      const details = {title: title + "を確認してください", at};
      if (field === "requirements") {
        details.sentence = next.conditionLine || next.sentence;
        details.sourceSentence = old.conditionLine || old.sentence;
      }
      let prior = "";
      if (choices.length) {
        [prior, details.sourceAt] = choices[0];
        if (editable && tokens.length === 1 && counts.get(dateType(key)) === 1) {
          const line = details.sentence || next.sentence;
          if (dateType(key) !== "clock" || !rx.daypartPrefix.test(line.slice(0, at)))
            details.corrected = line.slice(0, at) + prior + line.slice(at + token.length);
        }
      }
      add("date", prior, token, details);
    }
  }

  function destinations(text) {
    const result = new Map();
    for (const [part] of all("clause", text)) {
      const dates = [...all("date", part)], people = [...all("recipient", part)];
      if (dates.length === 1 && people.length === 1) {
        const day = dateKey(dates[0][0]);
        result.set(day, result.has(day) ? null : people[0][0]);
      }
    }
    return result;
  }

  function* scopeChanges(old, next) {
    const reporting = rules.reporting.includes(next.topic);
    if (reporting) {
      const progress = first("progress", old.text), complete = first("resultReport", next.text);
      if (progress && complete && !rx.resultReport.test(old.text)) yield ["report", progress, complete];
    }
    const key = t => rules.aliases[objectKey(t)] || objectKey(t);
    for (const field of ["platform", "recipient", "site", "periodPart"]) {
      if (field === "recipient" && !reporting) continue;
      const left = field === "recipient" && old.condition ? old.text.replace(old.condition, " ") : old.text;
      const right = field === "recipient" && next.condition ? next.text.replace(next.condition, " ") : next.text;
      const original = Array.from(all(field, left), m => m[0]);
      if (!original.length) continue;
      if (field === "recipient" && old.dates.size > 1 && next.dates.size > 1) {
        const receivers = destinations(left);
        for (const [day, person] of destinations(right)) {
          const prior = receivers.get(day);
          if (person && prior && prior !== person) yield [field, prior, person];
        }
        continue;
      }
      const allowed = new Set(original.map(key));
      const following = Array.from(all(field, right), m => m[0]);
      const current = new Set(following.map(key)), removed = original.filter(t => !current.has(key(t)));
      if (field === "periodPart" && removed.length && following.length === 1 && allowed.has(key(following[0]))) {
        const token = following[0], only = first("exclusivePart", right.slice(right.indexOf(token) + token.length));
        if (only) yield [field, removed[0], token + only];
      }
      for (const token of following) {
        if (allowed.has(key(token))) continue;
        const change = field === "site" && !removed.length ? "siteExpanded" : field;
        yield [change, removed.length === 1 ? removed[0] : original[0], token];
        break;
      }
    }
  }

  function explicitFields(fact) {
    // Pair amounts by unit, never by appearance in a list.
    const values = new Map(), text = fact.text;
    for (const field of rules.directFields) {
      const hits = Array.from(all(field, text));
      if (hits.length !== 1) continue;
      const token = hits[0][0], key = objectKey(token);
      const unit = field === "quantity" ? key.replace(/^[0-9]+/u, "") : "";
      values.set(field + ":" + unit, [field, token, key]);
    }
    const ordinals = [...all("ordinal", text)];
    if (ordinals.length === 1) {
      const [token, nth, count, weekday] = ordinals[0];
      values.set("ordinal:" + weekday, ["ordinal", token, Number((nth || count).normalize("NFKC"))]);
    }
    const exceptions = [...all("exception", text)];
    if (exceptions.length === 1) {
      const token = exceptions[0][0];
      values.set("exception:", ["exception", token, !token.includes("除")]);
    }
    if (fact.condition && !fact.conditionLine) {
      const end = fact.sentence.indexOf(fact.condition, fact.offset) + fact.condition.length;
      const premises = fact.sentence.slice(0, end);
      const paired = [...all("gateWord", premises)].length >= 2 || rx.pairComplete.test(premises);
      const joins = paired ? [...all("joinGate", premises)] : [];
      if (joins.length === 1) {
        const token = joins[0][0];
        values.set("combination:", ["combination", token, rx.allGates.test(token)]);
      }
    }
    const named = first("groupOnly", text) || first("outsideGroup", text);
    if (named) values.set("outsideGroup:" + named.replace(/だけ$|のみ$|以外$/u, ""),
      ["outsideGroup", named, named.endsWith("以外")]);
    const duties = [...all("requirement", text)];
    if (duties.length === 1) {
      const [token, subject, mode] = duties[0];
      values.set("requirement:" + subject, ["requirement", token, rx.required.test(mode)]);
      const who = rx.approver.exec(text.slice(0, duties[0].index));
      if (who) values.set("approver:" + subject, ["approver", who[1], objectKey(who[1])]);
    }
    const companies = [...all("company", text)];
    if (companies.length === 1 && !fact.condition)
      values.set("company:", ["company", companies[0][0], objectKey(companies[0][0])]);
    const spans = [...all("period", text)];
    if (spans.length === 1) {
      const key = objectKey(spans[0][0]).replace(/直近|過去|の|間|分/gu, "").replace(/[かヶカケ]月/gu, "か月");
      values.set("period:", ["period", spans[0][0], key]);
    }
    for (const [key, done] of [["withoutStep", false], ["withStep", true]])
      for (const m of all(key, text)) values.set("step:" + (rules.topics[m[1]] || m[1]), ["step", m[0], done]);
    const durations = [...all("duration", sub("clock", sub("threshold", text, " "), " "))];
    if (durations.length === 1) {
      const [token, amount, unit, half, rest, other] = durations[0];
      const units = {"時間": 3600, "分": 60, "秒": 1};
      let seconds = Number(amount.normalize("NFKC")) * units[unit];
      if (half) seconds += units[unit] / 2;
      if (rest) seconds += Number(rest.normalize("NFKC")) * units[other];
      values.set("duration:", ["duration", token, seconds]);
    }
    const rates = [...all("percent", text)];
    if (rates.length === 1) {
      const [token, number, operator] = rates[0];
      values.set("threshold:%", ["threshold", token, Number(objectKey(number)) + ":" + operator.replace("を超す", "を超え")]);
    }
    const thresholds = [...all("threshold", text)];
    if (thresholds.length === 1) {
      const [token, number, unit, operator] = thresholds[0];
      // For whole units, "more than 10" and "at least 11" have one boundary.
      const direction = ["を超え", "を超す", "超", "を上回", "以上"].includes(operator) ? "min" : "max";
      let value = Number(number.normalize("NFKC")), inclusive = operator.startsWith("以");
      if (rules.wholeUnits.includes(unit) && !inclusive) {
        value += direction === "min" ? 1 : -1;
        inclusive = true;
      }
      values.set("threshold:" + unit, ["threshold", token, direction + ":" + value + ":" + inclusive]);
    }
    return values;
  }

  function compareFields(old, next, add) {
    let changed = false;
    const fields = explicitFields(old);
    for (const [key, [field, token, value]] of explicitFields(next)) {
      if (!fields.has(key)) continue;
      const [, previous, prior] = fields.get(key);
      if (prior === value || (field === "outsideGroup" && !value)) continue;
      const kind = ["step", "threshold", "requirement", "approver", "exception", "combination"].includes(field) ? "condition" : "target";
      let label = rules.scopeChanges[field];
      const limits = [previous, token].map(t => { const m = rx.threshold.exec(t); return m?.[0] === t ? m : null; });
      if (field === "threshold" && limits.every(Boolean) && objectKey(limits[0][1]) === objectKey(limits[1][1]) &&
          prior.slice(0, 3) === value.slice(0, 3)) {
        const [, number, unit, operator] = limits[1];
        label = {...label, title: rules.boundary.title, detail: "「" + token + "」では" + number + unit +
          rules.boundary[operator.startsWith("以") ? "included" : "excluded"]};
      }
      add(kind, previous, token, label);
      changed = true;
    }
    return changed;
  }

  function kin(a, b) {
    // Names of one kind differ only at one end: 検索画面 and 詳細画面, 会議室A and 会議室B.
    [a, b] = [plain(a), plain(b)];
    const [x, y] = [a, b].map(t => t.replace(/[A-Za-z0-9]{1,3}$/u, ""));
    return a.slice(-1) === b.slice(-1) || (x === y && x !== a && x !== b);
  }

  function replaced(a, b, old, next) {
    // Whether one named thing took the place of another, not just a shorter name.
    const [x, y] = [a, b].map(t => plain(t.replace(/の$/u, "")));
    if (!x || !y || plain(next.text).includes(x) || plain(old.text).includes(y)) return false;
    if (!common(termsOf(a), termsOf(b)).length || (kin(a, b) && x.at(-1) !== y.at(-1))) return true;
    let size = 0;
    while (size < Math.min(x.length, y.length) && x.at(-size - 1) === y.at(-size - 1)) size++;
    const heads = [x, y].map(t => t.slice(0, t.length - size).replace(/の$/u, ""));
    // 詳細な and 詳しい share a character; 第1 and 第2 differ in the number.
    const digits = heads.map(t => (t.match(/[0-9]+/gu) || []).join(","));
    const [p, q] = heads.map(t => new Set(t.replace(/[ぁ-ん]/gu, "")));
    const akin = digits[0] === digits[1] && common(p, q).length;
    return Boolean(size && heads.every(Boolean) && !akin && !heads.some(t => rx.vagueModifier.test(t)));
  }

  function comparePlaces(old, next, add) {
    // Compare the one place, partner, method or object that both sides state.
    const values = (fact, roles) => fact.phrases.filter(([role, p]) => roles.includes(role) &&
      !["", "さん", "様", "氏"].some(end => p === fact.owner + end) && !rx.date.test(p) && !rx.vagueNoun.test(p) &&
      !rx.statusWord.test(p) && !(fact.word && p.includes(fact.word)) && !rx.progress.test(p) && !rx.env.test(p) &&
      !(topic(p) && p.endsWith(topic(p))) && !rx.duration.test(p)).map(([, p]) => p);
    const swapped = (roles, key) => {
      const left = values(old, roles), right = values(next, roles);
      const one = left.filter(p => !plain(next.text).includes(plain(p)));
      const two = right.filter(p => !plain(old.text).includes(plain(p)));
      if (one.length !== 1 || two.length !== 1 || !((left.length === 1 && right.length === 1) || kin(one[0], two[0])) ||
          !replaced(one[0], two[0], old, next)) return false;
      add("target", one[0], two[0], rules.scopeChanges[key]);
      return true;
    };
    // 「中国語で」 and 「韓国語に」 fill one slot when the names are of one kind.
    return swapped(["で"], "place") || swapped(["に", "へ"], "place") || swapped(["を", "は", "も", "が"], "item") ||
      swapped(["で", "に", "へ", ""], "place");
  }

  function jobOf(fact) {
    // A short name for the task, with the words that tell it from others: 「港へ戻す積み荷」.
    const name = taskOf(fact), text = fact.base || "", at = name ? text.indexOf(name) : -1;
    const before = at > 0 ? rx.modifier.exec(text.slice(Math.max(0, at - 40), at)) : null;
    return before && !rx.date.test(before[0]) ? before[0] + name : name;
  }
  function taskOf(fact) {
    // The object and the action of a task, as the message writes them.
    if (!fact.phrases) return "";
    const {word, owner, post} = fact;
    if (post?.listed && post.work.includes(word)) return sub("datePrefix", post.work, "").replace(/^の/u, "");
    const action = word.length > 1 && first("content", word) === word ? word :
      Object.values(rules.topics).includes(fact.topic) ? fact.topic : "";
    const name = roles => {
      for (const role of roles) {
        for (const [r, phrase] of fact.phrases) {
          const p = sub("datePrefix", phrase, "").replace(/^の/u, "");
          if (r === role && p && !(owner && p.startsWith(owner))) return p;
        }
      }
      return "";
    };
    const object = name("をはもが"), subject = name("はもが");
    if (object && subject && action && object !== subject && object.endsWith(action)) return subject + "の" + object;
    if (object && object === action) {
      // 「利用者への周知は」 is about more than 周知.
      const place = name("へ"), whole = place + "への" + object;
      return place && fact.sentence.includes(whole) ? whole : object;
    }
    // 「切り替えの切替」 says one thing twice.
    const ideas = ideasOf(action);
    if (object) return !action || object.includes(action) || (ideas.size && subset(ideas, ideasOf(object))) ? object : object + "の" + action;
    const target = name("にへ");
    if (target && action) return target + "への" + action;
    const listed = rx.leadPhrase.exec(sub("datePrefix", fact.base, "").replace(/^の+/u, ""));
    return listed && (!action || listed[1].endsWith(action)) ? listed[1] : action;
  }

  // What everyday words mean, and what a message says with them.
  const has = (key, text) => Boolean(first(key, text));
  const wholeDate = new RegExp("^(?:" + rules.patterns.date + ")$", "u");
  const leads = Object.fromEntries(["date", "wholeDay", "partOfDay", "name"].map(k => [k, new RegExp("^(?:" + rules.patterns[k] + ")", "u")]));
  const starts = (key, text) => leads[key].exec(text);
  const escaped = text => text.replace(/[\\^$.*+?()[\]{}|/]/g, "\\$&");
  const anyOf = (keys, text) => keys.some(k => has(k, text));
  const words = (key, text) => Array.from(all(key, text), m => m[0]);
  const subset = (a, b) => [...a].every(v => b.has(v));
  const without = (set, ...texts) => {
    const drop = texts.map(termsOf);
    return [...set].filter(t => !drop.some(d => d.has(t)));
  };
  const status = rules.statusIdeas;
  const ideaOf = word => Object.hasOwn(rules.ideas, word) ? rules.ideas[word] : "";
  // Where a text names what it means. Many rules walk over the same parts.
  const ideaHits = remember(text => [...all("idea", text)]);
  const ideasOf = remember(text => {
    const result = new Set(ideaHits(text.normalize("NFKC")).map(m => ideaOf(m[0])));
    result.delete(rules.neutral);
    return result;
  });
  // Ideas that help tell tasks apart. Being settled or finished does not.
  const matters = text => [...ideasOf(text)].filter(i => !status.includes(i));
  const gistOf = remember(text => new Set([...termsOf(text), ...matters(text)]));
  const undated = fact => gistOf(sub("date", fact.text, " "));
  // The key of a date, reading 「夕方6時」 as 18:00.
  function moment(text, m) {
    const key = dateKey(m[0]), clock = /^([0-9]+):([0-9]+)$/.exec(key);
    return clock && Number(clock[1]) < 12 && has("evening", text.slice(Math.max(0, m.index - 3), m.index)) ?
      Number(clock[1]) + 12 + ":" + clock[2] : key;
  }
  // Every date of a text. 「4月7日」 also answers to 「7日」.
  function daysOf(text) {
    const keys = Array.from(all("date", text), m => moment(text, m));
    return new Set([...keys, ...keys.filter(k => /^[0-9]+\/[0-9]+$/.test(k)).map(k => k.split("/")[1] + "日")]);
  }
  const datesIn = text => words("date", text).map(dateKey);
  const thingsIn = text => words("thing", text).map(w => rules.things[w]);

  function survey(text) {
    const parts = Array.from(all("part", text), m => ({at: m.index, end: m.index + m[0].length, terms: gistOf(m[0]), text: m[0]}));
    // Parts with the same words, and which of these groups hold a term.
    const same = Map.groupBy ? Map.groupBy(parts, p => p.text) : parts.reduce((m, p) => m.set(p.text, [...(m.get(p.text) || []), p]), new Map());
    const groups = [...same.values()], holding = new Map();
    groups.forEach(([p], i) => p.terms.forEach(t => holding.has(t) ? holding.get(t).push(i) : holding.set(t, [i])));
    const name = plain(text), lower = name.toLowerCase();
    return {text, plain: lower, parts, groups, holding, told: new Map(), gaps: new Map(), ideas: ideasOf(text.replace(/(問題|支障)[がはも]な/gu, "$1な")),
      kanji: new Set(words("kanji", name)), numbers: new Set(lower.match(/[0-9]+|[a-z]+/g) || []),
      things: new Set(thingsIn(text.normalize("NFKC").toLowerCase() + " " + lower)), dates: daysOf(text)};
  }
  // Whether the other message already says this, perhaps with a related word.
  function already(value, said, strict = false) {
    const key = strict + value;
    if (!said.told.has(key)) said.told.set(key, restates(value, said, strict));
    return said.told.get(key);
  }
  function restates(value, said, strict) {
    let name = plain(value).toLowerCase();
    if (!name || said.plain.includes(name)) return true;
    const things = thingsIn(name);
    if (things.length && things.every(t => said.things.has(t))) {
      name = sub("thing", name, " ");
      return !has("content", name) || contents(name).every(run => already(run, said, strict));
    }
    if ((name.match(/[0-9]+|[a-z]+/g) || []).some(n => !said.numbers.has(n))) return false;
    const ideas = ideasOf(name);
    if (ideas.size) return subset(ideas, said.ideas) && contents(sub("idea", name, " ")).every(run => has("measure", run) || already(run, said));
    const letters = words("kanji", name), shared = letters.filter(c => said.kanji.has(c)).length;
    return letters.length > 0 && (strict && letters.length < 3 ? shared === letters.length : 2 * shared >= letters.length);
  }
  // Whether a statement contains an idea or a name that the other message lacks.
  function unsaid(value, said) {
    let text = value.normalize("NFKC");
    // A time of day before the clock is part of it.
    if ([...all("date", text)].some(m => !said.dates.has(moment(text, m)) &&
        !(has("evening", m[0]) && starts("date", text.slice(m.index + m[0].length))))) return true;
    // 「数通っ」 and 「数通り」 are one wording, however the verb ends.
    if (ideaHits(text).some(m => {
      const before = [...text.slice(0, m.index)].slice(-2);
      return ![rules.neutral, ...said.ideas].includes(ideaOf(m[0])) && !(before.length > 1 && said.plain.includes(before.join("") + m[0][0]));
    })) return true;
    text = sub("thing", text, m => said.things.has(rules.things[m]) ? " " : m);
    return contents(sub("notCondition", sub("idea", text, " "), " ")).some(run => !already(run, said) &&
      !anyOf(["self", "other", "light", "measure", "commonWord", "supportNoun"], run));
  }
  // Whether a reply names what each half of 「AがBして、CがDしたら」 names in that half, or in the other.
  function bothNeeds(text, reply) {
    const joint = rx.twoNeeds.exec(text);
    if (!joint || has("notBoth", text) || has("notBoth", reply)) return "";
    // 「通」 of 「全数通って」 is the verb, which may change its form.
    const end = joint.index + joint[0].length;
    const halves = [text.slice(0, end), text.slice(end)].map(half => words("needName", half).map(name => reply.indexOf(name)));
    if (halves.some(h => !h.length || h.includes(-1))) return "";
    const [one, two] = halves;
    return Math.max(...one) < Math.min(...two) ? "kept" : Math.max(...two) < Math.min(...one) ? "" : "swapped";
  }
  const overlapOf = (text, part, ...names) => without(new Set([...gistOf(text)].filter(t => part.terms.has(t))), ...names).length;
  // Whether the message already ties value b, not a, to what this part speaks about.
  function belongs(a, b, part, said, tie = false) {
    const [x, y] = [a, b].map(name => Math.max(-1, ...said.groups.filter(([p]) => p.text.includes(name)).map(([p]) => overlapOf(p.text, part, a, b))));
    return y >= 0 && y + Number(tie) > x;
  }
  // The action of a task when it is certain enough to call another one different.
  function actionIdea(fact) {
    const word = fact.word || "";
    if (!word) return "";
    const name = escaped(word), text = fact.text, test = pattern => new RegExp(pattern, "u").test(text);
    if (test(name) && !test(name + "(?![一-龠々ァ-ヶー])")) return "";
    if (test("[非未不無]" + name)) return "";
    // The word may be absent from a statement that inherits it.
    const at = text.indexOf(word);
    if (has("deniedDeed", text.slice(at < 0 ? word.length - 1 : at + word.length))) return "";
    // 「展示する化石」 names the fossils, not something to do.
    if (test(name + "(?:する|した|される|された)(?!こと|もの|の|とのこと|予定|方針|方向|見込|段取り|準備|用意|手配|支度|手はず|計画|想定|つもり|見通し|場合|とき|時|後|前|流れ|形|件|そう)[一-龠々ァ-ヶー]")) return "";
    const ideas = [...ideasOf(word)].sort();
    if (ideas.length) return ideas[0];
    return test(name + "(?:を?(?:する|し|され|お願|行|頼)|$|です|で[、,])") && rx.deedNoun.test(word) &&
      !Object.hasOwn(rules.ideas, word) && !has("supportNoun", word) ? word : "";
  }
  // 「確認せず」, right after the matched word.
  const deniedAt = (part, m) => has("deniedDeed", part.text.slice(m.index + m[0].length, m.index + m[0].length + 24));
  // Each matched text once, at its first place and in the order of the last ones.
  const once = found => [...new Map([...found].reverse().map(m => [m[0], m])).values()].reverse();
  const near = (a, b) => a === b || rules.near.some(group => group.split(" ").includes(a) && group.split(" ").includes(b));
  // Where the sentence around a place starts and ends.
  function lineAt(text, at) {
    const line = [...all("sentence", text)].find(s => s.index <= at && at < s.index + s[0].length);
    return line ? [line.index, line.index + line[0].length] : [0, 0];
  }
  const partAt = (said, at) => said.parts.find(p => p.at <= at && at < p.end) || said.parts.at(-1);
  // The part of the message about the same thing, or none when it is a guess.
  function closest(part, said, wanted = null, ignored = "") {
    const drop = termsOf(ignored), sizes = new Map();
    for (const t of part.terms)
      if (!drop.has(t)) for (const i of said.holding.get(t) || []) sizes.set(i, (sizes.get(i) || 0) + 1);
    let top = 0;
    for (const size of sizes.values()) if (size > top) top = size;
    const best = [...sizes].filter(([, size]) => size === top).map(([i]) => said.groups[i]);
    if (!wanted) return best.length === 1 && best[0].length === 1 ? best[0][0] : null;
    return best.filter(([p]) => wanted(p)).map(group => group.at(-1)).reduce((a, b) => a && a.at > b.at ? a : b, null);
  }
  // 「6隻に満たない」 and 「6隻未満」 set one limit.
  function limitOf(text) {
    const m = rx.limit.exec(plain(text));
    if (!m) return "";
    const high = /超|高|多|大き|長|より上|上回|以上/u.test(m[3]);
    let number = m[1], closed = m[3].startsWith("以");
    // 「10件を超えた」 counts from the eleventh.
    if (/^[0-9]+$/.test(number) && closed !== high) [number, closed] = [String(Number(number) + 1), high];
    return [number, m[2].replace(/^人/u, "名"), high, closed].join(":");
  }
  function sharedEnd(a, b) {
    let size = 0;
    while (size < Math.min(a.length, b.length) && a[a.length - size - 1] === b[b.length - size - 1]) size += 1;
    return size;
  }

  // Whether a difference is only another way to say the same thing.
  function doubtful(kind, a, b, old, next, extra, left, right) {
    if (extra.requested) return false;
    const at = right.text.indexOf(next.sentence);
    const spot = b ? at + (extra.at ?? next.sentence.indexOf(b)) : at + (next.offset || 0);
    const part = partAt(right, spot), joint = next.shared, oldText = old.text || "";
    if (kind === "target" && a && a === old.word && b === next.word) {
      // 「解体する手配をします」 arranges the same work that was asked for.
      if (rules.groundwork.includes(b) && rules.groundworkLinks.some(link => next.sentence.includes(a + link + b))) return true;
      const was = actionIdea(old), now = actionIdea(next), same = closest(part, left);
      if (same && !same.text.includes(a) && !oldText.includes(same.text) && !joint) return true;
      if ((has("weakVerb", a) && has("weakVerb", b)) || has("going", b) || (has("announce", oldText) && !old.request)) return true;
      // 「譜面をお願いします」 is answered by sending it.
      if ((old.request && !ideasOf(a).size && now === "送付" && already(a, right)) || oldText.includes(a + "中") ||
          (has("deadlineNoun", a) && ["送付", "提出", "納品"].includes(now))) return true;
      return !was || !now || near(was, now) || (["開始", "終了"].includes(now) && !["開始", "終了", "中止", "停止"].includes(was)) ||
        (ideasOf(oldText).has(now) && !has("feasibility", oldText));
    }
    if (kind === "date") {
      if (a) {
        // 「11月8日」 is repeated as 「8日」.
        if (dateKey(b) === dateKey(a).split("/").at(-1) + "日") return true;
        // 「夕方6時」 is 18:00.
        const [x, y] = [a, b].map(t => dateKey(t).split(":"));
        if (x.length === 2 && y.length === 2 && x[1] === y[1] && Number(x[0]) - Number(y[0]) === 12 &&
            has("evening", part.text.slice(0, Math.max(0, spot - part.at)))) return true;
        if ("月火水木金土日月".includes(a[0] + b[0]) && has("dayName", dateKey(a)) && left.text.includes("翌") && right.text.includes(a)) return true;
        if (joint && left.text.includes(b)) {
          // 「8時の点灯と20時の消灯、どちらも」: each time belongs to the words after it.
          const rest = part.text.slice(spot - part.at + b.length), own = rest.slice(0, rx.date.exec(rest)?.index);
          return belongs(a, b, {terms: gistOf(own)}, left);
        }
        return !joint && belongs(a, b, part, left, right.text.includes(a));
      }
      const length = /^([0-9]+)日(?:間)?$/u.exec(plain(b)), tail = part.text.slice(spot - part.at + b.length);
      if (length && Number(length[1]) % 7 === 0 &&
          new RegExp("(?<![0-9])" + Number(length[1]) / 7 + "週間", "u").test(plain(left.text))) return true;
      if (has("monthEnd", tail) && b.includes("月") && left.text.includes("月末")) return true;
      if (has("evening", b) && starts("date", tail)) return true;
      const now = actionIdea(next), from = spot - part.at + b.length, follow = part.text.slice(from, from + 1);
      return (has("content", follow) && !/^[0-9０-９]$/u.test(follow) && left.text.includes(b + follow)) || left.parts.some(p =>
        datesIn(p.text).includes(dateKey(b)) && (!now || ideasOf(p.text).has(now)));
    }
    if (kind === "target" && a && b && turned(a, b)) return true;
    if (kind === "target" && a && b && [...rates(oldText)].some(([key, m]) => m[0].includes(a) && rates(next.text).has(key))) return true;
    if (kind === "target" && a && b && old.offset != null && ["対象", "場所・相手・方法", "環境", "拠点"].includes(extra.aspect ?? "対象")) {
      if (left.text.includes(b)) {
        if (extra.aspect === "対象" && !joint && !left.parts.some(p => p.text.includes(a) && overlapOf(p.text, part, a, b))) return true;
        return b.includes(a) || a.includes(b) || (!joint && belongs(a, b, part, left, right.text.includes(a)));
      }
      const [x, y] = [a, b].map(plain);
      const size = sharedEnd(x, y), heads = [x, y].map(t => t.slice(0, t.length - size));
      let start = 0;
      while (start < Math.min(heads[0].length, heads[1].length) && heads[0][start] === heads[1][start]) start += 1;
      return already(start > 1 ? heads[1].slice(start) : heads[1], left);
    }
    if (kind === "owner") {
      const [x, y] = [a, b].map(t => (t || "").replace(/(?<=.)(?:側|さん|様|氏|くん|君|先生)$/u, ""));
      // 「座長の叔父」 is still 「座長」, and 「皆様」 answers 「私ども」.
      if (a && (b ? right.text.includes(a + "の" + b) : part.text.includes(a))) return true;
      if (a && b && has("self", a) && has("other", b + "様")) return true;
      if (b && (has("relativeDay", b) || (a && oldText.includes(b) && !has("crewName", a) &&
          !new RegExp(escaped(a) + "(?:さん|様|氏|くん)", "u").test(left.text)))) return true;
      if (b && has("other", b) && has("selfWorker", left.text)) return true;
      if (a && has("self", a) && has("self", b || "") && (has("echo", next.sentence) || has("reported", next.sentence))) return true;
      if (!b && (ideasOf(a).size || /[券品物書表票]$/u.test(a)) && !has("crewName", a)) return true;
      if (b) return x === y || (y.length > 1 && x.startsWith(y)) || (left.text.includes(y) && (!a || (!joint && belongs(a, b, part, left))));
      return new RegExp(escaped(a) + "[がは][^、。]{0,20}(?:とき|時|場合|たら|れば|なら)", "u").test(oldText);
    }
    if (kind === "condition") {
      if (!b) {
        // 「届き次第お伝えします」 is answered by waiting for the news.
        if (has("relying", right.text) && old.topic === "連絡" && !old.request) return true;
        // A limit that the reply states with another number is reported as a number.
        const limit = limitOf(a || "");
        if (limit && [...all("limit", plain(right.text))].some(m => limitOf(m[0]) === limit)) return true;
        const [value, unit] = limit.split(":"), stated = value &&
          [...all("limit", plain(right.text))].some(m => plain(m[2]) === unit || unit === "名");
        return !unsaid(stated ? sub("limit", plain(a), " ") : a || "", right);
      }
      if (a && limitOf(a) && limitOf(a) === limitOf(b) && !("title" in extra)) return true;
      // 「支障がなければ」 and 「平気なら」 are one condition; neither denies anything.
      const [x, y] = [a || "", b].map(t => t.replace(/(?:問題|支障)[がはも]?な(?:ければ|い場合)/gu, "大丈夫なら"));
      const halves = "title" in extra ? "" : bothNeeds(a || "", next.sentence);
      if (halves === "swapped" || (halves === "kept" && !unsaid(a, right) && !unsaid(b, left))) return halves === "kept";
      if (a && !sameEvent(a, b)) {
        // Both may stand on their own: 「増刷は」 「許しが出たら」 are two halves of one rule.
        const [[one, denied], [two, other]] = [eventOf(a), eventOf(b)];
        if (denied !== other || ![one, two].every(w => has("content", w.slice(0, 1))) || !already(one, right, true) ||
            !already(two, left, true) || words("condition", left.text).join(" ").includes(two.slice(0, 2))) return false;
      }
      const ideas = [ideasOf(a || ""), ideasOf(b)];
      const same = !("title" in extra) && ["negativeGate", "beforeApproval", "beforeWork", "regardlessOf", "joinGate", "likely"]
        .every(k => has(k, x) === has(k, y));
      if (same && ideas.every(i => i.size) && subset(ideas[0], right.ideas) && subset(ideas[1], left.ideas) &&
          (plain(b).match(/[0-9]+/g) || []).every(n => left.numbers.has(n)) && subset(daysOf(b), left.dates) && subset(daysOf(a), right.dates) &&
          !contents(b).some(n => has("crewName", n) && !already(n, left, true))) return true;
      const letters = words("kanji", sub("notCondition", plain(b), " ")), digits = text => (plain(text).match(/[0-9]+/g) || []).join(":");
      if (a && same && letters.length && 5 * letters.filter(c => left.kanji.has(c)).length >= 3 * letters.length &&
          subset(ideas[0], right.ideas) && subset(ideas[1], left.ideas) && subset(daysOf(b), left.dates) && subset(daysOf(a), right.dates) &&
          digits(a) === digits(b) && !contents(b).some(n => has("crewName", n) && !already(n, left, true))) return true;
      return same && !unsaid(y, left) && (!a || !unsaid(x, right));
    }
    if (kind === "ambiguous") {
      // Restating what one part of the message says leaves nothing to choose between.
      const days = datesIn(next.text), said = termsOf(sub("date", next.text, " ")), same = closest({terms: said}, left);
      if (has("respectively", left.text) || unsaid(next.text, left)) return false;
      if (same && subset(days, daysOf(same.text))) return true;
      // 「点呼7時半、出航9時」: each item repeats its own time.
      const items = right.parts.filter(p => at <= p.at && p.at < at + next.sentence.length && has("date", p.text));
      if (items.length && items.every(p => {
        const told = closest({terms: gistOf(sub("date", p.text, " "))}, left);
        return told && subset(daysOf(p.text), daysOf(told.text));
      })) return true;
      // The week may be named elsewhere, as in the opening line.
      const told = words("sentence", left.text).filter(line => common(termsOf(line), said).length)
        .map(line => new Set([...daysOf(line)].filter(day => !has("weekName", day)))).filter(line => line.size);
      const named = new Set(days.filter(day => !has("weekName", day) || !left.text.includes(day)));
      return told.length === 1 && subset(told[0], named) && subset(named, told[0]);
    }
    if (kind === "promise") {
      // A new promise is a new action.
      const ideas = ideasOf(part.text);
      if (!ideasOf(b).size && left.asked && (closest(part, left, null, b) ||
          (!ideas.size && common(termsOf(next.sentence), termsOf(left.text)).length))) return true;
      return new RegExp(escaped(b) + "[先者元]", "u").test(next.text) || (left.asked && has("together", next.text)) || (ideas.size > 0 && subset(ideas, left.ideas) && !rules.communication.includes(next.topic) && !has("aside", next.text)) || !unsaid(next.text, left);
    }
    if (kind === "completion" && has("receipt", next.sentence)) return true;
    if (kind === "completion" && !a && has("settledWord", b) && !closest(part, left, null, b)) {
      const [told, known] = [right, left].map(side => side.parts.filter(p => has("settledWord", p.text)).length);
      return told <= known;
    }
    if (["completion", "certainty"].includes(kind) && !joint && (has("settledWord", b) || has("done", b))) {
      const same = closest(part, left, null, b);
      return Boolean(same) && anyOf(["settledWord", "finished"], same.text) &&
        !anyOf(["pendingWord", "uncompleted", "negative", "cancelled"], same.text);
    }
    return false;
  }

  // Prefer the task that says most of what this statement says, when one clearly does.
  function settle(before, gists, options, next) {
    if (next.shared || !options.length) return options;
    const said = undated(next), scores = gists.map(gist => common(gist, said).length), best = Math.max(...scores);
    const top = before.filter((f, i) => scores[i] === best);
    if (top.length !== 1 || (options.length === 1 && options.includes(top[0]))) return options;
    if (options.length > 1) return options.includes(top[0]) ? top : options;
    // The first half of a condition names no work of its own.
    return (top[0].topic || !options[0].topic) && best >= 2 * common(undated(options[0]), said).length + 2 ? top : options;
  }

  // Each word of a name, with the words that follow it in the same name.
  function namesIn(said) {
    if (said.names) return said.names;
    const result = said.names = [];
    for (const part of said.parts) {
      for (const m of all("name", part.text)) {
        let at = m.index;
        for (const run of m[0].split("の")) {
          const end = at + run.length;
          let word = run.replace(/(?<=.)(?:様|氏|殿)$/u, "");
          if (word.endsWith("向") && part.text[end] === "け") word = word.slice(0, -1);
          if (word.length > 1 && !has("timeWord", plain(word)) && !/[0-9０-９]$/u.test(word) && !wholeDate.test(word) &&
              (!has("statusWord", word) || has("crewName", word)) &&
              (!has("vagueNoun", word) || has("bounded", word)) && !anyOf(["supportNoun", "vagueModifier", "self", "other"], word))
            result.push({word, plain: plain(word).toLowerCase(), at: part.at + at, part, after: part.text.slice(end, end + 24)});
          at = end + 1;
        }
      }
    }
    return result;
  }
  // What a name does in its sentence: the words right after it, with and without its particle.
  function rolesOf(name) {
    const after = plain(name.after), bare = after.replace(/^[がをでにはもの]/u, "").slice(0, 3);
    return [...new Set([first("sameRole", after), first("limitTo", after),
      bare.length === 3 && has("kanji", bare[0]) ? bare : ""])].filter(Boolean).sort();
  }
  const spotOf = (m, part = null) => ({word: m[0], at: (part ? part.at : 0) + m.index});

  // Names in the same frame, one of which only the message has and one only the reply has.
  function* swaps(left, right) {
    const fresh = namesIn(right).filter(n => !left.plain.includes(n.plain));
    // A name repeated in the same words fares as its first occurrence does.
    const keyOf = n => [n.word, n.after, n.part.text].join("\n"), met = new Set(), answers = new Map();
    const gone = fresh.length ? namesIn(left).filter(n => !right.plain.includes(n.plain) && !met.has(keyOf(n)) && met.add(keyOf(n))) : [];
    const shared = new Map();
    function sharedBy(a, b) {
      if (!shared.has(a)) shared.set(a, new Map());
      if (!shared.get(a).has(b)) shared.get(a).set(b, new Set(common(a.terms, b.terms)));
      return shared.get(a).get(b);
    }
    const ends = new Map(), follows = new Map();
    const put = (map, key, n) => map.has(key) ? map.get(key).push(n) : map.set(key, [n]);
    for (const n of gone) {
      put(ends, n.plain.at(-1), n);
      for (const role of rolesOf(n)) put(follows, role, n);
    }
    for (const next of fresh) {
      const key = keyOf(next);
      if (!answers.has(key)) answers.set(key, rival(next));
      const best = answers.get(key);
      if (best) yield [best.key, best.old, next];
    }
    function rival(next) {
      const alikes = rolesOf(next).flatMap(role => follows.get(role) || []);
      let best = null;
      for (const old of [...(ends.get(next.plain.at(-1)) || []), ...alikes]) {
        const size = sharedEnd(old.plain, next.plain);
        const heads = [old.plain, next.plain].map(t => t.slice(0, t.length - size));
        const both = sharedBy(old.part, next.part);
        const overlap = both.size - new Set([...termsOf(old.word), ...termsOf(next.word)].filter(t => both.has(t))).size;
        // 「冊子は」 and 「小冊子は」 may well name one thing. Their position proves little.
        const framed = alikes.includes(old) && (size > 0 || (!["は", "の"].includes(next.after.slice(0, 1)) && !has("namedBy", next.after)));
        if (turned(old.word, next.word) || !heads.every(Boolean) || !(size > 1 || framed ||
            (size === 1 && overlap && Math.max(old.plain.length, next.plain.length) < 5))) continue;
        if (already(heads[1], left, true) || already(heads[0], right, true) || heads.some(h => has("vagueModifier", h))) continue;
        const ideas = [ideasOf(old.word), ideasOf(next.word)], acts = ideas.every(i => i.size);
        if (size < 2 && acts && [...ideas[0]].some(a => [...ideas[1]].some(b => near(a, b)))) continue;
        const rank = [Number(framed) + Number(size > 1), overlap, size];
        if (!best || above(rank, best.rank)) best = {rank, old, key: acts && size < 2 ? "target" : "item"};
      }
      return best;
    }
  }
  function above(a, b) {
    const i = a.findIndex((v, k) => v !== b[k]);
    return i >= 0 && a[i] > b[i];
  }

  function* amounts(left, right) {
    function read(said) {
      const result = new Map();
      for (const m of all("amount", said.text)) {
        const unit = plain(m[2]).replace(/(?<=.)(?:以|未満|超|程度|前後|限).*$/u, "").replace(/[ヶカケ]月/gu, "か月").replace(/^人/u, "名").replace(/目$/u, "");
        if (!result.has(unit)) result.set(unit, new Map());
        const values = result.get(unit), value = plain(m[1]).replaceAll(",", "");
        if (!values.has(value)) values.set(value, spotOf(m));
      }
      return result;
    }
    if (limitOf(left.text) && limitOf(left.text) === limitOf(right.text)) return;
    const before = read(left), after = read(right);
    for (const [unit, values] of after) {
      const known = before.get(unit) || new Map();
      const old = [...known].filter(([k]) => !values.has(k)), next = [...values].filter(([k]) => !known.has(k));
      if (old.length === 1 && next.length === 1) yield ["quantity", old[0][1], next[0][1]];
    }
    // 「4鉢」 and 「2ポット」 when each is the only count left over.
    const lonely = (mine, other) => {
      const numbers = new Set([...other.values()].flatMap(values => [...values.keys()]));
      return [...mine].filter(([unit]) => !other.has(unit) && !has("timeUnit", unit))
        .flatMap(([, values]) => [...values].filter(([n]) => !numbers.has(n)).map(([, v]) => v));
    };
    const odd = [lonely(before, after), lonely(after, before)];
    if (odd.every(o => o.length === 1)) yield ["quantity", odd[0][0], odd[1][0]];
    const bounds = (said, other) => [...all("limit", said.text)].filter(m => !other.numbers.has(plain(m[1])));
    const old = bounds(left, right), next = bounds(right, left);
    if (old.length === 1 && next.length === 1 && plain(old[0][2]) === plain(next[0][2]))
      yield ["quantity", ...[old[0], next[0]].map(m => ({word: m[1] + m[2], at: m.index}))];
  }

  // 「全部」 or 「全国」 that the message never said.
  function* widened(left, right) {
    // 「全数合格」 is 「全数」 and 「合格」.
    const counted = word => has("idea", word) && left.text.includes(sub("idea", word, "")) && subset(ideasOf(word), left.ideas);
    const every = left.parts.filter(p => has("allOf", p.text));
    const fresh = [...all("every", right.text)].filter(m => !left.plain.includes(plain(m[0])) && !counted(m[0]) &&
      !every.some(p => common(p.terms, partAt(right, m.index).terms).length > 1));
    if (fresh.length === 1 && !has("deniedAll", right.text.slice(fresh[0].index + fresh[0][0].length))) {
      const here = partAt(right, fresh[0].index);
      let best = null;
      for (const n of namesIn(left)) {
        if (already(n.word, right)) continue;
        const rank = [Number(has("limitTo", n.after)), common(n.part.terms, here.terms).length, -n.at];
        if (!best || above(rank, best.rank)) best = {rank, n};
      }
      if (best && best.rank[1] && (best.rank[0] || !has("every", left.text))) {
        yield ["extent", best.n, spotOf(fresh[0])];
        return;
      }
    }
    // Another task may well be about everything. This part of the message is not.
    for (const m of all("every", right.text)) {
      const origin = closest(partAt(right, m.index), left, null, m[0]);
      if (!origin || has("deniedAll", right.text.slice(m.index + m[0].length)) || has("allOf", origin.text) || counted(m[0])) continue;
      const [from, to] = lineAt(left.text, origin.at), rest = left.parts.filter(p => p !== origin && from <= p.at && p.at < to);
      // 「入港は、旗を掲げた船だけ」: the part after a bare topic belongs to it.
      const told = whole(left, origin);
      const limited = [...all("content", told.text)].map(n => [n, first("limitTo", told.text.slice(n.index + n[0].length))])
        .filter(([, limit]) => limit).map(([n, limit]) => ({word: n[0] + limit, at: told.at + n.index}));
      const gone = limited[0] || [...(has("roleMark", told.text) ? [told] : []), ...rest.filter(p => has("addressed", p.text))]
        .flatMap(p => missing(p, right, true)).find(n => has("narrowing", n.after));
      if (gone) yield ["extent", gone, spotOf(m)];
    }
  }

  // 「A」 of 「Aだけ」 that the reply joins with something new, as in 「AとB」.
  function* joined(left, right) {
    const things = name => new Set(thingsIn(name.plain));
    const names = namesIn(right);
    for (const old of namesIn(left)) {
      if (!has("limitTo", old.after) && !has("limitAt", old.after)) continue;
      const known = things(old);
      for (const a of names) {
        const same = things(a);
        const join = first("joinTo", a.after);
        if (!join || !(a.plain.endsWith(old.plain) || (same.size && same.size === known.size && subset(same, known)))) continue;
        const tail = starts("name", a.after.slice(join.length));
        if (tail && tail[0].split("の").some(w => w && !already(w, left)))
          yield ["extent", old, {word: tail[0], at: a.at + a.word.length + join.length}];
      }
    }
  }

  // A pending matter reported as settled, or the other way round.
  function* reversals(left, right) {
    for (const part of right.parts) {
      for (const [was, now, key] of [["pendingWord", "settledWord", "settled"], ["settledWord", "pendingWord", "reconsidered"]]) {
        const m = rx[now].exec(part.text);
        if (!m || has(was, part.text)) continue;
        const state = p => has(was, p.text) && !has(now, p.text);
        let old = closest(part, left, state);
        const same = old ? null : closest(part, left);
        if (same) {
          // 「航路の延長は、まだ試算の途中です」 states the status after its subject.
          const line = [...all("sentence", left.text)].find(s => s.index <= same.at && same.at < s.index + s[0].length);
          const [from, to] = line ? [line.index, line.index + line[0].length] : [0, 0];
          const rest = left.parts.filter(p => from <= p.at && p.at < to);
          old = rest.some(p => has(now, p.text)) ? null : rest.find(state);
        }
        if (old) yield [key, spotOf(rx[was].exec(old.text), old), spotOf(m, part)];
      }
    }
  }

  // The only open matter of the message, in a reply where everything is settled.
  function* undecided(left, right) {
    if (has("pendingWord", right.text) || has("question", right.text)) return;
    const open = left.parts.filter(p => has("pendingWord", p.text)), told = right.parts.filter(p => has("settledWord", p.text));
    const known = left.parts.filter(p => anyOf(["settledWord", "finished"], p.text));
    if (open.length !== 1 || told.length <= known.length) return;
    const rest = told.filter(p => !known.some(k => overlapOf(k.text, p)));
    if (rest.length === 1)
      yield ["settled", spotOf(rx.pendingWord.exec(open[0].text), open[0]), spotOf(rx.settledWord.exec(rest[0].text), rest[0])];
  }


  // One date or time that only the message has, against one that only the reply has.
  function* moments(left, right) {
    function read(said) {
      const result = {clock: new Map(), day: new Map(), week: new Map()};
      const put = (kind, key, m) => result[kind].has(key) || result[kind].set(key, m);
      for (const m of all("date", said.text)) {
        const key = moment(said.text, m);
        if (dateType(key) === "clock") put("clock", key, m);
        else if (has("dayName", key)) put("week", key, m);
        else if (/^[0-9]+\/[0-9]+$/.test(key)) put("day", key, m);
      }
      return result;
    }
    const before = read(left), after = read(right);
    for (const kind of ["clock", "day", "week"]) {
      const old = [...before[kind]].filter(([k]) => !after[kind].has(k)), next = [...after[kind]].filter(([k]) => !before[kind].has(k));
      if (old.length === 1 && next.length === 1 && before[kind].size === after[kind].size)
        yield ["relative", spotOf(old[0][1]), spotOf(next[0][1])];
    }
    // One rate of each task, where several tasks have one.
    const known = rates(left.text).size > 1 ? left.groups.map(([p]) => [p, [...rates(p.text)]]) : [];
    for (const part of known.length ? right.parts : []) {
      const [next] = rates(part.text);
      if (!next) continue;
      const origin = closest(part, left, null, next[1][0]), old = known.find(([p]) => p === origin)?.[1] || [];
      if (old.length === 1 && old[0][0] !== next[0]) yield ["interval", spotOf(old[0][1], origin), spotOf(next[1], part)];
    }
    // 「進水は日曜」 against 「進水は土曜」, even when another matter is on Saturday.
    function single(part, key) {
      const found = [...all("date", part.text)].map(m => [first(key, dateKey(m[0])), m]).filter(([hit]) => hit);
      return found.length === 1 ? found[0] : null;
    }
    const dated = {};
    for (const key of ["weekday", "monthDay", "clockTime"]) {
      dated[key] = new Map();
      for (const [p] of left.groups) {
        const hit = single(p, key)?.[0];
        if (hit) dated[key].set(hit, [...(dated[key].get(hit) || []), p]);
      }
    }
    for (const part of right.parts) {
      for (const key of ["weekday", "monthDay", "clockTime"]) {
        const next = single(part, key), days = words("date", part.text).join(" ");
        if (!next || dated[key].get(next[0])?.some(p => overlapOf(p.text, part, days))) continue;
        const origin = closest(part, left, null, days);
        const old = origin && single(origin, key);
        // 「10時」 may be a short way to say 「22時」.
        const hours = old && key === "clockTime" ? [old, next].map(([hit]) => hit.split(":").map(Number)) : null;
        if (hours && hours[0][1] === hours[1][1] && Math.abs(hours[0][0] - hours[1][0]) === 12) continue;
        if (old && old[0] !== next[0]) yield ["relative", spotOf(old[1], origin), spotOf(next[1], part)];
      }
    }
  }

  // 「消灯前」 and 「消灯の後」 put one step on opposite sides of another.
  function* turns(left, right) {
    const side = word => ({"まえ": "前", "あと": "後"})[word] || word, meets = (a, b) => common(a, b).length > 0;
    const before = once(all("turn", left.text)).map(m => ({m, ideas: ideasOf(m[1])}));
    for (const m of once(all("turn", right.text))) {
      const ideas = ideasOf(m[1]);
      const old = before.find(o => (meets(o.ideas, ideas) || plain(o.m[1]).slice(-2) === plain(m[1]).slice(-2)) && side(o.m[2]) !== side(m[2]) &&
        !before.some(b => b !== o && (meets(o.ideas, b.ideas) || plain(b.m[1]).slice(-2) === plain(o.m[1]).slice(-2)) && side(b.m[2]) === side(m[2])));
      if (old) yield ["order", spotOf(old.m), spotOf(m)];
    }
  }

  // 「必要」 and 「不要」, 「可能」 and 「不可」, 「あり」 and 「なし」 about the same matter.
  function* polarities(left, right) {
    for (const part of right.parts) {
      for (const [yes, no, key] of [["needed", "needless", "need"], ["allowed", "barred", "polarity"], ["present", "absent", "polarity"]]) {
        for (const [was, now] of [[yes, no], [no, yes]]) {
          const m = rx[now].exec(part.text);
          if (!m || has(was, part.text) || has("condition", part.text)) continue;
          const old = closest(part, left, null, m[0]);
          const hit = old && !has(now, old.text) && !has("condition", old.text) ? rx[was].exec(old.text) : null;
          if (hit) yield [key, spotOf(hit, old), spotOf(m, part)];
        }
      }
    }
  }

  // 「塗ってから納品」 and 「納めた後で塗ります」 put two actions in opposite orders.
  // The one condition of each side, about the same subject, when only one of them is denied.
  function* gates(left, right) {
    const two = found => {
      const taken = [];
      for (const m of found) if (taken.push(m) > 1) break;
      return taken;
    };
    const [was, now] = [left, right].map(s => two(all("condition", s.text)));
    const spot = m => ({word: m[0].trim(), at: m.index + m[0].length - m[0].trimStart().length});
    // 「合図があれば」 no longer matters in 「合図がなくても」.
    const over = was.length === 1 && !now.length && !has("regardlessOf", left.text) ? rx.regardlessOf.exec(right.text) : null;
    if (over) {
      const [[one, before], [two, after]] = [was[0], over].map(m => eventOf(m[0])), noun = first("content", one);
      if (before[0] !== after[0] && noun && noun === first("content", two)) yield ["gate", spot(was[0]), spot(over)];
    }
    if (was.length !== 1 || now.length !== 1) return;
    const [a, b] = [was[0], now[0]], subjects = [a, b].map(m => first("content", plain(m[0]))), denied = text => eventOf(text)[1][0];
    if (denied(a[0]) !== denied(b[0]) && !sameCondition(a[0], b[0]) && subjects[0] && subjects[0] === subjects[1])
      yield ["gate", spot(a), spot(b)];
  }
  function* steps(left, right) {
    const read = said => said.parts.flatMap(part => {
      const m = rx.stepAfter.exec(part.text);
      if (!m) return [];
      const end = m.index + m[0].length, [first, then] = [part.text.slice(0, end), part.text.slice(end)].map(t => new Set(matters(t)));
      return [{first: [...first].filter(i => !then.has(i)), then: [...then].filter(i => !first.has(i)), spot: {word: part.text.slice(0, end), at: part.at}}];
    });
    const before = read(left), meets = (a, b) => a.some(i => b.includes(i));
    for (const next of read(right)) {
      const old = before.find(o => meets(o.first, next.then) && meets(o.then, next.first));
      if (old) yield ["order", old.spot, next.spot];
    }
  }

  // A worker whom only the reply names, in place of one whom only the message names.
  function* crews(left, right) {
    const crew = n => !(Object.hasOwn(rules.ideas, n.word) && ["は", "を"].includes(n.after.slice(0, 1))) &&
      (has("crewName", n.word) || /^(?:さん|くん|君|側|先生)/u.test(n.after));
    const [lefts, rights] = [left, right].map(said => namesIn(said).filter(crew));
    // 「船長さんの双眼鏡」 names whose it is, when someone else does the work.
    const workers = names => {
      const free = names.filter(n => !has("possessor", n.after));
      return free.length ? free : names;
    };
    const only = (names, other) => workers(names).filter(n => !already(n.word, other, true) && !Object.hasOwn(rules.ideas, n.word));
    const next = only(rights, left), old = only(lefts, right);
    if (next.length === 1 && old.length === 1) {
      yield ["owner", old[0], next[0]];
      return;
    }
    const self = rx.selfWorker.exec(right.text), mine = rx.selfWorker.exec(left.text);
    if (self && mine && has("replier", self[1]) && has("replier", mine[1]) &&
        overlapOf(partAt(left, mine.index).text, partAt(right, self.index), mine[1], self[1])) {
      yield ["owner", {word: mine[1], at: mine.index}, {word: self[1], at: self.index}];
      return;
    }
    const absent = [...all("person", left.text)].filter(m => !right.text.includes(m[1]));
    const free = absent.filter(m => left.text[m.index + m[0].length] !== "の"), named = free.length ? free : absent;
    if (self && named.length === 1 && !has("selfWorker", left.text)) {
      yield ["owner", {word: named[0][1], at: named[0].index}, {word: self[1], at: self.index}];
      return;
    }
    // A worker of another task in the message, named here for this one.
    const people = workers(lefts).filter(n => !has("speaker", n.part.text) && !["へ", "に"].includes(n.after.slice(0, 1)));
    if (!people.length) return;
    // 「灯台の砂川さん」 names one worker.
    const alone = found => found.length > 1 ? found.filter(n => !has("ofPerson", n.after)) : found;
    const byPart = new Map();
    for (const n of rights) byPart.set(n.part, [...(byPart.get(n.part) || []), n]);
    for (const part of right.parts) {
      const here = alone(byPart.get(part) || []);
      if (here.length !== 1 || has("destination", part.text)) continue;
      const [{word}] = here, origin = closest(part, left, null, [word, ...words("date", part.text)].join(" "));
      if (!origin || origin.text.includes(word) || !people.some(n => n.word === word)) continue;
      let there = alone(people.filter(n => n.part === origin));
      const own = there.length ? null : rx.selfWorker.exec(origin.text);
      if (own && !has("selfWorker", right.text) && !has("other", part.text)) there = [{word: own[1], at: origin.at + own.index}];
      if (there.length === 1 && !overlapOf(there[0].word, {terms: termsOf(word)}) && !part.text.includes(there[0].word))
        yield ["owner", there[0], here[0]];
    }
  }

  // An action that only the reply names, for an object whose own action it drops.
  function* deeds(left, right) {
    const read = (said, other) => said.parts.filter(p => !has("announce", p.text)).flatMap(part => ideaHits(part.text).filter(m =>
      !has("weakVerb", m[0]) && !has("compound", part.text.slice(m.index + m[0].length).slice(0, 4)) &&
      // 「満席と案内し」 reports the matter before it.
      !(ideaOf(m[0]) === "送付" && part.text.slice(0, m.index).endsWith("と")) &&
      ![rules.neutral, ...status].includes(ideaOf(m[0])) && !other.ideas.has(ideaOf(m[0])) &&
      !deniedAt(part, m)).map(m => ({part, m, idea: ideaOf(m[0])})));
    const old = read(left, right), seen = new Set();
    if (!old.length) return;
    for (const {part, m, idea} of read(right, left)) {
      if (seen.has(part)) continue;
      let top = 0, best = null;
      for (const o of old) {
        if (near(o.idea, idea)) continue;
        const size = without(new Set(common(o.part.terms, part.terms)), m[0], o.m[0]).length;
        if (size && size >= top) [top, best] = [size, o];
      }
      if (!best) continue;
      seen.add(part);
      yield ["target", spotOf(best.m, best.part), spotOf(m, part)];
    }
  }

  // What the message rules out, stated as done or chosen in the reply.
  function* refusals(left, right) {
    // 「欠航の連絡」 only mentions the action.
    const read = said => said.parts.flatMap(part => ideaHits(part.text).map(m => ({part, m, idea: ideaOf(m[0]),
      denied: deniedAt(part, m), mention: has("mentioned", part.text.slice(m.index + m[0].length).slice(0, 24))})));
    const [before, after] = [read(left), read(right)], inPart = new Map(left.parts.map(p => [p, []]));
    for (const o of before) inPart.get(o.part).push(o);
    for (const part of left.parts) {
      for (const {m, idea, denied} of inPart.get(part)) {
        if (idea === rules.neutral || !denied || has("gated", part.text.slice(0, m.index)) || before.some(o => o.idea === idea && !o.denied && !o.mention)) continue;
        const told = after.filter(o => !o.mention).filter(o => o.idea === idea || (near(o.idea, idea) && overlapOf(part.text, o.part, m[0], o.m[0])));
        if (told.length === 1 && !told[0].denied && !has("refusal", told[0].part.text) &&
            !has("awaited", told[0].part.text.slice(told[0].m.index + told[0].m[0].length).slice(0, 24)))
          yield ["prohibited", spotOf(m, part), spotOf(told[0].m, told[0].part)];
      }
      const m = rx.notName.exec(part.text);
      if (m && right.text.split(m[1]).length === 2 && !Object.hasOwn(rules.ideas, m[1])) {
        const at = right.text.indexOf(m[1]);
        if (!has("deniedDeed", right.text.slice(at + m[1].length).replace(/^(?:さん|側)/u, "")))
          yield ["item", {word: m[1], at: part.at + m.index}, {word: m[1], at}];
      }
    }
  }

  // 「採択」 of 「採択済み」 with the rest of the word.
  function ending(sentence, word, at) {
    const start = at ?? sentence.indexOf(word || "");
    return word && start >= 0 && sentence.startsWith(word, start) ? word + first("evidenceTail", sentence.slice(start + word.length)) : word;
  }
  // 「貴館」 in the message is 「当館」 in the reply.
  const turned = (a, b) => a.slice(1) === b.slice(1) && ((/^[貴御]/u.test(a) && /^[当弊]/u.test(b)) || (/^[当弊]/u.test(a) && /^[貴御]/u.test(b)));
  // 「隔週」 and 「2週間に1回」 under one key.
  function rates(text) {
    const digits = value => plain(value).replace(/[一二三四]/gu, c => "一二三四".indexOf(c) + 1);
    return new Map(Array.from(all("rate", text), m => {
      const every = m[1] === "隔" ? "2" : digits(m[3] || "") || "1";
      return [every + (m[2] || m[4]).replace(/か月/gu, "月").replace(/週間/gu, "週") + digits(m[5] || "1"), m];
    }));
  }

  // Relative days, frequencies, whole days, joined conditions and coverage.
  function* spans(left, right) {
    function only(key, one, other) {
      const hits = [...all(key, one.text)];
      return hits.length < 3 ? hits.filter(m => !other.text.includes(m[0])) : [];
    }
    const days = [only("relativeDay", left, right), only("relativeDay", right, left)];
    if (days.every(d => d.length === 1)) yield ["relative", spotOf(days[0][0]), spotOf(days[1][0])];
    const [x, y] = [left, right].map(s => [...rates(s.text)]);
    if (x.length === 1 && y.length === 1 && x[0][0] !== y[0][0]) yield ["interval", spotOf(x[0][1]), spotOf(y[0][1])];
    for (const m of all("date", right.text)) {
      const token = m[0].replace(/中$/u, ""), at = left.text.indexOf(token);
      const all = starts("wholeDay", right.text.slice(m.index + token.length));
      const some = at >= 0 && all ? starts("partOfDay", left.text.slice(at + token.length)) : null;
      if (some && some[0].trim()) yield ["relative", {word: token + some[0], at}, {word: token + all[0], at: m.index}];
    }
    for (const [key, was, now] of [["combination", "andWord", "orWord"], ["target", "draft", "final"], ["requirement", "must", "optional"]]) {
      const a = rx[was].exec(left.text), b = rx[now].exec(right.text);
      if (a && b && !has(was, right.text) && !has(now, left.text)) yield [key, spotOf(a), spotOf(b)];
    }
    const [from, to] = [left, right].map(s => [...all("stretch", s.text)]);
    if (from.length === 1 && to.length === 1 && from[0][3] === to[0][3] && (from[0][1] !== to[0][1] || from[0][2] !== to[0][2]))
      yield ["period", spotOf(from[0]), spotOf(to[0])];
    const [nth, other] = [left, right].map(s => [...all("ordinal", s.text)]);
    if (nth.length === 1 && other.length === 1 && nth[0][3] === other[0][3] && plain(nth[0][1] || nth[0][2]) !== plain(other[0][1] || other[0][2]))
      yield ["ordinal", spotOf(nth[0]), spotOf(other[0])];
    const [ending, told] = [left, right].map(s => [...all("monthLast", s.text)]);
    if (ending.length === 1 && told.length === 1 && Number(plain(ending[0][1])) !== Number(plain(told[0][1])))
      yield ["relative", spotOf(ending[0]), spotOf(told[0])];
    // 「2時から3時に変わりました」: the first time no longer holds.
    const dates = [...all("date", left.text)], after = m => m.index + m[0].length;
    for (const [i, now] of dates.slice(1).entries()) {
      const was = dates[i];
      if (!has("movedFrom", left.text.slice(after(was), now.index)) || !has("movedTo", left.text.slice(after(now)))) continue;
      const [stale, fresh] = [was, now].map(d => [...all("date", right.text)].filter(m => dateKey(m[0]) === dateKey(d[0])));
      if (stale.length === 1 && !fresh.length)
        yield ["relative", spotOf(now), spotOf(stale[0])];
    }
    const known = new Map(namesIn(left).map(n => [n.plain, n]));
    for (const n of namesIn(right)) {
      const edge = first("beyond", n.word), stem = edge ? n.plain.slice(0, -edge.length) : "";
      let base = null;
      for (let i = 0; i < stem.length - 1 && !base; i++) base = known.get(stem.slice(i));
      if (!base) continue;
      const rest = left.text.slice(base.at + base.word.length).slice(0, 4);
      // 「倉庫を除く」 is 「倉庫以外」.
      if (!has("beyond", rest.slice(0, 2)) && !(edge === "以外" && has("besides", rest))) yield ["extent", base, n];
    }
    const a = rx.leftOut.exec(left.text), b = rx.takenIn.exec(right.text);
    if (a && b && !has("leftOut", right.text) && !has("takenIn", left.text) && !has("question", right.text) &&
        !has("refusal", partAt(right, b.index).text)) yield ["extent", spotOf(a), spotOf(b)];
    for (const part of right.parts) {
      const m = rx.plainVerb.exec(part.text);
      if (!m || anyOf(["pendingWord", "settledWord", "hedge", "tentative", "refusal"], part.text)) continue;
      const old = closest(part, left, p => has("hedge", p.text));
      if (old) yield ["settled", spotOf(rx.hedge.exec(old.text), old), spotOf(m, part)];
    }
  }

  // The same verb, denied on one side only.
  function* denials(left, right) {
    for (const [one, other, key] of [[left, right, "prohibited"], [right, left, "unlike"]]) {
      for (const m of all("deniedVerb", one.text)) {
        const verb = m[1] + m[2], at = other.text.indexOf(m[1]);
        if (at < 0 || [one, other].some(s => s.text.indexOf(m[1]) !== s.text.lastIndexOf(m[1]))) continue;
        const tail = first("verbTail", other.text.slice(at + verb.length));
        // 「結ばず」 and 「結びます」 differ in the last sound of the stem.
        const saying = other.text.slice(at, at + verb.length), last = saying.at(-1) || "";
        const row = (m[2] && rules.verbRows.find(r => r[0] === verb.at(-1))) || verb.at(-1);
        if (saying.slice(0, -1) !== verb.slice(0, -1) || !(row.length > 1 ? row.slice(1) : row).includes(last) || !(tail || (last && row[2] === last))) continue;
        // 「検査が済むまで結ばないで」 allows it later.
        const gated = [[one, m.index], [other, at]].some(([s, spot]) => {
          const line = [...all("sentence", s.text)].find(l => l.index <= spot && spot < l.index + l[0].length);
          return has("gated", s.text.slice(line ? line.index : 0, spot));
        });
        if (gated || (key === "prohibited" && has("question", partAt(other, at).text))) continue;
        const found = [spotOf(m), {word: saying + tail, at}];
        yield [key, ...(one === left ? found : found.reverse())];
      }
    }
  }
  // 「M」 against 「S」: the one letter code that differs.
  function* codes(left, right) {
    const [was, now] = [left, right].map(s => new Map([...all("codeWord", s.text)].map(m => [plain(m[0]).toLowerCase(), m])));
    const old = [...was].filter(([k]) => !now.has(k)), next = [...now].filter(([k]) => !was.has(k));
    if (old.length === 1 && next.length === 1 && was.size === now.size && old[0][1][0].length === next[0][1][0].length && old[0][1][0].length < 3)
      yield ["item", spotOf(old[0][1]), spotOf(next[0][1])];
  }
  // 「正午」 against 「夕方」 for the same matter.
  function* dayparts(left, right) {
    const hours = part => {
      const found = [];
      for (const m of all("date", part.text)) {
        const key = moment(part.text, m), clock = /^([0-9]+):[0-9]+$/.exec(key);
        if (clock) found.push({m, from: Number(clock[1]), to: Number(clock[1]), clock});
        else if (Object.hasOwn(rules.dayparts, key)) found.push({m, from: rules.dayparts[key][0], to: rules.dayparts[key][1]});
      }
      return found.length === 1 ? found[0] : null;
    };
    for (const part of right.parts) {
      const next = hours(part), origin = next && closest(part, left, null, words("date", part.text).join(" ")), old = origin && hours(origin);
      if (old && !(old.clock && next.clock) && (old.to < next.from || next.to < old.from)) yield ["daypart", spotOf(old.m, origin), spotOf(next.m, part)];
    }
  }
  // 「採点前」 in a reply to 「採点が終わったら」.
  function* early(left, right) {
    for (const m of right.text.includes("前") ? all("condition", left.text) : []) {
      const before = tooEarly(m[0], right.text);
      if (before && !left.text.includes(before))
        yield ["order", {word: m[0].trim(), at: m.index + m[0].length - m[0].trimStart().length}, {word: before, at: right.text.indexOf(before)}];
    }
  }

  // Dates, and words that name nothing by themselves.
  const empty = word => has("date", word) || first("vagueNoun", word) === word ||
    anyOf(["self", "other", "light", "measure", "commonWord", "vagueModifier"], plain(word));
  // Each word of a part that the other message does not repeat.
  function missing(part, other, strict) {
    const key = [part.at, part.end, strict].join(":"), known = other.gaps.get(key);
    if (known) return known;
    const text = strict ? part.text : sub("idea", part.text, m => other.ideas.has(ideaOf(m)) ? "、".repeat(m.length) : m), found = [];
    other.gaps.set(key, found);
    for (const m of all("content", text)) {
      if (already(m[0], other, strict) || empty(m[0]) || has("supportNoun", m[0])) continue;
      // 「お子連れ」 is one word, with its first and last letters.
      const start = m.index - Number(has("politePrefix", text.slice(Math.max(0, m.index - 1), m.index)));
      let end = m.index + m[0].length;
      end += Number(has("lastLetter", text.slice(end, end + 2)));
      found.push({word: text.slice(start, end), at: part.at + start, after: part.text.slice(end, end + 24)});
    }
    return found;
  }
  // Whether a word names people: 「砂川さん」, 「保守チーム」.
  const titled = name => has("crewName", name.word) || /^(?:さん|くん|君|側|先生|チーム|様)/u.test(name.after);
  // A part that only names a topic, with the part that speaks about it: 「航路は、…」.
  function whole(said, part) {
    const mark = said.text.slice(part.end, part.end + 1);
    if (!part.text.endsWith("は") || !has("partBreak", mark) || "。\n".includes(mark)) return part;
    const after = said.parts.find(p => p.at === part.end + 1);
    return after ? {...part, end: after.end, terms: new Set([...part.terms, ...after.terms]), text: said.text.slice(part.at, after.end)} : part;
  }

  // A value of one task, given in the reply to another task whose own value is gone:
  // 「AはX、BはY」 repeated as 「AはX、BもX」.
  function* traded(left, right) {
    const counted = said => {
      const names = new Map(), add = name => names.set(name, (names.get(name) || 0) + 1);
      for (const m of all("content", said.text)) add(plain(m[0]).toLowerCase());
      for (const p of said.parts) for (const m of ideaHits(p.text)) add("=" + ideaOf(m[0]));
      return names;
    };
    if (right.groups.every(([part]) => part.text.length > 300)) return;
    const was = counted(left), now = counted(right), times = (text, name) => text.split(name).length - 1;
    for (const [part] of right.groups) {
      const text = part.text;
      // A clause this long, without a comma, is no single task.
      if (text.length > 300) continue;
      const pair = rx.alsoPair.exec(text) || rx.andPair.exec(text), values = [];
      for (const key of ["content", "idea"]) {
        for (const m of all(key, text)) {
          const idea = key === "idea" ? ideaOf(m[0]) : "", name = idea ? "=" + idea : plain(m[0]).toLowerCase();
          // Said once more than in the message, or once for two tasks: 「AもBもX」.
          if ((pair || (now.get(name) || 0) > (was.get(name) || 0)) && (idea || first("idea", m[0]) !== m[0]))
            values.push([{word: m[0], at: part.at + m.index, after: text.slice(m.index + m[0].length).slice(0, 24)}, idea]);
        }
      }
      if (!values.length) continue;
      const units = pair ? pair.slice(1).map(n => [gistOf(n), pair.slice(1)]) : [[part.terms, []]];
      const days = words("date", text).join(" "), fresh = missing(part, left, false).filter(n => !titled(n));
      for (const [value, idea] of values) {
        const word = value.word, name = plain(word).toLowerCase();
        if (empty(word) || has("timing", value.after) || [rules.neutral, "大丈夫"].includes(idea) || (idea && has("weakVerb", word))) continue;
        if (!idea && !pair && times(right.plain, name) <= times(left.plain, name)) continue;
        // A word that the message lacks may be another name for the value that seems gone.
        if (fresh.some(n => idea || !ideasOf(n.word).size)) continue;
        const holds = p => idea ? p.terms.has(idea) : plain(p.text).toLowerCase().includes(name);
        const home = left.groups.map(([p]) => p).filter(holds);
        if (!home.length) continue;
        const at = home[0].text.indexOf(word), after = at < 0 ? "" : home[0].text.slice(at + word.length);
        // 「船名は全便」: the subject of a task is not its value.
        if (!idea && !titled(value) && has("subjective", after)) continue;
        for (const [all, names] of units) {
          if (names.some(n => n.includes(word))) continue;
          const terms = new Set(without(all, word, days).filter(t => t !== idea)), sizes = new Map();
          for (const t of terms) for (const i of left.holding.get(t) || []) sizes.set(i, (sizes.get(i) || 0) + 1);
          const others = [...sizes].map(([i, size]) => [size, left.groups[i][0]]).filter(([, p]) => !holds(p));
          const best = Math.max(0, ...others.map(([size]) => size)), rivals = others.filter(([size]) => size === best);
          if (rivals.length !== 1 || best <= Math.max(...home.map(p => common(terms, p.terms).length)) || has("refusal", rivals[0][1].text)) continue;
          const origin = whole(left, rivals[0][1]), kept = rx.leaveAs.exec(origin.text);
          // An action takes the place of an action, a person that of a person.
          const acts = n => ideasOf(n.word).size > 0 || has("inflected", n.after), doing = Boolean(idea) && !["に", "で"].includes(value.after.slice(0, 1));
          const lost = kept && !has("leaveAs", right.text) ? [{word: kept[0], at: origin.at + kept.index, after: ""}] :
            missing(origin, right, true).filter(n => !common(terms, new Set([...termsOf(n.word), ...ideasOf(n.word)])).length &&
              !(doing && has("supportVerb", n.word)) && acts(n) === doing && titled(n) === titled(value));
          let old = null;
          for (const n of lost) {
            const rank = [Number(after.slice(0, 1) === n.after.slice(0, 1)), Number(after.slice(0, 2) === n.after.slice(0, 2)), n.at];
            if (!old || above(rank, old.rank)) old = {rank, n};
          }
          if (!old) continue;
          const worker = titled(value) || (old.n.after[0] === "が" && ["が", ""].includes(after.slice(0, 1)));
          yield [idea === "確定" ? "settled" : idea ? "target" : worker ? "owner" : "item", old.n, value];
        }
      }
    }
  }

  // The one new worker, action or loanword of a part, where the message has another of its kind.
  // A new name for the same thing looks alike, so only kinds that rarely have two names count:
  // two loanwords, two people, or two actions that share no character.
  function* refilled(left, right) {
    const kinds = {item: n => has("loanword", n.word), owner: titled, target: n => has("deedName", n.word) && has("performed", n.after)};
    for (const [group] of right.groups) {
      const part = whole(right, group), fresh = part.text.length <= 300 ? missing(part, left, false) : [];
      const key = fresh.length === 1 ? Object.keys(kinds).find(k => kinds[k](fresh[0])) : "", near = key ? closest(part, left) : null;
      const origin = near && whole(left, near);
      if (!origin || common(origin.terms, part.terms).length < 3 || has("refusal", origin.text)) continue;
      const lost = missing(origin, right, true).filter(n => kinds[key](n) && !(key === "owner" && has("ofPerson", n.after)));
      if (lost.length === 1 && (key === "owner" || ![...lost[0].word].some(c => fresh[0].word.includes(c)))) yield [key, lost[0], fresh[0]];
    }
  }

  // 「倉庫以外」 of the message, in a reply that names the warehouse and leaves nothing out.
  function* excepted(left, right) {
    if (has("exceptions", right.text)) return;
    for (const m of all("excepted", left.text)) {
      const at = right.text.indexOf(m[1]);
      if (at >= 0 && [left, right].every(s => s.text.split(m[1]).length === 2)) yield ["extent", spotOf(m), {word: m[1], at}];
    }
  }
  // A strict condition of the message, in a reply that states the work without any.
  function* unlimited(left, right) {
    if (!has("strictWord", left.text) || rx.condition.test(right.text)) return;
    for (const m of all("condition", left.text)) {
      const text = m[0].trim(), end = m.index + m[0].length;
      if (!(has("strictly", text) || has("strictly", left.text.slice(end).slice(0, 4))) || !unsaid(text, right)) continue;
      const [from, to] = lineAt(left.text, m.index), rest = termsOf(left.text.slice(from, m.index) + "、" + left.text.slice(end, to));
      const told = right.parts.find(p => common(rest, p.terms).length > 1);
      if (told && !anyOf(["stepAfter", "gated", "limitTo", "question", "refusal"], right.text))
        yield ["gate", {word: text, at: end - m[0].trimStart().length}, {word: "", at: told.at}];
    }
  }

  // Something to be left as it is, that the reply changes or takes away.
  function* touched(left, right) {
    for (const part of right.parts) {
      const hits = ideaHits(part.text).filter(m => rules.altering.includes(ideaOf(m[0])) && !deniedAt(part, m));
      const origin = hits.length === 1 && !has("leaveAs", part.text) ? closest(part, left, null, hits[0][0]) : null;
      const kept = origin && rx.keptAs.exec(origin.text);
      if (kept && !ideasOf(origin.text).has(ideaOf(hits[0][0])) && !has("refusal", part.text))
        yield ["target", spotOf(kept, origin), spotOf(hits[0], part)];
    }
  }

  // The action whose object is this action: 「点検」 of 「航海記録の点検」.
  function headed(part, m) {
    const end = m.index + m[0].length, following = ideaHits(part.text).find(n => n.index >= end);
    return following && has("headed", part.text.slice(end, following.index)) ? following : null;
  }
  // An action that the message only names as the object of another, done in the reply.
  function* promoted(left, right) {
    const named = new Map();
    for (const [p] of left.groups) {
      for (const m of ideaHits(p.text)) {
        const idea = ideaOf(m[0]);
        named.has(idea) ? named.get(idea).push([p, m]) : named.set(idea, [[p, m]]);
      }
    }
    for (const part of right.parts) {
      for (const m of ideaHits(part.text)) {
        const idea = ideaOf(m[0]), after = part.text.slice(m.index + m[0].length).slice(0, 24);
        if ([rules.neutral, ...status].includes(idea) || named.get(idea)?.length !== 1 || deniedAt(part, m) ||
            !(after.startsWith("を") || has("performed", after))) continue;
        const [origin] = named.get(idea)[0], head = headed(...named.get(idea)[0]);
        if (!head) continue;
        const wanted = ideaOf(head[0]);
        if (![rules.neutral, idea].includes(wanted) && ![...right.ideas].some(other => other !== idea && near(wanted, other)))
          yield ["target", spotOf(head, origin), spotOf(m, part)];
      }
    }
  }

  // 「A」 of 「AとB」, when the reply never mentions B.
  function* shrunk(left, right) {
    for (const m of all("members", left.text)) {
      for (const [kept, gone] of [[m[1], m[2]], [m[2], m[1]]]) {
        const at = right.text.indexOf(kept);
        if (at < 0 || already(gone, right, true) || ideasOf(gone).size || has("likened", gone) || has("date", gone)) continue;
        const part = partAt(right, at), rest = right.text.slice(at + kept.length);
        if (has("allOf", part.text) || missing(part, left, false).some(n => !has("inflected", n.after)) || has("joinTo", rest)) continue;
        yield ["extent", spotOf(m), {word: kept + first("limitTo", rest), at}];
      }
    }
  }

  // A rule for those who have something, given to those who do not.
  function* holders(left, right) {
    const read = said => said.parts.flatMap(part => [...all("holder", part.text)].map(m => {
      const what = termsOf(m[1] || "");
      return {yes: Boolean(m[2]), what, rest: new Set([...part.terms].filter(t => !what.has(t))), spot: spotOf(m, part)};
    }));
    const before = read(left), after = before.length ? read(right) : [];
    for (const {yes, what, rest, spot} of after) {
      const best = same => {
        let top = [0, null];
        for (const o of before) {
          if ((o.yes === yes) !== same || (o.what.size && what.size && !common(o.what, what).length)) continue;
          const size = common(rest, o.rest).length;
          if (!top[1] || size > top[0]) top = [size, o.spot];
        }
        return top;
      };
      const [one] = before, [size, old] = best(false);
      // The only one named on each side: 「船長がいるとき」 and 「船長の不在時」.
      const alone = before.length === 1 && after.length === 1 && one.yes !== yes && what.size && one.what.size === what.size &&
        subset(what, one.what) && !has("refusal", partAt(right, spot.at).text);
      if (size > best(true)[0] || alone) {
        // Two groups that trade places are one change.
        yield ["gate", old, spot];
        return;
      }
    }
  }

  function* differences(left, right) {
    for (const rule of [holders, traded, refilled, unlimited, excepted, touched, shrunk, polarities, gates, refusals, swaps, crews, amounts, spans, moments, dayparts, early, codes, denials, widened, reversals, undecided, turns, steps, joined, deeds, promoted]) yield* rule(left, right);
  }

  function check(source, reply) {
    const original = facts(source, true), answer = facts(reply);
    const before = [...new Map(statements(original).map(f => [f.topic + ":" + f.document + ":" + f.text, f])).values()];
    let after = statements(answer);
    const denied = original.filter(f => f.refused), declined = answer.filter(f => f.refused);
    let unknown = ![[...before, ...denied], [...after, ...declined]].every(side => side.some(f => f.topic || f.done.length ||
      (f.label && (f.firm || f.tentative || f.owner || f.request || f.echo || f.dates.size || f.underway)) ||
      (f.dates.size && (f.env || f.document))));
    if (source.trim() === reply.trim()) return { findings: [], suggestions: [], unknown, truncated: false };
    const byTopic = indexFacts(before);
    for (const next of after) {
      // 「追加受注」 restates 「受注」. Use the name under which the message lists it.
      if (!next.generic || byTopic.has(next.topic)) continue;
      const named = [...byTopic.keys()].filter(k => alike(k, next.topic));
      if (named.length === 1) next.topic = named[0];
    }
    bindValues(before, after);
    after = distribute(before, after);
    const posted = matchPosts(before, after);
    // Where the page marks something that is explained already.
    const compared = [];
    const findings = [], suggestions = [], suggested = new Set();
    const left = {...survey(source), asked: before.some(f => f.request)}, right = survey(reply), gists = before.map(undated), unparsed = unknown;
    let truncated = false;

    function addFor(old, next) {
      return function add(kind, a, b, details = {}) {
        // Never mutate a shared title/detail from rules.scopeChanges.
        const {derived, ...extra} = details;
        for (const [fact, token, field, line] of [[old, a, "sourceAt", "sourceSentence"], [next, b, "at", "sentence"]]) {
          if (!token || field in extra || fact.offset == null || (extra[line] ?? fact.sentence) !== fact.sentence) continue;
          if (kind === "owner") extra[field] = fact.ownerAt;
          else if (fact.text !== fact.sentence && fact.text.includes(token) &&
                   fact.text.indexOf(token) === fact.text.lastIndexOf(token))
            extra[field] = fact.offset + fact.text.indexOf(token);
        }
        if (!derived && doubtful(kind, a, b, old, next, extra, left, right)) return;
        if (["certainty", "completion"].includes(kind)) {
          a = ending(old.sentence || "", a, extra.sourceAt);
          b = ending(next.sentence, b, extra.at);
        }
        if (kind === "date" && !a && findings.some(f => f.kind === "date" && f.source && f.sentence === next.sentence &&
            f.reply === b && f.at === extra.at)) return;
        if (findings.some(f => f.kind === kind && f.source === a && f.reply === b &&
            f.sentence === next.sentence && f.at === extra.at)) return;
        if (findings.length >= rules.limit) {
          truncated = true;
          return;
        }
        const [title, detail] = rules.labels[kind] || ["", ""];
        findings.push({ kind, title, detail, source: a, reply: b,
          job: jobOf(old) || jobOf(next), aspect: rules.aspects[kind], sentence: next.sentence,
          sourceSentence: old.sentence || "", ...extra });
      };
    }
    function offer(old, next) {
      if (next.echo || findings.some(f => f.kind === "condition" && f.sentence === next.sentence)) return;
      if (rx.daypartClock.test(next.text) &&
          findings.some(f => f.kind === "date" && !f.corrected && f.sentence === next.sentence)) return;
      if (old.unavailable || old.conditionLine || next.conditionLine || next.done?.length || next.shared || rx.timeSpan.test(next.text) ||
          (rx.otherCase.test(next.text) && !rx.otherCase.test(old.text || ""))) return;
      if (suggested.has(next.sentence)) return;
      suggested.add(next.sentence);
      const blocked = restriction(source, next, "noContact") || restriction(reply, next, "noContact");
      suggestions.push(...alternatives(source.trim(), old, next, blocked));
    }

    const prior = new Map(), handled = new Set(), kinds = new Set();
    for (const [key, term] of limits(source)) {
      const id = key.join(":");
      prior.set(id, prior.has(id) ? null : term);
      kinds.add(key[0]);
    }
    if (prior.size) {
      for (const [key, next] of limits(reply)) {
        const kind = key[0];
        if (!kinds.has(kind)) continue;
        if (!handled.size) unknown = false;
        handled.add(next.sentence);
        const old = prior.get(key.join(":"));
        if (!old) {
          unknown = true;
          continue;
        }
        if (kind === "condition" ? next.value !== old.value : next.value > old.value)
          addFor(old, next)(kind, old.token, next.token, rules.limits[kind]);
      }
    }
    // Keep each status with its own subject, even in a combined report.
    const pending = new Map(), postponed = new Map(), venues = new Map();
    for (const [raw] of all("sentence", source)) {
      const line = raw.trim();
      if (rx.question.test(line) || rx.negative.test(line)) continue;
      for (const item of all("held", line)) {
        const key = item[1].replace(/^[「『]+/u, "");
        pending.set(key, pending.has(key) ? null : [line, item]);
      }
      const later = rx.postponed.exec(line);
      if (later) postponed.set(later[1], line);
      const venue = first("venue", line);
      if (venue) venues.set(venue, venues.has(venue) ? null : line);
    }
    for (let next of after) {
      if (truncated) break;
      if (handled.has(next.sentence)) continue;
      if (!(next.firm || next.tentative || next.owner || next.done.length || next.dates.size || next.unavailable || next.underway || next.echo) &&
          !next.context && !explicitFields(next).size && !rx.site.test(next.text)) continue;
      if (next.topic === "送付" && next.firm && !rx.noSend.test(next.text)) {
        const forbidden = restriction(source, next, "noSend");
        if (forbidden) {
          addFor({sentence: forbidden}, next)("condition", first("noSend", forbidden), next.text, rules.scopeChanges.noSend);
          continue;
        }
      }
      if (pending.size && next.done.length) {
        const claims = [...all("held", next.text)].filter(m => pending.get(m[1].replace(/^[「『]+/u, ""))).map(m => m[2]);
        next = {...next, done: next.done.filter(s => !claims.includes(s) ||
          claims.filter(v => v === s).length !== next.text.split(s).length - 1)};
        if (!(next.done.length || next.firm || next.tentative || next.dates.size || next.owner)) continue;
      }
      const barred = denied.filter(f => next.firm && (sameWork(f, next) || rx.anyWork.test(f.refused)) && overlaps(f, next));
      // 「扉を開けず、灯りを点けます」 keeps the ban and does something else.
      const at = next.word ? next.text.indexOf(next.word) : -1;
      const kept = at >= 0 && has("deniedDeed", next.text.slice(at + next.word.length).slice(0, 24));
      if (barred.length === 1 && !kept) {
        const shared = common(barred[0].terms, next.terms).length;
        if (!before.some(f => sameWork(f, next) && common(f.terms, next.terms).length >= shared)) {
          addFor(barred[0], next)("availability", barred[0].refused, next.firm, rules.scopeChanges.prohibited);
          continue;
        }
      }
      // An object that only the prohibition names must not join the work.
      for (const f of denied) {
        if (next.firm && rx.anyWork.test(f.refused) && f.label && next.text.includes(f.label) &&
            !before.some(b => b.text.includes(f.label)))
          addFor(f, next)("availability", f.refused, f.label, rules.scopeChanges.prohibited);
      }
      // The tasks of the message whose worker this entry of a list names.
      const tied = next.post && posted.get(entryOf(next)) || [];
      const options = tied.length && tied.every(f => f === tied[0]) ? [tied[0]] :
        settle(before, gists, namedTask(before, candidates(byTopic, next), next, after), next);
      const old = options.length === 1 ? options[0] : {};
      const add = addFor(old, next);
      const accepted = first("accepted", next.text), waiting = first("awaiting", old.text || "");
      if (accepted && waiting) {
        add("completion", waiting, accepted, rules.scopeChanges.accepted);
        compareDates(old, next, "dates", false, add);
        continue;
      }
      if (next.unavailable) {
        if (old.topic === next.topic && rx.capability.test(old.tentative) && !old.request && !old.unavailable)
          add("availability", old.tentative, next.unavailable, rules.scopeChanges.refused);
        continue;
      }
      const unclear = options.length > 1 && (byTopic.has(next.topic) || !rules.communication.includes(next.topic));
      if (unclear && next.done.length) {
        const unsupported = next.done.filter(claim =>
          !options.some(f => f.done.some(prior => completion(f, prior) === completion(next, claim))));
        for (const claim of unsupported) add("completion", "", claim);
        if (unsupported.length === next.done.length && !next.firm && !next.dates.size) {
          if (next.whole) offer(old, next);
          continue;
        }
      }
      if (unclear || (old.documents?.length > 1 && old.dates.size > 1 && next.dates.size)) {
        const word = next.word && !has("kanaEnd", next.word) ? next.word : dateTitle(next, "日").slice(0, -1);
        const subject = next.dates.size ? dateTitle(next, next.dates.keys().next().value) : word;
        const snippets = options.slice(0, 3).map(f => {
          const chars = Array.from(f.text);
          return chars.slice(0, 80).join("") + (chars.length > 80 ? "…" : "");
        });
        add("ambiguous", "", next.word || Array.from(next.text).slice(0, 32).join(""), {
          title: "どの" + subject + "のことか確認してください",
          detail: rules.ambiguity + "　" + snippets.join(" ／ ") + (options.length > 3 ? " ほか" : ""),
          candidates: options.map(f => f.text)
        });
        continue;
      }
      const initial = findings.length;
      const sameReport = ["連絡", "共有"].includes(old.topic) && ["連絡", "共有"].includes(next.topic) &&
        rx.reportName.test(next.text) && first("reportName", next.text) === first("reportName", old.text);
      const rescheduled = old.topic === "会議" && next.topic === "振替" && rx.cancelled.test(next.sentence) && !old.cancelled;
      const topics = [old.topic, next.topic];
      const equivalent = next.echo && (topics.every(t => ["出荷", "発送"].includes(t)) ||
        (topics.every(t => ["停止", "無効化"].includes(t)) &&
          ["連携", "通知", "アラート"].some(t => old.text.includes(t) && next.text.includes(t))));
      const different = old.topic && next.topic && old.topic !== next.topic && !(sameReport || rescheduled || equivalent);
      const reversedSteps = different && next.condition && old.condition &&
        rules.topics[topic(old.condition)] === next.topic && rules.topics[topic(next.condition)] === old.topic;
      const feasibility = first("feasibility", old.text || "");
      const executing = different && feasibility && !rules.reporting.includes(next.topic) && old.text.includes(next.word);
      const substitution = (old.topic === "承認" && next.topic === "確認" && old.request) ||
        (next.echo && next.document && next.document === old.document && rx.scheduleTask.test(next.text));
      const extra = different && !executing && !substitution && rules.communication.includes(next.topic);
      const allowed = new Set((old.environments || []).map(environmentKey));
      const env = next.environments.find(e => allowed.size && !allowed.has(environmentKey(e)));
      const document = old.document && next.document && objectKey(old.document) !== objectKey(next.document);
      const edition = old.edition && next.edition && objectKey(old.edition) !== objectKey(next.edition);
      if (old.unavailable && !(different || env || document || edition || next.done.length)) {
        // An unavailable day cannot be used to correct a proposed new date.
        const changes = new Map([...next.dates].filter(([key]) => !old.dates.has(key)));
        if (changes.size) compareDates({}, {...next, dates: changes}, "dates", false, add);
        const types = new Set([...old.dates.keys()].map(dateType));
        if ((next.firm || next.tentative) && ![...changes.keys()].some(k => types.has(dateType(k)))) {
          add("availability", old.unavailable, next.firm || next.tentative);
        }
        continue;
      }
      if (old.cancelled && next.dates.size && !next.cancelled &&
          (!different || (next.echo && old.topic === "中止" && next.topic === "実施"))) {
        const day = [...next.dates.keys()].find(k => old.dates.has(k));
        if (different) add("availability", old.cancelled, next.word, rules.scopeChanges.cancelled);
        else if (day) add("availability", old.cancelled, next.dates.get(day)[0][0], rules.scopeChanges.cancelled);
        else compareDates({}, next, "dates", false, add);
        continue;
      }
      if (!different && old.underway && rx.unstarted.test(old.underway) && rx.started.test(next.underway)) {
        add("completion", old.underway, next.underway, rules.scopeChanges.started);
        continue;
      }
      if (reversedSteps) {
        const approval = [old.topic, next.topic].some(t => ["承認", "確認"].includes(t));
        add("condition", old.condition, next.condition, rules.scopeChanges[approval ? "order" : "workOrder"]);
      } else if (different && !extra && (next.firm || next.tentative || next.echo)) {
        add("target", executing && rules.reporting.includes(old.topic) ? feasibility : old.word, next.word);
      } else if (env) {
        if (next.environments.some(e => allowed.has(environmentKey(e)))) {
          add("target", old.env, env, {
            title: "対象の環境が増えています", aspect: "環境",
            detail: "追加の環境にも作業してよいか、適用範囲を確認してください。"
          });
        } else {
          add("target", old.env, env, old.request ? rules.scopeChanges.environment : {aspect: "環境"});
        }
      } else if (document) {
        add("target", old.document, next.document, {aspect: rules.objectAspect, ...(next.documents.length > 1 ? rules.scopeChanges.document : {})});
      } else if (edition) {
        add("target", old.edition, next.edition, {aspect: rules.objectAspect});
      }
      let expanded = old.text && (!different || (rules.reporting.includes(next.topic) &&
        rules.reporting.includes(old.topic))) && compareFields(old, next, add);
      if (old.text && !different && (next.context || next.firm || next.tentative || next.echo || rx.destination.test(next.text) || rx.site.test(next.text))) {
        for (const [field, a, b] of scopeChanges(old, next)) {
          add("target", a, b, rules.scopeChanges[field]);
          expanded = true;
        }
      }
      const scheduled = !different && next.dates.size && old.dates?.size && !env && !document;
      const confirmed = old.established || first("fixed", old.text || "");
      const restated = !different && (next.echo || rx.statusEnd.test(next.text) || rx.statusTail.test(next.text) || rx.reported.test(next.text));
      if ((scheduled || restated || (next.context && !different)) && next.tentative && confirmed &&
          !old.tentative && !rx.capability.test(next.tentative))
        add("certainty", confirmed, next.tentative, rules.scopeChanges[scheduled ? "reopened" : "reconsidered"]);
      const settled = first("fixed", next.text);
      if (old.text && restated && settled && !next.firm && !next.tentative && !extra && old.tentative &&
          !rx.capability.test(old.tentative)) add("certainty", old.tentative, settled);
      else if (old.text && restated && !next.firm && !next.tentative && !next.done.length && !extra &&
          rx.uncertain.test(old.tentative) && rx.asserted.test(next.text))
        add("certainty", old.tentative, first("asserted", next.text));
      const assignedElsewhere = !tied.length && old.request && !old.owner && next.owner && !rx.self.test(next.owner);
      if (next.firm) {
        if (old.tentative && !extra) {
          const unsettled = old.tentative === "未定" || rx.unsettled.test(old.tentative);
          const label = rx.capability.test(old.tentative) ? rules.scopeChanges.capability :
            unsettled ? {title: rules.unsettledTitle} : {};
          add("certainty", old.tentative, next.firm, label);
        }
        const hasBasis = old.firm || old.tentative || old.done?.length || old.condition || old.dates?.size || old.owner;
        if (!assignedElsewhere && (extra || (old.request && (!different || reversedSteps)) || (!old.word && !old.label && !scheduled) || (!different && !hasBasis))) {
          const confirmation = rules.scopeChanges[env ? "differentEnvironment" : "requested"];
          // The worker that the reply itself names for this work.
          const worker = workerOf(next), party = worker && !rx.self.test(worker) ? {party: worker} : {};
          add("promise", "", next.firm, old.request && (!different || reversedSteps) ? {requested: true, ...party, ...confirmation} : party);
        }
      }
      if (old.text && !(different || env || document || edition || expanded) && (next.firm || next.echo || next.tentative))
        expanded = comparePlaces(old, next, add);
      const editable = !(different || env || document || edition || expanded || old.unavailable || next.shared || old.separatedWeek ||
        (old.tentative && next.firm) ||
        rx.unsettled.test(old.text || ""));
      if ((next.firm || next.tentative || next.echo) && !extra && !reversedSteps) {
        let changed = old.condition || (!different && next.condition && (old.firm || old.tentative));
        if (old.sequence && old.sequence === next.sequence && old.condition.endsWith("なら") &&
            !next.condition && !old.requirements.size) changed = false;
        const types = new Set([...next.requirements.keys()].map(dateType));
        const before = s => rx.beforeApproval.test(s) || rx.beforeWork.test(s);
        const reversed = before(old.condition || "") !== before(next.condition);
        if (changed && (!sameCondition(old.condition || "", next.condition) || bothNeeds(old.condition || "", next.sentence) === "swapped" || reversed ||
            [...old.requirements.keys()].some(k => !types.has(dateType(k))))) {
          const order = [old.condition, next.condition].some(s => rx.beforeWork.test(s)) ? "workOrder" : "order";
          add("condition", old.condition, next.condition || first("regardlessOf", next.text) ||
            (tooEarly(old.condition || "", next.text)), {
            sentence: next.conditionLine || next.sentence, sourceSentence: old.conditionLine || old.sentence,
            ...(reversed && old.condition && next.condition ? rules.scopeChanges[order] : {})
          });
        } else if (changed) {
          compareDates(old, next, "requirements", editable, add);
        }
      }
      for (const claim of next.done) {
        if ((scheduled || (old.text && restated)) && rx.fixed.test(claim) &&
            (old.tentative || rx.fixed.test(old.text))) continue;
        if (env || document || edition || !(old.done || []).some(prior => completion(old, prior) === completion(next, claim))) {
          const named = old.label && old.label === next.label;
          add("completion", (different && !named) || env || document || edition ? "" : old.underway || old.tentative || "", claim);
        }
      }
      const originalOwner = old.owner || (next.owner ? old.speaker || "" : "");
      // 「弊社」 in the message is 「貴社」 in the reply, and the other way round.
      const party = (name, sender, reader) => rx[sender].test(name) ? 1 : rx[reader].test(name) ? 2 : name;
      let sameSide = originalOwner && next.owner && party(originalOwner, "self", "other") === party(next.owner, "other", "self");
      const handedBack = rx.delegated.test(next.text) && rx.self.test(originalOwner);
      const accepting = old.request && ((!originalOwner && rx.self.test(next.owner)) ||
        (rx.other.test(originalOwner) && (!next.owner || rx.self.test(next.owner))));
      if (rx.self.test(originalOwner) && rx.self.test(next.owner) && !old.request && !different &&
          (!next.echo || (originalOwner === "私" && next.owner === "私"))) {
        sameSide = true;
        add("owner", originalOwner, next.owner, {title: "「" + next.owner + "」が指す担当者を確認してください",
          detail: "受信文の書き手から返信する人に担当を移してよいか、名前で確認してください。"});
      }
      // One name can cover both steps of a sentence (「Aさんが集計し、報告します」).
      const stated = sameSide || handedBack || (next.owner && !originalOwner &&
        ((old.text || "").includes(next.owner) || old.near?.owner === next.owner)) ||
        (originalOwner && !next.owner && next.near.owner === originalOwner);
      const task = next.topic === "担当" || next.topic.length < 2 || has("crewName", next.topic) ? "" : next.topic;
      const label = task ? {title: task + "の担当者を確認してください"} : {};
      for (const fact of tied) {
        const was = fact.post, now = next.post;
        compared.push([next.sentence, now.at, now.at + now.who.length]);
        if (!sameCrew(was.full, now.full))
          addFor(fact, next)("owner", was.who, now.who, {derived: true, sourceAt: was.at, at: now.at, ...label});
      }
      if (!tied.length && !accepting && !stated && next.owner !== originalOwner && (next.owner || (next.firm && !different && next.speaker !== originalOwner))) {
        if (assignedElsewhere)
          label.detail = "あなたへの依頼をこの人に任せる場合は、依頼者と担当者の両方に確認してください。";
        if (originalOwner && !old.owner) Object.assign(label, {sourceSentence: old.intro, sourceAt: old.intro.indexOf(originalOwner)});
        add("owner", originalOwner, next.owner, label);
      }
      // Recovery time is not a deadline for a new follow-up.
      compareDates(extra || old.unavailable ? {} : old, next, "dates", editable, add);
      if (findings.length > initial && !assignedElsewhere && !env && !expanded && !reversedSteps &&
          next.whole &&
          !findings.slice(initial).some(f => f.kind === "ambiguous")) offer(old, next);
    }
    for (const next of declined) {
      const options = namedTask(before, candidates(byTopic, next).filter(f => sameWork(f, next)), next, after);
      const same = denied.some(f => (sameWork(f, next) || rx.leaveAs.test(next.refused)) &&
        (overlaps(f, next) || options.some(o => o.sentence === f.sentence)));
      if (options.length === 1 && !same && !next.condition) {
        const [old] = options;
        if (rx.pendingGate.test(old.condition) && rx.waitAction.test(old.text)) continue;
        if ((old.request || old.firm) && !old.unavailable)
          addFor(old, next)("availability", old.word, next.refused, rules.scopeChanges.declined);
      }
    }
    function lineOf(text, at) {
      const m = [...all("sentence", text)].find(s => s.index <= at && at < s.index + s[0].length);
      return m ? [m[0].trim(), at - m.index - (m[0].length - m[0].trimStart().length)] : ["", 0];
    }
    const factAt = (found, sentence, at) => found.findLast(f => f.sentence === sentence && f.offset <= at);
    const claims = scope(reply), excluded = [...scope(source)].some(([k, v]) => v.excluded && claims.get(k)?.excluded === false);
    // Whatever the task comparison left unexplained.
    const placed = compared.concat(findings.filter(f => f.reply && !f.requested && f.kind !== "ambiguous").map(f => {
      const at = f.at ?? f.sentence.indexOf(f.reply);
      return [f.sentence, at, at + f.reply.length];
    }));
    const stated = findings.filter(f => f.reply && ["completion", "certainty"].includes(f.kind))
      .map(f => [f.sentence, f.at ?? f.sentence.indexOf(f.reply)]);
    const reversedLines = new Set();
    const kindOf = {owner: "owner", settled: "certainty", reconsidered: "certainty", order: "condition",
      combination: "condition", gate: "condition", requirement: "condition", relative: "date", ordinal: "date", daypart: "date", prohibited: "availability", need: "condition", polarity: "availability"};
    for (const [key, was, now] of prior.size ? [] : differences(left, right)) {
      if (truncated) break;
      const [sentence, at] = lineOf(reply, now.at), end = at + now.word.length;
      const opposite = ["need", "polarity"].includes(key);
      const asked = sub("handedOver", sentence, "");
      // 「…と伝え、点呼もお願いします」 asks for the last part only.
      if ((has("question", asked) && (has("asking", asked) || partAt(right, now.at).end - now.at >= sentence.length - at)) ||
          (!opposite && !["gate", "unlike"].includes(key) && has("negative", key === "settled" ? partAt(right, now.at).text : sentence))) continue;
      // 「不要」 against 「必要」 already says that the work is wanted after all.
      if (key === "prohibited" && reversedLines.has(sentence)) continue;
      if (opposite) reversedLines.add(sentence);
      const [origin, start] = was ? lineOf(source, was.at) : ["", 0];
      if (!now.word && findings.some(f => f.kind === "condition" && f.sourceSentence === origin)) continue;
      // One action of the message is replaced once.
      if (key === "target" && was && findings.some(f => f.kind === "target" && f.source === was.word && f.sourceSentence === origin)) continue;
      if (excluded && key === "extent") continue;
      // 「8時の点灯と20時の消灯、どちらも」: one list restates several tasks.
      const bare = findings.findIndex(f => (key === "daypart" || (key === "relative" && has("together", sentence))) && f.kind === "date" && !f.source && f.sentence === sentence &&
        f.reply === now.word && f.at === at);
      if (bare >= 0) findings.splice(bare, 1);
      else if (now.word && placed.some(([line, from, to]) => line === sentence && at < to && from < end)) continue;
      if (key === "settled" && stated.some(([line, from]) => line === sentence &&
          !has("partBreak", sentence.slice(Math.min(from, at), Math.max(from, at))))) continue;
      placed.push([sentence, at, end]);
      const old = factAt(before, origin, start) || {sentence: origin}, next = factAt(after, sentence, at) || {sentence, text: sentence};
      addFor(old, next)(kindOf[key] || "target", was ? was.word : "", now.word,
        {...rules.scopeChanges[key], derived: true, ...(now.word ? {at} : {}), ...(was ? {sourceAt: start} : {})});
      // The difference found answers which task this is about.
      for (let i = findings.length - 1; i >= 0; i--)
        if (findings[i].kind === "ambiguous" && findings[i].sentence === sentence) findings.splice(i, 1);
    }
    if (pending.size || postponed.size || venues.size) {
      for (const [raw] of all("sentence", reply)) {
        const line = raw.trim();
        if (rx.question.test(line) || rx.negative.test(line)) continue;
        const next = {sentence: line, text: line};
        for (const item of all("held", line)) {
          const key = item[1].replace(/^[「『]+/u, ""), prior = pending.get(key);
          if (!prior || !item[2].startsWith("承認") || prior[1][2].startsWith("承認")) continue;
          const at = item.index + item[0].lastIndexOf(item[2]);
          if (findings.some(f => f.sentence === line && f.kind === "completion" && f.reply === item[2] && f.at === at)) continue;
          addFor({sentence: prior[0]}, next)("completion", prior[1][2], item[2], {
            title: Array.from(key).slice(0,40).join("") + "の承認を確認してください",
            sourceAt: prior[1].index + prior[1][0].lastIndexOf(prior[1][2]), at
          });
        }
        if (line.includes("今回") && rx.firm.test(line) && !/次回|次期|来期|後日|対象外/u.test(line)) {
          for (const [word, sentence] of postponed) {
            if (line.includes(word) && !rx.postponed.test(line))
              addFor({sentence}, next)("target", sentence, word, rules.scopeChanges.postponed);
          }
        }
        const venue = first("venue", line), original = venues.get(venue);
        if (original && rx.fixed.test(original) && rx.tentative.test(line)) {
          addFor({sentence: original}, next)("certainty", first("fixed", original), first("tentative", line), {
            title: "確定した会場が候補に変わっています", detail: "確定した会場と参加者への案内を確認してください。"
          });
        }
      }
    }
    const previousScope = scope(source);
    if (previousScope.size) {
      const current = scope(reply);
      if (previousScope.size === 1 && current.size === 1 && !findings.length) {
        const [[item, claim]] = current, previous = previousScope.get(item);
        if (previous && previous.excluded === claim.excluded && source.trim().replace(/。+$/u, "") === previous.sentence &&
            reply.trim().replace(/。+$/u, "") === claim.sentence) unknown = false;
      }
      for (const [item, claim] of current) {
        const previous = previousScope.get(item);
        if (previous?.excluded && !claim.excluded) {
          addFor(previous, claim)("target", previous.text, claim.text);
          if (findings.length === 1) unknown = false;
          offer({}, claim);
        }
      }
    }
    const unclear = findings.some(f => f.kind === "ambiguous");
    if (unparsed && !unclear && (findings.some(f => !f.requested) ||
        (!unsaid(reply, left) && !has("question", sub("handedOver", reply.trim().replace(/。+$/u, ""), "")) &&
         common(termsOf(sub("date", reply, " ")), termsOf(sub("date", source, " "))).length))) unknown = false;
    return { findings, suggestions, unknown: unknown || unclear || truncated, truncated };
  }

  // A message must not outlive its check.
  return { check(source, reply) {
    try {
      return check(source, reply);
    } finally {
      for (const known of kept) known.clear();
      kept.clear();
    }
  } };
})();
