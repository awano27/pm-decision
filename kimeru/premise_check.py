"""Compare explicit conditions with a pasted update. No clock, state, model or I/O."""
import json
import re
import unicodedata


# The browser uses these exact patterns. Keep them in the common subset of
# Python re and JavaScript RegExp. Normalization is for matching, never quoting.
_ALIASES = {"リリース": "公開", "納入": "納品", "復帰": "復旧", "回答": "返答", "試験": "テスト"}
_TOPICS = "復旧|公開|納品|検収|承認|移行|再開|出荷|提供|納期|返答|入荷|テスト|" + "|".join(_ALIASES)
_DATE = r"[0-9]{1,2}月[0-9]{1,2}日"
# "30日の21時" is a day. "3日間", "2日前" and "5日以内" are lengths of time.
_BARE_DAY = r"[0-9]{1,2}日(?!間|目|以内|以上|未満|前|後|分|ほど|程度|くらい|ぐらい|かか|遅|早|延|ず[れらつ]|繰|数)"
_DAY = rf"[月火水木金土日]曜|明後日|明日|今日|{_DATE}|{_BARE_DAY}"
_PERIOD = r"午前|午後|夕方|正午|早朝|朝|夜"
_SLOT = rf"(?:{_DAY})(?:の)?(?:{_PERIOD}|[0-9]{{1,2}}時)?"
_ACTION = (r"延期|変更|遅延|遅れ|中止|前倒し|繰り?下げ|見送り|先送り|後ろ?倒し|順延|"
           r"取り?消(?:し|す)?|撤回|取り?下げ|失効|却下")
# Any other named event or task. A name is a run of kanji, katakana or Latin
# letters with the kana inside it ("打ち合わせ"). Its particle tells what it does.
_RUN = r"[一-龠々ァ-ヶーa-z0-9_-]"
_STEM = "[いきぎしちみびりえけげせめれべ]"
_NAME = rf"(?:{_RUN}{{1,40}}|すり合)(?:{_STEM}{_RUN}{{1,40}}){{0,3}}(?:わせ|{_STEM})?"
_LINK = r"(?:と|へ|から|より)?の"
_WHEN = (rf"(?:(?:再来|来|今|先|翌)週|(?:再来|来|今)月|月末|月初|週末|週明け|翌(?:営業日|日|朝|[月火水木金土日]曜)|昨日|年内|[0-9]{{4}}年|{_DAY}|{_PERIOD}|"
         r"[0-9]{1,2}時(?:[0-9]{1,2}分)?)")
_WHENS = rf"{_WHEN}(?:の?{_WHEN})*"
_MOVED = (rf"{_ACTION}|変わり|変わ(?:る|った|って)|早ま|早め|遅ら|遅くな|繰り?上げ|"
          r"延び|延ば|延長|キャンセル|取り?(?:やめ|止め)|ずら|ずれ|リスケ|振り?替え|移(?:る|り|す|し|った)|難しくな|間に合わ|未定")
