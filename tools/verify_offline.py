"""Exercise the checked-in offline HTML with real browser engines and synthetic records only.

Optional developer dependency: Playwright for Python and a locally installed browser.
Clipboard calls use an in-page test double by default. No network access or Kimeru settings needed.
"""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FILE = (ROOT / "Kimeru.html").as_uri()
SOURCE = "QA環境は15時に復旧する見込みです。"
REPLY = "ご連絡ありがとうございます。\n15時にリリースします。\n議事録の保存先は共有フォルダーです。"
OFFER = "QA環境の復旧を確認後、リリース可否をご連絡します。"
PAST = "QA環境が水曜中に復旧し、木曜に終日テストできれば金曜午前に公開する"
NEWS = "QA環境の復旧は木曜夕方に延期されます"
HTML = '<img src="https://example.invalid/pixel" onerror="window.executed=1"><script>window.executed=1</script>'
CONTACTS = [
    ("営業", "金曜午前に公開予定。木曜のテスト結果で確定", "sent"),
    ("サポート", "金曜午前の公開に合わせてヘルプ記事を更新してください", "draft"),
    ("制作窓口", "前回の送信を確認", "unknown"),
]


def click(scope, label):
    scope.get_by_role("button", name=label, exact=True).click()


def fit(page):
    overflow = page.evaluate("""() => {
        const root = document.documentElement;
        return [root, ...document.querySelectorAll('dialog[open],.sheet:not([hidden]),.record[open],.advice-item')]
          .filter(n => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
          .map(n => [n.nodeName, n.className, n.scrollWidth, n.clientWidth]);
    }""")
    assert not overflow, overflow


def queues(page, expected):
    expect(page.locator("#queues .number")).to_have_text([str(n) for n in expected])


def clip(page, control, label, engine):
    click(page, label)
    expect(page.locator("#input-message")).to_contain_text("コピーしました")
    if engine == "chromium" or page.evaluate("'testClipboard' in window"):
        assert page.evaluate("navigator.clipboard.readText()") == control.input_value()


def isolated(page):
    assert not page.evaluate("window.executed || window.accidental.length"), page.evaluate("window.accidental")
    assert page.evaluate("localStorage.length + sessionStorage.length") == 0


