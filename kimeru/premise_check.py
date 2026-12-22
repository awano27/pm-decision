"""Compare explicit conditions with a pasted update. No clock, state, model or I/O."""
import json
import re
import unicodedata


# The browser uses these exact patterns. Keep them in the common subset of
# Python re and JavaScript RegExp. Normalization is for matching, never quoting.
_ALIASES = {"リリース": "公開", "納入": "納品", "復帰": "復旧", "回答": "返答", "試験": "テスト"}
_TOPICS = "復旧|公開|納品|検収|承認|移行|再開|出荷|提供|納期|返答|入荷|テスト|" + "|".join(_ALIASES)
_DATE = r"[0-9]{1,2}月[0-9]{1,2}日"
_DAY = r"[月火水木金土日]曜|明後日|明日|今日|" + _DATE
_PERIOD = r"午前|午後|夕方|正午|早朝|朝|夜"
_SLOT = rf"(?:{_DAY})(?:の)?(?:{_PERIOD}|[0-9]{{1,2}}時)?"
_ACTION = (r"延期|変更|遅延|遅れ|中止|前倒し|繰り?下げ|見送り|先送り|後ろ?倒し|順延|"
           r"取り?消(?:し|す)?|撤回|取り?下げ|失効|却下")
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
    "week": r"(?:再来|来|今)週",
    "weekday": r"[月火水木金土日]曜",
    "relative": r"明後日|明日|今日",
    "period": _PERIOD,
    "time": r"[0-9]{1,2}時(?:[0-9]{1,2}分)?",
    "test": rf"({_DAY})(?:に|の|は|も)?(終日|一日中|1日中)(?:の)?((?:結合|総合|回帰|負荷|受入|単体)?(?:テスト|試験|検証))",
    "timing": rf"({_DAY})(?:の)?({_PERIOD}|[0-9]{{1,2}}時(?:[0-9]{{1,2}}分)?)",
    "dependent": r"納品|納入|出荷|公開|リリース|移行",
}
_RX = {name: re.compile(pattern, re.I) for name, pattern in _PATTERNS.items()}
_DATE_FIELDS = ("year", "date", "week", "weekday", "relative", "period", "time")


def browser_source(js):
    """Inline only the data needed for the standalone HTML, at build time."""
    marker = "/*__PREMISE_RULES__*/{}"
    if js.count(marker) != 1:
        raise ValueError("Expected one premise rule placeholder")
    rules = {"patterns": _PATTERNS, "aliases": _ALIASES, "dateFields": _DATE_FIELDS}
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

    return _RX["clock"].sub(clock, text)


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
        words = [watch] if watch else (_RX["topic"].findall(subject) or _RX["general"].findall(subject))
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
    empty = dict(matched=False, premise="", evidence="", impact="")
    if len(tags) > 1:
        return dict(empty, reason="プロジェクトの指定が一致しません。")
    before = _premises(assumption, watch)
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
            reason = (f"「{topic}」に関する変更の記載があります。" if changed
                      else f"「{topic}」の日時が前提と異なります。")
            return dict(matched=True, premise=premise, evidence=quote, reason=reason,
                        impact=_impact(_text(context), topic, new))
    return dict(empty, reason="同じ対象について、変更や日時の違いを示す記載は見つかりませんでした。")