_PATTERNS = {
    "tag": r"\[(?:pj|project|プロジェクト)\s*:\s*([^\s\[\]:]{1,40})\]",
    # Keep "復旧、木曜に延期" together, but not "QAは復旧、開発環境は延期".
    "split": rf"[。\n！!；;]+|(?<=[？?])|[、，,](?=[^、，,。\n！!；;]{{0,48}}(?:{_TOPICS}|環境|qa|開発|本番|検証))",
    "topic": _TOPICS,
    "general": r"完了|開始|終了",
    "environment": r"([a-z0-9]{1,24}|本番|開発|試験|検証|テスト|運用|ステージング|商用)(?:用)?環境"
                   r"|(qa|本番|開発|検証)(?=の|は|が|だけ|のみ|側|復旧)",
    "unchanged": rf"(?:{_ACTION}|影響)(?:する|される|の)?(?:予定|見込(?:み)?|必要|可能性|こと)?(?:は|が|も|では|に)?"
                 r"(?:発生し?|生じ|出|され|さ|し|なり|なら)?(?:てい)?(?:なし|無し|ない|ません|ありません|ございません|不要|せず)"
                 r"|予定通り|予定どおり|変わ(?:らず|らない|りません|ってい(?:ない|ません))|変えません"
                 r"|no(?:change|delay)|not(?:postponed|delayed)",
    # "遅れるという話は誤報です" retracts the claim; "誤報ではありません" does not.
    "retracted": r"(?:誤報|誤り|間違い|デマ|事実無根)(?:です|でした|だった|と判明しました|とのことです)?$"
                 r"|事実(?:では|じゃ)(?:ない|ありません|ございません)",
    "question": rf"\?|(?:です|ます|でした|ました|でしょう|ません)か(?:ね)?$|"
                rf"(?:{_ACTION}|変わる|変わった)(?:する|した|される|された|た)?(?:場合|なら|かどうか)",
    "change": rf"{_ACTION}|変わ(?:りま|った|る|って)|難し(?:くな(?:り|っ|る)|い)|困難(?:にな|とな|です|だ|$)|"
              rf"{_SLOT}から{_SLOT}にな(?:りま|った|る)|"
              rf"(?:{_TOPICS})しない(?:見込|予定|可能性)|できそう(?:も|に)?(?:ない|ありません)|"
              r"遅くな|ずれ(?:込|ま|そう|る)|見送|間に合わ|できな|できません|未定|見込みなし|"
              r"postponed|cancelled|delayed|rescheduled|blocked",
    "schedule": rf"予定|見込|決定|見通し|確定|(?:に|と)な(?:り|る)|(?:{_TOPICS})し(?:ます|ました)"
                rf"|(?:{_DAY}|{_PERIOD}|時|分)(?:頃|ごろ)?です",
    "calendar": r"(?:([0-9]{4})[年/-])?0?([0-9]{1,2})[月/-]0?([0-9]{1,2})日?",
    "clock": r"0?([0-9]{1,2})(?::([0-9]{2})|時(?:([0-9]{1,2})分)?)",
    "year": r"[0-9]{4}年",
    "date": _DATE,
    "day": rf"(?<![0-9月]){_BARE_DAY}",
    "week": r"(?:再来|来|今)週",
    "weekday": r"[月火水木金土日]曜",
    "relative": r"明後日|明日|今日",
    "period": _PERIOD,
    "time": r"[0-9]{1,2}時(?:[0-9]{1,2}分)?",
    "test": rf"({_DAY})(?:に|の|は|も)?(終日|一日中|1日中)(?:の)?((?:結合|総合|回帰|負荷|受入|単体)?(?:テスト|試験|検証))",
    "timing": rf"({_DAY})(?:の)?({_PERIOD}|[0-9]{{1,2}}時(?:[0-9]{{1,2}}分)?)",
    "dependent": r"納品|納入|出荷|公開|リリース|移行",
    "sentence": r"[。\n！!；;]+|(?<=[？?])",
    # A comma after a topic ("デモは、水曜に") does not end the clause.
    "clause": r"(?<![はをも])(?<![^たすだ]が)[、，,]",
    "when": rf"{_WHENS}(?:までに|から|まで|より|以降|頃|ごろ|中|に|の)*",
    # In "火曜14時から水曜10時に" and "火曜ではなく水曜" the first date no longer holds.
    "former": rf"{_WHENS}(?:から|より|→)(?={_WHENS}(?:に(?!かけ)|へ|変更))|{_WHENS}(?:の予定)?(?:では?なく|じゃなく|だった)",
    "until": rf"[0-9]{{1,2}}時(?:[0-9]{{1,2}}分)?まで",
    # In "役員が不在のため金曜に変更" the reason is not what moved.
    "named": rf"({_NAME}(?:{_LINK}{_NAME}){{0,4}})(?=(は|が(?![^、]{{0,14}}?(?:ため|ので))|を|も|だけ|のみ|について|に関し|の件|です|でした|"
             rf"[、，,:】」|]|{_MOVED}|$))",
    "link": _LINK,
    # "再度変更", "急遽延期" and "急遽、" say how or how far something moved, not what: such a word right
    # before the change, or set off by a comma or the end of its clause, names nothing. As a topic
    # ("今回は") it is a name.
    "manner": rf"^(?:再度|再々|再三|再|急遽|至急|突然|一旦|一時|当面|一部|全面|大幅|若干|結局|今回|今般)(?:{_MOVED}|[、，,]|$)",
    # "デモの開始時刻" and "デモの延期の連絡" are about the demo.
    "plan": rf"(?:の?(?:件|日程|日時|日取り|日にち|日付|時刻|時間|時期|開始|スタート|開催|実施|予定|期日|期限|締め?切り?|スケジュール|当日|日)|"
            rf"の?(?:{_MOVED})(?:後|の?(?:連絡|お知らせ|知らせ|通知|相談|案内|依頼|要望|決定))?)+$"
            r"|^[0-9]+[一-龠]{0,2}$",
    # What a person calls the changed thing keeps "の開始", which the matching above ignores.
    "caption": rf"(?:の?(?:件|日程|日時|日取り|日にち|日付|時刻|時間|時期|予定|期日|期限|スケジュール)|"
               rf"の?(?:{_MOVED})(?:後|の?(?:連絡|お知らせ|知らせ|通知|相談|案内|依頼|要望|決定))?)+$",
    "slot": _WHENS,
    # Whatever comes before these words is a condition of the decision, not the decision.
    "condition": r"れば|たら|なら|場合|次第|うえで|上で|てから|(?:し|た|の)後|ため|ので",
    # "新しい日時は未定です" follows the notice. "懇親会の日程は未定です" is about something else.
    "undecided": r"^(?:なお、?)?(?:(?:新しい|新たな|変更後の|延期後の|次の|次回の|具体的な)?(?:日時|日程|時期|日付|日にち|日取り)|延期先|変更後|次回)"
                 r"(?:は|も|については)?[^。]{0,8}(?:未定|未確定|調整中|決まってい(?:ない|ません))",
    "cancelled": r"中止|見送り|取り?やめ|取り?止め|キャンセル|取り?消|撤回",
    # Used by the browser to explain why another promise may be affected.
    "anchored": r"翌々?(?:朝|日|週|営業日)|前(?:々日|日|夜|週|営業日)|当日|直前|直後|"
                r"[0-9]+(?:日|時間|週間|営業日)[前後]|(?:開始|終了|完了|実施|開催|作業)(?:の?(?:前|後)|まで)",
    "nextmonth": r"(?:翌|来|再来)月(?!曜)",
    "moved": _MOVED,
    "still": rf"(?:{_MOVED})(?:(?!ざる).){{0,8}}?(?:ない|(?<!しれ)ません|なし|無し|せず|不要|[しさせ]なくて(?!は))|のまま"
             rf"|(?:{_MOVED}).{{0,8}}?(?:場合|なら(?!な)|たら|かどうか|できるか)",
    # A notice whose new date is already the recorded one is not news.
    "arrival": rf"{_WHENS}(?:から|まで)?(?:に|へ)(?:{_MOVED})",
    "settled": rf"{_WHENS}(?:から|まで)?(?:に|へ)(?:{_MOVED})|(?:{_MOVED}).*{_WHEN}",
    "daymark": r"[(]([月火水木金土日])曜?[)]",
    "half": r"(午前|午後|夕方)([0-9]{1,2})時",
    "asked": r"(?:たい|できれば|もし|可能)",
    "verb": rf"({_RUN}+)(?!{_RUN}|さん|様|で|と|へ|に|の|から|は|が|を|も)",
    "filler": r"(?:行|実施|開催|開始|始|予定|見込|決|決定|確定|願|進|調整|お願|変|以内|時|分|[0-9]+分?)+",
}
_APPLIED = "この変更は決定に反映済みです。"
_RX = {name: re.compile(pattern, re.I) for name, pattern in _PATTERNS.items()}
_DATE_FIELDS = ("year", "date", "day", "week", "weekday", "relative", "period", "time")