def reply_flow(page, engine, shot):
    source, draft = page.locator("#source"), page.locator("#draft")
    expect(source).to_be_empty()
    expect(draft).to_be_empty()
    queues(page, [0, 0, 0])
    shot("home")
    result = page.locator("#result")
    click(page, "例で試す")
    expect(source).to_have_value(SOURCE)
    expect(draft).to_have_value(REPLY)
    expect(result.locator(".findings li")).to_have_count(2)
    for word in ("作業が変わっています", "確約", "リリース", "見込み", "新しい約束"):
        expect(result).to_contain_text(word)
    expect(result.locator("mark")).to_have_count(3)
    expect(page.get_by_role("button", name="決定・約束を記録", exact=True)).to_have_count(1)
    shot("reply", result)
    click(result, "連絡を引き受ける")
    page.keyboard.press("Escape")
    expect(draft).to_have_value(REPLY)
    click(result, "連絡を引き受ける")
    click(page.locator("#confirm"), "この一文だけ差し替える")
    expect(draft).to_have_value(REPLY.replace("15時にリリースします。", OFFER))
    expect(result).to_be_hidden()
    draft.press("Control+Enter")
    expect(result).to_contain_text("引き受けると確認済み")
    expect(result).not_to_contain_text("新しい約束があります")
    click(page, "修正前と比較・復元")
    click(page, "この原稿に戻す")
    expect(draft).to_have_value(REPLY)
    click(page, "約束を確認する")
    click(result, "この一文だけ差し替える")
    expect(draft).to_have_value(REPLY.replace("15時にリリースします。", "QA環境は15時に復旧する見込みとのこと、承知しました。"))
    click(page, "約束を確認する")
    expect(result.locator(".findings li")).to_have_count(0)
    clip(page, draft, "返信案をコピー", engine)
    queues(page, [0, 0, 0])
    click(page.locator(".toolbar").first, "自分の文で試す")
    click(page.locator("#confirm"), "編集を終了する")
    expect(source).to_be_empty()
    expect(draft).to_be_empty()
    source.fill(SOURCE)
    draft.fill(OFFER)
    click(page, "約束を確認する")
    expect(result).to_contain_text("新しい約束があります")
    click(page, "消す")
    click(page.locator("#confirm"), "入力を消す")
    expect(draft).to_be_empty()
    source.fill("その件、よろしく")
    click(page, "約束を確認する")
    expect(page.locator("#input-message")).to_contain_text("未確認")
    draft.fill("承知しました。")
    click(page, "約束を確認する")
    expect(result).to_contain_text("未確認")
    draft.fill("承認済みです。本日中に対応します。")
    click(page, "約束を確認する")
    for word in ("承認済み", "本日中", "原文に根拠なし"):
        expect(result).to_contain_text(word)
    source.fill("桜案件では佐伯さんが水曜の承認後に納品予定です。")
    draft.fill("森さんが木曜に納品します。")
    source.focus()
    source.press("Tab")
    expect(draft).to_be_focused()
    draft.press("Control+Enter")
    for word in ("納品日", "確約", "担当者", "前提条件"):
        expect(result).to_contain_text(word)
    source.fill("連絡用の長い文章です。" * 650 + HTML + "。" + SOURCE)
    long_reply = "変更依頼について関係者へ共有する資料を確認中です。" * 240 + REPLY + HTML
    draft.fill(long_reply)
    click(page, "例で試す")
    click(page.locator("#confirm"), "キャンセル")
    expect(draft).to_have_value(long_reply)
    click(page, "約束を確認する")
    fit(page)
    expect(result.locator("img,script")).to_have_count(0)
    expect(result).to_contain_text(HTML)
    draft.fill(long_reply + "追記")
    expect(result).to_be_hidden()
    clip(page, draft, "返信案をコピー", engine)
    fit(page)
    isolated(page)
    page.reload()
    expect(source).to_be_empty()
    expect(draft).to_be_empty()
    queues(page, [0, 0, 0])


def reset_reply_inputs(page):
    click(page, "消す")
    confirm = page.locator("#confirm")
    if confirm.is_visible():
        click(confirm, "入力を消す")
    expect(page.locator("#draft")).to_be_empty()


def selection(page):
    return tuple(page.evaluate("""() => { const d = document.getElementById('draft');
        return [document.activeElement === d, d.value.slice(d.selectionStart,d.selectionEnd), d.selectionStart]; }"""))


