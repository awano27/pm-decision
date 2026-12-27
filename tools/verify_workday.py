"""Regression scenarios for the standalone file, with no real messages or OS clipboard access.

Run with python tools/verify_workday.py. The optional --legacy-dir takes only the
three synthetic version-1 reference files used for the December 2026 review.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import build_offline
from verify_offline import (FILE, NEWS, OFFER, ROOT, SOURCE, click, fit, isolate_clipboard,
                            isolated, load_file, queues, save_file)

NOTE = "営業向けメモ　代替環境での実施可否を確認中です。"
REASON = "別環境の回答待ち"
PROGRESS = "代替環境は確保済み。テスト要員の返答待ち"
EDITED = "　営業向けメモ２\n代替環境を確保し、要員を確認中です。  "
DEMO = ("お疲れ様です。来週の顧客デモの件です。\nデモは火曜の14時からに決まりました。デモ環境の準備は開発チームでお願いします。"
        "配布資料の印刷は営業で対応します。\nなお、新機能の説明は15分以内に収めてください。")
DEMO_REPLY = ("お疲れ様です。\n来週のデモ、火曜14時からで承知しました。デモ環境は開発チームで準備し、配布資料の印刷も開発チームで対応します。"
              "新機能の説明は15分以内に収めます。\n引き続きよろしくお願いします。")
DEMO_MOVED = "デモは水曜の10時からに変更になりました。印刷は予定どおり営業で進めます。"
# Two unrelated jobs with the same shape: a reply with a wrong date, two promises, then a new date the next day.
ROUNDS = [
    dict(name="switch", source="お疲れ様です。月末の請求書発行システム切り替えの件です。\n切り替え作業は30日の21時から開始でお願いします。"
         "移行データの最終確認は経理チームが29日までに行います。利用者向けの案内メールはサポートチームから28日に送ります。\n"
         "なお、切り替え後に不具合が出た場合は、翌朝8時までに旧システムへ戻す判断をしてください。",
         reply="お疲れ様です。\n切り替え作業は30日の21時から開始します。移行データの最終確認は経理チームが29日までに行い、"
         "利用者向けの案内メールはサポートチームから29日に送る認識です。\n切り替え後に不具合が出た場合は、翌朝9時までに旧システムへ戻す判断をします。",
         first="切り替え作業は30日の21時から開始します。", second="切り替え後に不具合が出た場合は、翌朝8時までに旧システムへ戻す判断をします。",
         due="31日 8時", anchor="翌朝", to="経理担当", other="サポートチーム", subject="切り替え作業", before="30日21時", after="31日22時",
         news="切り替え作業の開始は31日の22時に延期になりました。データの最終確認は予定どおり経理チームが進めます。",
         decision="切り替え作業を31日の22時から開始する"),
    dict(name="stock", source="倉庫の棚卸しは4月18日の9時から開始でお願いします。在庫一覧は物流グループが4月16日までに用意します。\n"
         "差異が見つかった場合は、当日の17時までに本部へ報告してください。",
         reply="倉庫の棚卸しは4月19日の9時から開始します。差異が見つかった場合は、当日の18時までに本部へ報告します。",
         first="倉庫の棚卸しは4月18日の9時から開始します。", second="差異が見つかった場合は、当日の17時までに本部へ報告します。",
         due="4月18日 17時", anchor="当日", to="店舗運営部", other="物流グループ", subject="棚卸し", before="4月18日9時", after="4月20日13時",
         news="倉庫の棚卸しは4月20日の13時に変更になりました。在庫一覧は予定どおりです。",
         decision="倉庫の棚卸しは4月20日の13時から開始する"),
]
CASES = {c["id"]: c for c in json.loads((ROOT / "tests/fixtures/reply_checks.json").read_text(encoding="utf-8"))}


def check_reply(p, source, draft):
    p.fill("#source", source)
    p.fill("#draft", draft)
    p.locator("#draft").press("Control+Enter")
    expect(p.locator("#result")).to_be_focused()
    fit(p)


def listed(evidence, requested=()):
    """The order on screen: what changed, promises the original does not mention, requests taken on as asked."""
    rows = [(kind in requested, kind == "promise", before, after) for kind, before, after in evidence]
    return [(asked, before, after) for asked, _, before, after in sorted(rows, key=lambda row: row[:2])]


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
        rows = listed(case["evidence"], ("promise",) if key in ("C1", "C2") else ())
        for i, (requested, before, after) in enumerate(rows):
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
            for i, (_, before, after) in enumerate(listed(case["evidence"])):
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
            for i, (_, before, after) in enumerate(listed(case["evidence"])):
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
        for i, (_, before, after) in enumerate(listed(case["evidence"])):
            expect(issues.nth(i).locator(".delta span").first).to_have_text(before or "原文に根拠なし")
            expect(issues.nth(i).locator(".delta b")).to_have_text(after)
        expect(output.locator(".finding-group.change li").last).to_contain_text("集計表の送付日")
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
    click(result, "この一文を自分で直す")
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
    click(result, "この一文を自分で直す")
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
    out.locator(".advice-item").first.get_by_label("この文案で前の下書きを更新する").check()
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
    out.locator(".advice-item").first.get_by_label("この文案で前の下書きを更新する").check()
    expect(out.get_by_role("button", name="確認中の経過を追記")).to_be_disabled()
    p.fill("#news", NEWS + "。")
    click(p, "見直す決定を探す")
    expect(out).to_contain_text("記録済み（確認中）")
    expect(out.locator(".review-result")).to_have_count(0)
    p.fill("#news", "QA環境の復旧は金曜午前に延期されます。")
    click(p, "見直す決定を探す")
    expect(out).to_contain_text("見直し候補")
    fit(p)


def tall(p):
    """Controls are easy to touch on a narrow screen."""
    if p.viewport_size["width"] >= 760:
        return
    small = p.evaluate("""() => [...document.querySelectorAll('main button, main .result summary, dialog[open] button')]
      .filter(b => b.getClientRects().length && b.getBoundingClientRect().height < 43.9)
      .map(b => [b.textContent, b.getBoundingClientRect().height])""")
    assert not small, small


def settled_points(p, shot):
    """A repaired point is named as settled. A promise of one's own is a warning, not a changed fact."""
    result = p.locator("#result")
    changes, added = result.locator(".finding-group.change li"), result.locator(".finding-group.added li")
    settled = result.locator(".settled li")
    source = "検証環境への反映は完了しました。本番環境への反映は来週の予定です。"
    reply = "検証環境への反映は完了、本番環境への反映も完了とのこと、承知しました。関係者に共有します。"
    check_reply(p, source, reply)
    expect(changes).to_have_count(1)
    expect(changes).to_contain_text("本番環境への反映")
    expect(added).to_have_count(1)
    expect(added).to_contain_text("新しい約束があります")
    expect(added).to_contain_text("原文に根拠なし")
    expect(result.locator("h2")).to_have_text("受け取った文章から変わった点が1件あります")
    expect(result.locator(".finding-group.added h3")).to_have_text("原文にない約束（1件）")
    expect(result.locator(".also")).to_contain_text("原文にない約束が1件")
    expect(settled).to_have_count(0)
    assert (result.locator(".finding-group.change").bounding_box()["y"]
            < result.locator(".finding-group.added").bounding_box()["y"])
    if p.viewport_size["width"] < 760:
        expect(result.locator(".full-texts .pair")).to_be_hidden()
        expect(result.locator(".basis").first).to_be_visible()
        shot(p, "folded-texts", result)
        result.get_by_text("受け取った文章と返信案の全文を見比べる", exact=True).click()
    expect(result.locator(".pair").first).to_be_visible()
    tall(p)
    shot(p, "own-promise", result)
    click(changes, "返信欄で「完了」を選ぶ")
    expect(p.locator("#input-message")).to_contain_text("前後の助詞")
    p.keyboard.insert_text("来週の予定")
    fixed = reply[:reply.rindex("完了")] + "来週の予定" + reply[reply.rindex("完了") + 2:]
    expect(p.locator("#draft")).to_have_value(fixed)
    p.locator("#draft").press("Control+Enter")
    expect(settled).to_have_count(1)
    expect(settled).to_contain_text("本番環境への反映")
    expect(settled).to_contain_text("解消しました")
    expect(changes).to_have_count(0)
    expect(added).to_have_count(1)
    expect(result.locator("h2")).to_have_text("原文にない約束が1件あります")
    shot(p, "settled", result)
    click(p, "約束を確認する")
    expect(settled).to_have_count(1)
    # Another wrong person for the same task has not settled anything.
    check_reply(p, DEMO, DEMO_REPLY)
    expect(settled).to_have_count(0)
    p.fill("#draft", DEMO_REPLY.replace("印刷も開発チーム", "印刷は運用チーム"))
    p.locator("#draft").press("Control+Enter")
    expect(changes).to_contain_text("運用チーム")
    expect(settled).to_have_count(0)
    # A different original is a different conversation.
    check_reply(p, "資料は火曜に送ります。", "承知しました。")
    expect(settled).to_have_count(0)


