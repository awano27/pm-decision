// Generated with the patterns in kimeru/premise_check.py. Never interpolate user input as a pattern.
const PremiseCheck = (() => {
  "use strict";
  const { patterns, aliases, dateFields, applied: APPLIED } = /*__PREMISE_RULES__*/{};
  const compile = flags => Object.fromEntries(Object.entries(patterns).map(([k, s]) => [k, new RegExp(s, flags)]));
  const rx = compile("i");
  const all = compile("gi");
  const normal = value => value.normalize("NFKC").trim().toLowerCase();

  function text(value) {
    return normal(value).replace(all.tag, "").replace(/\s+/g, "")
      .replace(/曜日/g, "曜").replace(/本日/g, "今日")
      .replace(all.calendar, (_, y, m, d) => (y ? y + "年" : "") + m + "月" + d + "日")
      .replace(all.clock, (_, hour, colon, minutes) => {
        const minute = Number(colon || minutes || 0);
        return hour + "時" + (minute ? minute + "分" : "");
      }).replace(/時半/g, "時30分")
      .replace(all.daymark, (_, day) => day + "曜")
      .replace(all.half, (_, part, hour) =>
        Number(hour) + (part !== "午前" && Number(hour) < 12 ? 12 : 0) + "時");
  }

  function environments(s) {
    return new Set(Array.from(s.matchAll(all.environment), m => m[1] || m[2]));
  }

  function* parts(value, watch) {
    const context = environments(text(value));
    for (const raw of value.split(rx.split)) {
      const valueText = text(raw);
      if (watch && !valueText.includes(watch)) continue;
      const subject = valueText.replace(all.environment, "");
      const words = watch ? [watch] : subject.match(all.topic) ||
        (names(valueText.replace(all.when, "|")).length ? null : subject.match(all.general));
      if (!words?.length) continue;
      const topics = new Set(words.map(word => Object.hasOwn(aliases, word) ? aliases[word] : word));
      const local = environments(valueText);
      const env = local.size ? local : context;
      if (env.size <= 1) yield { raw: raw.trim(), text: valueText, topics, env: [...env][0] || "" };
    }
  }

  function dates(text) {
    const fields = [];
    for (const key of dateFields) {
      const values = text.match(all[key]);
      if (values) fields.push([key, values]);
    }
    return fields;
  }

  // Record the original line that supplied each date; do not compare all pairs of lines.
  function premises(value, watch) {
    const byTopic = new Map();
    for (const old of parts(value, watch)) {
      const fields = dates(old.text);
      for (const topic of old.topics) {
        if (!byTopic.has(topic)) byTopic.set(topic, new Map());
        const groups = byTopic.get(topic);
        if (!groups.has(old.env)) groups.set(old.env, { first: old.raw });
        const group = groups.get(old.env);
        for (const [key, values] of fields) {
          if (!group[key]) group[key] = { quote: old.raw, known: new Set() };
          for (const v of values) group[key].known.add(v);
        }
      }
    }
    return byTopic;
  }

  function candidate(groups, env, changed, fields) {
    if (!groups || (!env && groups.size !== 1)) return "";
    const group = env ? groups.get(env) || groups.get("") : groups.values().next().value;
    if (!group) return "";
    if (changed) return group.first;
    for (const [key, values] of fields) {
      if (group[key] && !values.some(v => group[key].known.has(v))) return group[key].quote;
    }
    return "";
  }

  // Mirrors _names to _named_change in kimeru/premise_check.py. The shared examples compare both.
  // The links between the words of a name are kept for the page only: sameThing reads them.
  function names(bare) {
    const found = [];
    for (const m of bare.matchAll(all.named)) {
      const label = m[1].replace(rx.caption, "");
      // Each word with the link after it: a word for the schedule is taken off with its own link.
      const stem = m[1].replace(rx.plan, ""), joins = stem.match(all.link) || [];
      const kept = stem.split(rx.link).map((w, i) => [w, joins[i] || ""]).filter(([w]) => w && w.replace(rx.plan, ""));
      const words = kept.map(([w]) => w);
      if (words.length && !(words.length === 1 && rx.manner.test(m[1] + (m[2] || "")))) found.push({ head: words.at(-1), about: words.slice(0, -1), object: m[2] === "を", at: m.index,
        label: label || words.at(-1), links: kept.slice(0, -1).map(([, link]) => link) });
    }
    return found;
  }

  function* statements(value, seed = "") {
    let carried = seed ? names(text(seed).replace(all.when, "|") + "は") : [];
    for (const raw of value.split(rx.sentence)) {
      const sentence = text(raw);
      if (!sentence || rx.retracted.test(sentence)) continue;
      const asked = rx.question.test(sentence);
      for (const clause of sentence.split(rx.clause)) {
        const bare = clause.replace(all.when, "|"), own = names(bare);
        if (own.length) carried = own;
        if (!carried.length) continue;
        const rest = own.length ? bare.slice(own.at(-1).at + own.at(-1).head.length) : bare;
        const verbs = Array.from(rest.matchAll(all.verb), m => m[1])
          .filter(v => v.replace(rx.filler, "") && !rx.moved.test(v));
        yield { quote: raw.trim(), same: sentence, asked, clause, bare, names: carried, verb: verbs.at(-1) || "" };
      }
    }
  }

  const alike = (a, b) => !!a && !!b && (a === b || (Math.min(a.length, b.length) > 1 && (a.endsWith(b) || b.endsWith(a))));
  const anyAlike = (left, right) => left.some(a => right.some(b => alike(a, b)));

  function sameTask(next, was, verb, oldVerb) {
    if (alike(next.head, was.head)) return !(verb && oldVerb && verb[0] !== oldVerb[0]) &&
      (!next.about.length || !was.about.length || anyAlike(next.about, was.about));
    return (!verb && alike(next.head, oldVerb) && anyAlike(next.about, [was.head])) ||
      (!oldVerb && alike(verb, was.head) && anyAlike([next.head], was.about));
  }

  function clauseDates(value, change) {
    const arrival = change && value.match(rx.arrival);
    const found = new Map(dates(arrival ? arrival[0] : value.replace(all.former, "")).map(([key, values]) => [key, new Set(values)]));
    if (change) return found;
    const ends = new Set((value.match(all.until) || []).map(t => t.slice(0, -2)));
    found.set("time", new Set([...found.get("time") || []].filter(t => !ends.has(t))));
    found.set("until", ends);
    for (const [key, values] of found) {
      if (!values.size || ["year", "week", "relative"].includes(key)) found.delete(key);
    }
    return found;
  }

  function namedChange(context, news, seed) {
    const known = new Map();
    for (const was of statements(context)) {
      const objects = was.names.filter(n => n.object).map(n => n.head);
      for (const name of was.names) {
        const key = JSON.stringify([name.head, name.about, was.verb, objects]);
        if (!known.has(key)) known.set(key, { name, verb: was.verb, objects, quote: was.quote, same: was.same,
          clause: was.clause, dates: new Map(), fixed: new Map() });
        const entry = known.get(key);
        for (const [kind, change] of [["dates", true], ["fixed", false]]) {
          for (const [field, values] of clauseDates(was.clause, change)) {
            if (!entry.dates.size) Object.assign(entry, { quote: was.quote, same: was.same, clause: was.clause });
            if (!entry[kind].has(field)) entry[kind].set(field, new Set());
            for (const v of values) entry[kind].get(field).add(v);
          }
        }
      }
    }
    let applied = null;
    for (const next of statements(news, seed)) {
      if ([rx.unchanged, rx.still, rx.question].some(rule => rule.test(next.clause))) continue;
      if (next.asked && rx.asked.test(next.clause)) continue;
      const moved = rx.moved.exec(next.bare);
      let subjects = next.names;
      if (moved) {
        const before = subjects.filter(n => n.at <= moved.index).slice(-1);
        if (before.length) subjects = before;
      }
      const found = clauseDates(next.clause, !!moved);
      if (!moved && !found.size) continue;
      const verb = moved ? "" : next.verb;
      const objects = next.names.filter(n => n.object).map(n => n.head);
      for (const name of subjects) {
        if (rx.topic.test((name.head + verb).replace(all.environment, ""))) continue;
        for (const was of known.values()) {
          if (next.same === was.same || !sameTask(name, was.name, verb, was.verb)) continue;
          if (!name.object && objects.length && was.objects.length && !anyAlike(objects, was.objects)) continue;
          const before = moved ? was.dates : was.fixed;
          const label = was.name.label.endsWith(name.label) ? was.name.label : name.label;
          const hit = { label, head: name.head, old: was.name.head, premise: was.quote, evidence: next.quote,
            was: was.clause, now: next.clause, moved: !!moved };
          const differs = [...found].some(([k, values]) => before.has(k) && ![...values].some(v => before.get(k).has(v)));
          if (differs || (moved && !(rx.settled.test(next.clause) && [...found.keys()].every(k => before.has(k))))) {
            return { ...hit, applied: false };
          }
          if (moved && found.size) applied ||= { ...hit, applied: true };
        }
      }
    }
    return applied;
  }

  // Each stated date with its time, such as "30日21時".
  const slots = value => Array.from(value.matchAll(all.slot), m => m[0].replace(/の/g, ""));

  function newSlots(value) {
    const arrival = value.match(rx.arrival);
    return slots(arrival ? arrival[0] : value.replace(all.former, ""));
  }

  // The label as the person wrote it. Matching works on lower-case text without spaces.
  function written(label, quote) {
    const value = quote.normalize("NFKC"), at = value.toLowerCase().indexOf(label);
    return at >= 0 && value.toLowerCase().length === value.length ? value.slice(at, at + label.length) : label;
  }

  // Whether the changed thing is what was decided, not a condition for it.
  function isMain(content, premise, word) {
    const from = content.indexOf(premise);
    if (from < 0) return false;
    const sentence = text(content.slice(from).split(rx.sentence)[0]);
    const at = sentence.indexOf(word);
    return !rx.condition.test(at >= 0 ? sentence.slice(at + word.length) : sentence);
  }

  function changeOf(content, news, label, words, premise, evidence, was, now) {
    const cancelled = rx.cancelled.test(now);
    const stated = cancelled ? [] : newSlots(now);
    let before = slots(was).filter(s => !stated.includes(s));
    const former = now.match(rx.former);
    if (!before.length && former) before = slots(former[0]).slice(0, 1);
    const after = stated.find(s => !before.includes(s)) || "";
    const kinds = dates(after).map(([key]) => key);
    const old = before.find(s => dates(s).some(([key]) => kinds.includes(key))) || before[0] || "";
    let state = cancelled ? "cancelled" : after ? "moved" : "";
    if (!state && (text(evidence).includes("未定") || news.split(rx.sentence).some(s => rx.undecided.test(text(s))))) state = "undecided";
    const word = words.find(w => text(premise).includes(w)) || words[0];
    return { subject: written(written(label, premise), evidence), before: old, after, state, main: isMain(content, premise, word) };
  }

  function topicLabel(topic, words, ...texts) {
    for (const value of texts) {
      const name = names(value.replace(all.when, "|")).find(n => words.some(w => n.label.includes(w)));
      if (name) return name.label;
    }
    return topic;
  }

  function changeNotice(news) {
    return news.split(rx.sentence).map(text).some(sentence => !rx.retracted.test(sentence) &&
      sentence.split(rx.clause).some(clause => rx.moved.test(clause) &&
        ![rx.unchanged, rx.still, rx.question].some(rule => rule.test(clause))));
  }

  function impact(context, topic, update) {
    const test = context.match(rx.test);
    if (!test && topic === "承認") {
      const task = context.match(rx.dependent);
      if (task) return "承認の状況が" + task[0] + "の条件に影響するか確認してください。";
    }
    if (!test || !["復旧", "納品", "承認", "入荷", "テスト"].includes(topic)) {
      return "この変更が、記録した決定の条件に影響するか確認してください。";
    }
    const timing = update.match(rx.timing);
    const task = test[1] + "の" + test[2] + test[3];
    let result;
    if (timing && timing[1] === test[1] && topic !== "テスト") {
      result = topic + "が" + timing[1] + timing[2] + "になると、" + task + "に必要な時間が足りない可能性があります。";
    } else {
      result = task + "に必要な時間を確保できるか確認してください。";
    }
    if (/公開|リリース/.test(context)) result += "公開の可否は別途判断してください。";
    return result;
  }

  function compare(decision, news) {
    const content = decision.content || "";
    const assumption = decision.assumption || content;
    const watch = text(decision.watch || "");
    const context = (decision.assumption || "") + "\n" + content;
    const tags = new Set(Array.from(normal(context + "\n" + news).matchAll(all.tag), m => m[1]));
    if (decision.project) tags.add(normal(decision.project));
    const empty = { matched: false, applied: false, premise: "", evidence: "", impact: "", change: null };
    if (tags.size > 1) return { ...empty, reason: "プロジェクトの指定が一致しません。" };
    const before = premises(assumption, watch);
    let applied = null;
    for (const update of parts(news, watch)) {
      if ([rx.unchanged, rx.question, rx.retracted].some(rule => rule.test(update.text))) continue;
      const changed = rx.change.test(update.text);
      if (!changed && !rx.schedule.test(update.text)) continue;
      const fields = changed ? [] : dates(update.text);
      for (const topic of update.topics) {
        const premise = candidate(before.get(topic), update.env, changed, fields);
        if (!premise) continue;
        const old = text(premise);
        const words = [topic, ...Object.keys(aliases).filter(w => aliases[w] === topic)];
        const change = changeOf(content, news, topicLabel(topic, words, update.text, old), words, premise, update.raw, old, update.text);
        const arrival = changed && update.text.match(rx.arrival);
        if (arrival && slots(old).length === 1) {
          const said = dates(arrival[0]), had = new Map(dates(old));
          if (said.length && said.every(([k, values]) => values.every(v => had.get(k)?.includes(v)))) {
            applied ||= { ...empty, applied: true, premise, evidence: update.raw, reason: APPLIED };
            continue;
          }
        }
        const reason = "「" + change.subject + (changed ? "」に関する変更の記載があります。" : "」の日時が前提と異なります。");
        return { matched: true, applied: false, premise, evidence: update.raw, reason,
          impact: impact(text(context), topic, update.text), change };
      }
    }
    const named = watch ? null : namedChange(context, news, Array.from([...tags].join("")).slice(0, 40).join(""));
    if (named && !named.applied) {
      const change = changeOf(content, news, named.label, [named.old, named.head], named.premise, named.evidence, named.was, named.now);
      return { matched: true, applied: false, premise: named.premise, evidence: named.evidence,
        reason: "「" + change.subject + (named.moved ? "」に関する変更の記載があります。" : "」の日時が前提と異なります。"),
        impact: impact(text(context), named.head, text(named.evidence)), change };
    }
    if (named) applied ||= { ...empty, applied: true, premise: named.premise, evidence: named.evidence, reason: APPLIED };
    if (applied) return applied;
    if (changeNotice(news)) {
      return { ...empty, reason: "新しい情報に変更の記載がありますが、この決定の対象かどうかを特定できませんでした。" };
    }
    return { ...empty, reason: "同じ対象について、変更や日時の違いを示す記載は見つかりませんでした。" };
  }

  const dated = value => dates(text(value)).filter(([key]) => key !== "period" && key !== "year");
  const DAYS = ["date", "day", "weekday", "relative"];
  const hasDay = value => dated(value).some(([key]) => DAYS.includes(key));

  // The parts of one date that another text repeats. If the date has a day, a time
  // alone says nothing: many things happen at 9 o'clock.
  function repeats(date, value) {
    const was = new Map(dated(date)), has = new Map(dated(value));
    if (was.has("week") && has.has("week") && was.get("week")[0] !== has.get("week")[0]) return [];
    const number = v => v.match(/(\d+)日$/)?.[1];
    const same = key => (has.get(key) || []).filter(v => was.get(key)?.includes(v));
    let days = DAYS.flatMap(same);
    // "18日" repeats "4月18日", but "5月18日" does not.
    if (!days.length) days = [["date", "day"], ["day", "date"]].flatMap(([a, b]) =>
      (has.get(b) || []).filter(v => (was.get(a) || []).some(old => number(old) === number(v))));
    return !days.length && hasDay(date) ? [] : [...new Set([...days, ...same("time")])];
  }

  // Negative if the first date is earlier, positive if later, null if the texts do not say
  // enough to tell. A bare day near the other end of the month may belong to another month.
  function order(value, limit) {
    const one = text(value), two = text(limit);
    if (rx.nextmonth.test(one) || rx.nextmonth.test(two)) return null;
    const a = new Map(dated(value)), b = new Map(dated(limit));
    if ([...a.values(), ...b.values()].some(values => values.length !== 1)) return null;
    const both = key => a.has(key) && b.has(key);
    const day = fields => Number.parseInt(fields.get("day")[0], 10);
    const minutes = fields => { const [, h, m] = fields.get("time")[0].match(/(\d+)時(?:(\d+)分)?/); return h * 60 + Number(m || 0); };
    let gap = null;
    if (both("date")) {
      const position = fields => { const [, m, d] = fields.get("date")[0].match(/(\d+)月(\d+)日/); return m * 31 + Number(d); };
      gap = position(a) - position(b);
      if (Math.abs(gap) > 180) return null;
    } else if (both("day")) {
      gap = day(a) - day(b);
      if (Math.abs(gap) > 15) return null;
    } else if (both("weekday") && a.get("week")?.[0] === b.get("week")?.[0]) {
      const position = fields => "月火水木金土日".indexOf(fields.get("weekday")[0][0]);
      gap = position(a) - position(b);
    }
    if (gap === 0) gap = both("time") ? minutes(a) - minutes(b) : null;
    return gap;
  }

  // The dates a text states, and whether two texts state different ones.
  const stated = value => slots(text(value));
  const redated = (before, after) => JSON.stringify(dated(before)) !== JSON.stringify(dated(after));
  const covers = (value, part) => dated(part).every(([key, values]) => values.every(v => new Map(dated(value)).get(key)?.includes(v)));

  // Names that a sentence is about. A noun phrase on its own counts as one.
  const about = value => names(text(value).replace(all.when, "|") + "は");
  const sameName = (a, b) => sameTask(a, b, "", "");
  // Whether two labels name one thing: the same name once the words for its schedule are taken off.
  // A name may leave out の, or the particle before it ("設備点検" for "設備の点検", "本社の報告" for
  // "本社への報告"). Where each has a の that the other lacks ("課長代理の面談", "課長の代理面談"), or the
  // particles differ ("本社への報告", "本社からの報告"), they are other things.
  // Nothing is guessed here, unlike where news is matched to a decision: a longer name, or one with
  // another qualifier, is another thing.
  const spelled = name => [...name.about, name.head].join("");
  // Where の joins the words of a name: the number of letters before it, and the particle before it if
  // the name has one there. より says the same as から.
  const joints = name => name.about.map((_, i) => [name.about.slice(0, i + 1).join("").length,
    name.links[i].slice(0, -1).replace("より", "から")]);
  const within = (few, many) => few.every(([at, by]) => many.some(([place, other]) => place === at && (!by || !other || by === other)));
  const sameThing = (a, b) => a === b || about(a).slice(0, 1).some(x => about(b).slice(0, 1).some(y =>
    spelled(x) === spelled(y) && (within(joints(x), joints(y)) || within(joints(y), joints(x)))));
  const sentences = value => value.split(rx.sentence).map(s => s.trim()).filter(Boolean);
  // Whether the text is mainly about the named thing, or only mentions it by its full name.
  function concerns(label, value) {
    const item = about(label)[0];
    const words = n => [n.head, ...n.about];
    return !!item && sentences(value).some(s => about(s).slice(0, 1).some(n => sameName(n, item) ||
      words(item).every(word => anyAlike([word], words(n)))));
  }
  function mentions(label, value) {
    const name = text(label);
    return name.length > 1 && text(value).includes(name);
  }

  // Words such as "翌朝" take their meaning from another date. "納品完了後" takes it from
  // the delivery, which is another matter unless the delivery is what moved.
  function anchored(value, subject) {
    const line = text(value), found = line.match(rx.anchored);
    if (!found) return "";
    const lead = line.slice(0, found.index).split(/[、，,。]/).at(-1).match(/[一-龠々ァ-ヶーa-z0-9]+の?$/)?.[0].replace(/の$/, "") || "";
    const name = text(subject);
    return !lead || !name || name.includes(lead) || lead.includes(name) ? found[0] : "";
  }

  // From one version of a decision to the next: what moved, sentence by sentence. Only
  // sentences about the same thing are compared, so two dates of different matters never form a change.
  function shifts(before, after, main = true) {
    const had = sentences(before).filter(s => stated(s).length), changes = [];
    const has = sentences(after).filter(s => stated(s).length);
    for (const now of has) {
      const item = about(now)[0];
      const same = had.filter(s => item && about(s).some(n => sameName(n, item)));
      const was = same.length ? same.find(s => redated(s, now)) : had.length === 1 && has.length === 1 ? had[0] : null;
      if (!was || same.some(s => !redated(s, now)) || !redated(was, now)) continue;
      const subject = names(text(now).replace(all.when, "|"))[0]?.label || text(now).match(rx.topic)?.[0];
      const fresh = stated(now).find(s => !stated(was).includes(s));
      const old = stated(was).find(s => !stated(now).includes(s)) || "";
      if (subject && fresh) changes.push({ subject: written(subject, now), before: old, after: fresh, state: "moved", main });
    }
    return changes;
  }

  const STAYS = /変わりは?(?:ない|なく|ありません|ございません)|据え?置|そのまま|(?:従来|当初|現状|前回|今まで)の?(?:通り|どおり|まま)|のまま(?!では|じゃ|でな|で(?:よ|い)い?か)/;
  const UNSURE = /限りません|限らない|かもしれ|可能性|未定/;
  const stays = clause => (rx.unchanged.test(clause) || STAYS.test(clause)) && !UNSURE.test(clause) && !rx.question.test(clause);

  // "…になりますが受付は…" is about two things even without a comma.
  const apart = value => value.replace(/(ます|です|した)が(?![、，,。])/g, "$1が、");

  // What the news says does not change, by name. "ほかの予定" names nothing in particular.
  function unchanged(news, moved = "") {
    const found = new Map(), item = moved && about(moved)[0];
    for (const raw of apart(news).split(rx.sentence)) {
      const sentence = text(raw);
      if (rx.question.test(sentence) || rx.retracted.test(sentence)) continue;
      for (const clause of sentence.split(rx.clause).filter(stays)) {
        const bare = clause.replace(all.when, "|").replace(/への影響/g, "").replace(/に(?=変更|変わり|影響|遅れ|延期)/g, "は")
          .replace(/([一-龠々ァ-ヶーa-z0-9])[と・](?=[一-龠々ァ-ヶーa-z0-9])/g, "$1は");
        for (const name of names(bare)) {
          if (!item || !sameName(name, item)) found.set(name.label, written(name.label, raw));
        }
      }
    }
    return [...found.values()].slice(0, 12);
  }

  // What the news dates or moves, but the record does not name.
  function unlisted(news, known) {
    const had = sentences(known).flatMap(about), found = new Map();
    for (const next of statements(apart(news))) {
      if (stays(next.clause) || [rx.unchanged, rx.still, rx.question].some(rule => rule.test(next.clause))) continue;
      if (next.asked && rx.asked.test(next.clause)) continue;
      const moved = rx.moved.exec(next.bare);
      if (!moved && !dated(next.clause).length) continue;
      const before = moved ? next.names.filter(n => n.at <= moved.index).slice(-1) : [];
      const [name] = before.length ? before : next.names;
      if (!had.some(n => sameName(n, name))) found.set(name.label, written(name.label, next.quote));
    }
    return [...found.values()].slice(0, 3);
  }

  // Sentences that state a day and that the known texts do not carry already. A request is not a fact.
  function facts(texts, known) {
    const seen = sentences(known), found = [];
    const carried = s => [...seen, ...found].some(k => covers(k, s) &&
      (!about(s).length || about(k).some(n => about(s).some(m => sameName(n, m)))));
    for (const s of texts.flatMap(sentences)) {
      if (hasDay(s) && !rx.question.test(text(s)) &&
          !/(?:ください|下さい|お願い(?:し|いた|致)|願います|もらえ|いただけ)/.test(s) && !carried(s)) found.push(s);
    }
    return found;
  }

  // The words of a condition, a recipient or other sentences about the same task, as candidates to pick from.
  const CONDITION = /^(.*?(?:[てで]から|次第|しだい|れば|たら|なら|[^\s午今前最直以背そ数日週月年間]後(?=に|は|、|$)|(?:場合)|うえで|上で))/;
  function conditions(value) {
    const found = sentences(value).flatMap(s => s.split(/[、，,]/)).map(part => {
      const phrase = part.trim().match(CONDITION)?.[1] || "";
      const at = phrase.search(/[はも](?=.)/);
      return at > 0 ? phrase.slice(at + 1).trim() : phrase;
    });
    return [...new Set(found.filter(phrase => phrase.length > 2))].slice(0, 2);
  }
  const TOLD = /([一-龠々ァ-ヶーA-Za-z0-9]{1,20}(?:さん|様)?)(?:へ(?!の)|に(?=(?:[^、，,。に]{0,14}を)?(?:お送|送|ご?連絡|ご?報告|ご?共有|ご?提出|お?渡|お?伝え|ご?通知|お?知らせ|ご?回答|お?返)))/g;
  function recipients(value) {
    const found = Array.from(value.matchAll(TOLD), m => m[1])
      .filter(name => !stated(name).length && !/(?:[後前中内]|まで)$/.test(name) && !/^[0-9]+$/.test(name));
    return [...new Set(found)].slice(0, 2);
  }
  function related(what, body) {
    const task = about(what)[0];
    return !task ? [] : sentences(body).filter(s => about(s).slice(0, 1).some(n => sameName(n, task)));
  }

  return { compare, repeats, order, stated, redated, covers, concerns, mentions, anchored, shifts,
    unchanged, unlisted, facts, conditions, recipients, related, sameThing };
})();