def repair_flow(page, shot):
    """Each finding names the task and leads to the one occurrence that is wrong."""
    source, draft = page.locator("#source"), page.locator("#draft")
    result = page.locator("#result")
    changes, confirms = result.locator(".finding-group.change li"), result.locator(".finding-group.confirm li")

    def check(text, reply):
        source.fill(text)
        draft.fill(reply)
        draft.press("Control+Enter")
        expect(result).to_be_focused()
        fit(page)

    # The same day is written twice; only the first one is wrong.
    original = "修正版は水曜までに共有してください。テスト結果の共有は金曜までにお願いします。"
    reply = ("　白鳥様、お世話になっております。\n\n別件の集計表は共有済みです。\n"
             "修正版は金曜までに、テスト結果は金曜までに共有します。\n\n\t以上、よろしくお願いします。 \n\n--\n青木  ")
    fixed = reply.replace("金曜", "水曜", 1)
    reset_reply_inputs(page)
    check(original, reply)
    # The unrelated "already shared" line is a second, separate point.
    other = changes.filter(has_text="共有済み")
    expect(changes).to_have_count(2)
    change = changes.filter(has_text="水曜")
    expect(change).to_have_count(1)
    expect(change.locator(".job")).to_contain_text("修正版")
    expect(change.locator(".aspect")).to_have_text("日時")
    expect(change.locator(".delta span").first).to_have_text("水曜")
    expect(change.locator(".delta b")).to_have_text("金曜")
    expect(result.locator("h2")).to_contain_text("変わった点が%d件" % changes.count())
    expect(confirms).to_have_count(2)
    # Changes are listed above the neutral confirmations and above the full texts.
    assert (result.locator(".finding-group.change").bounding_box()["y"]
            < result.locator(".finding-group.confirm").bounding_box()["y"]
            < result.locator(".result > .pair, .result > .full-texts").bounding_box()["y"])
    expect(change.locator("em.hit").first).to_have_text("水曜")
    assert change.locator("em.hit").last.evaluate("m=>m.previousSibling.textContent") == "修正版は"
    # Nine lines fold the full text away, so the excerpt is checked inside the folded part.
    mark = result.locator(".changed details mark").filter(has_text="金曜")
    expect(mark).to_have_count(1)
    assert mark.evaluate("m=>m.previousSibling.textContent").endswith("修正版は")
    suggestion = result.locator(".suggestion").filter(has_text="変更後")
    expect(suggestion.locator("del")).to_have_text("金曜")
    expect(suggestion.locator("ins")).to_have_text("水曜")
    expect(draft).to_have_value(reply)
    shot("repair-same-day", result)
    locate = change.get_by_role("button", name="返信欄で「金曜」を選ぶ", exact=True)
    if page.viewport_size["width"] < 760:
        assert locate.bounding_box()["height"] >= 44
    locate.focus()
    locate.press("Enter")
    assert selection(page) == (True, "金曜", reply.index("金曜")), selection(page)
    page.keyboard.insert_text("水曜")
    expect(draft).to_have_value(fixed)
    expect(result).to_be_hidden()
    draft.press("Control+Enter")
    expect(changes).to_have_count(1)
    expect(other).to_have_count(1)
    expect(confirms).to_have_count(2)
    expect(result.locator("h2")).to_have_text("受け取った文章から変わった点が1件あります")
    # Still comparable and restorable after adding a line of one's own.
    draft.press("Control+End")
    page.keyboard.insert_text("\n追伸です。")
    click(page, "修正前と比較・復元")
    compare = page.locator("#restore")
    assert compare.locator("p.preserve").all_text_contents() == [fixed, fixed + "\n追伸です。"]
    compare.locator("select").select_option("0")
    assert compare.locator("p.preserve").all_text_contents() == [reply, fixed + "\n追伸です。"]
    click(compare, "この原稿に戻す")
    expect(draft).to_have_value(reply)
    # The offered one-step repair changes the same single occurrence.
    draft.press("Control+Enter")
    click(result, "日付だけ直す")
    expect(draft).to_have_value(fixed)
    expect(changes).to_have_count(1)
    expect(other).to_have_count(1)
    expect(confirms).to_have_count(2)

    # A shared predicate with the same words twice; only the second one is wrong.
    original = "費用の見直しは決定済みです。納期の延長は未定です。"
    reply = "費用の見直しは決定済み、納期の延長は決定済みとのこと、承知しました。"
    second = reply.rindex("決定済み")
    reset_reply_inputs(page)
    check(original, reply)
    expect(changes).to_have_count(1)
    expect(changes.locator(".job")).to_contain_text("納期の延長")
    expect(changes.locator(".aspect")).to_have_text("確度")
    expect(changes.locator(".delta b")).to_have_text("決定済み")
    mark = result.locator(".changed mark")
    expect(mark).to_have_text("決定済み")
    assert mark.evaluate("m=>m.previousSibling.textContent") == reply[:second]
    assert changes.locator("em.hit").last.evaluate("m=>m.previousSibling.textContent") == reply[:second]
    shot("repair-repeated-state", result)
    click(changes, "返信欄で「決定済み」を選ぶ")
    assert selection(page) == (True, "決定済み", second), selection(page)
    page.keyboard.insert_text("未定")
    expect(draft).to_have_value(reply[:second] + "未定" + reply[second + 4:])
    draft.press("Control+Enter")
    expect(result.locator(".findings li")).to_have_count(0)

    # What could not be compared is kept apart from what changed, and is not counted as a change.
    check("見積書は水曜日に提出します。発注書は金曜日に提出します。", "金曜日に提出します。")
    expect(result.locator(".finding-group.unclear li")).to_have_count(1)
    expect(result.locator(".finding-group.unclear h3")).to_have_text("比較できなかった箇所（1件）")
    expect(changes).to_have_count(0)
    expect(result.locator("h2")).to_have_text("未確認の内容があります")
    shot("repair-unclear", result)

    # In a long reply the field itself scrolls to the selected words.
    long = "\n".join("連絡事項%dです。" % n for n in range(40))
    reply = long + "\n納期の延長は決定済みです。\n" + long
    check("納期の延長は未定です。", reply)
    click(changes, "返信欄で「決定済み」を選ぶ")
    assert selection(page)[1] == "決定済み"
    assert draft.evaluate("d=>d.scrollTop") > 0
    assert page.locator("textarea").count() == 4, "the measuring copy must not stay in the page"
    reset_reply_inputs(page)


