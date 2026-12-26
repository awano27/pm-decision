"""Regression scenarios for the standalone file, with no real messages or OS clipboard access.

Run with python tools/verify_workday.py. The optional --legacy-dir takes only the
three synthetic version-1 reference files used for the December 2026 review.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from verify_offline import (FILE, NEWS, OFFER, ROOT, SOURCE, click, fit, isolate_clipboard,
                            isolated, load_file, queues, save_file)

NOTE = "営業向けメモ　代替環境での実施可否を確認中です。"
REASON = "別環境の回答待ち"
PROGRESS = "代替環境は確保済み。テスト要員の返答待ち"
EDITED = "　営業向けメモ２\n代替環境を確保し、要員を確認中です。  "
CASES = {c["id"]: c for c in json.loads((ROOT / "tests/fixtures/reply_checks.json").read_text(encoding="utf-8"))}


def check_reply(p, source, draft):
    p.fill("#source", source)
    p.fill("#draft", draft)
    p.locator("#draft").press("Control+Enter")
    expect(p.locator("#result")).to_be_focused()
    fit(p)


def compose_japanese(p):
    # Exercise Chromium's own composition and commit path, without changing
    # the host IME, keyboard layout or clipboard.
    client = p.context.new_cdp_session(p)
    try:
        draft = p.locator("#draft")
        draft.focus()
        client.send("Input.imeSetComposition", {"text": "きんよう", "selectionStart": 4, "selectionEnd": 4})
        expect(draft).to_have_value("きんよう")
        expect(p.locator("#result")).to_be_hidden()
        client.send("Input.insertText", {"text": "金曜に出荷します。"})
        expect(draft).to_have_value("金曜に出荷します。")
        expect(p.locator("#result")).to_be_hidden()
    finally:
        client.detach()


def probes(p, shot):
    output = p.locator("#result")
    for key in ["A1", "A2", "A3", "B1", "B2", "B3", "B4", "C1", "C2", "D1", "D2"]:
        case = CASES[key]
        check_reply(p, case["source"], case["reply"])
        issues = output.locator(".findings li")
        expect(issues).to_have_count(len(case["evidence"]))
        for i, (kind, before, after) in enumerate(case["evidence"]):
            requested = key in ("C1", "C2") and kind == "promise"
            if requested:
                expect(issues.nth(i)).to_contain_text("依頼を引き受ける返信です")
            fallback = "受信文では依頼" if requested else "原文に根拠なし"
            expect(issues.nth(i).locator(".delta span").first).to_have_text(before or fallback)
            expect(issues.nth(i).locator(".delta b")).to_have_text(after)
        if not case["evidence"]:
            expect(output).to_contain_text("ルールで拾えない")
        if "dateTitle" in case:
            expect(output).to_contain_text(case["dateTitle"])
        if "offer" in case:
            expect(output.get_by_role("button", name="連絡を引き受ける", exact=True)).to_have_count(int(case["offer"]))
        if key == "A1":
            assert output.locator(".changed mark").evaluate("m=>m.previousSibling.textContent") == "火曜に審査を通過したら、"
            shot(p, "shipping", output)
        if key == "C1":
            expect(output).not_to_contain_text("ご連絡します")
        if "corrected" in case:
            click(output, "日付だけ直す")
            tail = case["reply"].partition("。")[2]
            assert p.input_value("#draft") == case["corrected"] + "。" + tail
        if key == "D2":
            expect(output).to_contain_text("新しい約束")
            click(output, "この連絡を引き受ける")
            click(p.locator("#confirm"), "引き受ける")
            expect(output).to_contain_text("引き受けると確認済み")
    check_reply(p, "金曜の正午に見積書を提出してください。", "金曜の12時に見積書を提出します。")
    expect(output.locator("h2")).to_have_text("この返信で引き受ける約束が1件あります")
    expect(output).to_contain_text("対象・期限・条件が依頼と合っているか原文でご確認ください")
    expect(output).not_to_contain_text("そのままで使えます")
    expect(output).not_to_contain_text("指摘 1 の修正")
    expect(output).not_to_contain_text("原文に根拠なし")
    expect(output.locator(".findings li")).to_have_count(1)
    check_reply(p, "責任者が確認し、かつ法務が承認したら、資料を先方に送ってください。",
                "責任者の確認と法務の承認のいずれかが済んだら、資料を先方に送ります。")
    expect(output).not_to_contain_text("そのままで使えます")
    expect(output).to_contain_text("必要な条件の組み合わせが違います")
    expect(output.locator(".delta span").first).to_have_text("かつ")
    expect(output.locator(".delta b").first).to_have_text("いずれか")
    shot(p, "both-or-either", output)
    expect(output).to_contain_text("指摘 1 の修正")
    expect(output).not_to_contain_text("指摘 1・2 の修正")
    check_reply(p, "ステージングの検索APIだけ再起動してもらえます？", "はい、私が本番の検索APIだけ再起動します。")
    expect(output).to_contain_text("作業先の環境が変わっています")
    expect(output.locator(".delta span").first).to_have_text("ステージング")
    expect(output.locator(".delta b").first).to_have_text("本番")
    expect(output).not_to_contain_text("依頼された作業です")
    expect(output).not_to_contain_text("この一文だけ差し替える")
    expect(output).not_to_contain_text("指摘 1・2 の修正")
    shot(p, "environment-change", output)
    check_reply(p, "資料は森さんが作り、私が取引先に送ります。", "資料は森さんが作成し、取引先へは私が送るんですね。")
    expect(output.locator(".delta span").first).to_have_text("受信文の「私」")
    expect(output.locator(".delta b").first).to_have_text("返信案の「私」")
    check_reply(p, "移行はPC版が水曜で確定。スマホ版はまだ仮で、金曜を考えてます。",
                "移行はPC版が水曜で確定、スマホ版は金曜で確定ですね。")
    expect(output.locator(".changed mark")).to_have_text("確定")
    assert output.locator(".changed mark").evaluate("n => n.previousSibling.textContent.endsWith('金曜で')")
    shot(p, "two-platforms", output)
    check_reply(p, "水曜の9時半から12時まで停止します。", "水曜日の9時30分〜11時まで停止します。")
    expect(output.locator(".findings li")).to_have_count(1)
    expect(output).to_contain_text("終了時刻を確認してください")
    expect(output).to_contain_text("変わった時刻だけを修正")
    expect(output.locator(".delta b")).to_have_text("11時")
    expect(output.get_by_role("button", name="連絡を引き受ける", exact=True)).to_have_count(0)
    shot(p, "window-change", output)
    for src, reply, before, after in [
        ("公開には課長の承認が必要です。", "公開には課長の承認は不要です。", "承認が必要", "承認は不要"),
        ("改修案の意見を集めます。", "改修案を採決する予定ですね。", "意見を集め", "採決"),
        ("資料は今日配ります。説明会は希望が10人以上なら開く予定です。",
         "資料の配布は本日で、説明会は希望が10人を超えたら開催予定ですね。", "10人以上", "10人を超え"),
        ("提出は火曜で確定です。公開は木曜が候補です。", "公開は木曜に決まりました。", "候補", "決まりました"),
        ("ログは本番環境で60日、検証環境で15日です。", "検証環境で60日間、本番環境で60日間です。", "15日", "60日"),
        ("集計には1時間かかります。改修後は5分の見込みです。",
         "集計には2時間かかりますが、改修後は5分の見込みです。", "1時間", "2時間"),
    ]:
        check_reply(p, src, reply)
        expect(output.locator(".findings li")).to_have_count(1)
        expect(output.locator(".delta span").first).to_have_text(before)
        expect(output.locator(".delta b")).to_have_text(after)
        if before == "15日":
            expect(output).to_contain_text("検証環境の日数")
            shot(p, "different-environments", output)
    for key in ("feasibility", "report-phase", "add-recipient", "two-owners", "approval-order",
                "paired-documents", "platform"):
        for prefix in ("keep-", "change-"):
            case = CASES[prefix + key]
            check_reply(p, case["source"], case["reply"])
            expect(output.locator(".note")).to_have_count(0)
            issues = output.locator(".findings li")
            expect(issues).to_have_count(len(case["evidence"]))
            for i, (_, before, after) in enumerate(case["evidence"]):
                expect(issues.nth(i).locator(".delta span").first).to_have_text(before)
                expect(issues.nth(i).locator(".delta b")).to_have_text(after)
            assert p.input_value("#source") == case["source"] and p.input_value("#draft") == case["reply"]
            if prefix == "change-" and key in ("add-recipient", "report-phase", "two-owners", "platform"):
                expect(output.locator(".suggestion")).to_have_count(0)
            if prefix == "change-" and key == "two-owners":
                expect(issues.first).to_contain_text("説明の担当")
                mark = output.locator(".changed mark")
                expect(mark).to_have_count(1)
                assert mark.evaluate("m=>m.previousSibling.textContent") == case["reply"].rsplit("田中", 1)[0]
            if "corrected" in case:
                click(output, "日付だけ直す")
                assert p.input_value("#draft") == case["corrected"] + "。"
                expect(output.locator(".findings li")).to_have_count(0)
    case = CASES["timed-report-is-not-recovery"]
    check_reply(p, case["source"], case["reply"])
    expect(output.locator(".findings li")).to_have_count(2)
    expect(output.locator(".findings li").last.locator(".delta b")).to_have_text("本日17時")
    shot(p, "recovery", output)
    for key in ("possible-to-firm", "per-screen", "dated-address", "mixed-schedule", "deadline-to-fixed"):
        for prefix in ("preserve-", "changed-"):
            case = CASES[prefix + key]
            check_reply(p, case["source"], case["reply"])
            expect(output.locator(".note")).to_have_count(0)
            issues = output.locator(".findings li")
            expect(issues).to_have_count(len(case["evidence"]))
            for i, (_, before, after) in enumerate(case["evidence"]):
                expect(issues.nth(i).locator(".delta span").first).to_have_text(before)
                expect(issues.nth(i).locator(".delta b")).to_have_text(after)
            expect(output.get_by_role("button", name="日付だけ直す")).to_have_count(0)
            assert p.input_value("#source") == case["source"] and p.input_value("#draft") == case["reply"]
            if prefix == "changed-" and key == "dated-address":
                shot(p, "audience", output)
    check_reply(p, CASES["B1"]["source"], "木曜に提出します。")
    for word in ("どの提出日", "見積書", "契約書"):
        expect(output.locator(".findings")).to_contain_text(word)
    expect(output.locator(".suggestion")).to_have_count(0)
    # A second topic should survive a repair and remain visible even after copying.
    note = "別件の集計表は共有済みです。"
    check_reply(p, "検証環境は明日14時に復旧する見込みです。",
                "白鳥様、ご連絡ありがとうございます。\n明日14時にリリースします。\n" + note)
    expect(output.locator(".findings li")).to_have_count(3)
    expect(output.locator(".corrections").last.locator(".suggestion")).to_have_count(0)
    click(output, "連絡を引き受ける")
    click(p.locator("#confirm"), "この一文だけ差し替える")
    expect(output.locator(".findings li")).to_have_count(1)
    expect(output.locator(".findings")).to_contain_text("共有済み")
    assert p.input_value("#draft").endswith(note)
    click(p, "返信案をコピー")
    click(p, "残りの1件を確認")
    expect(output).to_be_focused()
    shot(p, "remaining", output)
    # A joined release is still a commitment. The next, explicitly
    # unrelated delivery must not inherit the recovery date.
    for key in ("different-task-after-release", "different-task-own-evidence"):
        case = CASES[key]
        check_reply(p, case["source"], case["reply"])
        issues = output.locator(".findings li")
        expect(issues).to_have_count(len(case["evidence"]))
        for i, (_, before, after) in enumerate(case["evidence"]):
            expect(issues.nth(i).locator(".delta span").first).to_have_text(before or "原文に根拠なし")
            expect(issues.nth(i).locator(".delta b")).to_have_text(after)
        expect(issues.last).to_contain_text("集計表の送付日")
        if "corrected" in case:
            click(output, "日付だけ直す")
            assert p.input_value("#draft") == case["corrected"] + "。"
            expect(output.locator(".findings li")).to_have_count(2)
        else:
            expect(output.locator(".suggestion")).to_have_count(0)
            shot(p, "separate", output)


def corrections(p, shot):
    draft = p.locator("#draft")
    result = p.locator("#result")
    for text in ["15時にリリースします。\n15時にリリースします。", "> 15時にリリースします。",
                 "議事録を共有して15時にリリースします。", "私も会議に参加し15時にリリースします。",
                 "引用：\n15時にリリースします。", '"前日の連絡。\n15時にリリースします。\n"',
                 "QA環境の復旧を確認後、見積も更新しリリース可否をご連絡します。",
                 "「15時にリリースします。」", "以上です。\n-- \n15時にリリースします"]:
        check_reply(p, SOURCE, text)
        expect(result.locator(".suggestion")).to_have_count(0)
        expect(result.get_by_role("button", name="この連絡を引き受ける")).to_have_count(0)
        assert draft.input_value() == text
    for text in ["・15時にリリースします\n・別の話です", "15時にリリースします", "  15時にリリースします。　\n署名：テスト"]:
        check_reply(p, SOURCE, text)
        click(result, "この一文だけ差し替える")
        assert draft.input_value() == text.replace("15時にリリースします", "QA環境は15時に復旧する見込みとのこと、承知しました")
    own = "　ご連絡ありがとうございます。 \n\t15時にリリースします。 \n議事録の保存先は共有フォルダーです。  "
    expected = own.replace("15時にリリースします。", OFFER)
    check_reply(p, SOURCE, own)
    p.click("#sample")
    click(p.locator("#confirm"), "例を開く")
    click(result, "自分の文に戻る")
    assert draft.input_value() == own
    # A composition-confirming Enter must not accidentally check the unfinished message.
    draft.dispatch_event("keydown", {"key": "Enter", "ctrlKey": True, "isComposing": True})
    expect(result).to_be_hidden()
    draft.press("Control+Enter")
    click(result, "連絡を引き受ける")
    click(p.locator("#confirm"), "この一文だけ差し替える")
    expect(draft).to_have_value(expected)
    draft.press("Control+End")
    p.keyboard.insert_text("補")
    expect(result).to_be_hidden()
    click(p, "修正前と比較・復元")
    compare = p.locator("#restore")
    assert compare.locator("p.preserve").all_text_contents() == [own, expected + "補"]
    shot(p, "restore", compare)
    click(compare, "編集中の文を残す")
    assert draft.input_value() == expected + "補"
    click(p, "修正前と比較・復元")
    click(compare, "この原稿に戻す")
    assert draft.input_value() == own
    click(p, "修正前と比較・復元")
    assert compare.locator("p.preserve").first.text_content() == expected + "補"
    compare.press("Escape")
    expect(compare).to_be_hidden()
    draft.press("Control+Enter")
    expect(result).to_be_focused()
    click(result, "連絡を引き受ける")
    click(p.locator("#confirm"), "この一文だけ差し替える")
    expect(draft).to_have_value(expected)
    panel = p.locator("#commitment")
    expect(panel).to_contain_text("返信案に反映済み・約束は未記録")
    queues(p, [0, 0, 0])
    click(panel, "この連絡を約束に残す")
    modal = p.locator("#promise")
    expect(modal.get_by_label("引き受ける内容")).to_have_value(OFFER)
    expect(modal.get_by_label("相手", exact=True)).to_be_empty()
    expect(modal.get_by_label("期限", exact=True)).to_be_empty()
    expect(modal.get_by_label("条件", exact=True)).to_have_value("QA環境の復旧を確認後")
    shot(p, "promise", modal)
    # Two rapid activations of the same confirmation cannot create duplicate tasks.
    modal.locator(".primary").evaluate("b=>{ b.click(); b.click(); }")
    queues(p, [0, 1, 0])
    expect(panel).to_contain_text("このタブに記録済み")
    click(p, "返信案をコピー")
    assert p.evaluate("window.testClipboard") == expected
    queues(p, [0, 1, 0])
    draft.press("Control+Enter")
    expect(result).to_contain_text("引き受けると確認済み")
    expect(result.locator(".findings li")).to_have_count(0)
    draft.fill(expected + "承認済みです。")
    draft.press("Control+Enter")
    expect(result).to_contain_text("引き受けると確認済み")
    expect(result.locator(".findings")).to_contain_text("承認済み")
    click(panel, "この1件をファイルに保存")
    expect(p.locator(".selections input:checked")).to_have_count(1)
    raw = save_file(p, "JSONを保存")
    record, = json.loads(raw)["records"]
    task, = record["promises"]
    assert task["what"] == OFFER and task["mine"] and not task["done"]
    assert not task["due"] and not task["to"] and not record["contacts"] and not record["source"]
    assert "15時" not in raw and "議事録" not in raw
    click(p, "JSONの保存を確認しました")
    p.locator("#data").press("Escape")
    expect(p.locator("#data")).to_be_hidden()
    check_reply(p, SOURCE, OFFER.replace("可否", "日時"))
    expect(result).to_contain_text("新しい約束")
    check_reply(p, SOURCE.replace("15時", "18時"), OFFER)
    expect(result).to_contain_text("新しい約束")
    click(result, "この連絡を引き受ける")
    click(p.locator("#confirm"), "引き受ける")
    click(panel, "この連絡を約束に残す")
    click(modal, "この記録を使う")
    queues(p, [0, 1, 0])
    # Clipboard denial also selects the original text for manual copying.
    p.evaluate("() => {navigator.clipboard.writeText = async () => {throw Error('denied')};}")
    click(p, "返信案をコピー")
    expect(p.locator("#input-message")).to_contain_text("選択しました")
    assert draft.evaluate("d=>d.selectionStart===0 && d.selectionEnd===d.value.length")
    isolated(p)
    return raw


def separate_work_items(p, shot):
    original = "画面設計書は火曜までに、項目一覧は木曜までに共有します。"
    swapped = "お世話になっております。\n火曜までに項目一覧を、木曜までに画面設計書を共有します。"
    result = p.locator("#result")
    draft = p.locator("#draft")
    check_reply(p, original, swapped)
    expect(result.locator(".findings li")).to_have_count(2)
    dates = result.locator(".suggestion")
    expect(dates).to_have_count(2)
    expect(dates.first).to_contain_text("項目一覧の共有日")
    expect(dates.last).to_contain_text("画面設計書の共有日")
    shot(p, "two-deadlines", result)
    click(dates.first, "日付だけ直す")
    assert draft.input_value() == swapped.replace("火曜", "木曜")
    expect(result.locator(".findings li")).to_have_count(1)
    click(result, "日付だけ直す")
    assert draft.input_value() == "お世話になっております。\n木曜までに項目一覧を、火曜までに画面設計書を共有します。"
    click(p, "約束を確認する")
    expect(result.locator(".findings li")).to_have_count(0)

    source = "ログの回収は本日中に済ませます。原因の調査は明日中に終えます。"
    joint = "ログの回収と原因調査は、どちらも本日中に完了させます。"
    check_reply(p, source, joint)
    expect(result).to_contain_text("調査日")
    expect(result.locator(".suggestion")).to_have_count(0)
    expect(result).to_contain_text("作業ごとに文を分けて")
    assert draft.input_value() == joint
    shot(p, "shared-date", result)
    click(result, "自分で修正する")
    p.keyboard.insert_text("ログの回収は本日中に、原因調査は明日中に完了させます")
    click(p, "約束を確認する")
    expect(result.locator(".findings li")).to_have_count(0)
    assert draft.input_value().endswith("明日中に完了させます。")

    for before, after, label in [
        ("本日17時までに調査状況をご報告します。復旧時刻は未定です。",
         "本日17時までに復旧し、調査状況をご報告します。", "未確定の予定を確約しています"),
        ("見積書は火曜までに送ります。契約書は金曜までに送ります。",
         "火曜までに見積書と契約書をお送りします。", "契約書の送付日"),
        ("明日の提供はできません。", "明日提供できます。", "対応の可否が変わっています"),
        ("変更は検証環境だけに反映します。", "検証環境と本番環境に反映します。", "対象の環境が増えています"),
        ("体験会の上限は1部署あたり5名です。", "体験会には各部署から最大10名まで参加できます。", "参加人数の上限"),
        ("公開には営業と法務の双方の決裁が必要です。", "法務と営業のいずれかの決裁を得れば、公開できます。", "承認が必要な範囲"),
    ]:
        check_reply(p, before, after)
        expect(result).to_contain_text(label)
        expect(result.locator(".suggestion")).to_have_count(0)
        assert draft.input_value() == after
    check_reply(p, "月曜に企画書の初稿を共有し、木曜に企画書の最終版を共有します。",
                "月曜に企画書の最終版を共有します。")
    click(result, "連絡を引き受ける")
    click(p.locator("#confirm"), "この一文だけ差し替える")
    click(p, "約束を確認する")
    expect(result).to_contain_text("引き受けると確認済み")
    expect(result.locator(".findings li")).to_have_count(0)


def manual_revisions(p, shot, engine):
    """The first manual edit is reversible, including a recorded commitment."""
    original = "お問い合わせありがとうございます。\n15時にリリースします。\n資料は受付で配布中です。"
    agreed = original.replace("15時にリリースします。", OFFER)
    draft = p.locator("#draft")
    modal = p.locator("#restore")
    result = p.locator("#result")
    check_reply(p, SOURCE, original)
    click(result, "自分で修正する")
    draft.press("ArrowLeft")
    p.keyboard.insert_text("仮")
    edited = draft.input_value()
    assert edited == original.replace("15時", "仮15時")
    expect(result).to_be_hidden()
    click(p, "修正前と比較・復元")
    assert modal.locator("p.preserve").all_text_contents() == [original, edited]
    click(modal, "この原稿に戻す")
    assert draft.input_value() == original
    click(p, "約束を確認する")
    click(result, "連絡を引き受ける")
    click(p.locator("#confirm"), "この一文だけ差し替える")
    click(p, "この連絡を約束に残す")
    click(p.locator("#promise"), "このタブに記録")
    assert draft.input_value() == agreed
    queues(p, [0, 1, 0])

    def remove_letter():
        draft.focus()
        draft.evaluate("e => {const i = e.value.indexOf('可否') + 1; e.setSelectionRange(i, i);}")
        draft.press("Delete")
        assert draft.input_value() == agreed.replace("可否", "可")
        click(p, "約束を確認する")
        expect(result).to_contain_text("新しい約束があります")
        expect(p.locator("#commitment")).to_be_hidden()

    def check_link():
        assert draft.input_value() == agreed
        click(p, "約束を確認する")
        expect(result).to_contain_text("引き受けると確認済み")
        expect(p.locator("#commitment")).to_contain_text("このタブに記録済み")
        queues(p, [0, 1, 0])

    if engine == "chromium":
        remove_letter()
        click(p, "修正前と比較・復元")
        click(modal, "編集中の文を残す")
        draft.press("Control+z")
        check_link()
    remove_letter()
    click(p, "修正前と比較・復元")
    assert modal.locator("p.preserve").all_text_contents() == [agreed, agreed.replace("可否", "可")]
    shot(p, "before-manual-edit", modal)
    click(modal, "この原稿に戻す")
    check_link()
    click(p, "修正前と比較・復元")
    assert modal.locator("p.preserve").first.text_content() == agreed.replace("可否", "可")
    click(modal, "編集中の文を残す")
    p.locator("#source").fill("別の案件です。" + SOURCE)
    draft.fill("資料を拝見しました。")
    click(p, "修正前と比較・復元")
    assert modal.locator("p.preserve").first.text_content() == agreed
    click(modal, "この原稿に戻す")
    assert draft.input_value() == agreed
    click(p, "約束を確認する")
    expect(p.locator("#commitment")).to_be_hidden()
    expect(result).to_contain_text("新しい約束があります")
    click(p, "消す")
    click(p.locator("#confirm"), "入力を消す")
    expect(p.locator("#undo")).to_be_hidden()
    queues(p, [0, 1, 0])


def independent_promises(p, shot):
    # Two contacts in one reply have independent consent and save links.
    text = "復旧を確認後、リリース可否をご連絡します。"
    second = "営業に予定をご報告します。"
    check_reply(p, SOURCE, text + "\n" + second)
    panel, modal, result = p.locator("#commitment"), p.locator("#promise"), p.locator("#result")
    for index in range(2):
        result.get_by_role("button", name="この連絡を引き受ける", exact=True).first.click()
        click(p.locator("#confirm"), "引き受ける")
        expect(result.locator(".findings li")).to_have_count(1-index)
        click(panel, "この連絡を約束に残す")
        if index:
            modal.get_by_label("相手", exact=True).fill("白鳥様")
        click(modal, "このタブに記録")
    queues(p, [0, 2, 0])
    expect(panel.get_by_role("button", name="この1件をファイルに保存")).to_have_count(2)
    p.fill("#draft", text)
    expect(panel.locator(".line-item")).to_have_count(1)
    click(panel, "この1件をファイルに保存")
    saved = save_file(p, "JSONを保存")
    assert second not in saved and text in saved
    data = p.locator("#data")
    click(data, "JSONの保存を確認しました")
    expect(data).to_contain_text("白鳥様への約束")
    click(data, "未保存の記録を選ぶ")
    expect(data.locator(".selections input:checked")).to_have_count(1)
    assert second in save_file(p, "JSONを保存")
    data.press("Escape")
    expect(data).to_be_hidden()
    # A different project's identical promise is never silently merged.
    check_reply(p, "本番環境は17時に復旧する見込みです。", text)
    click(result, "この連絡を引き受ける")
    click(p.locator("#confirm"), "引き受ける")
    click(panel, "この連絡を約束に残す")
    expect(modal).to_contain_text("同じ内容の未完了の約束があります")
    shot(p, "another-project", modal)
    click(modal, "別の約束として記録")
    queues(p, [0, 3, 0])
    click(panel, "記録を開く")
    click(p.locator(".record[open]"), "内容・連絡先を編集")
    editor = p.locator("#editor")
    editor.get_by_label("誰に", exact=True).fill("別案件の窓口")
    click(editor, "変更を記録")
    click(p, "返信チェック")
    expect(panel).to_contain_text("記録の内容が変わりました")
    expect(panel).not_to_contain_text("このタブに記録済み")
    # Accepting the requested work must never turn a refusal into a promise to call.
    case = CASES["C1"]
    check_reply(p, case["source"], case["reply"])
    click(result, "日付だけ直す")
    click(result, "この提出を引き受ける")
    click(p.locator("#confirm"), "引き受ける")
    expect(result).to_contain_text("引き受けると確認済み")
    expect(p.locator("#draft")).to_have_value("見積書は金曜に提出します。以後こちらから連絡しません。")
    click(panel, "この提出を約束に残す")
    expect(modal.get_by_label("引き受ける内容")).to_have_value("見積書は金曜に提出します。")
    click(modal, "このタブに記録")
    queues(p, [0, 4, 0])
    fit(p)
    isolated(p)


def save_with_draft(p, text, shot, stage):
    panel = p.locator("#data")
    expect(panel.locator(".selections input:checked")).to_have_count(1)
    expect(panel.locator(".body-options input:checked")).to_have_count(0)
    select = panel.locator(".draft-options").get_by_label("営業への下書き")
    select.check()
    panel.get_by_text("書き出す内容を確認", exact=True).click()
    preview = panel.locator(".preview")
    expect(preview).to_contain_text("kimeru-notebook")
    json_text = preview.text_content()
    panel.get_by_text("書き出す内容を確認", exact=True).click()
    panel.locator(".body-options").evaluate("el => el.scrollIntoView({block:'center'})")
    shot(p, stage, panel)
    data = save_file(p, "JSONを保存")
    assert json_text == data
    for secret in (NEWS, "金曜午前に公開予定。", "ヘルプ記事", "勉強会", "非選択", "受信原文Ｘ"):
        assert secret not in data
    row, = json.loads(data)["records"]
    assert [c["text"] for c in row["contacts"]] == ["", "", text]
    assert row["contacts"][0]["done"] and row["contacts"][0]["state"] == "sent"
    assert not row["contacts"][2]["done"] and row["contacts"][2]["state"] == "draft"
    assert not row["source"]
    assert all(not e.get("news") for e in row["history"])
    for e in row["history"]:
        if "before" in e:
            assert not e["before"]["source"] and not any(c["text"] for c in e["before"]["contacts"])
    click(panel, "JSONの保存を確認しました")
    panel.press("Escape")
    return data


def create_decision(p, shot):
    click(p, "決定の見直し")
    click(p, "架空の案件を試す")
    decision = p.locator("#comparison")
    sales = decision.get_by_label("営業への文案")
    sales.fill(NOTE)
    decision.get_by_label("判断の理由").fill(REASON)
    decision.get_by_label("別の下書きとして残す").check()
    click(decision, "決定と判断をこのタブに記録")
    expect(decision.locator(".review-status")).to_contain_text("このタブに記録済み")
    expect(decision.locator(".review-status")).not_to_contain_text("未記録")
    expect(p.locator("#selected-record")).to_contain_text("宛先 2件 ・ 連絡と下書き 3件")
    click(decision, "この1件をファイルに保存")
    panel = p.locator("#data")
    reduced = save_file(p, "JSONを保存")
    assert NOTE not in reduced and NEWS not in reduced and REASON in reduced
    click(panel, "JSONの保存を確認しました")
    expect(panel).to_contain_text("営業への下書き本文はこのタブのみ")
    panel.press("Escape")
    expect(p.locator("#save-status")).to_contain_text("営業への下書き本文はこのタブのみ")
    click(decision, "この1件をファイルに保存")
    panel.locator(".draft-options").get_by_label("営業への下書き").check()
    panel.get_by_text("Markdownを確認", exact=True).click()
    expect(panel.locator(".preview-md")).to_contain_text(NOTE)
    preview = panel.locator(".preview-md").text_content()
    markdown = save_file(p, "Markdownを書き出す")
    assert preview == markdown and NOTE in markdown and NEWS not in markdown and "ヘルプ記事" not in markdown
    panel.press("Escape")
    click(decision, "この1件をファイルに保存")
    return save_with_draft(p, NOTE, shot, "export"), reduced


def resume(p, data, shot):
    load_file(p, data)
    expect(p.locator("#data")).to_be_hidden()
    click(p, "記録を追加")
    modal = p.locator("#editor")
    modal.get_by_label("決定したこと").fill("勉強会の日程を調整する")
    modal.get_by_label("この決定を見直しの対象にする").check()
    click(modal, "このタブに記録")
    p.locator(".record[open] summary").first.click()
    records = p.locator("#record-list")
    expect(records).to_contain_text("確認中 1件 ／ 追跡中 全2件")
    expect(records.locator(".record > summary").first).to_contain_text("確認中")
    expect(records.locator(".resume-row")).to_contain_text(REASON)
    shot(p, "records", records)
    click(p, "返信チェック")
    expect(p.locator("#queues")).to_contain_text("確認中 1件 ／ 追跡中 全2件")
    queues(p, [2, 0, 0])
    shot(p, "queue", p.locator("#overview"))
    p.locator('[data-page="records"]').click()
    click(records, "判断を続ける")
    out = p.locator("#comparison")
    sales = out.get_by_label("営業への文案")
    expect(sales).to_have_value(NOTE)
    expect(out).to_contain_text(REASON)
    button = out.get_by_role("button", name="確認中の経過を追記")
    expect(button).to_be_disabled()
    out.get_by_label("判断の理由").fill(REASON)
    expect(button).to_be_disabled()
    out.get_by_label("判断の理由").fill(PROGRESS)
    sales.fill(EDITED)
    p.locator('[data-page="records"]').click()
    click(p.locator("#confirm"), "キャンセル")
    expect(sales).to_have_value(EDITED)
    p.fill("#news", "業務再開のための別の新着")
    expect(out).to_be_hidden()
    click(p, "入力を戻して編集を続ける")
    expect(sales).to_have_value(EDITED)
    out.locator(".advice-item").first.get_by_label("元の下書きを更新する").check()
    shot(p, "progress", out)
    button.click()
    expect(out).to_contain_text("経過をこのタブに追記しました")
    click(out, "この1件をファイルに保存")
    result = save_with_draft(p, EDITED, shot, "updated")
    assert NOTE not in result and PROGRESS in result and REASON in result
    assert sum(bool(h.get("progress")) for h in json.loads(result)["records"][0]["history"]) == 1
    return result


def read_again(p, updated):
    load_file(p, updated)
    listing = p.locator("#record-list")
    expect(listing).to_contain_text("確認中 1件 ／ 追跡中 全1件")
    expect(listing.locator(".resume-row")).to_contain_text(PROGRESS)
    click(listing, "判断を続ける")
    out = p.locator("#comparison")
    expect(out.get_by_label("営業への文案")).to_have_value(EDITED)
    out.get_by_text("これまでの経過", exact=True).click()
    expect(out).to_contain_text(REASON)
    out.get_by_label("判断の理由").fill(PROGRESS)
    out.locator(".advice-item").first.get_by_label("元の下書きを更新する").check()
    expect(out.get_by_role("button", name="確認中の経過を追記")).to_be_disabled()
    p.fill("#news", NEWS + "。")
    click(p, "見直す決定を探す")
    expect(out).to_contain_text("記録済み（確認中）")
    expect(out.locator(".review-result")).to_have_count(0)
    p.fill("#news", "QA環境の復旧は金曜午前に延期されます。")
    click(p, "見直す決定を探す")
    expect(out).to_contain_text("見直し候補")
    fit(p)


def check_legacy(tab, directory):
    for stem in ("sample-standard", "sample-with-text", "sample-promise"):
        p = tab()
        p.click("#files")
        p.set_input_files("#file-input", directory / (stem + ".json"))
        expect(p.locator(".record")).to_have_count(1)
        if stem == "sample-promise":
            queues(p, [0, 1, 0])
            p.click(".record > summary")
            click(p, "約束を完了にする")
            queues(p, [0, 0, 0])
        else:
            click(p.locator("#record-list"), "判断を続ける")
            sales = p.locator(".advice-item").first
            if stem == "sample-standard":
                expect(sales).to_contain_text("本文なし")
                expect(sales).to_contain_text("新しい例文")
                expect(sales.locator("textarea")).not_to_have_value(NOTE)
            else:
                expect(sales.locator("textarea")).to_have_value(NOTE)
                expect(p.locator("#news")).to_have_value(NEWS)
        fit(p)
        isolated(p)
        p.close()


def run(browser, args, width, height):
    # WebKit's network emulation blocks local file navigation and File.text()
    # as well. Intercept all non-document requests in every engine.
    offline = args.browser != "webkit"
    context = browser.new_context(viewport={"width":width, "height":height}, locale="ja-JP",
                                  timezone_id="Asia/Tokyo", offline=offline, accept_downloads=True)
    errors, requests = [], []
    context.on("request", lambda r: requests.append(r.url))
    context.route("**/*", lambda r: r.continue_() if r.request.url == FILE else r.abort())
    isolate_clipboard(context)
    context.add_init_script("""
      window.accidental = [];
      window.addEventListener('securitypolicyviolation', e=>window.accidental.push(e.violatedDirective));
    """)
    dest = args.screenshots
    if dest and args.browser == "webkit":
        # Playwright injects a style element on every WebKit screenshot, violating the app's CSP.
        print("Keeping WebKit CSP checks enabled. Use Chromium or Firefox for screenshots.")
        dest = None
    if dest:
        dest.mkdir(exist_ok=True, parents=True)

    def tab(day=12):
        p = context.new_page()
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        p.set_default_timeout(4500)
        p.clock.set_fixed_time(datetime(2030, 4, day, 1, tzinfo=timezone.utc))
        p.goto(FILE)
        assert p.url == FILE
        expect(p.locator("#draft")).to_be_empty()
        queues(p, [0, 0, 0])
        return p

    def shot(p, name, element):
        fit(p)
        if dest:
            element.screenshot(path=dest/f"{name}-{width}.png", caret="initial")

    try:
        p = tab(11)
        for word in ("端末内のみ", "自動保存なし"):
            expect(p.locator(".privacy")).to_contain_text(word)
        expect(p.locator(".privacy")).to_be_in_viewport()
        expect(p.locator("#check")).to_be_in_viewport()
        if args.browser == "chromium":
            compose_japanese(p)
        probes(p, shot)
        promise = corrections(p, shot)
        p.reload()
        assert p.url == FILE
        expect(p.locator("#draft")).to_be_empty()
        queues(p, [0, 0, 0])
        p.close()
        p = tab(11)
        independent_promises(p, shot)
        p.close()
        p = tab(11)
        separate_work_items(p, shot)
        p.close()
        p = tab(11)
        manual_revisions(p, shot, args.browser)
        p.close()
        p = tab(11)
        data, reduced = create_decision(p, shot)
        p.close()
        p = tab()
        load_file(p, reduced)
        click(p.locator("#record-list"), "判断を続ける")
        expect(p.locator(".advice-item").first).to_contain_text("本文なし")
        p.close()
        p = tab()
        load_file(p, promise)
        queues(p, [0, 1, 0])
        p.close()
        p = tab()
        updated = resume(p, data, shot)
        p.close()
        p = tab(13)
        read_again(p, updated)
        isolated(p)
        p.close()
        if args.legacy_dir:
            check_legacy(tab, args.legacy_dir)
        # Firefox does not emit a request event for file: navigations.
        assert not set(requests) - {FILE}, requests
        assert not errors, errors
        print(f"{args.browser} {browser.version} {width}x{height} file: offline={offline} | probes=11 | "
              f"apply/undo/copy/2-step task/JSON/Markdown/reopen/progress=PASS | "
              f"legacy={3 if args.legacy_dir else 0} | requests={len(requests)} file only | errors=0", flush=True)
    except Exception:
        print(f"{width} errors={errors}", flush=True)
        if dest and context.pages:
            context.pages[-1].screenshot(path=dest/f"failure-{width}.png", full_page=True, caret="initial")
        raise
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--legacy-dir", type=Path)
    parser.add_argument("--browser", default="chromium", choices=("chromium", "firefox", "webkit"))
    parser.add_argument("--executable", type=Path)
    args = parser.parse_args()
    env = {k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","HOME","USERPROFILE",
           "LOCALAPPDATA","APPDATA","TEMP","TMP","TMPDIR","COMSPEC","SYSTEMDRIVE","DISPLAY","XDG_RUNTIME_DIR"}}
    with sync_playwright() as driver:
        browser = getattr(driver, args.browser).launch(executable_path=args.executable,env=env)
        try:
            for width, height in [(1280, 900), (390, 844), (320, 720)]:
                run(browser, args, width, height)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