def demo_day_one(p, shot):
    result, modal = p.locator("#result"), p.locator("#editor")
    check_reply(p, DEMO, DEMO_REPLY)
    change = result.locator(".finding-group.change li")
    expect(change).to_have_count(1)
    click(change, "返信欄で「開発チーム」を選ぶ")
    p.keyboard.insert_text("営業")
    reply = DEMO_REPLY.replace("印刷も開発チーム", "印刷は営業")
    p.fill("#draft", reply)
    p.locator("#draft").press("Control+Enter")
    expect(change).to_have_count(0)
    expect(result.locator(".settled")).to_contain_text("配布資料の印刷")
    expect(result.locator(".settled")).to_contain_text("担当")
    expect(result.locator(".finding-group.confirm li")).to_have_count(2)
    shot(p, "demo-settled", result)
    click(p, "修正前と比較・復元")
    compare = p.locator("#restore")
    compare.locator("select").select_option("0")
    assert compare.locator("p.preserve").all_text_contents() == [DEMO_REPLY, reply]
    expect(compare.locator("del")).to_have_text("印刷も開発チーム")
    expect(compare.locator("ins")).to_have_text("印刷は営業")
    shot(p, "marked-difference", compare)
    click(compare, "編集中の文を残す")
    # The two tasks found by the check are offered one by one, and none is recorded by itself.
    click(result, "決定・約束を記録")
    expect(modal).to_contain_text("返信案で引き受ける約束（2件）")
    expect(modal.locator("fieldset")).to_have_count(0)
    offers = modal.locator(".taken button")
    expect(offers).to_have_count(2)
    offers.first.click()
    expect(offers.first).to_be_disabled()
    click(modal.locator("fieldset"), "この欄を外す")
    expect(offers.first).to_be_enabled()
    for i, due in enumerate(["来週火曜14時のデモまで", "来週火曜14時のデモ当日"]):
        offers.nth(i).click()
        task = modal.locator("fieldset").last
        task.get_by_label("誰に").fill("営業")
        task.get_by_label("いつまでに").fill(due)
    whats = [modal.locator("fieldset").nth(i).get_by_label("何をするか").input_value() for i in range(2)]
    assert whats == ["デモ環境の準備", "新機能の説明は15分以内に収めます。"], whats
    click(modal, "約束を追加")
    task = modal.locator("fieldset").last
    task.get_by_label("何をするか").fill("議事録を配る")
    task.get_by_label("いつまでに").fill("木曜中")
    modal.get_by_label("案件名").fill("来週の顧客デモ")
    modal.get_by_label("決定したこと").fill("デモは火曜の14時から")
    modal.get_by_label("受け取った文章を根拠として残す").check()
    expect(modal).to_contain_text("保存のたびに改めて選びます")
    tall(p)
    modal.locator(".taken").first.scroll_into_view_if_needed()
    shot(p, "separate-promises", modal)
    click(modal, "このタブに記録")
    expect(p.locator("#record-filter")).to_contain_text("自分が返す約束 3")
    queues(p, [0, 3, 0])
    tall(p)
    click(p, "保存・読込")
    data = p.locator("#data")
    data.get_by_label("すべて選択").check()
    expect(data).to_contain_text("ファイルに入れるかは保存のたびに選びます")
    expect(data.get_by_label("受け取った原文")).not_to_be_checked()
    raw = save_file(p, "JSONを保存")
    assert DEMO not in raw
    return raw