def add_case(page, shot):
    click(page, "決定の見直し")
    past, news, result = page.locator("#past"), page.locator("#news"), page.locator("#comparison")
    past.fill(PAST)
    news.fill(NEWS)
    click(page, "架空の案件を試す")
    click(page.locator("#confirm"), "キャンセル")
    expect(past).to_have_value(PAST)
    click(page, "見直す決定を探す")
    expect(result).to_contain_text("木曜の終日テスト")
    expect(result).to_contain_text("連絡先が未記録")
    assert "営業" not in result.inner_text()
    assert "延期を決定しました" not in result.inner_text()
    for text in ["開発環境の復旧だけ木曜夕方に延期", "QAの延期なし", "QA環境の復旧に延期はありません"]:
        news.fill(text)
        click(page, "見直す決定を探す")
        expect(result).to_contain_text("見直し候補は見つかりませんでした")
    news.fill(NEWS)
    click(page, "決定と連絡先を記録")
    modal = page.locator("#editor")
    modal.get_by_label("案件名").fill("あさぎ")
    expect(modal.get_by_label("決定したこと")).to_have_value(PAST)
    modal.get_by_label("決定の理由").fill("終日テストが必要")
    modal.get_by_label("前提・条件").fill("QA環境が水曜中に復旧する")
    modal.get_by_label("根拠のメモ").fill("月曜の打ち合わせ")
    modal.get_by_label("この決定を見直しの対象にする").check()
    modal.get_by_label("見直し期限").fill("2099-05-09")
    for i, (to, text, state) in enumerate(CONTACTS):
        click(modal, "連絡先を追加")
        person = modal.locator("fieldset").last
        person.get_by_label("相手（必須）").fill(to)
        person.get_by_label("連絡文").fill(text)
        person.get_by_label("送信状況").select_option(state)
        if i == 0:
            person.get_by_label("連絡作業は完了").check()
            person.get_by_label("相手の回答").select_option("waiting")
        else:
            expect(person.get_by_label("相手の回答")).to_be_disabled()
    click(modal, "約束を追加")
    task = modal.locator("fieldset").last
    task.get_by_label("何をするか").fill("結果を連絡")
    task.get_by_label("誰が").fill("担当PM")
    task.get_by_label("誰に").fill("営業")
    task.get_by_label("いつまでに").fill("木曜中")
    task.get_by_label("条件").fill("試験後")
    fit(page)
    click(modal, "このタブに記録")
    expect(modal).to_be_hidden()
    queues(page, [1, 1, 1])
    expect(result).to_contain_text("木曜の終日テスト")
    advice = result.locator(".advice-item")
    expect(advice).to_have_count(3)
    for i, labels in enumerate([["営業", "送信確認済み", "作業完了", "状況説明案"],
                                ["サポート", "下書き", "保留"], ["制作窓口", "先に送信履歴を確認"]]):
        for label in labels:
            expect(advice.nth(i)).to_contain_text(label)
    expect(advice.nth(2).locator("textarea")).to_have_count(0)
    advice.first.locator("textarea").fill("日程の確認中です。補足は口頭でお伝えします。")
    for action, expected in [("自分の決定はそのまま", "訂正は不要"), ("別件", "連絡の変更はありません"),
                             ("自分の決定の日時も変える", "訂正案"), ("確認中", "状況説明案")]:
        click(result, action)
        expect(result).to_contain_text(expected)
    expect(advice.first.locator("textarea")).to_have_value("日程の確認中です。補足は口頭でお伝えします。")
    advice.first.get_by_label("別の下書きとして残す").check()
    advice.nth(1).get_by_label("この文案で前の下書きを更新する").check()
    shot("review", result)
    click(advice.first, "文案をコピー")
    expect(advice.first).to_contain_text("コピーしました")
    queues(page, [1, 1, 1])
    result.get_by_label("判断の理由").fill("試験時間を確認")
    click(result, "この判断を記録")
    expect(result).to_contain_text("このタブに記録しました")
    click(page, "見直す決定を探す")
    expect(result).to_contain_text("すでに記録")
    expect(result.locator(".review-result")).to_have_count(0)
    click(result, "判断を続ける")
    expect(advice).to_have_count(3)
    expect(advice.first.locator("textarea")).to_have_value("日程の確認中です。補足は口頭でお伝えします。")
    click(result, "自分の決定はそのまま")
    # The choice is about the decision. That the promise stands, the person says on the promise itself.
    result.locator(".effects .verdict button[value=kept]").click()
    for item in [advice.first, advice.nth(1)]:
        proposal = item.locator("textarea").input_value()
        assert "維持" in proposal and "確認中" not in proposal and "お待ち" not in proposal
        item.get_by_label("この文案で前の下書きを更新する").check()
    result.get_by_label("判断の理由").fill("代替環境を利用")
    click(result, "この判断を記録")
    news.fill("QA環境の復旧は翌週に延期されます。")
    click(page, "見直す決定を探す")
    click(result, "別件")
    click(result, "この判断を記録")
    click(page, "見直す決定を探す")
    expect(result).to_contain_text("記録済み（別件）")
    click(result, "記録を開く")
    record = page.locator("#record-list .record[open]")
    expect(record).to_contain_text("試験時間を確認")
    expect(record).to_contain_text("代替環境を利用")
    click(record, "回答を受領")
    click(record, "約束を完了にする")
    queues(page, [1, 0, 0])
    fit(page)
    # A second, unselected entry includes a deliberately private synthetic value.
    click(page, "記録を追加")
    modal.get_by_label("決定したこと").fill("未選択の案件を混ぜない")
    click(modal, "このタブに記録")
    queues(page, [1, 0, 0])


