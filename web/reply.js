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
  function condition(text) {
    const limit = rx.threshold.exec(text), party = ":" + first("party", text);
    const rate = rx.percent.exec(text);
    if (rate && rx.thresholdEnding.test(text.slice(rate.index + rate[0].length))) return text.slice(0, rate.index) + "#%" + party;
    if (rx.pairComplete.test(text) && !rx.gateWord.test(text)) return text.replace(rx.pairTail, "") + party;
    if (limit && rx.thresholdEnding.test(text.slice(limit.index + limit[0].length))) {
      const subject = text.slice(0, limit.index);
      return (rules.topics[topic(subject)] || subject) + "#" + limit[2] + party;
    }
    if (/届い|届けば|到着/u.test(text)) return "到着" + party;
    const key = rx.budgetExceeded.test(text) ? "予算超過" : rx.recovered.test(text) ? "復旧" : rules.topics[topic(text)] ||
      text.replace("のときだけ", "の場合だけ").replace("のときのみ", "の場合のみ");
    return (rx.negativeGate.test(text) ? "!" : "") + key + party;
  }
  const completion = (fact, claim) => claim === "お願いしてあります" ? "依頼:false" :
    (rules.topics[topic(claim)] || fact.topic) + ":" + /^(決定|確定)$/u.test(claim.slice(0, 2));
  const objectKey = value => value.normalize("NFKC").toLowerCase().replace(/ /g, "").replace(/見積(?:も?り)?書?$/u, "見積");
  function environmentKey(value) {
    const key = objectKey(value).replace(/環境$/u, "");
    return Object.hasOwn(rules.environments, key) ? rules.environments[key] : key;
  }
  function documentName(value) {
    const name = value.replace(rx.datePrefix, "");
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

  function dateKey(token) {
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
  }

  function dateType(key) {
    if (key.includes(":")) return "clock";
    return rules.periods.includes(key) ? "period" : "date";
  }

  function workParts(sentence) {
    // Read right to left to carry the shared predicate in a parallel list
    // (「原稿は火曜、資料は金曜に提出」), keeping original sentence offsets.
    const clauses = [...all("clause", sentence)], parts = [];
    let end = sentence.length, inherited = "";
    for (let i = clauses.length - 1; i > 0; i--) {
      const left = clauses[i - 1][0].trim(), right = clauses[i][0].trim();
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
          (rx.additionalSubject.test(left) && topic(left) && ((rx.date.test(right) && !rx.date.test(left)) || rx.threshold.test(right)));
      }
      if (!independent && rx.joinedAction.test(left)) {
        if ((rx.date.test(left) || rx.contactMethod.test(left)) && topic(right) && !rx.condition.test(left)) {
          independent = rules.topics[topic(left)] !== rules.topics[topic(right)];
        } else if (rx.owner.test(left)) {
          const tail = sentence.slice(clauses[i].index, end);
          independent = rx.owner.test(tail) && topic(tail);
        }
      }
      if (!independent) {
        if (!rx.date.test(left) || !rx.date.test(right) || rx.condition.test(left)) continue;
        independent = (rx.conjunction.test(left) && topic(left)) || rx.nominal.test(left) ||
          (rx.headline.test(left) && topic(left) !== topic(right));
        const parallel = ["object", "edition", "env", "owner"].some(k => rx[k].test(left) && rx[k].test(right));
        const editions = rx.edition.test(left) && rx.edition.test(right) && rx.handIn.test(predicate);
        if (!(independent || parallel) || !(topic(predicate) || editions)) continue;
      }
      const start = clauses[i].index;
      parts.push([start, sentence.slice(start, end), inherited]);
      end = clauses[i - 1].index + clauses[i - 1][0].length;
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
      const firmEnding = rx.firm.test(sentence) && !rx.question.test(sentence);
      let editionDocument = "";
      for (const [offset, part, inherited] of workParts(sentence)) {
        const s = part.trim().replace(rx.negativeLead, "").trim();
        const request = rx.question.test(inherited || s);
        const phrase = s + inherited;
        const unavailable = rx.assurance.test(phrase) ? "" : first("unavailable", phrase);
        const withoutQualifier = phrase.replace(new RegExp(rx.unsettled, "gu"), "");
        const disclaimerOnly = withoutQualifier !== phrase && !rx.tentative.test(withoutQualifier);
        const unfinished = first("uncompleted", phrase);
        const denial = withoutQualifier.replace(new RegExp(rx.uncompleted, "gu"), "")
          .replace(new RegExp(rx.requirement, "gu"), "");
        const negative = rx.negative.test(denial.replaceAll("ても構いません", ""));
        const gate = rx.waitAction.test(s) ? first("pendingGate", s) : "";
        if (!s || (request && !source) || (disclaimerOnly && !(rx.echo.test(s) && topic(s)) &&
            (!source || !rx.date.test(s))) ||
            (negative && !unavailable && !gate) || rx.noContact.test(phrase)) continue;
        // Prerequisite dates and activity dates are disjoint, even for the
        // same token. Offsets refer to the unmodified text of this sentence.
        const premise = (gate || first("beforeApproval", s) || first("beforeWork", s) || first("condition", s))
          .replace(rx.beforePremise, "").trim();
        const start = s.indexOf(premise), end = start + premise.length;
        const main = premise ? s.slice(0, start) + " " + s.slice(end) : s;
        const predicate = inherited || main;
        const activity = predicate.replace(new RegExp(rx.object, "gu"), " ").replace(new RegExp(rx.organization, "gu"), " ")
          .split(rx.reportedRequest, 1)[0];
        let word = (unavailable && topic(activity.split(unavailable)[0])) || topic(activity);
        if (["検討", "調整"].includes(word) && rx.statusWork.test(activity))
          word = topic(activity.replace(new RegExp(rx.statusWork, "gu"), "")) || word;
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
        const dates = new Map(), requirements = new Map();
        const base = offset + part.trimEnd().length - s.length;
        for (const hit of all("date", s)) {
          const token = hit[0].trim(), key = dateKey(token);
          const target = start <= hit.index && hit.index < end ? requirements : dates;
          if (!target.has(key)) target.set(key, []);
          target.get(key).push([token, base + hit.index]);
        }
        let who = rx.destination.test(main) && !rx.firm.test(main) ? null :
          rx.roleNote.exec(main) || rx.assigned.exec(main) || rx.namedWorker.exec(main) || rx.owner.exec(main) || rx.sends.exec(main) ||
          rx.senderName.exec(main) || rx.teamContext.exec(main);
        if (request && who && rx.earlierWork.test(main.slice(who.index + who[0].length))) who = null;
        let owner = who?.slice(1).find(Boolean) || "";
        owner = owner.replace(/(?:様|氏|部長|課長)$/u, "");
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
            rules.nonOwners.includes(owner) || owner === document ||
            (owner === "QA" && rules.topics[word] === "復旧") ||
            (owner === "運用" && rx.channelOwner.test(main))) owner = "";
        let ownerAt = null;
        if (owner) {
          const position = who.index + who[0].indexOf(owner);
          ownerAt = base + position + (premise && position > start ? premise.length - 1 : 0);
        }
        const tentative = request || unavailable || rx.forecastObject.test(predicate) ? "" :
          first("tentative", predicate) || first("unsettled", predicate) || first("approximate", predicate) ||
          first("provisional", predicate) || (finding && predicate.includes("調査中") && "調査中") ||
          first("capability", predicate);
        const done = request || unfinished ? [] : Array.from(all("done", predicate))
          .filter(m => predicate[m.index - 1] !== "未").map(m => m[0]);
        let firm = established || first("firm", predicate) || handIn || scopeClaim || (dates.size ? first("nominal", predicate) : "");
        if (documents.length && main.includes("するのは") && main.endsWith("です") && word) firm ||= word;
        if (word && !firm && (rx.commitScope.test(predicate) || rx.destination.test(predicate))) firm = word;
        if (!firm && word) firm = (dates.size && first("scheduled", predicate)) || first("fixed", predicate);
        if (!firm && firmEnding && !inherited && base + s.length < sentence.length)
          firm = first("joinedAction", predicate);
        if (request || unavailable || tentative || unfinished || gate || rx.reported.test(predicate) || rx.delegated.test(predicate)) firm = "";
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
        if (!(word || dates.size || done.length || owner || firm || rx.duration.test(main) ||
            rx.quantity.test(main) || rx.exception.test(main))) continue;
        let pairs = actions.map(action => [action, document]);
        if (actions.length === 1 && documents.length > 1 && dates.size <= 1 &&
            matches.slice(1).every((m, i) => rx.join.test(
              s.slice(matches[i].index + matches[i][0].length, m.index).trim()))) {
          pairs = documents.map(name => [word, name]);
        }
        for (let [action, name] of pairs) {
          let category = rules.topics[action] || (handIn || action === "出します" ? "提出" : action && !scopeClaim ? "担当" : scopeClaim);
          if (rx.install.test(action)) category = "導入";
          if (rx.requestDelivery.test(action)) category = "送付";
          if (["調査", "確認", "検討"].includes(category) && rx.feasibility.test(main)) category = "可否確認";
          if (category === "依頼" && rx.assignmentRequest.test(main)) {
            const work = topic(main.replace(new RegExp(rx.assignmentRequest, "gu"), ""));
            if (work) { category = rules.topics[work]; action = work; }
          }
          result.push({
            text: s, sentence, word: action, topic: category,
            context: first("platform", main) || (rx.effort.test(main) ? first("component", main) : ""),
            established, separatedWeek,
            echo: first("echo", predicate), unit: first("quantity", s).replace(rx.countPrefix, ""),
            cancelled: dates.size ? first("cancelled", s) : "", event: first("eventName", main),
            sequence: first("sequence", s).replaceAll("の", ""),
            env: environments[0] || "", environments, shared,
            dates, requirements, owner, ownerAt, offset: base, condition: premise, tentative, done, firm, request, document: name, documents,
            other: rx.otherCase.test(s), edition, unavailable, speaker, intro, underway: unfinished || first("underway", main)
          });
        }
      }
    }
    return result;
  }

  function statements(text, source = false) {
    const items = facts(text, source);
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
    const document = [next.document, next.edition].filter(Boolean).join("の");
    const prefix = requirement ? "" : document || next.env;
    if (!requirement && rx.periodLength.test(next.text) && key.endsWith("日"))
      return (prefix ? prefix + "の" : "") + "日数";
    const suffix = dateType(key) === "date" ? "日" : "時刻";
    if (["送り", "送ります", "お届け", "お渡し"].includes(word)) word = "送付";
    if (["締めです", "締め切り", "締切", "出します"].includes(word)) word = "提出";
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
    const window = field === "dates" && rx.timeSpan.test(old.text || "") && rx.timeSpan.test(next.text);
    const span = [...next[field].keys()].filter(k => dateType(k) === "clock");
    if (window && span.length === 2 && grouped.get("clock")?.length === 2) {
      for (const [i, key] of span.entries()) {
        const [before, sourceAt] = grouped.get("clock")[i], [token, at] = next[field].get(key)[0];
        if (dateKey(before) !== key)
          add("date", before, token, {title: (i === 0 ? "開始" : "終了") + "時刻を確認してください", sourceAt, at, windowEdge: true});
      }
    } else span.length = 0;
    for (const [key, tokens] of next[field]) {
      if (span.includes(key)) continue;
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
      const choices = grouped.get(dateType(key)) || [];
      if (choices.length > 1) {
        add("ambiguous", "", token, {
          title: "どの" + title + "のことか確認してください",
          detail: rules.ambiguity + "　" + choices.slice(0, 4).map(v => v[0]).join(" ／ ")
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
    const durations = [...all("duration", text.replace(new RegExp(rx.clock, "gu"), " "))];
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
      const direction = ["を超え", "を超す", "以上"].includes(operator) ? "min" : "max";
      const delta = operator.startsWith("を") ? 1 : operator === "未満" ? -1 : 0;
      values.set("threshold:" + unit, ["threshold", token, direction + ":" + (Number(number.normalize("NFKC")) + delta)]);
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
      const kind = ["threshold", "requirement", "approver", "exception", "combination"].includes(field) ? "condition" : "target";
      add(kind, previous, token, rules.scopeChanges[field]);
      changed = true;
    }
    return changed;
  }

  function check(source, reply) {
    const before = [...new Map(statements(source, true).map(f => [f.topic + ":" + f.document + ":" + f.text, f])).values()];
    const after = statements(reply);
    let unknown = ![before, after].every(side => side.some(f => f.topic || f.done.length ||
      (f.dates.size && (f.env || f.document))));
    if (source.trim() === reply.trim()) return { findings: [], suggestions: [], unknown, truncated: false };
    const byTopic = indexFacts(before);
    const findings = [], suggestions = [], suggested = new Set();
    let truncated = false;

    function addFor(old, next) {
      return function add(kind, a, b, details = {}) {
        // Never mutate a shared title/detail from rules.scopeChanges.
        const extra = {...details};
        for (const [fact, token, field, line] of [[old, a, "sourceAt", "sourceSentence"], [next, b, "at", "sentence"]]) {
          if (!token || field in extra || fact.offset == null || (extra[line] ?? fact.sentence) !== fact.sentence) continue;
          if (kind === "owner") extra[field] = fact.ownerAt;
          else if (fact.text !== fact.sentence && fact.text.includes(token) &&
                   fact.text.indexOf(token) === fact.text.lastIndexOf(token))
            extra[field] = fact.offset + fact.text.indexOf(token);
        }
        if (findings.some(f => f.kind === kind && f.source === a && f.reply === b &&
            f.sentence === next.sentence && f.at === extra.at)) return;
        if (findings.length >= rules.limit) {
          truncated = true;
          return;
        }
        if (kind === "ambiguous") unknown = true;
        const [title, detail] = rules.labels[kind] || ["", ""];
        findings.push({ kind, title, detail, source: a, reply: b, sentence: next.sentence,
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
      const options = candidates(byTopic, next);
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
          if (next.text === next.sentence) offer(old, next);
          continue;
        }
      }
      if (unclear || (old.documents?.length > 1 && old.dates.size > 1 && next.dates.size)) {
        const word = next.word || "作業";
        const subject = next.dates.size ? dateTitle(next, next.dates.keys().next().value) : word;
        const snippets = options.slice(0, 3).map(f => {
          const chars = Array.from(f.text);
          return chars.slice(0, 80).join("") + (chars.length > 80 ? "…" : "");
        });
        add("ambiguous", "", next.word || Array.from(next.text).slice(0, 32).join(""), {
          title: "どの" + subject + "のことか確認してください",
          detail: rules.ambiguity + "　" + snippets.join(" ／ ") + (options.length > 3 ? " ほか" : "")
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
            title: "対象の環境が増えています",
            detail: "追加の環境にも作業してよいか、適用範囲を確認してください。"
          });
        } else {
          add("target", old.env, env, old.request ? rules.scopeChanges.environment : {});
        }
      } else if (document) {
        add("target", old.document, next.document, next.documents.length > 1 ? rules.scopeChanges.document : {});
      } else if (edition) {
        add("target", old.edition, next.edition);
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
      const restated = !different && (next.echo || rx.statusEnd.test(next.text));
      if ((scheduled || restated || (next.context && !different)) && next.tentative && confirmed &&
          !old.tentative && !rx.capability.test(next.tentative))
        add("certainty", confirmed, next.tentative, rules.scopeChanges[scheduled ? "reopened" : "reconsidered"]);
      const assignedElsewhere = old.request && !old.owner && next.owner && !rx.self.test(next.owner);
      if (next.firm) {
        if (old.tentative && !extra) {
          const unsettled = old.tentative === "未定" || rx.unsettled.test(old.tentative);
          const label = rx.capability.test(old.tentative) ? rules.scopeChanges.capability :
            unsettled ? {title: rules.unsettledTitle} : {};
          add("certainty", old.tentative, next.firm, label);
        }
        const hasBasis = old.firm || old.tentative || old.done?.length || old.condition || old.dates?.size || old.owner;
        if (!assignedElsewhere && (extra || old.request || (!old.word && !scheduled) || (!different && !hasBasis))) {
          const confirmation = rules.scopeChanges[env ? "differentEnvironment" : "requested"];
          add("promise", "", next.firm, old.request && (!different || reversedSteps) ? {requested: true, ...confirmation} : {});
        }
      }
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
        if (changed && (condition(old.condition) !== condition(next.condition) || reversed ||
            [...old.requirements.keys()].some(k => !types.has(dateType(k))))) {
          const order = [old.condition, next.condition].some(s => rx.beforeWork.test(s)) ? "workOrder" : "order";
          add("condition", old.condition, next.condition || first("regardlessOf", next.text), {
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
          add("completion", different || env || document || edition ? "" : old.underway || old.tentative || "", claim);
        }
      }
      const originalOwner = old.owner || (next.owner ? old.speaker || "" : "");
      const accepting = old.request && !originalOwner && rx.self.test(next.owner);
      if (originalOwner === "私" && next.owner === "私" && !old.request && !different) {
        add("owner", "私", "私", {title: "「私」が指す担当者を確認してください",
          detail: "受信文の書き手から返信する人に担当を移してよいか、名前で確認してください。"});
      }
      if (!accepting && next.owner !== originalOwner && (next.owner || (next.firm && !different && next.speaker !== originalOwner))) {
        const task = next.topic === "担当" ? "" : next.topic;
        const label = task ? {title: task + "の担当者を確認してください"} : {};
        if (assignedElsewhere)
          label.detail = "あなたへの依頼をこの人に任せる場合は、依頼者と担当者の両方に確認してください。";
        if (originalOwner && !old.owner) Object.assign(label, {sourceSentence: old.intro, sourceAt: old.intro.indexOf(originalOwner)});
        add("owner", originalOwner, next.owner, label);
      }
      // Recovery time is not a deadline for a new follow-up.
      compareDates(extra || old.unavailable ? {} : old, next, "dates", editable, add);
      if (findings.length > initial && !assignedElsewhere && !env && !expanded && !reversedSteps &&
          next.sentence === next.text &&
          !findings.slice(initial).some(f => f.kind === "ambiguous")) offer(old, next);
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
    return { findings, suggestions, unknown: unknown || truncated, truncated };
  }

  return { check };
})();
