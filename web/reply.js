// Static patterns, aliases and wording come from kimeru/reply_check.py.
// No DOM, writer, network, storage, or environment access.
const ReplyCheck = (() => {
  "use strict";
  const rules = __KIMERU_REPLY_RULES__;
  const rx = Object.fromEntries(Object.entries(rules.patterns).map(([k, v]) => [k, new RegExp(v, "u")]));
  const all = (key, text) => text.matchAll(new RegExp(rx[key], "gu"));
  const first = (key, text) => rx[key].exec(text)?.[0].trim() || "";
  function topic(text) {
    const hits = Array.from(all("topic", text), m => m[0]).reverse();
    return hits.find(h => !rules.generic.includes(h)) || hits[0] || "";
  }
  const condition = text => (rules.topics[topic(text)] || text) + ":" + first("party", text);
  const completion = (fact, claim) =>
    (rules.topics[topic(claim)] || fact.topic) + ":" + /^(決定|確定)$/u.test(claim.slice(0, 2));
  const envKey = env => env.normalize("NFKC").toLowerCase().replace(/ /g, "");

  function scope(text) {
    const claims = new Map();
    for (const [sentence] of all("sentence", text)) {
      const hit = rx.scope.exec(sentence.trim());
      if (hit) {
        const item = hit[2].normalize("NFKC").trim().toLowerCase();
        claims.set(item, { text: hit[1], excluded: Boolean(hit[3]) });
      }
    }
    return claims;
  }

  function dateKey(token) {
    const value = token.normalize("NFKC").replace(/\s+/g, "")
      .replace(/(\d{1,2})月(\d{1,2})日?/, "$1/$2")
      .replace("曜日", "曜").replace("本日", "今日").replace("週の", "週").replace(/中$/, "");
    if (Object.hasOwn(rules.days, value)) return rules.days[value];
    const time = rx.clock.exec(value);
    if (time && time[0] === value) {
      const [, period, hour, minute, half, colon] = time;
      const h = period ? Number(hour) % 12 + (period === "午後" ? 12 : 0) : Number(hour);
      return h + ":" + (minute || colon || (half ? "30" : "0")).padStart(2, "0");
    }
    return value.replace(/(^|\/)0(?=[0-9])/g, "$1");
  }

  function dateType(key) {
    if (key.includes(":")) return "clock";
    return rules.periods.includes(key) ? "period" : "date";
  }

  function facts(text, source = false) {
    const result = [];
    for (const match of all("sentence", text)) {
      const s = match[0].trim().replace(rx.negativeLead, "").trim();
      const request = rx.question.test(s);
      if (!s || (request && !source) || rx.negative.test(s)) continue;
      // A condition may name its own action and owner, such as an approver.
      const premise = first("condition", s);
      const main = premise ? s.replace(premise, " ") : s;
      const word = topic(main) || first("headline", premise) || topic(premise);
      const dates = new Map();
      for (const [raw] of all("date", s)) {
        const token = raw.trim();
        dates.set(dateKey(token), token);
      }
      let owner = rx.owner.exec(main)?.slice(1).find(Boolean) || "";
      owner = owner.replace(/(?:様|氏|部長|課長)$/u, "");
      if (Object.hasOwn(rules.topics, owner) || owner.endsWith("環境") ||
          rules.nonOwners.includes(owner) ||
          (owner === "QA" && rules.topics[word] === "復旧")) owner = "";
      const tentative = request || rx.forecastObject.test(main) ? "" :
        first("tentative", main) || first("approximate", main);
      const done = request ? [] : Array.from(all("done", main), m => m[0]);
      let firm = first("firm", main) || (dates.size ? first("nominal", main) : "");
      if (request || tentative || rx.reported.test(main)) firm = "";
      if (word || dates.size || done.length || owner || firm) {
        result.push({
          text: s, word, topic: rules.topics[word] || "", env: first("env", s),
          dates, owner, condition: premise, tentative, done, firm, request,
          document: first("object", s)
        });
      }
    }
    return result;
  }

  function alternatives(source, old, next) {
    let ack = rules.copy.receipt;
    if (old.tentative && !rx.firm.test(old.text) && Array.from(source).length <= 90 &&
        /^[^。、,，\r\n!?！？<>]+。?$/u.test(source)) {
      const statement = old.text.replace(/です$/, "");
      if (/(見込み|予定|想定|見通し)$/u.test(statement)) ack = statement + "とのこと、承知しました。";
    }
    let offer = rules.copy.offer;
    if (old.topic === "復旧" && next.topic === "公開") {
      offer = (old.env ? old.env + "の" : "") + "復旧を確認後、" + next.word + "可否をご連絡します。";
    }
    return [
      { text: ack, commitment: false, label: rules.copy.receiptLabel },
      { text: offer, commitment: true, label: rules.copy.offerLabel }
    ];
  }

  function check(source, reply) {
    const before = facts(source, true), after = facts(reply);
    const byTopic = new Map(), byDate = new Map(), completed = new Set();
    for (const fact of before) {
      for (const claim of fact.done) completed.add(completion(fact, claim));
      if (fact.topic) byTopic.set(fact.topic, fact);
      for (const date of fact.dates.keys()) byDate.set(date, fact);
    }
    const findings = [];
    let unknown = ![before, after].every(side => side.some(f => f.topic || f.done.length));
    let suggestions = [], truncated = false;

    function add(kind, a, b) {
      if (!findings.some(f => f.kind === kind && f.source === a && f.reply === b)) {
        if (findings.length >= rules.limit) {
          truncated = true;
          return;
        }
        const [title, detail] = rules.labels[kind];
        findings.push({ kind, title, detail, source: a, reply: b });
      }
    }

    for (const next of after) {
      if (truncated) break;
      // The same action is stronger evidence than a coincidental time.
      const old = byTopic.get(next.topic) ||
        byDate.get([...next.dates.keys()].find(d => byDate.has(d))) || before[before.length - 1] || {};
      const different = old.topic && next.topic && old.topic !== next.topic;
      const extra = different && rules.communication.includes(next.topic);
      const env = old.env && next.env && envKey(old.env) !== envKey(next.env);
      if (different && !extra && (next.firm || next.tentative)) {
        add("target", old.word, next.word);
      } else if (env) {
        add("target", old.env, next.env);
      } else if (old.document && next.document && old.document !== next.document) {
        add("target", old.document, next.document);
      }
      if (next.firm) {
        if (old.tentative && !extra) add("certainty", old.tentative, next.firm);
        if (extra || old.request || !old.word ||
            (!different && !old.firm && !old.tentative && !old.done.length && !old.condition && !old.dates.size)) {
          add("promise", "", next.firm);
        }
      }
      if ((next.firm || next.tentative) && !extra) {
        const changed = old.condition || (!different && next.condition && (old.firm || old.tentative));
        if (changed && condition(old.condition) !== condition(next.condition)) {
          add("condition", old.condition, next.condition);
        }
      }
      for (const claim of next.done) {
        if (!completed.has(completion(next, claim)) || env) add("completion", old.tentative || "", claim);
      }
      if (next.owner && next.owner !== old.owner) add("owner", old.owner || "", next.owner);
      else if (old.owner && !next.owner && next.firm && !different) add("owner", old.owner, "");
      const dates = old.dates || new Map();
      for (const [key, date] of next.dates) {
        if (!dates.has(key)) {
          const previous = [...dates].find(([k]) => dateType(k) === dateType(key));
          add("date", previous?.[1] || "", date);
          break;
        }
      }
      if (findings.length && !suggestions.length) suggestions = alternatives(source.trim(), old, next);
    }
    const previousScope = scope(source);
    if (previousScope.size) {
      for (const [item, claim] of scope(reply)) {
        const previous = previousScope.get(item);
        if (previous?.excluded && !claim.excluded) {
          add("target", previous.text, claim.text);
          unknown = false;
          if (!suggestions.length) suggestions = alternatives("", {}, {});
        }
      }
    }
    return { findings, suggestions, unknown: unknown || truncated, truncated };
  }

  return { check };
})();