def browser_source(js):
    """Inline only the data needed for the standalone HTML, at build time."""
    marker = "/*__PREMISE_RULES__*/{}"
    if js.count(marker) != 1:
        raise ValueError("Expected one premise rule placeholder")
    rules = {"patterns": _PATTERNS, "aliases": _ALIASES, "dateFields": _DATE_FIELDS, "applied": _APPLIED}
    return js.replace(marker, json.dumps(rules, ensure_ascii=False))


def _normal(value):
    return unicodedata.normalize("NFKC", value).strip().lower()


def _text(value):
    text = "".join(_RX["tag"].sub("", _normal(value)).split())
    text = text.replace("曜日", "曜").replace("本日", "今日")
    text = _RX["calendar"].sub(lambda m: (m[1] + "年" if m[1] else "") + m[2] + "月" + m[3] + "日", text)

    def clock(match):
        minute = int(match[2] or match[3] or 0)
        return match[1] + "時" + (f"{minute}分" if minute else "")

    text = _RX["clock"].sub(clock, text.replace("時半", "時30分"))
    # Business mail writes one day as "4/8(水)" and one hour as "午後2時" or "14時".
    text = _RX["daymark"].sub(lambda m: m[1] + "曜", text)
    return _RX["half"].sub(lambda m: f"{int(m[2]) + (12 if m[1] != '午前' and int(m[2]) < 12 else 0)}時", text)