def demo_day_two(p, raw, shot):
    load_file(p, raw)
    click(p, "決定の見直し")
    missing, out, modal = p.locator("#untracked"), p.locator("#comparison"), p.locator("#editor")
    expect(missing).to_contain_text("見直しの対象にしていない決定が1件あります")
    expect(p.locator("#target option")).to_have_count(1)
    shot(p, "not-tracked", p.locator("#review"))
    missing.get_by_role("button", name="見直しの対象にする　デモは火曜の14時から").click()
    expect(missing).to_be_hidden()
    expect(p.locator("#selected-record")).to_contain_text("デモは火曜の14時から")
    expect(p.locator("#selected-record")).to_contain_text("約束の相手（連絡先は未登録）　営業")
    for target in ("all", json.loads(raw)["records"][0]["id"]):
        p.locator("#target").select_option(target)
        for text in (DEMO_MOVED, "[PJ:来週の顧客デモ] " + DEMO_MOVED):
            p.fill("#news", text)
            click(p, "見直す決定を探す")
            expect(out.locator(".review-status")).to_contain_text("見直し候補")
            expect(out.locator(".changed mark")).to_contain_text("水曜の10時からに変更になりました")
    for text in ("定例は水曜の10時からに変更になりました。", "デモは火曜の14時からです。",
                 "検証環境は水曜の10時に復旧する見込みです。"):
        p.fill("#news", text)
        click(p, "見直す決定を探す")
        expect(out).to_contain_text("見直し候補は見つかりませんでした")
    p.fill("#news", DEMO_MOVED)
    click(p, "見直す決定を探す")
    # The person named in the promise is offered, never added or messaged by itself.
    expect(out.locator(".advice-item")).to_have_count(0)
    click(out, "営業を連絡先に加える")
    expect(modal.get_by_label("相手（必須）")).to_have_value("営業")
    expect(modal.get_by_label("送信状況")).to_have_value("draft")
    click(modal, "変更を記録")
    expect(out.locator(".advice-item")).to_have_count(1)
    click(out, "自分の決定・約束の日時も変える")
    expect(out.get_by_label("営業への文案")).to_be_visible()
    out.get_by_label("判断の理由").fill("営業からの連絡")
    tall(p)
    shot(p, "moved-demo", out)
    click(out, "この判断を記録")
    click(p.locator("#confirm"), "変更・延期を記録")
    expect(out.locator(".stale .line-item")).to_have_count(2)
    click(out, "新しい日時で決定を置き換える")
    modal.get_by_label("新しい決定").fill("デモは水曜の10時から")
    click(modal, "変更を記録")
    stale = p.locator(".record[open] .stale")
    expect(stale).to_contain_text("期限も見直してください（2件の約束）")
    expect(stale).to_contain_text("前の日時　火曜・14時")
    expect(stale).not_to_contain_text("議事録")
    expect(p.locator(".record[open]")).to_contain_text("期限　来週火曜14時のデモまで")
    tall(p)
    shot(p, "stale-deadlines", p.locator("#record-list"))
    stale.get_by_role("button", name="この約束を開いて直す").first.click()
    due = modal.get_by_label("いつまでに").first
    expect(due).to_be_focused()
    expect(due).to_have_value("来週火曜14時のデモまで")
    due.fill("来週水曜10時のデモまで")
    click(modal, "変更を記録")
    expect(stale).to_contain_text("期限も見直してください（1件の約束）")
    click(p, "返信チェック")
    expect(p.locator("#queues")).to_contain_text("期限を確認")
    p.locator('[data-page="records"]').click()
    p.locator(".record > summary").click()
    click(stale, "この日時のままでよい")
    expect(p.locator(".stale")).to_have_count(0)
    click(p, "保存・読込")
    p.locator("#data").get_by_label("すべて選択").check()
    row, = json.loads(save_file(p, "JSONを保存"))["records"]
    assert [t["due"] for t in row["promises"]] == ["来週水曜10時のデモまで", "来週火曜14時のデモ当日", "木曜中"]
    assert [t["to"] for t in row["promises"]] == ["営業", "営業", ""]
    assert row["contacts"][0]["state"] == "draft"
    assert row["status"] == "active" and row["tracked"]
    p.locator("#data").press("Escape")
    # A promise kept in another record counts only if it belongs to the same project.
    for project, what in (("来週の顧客デモ", "受付の手配"), ("別の案件", "定例の準備")):
        click(p, "記録を追加")
        modal.get_by_label("案件名").fill(project)
        click(modal, "約束を追加")
        modal.get_by_label("何をするか").fill(what)
        modal.get_by_label("いつまでに").fill("水曜の朝まで")
        click(modal, "このタブに記録")
    p.locator(".record", has_text="デモは水曜の10時から").locator("summary").first.click()
    p.get_by_role("button", name="決定を置き換える", exact=True).click()
    modal.get_by_label("新しい決定").fill("デモは木曜の10時から")
    click(modal, "変更を記録")
    expect(stale.locator(".line-item")).to_have_count(2)
    expect(stale).to_contain_text("受付の手配")
    expect(stale).not_to_contain_text("定例の準備")
    stale.locator(".line-item", has_text="受付の手配").get_by_role("button", name="この約束を開いて直す").click()
    expect(modal.get_by_label("何をするか")).to_have_value("受付の手配")
    expect(modal.get_by_label("いつまでに")).to_be_focused()
    modal.press("Escape")
    isolated(p)


