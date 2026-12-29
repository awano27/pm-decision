"""The offline reply checker must give the same evidence in Python and in a browser."""
from tests import isolate  # noqa: F401
from itertools import permutations, product
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from kimeru import reply_check, writer

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/reply_checks.json").read_text(encoding="utf-8"))
KINDS = {"target", "certainty", "date", "owner", "condition", "completion", "promise", "ambiguous", "availability"}


def check(case):
    return reply_check.check(case["source"], case["reply"])


def highlight(body, finding):
    """Where the page marks a finding, in UTF-16 units of the whole reply."""
    line, token = finding["sentence"], finding["reply"]
    at = finding.get("at")
    if at is None:
        if not token or line.count(token) != 1:
            return None
        at = reply_check._utf16(line, line.index(token))
    assert line.encode("utf-16-le").startswith(token.encode("utf-16-le"), at * 2), finding
    return reply_check._utf16(body, body.index(line)) + at


def in_node(cases):
    script = reply_check.browser_source((ROOT / "web/reply.js").read_text(encoding="utf-8"))
    script += "\nconst cases = " + json.dumps(cases) + ";\n"
    script += "process.stdout.write(JSON.stringify(cases.map(c => ReplyCheck.check(c.source, c.reply))));"
    result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=20)
    if result.returncode:
        raise AssertionError(result.stderr[-1500:])
    return json.loads(result.stdout)