def _environments(text):
    return {m[1] or m[2] for m in _RX["environment"].finditer(text)}


def _parts(value, watch):
    # A heading can carry the environment for the next line. Do not guess
    # which environment a change affects if more than one is still possible.
    context = _environments(_text(value))
    for raw in _RX["split"].split(value):
        text = _text(raw)
        if watch and watch not in text:
            continue
        # "テスト環境" names an environment. "復旧完了" and "移行完了"
        # share a status word, not the same operation.
        subject = _RX["environment"].sub("", text)
        words = [watch] if watch else _RX["topic"].findall(subject)
        if not words and not _names(_RX["when"].sub("|", text)):
            words = _RX["general"].findall(subject)
        if not words:
            continue
        topics = list(dict.fromkeys(_ALIASES.get(word, word) for word in words))
        environments = _environments(text) or context
        if len(environments) <= 1:
            yield raw.strip(), text, topics, next(iter(environments), "")


def _dates(text):
    return {k: set(values) for k in _DATE_FIELDS if (values := _RX[k].findall(text))}


def _premises(value, watch):
    """Index once per topic and environment instead of comparing every pair of lines.

    Keep a real quote per date field. A listed alternative is not a new date.
    """
    by_topic = {}
    for quote, text, topics, env in _parts(value, watch):
        dates = _dates(text)
        for topic in topics:
            group = by_topic.setdefault(topic, {}).setdefault(env, {"first": quote})
            for field, values in dates.items():
                group.setdefault(field, (quote, set()))[1].update(values)
    return by_topic


def _candidate(groups, env, changed, dates):
    if not groups or (not env and len(groups) != 1):
        return ""
    group = (groups.get(env) or groups.get("")) if env else next(iter(groups.values()))
    if not group:
        return ""
    if changed:
        return group["first"]
    for key, values in dates.items():
        if key in group and group[key][1].isdisjoint(values):
            return group[key][0]
    return ""