def unchecked_edit(p, case, shot):
    """An edit hides the old positions, not the fact that other points are still open."""
    result, left, draft = p.locator("#result"), p.locator("#remaining"), p.locator("#draft")
    check_reply(p, case["source"], case["reply"])
    changes = result.locator(".finding-group.change > .findings > li")
    count, jobs = changes.count(), changes.locator(".job").all_text_contents()
    assert count >= 2 and jobs
    expect(left).to_be_empty()
    # The repair sits inside the point it belongs to.
    expect(changes.first.locator(".corrections")).to_be_visible()
    shot(p, case["name"] + "-checked", result)
    changes.first.get_by_role("button", name="を選ぶ").first.click()
    p.keyboard.insert_text("別の日")
    edited = draft.input_value()
    expect(result).to_be_hidden()
    for copied in (False, True):
        if copied:
            click(p, "返信案をコピー")
            assert p.evaluate("window.testClipboard") == edited
            expect(left).to_contain_text("コピーした返信案")
        expect(left).to_contain_text("確認がまだ")
        expect(left).to_contain_text("直す前の結果")
        expect(left).to_contain_text("変わった点%d件" % count)
        for job in jobs:
            expect(left).to_contain_text(job)
        tall(p)
    shot(p, case["name"] + "-unchecked", p.locator("#reply .editor"))
    click(left, "もう一度確認する")
    expect(result).to_be_visible()
    expect(left).to_be_empty()
    # Nothing is left to say after the inputs are cleared.
    draft.fill("")
    expect(left).to_be_empty()


def nothing_differs(p, shot):
    result, clear = p.locator("#result"), p.locator("#result .no-difference")
    for name, source, reply in [
        ("quote", "見積書の提出は金曜の午前中までにお願いします。金額は税抜きで記載してください。",
         "見積書は金曜の午前中までに提出します。金額は税抜きで記載します。"),
        ("minutes", "議事録は水曜までに共有してください。", "議事録は水曜までに共有します。"),
    ]:
        check_reply(p, source, reply)
        expect(clear).to_contain_text("ルールで比べられた範囲では、食い違いは見つかっていません")
        # The caution is part of the band, at the size of normal text, on the first screen.
        caution = clear.get_by_text("担当・条件・確度の言い換えは見逃すことがあります")
        expect(caution).to_contain_text("送信前に、担当・日時・条件を受け取った文章と見比べてください")
        expect(caution).to_be_in_viewport(ratio=1)
        assert float(caution.evaluate("e=>getComputedStyle(e).fontSize.replace('px','')")) >= 16
        expect(clear.locator("svg")).to_have_count(0)
        for claim in ("食い違う点は見つかりませんでした", "食い違いではありません", "確認した範囲"):
            expect(result).not_to_contain_text(claim)
        expect(result.locator(".finding-group.confirm")).to_contain_text("確かめた表示ではない")
        expect(result).to_contain_text("送信前に日時")
        asked = result.locator(".finding-group.confirm > .findings > li")
        assert asked.count()
        assert not any(c.isdigit() for c in asked.first.evaluate("li=>getComputedStyle(li,'::before').content"))
        for suggestion in result.locator(".suggestion").all():
            expect(suggestion).to_be_hidden()
        shot(p, name + "-no-difference", result)
        accept = result.get_by_role("button", name="を引き受ける").first
        accept.click()
        click(p.locator("#confirm"), "引き受ける")
        # The reply text did not change, so nothing may say that it did.
        expect(p.locator("#remaining")).to_be_empty()
        expect(p.locator("#commitment")).to_contain_text("引き受けると確認済み")
        expect(p.locator("#commitment")).not_to_contain_text("反映済み")
        expect(clear).to_be_visible()
        assert p.input_value("#draft") == reply
        check_reply(p, source, reply.replace("金曜", "木曜").replace("水曜", "木曜"))
        expect(clear).to_have_count(0)
    check_reply(p, "見積書は水曜日に提出します。発注書は金曜日に提出します。", "金曜日に提出します。")
    expect(clear).to_have_count(0)
    check_reply(p, "資料を拝見しました。", "資料を火曜に送ります。")
    expect(clear).to_have_count(0)


def settled_total(p):
    source = "見積書は火曜に送ってください。契約書は木曜に送ってください。"
    check_reply(p, source, "見積書は水曜に送ります。契約書は金曜に送ります。")
    check_reply(p, source, "見積書は火曜に送ります。契約書は金曜に送ります。")
    expect(p.locator(".settled li")).to_have_count(1)
    check_reply(p, source, "見積書は火曜に送ります。契約書は木曜に送ります。")
    expect(p.locator(".settled li")).to_have_count(1)
    expect(p.locator(".settled")).to_contain_text("合わせて2件")
    # A point that comes back is not settled any more.
    check_reply(p, source, "見積書は水曜に送ります。契約書は木曜に送ります。")
    expect(p.locator(".settled")).not_to_contain_text("2件")


def fill_promises(p, case, modal):
    for i, (what, due) in enumerate([(case["first"], None), (case["second"], case["due"])]):
        click(modal, "約束を追加")
        task = modal.locator(".subforms fieldset").last
        task.get_by_label("何をするか").fill(what)
        task.get_by_label("誰に").fill(case["to"])
        if due:
            task.get_by_label("いつまでに").fill(due)
        else:
            # The date in the sentence is offered, and entered only by choice.
            expect(task.get_by_label("いつまでに")).to_be_empty()
            expect(modal.locator(".gaps")).to_contain_text("期限未記入 1件")
            click(task, "文にある「" + case["before"] + "」を期限に入れる")
            expect(task.get_by_label("いつまでに")).to_have_value(case["before"])
    expect(modal.locator(".gaps")).to_be_empty()
    if p.viewport_size["width"] < 760:
        # Only the promise being written stays open on a narrow screen.
        first = modal.locator(".subforms fieldset").first
        expect(first.get_by_label("何をするか")).to_be_hidden()
        expect(first).to_contain_text(case["to"])
        expect(first).to_contain_text("期限　" + case["before"])
        tall(p)


