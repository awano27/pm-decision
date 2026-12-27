"""Retake the README screenshots of Kimeru.html with synthetic data only.

    python tools/readme_screens.py            # writes assets/readme/offline-*.png
    python tools/readme_screens.py --out DIR  # writes elsewhere

Needs the Playwright for Python package and Chromium. The page is opened from file:// while offline,
with a fixed clock, so the dates in the pictures do not move from one run to the next.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "Kimeru.html").as_uri()
NOTE = "営業向けメモ　代替環境での実施可否を確認中です。"
EDITED = "営業向けメモ２　代替環境を確保し、要員を確認中です。"
REASON = "別環境の回答待ち"
PROGRESS = "代替環境は確保済み。テスト要員の返答待ち"
DECISION = "説明会は4月16日に開催する"
PROMISES = (("案内状は4月9日までに送ります", "佐藤さん", "4月9日"),
            ("アンケートの集計は部長の承認後に営業へ共有します", "営業", ""))
MOVED = "説明会は4月23日に変更になりました。"


def click(scope, name):
    scope.get_by_role("button", name=name, exact=True).click()


def open_page(browser, width, height, day=11):
    context = browser.new_context(viewport={"width": width, "height": height}, locale="ja-JP",
                                  timezone_id="Asia/Tokyo", offline=True, accept_downloads=True)
    page = context.new_page()
    page.set_default_timeout(5000)
    page.clock.set_fixed_time(datetime(2030, 4, day, 1, tzinfo=timezone.utc))
    page.goto(PAGE)
    return page


def shot(page, target, path):
    expect(page.locator("#toast")).to_be_hidden(timeout=15000)
    target.screenshot(path=path, caret="initial", animations="disabled")
    print(path.name)


def save_json(page, folder, name):
    with page.expect_download() as download:
        click(page, "JSONを保存")
        # The dialog asks only when a draft would be left out.
        confirm = page.locator("#confirm")
        if confirm.is_visible():
            click(confirm, "含めずに保存")
    path = folder / name
    download.value.save_as(path)
    return path


def load_json(page, path):
    click(page, "保存・読込")
    page.locator('#data input[type="file"]').set_input_files(path)
    expect(page.locator("#data")).to_be_hidden()


def home_and_reply(browser, out):
    page = open_page(browser, 1366, 916)
    shot(page, page, out / "offline-home.png")
    click(page, "例で試す")
    shot(page, page.locator("#result"), out / "offline-reply.png")
    page.context.close()

    page = open_page(browser, 390, 844)
    click(page, "例で試す")
    shot(page, page.locator("#result"), out / "offline-mobile.png")
    page.context.close()


def review_records_export(browser, out, folder):
    # Day one: the sample case, one draft for sales, saved with that draft only.
    page = open_page(browser, 1366, 900)
    click(page, "決定の見直し")
    click(page, "架空の案件を試す")
    result = page.locator("#comparison")
    shot(page, result.locator(".review-result"), out / "offline-review.png")
    result.get_by_label("営業への文案").fill(NOTE)
    result.get_by_label("判断の理由").fill(REASON)
    result.get_by_label("別の下書きとして残す").check()
    click(result, "決定と判断をこのタブに記録")
    click(result, "この1件をファイルに保存")
    page.locator("#data .draft-options").get_by_label("営業への下書き").check()
    first = save_json(page, folder, "day1.json")
    page.context.close()

    # Day two: an unrelated tracked decision is added, then the open case is continued and saved again.
    page = open_page(browser, 1366, 900, day=12)
    load_json(page, first)
    page.locator('[data-page="records"]').click()
    click(page, "記録を追加")
    modal = page.locator("#editor")
    modal.get_by_label("決定したこと").fill("勉強会の日程を調整する")
    modal.get_by_label("この決定を見直しの対象にする").check()
    click(modal, "このタブに記録")
    page.locator(".record[open] summary").first.click()
    shot(page, page.locator("#record-list"), out / "offline-records.png")
    page.context.close()

    # Tall enough for the save dialog to show its heading and its last line together.
    page = open_page(browser, 1366, 1000, day=12)
    load_json(page, first)
    page.locator('[data-page="records"]').click()
    click(page, "判断を続ける")
    result = page.locator("#comparison")
    result.get_by_label("判断の理由").fill(PROGRESS)
    result.get_by_label("営業への文案").fill(EDITED)
    result.locator(".advice-item").first.get_by_label("この文案で前の下書きを更新する").check()
    click(result, "確認中の経過を追記")
    click(result, "この1件をファイルに保存")
    panel = page.locator("#data")
    panel.locator(".draft-options").get_by_label("営業への下書き").check()
    panel.locator(".body-options").evaluate("el => el.scrollIntoView({block:'center'})")
    shot(page, panel, out / "offline-export.png")
    page.context.close()


def promises_review(browser, out):
    # The walkthrough of the README: two promises on record, then the date of the meeting moves.
    page = open_page(browser, 1366, 900, day=12)
    page.locator('[data-page="records"]').click()
    click(page, "記録を追加")
    modal = page.locator("#editor")
    modal.get_by_label("決定したこと").fill(DECISION)
    modal.get_by_label("この決定を見直しの対象にする").check()
    for what, to, due in PROMISES:
        click(modal, "約束を追加")
        task = modal.locator(".subforms fieldset").last
        task.get_by_label("何をするか").fill(what)
        task.get_by_label("誰に").fill(to)
        task.get_by_label("いつまでに").fill(due)
    for _, to, _ in PROMISES:
        click(modal, "連絡先を追加")
        modal.get_by_label("相手（必須）").last.fill(to)
    click(modal, "このタブに記録")
    click(page, "決定の見直し")
    page.fill("#news", MOVED)
    click(page, "見直す決定を探す")
    result = page.locator("#comparison")
    result.locator(".choices button[value=postponed]").click()
    result.get_by_role("group", name="約束の判断　" + PROMISES[0][0]).get_by_role("button", name="そのまま").click()
    shot(page, result.locator(".review-result"), out / "offline-promises.png")
    page.context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "assets" / "readme")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p, TemporaryDirectory() as folder:
        browser = p.chromium.launch()
        home_and_reply(browser, out)
        review_records_export(browser, out, Path(folder))
        promises_review(browser, out)
        browser.close()


if __name__ == "__main__":
    main()