def save_file(page, label, include=False):
    """Save, and answer the question that names the drafts the file would leave out."""
    confirm = page.locator("#confirm")
    with page.expect_download() as event:
        click(page.locator("#data"), label)
        if confirm.is_visible():
            expect(confirm).to_contain_text("入っていません")
            click(confirm, "含めて保存" if include else "含めずに保存")
    return event.value.path().read_text(encoding="utf-8")


def load_file(page, raw):
    click(page, "保存・読込")
    page.locator("#file-input").set_input_files({
        "name": "notes.json", "mimeType": "application/json", "buffer": raw.encode("utf-8"),
    })


def all_bodies(modal):
    history = modal.locator(".draft-history summary").first
    if history.is_visible():
        history.click()
    for checkbox in modal.locator(".body-options input:enabled").all():
        checkbox.check()


def round_trip(page, url, shot):
    click(page, "保存・読込")
    modal = page.locator("#data")
    expect(modal.get_by_role("button", name="JSONを保存")).to_be_disabled()
    expect(modal.locator(".selections")).to_contain_text("宛先　営業、サポート、制作窓口")
    modal.locator(".selections").get_by_text("あさぎ", exact=False).click()
    reduced = save_file(page, "JSONを保存")
    notes = save_file(page, "Markdownを書き出す")
    for data in [reduced,notes]:
        for secret in [NEWS, CONTACTS[0][1], CONTACTS[1][1], "未選択の案件を混ぜない"]:
            assert secret not in data
        for keep in ["あさぎ", "代替環境を利用", "制作窓口", "結果を連絡"]:
            assert keep in data, keep
    assert json.loads(reduced)["records"][0]["contacts"][0]["answer"] == "answered"
    assert "回答受領済み" in notes
    all_bodies(modal)
    full = save_file(page, "JSONを保存")
    assert "補足は口頭" in full and "補足は口頭" not in reduced
    contacts = json.loads(full)["records"][0]["contacts"]
    assert len(contacts) == 4 and contacts[0]["state"] == "sent"
    assert all(c["state"] == "draft" and "維持" in c["text"] for c in (contacts[1], contacts[-1]))
    click(modal, "JSONの保存を確認しました")
    assert NEWS in full and CONTACTS[0][1] in full and "未選択の案件を混ぜない" not in full
    fit(page)
    click(modal, "このタブの入力・記録を全消去")
    click(page.locator("#confirm"), "全消去する")
    queues(page, [0, 0, 0])
    isolated(page)
    page.goto(url)
    load_file(page, reduced)
    expect(modal).to_be_hidden()
    expect(page.locator(".record")).to_have_count(1)
    queues(page, [1, 0, 0])
    click(page, "決定の見直し")
    expect(page.locator("#target")).to_have_value("all")
    page.locator("#news").fill(NEWS + "。")
    click(page, "見直す決定を探す")
    expect(page.locator("#comparison")).to_contain_text("記録済み（自分の決定はそのまま）")
    page.locator("#news").fill("QA環境の復旧は金曜の夕方に変更します。")
    click(page, "見直す決定を探す")
    expect(page.locator("#comparison")).to_contain_text("見直し候補")
    click(page.locator("#comparison"), "自分の決定・約束の日時も変える")
    click(page.locator("#comparison"), "この判断を記録")
    click(page.locator("#confirm"), "変更・延期を記録")
    queues(page, [0, 0, 0])
    click(page.locator("#comparison"), "記録を開く")
    expect(page.locator(".record")).to_contain_text("延期決定")
    click(page, "決定を置き換える")
    editor = page.locator("#editor")
    editor.get_by_label("新しい決定").fill("翌月曜に公開する")
    editor.get_by_label("決定の理由").fill("試験日を確保できた")
    click(editor, "変更を記録")
    queues(page, [1, 0, 0])
    expect(page.locator(".record")).to_contain_text("終日テストが必要")
    click(page, "期限を終了")
    click(editor, "有効期限を終了")
    queues(page, [0, 0, 0])
    load_file(page, '{"version":')
    expect(modal).to_contain_text("読み取れません")
    click(modal.locator(".modal-bottom"), "閉じる")
    expect(page.locator(".record")).to_contain_text("翌月曜に公開する")
    payload = json.loads(full)
    record = payload["records"][0]
    record["content"] += "資料" * 1200 + HTML
    record["contacts"][0]["to"] = HTML
    record["history"][0]["news"] = HTML
    record["reason"] += HTML
    load_file(page, json.dumps(payload))
    click(page.locator("#confirm"), "キャンセル")
    click(modal.locator(".modal-bottom"), "閉じる")
    expect(page.locator(".record")).to_contain_text("翌月曜に公開する")
    load_file(page, json.dumps(payload))
    click(page.locator("#confirm"), "置き換えて読み込む")
    expect(modal).to_be_hidden()
    page.locator(".record > summary").click()
    expect(page.locator(".record")).to_contain_text(HTML)
    expect(page.locator(".record img, .record script")).to_have_count(0)
    fit(page)
    click(page, "決定を取り消す")
    click(editor, "決定を取り消し")
    queues(page, [0, 0, 0])


