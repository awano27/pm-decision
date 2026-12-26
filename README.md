# Kimeru

**「15時に復旧する見込み」を「15時にリリースします」と返信していませんか？**

顧客・営業・開発・QA の間で調整する PM や開発リーダー向けの返信チェックツールです。日時の取り違えや意図しない確約に気づいたら、その一文だけを修正できます。引き受けた連絡は、翌日の確認用に残せます。<br>
単体 HTML は **インストール・API キー・アカウント不要**。オフラインで動き、外部通信も自動保存もありません。

## すぐ試す

1. **[GitHub で Kimeru.html のコードを表示](Kimeru.html)** し、右上の **↓（Download raw file）** から保存します。手元の `Kimeru.html` をブラウザで開きます。**Code → Download ZIP** を使う場合は、展開したフォルダ直下の同じファイルを開きます。
2. **例で試す** を押します。架空の返信に「復旧 → リリース」と「見込み → リリースします」の 2 点が表示されます。
3. **この一文だけ差し替える** を押すと、挨拶と議事録の案内を残して、受領だけを伝える文に変わります。**自分の文で試す** で原文と返信案を貼り、**約束を確認する** を押してください。

日本語の表現をルールで照合します。指摘がなくても、宛先・日時・条件は確認してください。送るときはあなたがコピーして、普段のメールやチャットに貼り付けます。Kimeru からは送信せず、スマホには通知されません。

## 同じ15時でも、何を約束したかが違う

| | 実際の入出力例 |
|---|---|
| 受け取った文章 | QA環境は15時に**復旧**する**見込み**です。 |
| 返信案 | ご連絡ありがとうございます。15時に**リリースします**。議事録の保存先は共有フォルダーです。 |
| 確認点 | 対象が「復旧」から「リリース」に、見込みが確約に変わっています。 |
| 受領だけを伝える | QA環境は15時に復旧する見込みとのこと、承知しました。 |
| 連絡を引き受ける場合 | QA環境の復旧を確認後、リリース可否をご連絡します。 |

最後の案には「可否を連絡する」という約束が加わります。引き受けたら **この連絡を約束に残す → このタブに記録** で「自分が返す約束」に追加できます。15 時は復旧の見込みで、連絡の期限は空欄です。

<img src="./assets/readme/offline-reply.png" width="860" alt="原文と返信案の該当表現を並べ、対象と確実性の変化を示す。受領だけの案と、連絡を引き受ける案から選べる。">

**二つの期限も試せます。** 「見積書は火曜、契約書は金曜に送ります」に「火曜に見積書と契約書を送ります」と返信すると、契約書の前倒しを指摘します。このまま火曜を金曜に変えると、見積書まで遅れてしまいます。**自分で修正する** で、書類ごとに日付を分けてください。[初期画面](assets/readme/offline-home.png) ・ [スマホ幅の結果](assets/readme/offline-mobile.png)

### 翌日、前提が変わったら

**決定の見直し → 架空の案件を試す** で、水曜の QA 復旧が木曜夕方に延びる例を開けます。木曜に終日テストできるかを確かめてから、金曜の公開をどうするか自分で決めます。送信済みの営業には状況説明、サポートには未送信の下書きの保留が表示されます。[実際の画面](assets/readme/offline-review.png)

**今日**　結論が出なければ「確認中」を選び、判断の理由に「別環境の回答待ち」と記入します。営業への文案で「別の下書きとして残す」を選び、判断を記録します。**この1件をファイルに保存 → 営業への下書き → JSONを保存** と進めば、営業向けの文案だけを基本記録に加えられます。[保存する本文を選ぶ画面](assets/readme/offline-export.png)

**翌日**　**保存・読込** でその JSON を読み込みます。一覧の「確認中」から **判断を続ける** を押し、前の理由を見ながら **確認中の経過を追記** できます。変更を持ち越すときは、もう一度必要な下書きを選んで JSON を保存してください。[確認中の案件一覧](assets/readme/offline-records.png)

ファイルは平文です。原文・新着・下書き・過去の連絡文は毎回選んだものだけが入ります。決定・理由・約束などの基本欄に転記した内容は残ります。ファイル名の「下書き1件」や「基本のみ」が目印です。同じ記録を読み込むときは、置き換え前に「残らない分」を確認してください。[保存・復元の手順と照合の限界](docs/offline.md) ・ [架空の文例で改善に参加する](CONTRIBUTING.md)

