"""Read-only, Japanese reply checks for the offline page.

Labels and patterns have one source. The browser build inlines these rules into
web/reply.js, whose small interpreter is checked against this one with shared cases.
The CLI approval path never calls this module.
"""
import json
import re
import unicodedata

# The action is more important than matching numerals. In particular, a time
# belonging to 復旧 is not evidence for a release at that time.
_GROUPS = (
    "復旧 復帰 回復 再稼働 復活 利用可能",
    "公開 リリース 配信 ローンチ デプロイ",
    "テスト 試験 検証",
    "承認 決裁",
    "対応 対処",
    "回答 返信 返答 返事",
    "連絡 報告 通知 お知らせ 共有",
    "送付 送信 送ります 送り",
    "納品 納入",
    "修正 修復",
    "解消 解決",
    "確認", "判断", "提出", "移行", "反映", "再開", "出荷", "提供", "開始", "検収",
    "調査", "調整", "実装", "作成", "変更", "手配", "レビュー", "更新", "審査", "申請",
    "会議 打ち合わせ 打合せ", "切替 切り替え 切替え", "実施 実行", "作業",
)
_TOPICS = {word: group.split()[0] for group in _GROUPS for word in group.split()}
_ACTION = "(?:" + "|".join(_TOPICS) + ")"
_CLOCK = r"(?:(午前|午後)\s*)?([0-9０-９]{1,2})\s*(?:時(?!間)(?:\s*([0-9０-９]{1,2})分|(半))?|[:：]([0-9０-９]{2}))"
_NAME = r"[一-龠々ァ-ヶーA-Za-zＡ-Ｚａ-ｚ]{1,14}"
_KANA_DAYS = {"あす": "明日", "あした": "明日", "あさって": "明後日", "きょう": "今日"}
_WHEN = (
    r"(?:(?:今|来|再来)週の?)?[月火水木金土日]曜日?中?|(?:明後日|明日|本日|今日|再来週|来週|今週|今月|来月|月末|週末)中?|"
    + r"(?:" + "|".join(_KANA_DAYS) + r")(?=まで|から|ごろ|に|の|は|も|で|[^ぁ-んァ-ヶ]|$)中?|"
    r"(?:[0-9０-９]{4}[-/／年])?[0-9０-９]{1,2}[/／月-][0-9０-９]{1,2}日?|[0-9０-９]{1,2}日|"
    + _CLOCK + r"|午前中?|午後|夕方|夜間|今朝|今夜|正午"
)
# Only use regexp syntax shared by Python and JavaScript. All evidence strings
# are slices of the original message, never regenerated from normalized values.
_PATTERNS = {
    "sentence": r"[^。\r\n!?！？；;]+[?？]?",
    "question": r"[?？]|(?:です|ます|でしょう|ません)か$|かどうか|ください$|お願い(?:いた)?します$",
    "negative": r"では(?:なく|ない|ありません)|ません|しない|できない|未確定|未承認|未完了|未対応|不可能|(?:て|で)いない",
    "negativeLead": r"^[^、,，]{0,100}?(?:ません|ない|未定|未承認|未完了|未確認|できず)(?:が|ですが|の?ため|ので|ものの|で)?[、,，]",
    "topic": _ACTION + r"(?!環境)",
    "headline": _ACTION + r"(?=は|日は|予定日は|日程は|の(?:日程|予定)は|については)",
    "object": r"(?:見積書|契約書|請求書|仕様書|要件定義書|設計書|報告書|提案書|手順書|議事録|原稿|計画書)(?=の|を|は|が)",
    "party": r"(?:営業|開発|QA|サポート|お客様|顧客|経理|法務|部長|課長|[a-zA-Z]{1,16}社|[一-龠々]{1,5}さん)(?=の|からの|で確認|が承認|承認|決裁)",
    # (claim, named item, exclusion marker). Only compare explicitly named items.
    "scope": (
        r"(?:^|[、,，])\s*(([^、,，]{2,48}?)(?:については|にも|には|は|を|も)(?:今回(?:の|は|では)?)?"
        r"(?:(対象外(?:です|とします)?|範囲外(?:です)?|除外(?:します)?|含めません|含みません|含まれません|対応しません)"
        r"|対象(?:内)?(?:です|とします|にします|に含めます)|範囲内です|含めます|含みます|含まれます|"
        r"(?:対応|実装|追加|実施)(?:いた)?します))$"
    ),
    "env": r"(?:[a-zA-Zａ-ｚＡ-Ｚ0-9０-９_-]{1,24}|本番|検証|開発|試験|ステージング|テスト)\s*環境",
    "date": _WHEN,
    "clock": _CLOCK,
    "owner": (
        rf"担当(?:者)?\s*(?:は|が|:|：)\s*({_NAME})|({_NAME})(?:さん|様|氏|部長|課長)\s*(?:が|は|で)|"
        r"((?:開発|営業|運用|QA|サポート|品質保証)(?:チーム|部|側)?|私|弊社|当社|当方|こちら)(?:が|で|にて)|"
        rf"([一-龠々]{{2,4}})が(?={_ACTION}|担当|本日|明日|今日|[月火水木金土日]曜|[^、,，]{{1,12}}を{_ACTION})"
    ),
    "condition": (
        r"[^、,，]{0,52}?(?:できれば|れば|たら|次第|しだい|場合|なら|を条件に|を前提に|てから|"
        r"(?:承認|決裁|確認|合格|完了|終了|復旧|検収|再開|テスト|審査|レビュー|受領|実施|納品)後)"
    ),
    "tentative": r"見込(?:み|む|まれ|んで)?|見こみ|予定(?!の?(?:通り|どおり))|候補(?:日時?)?(?!者)|想定|目途|めど|目安|目標|かもしれ|可能性|調整中|検討中|見通し|おそらく|できそう|未定|可能です|できます",
    "approximate": r"ごろ|頃",
    "forecastObject": r"(?:見込み|予定|見通し|目安)(?:を|の確認|について|が分かり)",
    "firm": (
        r"(?:送ります|返します|お返しします)(?!か)|"
        rf"(?:{_ACTION}|完了|決定|確定|約束|保証)?(?:を)?(?:(?:いた|致)?(?:し|り)|させて(?:いただ|頂)き|行い)ます(?!か)|"
        rf"(?:{_ACTION}|実施|完了|確定|決定)する$|確約|確定(?!次第|後)|決定(?!次第|後)|必ず|お約束"
    ),
    "reported": r"とのこと|と(?:聞き|伺い|承知し|認識し|理解し)ました",
    "done": (
        rf"(?:{_ACTION}(?:を|が|は|の)?(?:済み?|(?:され|いたし|致し|し)ました|"
        r"(?:得(?:られ)?|いただき|頂き)ました|(?:得(?:られ)?|いただい|頂い|取得し)て(?:い|おり)?ます|"
        r"(?:完了|終了)(?:しました|です|$))|(?:完了|終了|決定|確定)(?:しました|済み?|です|$))"
        r"(?!み|か|なら|の場合|であれば|だったら|を確認|の予定|という条件)"
    ),
    "nominal": _ACTION + r"(?:です)?$",
}
_RX = {name: re.compile(pattern) for name, pattern in _PATTERNS.items()}
_RULES = {
    "topics": _TOPICS,
    "patterns": _PATTERNS,
    "days": _KANA_DAYS,
    "nonOwners": ["未定", "不明", "担当", "予定", "確認中", "候補日", "候補", "日程", "予定日", "期限", "締切"],
    "generic": ["実施", "作業", "実行"],
    "communication": ["連絡", "回答", "確認", "対応", "判断", "調査"],
    "labels": {
        "target": ["対象が変わっています", "元の作業と、返信で引き受ける作業を照らし合わせてください。"],
        "certainty": ["見込みが確約に変わっています", "予定を言い切れる根拠があるか確認してください。"],
        "date": ["日時が追加・変更されています", "この作業の日時として、相手と合意できていますか。"],
        "owner": ["担当者を確認してください", "この人が引き受けると確認できていますか。"],
        "condition": ["前提条件が変わっています", "条件を省いたり、別の条件に置き換えたりしていないか確認してください。"],
        "completion": ["完了・承認の根拠が見当たりません", "すでに済んだと伝えてよいか、記録を確認してください。"],
        "promise": ["新しい約束があります", "この作業を自分が引き受けるか、送る前に決めてください。"],
    },
    "copy": {
        "receipt": "ご連絡ありがとうございます。",
        "offer": "状況を確認後、改めてご連絡します。",
        "receiptLabel": "受け取ったことだけ伝える",
        "offerLabel": "確認後の連絡を引き受ける",
    },
    "periods": ["午前", "午後", "夕方", "夜間", "今朝", "今夜", "正午"],
    "limit": 12,
}