def round_day_one(p, case, shot):
    """Promises kept on their own can be prepared for tomorrow's comparison, or not. Both files are returned."""
    modal, data, files = p.locator("#editor"), p.locator("#data"), []
    for copy_now in (True, False):
        p.fill("#source", case["source"])
        p.fill("#draft", case["first"] + case["second"])
        click(p, "決定・約束を記録")
        fill_promises(p, case, modal)
        modal.get_by_label("受け取った文章を根拠として残す").check()
        follow = modal.locator(".follow-up")
        expect(follow).to_contain_text("約束だけの記録は比べられません")
        if copy_now:
            follow.scroll_into_view_if_needed()
            shot(p, case["name"] + "-promises", modal)
            follow.get_by_role("button").click()
            assert case["first"][:-1] in modal.get_by_label("決定したこと").input_value()
            expect(modal.get_by_label("この決定を見直しの対象にする")).to_be_checked()
            expect(follow).to_be_hidden()
        click(modal, "このタブに記録")
        click(p, "保存・読込")
        data.get_by_label("すべて選択").check()
        data.get_by_label("受け取った原文").check()
        expect(p.locator("#save-status")).to_contain_text("未保存")
        files.append(save_file(p, "JSONを保存"))
        # Downloaded, but nobody has looked yet.
        expect(p.locator("#save-status")).not_to_contain_text("未保存")
        expect(p.locator("#save-status")).to_contain_text("ダウンロードを始めた")
        data.press("Escape")
        click(p.locator("#save-status"), "ファイルを確かめた")
        expect(p.locator("#save-status")).to_be_hidden()
        click(p, "保存・読込")
        click(data, "このタブの入力・記録を全消去")
        click(p.locator("#confirm"), "全消去する")
    row, = json.loads(files[1])["records"]
    assert not row["content"] and not row["tracked"]
    return files


def round_day_two(p, case, raw, shot):
    out, modal, confirm = p.locator("#comparison"), p.locator("#editor"), p.locator("#confirm")
    load_file(p, raw)
    click(p, "決定の見直し")
    if not json.loads(raw)["records"][0]["content"]:
        p.locator("#untracked").get_by_role("button", name="約束を写して見直しの対象にする").click()
        expect(p.locator("#untracked")).to_be_hidden()
    p.fill("#news", case["news"])
    click(p, "見直す決定を探す")
    moved = out.locator(".moved")
    for word in (case["subject"], case["before"], case["after"]):
        expect(moved).to_contain_text(word)
    expect(out.locator(".excerpt").first).to_contain_text(case["first"])
    # Others named in the original are candidates, and nobody is added by itself.
    expect(out.locator(".candidates")).to_contain_text("ほかに関係しそうな相手")
    expect(out.locator(".advice-item")).to_have_count(0)
    click(out, "自分の決定・約束の日時も変える")
    reason = out.get_by_label("判断の理由")
    reason.fill(case["to"] + "から変更の連絡があったため")
    for to in (case["to"], case["other"]):
        click(out, to + "を連絡先に加える")
        expect(modal.get_by_label("相手（必須）").last).to_have_value(to)
        click(modal, "変更を記録")
        expect(modal).to_be_hidden()
        expect(confirm).to_be_hidden()
        # The judgement and the reason survive adding a contact.
        expect(out.get_by_role("button", name="自分の決定・約束の日時も変える")).to_have_attribute("aria-pressed", "true")
        expect(reason).to_have_value(case["to"] + "から変更の連絡があったため")
    for to, told in ((case["to"], True), (case["other"], False)):
        text = out.get_by_label(to + "への文案").input_value()
        for word in (case["subject"], case["before"], case["after"]):
            assert word in text, text
        assert "お待ち" not in text and ("承知しました" in text) is told, text
    own = out.get_by_label(case["other"] + "への文案")
    own.fill(own.input_value() + "ご確認ください。")
    kept = own.input_value()
    out.locator(".advice-item").nth(1).get_by_label("この文案を下書きとして記録する").check()
    click(out, "連絡先を編集")
    click(modal, "変更を記録")
    expect(own).to_have_value(kept)
    expect(out.locator(".advice-item").nth(1).get_by_label("この文案を下書きとして記録する")).to_be_checked()
    tall(p)
    shot(p, case["name"] + "-moved", out)
    # Leaving names what would be lost.
    p.locator('[data-page="records"]').click()
    expect(confirm).to_contain_text("自分の決定・約束の日時も変える")
    expect(confirm).to_contain_text(case["other"])
    click(confirm, "キャンセル")
    click(out, "この判断を記録")
    click(confirm, "変更・延期を記録")
    stale = out.locator(".stale")
    expect(stale.locator(".line-item")).to_have_count(2)
    expect(stale).to_contain_text("一致")
    expect(stale).to_contain_text(case["anchor"])
    shot(p, case["name"] + "-affected", out)
    click(out, "新しい日時で決定を置き換える")
    assert modal.evaluate("m=>m.scrollTop") == 0
    expect(modal).to_contain_text("受け取った文章は今の内容から外れ")
    modal.get_by_label("新しい決定").fill(case["decision"])
    shot(p, case["name"] + "-replace", modal)
    click(modal, "変更を記録")
    record = p.locator(".record[open]")
    # The promise that only follows from the date is still listed after the replacement.
    expect(record.locator(".stale .line-item")).to_have_count(2)
    # A contact without a text can get one later, with the same facts.
    click(record, "変更の連絡文を作る")
    body = modal.get_by_label("連絡文", exact=True).first
    for word in (case["before"], case["after"], "承知しました"):
        assert word in body.input_value(), body.input_value()
    click(modal, "変更を記録")
    record.locator(".stale").get_by_role("button", name="この約束を開いて直す").last.click()
    task = modal.locator(".subforms fieldset").last
    task.get_by_label("何をするか").fill("差異や不具合が出たときの対応を決める")
    task.get_by_label("いつまでに").fill("変更後の日時に合わせて調整")
    click(modal, "変更を記録")
    expect(record.locator(".stale .line-item")).to_have_count(1)
    # The same news again: the decision has it.
    click(p, "決定の見直し")
    click(p, "見直す決定を探す")
    expect(out).to_contain_text("この変更は決定に反映済みです")
    expect(out.locator(".review-result")).to_have_count(0)
    shot(p, case["name"] + "-applied", out)
    # Saving asks about the texts that would be left out.
    click(p, "保存・読込")
    data = p.locator("#data")
    data.get_by_label("すべて選択").check()
    click(data, "JSONを保存")
    expect(confirm).to_contain_text("2件が入っていません")
    expect(confirm).to_contain_text(case["other"])
    shot(p, case["name"] + "-save", confirm)
    click(confirm, "キャンセル")
    without = save_file(p, "JSONを保存")
    data.locator(".body-options").evaluate("el=>el.scrollIntoView()")
    expect(data.locator(".body-options input:checked")).to_have_count(0)
    full = save_file(p, "JSONを保存", include=True)
    assert kept not in without and kept in full
    assert case["news"] not in full and case["source"] not in full.replace("\\n", "\n")
    data.press("Escape")
    return without, full, kept


