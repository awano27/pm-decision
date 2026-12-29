# 貢献のしかた

## コードを書かずに文例を届ける

架空の文を 1 組用意して、[Issues](https://github.com/awano27/pm-decision/issues) に下の 4 行を貼ってください。実際の会話、社名、人名、URL、番号、スクリーンショットは使わず、一から作った架空の状況にしてください。間違って指摘された言い換えや、見逃した条件も歓迎します。

```text
受け取った文章　青空案件の納品は水曜の見込みです。
返信案　水曜に納品します。
期待する指摘　見込みが確約になった
出してはいけない指摘　曜日や作業が変わった
```

指摘が要らない例は「期待する指摘　なし」とします。決定の見直しなら最初の 2 行に「過去の決定」「新しい情報」と書き、残りの 2 行に見直したい点と誤って扱ってほしくない点を書いてください。

メンテナーは [返信の共通例](tests/fixtures/reply_checks.json) または [前提の共通例](tests/fixtures/premise_checks.json) に追加します。返信の `expect` と `forbid` は、対象 `target`、確実性 `certainty`、日時 `date`、担当 `owner`、条件 `condition`、完了 `completion`、新しい引き受け `promise`、対応候補が複数ある場合の `ambiguous` で指定します。曖昧なら `unknown` も指定します。`evidence` は種類と変更前後の文字列、`corrected` は日時だけを直した一文、`offer` は連絡を引き受ける案の有無です。`changes` には、出てよい指摘をすべて順に書きます。`kind`、変更前後の語句 `source` と `reply`、返信全体での位置 `at`（UTF-16）を並べ、必要なら用件名 `job` と項目 `aspect` も指定します。依頼を引き受けるだけの中立な確認は含めません。`job` は受信文の側の用件名（なければ返信の側）、`aspect` は担当・日時・条件などの項目名です。どの用件か決めきれないときの結果（`ambiguous`）には、原文の候補の文が `candidates` に入ります。前提は `matched` と、原文・新着の抜粋（`premise`・`evidence`）や影響の説明に必要な語句（`impact`・`forbid`）で確認します。日時の変更を確かめる例は `change`（`subject`・`before`・`after`・`state`・`main`）で、決定に反映済みの新着は `applied` で指定します。

照合の規則は、特定のテスト文に合わせて作らないでください。同じ種類の文に広く効く形にし、誤って指摘してほしくない例も一緒に足してください。

## オフライン版を変更する

配布物は [Kimeru.html](Kimeru.html) です。編集するのは [web/](web) と比較用の Python モジュールです。生成に Python 3.10 以上を使います。利用者にビルドは不要です。

```bash
python tools/build_offline.py
python tools/build_offline.py --check
python -m unittest -v tests.test_offline tests.test_reply_check tests.test_premise_check
python tools/verify_offline.py --screenshots out/offline-check
python tools/verify_workday.py --screenshots out/workday-check
```

Node.js がある場合は共通入力の Python・JavaScript 間の一致、修正範囲、記録の状態遷移、書き出し範囲も検証します。最後の 2 コマンドには Python 版 Playwright と対応する Chromium が必要です。`--browser firefox` または `--browser webkit` でも実行できます。テストは配布用 HTML を直接開き、外部通信を遮断・監視します。WebKit のオフライン設定はローカルファイルまで遮断するため、リクエストの遮断だけを使います。

コピーは既定でページ内のテスト用クリップボードを使います。OS のクリップボードを書き換えてよい使い捨て環境だけで `verify_offline.py --system-clipboard` を使ってください。`verify_workday.py` は日付を進めて別タブで再開します。UX 評価時の合成データが手元にある場合だけ、`--legacy-dir` に旧形式 3 ファイルの入ったフォルダを指定できます。業務データやレビュー用ファイルはリポジトリに含めません。[受入条件と試行手順](docs/offline-acceptance.md)

## 開発の流れ


```bash
python -m unittest -q          # 全テスト（Windows では PowerShell と画面操作のテストも走る。Linux ではそれらを飛ばす。CI は Windows 3.10〜3.12 と Linux 3.12）
python -m kimeru validate      # 判断グラフの検証
```

- 変更は小さく。判断グラフ（`graphs/`）を変えたら、`eval/` の評価も回してください（[eval/README.md](eval/README.md)）。動いた fixture は `python eval/golden.py` で確かめ、意図した変更なら `--write` で `eval/golden.json` を書き直してください。
- 判断の契約（Kev が返す形）、承認番号（`#N`）、「既定は記録のみ。有効にした種類（ADO のコメント。相手への返信は、既定では送らない。`execute` に `teams.reply` を入れ、`送る N` と返したときだけ 1 回送る）だけを実行する」と「通知の経路は、件数と番号だけを送る」は変えません。新しい種類を実行できるようにするときは、`kimeru/execute.py` の冪等キーと「実行中」の保存（途中で止まっても 2 回書かない）を、同じ試験で確かめてください。
- 文面の検査（`writer.unusable()` / `writer.unverified()`）を変えるときは、`tests/text_check_cases.py` に
  **ラベル付きの文例** を足してください（良い文例が拒否されない・悪い文例が通らないことを両方確かめます）。
- Teams の画面操作（`tools/*.ps1`）は、実際の Teams でしか確かめられません。識別ルール（どのチャットに書くか）を
  変える場合は、`tests/test_copilot_script.py` に「通ってはいけない名前」を足してください。

## 公開してはいけないもの

- 実際のメッセージ本文・社名・ユーザーのパス・Azure の ID・トークン
- Jev（TypeSafe）の性能数値（利用規約）。Kev の数値は公開して構いません
- 管理された PC の結果貼り付け（診断ファイル、`実行結果.txt`）をそのままコミットしない

## ライセンス

[LICENSE](LICENSE) に従います。