def _names(bare):
    """Name each event or task in a clause whose dates are already replaced by "|"."""
    found = []
    for m in _RX["named"].finditer(bare):
        label = _RX["caption"].sub("", m[1])
        words = [w for w in _RX["link"].split(_RX["plan"].sub("", m[1])) if w and not _RX["plan"].fullmatch(w)]
        if words and not (len(words) == 1 and _RX["manner"].search(m[1] + (m[2] or ""))):
            found.append(dict(head=words[-1], about=words[:-1], object=m[2] == "を", at=m.start(),
                              label=label or words[-1]))
    return found


def _statements(value, seed=""):
    """Split a text into dated or changed clauses. A clause without a name continues the one before it."""
    carried = _names(_RX["when"].sub("|", _text(seed)) + "は") if seed else []
    for raw in _RX["sentence"].split(value):
        text = _text(raw)
        if _RX["retracted"].search(text):
            continue
        asked = bool(_RX["question"].search(text))
        for clause in _RX["clause"].split(text):
            bare = _RX["when"].sub("|", clause)
            names = _names(bare)
            if names:
                carried = names
            if not carried or not text:
                continue
            verbs = [v for v in _RX["verb"].findall(bare[names[-1]["at"] + len(names[-1]["head"]):] if names else bare)
                     if not _RX["filler"].fullmatch(v) and not _RX["moved"].search(v)]
            yield dict(quote=raw.strip(), same=text, asked=asked, clause=clause, bare=bare, names=names or carried,
                       verb=verbs[-1] if verbs else "")


def _alike(a, b):
    """The longer compound names the same thing. "顧客デモ" is a "デモ"; "社内デモ" is not "顧客デモ"."""
    return bool(a and b) and (a == b or (min(len(a), len(b)) > 1 and (a.endswith(b) or b.endswith(a))))


def _any_alike(left, right):
    return any(_alike(a, b) for a in left for b in right)


def _same_task(new, was, verb, old_verb):
    if _alike(new["head"], was["head"]):
        return not (verb and old_verb and verb[0] != old_verb[0]) and (
            not new["about"] or not was["about"] or _any_alike(new["about"], was["about"]))
    # "見積書の提出は水曜" and "見積書を火曜に提出" are the same task.
    return (not verb and _alike(new["head"], old_verb) and _any_alike(new["about"], [was["head"]])) or (
        not old_verb and _alike(verb, was["head"]) and _any_alike([new["head"]], was["about"]))


def _clause_dates(text, change):
    # "金曜15時に変更" states the new date itself, whatever other days the reason mentions.
    if change and (arrival := _RX["arrival"].search(text)):
        return _dates(arrival[0])
    dates = _dates(_RX["former"].sub("", text))
    if change:
        return dates
    # Relative days depend on when each text was written. An end time is not a new start.
    ends = {t[:-2] for t in _RX["until"].findall(text)}
    dates["time"] = dates.get("time", set()) - ends
    dates["until"] = ends
    return {k: v for k, v in dates.items() if v and k not in ("year", "week", "relative")}