def round_day_three(tab, without, full, kept, shot, name):
    for raw, present in ((without, False), (full, True)):
        p = tab(13)
        load_file(p, raw)
        p.locator(".record > summary").click()
        record = p.locator(".record[open]")
        if present:
            # The history may still say that earlier drafts were left out.
            current = record.evaluate("""r=>{ const c=r.cloneNode(true);
              c.querySelectorAll('details').forEach(d=>d.remove()); return c.textContent; }""")
            assert kept in current and "保存時に含めませんでした" not in current
        else:
            expect(record).to_contain_text("文案は保存時に含めませんでした")
        shot(p, name + ("-reopened" if present else "-reopened-without"), record)
        isolated(p)
        p.close()


def other_card_survives(p):
    """With two decisions under review, adding a contact to one keeps the input of the other."""
    out, modal = p.locator("#comparison"), p.locator("#editor")
    p.locator('[data-page="records"]').click()
    for project, content in (("東", "東館の内覧会は4月18日の10時から"), ("西", "西館の内覧会は4月18日の14時から")):
        click(p, "記録を追加")
        modal.get_by_label("案件名").fill(project)
        modal.get_by_label("決定したこと").fill(content)
        modal.get_by_label("この決定を見直しの対象にする").check()
        click(modal, "約束を追加")
        modal.get_by_label("何をするか").fill("受付の用意")
        modal.get_by_label("誰に").fill(project + "館の管理人")
        click(modal, "このタブに記録")
    click(p, "決定の見直し")
    p.locator("#target").select_option("all")
    p.fill("#news", "内覧会は4月19日の11時に延期になりました。")
    click(p, "見直す決定を探す")
    cards = out.locator(".review-result")
    expect(cards).to_have_count(2)
    for i in range(2):
        cards.nth(i).get_by_label("判断の理由").fill("理由%d" % i)
    cards.first.get_by_role("button", name="館の管理人を連絡先に加える").click()
    click(modal, "変更を記録")
    expect(cards.first.locator(".advice-item")).to_have_count(1)
    for i in range(2):
        expect(cards.nth(i).get_by_label("判断の理由")).to_have_value("理由%d" % i)


def linked_promises(p, case, shot):
    """The decision states one date only. Promises that depend on it in other words are listed too, with a reason."""
    out, modal, confirm = p.locator("#comparison"), p.locator("#editor"), p.locator("#confirm")
    p.locator('[data-page="records"]').click()

    def record(project, content, promises):
        click(p, "記録を追加")
        modal.get_by_label("案件名").fill(project)
        if content:
            modal.get_by_label("決定したこと").fill(content)
            modal.get_by_label("この決定を見直しの対象にする").check()
        for what, due in promises:
            click(modal, "約束を追加")
            task = modal.locator(".subforms fieldset").last
            task.get_by_label("何をするか").fill(what)
            task.get_by_label("いつまでに").fill(due)
        click(modal, "このタブに記録")

    record("甲", case["first"], [(case["second"].split("、")[1], ""), ("参加者の名簿を確定する", case["before"].split("日")[0] + "日")])
    record("甲", "", [("掲示物を張り替える", "来週中"), ("鍵を返却する", "")])
    record("乙", "", [("別の案件の資料を作る", case["before"])])
    click(p, "決定の見直し")
    p.fill("#news", case["news"])
    click(p, "見直す決定を探す")
    click(out, "自分の決定・約束の日時も変える")
    click(out, "この判断を記録")
    click(confirm, "変更・延期を記録")
    stale, related = out.locator(".stale"), out.locator(".related")
    expect(stale.locator(".line-item")).to_have_count(2)
    expect(stale).to_contain_text("「" + case["anchor"] + "」")
    expect(stale.locator(".line-item").filter(has_text="名簿")).to_contain_text("前の日時")
    expect(related.locator(".line-item")).to_have_count(2)
    expect(related).to_contain_text("影響がないか確認")
    expect(related.locator(".line-item").filter(has_text="掲示物")).to_contain_text("期限があります")
    expect(out).not_to_contain_text("別の案件")
    tall(p)
    shot(p, case["name"] + "-linked", out)
    # Nothing is rewritten, and an answer removes only the promise it is about.
    related.get_by_role("button", name="影響なし").first.click()
    expect(out.locator(".related .line-item")).to_have_count(1)
    expect(out.locator(".stale .line-item")).to_have_count(2)
    p.locator('[data-page="records"]').click()
    expect(p.locator("#record-list")).to_contain_text("来週中")


FAIR = dict(
    source="展示会の準備の件です。\nブースの設営は施設係、チラシの配布は広報、名札の印刷は制作班でお願いします。\n"
    "来場者名簿は8日の17時までに受付へ送ってください。名札の印刷は、受付の確認が終わってから始めてください。\n搬入は12日の10時からです。",
    reply="ブースの設営は施設係、チラシの配布は広報、名札の印刷は制作班で進めます。\n来場者名簿は8日の17時までに受付へ送ります。"
    "名札の印刷は、受付の確認が終わってから始めます。\n搬入は12日の10時からで承知しました。",
    news="搬入が11日の15時に変更になりました。来場者名簿の締め切りは変わりません。")


def compare_news(p, news):
    click(p, "決定の見直し")
    p.fill("#news", news)
    click(p, "見直す決定を探す")