### English quick start

Kimeru helps project leads spot commitments added to a Japanese reply and revisit decisions when assumptions change. On the [Kimeru.html code page](Kimeru.html), choose **Download raw file** and open the saved file in your browser. Try **例で試す**, or paste an incoming message and your draft and select **約束を確認する**. The interface and rules are in Japanese. No account, network connection, or installation is required. Use **保存・読込** to export selected records and drafts to a plain-text JSON file. Load that file to resume later.

## CLI と Teams で使う

Python 版では、Teams の相談・Azure DevOps（ADO）の作業項目・監視アラート・議事録から、確認点と対応手順を整理します。既定はキーワードによる簡易判定です。ブラウザ版の記録とは独立しています。

[外部接続なしの CLI 体験](#-まず動かす) ・ [案件一覧](#画面と記録) ・ [日々の操作](#毎日の使い方) ・ [Teams の準備](#業務で使う準備) ・ [更新 ZIP](#windows-更新版を使う)

## 🚀 まず動かす

**Python 3.10 以上**で承認の流れを試せます。追加の Python パッケージ、API キー、Teams や ADO のアカウントは不要です。

架空の「リリース日を来週火曜にずらしてよいか」という相談で、原文にない「本日 15 時までに」を含む初案を修正します。台本の `OK 1` で承認した後も返信は未送信です。

```powershell
git clone https://github.com/awano27/pm-decision.git kimeru
cd kimeru
python -m kimeru try
```

Git がない場合は [GitHub の Code → Download ZIP](https://github.com/awano27/pm-decision) から取得して展開します。`README.md` と `kimeru` フォルダが並ぶ場所で PowerShell を開き、最後の 1 行だけ実行してください。

実行後は **`out/try/report.html`** をブラウザで開きます。修正の履歴と、承認済みでも返信は未送信であることを確認できます。[出力例の画像を見る](assets/readme/try-report.png)

`try` は外部に接続せず、個人設定も読みません。既定の判断はキーワードによる簡易判定です。体験中は返信案と操作を台本で再現し、警告の検出と修正・承認の記録には実際の処理を使います。

<details>
<summary>Python の準備・Windows での起動・体験モードの保存先</summary>

- `python --version` で確認します。必要なら [Python](https://www.python.org/downloads/) を導入し、PowerShell を開き直してください。導入に制限がある場合は [管理された PC での導入](docs/managed-environments.md) を参照してください。
- Windows では `try.cmd` でも試せます。ほかの `.cmd` には外部接続や送信を伴うものがあります。
- `pip install git+https://github.com/awano27/pm-decision` または `uv tool install git+https://github.com/awano27/pm-decision` で導入した場合は `kimeru try` を実行します。
- 体験の記録は `out/try` に残ります。処理中のネットワーク接続と子プロセス起動を遮断し、一時フォルダは終了時に削除します。[隔離の設計](docs/design.md#7-体験モードpython--m-kimeru-tryの隔離) · [検証記録](docs/try-verification.md)

</details>

<details>
<summary>体験モードのチャットと、承認までのレポートを開く</summary>

自分とのチャットには、次の短い投稿として届きます。体験中はすべて模擬投稿です。

```text
[kimeru #1] 佐藤（QA）さん: リリース日を来週火曜にずらしてよいか判断お願いします。QA…
→ 佐藤さんに QA 環境の復旧見込みを聞く
案: 受領しました。QA 環境の復旧見込みを確認し、本日 15 時までに日程の判断をお返しします。
⚠ 元の材料に無い日付・数値あり（詳細 1）
OK 1 / NG 1 / 修正 1 <点> / 詳細 1
```

<p align="center"><img src="./assets/readme/try-report.png" width="760" alt="kimeru 体験のレポート。佐藤（QA）さんのリリース延期の相談について、依頼の原文、規則と判断の経路、足りない情報 3 つ、進め方の案 5 手順、返信案、人が決める選択肢 3 つ、確認の履歴（投稿・詳細・修正・再投稿・承認）、記録の状態（判断: 承認済み、作業: 進捗の記録なし、相手への返信: 送っていない）が縦に並ぶ"></p>

[スマホ幅の画像](assets/readme/try-report-mobile.png) · [同じレポートの HTML](docs/sample/try-report.html)（Raw から保存して開きます）

</details>

<details>
<summary>Teams・アラート・ADO・議事録の 9 件をまとめて試す</summary>

**`demo` は PC の文章生成 AI（writer）の設定を使います。** 設定済みなら入力をその送信先に渡す場合があります。外部接続なしで試すには `try` を選んでください。

```powershell
python -m kimeru --backend stub --out out/demo demo --pace 0
```

Teams は模擬で、実際の Teams や ADO には書き込みません。再度試すときは `--out out/demo-2` など新しい出力先を指定します。

`demo` の最後に、こう出ます。

```text
=== まとめ
    判断 9 件: 自動で決定 8 / 確信が低く安全側で決定 0 / 人の確認 1
    うち規則（安全網）で即決定 3 件、モデルの判断 17 回・合計 0.0 秒
    記録: out\demo\decisions.jsonl
    レポート: out\demo\report.html
```

同梱の台本での結果です。`out/demo/report.html` で各判断の経路を確認できます。[入力別の利用例](docs/usage.md#-利用例とできること)

</details>

## 画面と記録

業務で確認待ちの案件ができたら、`python -m kimeru report` を実行し、表示された HTML ファイルを開きます。下の画面は架空の 4 件を使った **案件一覧** です。`try` のレポートには上の相談 1 件の経過が表示されます。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/case-board-dark.png">
  <img src="./assets/readme/case-board.png" width="970" alt="案件一覧。緊急の #12 はリリース延期の判断待ち、期限を過ぎた #10 はレビュー作業中、#11 は QA 環境の復旧見込みについて相手の回答待ち、#9 はテスト日数の集計が完了。">
</picture>

- **何から見るか**　「緊急」で `#12` の延期相談を、「期限超過」で `#10` のレビューを探せます。担当者やプロジェクトで絞り、期限が早い順に並べられます。
- **誰の返事を待つか**　回答待ちの追跡を有効にすると、状態を「自分待ち」「相手待ち」で切り替えられます。行を開くと確認履歴と返信案が見られます。「返信案をコピー」を押しても送信されません。
- **共有前に**　一覧は作成時点の記録です。最新の状態を見るには再生成します。絞り込みで隠れた案件の本文も HTML に残ります。共有には [引き継ぎメモ](#会議と引き継ぎ) を作り、内容を確認して使えます。

## 毎日の使い方

### 朝は緊急案件から確認する

朝のまとめには緊急案件がすべて先頭に並びます。承認済みの案件も、作業中のものと進捗を記録していないものを分けて確認できます。`run-review-day.cmd` で起動すると、判断が必要な案件と下書きの確認も分かれます。

Teams の**自分とのチャット**では、`N` に案件番号を入れて返信します。たとえば、日程変更を決める前に `#12` の原文を読みたいときは `詳細 12` です。

| やりたいこと | 自分とのチャットに書く内容 |
|---|---|
| 元の依頼・判断の理由・返信案を読む | `詳細 N` |
| 文面を直してもう一度確認する | `修正 N 時刻は約束せず短く`（writer 使用時） |
| 足りない情報を聞く案に差し替える | `聞き返し N` |
| 現在の案を承認する | `OK N` |
| 後で判断する、または却下する | `保留 N` または `NG N` |

### 聞き返した後の回答を確認する

`promises=1` にすると、聞き返しを**送信したと確認できた時点**で回答待ちが始まります。手動で送った場合は `sent_watch=1` などの[記録条件](docs/usage.md#聞き返した後の回答待ち)を満たす案件で `送った N` と返信します。

明確な回答は自動で照合します。たとえば「15時に戻せそうです」が `#11` への回答候補になったら、確認が済むまでその質問の催促は止まります。送信ありの運転では、自分とのチャットに届いた「回答候補 #11」の下に返信します。

- `回答 11` で回答待ちを終了します。作業の完了は別途記録します。
- `別件 11` でこの候補を外し、引き続き回答を待ちます。

`python -m kimeru followup` でも候補と再確認用の下書きを確認できます。同じチャットへの催促は 1 通にまとまります。内容を確かめて本人が送ります。[回答の確認と催促の手順](docs/usage.md#案件一覧とプロジェクトごとの運用)

### 会議と引き継ぎ

たとえば「水曜に QA 環境が復旧する」という前提でリリース日を決めた後、復旧延期の連絡が来たとします。`changes` で前提と新しい記録を見比べ、定例会議で日程を見直すか判断できます。

`Atlas` はプロジェクト名の例です。ADO は取得元のプロジェクト名、Teams や議事録は `[PJ:Atlas]` などの明示されたタグを使います。[決定事項・理由・前提の記録方法](docs/usage.md#案件一覧とプロジェクトごとの運用)

| 目的 | コマンド |
|---|---|
| 決定事項と制約を読み返す | `python -m kimeru project Atlas` |
| 前提が変わった可能性のある案件を探す | `python -m kimeru changes` |
| 定例で決めることを整理する | `python -m kimeru meeting Atlas` |
| 担当者ごとの期限の集中を見る | `python -m kimeru workload --project Atlas` |
| 引き継ぎメモを画面で確認する | `python -m kimeru handover --project Atlas` |
| 今日の実績・持ち越し・明日の優先事項を日報案にする | `python -m kimeru evening` |

`handover` に `--write "引き継ぎ.md"` を加えると新規ファイルに保存できます。自動共有はしません。担当者と期限は `work set` で記録した値を使います。[作業開始・完了の記録方法](docs/usage.md#承認した後の作業と届いたか分からない通知)

<details>
<summary>稼働状況、リスク、判断の品質を確認するコマンド</summary>

| 目的 | コマンド |
|---|---|
| 直近の稼働状況 | `python -m kimeru health` |
| 監視時間内の更新遅れを一度確認 | `python -m kimeru watchdog` |
| 複数の情報源に共通するリスク | `python -m kimeru risks` |
| 過去の判断から見つかった確認の習慣 | `python -m kimeru preferences` |
| 今月の作業時間の変化と下書き採用率 | `python -m kimeru impact` |
| 記録済みの正誤や下書きの利用傾向 | `python -m kimeru quality` |

[継続監視と再起動の条件](docs/usage.md#案件一覧とプロジェクトごとの運用) · [同じ入力と正解で判断品質を比較する](docs/usage.md#判断品質の確認)

</details>

更新 ZIP を使う場合は、起動時に表示される「コード」の場所で、`python -m kimeru --out "記録先" health` のように実際の記録先を指定します。

## 業務で使う準備

[最初の 30 分](docs/quickstart.md) では、デモの後に自分の Teams で 1 回ずつ動作を確認します。実際の投稿を伴う手順があります。**承認を読み取った後に Teams の画面が安全に戻ることを[実機で確認](docs/managed-pc-check.md)してから、自動運転を始めてください。**

| 使う機能 | 準備するもの |
|---|---|
| Teams の取り込み・承認 | Windows のデスクトップ版 Teams、サインイン、画面操作の利用許可 |
| モデルによる判断 | この PC で起動する Kev、または Jev の API キーと接続環境 |
| 相談内容に合わせた返信案 | 文章生成 AI（writer）の CLI・モデル・アカウント、または Microsoft 365 Copilot。未設定なら定型文 |
| ADO・監視アラートの取り込み | Azure CLI、本人のサインイン、対象へのアクセス権限 |
| PC・スマホへの通知 | PC 通知の確認。スマホは通知経路の設定と端末での受領確認 |

GitHub のソース ZIP には Python、モデル、外部 CLI は含まれません。Mac / Linux での Teams 連携、Slack / Google Chat 連携は対象外です。

<details>
<summary>管理された PC でローカルの Kev を使う</summary>

ネットに接続できる開発 PC に git と uv を用意し、`build-kev-bundle.cmd` で作成します。起動後のメモリの目安は bf16 で約 10GB、fp32 で約 14GB です。取得するファイルや設定は [Kev の持ち込み手順](docs/kev-bundle.md) を確認してください。 [管理された PC への導入](docs/managed-environments.md)

</details>

### 承認した後に何が送られるか

既定では相手への返信や起票は計画の記録までです。外部への操作を有効にする場合は、次の条件を確認してください。

- **Teams の相手への返信**　`execute teams.reply` を有効にした案件で、`OK N` に加え `送る N` と返信します。承認から 48 時間以内の依頼を対象に、`--send` の実行時に承認済みの文面を 1 対 1 の相手へ送ります。[送信条件](docs/execute-teams-reply.md)
- **ADO の変更**　[コメント](docs/execute-ado-comment.md)と[優先度変更](docs/execute-ado-update.md)はそれぞれ有効化と内容の承認が必要です。優先度変更時は作業項目の改訂番号も照合します。`approvals` / `daily` で `--send` を付けずに記録した操作は、次の `--send` 実行時に反映されます。
- **送信結果が不明な場合**　自動で再送しません。Teams の送信履歴や ADO の反映状況を確認し、[復旧手順](docs/usage.md#困ったとき)に沿って対応します。

## Windows 更新版を使う

**業務 PC 向けの更新 ZIP を別途受け取った方**が、既存の kimeru とローカルの Kev を使う手順です。GitHub の「Download ZIP」で取得した方は [まず動かす](#-まず動かす) に進んでください。

1. 既存の kimeru とは別のフォルダに展開し、内側の `kimeru-update.zip` は展開せず `kimeru-update.json` と一緒に残します。
2. `START-HERE.txt` のある場所で PowerShell を開きます。以下の `C:\Kimeru` を既存のインストール先に置き換えます。

```powershell
.\verify-update.cmd -SourceRoot "C:\Kimeru"
```

**「検証成功」** と表示されれば、同梱 ZIP のハッシュ、Python、本体、判断グラフ、進め方の型の確認は完了です。検証中は Teams・ADO・Kev に接続せず、定期タスクも変更しません。失敗した場合は起動せず、[配布 ZIP の手順書](docs/update-quickstart.txt) を確認してください。

<details>
<summary>確認後に業務で起動する手順（Teams に実際に投稿します）</summary>

投稿先は Teams の自分とのチャットです。設定に応じて writer や ADO に接続し、承認条件を満たした外部操作も実行します。[実機確認](docs/managed-pc-check.md)を済ませ、記録先とバックアップを確認し、ほかの手動運転を終了してから実行してください。

```powershell
.\run-review-day.cmd -SourceRoot "C:\Kimeru"
```

既存の設定と履歴を引き継ぎ、ローカルの Kev で判断します。既存の定期タスクが有効または実行中なら、二重起動を避けるため開始しません。既定では各サイクルの終了から 5 分待ち、8 時間を過ぎると新しいサイクルを開始しません。途中で止めるには待機中に `Ctrl+C` を押します。

[起動方法と既存タスクの扱い](docs/kimeru-one-command.md)

</details>

## 🧠 しくみとデータ

重大事象などを規則で確認し、判断モデルの回答に沿って、人に確認するか、定義済みの行動を記録するかを選びます。判断の経路と進め方の型（9 種類）は JSON で定義します。返信文を作るのは別途設定する writer です。[設計と安全のしくみ](docs/design.md)

| データ | 保存先・送信先 |
|---|---|
| 判断の材料 | 既定の `stub` は PC 内でキーワードによる簡易判定。Kev は既定でこの PC、Jev は TypeSafe のクラウド。Kev のリモート接続には明示許可が必要 |
| 下書きの材料 | writer を設定すると、選んだサービスやコマンドの送信先に渡る |
| 原文・判断・確認履歴・レポート | `--out` のフォルダ（通常は `out/`）。依頼や配信確認用の本文も残る |
| 通知 | PC は Windows 通知。スマホは別途設定した経路へ件数と案件番号だけを送る |

自分との Teams チャットへの投稿だけでは PC やスマホに通知されません。業務データには組織が認めた保存先と通信先を使ってください。[データの行き先](docs/usage.md#-データの行き先) · [セキュリティ](SECURITY.md)

<a id="jev-の-ai-判断適性15"></a>

### Kev / Jev の AI 判断適性（1〜5）

まず、判断に必要な現場の情報、本人の意思、権限がそろっているかを確認します。**1〜3 は人に確認します。4・5 でも必要な承認は省略しません。** 評価理由と確認点は CLI、Teams の確認投稿や詳細、HTML レポートに表示されます。

<details>
<summary>判定の条件と、4・5 でも人に確認する場合</summary>

`--backend kev` と `--backend jev` では、最初の二択に続いて補助的な段階と理由を求めます。共有・記録だけの案件と CLM / stub は対象外です。

| 評価 | 判断に使える情報 | 振り分け |
|---|---|---|
| 1 | 現場・組織固有の情報がほとんどなく、AI では判断できない | 人に確認 |
| 2 | 一部の情報はあるが、重要な現場の事情や前提が不足している | 人に確認 |
| 3 | 一般的な助言はできるが、結論には現場の確認や本人の判断が必要 | 人に確認 |
| 4 | 必要な現場の事実・条件が入力されている | 条件を満たせば AI 判断可能 |
| 5 | 現場の事情を推測せず、一般知識や標準的な推論で判断できる | 条件を満たせば AI 判断可能 |

最初の二択で「情報は足りている」と判断し、その確信度が **0.70 以上**のときに限り AI 判断に進めます。本文の省略、無効な回答、評価理由に現れた前提不足や曖昧さがあれば人に確認します。確信度は経路を選ぶための値で、正解率を表しません。

</details>

## 検証と制約

**実業務での判断精度、時間短縮、下書き採用率、承認待ち時間は未測定です。** [CI の結果](https://github.com/awano27/pm-decision/actions/workflows/ci.yml) と [実機での確認記録](docs/evaluation.md#動作確認の状況) は分けて公開しています。

| 状態 | 対象 |
|---|---|
| ✅ 実装済み | 4 種類の入力、対応案・下書き、承認・修正・保留、作業進捗、要件ドラフト、案件一覧、会議準備、引き継ぎメモ |
| 🖥 作者の環境で過去の確認記録あり | Teams 一覧・自分とのチャット、承認の流れ、Kev / Jev、Copilot の下書き、ADO 取り込み、PC 通知、手動 `m365` |
| 🔬 テストのみ、または作者の実機記録なし | 監視アラートの取り込み、Claude / Grok、相手への返信、スマホ通知、ADO コメント・優先度変更、全文読み取り、定期実行など |
| 🧪 実験的 | `m365-auto`。Teams 内の Copilot の画面構成に依存。失敗時は 30 分休み、手動依頼文に切り替える |
| ⛔ 現在は利用不可 | Codex による AI 下書き。選んでも定型文にフォールバックする |

作者の環境での記録は過去のものです。実データでの評価、スマホでの受信、承認の読み取り中の操作検知と画面復元、複数環境での `m365-auto` は未確認です。過去の Kev 評価の一部は設計に使ったデータを含みます。[評価条件・既知の課題](docs/evaluation.md)

業務で試す場合は [初回の観察](docs/first-run-observation.md) と [1 週間の試行](docs/trial-week.md) に沿って、確認時間・下書きの採用・作業完了を記録できます。[実データでの評価手順](docs/evaluation.md#実データでの評価の手順ローカルだけ)

## 📚 ドキュメント

| 知りたいこと | 資料 |
|---|---|
| 自分の文章で試す・決定を見直す | [オフライン版](docs/offline.md) / [受入条件](docs/offline-acceptance.md) / [文例の提供方法](CONTRIBUTING.md) |
| 自分の Teams で 1 回動かす | [最初の 30 分](docs/quickstart.md) |
| Windows で更新版を使う | [配布 ZIP の手順書](docs/update-quickstart.txt) / [ソース版の起動・モデル指定・既存タスクの扱い](docs/kimeru-one-command.md) |
| 利用例・承認・止め方・困ったとき | [使い方の詳細](docs/usage.md) |
| 設計・安全のしくみ | [設計](docs/design.md) / [セキュリティ](SECURITY.md) |
| 管理された PC への導入・モデル準備 | [導入](docs/managed-environments.md) / [実機確認](docs/managed-pc-check.md) / [Kev](docs/kev-bundle.md) |
| コマンド・設定・writer | [リファレンス](docs/reference.md) / [writer](docs/writers.md) |
| 通知・外部への実行 | [スマホ通知](docs/push-notification.md) / [ADO コメント](docs/execute-ado-comment.md) / [優先度変更](docs/execute-ado-update.md) / [Teams 返信](docs/execute-teams-reply.md) |
| 要件・議事録を扱う | [要件ドラフト](docs/requirements.md) / [議事録の形式](docs/minutes-format.md) |
| 動作と効果を確かめる | [体験の検証](docs/try-verification.md) / [評価と既知の課題](docs/evaluation.md) / [評価入力と採点](eval/README.md) / [1 週間の試行](docs/trial-week.md) |
| 開発・変更点 | [貢献・テスト](CONTRIBUTING.md) / [変更履歴](CHANGELOG.md) / [ロードマップ](docs/usage.md#-ロードマップ) |

不具合の報告は [Issues](https://github.com/awano27/pm-decision/issues) へ。業務の本文や認証情報は含めないでください。

kimeru（「決める」）のリポジトリ名は `pm-decision` です（[名前について](docs/naming.md)）。ライセンスは [MIT](LICENSE)。別途利用するツールやモデルには、それぞれのライセンスが適用されます。