def sample_flow(page, shot):
    click(page, "決定の見直し")
    click(page, "架空の案件を試す")
    click(page.locator("#confirm"), "例に置き換える")
    output = page.locator("#comparison")
    expect(output).to_contain_text("木曜の終日テスト")
    expect(output).to_contain_text("営業")
    expect(output).to_contain_text("サポート")
    shot("example", output)
    page.locator("#past").fill("開発環境の復旧が火曜なら木曜に納品する")
    page.locator("#news").fill("開発環境の復旧は木曜に延期されます")
    click(page, "見直す決定を探す")
    expect(output).to_contain_text("連絡先が未記録")
    assert "営業" not in output.inner_text()


def record_from_reply(page):
    """A send belongs to one recipient and one text. Editing must never transfer it."""
    click(page, "保存・読込")
    click(page, "このタブの入力・記録を全消去")
    click(page.locator("#confirm"), "全消去する")
    source = "保存範囲の確認用。QA環境が水曜に戻る見込みです。"
    page.locator("#source").fill(source)
    page.locator("#draft").fill(PAST)
    click(page, "決定・約束を記録")
    modal = page.locator("#editor")
    click(modal, "決定に使う")
    expect(modal.get_by_label("決定したこと")).to_have_value(PAST)
    until = modal.get_by_label("見直し期限")
    expect(until).to_be_disabled()
    modal.get_by_label("この決定を見直しの対象にする").check()
    expect(until).to_be_enabled()
    modal.get_by_label("受け取った文章を根拠として残す").check()
    click(modal, "連絡文に使う")
    expect(modal.get_by_label("連絡文", exact=True)).to_have_value(PAST)
    modal.get_by_label("相手（必須）").fill("開発")
    modal.get_by_label("送信状況").select_option("sent")
    modal.get_by_label("連絡作業は完了").check()
    modal.get_by_label("相手の回答").select_option("waiting")
    modal.get_by_label("相手（必須）").fill("営業")
    expect(modal.get_by_label("送信状況")).to_have_value("draft")
    expect(modal.get_by_label("連絡作業は完了")).not_to_be_checked()
    expect(modal.get_by_label("相手の回答")).to_have_value("none")
    modal.get_by_label("送信状況").select_option("sent")
    modal.get_by_label("連絡作業は完了").check()
    modal.get_by_label("相手の回答").select_option("waiting")
    click(modal, "約束に使う")
    expect(modal.get_by_label("何をするか")).to_have_value(PAST)
    click(modal, "このタブに記録")
    queues(page, [1, 1, 1])
    click(page, "内容・連絡先を編集")
    modal.get_by_label("相手（必須）").fill("サポート")
    expect(modal.get_by_label("送信状況")).to_have_value("draft")
    expect(modal.get_by_label("相手の回答")).to_have_value("none")
    expect(modal.get_by_label("連絡作業は完了")).not_to_be_checked()
    modal.get_by_label("送信状況").select_option("sent")
    modal.get_by_label("連絡文", exact=True).fill("確認結果をお知らせします。")
    expect(modal.get_by_label("送信状況")).to_have_value("draft")
    modal.get_by_label("受け取った文章を残す").uncheck()
    click(modal, "変更を記録")
    queues(page, [1, 1, 0])
    click(page, "決定の見直し")
    expect(page.locator("#target")).to_have_value("all")
    page.locator("#news").fill(NEWS)
    click(page, "見直す決定を探す")
    click(page, "この判断を記録")
    expect(page.locator("#comparison")).to_contain_text("このタブに記録しました")
    click(page, "保存・読込")
    data = page.locator("#data")
    data.get_by_label("すべて選択").check()
    trimmed = save_file(page, "JSONを保存")
    all_bodies(data)
    complete = save_file(page, "JSONを保存")
    assert source not in trimmed and source not in complete
    assert NEWS not in trimmed and NEWS in complete
    click(data, "このタブの入力・記録を全消去")
    click(page.locator("#confirm"), "全消去する")
    queues(page, [0, 0, 0])
    load_file(page, trimmed)
    expect(data).to_be_hidden()
    click(page, "決定の見直し")
    page.locator("#news").fill(NEWS)
    click(page, "見直す決定を探す")
    click(page, "判断を続ける")
    expect(page.locator("#comparison")).to_contain_text(NEWS)
    click(page, "自分の決定はそのまま")
    click(page, "この判断を記録")
    click(page, "記録を開く")
    click(page, "期限を終了")
    click(modal, "有効期限を終了")
    click(page, "内容・連絡先を編集")
    modal.get_by_label("決定したこと").fill(PAST + "。追記。")
    expect(modal.get_by_label("この決定を見直しの対象にする")).to_be_disabled()
    click(modal, "変更を記録")
    queues(page, [0, 1, 0])
    click(page, "記録を削除")
    click(page.locator("#confirm"), "削除する")
    queues(page, [0, 0, 0])
    fit(page)