def _named_change(context, news, seed):
    """Find an update to the same named event, whatever that event is called.

    A notice whose new date the decision already has comes back as applied, unless something else changed.
    """
    known = {}
    applied = None
    for was in _statements(context):
        for name in was["names"]:
            objects = [n["head"] for n in was["names"] if n["object"]]
            key = (name["head"], tuple(name["about"]), was["verb"], tuple(objects))
            entry = known.setdefault(key, dict(name=name, verb=was["verb"], objects=objects,
                                               quote=was["quote"], same=was["same"], clause=was["clause"],
                                               dates={}, fixed={}))
            for kind, change in (("dates", True), ("fixed", False)):
                for field, values in _clause_dates(was["clause"], change).items():
                    if not entry["dates"]:
                        entry.update(quote=was["quote"], same=was["same"], clause=was["clause"])
                    entry[kind].setdefault(field, set()).update(values)
    for new in _statements(news, seed):
        if any(_RX[name].search(new["clause"]) for name in ("unchanged", "still", "question")):
            continue
        if new["asked"] and _RX["asked"].search(new["clause"]):
            continue
        moved = _RX["moved"].search(new["bare"])
        names = new["names"]
        if moved:
            names = [n for n in names if n["at"] <= moved.start()][-1:] or names
        dates = _clause_dates(new["clause"], bool(moved))
        if not moved and not dates:
            continue
        verb = "" if moved else new["verb"]
        objects = [n["head"] for n in new["names"] if n["object"]]
        for name in names:
            if _RX["topic"].search(_RX["environment"].sub("", name["head"] + verb)):
                continue
            for was in known.values():
                if new["same"] == was["same"] or not _same_task(name, was["name"], verb, was["verb"]):
                    continue
                if not name["object"] and objects and was["objects"] and not _any_alike(objects, was["objects"]):
                    continue
                before = was["dates" if moved else "fixed"]
                label = was["name"]["label"] if was["name"]["label"].endswith(name["label"]) else name["label"]
                found = dict(label=label, head=name["head"], old=was["name"]["head"], premise=was["quote"],
                             evidence=new["quote"], was=was["clause"], now=new["clause"], moved=bool(moved))
                differs = [k for k in dates if k in before and before[k].isdisjoint(dates[k])]
                if differs or (moved and not (_RX["settled"].search(new["clause"]) and all(k in before for k in dates))):
                    return dict(found, applied=False)
                if moved and dates:
                    applied = applied or dict(found, applied=True)
    return applied


def _change_notice(news):
    """Whether the update reports some change, even if it cannot be tied to this decision."""
    for raw in _RX["sentence"].split(news):
        text = _text(raw)
        if _RX["retracted"].search(text):
            continue
        for clause in _RX["clause"].split(text):
            if _RX["moved"].search(clause) and not any(_RX[k].search(clause) for k in ("unchanged", "still", "question")):
                return True
    return False


def _slots(text):
    """Each stated date with its time, such as "30日21時"."""
    return [m[0].replace("の", "") for m in _RX["slot"].finditer(text)]


def _new_slots(text):
    arrival = _RX["arrival"].search(text)
    return _slots(arrival[0] if arrival else _RX["former"].sub("", text))


def _written(label, quote):
    """The label as the person wrote it. Matching works on lower-case text without spaces."""
    text = unicodedata.normalize("NFKC", quote)
    at = text.lower().find(label)
    return text[at:at + len(label)] if at >= 0 and len(text.lower()) == len(text) else label


def _is_main(content, premise, word):
    """Whether the changed thing is what was decided, not a condition for it."""
    if premise not in content:
        return False
    sentence = _text(_RX["sentence"].split(content[content.index(premise):])[0])
    at = sentence.find(word)
    return not _RX["condition"].search(sentence[at + len(word):] if at >= 0 else sentence)


def _change(content, news, label, words, premise, evidence, was, now):
    """What moved, from when to when. Leave out whatever the two texts do not say."""
    cancelled = bool(_RX["cancelled"].search(now))
    after = [] if cancelled else _new_slots(now)
    before = [s for s in _slots(was) if s not in after]
    if not before and (former := _RX["former"].search(now)):
        before = _slots(former[0])[:1]
    after = next((s for s in after if s not in before), "")
    kinds = set(_dates(after))
    old = next((s for s in before if kinds & set(_dates(s))), before[0] if before else "")
    state = "cancelled" if cancelled else "moved" if after else ""
    if not state and ("未定" in _text(evidence) or any(
            _RX["undecided"].search(_text(s)) for s in _RX["sentence"].split(news))):
        state = "undecided"
    word = next((w for w in words if w in _text(premise)), words[0])
    return dict(subject=_written(_written(label, premise), evidence), before=old, after=after, state=state,
                main=_is_main(content, premise, word))


def _topic_label(topic, words, *texts):
    for text in texts:
        for name in _names(_RX["when"].sub("|", text)):
            if any(w in name["label"] for w in words):
                return name["label"]
    return topic