def fair_day_one(p, shot, choose):
    """Fields and premises are offered from the texts, and entered only by choice."""
    modal = p.locator("#editor")
    check_reply(p, FAIR["source"], FAIR["reply"])
    click(p, "決定・約束を記録")
    modal.get_by_label("受け取った文章を根拠として残す").check()
    for what in ("来場者名簿を送る", "名札の印刷"):
        click(modal, "約束を追加")
        modal.get_by_label("何をするか").last.fill(what)
    group = modal.locator(".subforms fieldset").last
    group.get_by_label("誰が").fill("制作班")
    expect(group.get_by_label("条件")).to_be_empty()
    expect(modal.locator(".gaps")).to_contain_text("文にある条件が未記入 1件")
    group.get_by_role("button", name="を条件に入れる").first.click()
    expect(group.get_by_label("条件")).to_have_value("受付の確認が終わってから")
    expect(modal.locator(".gaps")).not_to_contain_text("条件が未記入")
    names = modal.locator(".subforms fieldset").first
    if not names.get_by_label("何をするか").is_visible():
        names.locator(".fold, summary, button").first.click()
    click(names, "文にある「受付」を宛先に入れる")
    names.get_by_role("button", name="を期限に入れる").first.click()
    expect(names.get_by_label("いつまでに")).to_have_value("8日17時")
    shot(p, "fair-fields", modal)
    click(modal, "約束を「決定したこと」に写して見直しの対象にする")
    offered = modal.locator(".facts-offer")
    expect(offered).to_contain_text("搬入は12日の10時から")
    expect(offered).not_to_contain_text("来場者名簿は8日")
    expect(modal.get_by_label("前提・条件")).to_be_empty()
    tall(p)
    shot(p, "fair-facts", modal)
    if choose:
        offered.get_by_role("button", name="前提に入れる").first.click()
        expect(modal.get_by_label("前提・条件")).to_have_value(re.compile("搬入は12日の10時から"))
        expect(offered).to_be_hidden()
    click(modal, "このタブに記録")
    overview = p.locator(".record > summary").first
    p.locator('[data-page="records"]').click()
    expect(overview).to_contain_text("条件　受付の確認が終わってから")
    click(p, "保存・読込")
    data = p.locator("#data")
    # The only record is already chosen.
    expect(data.locator(".picks input, input[type=checkbox]").first).to_be_checked()
    data.get_by_label("受け取った原文").check()
    return save_file(p, "JSONを保存")


def fair_day_two(tab, raws, shot):
    chosen, skipped = raws
    p = tab()
    load_file(p, skipped)
    compare_news(p, FAIR["news"])
    out = p.locator("#comparison")
    missing = out.locator(".missing-premise")
    expect(missing).to_contain_text("「搬入」は、この記録の決定・前提にありません")
    shot(p, "fair-missing", out)
    # The original was kept, so the earlier plan can be suggested for the person to confirm.
    expect(missing.locator("textarea")).to_have_value(re.compile("搬入は12日の10時から"))
    tall(p)
    click(missing, "前提に足して、もう一度比べる")
    expect(out.locator(".moved")).to_contain_text("搬入")
    expect(out.locator(".moved")).to_contain_text("11日15時")
    p.close()

    p = tab()
    out, modal, confirm = p.locator("#comparison"), p.locator("#editor"), p.locator("#confirm")
    load_file(p, chosen)
    compare_news(p, FAIR["news"])
    expect(out.locator(".moved")).to_contain_text("12日10時")
    candidates = out.locator(".candidates")
    for name, count in (("受付", 1), ("施設係", 1), ("広報", 1), ("制作班", 0)):
        expect(candidates.get_by_role("button", name=name + "を連絡先に加える")).to_have_count(count)
    click(out, "受付を連絡先に加える")
    click(modal, "変更を記録")
    click(out, "自分の決定・約束はそのまま")
    expect(out.locator(".choice-effect")).to_contain_text("見直しの対象のまま")
    text = out.get_by_label("受付への文案").input_value()
    received, own = text.split("維持します")[0].rsplit("。", 1)
    assert "11日15時" in received and "搬入" not in own and "来場者名簿" in text, text
    click(out, "自分の決定・約束の日時も変える")
    expect(out.locator(".choice-effect")).to_contain_text("見直し（追跡）を終えます")
    shot(p, "fair-choices", out)
    out.get_by_label("この文案を下書きとして記録する").check()
    click(out, "この判断を記録")
    click(confirm, "変更・延期を記録")
    expect(out).to_contain_text("下書きに記録済み・未送信")
    expect(out).not_to_contain_text("下書きは本文なし")
    # A date that did not move is no reason, and the news itself says that this promise stands.
    expect(out.locator(".stale")).to_have_count(0)
    expect(out.locator(".steady .line-item")).to_have_count(1)
    expect(out.locator(".steady")).to_contain_text("「来場者名簿の締め切り」は変わらないと書かれています")
    expect(out.locator(".related .line-item")).to_contain_text("名札の印刷")
    expect(out).not_to_contain_text("決定の前の日時と一致")
    expect(p.locator("#queues")).not_to_contain_text("期限を確認")
    if p.viewport_size["width"] < 760 and p.locator("#toast").is_visible():
        box = p.locator("#toast").bounding_box()
        assert box["y"] < p.viewport_size["height"] / 4, box
    shot(p, "fair-affected", out)
    # Nobody wrote a reason. The change is in the file all the same, without the pasted news.
    click(p, "保存・読込")
    raw = save_file(p, "JSONを保存", include=True)
    row, = json.loads(raw)["records"]
    entry = row["history"][-1] if row["history"][-1].get("key") else next(e for e in reversed(row["history"]) if e.get("key"))
    assert not entry["reason"] and not entry["news"] and FAIR["news"] not in raw
    assert [entry["change"][k] for k in ("subject", "before", "after")] == ["搬入", "12日10時", "11日15時"], entry
    assert entry["unchanged"] == ["来場者名簿の締め切り"]
    data = p.locator("#data")
    if not data.get_by_role("button", name="Markdownを書き出す", exact=True).is_visible():
        data.get_by_text("Markdownを確認", exact=True).click()
    markdown = save_file(p, "Markdownを書き出す", include=True)
    assert "12日10時 → 11日15時" in markdown
    expect(data).not_to_contain_text("本文 1件を含めません")
    expect(data).not_to_contain_text("保存を始めました　次に")
    shot(p, "fair-saved", data)
    p.close()

    p = tab(13)
    load_file(p, raw)
    expect(p.locator(".record > summary")).to_contain_text("変わったこと　搬入　12日10時 → 11日15時")
    p.locator(".record > summary").click()
    expect(p.locator(".record[open] .steady")).to_contain_text("来場者名簿")
    history = p.locator(".record[open] details", has_text="変更前の内容と判断履歴").last
    history.locator("summary").first.click()
    entry = history.locator(".event", has_text="理由は未記入です")
    expect(entry).to_contain_text("変わったこと　搬入　12日10時 → 11日15時")
    shot(p, "fair-reopened", p.locator(".record[open]"))
    isolated(p)
    p.close()