def isolate_clipboard(context):
    context.add_init_script("""
      window.testClipboard = '';
      Object.defineProperty(navigator, 'clipboard', {value:{
        writeText: async text => { window.testClipboard = text; },
        readText: async () => window.testClipboard
      }});
      document.execCommand = () => false;
    """)


def run(browser, engine, width, height, offline, screenshots, system_clipboard=False):
    context = browser.new_context(viewport={"width": width, "height": height}, locale="ja-JP",
                                  accept_downloads=True, offline=offline)
    if not system_clipboard:
        isolate_clipboard(context)
    elif engine == "chromium":
        context.grant_permissions(["clipboard-read", "clipboard-write"])
    attempts, errors = [], []
    context.on("request", lambda req: attempts.append(req.url))
    context.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
    # Catch network *attempts* as well as successful fetches, even when the engine is online.
    context.route("**/*", lambda route: route.continue_() if route.request.url == FILE else route.abort())
    context.add_init_script("""
      window.accidental = [];
      for (const k of ['KIMERU_WRITER','KIMERU_BACKEND','KIMERU_EXECUTE','KIMERU_ADO_ORG','TYPESAFE_API_KEY']) {
        Object.defineProperty(window, k, {get() { window.accidental.push(k); return 'fixture'; }});
      }
      window.addEventListener('securitypolicyviolation', e => window.accidental.push(e.violatedDirective));
      window.open = () => window.accidental.push('popup');
    """)
    page = context.new_page()
    page.on("popup", lambda popup: errors.append("unexpected popup"))
    page.set_default_timeout(5000)
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

    def shot(name, locator=None):
        fit(page)
        if screenshots:
            expect(page.locator("#toast")).to_be_hidden()
            screenshots.mkdir(parents=True, exist_ok=True)
            path = screenshots / f"{name}-{width}.png"
            if locator is None:
                page.screenshot(path=path, full_page=True, caret="initial")
            else:
                locator.screenshot(path=path, caret="initial")

    try:
        page.goto(FILE)
        repair_flow(page, shot)
        reply_flow(page, engine, shot)
        add_case(page, shot)
        round_trip(page, FILE, shot)
        sample_flow(page, shot)
        record_from_reply(page)
        isolated(page)
        # Edge can expose an internal, empty target with no opener during downloads.
        # Any popup, other navigation or application request is still a failure.
        for tab in context.pages:
            if tab != page:
                assert not tab.url and tab.opener() is None, tab.url[:65]
        assert page.url == FILE
        outside = [url for url in attempts if url != FILE]
        assert not outside and not errors, (outside,errors)
        print(f"{engine} {browser.version}, {width}x{height}, offline={offline}, "
              f"local file requests={len(attempts)}, other requests={len(outside)}, errors={len(errors)}", flush=True)
    except Exception:
        print("Requests", attempts, "errors", errors, flush=True)
        if screenshots:
            screenshots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=screenshots / f"failed-{width}.png", full_page=True)
        raise
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", default="chromium", choices=("chromium", "firefox", "webkit"))
    parser.add_argument("--executable", type=Path, help="optional local Playwright browser binary")
    parser.add_argument("--screenshots", type=Path, help="optional output directory for synthetic examples")
    parser.add_argument("--system-clipboard", action="store_true",
                        help="exercise native copy in a disposable environment, overwriting its clipboard")
    args = parser.parse_args()
    dest = args.screenshots.resolve() if args.screenshots else None
    if dest and args.browser == "webkit":
        print("Keeping WebKit CSP checks enabled. Use Chromium or Firefox for screenshots.")
        dest = None
    executable = args.executable.resolve() if args.executable else None
    env = {k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","HOME","USERPROFILE",
           "LOCALAPPDATA","APPDATA","TEMP","TMP","TMPDIR","COMSPEC","SYSTEMDRIVE","DISPLAY","XDG_RUNTIME_DIR"}}
    env.update(KIMERU_WRITER="cmd", KIMERU_WRITER_CMD="fixture-do-not-run", KIMERU_BACKEND="jev",
               KIMERU_EXECUTE="teams.reply", KIMERU_ADO_ORG="example.invalid", TYPESAFE_API_KEY="fixture")
    previous = Path.cwd()
    with TemporaryDirectory() as work:
        try:
            os.chdir(work)
            with sync_playwright() as p:
                browser = getattr(p,args.browser).launch(executable_path=executable, env=env, headless=True)
                try:
                    for width, height, offline in [(1366,900,False), (390,844,True), (320,720,True)]:
                        # Playwright WebKit blocks even the local document itself in offline mode.
                        run(browser, args.browser, width, height, offline and args.browser != "webkit",
                            dest, args.system_clipboard)
                finally:
                    browser.close()
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