def browser_source(js: str) -> str:
    """Build a standalone, dependency-free script. Only static rules are embedded."""
    marker = "__KIMERU_REPLY_RULES__"
    if js.count(marker) != 1:
        raise ValueError("Expected one reply rules marker")
    return js.replace(marker, json.dumps(_RULES, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c"))


def _first(key, text):
    m = _RX[key].search(text)
    return m[0].strip() if m else ""


def _topic(text):
    hits = _RX["topic"].findall(text)
    return next((h for h in reversed(hits) if h not in _RULES["generic"]), hits[-1] if hits else "")


def _date_key(token):
    # Reuse the CLI's pure normalization for 本日, weekdays and Japanese dates.
    # This is deliberately separate from choosing a writer or reading settings.
    from .writer import _canon

    value = _canon(token).replace("週の", "週").rstrip("中")
    value = _KANA_DAYS.get(value, value)
    clock = _RX["clock"].fullmatch(value)
    if clock:
        period, hour, minute, half, colon = clock.groups()
        h = int(hour)
        if period:
            h = h % 12 + (12 if period == "午後" else 0)
        return f"{h}:{int(minute or colon or ('30' if half else '0')):02d}"
    return re.sub(r"(^|/)0(?=[0-9])", r"\1", value)


def _scope(text):
    claims = {}
    for sentence in _RX["sentence"].finditer(text):
        hit = _RX["scope"].search(sentence[0].strip())
        if hit:
            item = unicodedata.normalize("NFKC", hit[2]).strip().lower()
            claims[item] = hit[1], bool(hit[3])
    return claims


def _condition(text):
    word = _topic(text)
    return _TOPICS.get(word, text), _first("party", text)


def _completion(fact, claim):
    return _TOPICS.get(_topic(claim), fact["topic"]), claim.startswith(("決定", "確定"))


def _date_type(key):
    if ":" in key:
        return "clock"
    return "period" if key in _RULES["periods"] else "date"


def _facts(text, *, source=False):
    for m in _RX["sentence"].finditer(text):
        s = _RX["negativeLead"].sub("", m[0].strip()).strip()
        # An explicitly requested date is evidence for the date, not for an
        # agreement or a completed action. A question in the reply is no claim.
        request = bool(_first("question", s))
        if not s or (request and not source) or _first("negative", s):
            continue
        # The approver and the work that depends on them can have different
        # subjects. E.g. in 「公開は、QAが承認すれば金曜」 the action is 公開.
        condition = _first("condition", s)
        main = s.replace(condition, " ", 1) if condition else s
        word = _topic(main) or _first("headline", condition) or _topic(condition)
        dates = {_date_key(match[0].strip()): match[0].strip() for match in _RX["date"].finditer(s)}
        who = _RX["owner"].search(main)
        owner = next((v for v in who.groups() if v), "") if who else ""
        owner = re.sub(r"(?:様|氏|部長|課長)$", "", owner)
        if (owner in _TOPICS or owner.endswith("環境") or owner in _RULES["nonOwners"]
                or (owner == "QA" and _TOPICS.get(word) == "復旧")):
            owner = ""
        tentative = "" if request or _first("forecastObject", main) else (
            _first("tentative", main) or _first("approximate", main))
        done = [] if request else _RX["done"].findall(main)
        firm = _first("firm", main) or (_first("nominal", main) if dates else "")
        if request or tentative or _first("reported", main):
            firm = ""
        if word or dates or done or owner or firm:
            yield dict(text=s, word=word, topic=_TOPICS.get(word, ""), env=_first("env", s),
                       dates=dates, owner=owner, condition=condition, tentative=tentative,
                       done=done, firm=firm, request=request, document=_first("object", s))


def _suggestions(source, old, new):
    # Quote a short forecast only. Never turn an instruction, arbitrary pasted
    # material, or an entire mail thread into a ready-to-send acknowledgement.
    copy = _RULES["copy"]
    ack = copy["receipt"]
    if (old and old["tentative"] and not _first("firm", old["text"]) and len(source) <= 90
            and re.fullmatch(r"[^。、,，\r\n!?！？<>]+。?", source)):
        statement = old["text"].removesuffix("です")
        if statement.endswith(("見込み", "予定", "想定", "見通し")):
            ack = statement + "とのこと、承知しました。"
    offer = copy["offer"]
    if old and old["topic"] == "復旧" and new["topic"] == "公開":
        subject = old["env"] + "の" if old["env"] else ""
        offer = f"{subject}復旧を確認後、{new['word']}可否をご連絡します。"
    return [
        {"text": ack, "commitment": False, "label": copy["receiptLabel"]},
        {"text": offer, "commitment": True, "label": copy["offerLabel"]},
    ]


def check(source: str, reply: str) -> dict:
    """Return evidence, editable alternatives, and whether comparison was incomplete."""
    before, after = list(_facts(source, source=True)), list(_facts(reply))
    by_topic = {f["topic"]: f for f in before if f["topic"]}
    by_date = {date: f for f in before for date in f["dates"]}
    completed = {_completion(f, claim) for f in before for claim in f["done"]}
    findings, suggestions = [], []
    seen = set()
    unknown = not all(any(f["topic"] or f["done"] for f in side) for side in (before, after))
    truncated = False

    def add(kind, a, b):
        nonlocal truncated
        if (kind, a, b) not in seen:
            if len(findings) >= _RULES["limit"]:
                truncated = True
                return
            seen.add((kind, a, b))
            title, detail = _RULES["labels"][kind]
            findings.append(dict(kind=kind, title=title, detail=detail, source=a, reply=b))

    for new in after:
        if truncated:
            break
        # Prefer the same activity over a coincidental matching date elsewhere.
        old = by_topic.get(new["topic"]) or next((by_date[d] for d in new["dates"] if d in by_date),
                                                 before[-1] if before else {})
        different = bool(old.get("topic") and new["topic"] and old["topic"] != new["topic"])
        extra = different and new["topic"] in _RULES["communication"]
        env = (old.get("env") and new["env"]
               and unicodedata.normalize("NFKC", old["env"]).lower().replace(" ", "")
               != unicodedata.normalize("NFKC", new["env"]).lower().replace(" ", ""))
        if different and not extra and (new["firm"] or new["tentative"]):
            add("target", old["word"], new["word"])
        elif env:
            add("target", old["env"], new["env"])
        elif old.get("document") and new["document"] and old["document"] != new["document"]:
            add("target", old["document"], new["document"])
        if new["firm"]:
            if old.get("tentative") and not extra:
                add("certainty", old["tentative"], new["firm"])
            if extra or old.get("request") or not old.get("word") or (not different and not any(
                    old.get(k) for k in ("firm", "tentative", "done", "condition", "dates"))):
                add("promise", "", new["firm"])
        if (new["firm"] or new["tentative"]) and not extra:
            changed = old.get("condition") or (not different and new["condition"]
                                                and (old.get("firm") or old.get("tentative")))
            if changed and _condition(old["condition"]) != _condition(new["condition"]):
                add("condition", old["condition"], new["condition"])
        for claim in new["done"]:
            if _completion(new, claim) not in completed or env:
                add("completion", old.get("tentative", ""), claim)
        if new["owner"] and new["owner"] != old.get("owner"):
            add("owner", old.get("owner", ""), new["owner"])
        elif old.get("owner") and not new["owner"] and new["firm"] and not different:
            add("owner", old["owner"], "")
        dates = old.get("dates", {})
        for key, date in new["dates"].items():
            if key not in dates:
                previous = next((v for k, v in dates.items() if _date_type(k) == _date_type(key)), "")
                add("date", previous, date)
                break
        if findings and not suggestions:
            suggestions = _suggestions(source.strip(), old, new)
    # A scope expansion need not contain an action verb, e.g. 「字幕も対象です」.
    scope = _scope(source)
    if scope:
        for item, (claim, excluded) in _scope(reply).items():
            if item in scope and scope[item][1] and not excluded:
                add("target", scope[item][0], claim)
                unknown = False
                if not suggestions:
                    suggestions = _suggestions("", {}, {})
    return dict(findings=findings, suggestions=suggestions, unknown=unknown or truncated, truncated=truncated)