def tied_promise(p, shot):
    """A promise at the time that moved is listed for that reason, and no text says that it stands."""
    out, modal, confirm = p.locator("#comparison"), p.locator("#editor"), p.locator("#confirm")
    p.locator('[data-page="records"]').click()
    click(p, "記録を追加")
    modal.get_by_label("決定したこと").fill("監査の立ち会いは6月3日の14時から。報告書の初稿は6月10日に出す")
    modal.get_by_label("この決定を見直しの対象にする").check()
    for what, due in (("会議室を押さえる", "6月3日14時"), ("報告書の初稿を出す", "6月10日")):
        click(modal, "約束を追加")
        task = modal.locator(".subforms fieldset").last
        task.get_by_label("何をするか").fill(what)
        task.get_by_label("誰に").fill("監査室")
        task.get_by_label("いつまでに").fill(due)
    click(modal, "このタブに記録")
    compare_news(p, "監査の立ち会いは6月5日の9時に延期になりました。")
    click(out, "監査室を連絡先に加える")
    click(modal, "変更を記録")
    click(out, "自分の決定・約束はそのまま")
    expect(out.locator(".advice-item")).to_contain_text("文案は出していません")
    expect(out.get_by_label("監査室への文案")).to_be_empty()
    click(out, "自分の決定・約束の日時も変える")
    click(out, "この判断を記録")
    click(confirm, "変更・延期を記録")
    expect(out.locator(".stale .line-item")).to_have_count(1)
    expect(out.locator(".stale")).to_contain_text("会議室を押さえる")
    expect(out.locator(".stale")).to_contain_text("変わる前の日時（6月3日14時）と一致")
    expect(out.locator(".related")).to_contain_text("報告書の初稿")
    shot(p, "tied-promise", out)


def listed_owner(p):
    """A reply that lists who does what records the task it takes on, not the other workers' tasks."""
    check_reply(p, "受付の準備は総務、名札の作成は制作班でお願いします。名札は金曜までに届けてください。",
                "受付の準備は総務、名札の作成は制作班で進めます。名札は金曜までに届けます。")
    click(p, "決定・約束を記録")
    modal = p.locator("#editor")
    listed = modal.locator(".taken", has_text="名札の作成")
    expect(listed).to_have_count(1)
    expect(listed.locator("span.preserve")).to_have_text("名札の作成")
    expect(modal.locator(".taken span.preserve", has_text="受付の準備")).to_have_count(0)
    listed.get_by_role("button", name="約束に追加").click()
    expect(modal.get_by_label("誰が").last).to_have_value("制作班")
    expect(modal.get_by_label("何をするか").last).to_have_value("名札の作成")


def named_owner(browser, width, height):
    """A finding may name who does the work. The build is patched, because the check does not name anyone yet."""
    sys.path.insert(0, str(ROOT))  # the build reads its vocabulary from the package
    call = "ReplyCheck.check(a,b)"
    html = build_offline.render()
    assert html.count(call) == 1
    patched = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    script = patched.replace(call, "(r=>({...r,findings:r.findings.map(f=>f.kind === 'promise' && f.sentence.includes('名札')"
                             " ? {...f,party:'制作班'} : f)}))(ReplyCheck.check(a,b))")
    html = html.replace(build_offline._digest(patched), build_offline._digest(script)).replace(patched, script)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "patched.html"
        path.write_text(html, encoding="utf-8", newline="\n")
        context = browser.new_context(viewport={"width": width, "height": height}, locale="ja-JP")
        p = context.new_page()
        p.set_default_timeout(4500)
        p.goto(path.as_uri())
        check_reply(p, "名簿は木曜に送ってください。名札は金曜に送ってください。", "名簿は木曜に送ります。名札は金曜に送ります。")
        click(p, "決定・約束を記録")
        modal = p.locator("#editor")
        for name, owner in (("名簿", ""), ("名札", "制作班")):
            modal.locator(".taken", has_text=name).get_by_role("button", name="約束に追加").click()
            expect(modal.get_by_label("誰が").last).to_have_value(owner)
        context.close()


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
        settled_points(p, shot)
        isolated(p)
        p.close()
        p = tab(11)
        demo = demo_day_one(p, shot)
        p.close()
        p = tab()
        demo_day_two(p, demo, shot)
        p.close()
        p = tab(11)
        nothing_differs(p, shot)
        settled_total(p)
        isolated(p)
        p.close()
        for case in ROUNDS:
            p = tab(11)
            unchecked_edit(p, case, shot)
            p.close()
            p = tab(11)
            for raw in round_day_one(p, case, shot):
                q = tab()
                without, full, kept = round_day_two(q, case, raw, shot)
                isolated(q)
                q.close()
            p.close()
            round_day_three(tab, without, full, kept, shot, case["name"])
        for case in ROUNDS:
            p = tab(11)
            linked_promises(p, case, shot)
            isolated(p)
            p.close()
        raws = []
        for choose in (True, False):
            p = tab(11)
            raws.append(fair_day_one(p, shot, choose))
            p.close()
        fair_day_two(tab, raws, shot)
        p = tab(11)
        tied_promise(p, shot)
        isolated(p)
        p.close()
        named_owner(browser, width, height)
        p = tab(11)
        listed_owner(p)
        p.close()
        p = tab(11)
        other_card_survives(p)
        isolated(p)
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