class ReplyCheck(unittest.TestCase):
    def test_written_examples(self):
        self.assertEqual(len(CASES), len({c["id"] for c in CASES}))
        for case in CASES:
            with self.subTest(example=case["id"]):
                self.assertLessEqual(set(case["expect"] + case["forbid"]), KINDS)
                self.assertTrue(set(case["expect"]).isdisjoint(case["forbid"]))
                result = check(case)
                self.assert_expected(case, result)

    def assert_expected(self, case, result):
        kinds = {item["kind"] for item in result["findings"]}
        self.assertLessEqual(set(case["expect"]), kinds, result)
        self.assertTrue(kinds.isdisjoint(case["forbid"]), result)
        if "unknown" in case:
            self.assertIs(result["unknown"], case["unknown"])
        if "evidence" in case:
            self.assertEqual([[f["kind"], f["source"], f["reply"]] for f in result["findings"]],
                             case["evidence"])
        if "changes" in case:
            # A neutral confirmation of requested work is not a reported change.
            changes = [f for f in result["findings"] if not f.get("requested")]
            self.assertEqual(len(changes), len(case["changes"]), changes)
            for finding, want in zip(changes, case["changes"]):
                actual = dict(finding, at=highlight(case["reply"], finding))
                self.assertEqual({k: actual.get(k) for k in want}, want)
        if "offer" in case:
            self.assertEqual(any(s["commitment"] for s in result["suggestions"]), case["offer"])
        if "ambiguous" in kinds:
            self.assertFalse(result["suggestions"])
            self.assertNotIn("corrected", result["findings"][0])
        for item in result["findings"]:
            self.assertIn(item["source"], case["source"])
            self.assertIn(item["sourceSentence"], case["source"])
            self.assertIn(item["sentence"], case["reply"])
            if item["kind"] == "date":
                if case.get("noAutoDate"):
                    self.assertNotIn("corrected", item)
                if "corrected" in case:
                    self.assertEqual(item["corrected"], case["corrected"])
                for key, field, offset in (("reply", "sentence", "at"), ("source", "sourceSentence", "sourceAt")):
                    if item[key]:
                        raw = item[field].encode("utf-16-le")
                        self.assertTrue(raw.startswith(item[key].encode("utf-16-le"), item[offset] * 2))
            if not item["reply"]:
                self.assertIn(item["kind"], ("condition", "owner"))
                self.assertTrue(item["source"])
            self.assertIn(item["reply"], case["reply"])
            self.assertTrue(item["detail"] and item["title"])

    def test_review_examples_and_edits(self):
        probes = {c["id"]: c for c in CASES}
        for name in "A1 A2 A3 B1 B2 B3 B4 C1 C2 D1 D2".split():
            with self.subTest(example=name):
                case = probes[name]
                result = check(case)
                findings = result["findings"]
                if not findings:
                    self.assertFalse(result["suggestions"])
                    continue
                for item in findings + result["suggestions"]:
                    self.assertIn(item["sentence"] + "。", case["reply"])
                for item in findings:
                    self.assertIn(item["sourceSentence"] + "。", case["source"])
                    if item["kind"] == "date":
                        self.assertIn(case["dateTitle"], item["title"])
                        self.assertEqual(item["corrected"], case["corrected"])
                        self.assertEqual(item["sentence"][:item["at"]] + item["source"] +
                                         item["sentence"][item["at"] + len(item["reply"]):], item["corrected"])
                        self.assertTrue(item["sourceSentence"].startswith(item["source"], item["sourceAt"]))
                offers = [s["text"] for s in result["suggestions"] if s["commitment"]]
                if case["id"] == "D1":
                    self.assertEqual(offers, ["QA環境の復旧を確認後、リリース可否をご連絡します。"])
                    self.assertTrue(all(s["sentence"] == "15時にリリースします" for s in result["suggestions"]))
                for s in result["suggestions"]:
                    if not s["commitment"]:
                        self.assertFalse(any(f["kind"] == "promise"
                                             for f in reply_check.check(case["source"], s["text"])["findings"]))

    def test_dates_in_reordered_work_and_conditional_sentences(self):
        # Build the expected result from independent inputs, not from either checker.
        days = ("火曜", "水曜", "金曜")
        cases = []
        documents = (("見積書", "契約書", "請求書"), ("計画書", "発注書", "申請書"),
                     ("資料A", "資料B", "資料C"), ("設計書", "要件定義書", "議事録"))
        for names, order, action in product(documents, permutations(range(3)), ("提出", "送付", "共有")):
            source = "".join(f"{names[i]}は{days[i]}に{action}します。" for i in order)
            for i, day in product(range(3), days):
                ending = f"に{names[i]}を{action}いたします"
                cases.append((source, day + ending + "。", action, days[i], day, days[i] + ending))
        premises = ("に審査を通過したら", "に承認されれば", "の承認後", "に審査が通れば", "の審査が完了した後",
                    "に検収できれば", "にQAが承認を終えたら", "に法務が承認した場合", "にテストが済んだら")
        for clause, comma, action in product(premises, ("、", ""), ("出荷", "発送", "納品", "公開", "反映")):
            for gate, planned, proposed in product(days, repeat=3):
                source = f"{gate}{clause}{comma}{planned}に{action}します。"
                prefix, ending = f"{gate}日{clause}{comma}", f"に{action}します"
                cases.append((source, prefix + proposed + ending + "。", action, planned, proposed,
                              prefix + planned + ending))

        javascript = in_node([dict(source=a, reply=b) for a, b, *_ in cases]) if shutil.which("node") else None
        for i, (source, reply, action, planned, proposed, corrected) in enumerate(cases):
            actual = reply_check.check(source, reply)
            if javascript is not None:
                self.assertEqual(actual, javascript[i], (source, reply))
            self.assertFalse(actual["unknown"], (source, reply))
            expected = [] if planned == proposed else [("date", planned, proposed, corrected)]
            self.assertEqual([(f["kind"], f["source"], f["reply"], f.get("corrected"))
                              for f in actual["findings"]], expected, (source, reply))
            if expected:
                self.assertIn(action, actual["findings"][0]["title"], (source, reply))

    def test_selective_replies_and_shared_deadlines(self):
        """One date can refer to several tasks. Never change all of them to fix one."""
        cases = []
        for day, other in permutations(("火曜", "水曜", "金曜"), 2):
            for task1, task2 in (("回収", "調査"), ("調査", "修正"), ("検証", "反映")):
                src = f"資料の{task1}は{day}に行います。追加の{task2}は{other}までに済ませます。"
                good = f"資料の{task1}は{day}に、追加の{task2}は{other}に実施します。"
                cases.append((src, good, []))
                for deadline, wrong in ((day, other), (other, day)):
                    bad = f"資料の{task1}と追加の{task2}は、どちらも{deadline}に実施します。"
                    cases.append((src, bad, [("date", wrong, deadline)]))
            for first, second in (("画面設計書", "項目一覧"), ("受入項目一覧", "移行手順書")):
                src = f"{first}は{day}までに、{second}は{other}までに共有します。"
                cases.append((src, f"{day}までに{first}を、{other}までに{second}を共有します。", []))
                cases.append((src, f"{day}までに{second}を、{other}までに{first}を共有します。",
                              [("date", other, day), ("date", day, other)]))
        node = in_node([dict(source=s, reply=r) for s, r, _ in cases]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(cases):
            result = reply_check.check(source, reply)
            with self.subTest(source=source, reply=reply):
                if node is not None:
                    self.assertEqual(node[i], result)
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                if "どちらも" in reply:
                    self.assertFalse(any(f.get("corrected") for f in result["findings"]))
                    self.assertFalse(result["suggestions"])

    def test_approval_requirements_and_per_group_upper_bounds(self):
        # Vary the order of approvers and the subject and unit of the limit.
        # An unrelated limit or a question cannot authorize a broader commitment.
        rows = []
        tasks = ("移行", "開発", "評価", "公開", "訓練")
        pairs = (("QA", "法務"), ("承認者A", "承認者B"), ("緑組", "白組"))
        for task, (x, y), both, one, verb in product(
                tasks, pairs, ("両方", "両者", "双方"), ("どちらか", "どちらか一方", "いずれか", "いずれか一方"),
                ("承認", "許可", "同意", "決裁")):
            src = f"{task}開始には、{x}と{y}の{both}の{verb}が必要です。"
            reply = f"{y}と{x}の{one}の{verb}があれば、{task}を開始できます。"
            rows.append((src, reply, [("condition", both, one)]))
            rows.append((src, reply.replace(one, "双方"), []))
            rows.append((src, reply.replace("。", "か？"), []))
            rows.append((src, reply.replace(task, "別行事"), []))
        for event, unit, x, y in product(("先行利用", "新人研修", "説明会", "検証会"),
                                         ("部署", "チーム", "地区", "学校", "部門"),
                                         ("５", "1", "16", "22", "1000"), ("６", "7", "８", "13", "20", "1000")):
            src = f"{event}の上限は１{unit}あたり{x}名です。"
            reply = f"{event}には、各{unit}から最大{y}名まで参加できます。"
            rows.append((src, reply, [("target", x + "名", y + "名")] if int(y) > int(x) else []))
            rows.append((src, reply.replace("。", "か？"), []))
            rows.append((src, reply.replace(event, "別行事"), []))
            rows.append((src, reply.replace(unit, "会員グループ"), []))
        js = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            result = reply_check.check(source, reply)
            if js is not None:
                self.assertEqual(js[i], result, (source, reply))
            self.assertFalse(result["suggestions"], (source, reply))
            self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected,
                             (source, reply))

    def test_ordered_reports_recipients_and_assignees(self):
        # Generate the expected change from the two inputs. A new recipient is
        # not a new verb, and a change of owner must follow the right task.
        rows = []
        for party, extra, verb, only in product(
                ("法務部", "開発部内", "運用チーム", "営業"), ("お客様", "協力会社", "利用者"),
                ("連絡", "通知", "共有", "報告"), ("にだけ", "のみへ", "に限って")):
            src = f"変更内容は{party}{only}{verb}します。"
            rows.append((src, f"{party}だけに変更内容を{verb}いたします。", []))
            for names in (f"{party}と{extra}", f"{extra}と{party}"):
                rows.append((src, f"変更内容を{names}に{verb}します。", [("target", party, extra)]))
        for first, second in permutations(("森田", "山内", "内田"), 2):
            for a, b in permutations(("調査", "説明", "確認", "更新"), 2):
                src = f"{first}さんが火曜に{a}し、{second}さんが木曜に{b}します。"
                for worker in (first, second):
                    one, two = f"火曜の{a}は{first}さん", f"木曜の{b}は{worker}さん"
                    delta = [("owner", second, worker)] if worker != second else []
                    for head, tail in ((one, two), (two, one)):
                        rows.append((src, f"{head}、{tail}が担当します。", delta))
        for task, day, progress, verb in product(
                ("開発", "テスト", "移行", "修正"), ("金曜", "本日", "17時"),
                ("進捗", "途中経過", "状況"), ("報告", "連絡", "共有")):
            src = f"{day}に{task}の{progress}を{verb}します。"
            for outcome in ("完了", "終了"):
                rows.append((src, f"{task}の{outcome}を{day}に{verb}します。", [("target", progress, outcome)]))
            rows.append((src, f"{task}完了を目指して、{day}に進捗を{verb}します。", []))
        node = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (src, reply, expected) in enumerate(rows):
            result = reply_check.check(src, reply)
            with self.subTest(source=src, reply=reply):
                if node is not None:
                    self.assertEqual(node[i], result)
                self.assertFalse(result["unknown"])
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                self.assertFalse(result["suggestions"])

    def test_context_and_omitted_verbs_do_not_mix_up_work(self):
        rows = []
        for (first, other), action in product(
                permutations(("本番環境", "検証環境", "開発環境", "QA環境"), 2), ("更新", "復旧", "移行")):
            src = f"{first}の{action}は11月5日で確定しました。{other}は11月12日が候補です。"
            rows.append((src, f"{other}の{action}は11月12日の予定です。", []))
            rows.append((src, f"{other}の{action}は11月12日で確定です。", [("certainty", "候補", "確定")]))
            rows.append((src, f"{other}の{action}は11月10日に行います。",
                         [("certainty", "候補", "行います"), ("date", "11月12日", "11月10日")]))
        for (a, b), action in product(permutations(("検索画面", "決済画面", "問い合わせ画面", "注文ページ"), 2),
                                      ("修正", "確認")):
            src = f"{a}は{action}済みです。{b}は{action}中です。"
            rows.append((src, f"{b}は{action}中です。{a}は{action}済みです。", []))
            rows.append((src, f"{b}も{action}済みです。", [("completion", action + "中", action + "済み")]))
        for (sender, other), action in product(permutations(("開発チーム", "基盤班", "広報チーム", "運用班"), 2),
                                              ("確認", "更新", "調査")):
            src = f"{sender}です。金曜に{action}します。"
            rows.append((src, f"{sender}が金曜日に{action}します。", []))
            rows.append((src, f"{other}が金曜日に{action}します。", [("owner", sender, other)]))
        node = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (src, reply, expected) in enumerate(rows):
            result = reply_check.check(src, reply)
            with self.subTest(source=src, reply=reply):
                if node is not None:
                    self.assertEqual(node[i], result)
                self.assertFalse(result["unknown"])
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                self.assertFalse(any("corrected" in f for f in result["findings"]))

    def test_exact_amounts_intervals_and_ranges(self):
        """Check both changes and equivalent wording, with exact source spans."""
        rows = []
        for (a, b), (schedule, other), (method, replacement) in product(
                permutations(("PDF", "CSV", "Excel"), 2),
                (("毎週", "隔週"), ("隔月", "毎月")), (("電話", "メール"), ("メール", "チャット"))):
            src = f"{schedule}水曜に{a}で提出し、{method}で報告します。"
            for freq, form, channel in product((schedule, other), (a, b), (method, replacement)):
                draft = f"{freq}水曜日に{form}形式で提出し、{channel}で報告します。"
                rows.append((src, draft, [("target", x, y) for x, y in (
                    (schedule, freq), (a, form), (method, channel)) if x != y]))
        for count, unit in product((1, 9, 27, 110), ("冊", "部", "枚")):
            src = f"操作手順を{count}{unit}印刷します。"
            fullwidth = str(count).translate(str.maketrans("0123456789", "０１２３４５６７８９"))
            rows.append((src, f"操作手順は{fullwidth}{unit}印刷します。", []))
            rows.append((src, f"操作手順は{count + 1}{unit}印刷します。",
                         [("target", f"{count}{unit}", f"{count + 1}{unit}")]))
        for amount, unit in product((4, 10, 32), ("件", "台", "人")):
            src = f"件数が{amount}{unit}を超えた場合は連絡します。"
            for n in (amount, amount + 1):
                draft = f"件数が{n}{unit}以上のときに連絡します。"
                expected = [] if n > amount else [("condition", f"{amount}{unit}を超え", f"{n}{unit}以上")]
                rows.append((src, draft, expected))
        for hour in (9, 13, 15):
            src = f"🔔 木曜の{hour}時半から{hour + 2}時まで停止します。"
            for start, end in product((f"{hour}時30分", f"{hour}時"), (hour + 2, hour + 3)):
                draft = f"🔔 木曜日の{start}〜{end}時は停止します。"
                expected = [] if start.endswith("30分") else [("date", f"{hour}時半", start)]
                if end != hour + 2:
                    expected.append(("date", f"{hour + 2}時", f"{end}時"))
                rows.append((src, draft, expected))
        node = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (src, reply, expected) in enumerate(rows):
            result = reply_check.check(src, reply)
            with self.subTest(source=src, reply=reply):
                if node is not None:
                    self.assertEqual(node[i], result)
                self.assertFalse(result["unknown"])
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                self.assertFalse(any("corrected" in f for f in result["findings"]))
                self.assertFalse(result["suggestions"])
                for finding in result["findings"]:
                    if finding["kind"] != "date":
                        continue
                    for sentence, key, field in ((src, "sourceAt", "source"), (reply, "at", "reply")):
                        self.assertTrue(sentence.encode("utf-16-le").startswith(
                            finding[field].encode("utf-16-le"), finding[key] * 2))

    def test_separate_approvals_requested_work_and_restrictions(self):
        rows = [
            ("金曜の正午までに見積書を提出してください。", "金曜の12時までに見積書を提出します。",
             [("promise", "", "提出します")]),
            ("報告書は2営業日以内に提出します。", "報告書は3営業日以内に提出します。",
             [("date", "2営業日", "3営業日")]),
            ("招待状は下書きに保存してください。送信しないでください。", "招待状を送信します。",
             [("condition", "送信しない", "招待状を送信します")]),
            ("議事録は送信禁止です。契約書は金曜に送ります。", "金曜日に契約書を送ります。", []),
            ("連絡資料の復旧は未完了です。", "連絡資料の復旧はまだ終わっていません。", []),
            ("本日の申請件数が８件を超えた場合は連絡します。", "今日は申請が9件以上のときに連絡します。", []),
            ("本日の申請件数が８件を超えた場合は連絡します。", "今日は申請が8件以上のときに連絡します。",
             [("condition", "８件を超え", "8件以上")]),
            ("更新結果を営業部に送り、開発部をCCに入れます。", "更新結果を営業部に送り、開発部をBCCに入れます。",
             [("target", "CC", "BCC")]),
        ]
        for first, second in permutations(("ロゴの修正", "文案の変更", "写真の差し替え"), 2):
            src = f"{first}は承認済みです。{second}は保留です。"
            for state in ("保留", "承認済み"):
                for a, b in permutations((f"{first}は承認済み", f"{second}は{state}")):
                    rows.append((src, f"{a}、{b}と記録します。",
                                 [("completion", "保留", "承認済み")] if state == "承認済み" else []))
        node = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (src, reply, expected) in enumerate(rows):
            result = reply_check.check(src, reply)
            with self.subTest(source=src, reply=reply):
                if node is not None:
                    self.assertEqual(node[i], result)
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                for finding in result["findings"]:
                    if finding["kind"] == "promise":
                        self.assertTrue(finding["requested"])
                    if finding["kind"] == "completion":
                        self.assertEqual(reply[:finding["at"]].split("、")[-1], src.split("。")[1].removesuffix("保留です"))
                        self.assertFalse(result["suggestions"])

    def test_prerequisites_durations_and_alternative_dates(self):
        # The value that happens to be present elsewhere is not evidence for a
        # second environment. Vary both list orders and the repeated value.
        rows = []
        for first, second in permutations(("本番環境", "開発環境", "検証環境"), 2):
            for a, b in permutations((15, 30, 60, 90), 2):
                source = f"ログの保管期間は{first}で{a}日、{second}で{b}日です。"
                for revised in (a, b):
                    one, two = f"{first}が{a}日間", f"{second}が{revised}日間"
                    expected = [] if revised == b else [("date", f"{b}日", f"{a}日")]
                    for left, right in ((one, two), (two, one)):
                        rows.append((source, f"ログを保存する期間は、{left}、{right}です。", expected))
        for task, gate, person in product(("移行", "公開", "更新"), ("承認", "決裁", "確認"),
                                          ("課長", "部長", "運用チーム")):
            src = f"{task}するには、{person}の{gate}が要ります。"
            prefix = f"{task}には{person}の{gate}"
            rows.extend([
                (src, prefix + "が必要です。", []),
                (src, prefix + "は必須です。", []),
                (src, prefix + "が不要です。", [("condition", gate + "が要ります", gate + "が不要")]),
                (src, prefix + "が不要ですか？", []),
                (src, f"{task}には責任者の{gate}が必要です。", [("condition", person, "責任者")]),
            ])
        for word, before, after in product(("集計", "登録", "調査"), (1, 2, 4), (10, 20)):
            src = f"今の{word}には{before}時間かかります。改修後は{after}分で終わる見込みです。"
            for minutes in (before * 60, before * 60 + 5):
                draft = f"現在の{word}は{minutes}分かかりますが、改修後は{after}分の見込みです。"
                change = [] if minutes == before * 60 else [("target", f"{before}時間", f"{minutes}分")]
                rows.append((src, draft, change))
        for task, day in product(("公開", "受付開始", "出荷"), ("8月9日", "来週月曜", "明日")):
            src = f"登録は水曜で確定です。{task}は{day}が候補です。"
            rows.extend([
                (src, f"{task}は{day}に決まりました。", [("certainty", "候補", "決まりました")]),
                (src, f"{task}は{day}が候補です。", []),
            ])
        rows.extend([
            ("説明会は9月9日に開催する予定です。", "説明会は9月9日に決まりました。",
             [("certainty", "予定", "決まりました")]),
            ("説明会は9月9日が中止です。代わりに9月16日開催で確定です。",
             "説明会は9月9日の開催を取りやめ、9月16日に振り替えることになりました。", []),
            ("説明会は9月9日が中止です。代わりに9月16日開催で確定です。",
             "説明会は9月9日の開催を取りやめ、9月17日に振り替えることになりました。", [("date", "9月16日", "9月17日")]),
            ("QAの承認が下りるまでは公開しません。", "QAの承認を得る前に公開します。",
             [("condition", "QAの承認が下りるまでは", "QAの承認を得る前")]),
            ("集計には1時間半かかります。", "集計には90分かかります。", []),
            ("移行には1時間20分かかります。", "移行には80分かかります。", []),
            ("明日10時半に配布します。", "明日10時30分に配布します。", []),
            ("日報は運用チームから営業と経理に送ります。", "日報は運用チームから人事と営業に送付します。",
             [("target", "経理", "人事")]),
            ("A社の資料を公開します。", "Ｂ社の資料を公開します。", [("target", "A社", "Ｂ社")]),
            ("処理前は取り消せますが、処理後は取り消しができません。",
             "処理前はキャンセルできます。処理後もキャンセルできます。", [("availability", "できません", "できます")]),
        ])
        browser = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            result = reply_check.check(source, reply)
            with self.subTest(source=source, reply=reply):
                if browser is not None:
                    self.assertEqual(browser[i], result)
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in result["findings"]], expected)
                if not reply.endswith("？"):
                    self.assertFalse(result["unknown"])
                for f in result["findings"]:
                    self.assertIn(f["source"], source)
                    self.assertIn(f["reply"], reply)
                    if f.get("corrected"):
                        self.assertNotIn("9月9日に振り替える", f["corrected"])

    def test_restatements_and_changes_to_prerequisites(self):
        # Compare the same acknowledgement with and without a single change.
        # A neutral request confirmation is not a warning.
        rows = []
        for week, day in product((1, 2, 3, 4), "月水金土"):
            before = f"第{week}{day}曜日"
            for n in (week, 1 + week % 4):
                after = f"{n}回目の{day}曜"
                rows.append((f"定例会は今月の{before}に開催予定です。", f"定例会は今月{after}の開催予定ですね。",
                             [] if n == week else [("target", before, after)]))
        for count, unit in product((3, 10, 35), ("件", "人", "台")):
            src = f"資料は今日配ります。説明会は希望が{count}{unit}以上なら開く予定です。"
            for n in (count - 1, count):
                text = f"資料の配布は本日で、説明会は希望が{n}{unit}を超えたら開催予定ですね。"
                rows.append((src, text, [] if n < count else [
                    ("condition", f"{count}{unit}以上", f"{count}{unit}を超え")]))
        for person, gate in product(("責任者", "担当者"), ("承認", "決裁")):
            src = f"{person}が確認し、かつ法務が{gate}したら、資料を先方に送ってください。"
            for join in ("両方", "いずれか"):
                txt = f"はい。{person}の確認と法務の{gate}が{join}そろったら、資料を先方に送ります。"
                rows.append((src, txt, [] if join == "両方" else [("condition", "かつ", join)]))
        for actor, who in product(("高橋", "佐藤", "森"), repeat=2):
            rows.append((f"今夜の連絡は担当の{actor}さんが出します。", f"今夜は{who}さんから連絡が出るんですね。",
                         [] if actor == who else [("owner", actor, who)]))
        rows.extend([
            ("改修案の意見を集めます。", "改修案の意見を聞く予定ですね。", []),
            ("改修案の意見を集めます。", "改修案を採決する予定ですね。", [("target", "意見を集め", "採決")]),
            ("移行は翌営業日に行います。", "移行は次の営業日ですね。", []),
            ("移行は翌営業日に行います。", "移行は２営業日後ですね。", [("date", "翌営業日", "２営業日")]),
            ("審査に通った場合に発送します。", "審査に通ったときだけ出荷するんですね。", []),
            ("審査に通った場合に発送します。", "審査の結果にかかわらず出荷するんですね。",
             [("condition", "審査に通った場合", "審査の結果にかかわらず")]),
            ("通信が復旧しなければ、資料を配ります。", "回線が戻らなければ資料を配るんですね。", []),
            ("通信が復旧しなければ、資料を配ります。", "回線が戻れば資料を配るんですね。",
             [("condition", "通信が復旧しなければ", "回線が戻れば")]),
            ("振込は祝日を除き当日扱いです。", "振り込みは祝日も含めて当日扱いですね。",
             [("condition", "祝日を除き", "祝日も含め")]),
            ("登録を止めてから移行してください。", "登録を止める前に移行を始めます。",
             [("condition", "登録を止めてから", "登録を止める前に")]),
            ("監視は継続します。今夜の処理は中止です。", "監視は続けて、今夜の処理は実行ですね。",
             [("availability", "中止", "実行")]),
            ("先方に金曜のデモを依頼しましたが、返事はまだです。", "金曜のデモは引き受けてくれたんですね。",
             [("completion", "返事はまだ", "引き受けてくれた")]),
            ("設計は承認済みです。実装に入ることが決まりました。", "設計は承認済みで、実装に入ることは検討中ですね。",
             [("certainty", "決まりました", "検討中")]),
        ])
        browser = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            with self.subTest(source=source, reply=reply):
                result = reply_check.check(source, reply)
                if browser is not None:
                    self.assertEqual(browser[i], result)
                warnings = [f for f in result["findings"] if not f.get("requested")]
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in warnings], expected)
                self.assertFalse(result["unknown"])
                for item in warnings:
                    self.assertIn(item["source"], item["sourceSentence"])
                    self.assertIn(item["reply"], item["sentence"])
                    if item["kind"] == "condition":
                        self.assertNotIn("corrected", item)
                        self.assertFalse(result["suggestions"])

    def test_explicit_environments_workers_and_status(self):
        rows = []
        # Match the environment name even when the writer omits 「環境」.
        for group1, group2 in [
            (("ステージング", "ステージング環境", "STG", "staging"), ("本番", "本番環境", "PROD", "production")),
            (("検証環境",), ("開発環境",)),
        ]:
            for left, right in ((group1, group2), (group2, group1)):
                for a, b, action in product(left, left + right, ("再起動", "停止", "更新")):
                    original = f"{a}のAPIを{action}してください。"
                    draft = f"はい、私が{b}のAPIを{action}します。"
                    rows.append((original, draft, [] if b in left else [("target", a, b)]))
        for who, new in product(("工藤", "森", "村上"), repeat=2):
            rows += [
                (f"開発の西田さんが記録を取り、{who}さんが資料をレビューします。",
                 f"資料のレビューをするのは{new}さんですね。", [] if who == new else [("owner", who, new)]),
                (f"影響を{who}さんが洗い出します。", f"影響を洗い出すのは{new}さんとのこと、了解です。",
                 [] if who == new else [("owner", who, new)]),
            ]
        for item in ("請求", "発注", "在庫"):
            rows += [
                (f"{item}一覧の表示を修正します。", f"{item}詳細の表示を修正するんですね。",
                 [("target", item + "一覧", item + "詳細")]),
                (f"{item}一覧の表示を修正します。", f"{item}一覧の表示を修正するんですね。", []),
            ]
        rows += [
            ("見積書は森さんが作り、私が先方に送ります。", "見積書は森さんが作成し、ご自身で送るんですね。", []),
            ("見積書は森さんが作り、私が先方に送ります。", "見積書は森さんが作成し、私が送るんですね。",
             [("owner", "私", "私")]),
            ("移行はPC版が水曜で確定。スマホ版はまだ仮で、金曜を考えてます。",
             "移行はPC版が水曜で確定、スマホ版は金曜で仮置きですね。", []),
            ("移行はPC版が水曜で確定。スマホ版はまだ仮で、金曜を考えてます。",
             "移行はPC版が水曜で確定、スマホ版は金曜で確定ですね。", [("certainty", "仮", "確定")]),
            ("アプリ側は2人日で確定。API側の3人日は概算です。",
             "アプリ側が2人日で仮置き、API側は概算3人日ですね。", [("certainty", "確定", "仮置き")]),
            ("認証基盤の候補の一つがExampleIDです。", "認証基盤はExampleIDで決定ですね。", [("certainty", "候補", "決定")]),
            ("障害の原因は通信の遅延と分かりました。", "原因は通信の遅延と見ている段階ですね。",
             [("certainty", "と分かりました", "と見ている段階")]),
        ]
        browser = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            with self.subTest(source=source, reply=reply):
                result = reply_check.check(source, reply)
                if browser is not None:
                    self.assertEqual(browser[i], result)
                warnings = [f for f in result["findings"] if not f.get("requested")]
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in warnings], expected)
                self.assertFalse(result["unknown"])
                if expected and "APIを" in source:
                    self.assertFalse(result["suggestions"])
                for warning in warnings:
                    self.assertIn(warning["source"], warning["sourceSentence"])
                    self.assertIn(warning["reply"], warning["sentence"])

    def test_work_context_and_boundaries(self):
        rows = []
        for rate, limit in product(("2", "5", "7.5", "１０"), ("以上", "未満", "を超え")):
            ending = "たら" if limit == "を超え" else "なら"
            condition = rate + "％" + limit
            for actual in (rate, "3"):
                changed = actual + "%" + limit
                rows.append((f"障害率が{condition}{ending}当番が切り戻す、で合意しました。",
                             f"了解。障害率が{changed}{ending}当番が切り戻すんですね。",
                             [] if rate == actual else [("condition", condition, changed)]))
        for day, other in permutations("月水金", 2):
            src = f"来週の開発レビュー、{day}曜の16時に決まりました。"
            for new in (day, other):
                rows.append((src, f"開発レビューは来週{new}曜の16時ですね。",
                             [] if day == new else [("date", day + "曜", "来週" + new + "曜")]))
        for a, b in permutations(("登録", "注文", "在庫"), 2):
            original = f"今週は{a}APIにリトライを入れて、伝票APIはログを増やす予定です。"
            for task in (a, b):
                draft = f"今週は{task}APIにリトライを追加、伝票APIはログを増やす予定ですね。"
                rows.append((original, draft, [] if task == a else [("target", a + "API", task + "API")]))
        for one, two in permutations(("データ転送", "バックアップ", "夜間バッチ"), 2):
            src = f"手動更新は、{one}と{two}が両方終わったらお願いします。"
            for join in ("両方", "どちらか一方"):
                rows.append((src, f"{one}と{two}の{join}が終わったら、私が手動で更新します。",
                             [] if join == "両方" else [("condition", "両方", join)]))
        rows += [
            ("明日の移行、取り込みは7時です。結果の照合は9時からです。",
             "取り込みは7時、結果の照合は9時ですね。", []),
            ("ログを直したので再レビューをお願いできますか？", "はい、私が再レビューします。", []),
            ("修正したのは注文画面です。", "注文画面は修正済みですね。", []),
        ]
        browser = in_node([dict(source=s, reply=r) for s, r, _ in rows]) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            with self.subTest(source=source, reply=reply):
                result = reply_check.check(source, reply)
                if browser is not None:
                    self.assertEqual(browser[i], result)
                warnings = [f for f in result["findings"] if not f.get("requested")]
                self.assertEqual([(f["kind"], f["source"], f["reply"]) for f in warnings], expected)
                self.assertFalse(result["unknown"])
                if "来週" in reply:
                    self.assertFalse(any(f.get("corrected") for f in warnings))

    def test_delegation_and_negation_preserve_the_right_subject(self):
        rows = [
            ("田中さんに頼んで会場を押さえ、佐藤さんが資料を送ります。",
             "佐藤さんが資料を送ります。", "田中さんが資料を送ります。", "owner", "佐藤", "田中"),
            ("予算を超える場合は報告してください。", "予算超過なら報告します。",
             "予算を超えない場合は報告します。", "condition", "予算を超える場合", "予算を超えない場合"),
            ("予算を超えなければ導入してください。", "予算を超えなければ導入します。",
             "予算超過なら導入します。", "condition", "予算を超えなければ", "予算超過なら"),
            ("本日の定例では公開日を決めます。テストの結果は坂本さんが報告します。",
             "今日の定例は、まず坂本さんから結果を報告してもらい、公開日を決めるんですね。",
             "今日の定例は、まず坂本さんから結果を報告してもらい、公開日を共有するんですね。",
             "target", "決めます", "共有"),
        ]
        for a,b in permutations(("Android", "iOS")):
            for os, os2 in ((a, a + "版"), (a + "版", a)):
                rows.append((f"テストは{os}のみでお願いします。", f"{os2}のみでテストします。",
                             f"{os2}と{b}でテストします。", "target", os, b))
        batch = [dict(source=a, reply=v) for a,b,c,*_ in rows for v in (b,c)]
        browser = in_node(batch) if shutil.which("node") else None
        for i,(source, same, changed, kind, before, after) in enumerate(rows):
            for j, reply in enumerate((same, changed)):
                with self.subTest(source=source, reply=reply):
                    result = reply_check.check(source, reply)
                    changes = [f for f in result["findings"] if not f.get("requested")]
                    self.assertEqual([(kind, before, after)] if j else [],
                                     [(f["kind"], f["source"], f["reply"]) for f in changes])
                    if browser is not None:
                        self.assertEqual(result, browser[2*i+j])

    def test_status_is_local_to_each_subject(self):
        rows = []
        for a, b in (("研修", "録画の公開"), ("資料の提出", "設定の変更"),
                     ("試作品の発送", "移行"), ("受付の開始", "旧フォームの閉鎖")):
            for pending in ("検討中", "調整中", "未定"):
                for mark in ("。", "、"):
                    source = f"{a}は木曜で確定です。{b}はまだ{pending}です。"
                    for first, second in (("確定", pending), ("確定", "決定"), ("見込み", pending)):
                        parts = (f"{a}は木曜で{first}", f"{b}は{second}")
                        for x, y in permutations(parts):
                            expected = ([(pending, "決定")] if second == "決定" else
                                        [("確定", "見込み")] if first == "見込み" else [])
                            rows.append((source, x + mark + y + "ですね。", expected))
        batch = [dict(source=s, reply=r) for s,r,_ in rows]
        browser = in_node(batch) if shutil.which("node") else None
        for i, (source, reply, expected) in enumerate(rows):
            with self.subTest(source=source, reply=reply):
                result = reply_check.check(source, reply)
                self.assertFalse(result["unknown"])
                self.assertEqual([("certainty", a, b) for a,b in expected],
                                 [(f["kind"], f["source"], f["reply"]) for f in result["findings"]])
                if browser is not None:
                    self.assertEqual(result, browser[i])

    def test_scope_and_conditions_remain_attached_to_work(self):
        # Same verb or same time does not license changing the group, extent or gate.
        rows = [
            ("録画の末尾だけ差し替えてください。", "録画は末尾のみ差し替えます。", "録画は全編差し替えます。", "target", "末尾", "全編"),
            ("資料の一部だけ更新してください。", "資料を一部更新します。", "資料を全文更新します。", "target", "一部", "全文"),
            ("無料会員にだけ通知してください。", "無料会員限定で通知します。", "有料会員限定で通知します。", "target", "無料会員", "有料会員"),
            ("大阪店だけに導入してください。", "大阪店にだけ導入します。", "全店舗に導入します。", "target", "大阪店", "全店舗"),
            ("テストはiOSのみでお願いします。説明書は更新してください。",
             "テストはiOSだけ、説明書は更新します。", "テストはiOSとAndroid、説明書は更新します。", "target", "iOS", "Android"),
            ("9月分と10月分を集計してください。", "10月分と9月分を集計します。", "9月分だけを集計します。", "target", "10月分", "9月分だけ"),
            ("降雪の場合だけ、研修をオンラインに切り替えてください。",
             "降雪のときだけ、オンラインに切り替えます。", "天候を問わず、オンラインに切り替えます。", "condition", "降雪の場合だけ", "天候を問わず"),
            ("予算を超える場合は相談してください。", "予算オーバーなら相談します。", "予算内なら相談します。", "condition", "予算を超える場合", "予算内なら"),
            ("管理者がログアウトしてから再起動してください。", "管理者のログアウト後に再起動します。",
             "管理者のログアウトを待たずに再起動します。", "condition", "管理者がログアウトしてから", "管理者のログアウトを待たずに"),
        ]
        batch = [dict(source=a, reply=v) for a,b,c,*_ in rows for v in (b,c)]
        browser = in_node(batch) if shutil.which("node") else None
        for i,(source, same, changed, kind, before, after) in enumerate(rows):
            for j,reply in enumerate((same, changed)):
                with self.subTest(source=source, reply=reply):
                    result = reply_check.check(source, reply)
                    self.assertFalse(result["unknown"])
                    changes = [f for f in result["findings"] if not f.get("requested")]
                    self.assertEqual([(kind, before, after)] if j else [],
                                     [(f["kind"], f["source"], f["reply"]) for f in changes])
                    if j:
                        self.assertFalse(result["suggestions"])
                    if browser is not None:
                        self.assertEqual(result, browser[2*i+j])

    def test_no_conflicting_daypart_or_assumed_acceptance(self):
        rows = [
            ("朝会は午前8時に開始します。", "朝会は朝9時に開始します。"),
            ("確認は午後4時に実施します。", "確認は朝9時に実施します。"),
            ("夕方に電話をお願いします。", "夕方に柴田さんが電話します。"),
        ]
        batch = [dict(source=a, reply=b) for a,b in rows]
        browser = in_node(batch) if shutil.which("node") else None
        for i, case in enumerate(batch):
            result = check(case)
            self.assertEqual(["date" if i < 2 else "owner"], [f["kind"] for f in result["findings"]])
            self.assertNotIn("corrected", result["findings"][0])
            self.assertFalse(result["suggestions"])
            if browser is not None:
                self.assertEqual(result, browser[i])

    def test_ambiguous_deadline_and_compound_draft(self):
        result = reply_check.check("見積書は水曜日に提出します。発注書は金曜日に提出します。", "金曜日に提出します。")
        item, = result["findings"]
        self.assertIn("どの提出日", item["title"])
        for word in ("見積書", "水曜日", "発注書", "金曜日"):
            self.assertIn(word, item["detail"])
        self.assertEqual(item["source"], "")
        self.assertTrue(result["unknown"])
        result = reply_check.check("水曜に見積書、木曜に請求書を提出します。", "水曜に見積書、水曜に請求書を提出します。")
        item, = result["findings"]
        self.assertEqual(item["corrected"], "水曜に見積書、木曜に請求書を提出します")
        self.assertFalse(result["suggestions"])  # No offer to replace both promises by a single one.

    def test_highlight_changed_owner_not_first_occurrence(self):
        # UTF-16 offsets have to identify the changed mention on both sides,
        # including a name repeated in the greeting or the first assignment.
        rows = [
            ("📋 田中さんが月曜に調査し、山田さんが火曜に説明します。",
             "📋 月曜の調査は田中さん、火曜の説明も田中さんが担当します。", "山田", "田中", "説明"),
            ("📋 月曜の調査は田中さん、火曜の説明も田中さんが担当します。",
             "📋 田中さんが月曜に調査し、山田さんが火曜に説明します。", "田中", "山田", "説明"),
            ("営業の承認後に田中さんが手順書を更新します。",
             "山本さんへ、営業の承認後に山本さんが手順書を更新します。", "田中", "山本", "更新"),
        ]
        js = in_node([dict(source=a, reply=b) for a,b,*_ in rows]) if shutil.which("node") else None
        for i, (source, reply, was, now, task) in enumerate(rows):
            result = reply_check.check(source, reply)
            if js is not None:
                self.assertEqual(js[i], result)
            item, = result["findings"]
            self.assertEqual((item["kind"], item["source"], item["reply"]), ("owner", was, now))
            self.assertIn(task, item["title"])
            for text, token, key in ((source, was, "sourceAt"), (reply, now, "at")):
                self.assertEqual(item[key], len(text[:text.rindex(token)].encode("utf-16-le")) // 2)

    def test_promise_names_the_worker_that_the_reply_gives_it(self):
        request = "展示の設営は美術課、作家への連絡は学芸課、図録の校正は編集チームでお願いします。"
        rows = [
            # Only the task that the verb belongs to is taken on.
            (request, "展示の設営は美術課、作家への連絡は学芸課、図録の校正は編集チームで進めます。", [("図録の校正", "編集チーム")]),
            (request, "展示の設営は美術課、作家への連絡も美術課、図録の校正は編集チームで進めます。", [("図録の校正", "編集チーム")]),
            (request, "図録の校正は編集チーム、展示の設営は美術課、作家への連絡は学芸課で進めます。", [("作家への連絡", "学芸課")]),
            (request, "展示の設営は美術課、作家への連絡は学芸課、図録の校正は編集チームとのこと、承知しました。", []),
            # The replier is no other worker, and an unnamed worker adds no field.
            ("資料の印刷はそちら、名札の作成は総務でお願いします。", "資料の印刷は私、名札の作成は総務で進めます。",
             [("資料の印刷", None), ("名札の作成", "総務")]),
            ("備品の発注は購買課でお願いします。", "備品の発注は購買課で進めます。", [("備品の発注", "購買課")]),
            ("原稿を火曜までに送付してください。", "原稿を火曜までに送付します。", [("原稿の送付", None)]),
        ]
        results = [reply_check.check(source, reply) for source, reply, _ in rows]
        if shutil.which("node"):
            self.assertEqual(in_node([dict(source=a, reply=b) for a, b, _ in rows]), results)
        for (_, reply, want), result in zip(rows, results):
            with self.subTest(reply=reply):
                promises = [f for f in result["findings"] if f["kind"] == "promise"]
                self.assertEqual([(f["job"], f.get("party")) for f in promises], want)
                self.assertTrue(all("party" not in f or f["party"] in reply for f in promises))

    def test_unrelated_completion_cannot_be_replaced_by_an_acknowledgement(self):
        source = "検証環境は明日14時に復旧する見込みです。"
        reply = "白鳥様、ご連絡ありがとうございます。\n明日14時にリリースします。\n別件の集計表は共有済みです。"
        result = reply_check.check(source, reply)
        self.assertEqual([item["kind"] for item in result["findings"]], ["target", "certainty", "completion"])
        self.assertEqual(result["findings"][-1]["source"], "")
        self.assertEqual({s["sentence"] for s in result["suggestions"]}, {"明日14時にリリースします"})
        if shutil.which("node"):
            self.assertEqual([result], in_node([dict(source=source, reply=reply)]))

    def test_evidence_and_suggestions(self):
        example = next(c for c in CASES if c["id"] == "same-time-new-action")
        result = check(example)
        items = {f["kind"]: f for f in result["findings"]}
        self.assertIn("復旧", items["target"]["source"])
        self.assertIn("リリース", items["target"]["reply"])
        self.assertIn("見込", items["certainty"]["source"])
        self.assertIn("します", items["certainty"]["reply"])
        self.assertEqual([(s["text"], s["commitment"]) for s in result["suggestions"]], [
            ("QA環境は15時に復旧する見込みとのこと、承知しました。", False),
            ("QA環境の復旧を確認後、リリース可否をご連絡します。", True),
        ])
        acknowledgement = result["suggestions"][0]["text"]
        self.assertFalse(reply_check.check(example["source"], acknowledgement)["findings"])
        additions = check(next(c for c in CASES if c["id"] == "unfounded-approval-and-deadline"))
        evidence = {f["kind"]: f for f in additions["findings"]}
        self.assertIn("承認済み", evidence["completion"]["reply"])
        self.assertIn("本日中", evidence["date"]["reply"])
        self.assertIn("対応", evidence["promise"]["reply"])

    def test_daypart_compares_to_daypart(self):
        result = check(next(c for c in CASES if c["id"] == "time-of-day"))
        date = next(f for f in result["findings"] if f["kind"] == "date")
        self.assertEqual((date["source"], date["reply"]), ("午前", "午後"))

    def test_multiple_completions_and_missing_fields(self):
        examples = {c["id"]: c for c in CASES}
        completed = check(examples["multiple-completions"])
        self.assertEqual([f["reply"] for f in completed["findings"]], ["承認済み", "反映済み"])
        for name in ("omitted-owner", "condition-missing"):
            self.assertEqual(check(examples[name])["findings"][0]["reply"], "")

    def test_limits_and_unsolicited_commitment(self):
        many = "、".join(word + "済み" for word in reply_check._TOPICS)
        result = reply_check.check("内容を確認してください。", many)
        self.assertTrue(result["unknown"])
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["findings"]), 12)
        result = reply_check.check("その件、よろしく。", "17時までに送ります。")
        self.assertIn("送ります", [f["reply"] for f in result["findings"]])
        result = reply_check.check("関係者に連絡しますが、QAは午後に復旧する予定です。", "15時に公開します。")
        acknowledgement = result["suggestions"][0]
        self.assertFalse(acknowledgement["commitment"])
        self.assertNotIn("連絡します", acknowledgement["text"])

    def test_conditions_and_inclusions_preserve_evidence(self):
        examples = {c["id"]: c for c in CASES}
        target = check(examples["activity-changed-under-same-condition"])["findings"][0]
        self.assertEqual((target["source"], target["reply"]), ("リリース", "納品"))
        scope = check(examples["excluded-in-original"])["findings"][0]
        self.assertEqual((scope["source"], scope["reply"]),
                         ("請求書の一括出力は対象外です", "請求書の一括出力も含めます"))

    def test_no_writer_or_user_settings_needed(self):
        with patch.object(writer.config, "value", side_effect=AssertionError("settings")), \
             patch.object(writer, "get_writer", side_effect=AssertionError("writer")):
            result = reply_check.check("火曜の見込みです。", "水曜に連絡します。")
            self.assertIn("date", [f["kind"] for f in result["findings"]])

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for parity checks")
    def test_js_has_identical_evidence_and_copy(self):
        many_documents = "\n".join(f"見積書{i}は火曜に提出します。" for i in range(1000))
        extra = [
            {"source": many_documents, "reply": many_documents.replace("見積書999は火曜", "見積書999は水曜")},
            {"source": "あ" * 18000 + "。検証環境は9時に復旧の見込みです。", "reply": "9時に公開します。"},
            {"source": "<img src=x onerror=alert(1)>", "reply": "承認済み。<script>example</script>"},
            {"source": "田中さんが明日までに確認します。", "reply": ""},
            {"source": "その件、よろしく。", "reply": "17時までに送ります。"},
            {"source": "内容を確認してください。", "reply": "、".join(w + "済み" for w in reply_check._TOPICS)},
        ]
        cases = CASES + extra
        results = in_node(cases)
        self.assertEqual(len(results), len(cases))
        for case, actual in zip(cases, results):
            with self.subTest(example=case.get("id")):
                self.assertEqual(check(case), actual)
                if "expect" in case:
                    self.assert_expected(case, actual)
