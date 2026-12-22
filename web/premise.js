// Generated with the patterns in kimeru/premise_check.py. Never interpolate user input as a pattern.
const PremiseCheck = (() => {
  "use strict";
  const { patterns, aliases, dateFields } = /*__PREMISE_RULES__*/{};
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
      });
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
      const words = watch ? [watch] : subject.match(all.topic) || subject.match(all.general);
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
    const empty = { matched: false, premise: "", evidence: "", impact: "" };
    if (tags.size > 1) return { ...empty, reason: "プロジェクトの指定が一致しません。" };
    const before = premises(assumption, watch);
    for (const update of parts(news, watch)) {
      if ([rx.unchanged, rx.question, rx.retracted].some(rule => rule.test(update.text))) continue;
      const changed = rx.change.test(update.text);
      if (!changed && !rx.schedule.test(update.text)) continue;
      const fields = changed ? [] : dates(update.text);
      for (const topic of update.topics) {
        const premise = candidate(before.get(topic), update.env, changed, fields);
        if (!premise) continue;
        const reason = "「" + topic + (changed ? "」に関する変更の記載があります。" : "」の日時が前提と異なります。");
        return { matched: true, premise, evidence: update.raw, reason,
          impact: impact(text(context), topic, update.text) };
      }
    }
    return { ...empty, reason: "同じ対象について、変更や日時の違いを示す記載は見つかりませんでした。" };
  }

  return { compare };
})();