def _impact(context, topic, update):
    test = _RX["test"].search(context)
    if not test and topic == "承認" and (task := _RX["dependent"].search(context)):
        return f"承認の状況が{task[0]}の条件に影響するか確認してください。"
    if not test or topic not in ("復旧", "納品", "承認", "入荷", "テスト"):
        return "この変更が、記録した決定の条件に影響するか確認してください。"
    timing = _RX["timing"].search(update)
    task = f"{test[1]}の{test[2]}{test[3]}"
    if timing and timing[1] == test[1] and topic != "テスト":
        result = f"{topic}が{timing[1]}{timing[2]}になると、{task}に必要な時間が足りない可能性があります。"
    else:
        result = f"{task}に必要な時間を確保できるか確認してください。"
    if "公開" in context or "リリース" in context:
        result += "公開の可否は別途判断してください。"
    return result


def compare(decision, news):
    """Find one review candidate, never a new decision. Explicit assumptions take priority."""
    content = decision.get("content") or ""
    assumption = decision.get("assumption") or content
    watch = _text(decision.get("watch") or "")
    context = (decision.get("assumption") or "") + "\n" + content
    tags = set(_RX["tag"].findall(_normal(context + "\n" + news)))
    if decision.get("project"):
        tags.add(_normal(decision["project"]))
    empty = dict(matched=False, applied=False, premise="", evidence="", impact="", change=None)
    if len(tags) > 1:
        return dict(empty, reason="プロジェクトの指定が一致しません。")
    before = _premises(assumption, watch)
    applied = None
    for quote, new, subjects, env in _parts(news, watch):
        if any(_RX[name].search(new) for name in ("unchanged", "question", "retracted")):
            continue
        changed = _RX["change"].search(new)
        if not changed and not _RX["schedule"].search(new):
            continue
        dates = {} if changed else _dates(new)
        for topic in subjects:
            premise = _candidate(before.get(topic), env, changed, dates)
            if not premise:
                continue
            old = _text(premise)
            words = [topic, *(w for w, same in _ALIASES.items() if same == topic)]
            change = _change(content, news, _topic_label(topic, words, new, old), words, premise, quote, old, new)
            # One recorded date that equals the announced one leaves nothing to review.
            if changed and (arrival := _RX["arrival"].search(new)) and len(_slots(old)) == 1:
                said, had = _dates(arrival[0]), _dates(old)
                if said and all(values <= had.get(k, set()) for k, values in said.items()):
                    applied = applied or dict(empty, applied=True, premise=premise, evidence=quote, reason=_APPLIED)
                    continue
            reason = f"「{change['subject']}」" + ("に関する変更の記載があります。" if changed else "の日時が前提と異なります。")
            return dict(matched=True, applied=False, premise=premise, evidence=quote, reason=reason,
                        impact=_impact(_text(context), topic, new), change=change)
    found = None if watch else _named_change(context, news, "".join(tags)[:40])
    if found and not found["applied"]:
        change = _change(content, news, found["label"], [found["old"], found["head"]], found["premise"],
                         found["evidence"], found["was"], found["now"])
        return dict(matched=True, applied=False, premise=found["premise"], evidence=found["evidence"],
                    impact=_impact(_text(context), found["head"], _text(found["evidence"])), change=change,
                    reason=f"「{change['subject']}」" + ("に関する変更の記載があります。" if found["moved"] else "の日時が前提と異なります。"))
    if found:
        applied = applied or dict(empty, applied=True, premise=found["premise"], evidence=found["evidence"], reason=_APPLIED)
    if applied:
        return applied
    if _change_notice(news):
        return dict(empty, reason="新しい情報に変更の記載がありますが、この決定の対象かどうかを特定できませんでした。")
    return dict(empty, reason="同じ対象について、変更や日時の違いを示す記載は見つかりませんでした。")
