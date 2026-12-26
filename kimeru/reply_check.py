"""Read-only, Japanese reply checks for the offline page.

Labels and patterns have one source. The browser build inlines these rules into
web/reply.js, whose small interpreter is checked against this one with shared cases.
The CLI approval path never calls this module.
"""
from collections import Counter
import json
import re
import unicodedata

# The action is more important than matching numerals. In particular, a time
# belonging to 復旧 is not evidence for a release at that time.
_GROUPS = (
    "復旧 復帰 回復 再稼働 復活 利用可能",
    "公開 リリース 配信 ローンチ デプロイ",
    "テスト 試験 検証",
    "承認 決裁 了承",
    "対応 対処",
    "回答 返信 返答 返事",
    "連絡 報告 通知 お知らせ 知らせる 知らせます 伝えます 伝えて お伝え ご案内", "共有", "説明",
    "送付 送信 送ります 送って 送り 送る お届け お渡し 再送",
    "納品 納入",
    "修正 修復 直る 直します 直す 改修 訂正", "適用 当てます", "停止 止める 止めます 止まり 止めて 止めた", "増設", "追加",
    "解消 解決 直せ",
    "確認", "判断 決めます 決める", "提出 締め切り 締切 締めです", "移行", "反映", "再開", "出荷", "発送", "提供", "開始 始める 始めます", "検収",
    "調査 調べます 調べる", "検討", "調整", "実装", "作成 作ります 作る 作り 作って 書きます", "変更 変わる", "手配", "レビュー", "更新", "審査", "申請",
    "回収 収集", "出力 エクスポート", "取り込み 取込 インポート 取り込む 取り込め", "登録",
    "取りまとめ まとめます まとめる", "配布 配ります 配る 配って", "連携", "抽出", "印刷", "保存", "進行 司会", "点検", "ダウンロード", "記入",
    "来訪 お越し 伺います", "持ち出し 持ち出す 持ち出して", "依頼 頼みます", "有効化 有効に", "差し替え",
    "会議 打ち合わせ 打合せ 開催 説明会 定例会 報告会 共有会 定例", "切替 切り替え 切替え", "実施 実行", "作業",
    "発行", "集計", "表示", "掲載 載せて", "バックアップ", "再起動",
    "取消 取り消し 取り消せ キャンセル", "保管", "編集", "導入",
    "試行 試します 試す", "振替 振り替え 振替え",
    "削除 消して 消す 削除する 消去", "圧縮", "展開", "無効化 無効に", "凍結", "解約", "返金", "交換",
    "意見収集 意見を聞 意見を集め 意見交換 ヒアリング", "採決 議決 投票", "設定変更",
    "使用 使え 利用でき 利用し 使用し", "回覧 回して 回します", "振込 振り込み 振り込",
    "受付 受け付け", "継続 続けて", "中止 取りやめ 取り止め", "開設", "サポート終了", "照合",
    "洗い出し 洗い出す 洗い出して",
    "工数 人日 人月", "マージ", "準備", "見直し 見直す", "質疑応答", "切り戻し 切り戻す ロールバック",
    "リトライ 再試行", "増量 増やす", "再実行",
    "閉鎖", "増員", "研修", "予約", "廃棄", "相談", "電話", "ログアウト", "採番 番号を振 番号を付け",
    "承諾 引き受けてくれ 引き受けていただ",
)
_TOPICS = {word: group.split()[0] for group in _GROUPS for word in group.split()}
# 「追加の調査」 describes one more investigation. 「権限を追加」 is a separate action.
_IN_CONTEXT = {"追加": r"追加(?!の)", "進行": r"進行(?!中)", "保存": r"保存(?!先|場所)", "依頼": r"依頼(?!内容)",
               "展開": r"展開(?!先)", "受付": r"受付(?!から|後|時|次第)",
               "回します": r"(?<!次回に)(?<!次期に)(?<!来期に)(?<!後日に)回します"}
_ACTION = "(?:" + "|".join(_IN_CONTEXT.get(word, word) for word in _TOPICS) + ")"
_CLOCK = r"(?:(午前|午後)\s*)?([0-9０-９]{1,2})\s*(?:時(?!間)(?:\s*([0-9０-９]{1,2})分|(半))?|[:：]([0-9０-９]{2}))"
_NAME = r"[一-龠々ァ-ヶーA-Za-zＡ-Ｚａ-ｚ]{1,14}"
_KANA_DAYS = {"あす": "明日", "あした": "明日", "あさって": "明後日", "きょう": "今日"}
_WHEN = (
    r"翌営業日|次の?営業日|"
    r"(?:(?:今|来|再来)週の?)?[月火水木金土日]曜日?中?|(?:明後日|明日|本日|今日|再来週|来週|今週|今月|来月|月末|週末)中?|"
    + r"(?:" + "|".join(_KANA_DAYS) + r")(?=まで|から|ごろ|に|の|は|も|で|[^ぁ-んァ-ヶ]|$)中?|"
    r"(?:[0-9０-９]{4}[-/／年])?[0-9０-９]{1,2}[/／月-][0-9０-９]{1,2}日?|[0-9０-９]{1,3}(?:営業日|日|月中)|"
    + _CLOCK + r"|午前中?|午後|夕方|夜間|今朝|今夜|正午"
)
# Only use regexp syntax shared by Python and JavaScript. All evidence strings
# are slices of the original message, never regenerated from normalized values.
_PATTERNS = {
    "sentence": r"[^。\r\n!?！？；;]+[?？]?",
    "clause": r"[^、,，]+",
    "conjunction": r"(?:し|して|します|いたします|ですが|ますが)$",
    "joinedAction": _ACTION + r"(?:を)?(?:いた|致)?し(?:て)?$",
    "linkedWork": r"(?:を取り|を行い|作り|作成し|確認し|配布し|実施し|を終え|送付し|を担当し|止めて)$",
    "namedWorker": rf"(?:のは|のが|担当は|担当者は)({_NAME})(?:さん|様|氏)(?=とのこと|と伺|と聞|で合って|ですね|です|[、,，]|$)",
    "question": r"[?？]|(?:です|ます|でしょう|ません)か$|かどうか$|ください(?:ね)?$|お願い(?:いた)?します$",
    "negative": r"では(?:なく|ない|ありません)|ません|しない|できない|未確定|未承認|未完了|未対応|不可能|(?:て|で)いない",
    "negativeLead": r"^[^、,，]{0,100}?(?:ません|ない|未定|未承認|未完了|未確認|できず)(?:が|ですが|の?ため|ので|ものの|で)?[、,，]",
    # A disclaimer about certainty is not a denial of the work, and a refusal
    # to guarantee a deadline is not a statement that the work is impossible.
    "unsettled": r"未確定|確定(?:して(?:い|おり)?ません|していない|ではありません)|決まって(?:(?:い|おり)?ません|いない)",
    "unavailable": (r"(?:でき(?:ません|ない|かねます)|(?:いたし|致し|し)かねます|(?:不可能|不可|未対応)(?:です)?|"
                    r"取り込め(?:ません|ない)|(?:対応|サポート)して(?:い|おり)ません)(?=(?:ね|そうです|という理解です|とのこと(?:です)?)?$)"),
    "capability": r"取り込める|取り消せます|できます|可能です|できる(?=そうです|とのこと|$)|ても構いません|可能(?=という理解|とのこと)",
    "unstarted": r"未着手|着手して(?:いません|おりません|いない)",
    "started": r"進行中|作業中|実施中|着手済み?|着手しました|進めて(?:い|おり)ます",
    "self": r"^(?:私|こちら|当方|弊社|当社)$",
    "eventName": rf"(?:{_NAME}(?:会議|説明会|定例会|報告会|共有会)|説明会|定例会|報告会|共有会|定例(?=で|は|が|の|$))",
    "earlierWork": r"(?:した|済んだ|終えた|完了した)ので",
    "namedService": rf"{_NAME}API(?=に|は|の|を|で|も|と|だけ|[、,，]|$)",
    "replyDelivery": r"(回答|返信|返事|返答)(?:は|を|が)[^、,，]{0,35}(?:送付|お?送り|送る|送信)",
    "pairComplete": r"と[^、,，]{1,24}?[がの](?:両方|双方|どちらか(?:一方)?|いずれか(?:一方)?)(?:が)?(?:済んだ|終わった|完了した|揃った)ら",
    "pairTail": r"[がの](?:両方|双方|どちらか(?:一方)?|いずれか(?:一方)?)(?:が)?(?:済んだ|終わった|完了した|揃った)ら$",
    "percent": r"([0-9０-９]{1,3}(?:[.．][0-9０-９]{1,5})?)[%％](を超え|を超す|以上|未満|以下|を下回)",
    "weekName": r"^(?:今週|来週|再来週)$",
    "dayName": r"^[月火水木金土日]曜$",
    "assignmentRequest": r"(?:に|へ)(?:依頼|お願い)",
    "cancelled": r"中止|取りやめ|取り止め|見送り|取り消し(?!可能|でき)|キャンセル(?:し|済|です|とな)",
    "pendingGate": r"[^、,，]{0,36}?(?:審査|承認|決裁|検収|確認|レビュー)(?:が|を)(?:済む|終わる|下りる|取れる|完了する|終える)まで(?:は)?",
    "waitAction": r"しません|しない|見送り|非公開|行いません",
    "regardless": r"に(?:も)?(?:かかわらず|関わらず)|を問わず",
    "site": rf"{_NAME}(?:営業所|事業所|支店|店舗|店|拠点|工場|センター|棟|館|ビル)(?=だけ|のみ|で|に|と|も|へ|は|の|[、,，]|です|$)",
    "uncompleted": r"未完了|未実施|未発行|未着手|(?:終わって|完了して|済んで|終了して|実施して|発行して|着手して|承認されて)(?:いません|おりません|いない)",
    "requirement": (r"(承認|申請|確認|同意|許可|決裁|審査|検収|レビュー|チェック)(?:を(?:得る|受ける)こと)?(?:が|は|も)?"
                    r"(不要|任意|必要(?:は|が)?(?:ありません|ない)|要りません|いりません|必須|必要|要ります|いります)"
                    r"(?!で(?:は)?(?:ない|ありません)|とは限りません)"),
    "required": r"^(?:必要|必須|要ります|いります)$",
    "approver": (rf"({_NAME}(?:チーム|部門|責任者|リーダー|部長|課長|部|課)|部長|課長|責任者|管理者|担当者|"
                 r"お客様|顧客|開発|営業|運用|経理|人事|法務|QA)(?:からの|による|の)(?:ご|事前)?$"),
    "company": r"[A-Za-zＡ-Ｚａ-ｚ]{1,16}社(?=の|様|は|に|へ|から|で|が|向け|宛)",
    "extraAction": r"(?:も|加えて|さらに|あわせて|併せて)[^、,，]{0,12}(?:します|いたします|行います|開催します)$",
    "echo": r"(?:ん|の)?ですね$|と(?:いう理解|認識|理解)です$|と理解しました$|の件[、,，]承知しました$",
    "ordinal": r"(?:第([0-9０-９]{1,2})|([0-9０-９]{1,2})(?:回目|度目|週目)(?:の)?)([月火水木金土日]曜)日?",
    "gateWord": r"確認|審査|承認|許可|決裁|合格|同意|検収|レビュー|完了",
    "joinGate": r"かつ|且つ|両方|双方|ともに|いずれか(?:一方)?|どちらか(?:一方)?|または|又は|もしくは",
    "allGates": r"かつ|且つ|両方|双方|ともに",
    "negativeGate": r"なければ|ない場合|しないとき|できなかったら|しなかったら|なかった場合",
    "recovered": r"復旧|復帰|回復|回線が戻|通信が戻|接続が戻",
    "beforeWork": r"[^、,，]{0,32}?(?:止める|停止する|開始する|完了する|始める|終える|送る|提出する|発送する|出荷する|実施する|作業する)前(?:に)?",
    "exception": r"(?:休業日|祝日|休日|お休みの日|土日|営業日以外)(?:を除き|を除いて|を除く|は除外|を含め|も含め|も対象|を含む)",
    "senderName": rf"({_NAME})(?:さん|様|氏)から(?=[^、,，]{{0,40}}(?:連絡|報告|共有|送|回答|説明|返事|通知))",
    "delegated": r"お任せ(?:します|いたします)$",
    "additionalSubject": r"(?:で|ですが|おり|の件|続けて)$",
    "countPrefix": r"^[0-9０-９]+",
    "startActivity": rf"({_ACTION})を(?:始める|始めます|開始します)",
    "reportedRequest": r"(?<=[てで])(?:ほしい|欲しい|いただきたい)と(?:いう)?(?:連絡|依頼|要望|相談)",
    "regardlessOf": r"[^、,，]{0,24}?(?:に(?:も)?(?:かかわらず|関わらず)|を問わず|を待たずに?)",
    "awaiting": r"(?:返事|回答|返答|返信)(?:はまだ|待ち|を待って)",
    "accepted": r"引き受けて(?:くれた|くれました|いただけた|いただきました)|引き受け(?:た|ました)|承諾(?:済み|しました)",
    "install": r"(?:レジ|サーバー?|端末|パソコン|ソフト|システム|機器|アプリ)を入れ(?:て|ます)",
    "requestDelivery": r"(?:メール|郵送|宅配便|書面|チャット)で(?:お願い(?:いた)?します|ください)$",
    "namedClause": r"[^、,，]{1,52}(?:は|が|も)",
    "statusEnd": r"(?:決定|確定|見込み|未定|調整中|検討中|候補)(?:です|で|だが|ですが)?$",
    "statusWork": r"(?:調整|検討)中",
    "extent": r"(?:冒頭|末尾|前半|後半|一部|全編|全体|全文|全件|全ページ)(?=のみ|だけ|に限|を|で|が|は|差し替|見直|更新|修正|公開|対象|$)",
    "audience": r"(?:有料|無料|全|一般|法人|個人)会員",
    "periodPart": r"(?<![0-9０-９])(?:[0-9０-９]{1,2}月|今月|先月|来月)分",
    "exclusivePart": r"^(?:のみ|だけ|に限り)(?!ではなく|でなく|でな)",
    "daypartPrefix": r"(?:早朝|朝|昼|夕方|夜|深夜|正午)(?:の)?$",
    "budgetExceeded": r"予算(?:を?超え|超過|オーバー)",
    "platformEnd": r"(?:のみ|だけ|に限り|iOS|Android)(?:で|が対象)?$",
    "scheduleTask": rf"(?:{_NAME}日(?:時)?|開催日程|日程|期限|納期|締切|開始時刻|終了時刻)(?=を(?:決め|共有|伝え|連絡|報告|通知|お知らせ))",
    "passiveRequest": r"(?:してもらって|していただき|してもらい|していただいて)$",
    "distinctScope": r"(?:から|で)?(?:開始|見直し|見直して|修正し|修正して|更新し|更新して|変更し|変更して|保管し|廃棄し)$",
    "daypartClock": r"(?:早朝|朝|昼|夕方|夜|深夜|正午)(?:の)?[0-9０-９]{1,2}(?:時|[:：])",
    "referredActions": r"(?:予約|電話|交換|説明|報告|連絡|作成|確認|調査|見直し)(?:してもらって|していただき|し終え|し終わり)?$",
    "anotherStatus": r"(?:済み|決定|確定|検討中|未定|見送り)で$",
    "component": rf"{_NAME}側(?=は|が|の|も)",
    "effort": r"[0-9０-９]{1,6}人(?:日|月)",
    "provisional": r"仮置き|仮(?=です|で[、,，]|$)|概算(?=[0-9０-９]|です|で[、,，]|$)|と見ている段階",
    "addressee": r"(?:ご自身|ご本人|そちら)(?:で|が)",
    "finding": r"原因|影響(?=した|して|の有無|があ)",
    "established": r"判明(?:した|しました)|特定でき(?:た|ました)|と分かりました|とわかりました",
    "namedOption": r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_-]{2,40}(?=(?:が|は|も)候補|で(?:決定|確定)|です)",
    "duration": r"([0-9０-９]{1,6})(時間|分|秒)(?:(半)|([0-9０-９]{1,2})(分|秒))?(?!の[0-9０-９])",
    "periodLength": r"[0-9０-９]+(?:営業日|日間)",
    "sequence": r"(?:処理|決済|出荷|発送|提出|登録|申請|入金|契約|作業|移行|開始|終了|締切|締め切り)(?:の)?(?:前|後)(?!提)",
    "reportName": rf"(?:{_NAME}結果|進捗状況|進捗|経過|日報|週報|月報)",
    "posting": r"(?:社内|社外|顧客向け|お客様向け|一般向け|会員向け|外部|公開)(?:サイト|ポータル|ページ|掲示板|チャネル|チャンネル)",
    "timeSpan": _CLOCK + r"\s*(?:から|〜|～|~|–|-)\s*" + _CLOCK,
    "interval": r"毎日|隔日|毎週|隔週|毎月|隔月|毎年|隔年",
    "quantity": r"[0-9０-９]{1,7}(?:店舗|拠点|部署|種類|組|行|ファイル|ライセンス|アカウント|部(?!門)|台|枚|件|個|本|冊|名|人日|人月|人|社|回(?!目)|箇所|ページ)(?!以[上下]|未満|を?超|より)",
    "fileType": r"(?:[Pp][Dd][Ff]|[Ee][Xx][Cc][Ee][Ll]|[Cc][Ss][Vv]|[Ww][Oo][Rr][Dd]|[Pp][Pp][Tt][Xx]?|[Pp][Nn][Gg]|[Jj][Pp][Ee]?[Gg])(?=形式|ファイル|で|を|に|と|の|[、,，]|$)",
    "contactMethod": r"(?:電話|メール|チャット|書面|口頭|オンライン|対面|Teams|Slack)(?=で|にて|を使)",
    "copyMode": r"[BbＢｂ]?[CcＣｃ]{2}(?=に|へ|を|は|で|指定|[、,，:：]|$)",
    "groupOnly": r"(?:メンバー|担当者|参加者|関係者|社員|職員|管理者|チーム|部内|社内)(?:の?み|だけ)(?!でなく|ではなく|でな)",
    "outsideGroup": r"(?:メンバー|担当者|参加者|関係者|社員|職員|管理者|チーム|部内|社内)以外",
    "result": r"不合格|合格(?!者)|不採用|採用(?!者)",
    "noSend": (r"(?:送信|送付)(?:ボタン(?:を|は)押さない|(?:を|は)?しない|(?:を|は)?お?控え|禁止)"
               r"(?=で(?:ください|お願い|す)|ください|てください|のこと|[、,，]|$)"),
    "postponed": r"^([^、,，]{2,32}?)(?:は|を)(?:次回|次期|来期|後日)に(?:回し|延期し)ます$",
    "held": r"([^、,，]{2,36}?)(?:は|も|については)(?:判断を|承認を|まだ)?(保留|未承認|差し戻し|承認済み?|承認しました)",
    "endOfName": r"の担当(?:者)?です$",
    "roleNote": rf"({_NAME}(?:チーム|班|部門|課|部))の担当(?:者)?です$",
    "venue": r"第[0-9０-９一二三四五六七八九十]{1,3}(?:会議室|会場|ホール)",
    "channelOwner": r"運用で(?:合意|決定)|運用です",
    "commitScope": r"に限(?:り|る|って|ります)|が対象|のみです|だけです|するのは|で合意|の?担当です",
    "threshold": r"([0-9０-９]{1,6})(件|名|人|台|個|回)(を超え|を超す|以上|未満|以下)",
    "thresholdEnding": r"^(?:た?場合|の(?:とき|時)|たら|なら)(?:だけ|のみ)?$",
    "underway": r"作業中|対応中|調査中|確認中|進行中|修正中|実施中|開発中|進めて(?:い|おり)ます|未完了",
    "fixed": r"確定(?!次第|後|版)|決定(?!次第|後|版)|決まって(?:い|おり)ます|決まりました|決まった(?=んです|のです|と聞|そうです|$)|ことになりました",
    "phase": (r"(?:[一-龠々おァ-ヶA-Za-zＡ-Ｚａ-ｚ0-9０-９](?:(?![はがにのともでを])[一-龠々ぁ-んァ-ヶーA-Za-zＡ-Ｚａ-ｚ0-9０-９]){0,17}"
              r"(?:画面|ページ|マニュアル|帳票|フォーム)|(?:単体|結合|総合|統合|受入れ?|疎通|回帰|負荷|性能|連携|運用)テスト)"),
    "speaker": rf"^({_NAME}(?:チーム|班|部門|グループ|部|課))(?:です|からの(?:連絡|報告)です)$",
    "organization": rf"{_NAME}(?:チーム|班|グループ|部門)(?=は|が|に|です|の|で|から)",
    "teamContext": rf"^({_NAME}(?:チーム|班|グループ|部門|部))では[、,，]",
    "sends": rf"({_NAME}(?:チーム|部門|班|部|課))から(?=[^、,，]{{0,60}}(?:送付|送り|送る|送信|共有|報告|連絡|通知))",
    "destination": r"送付先|送り先|宛先|連絡先|通知先|共有先|送信先",
    "assurance": r"確約|保証|断言|お?約束|確定|お答え",
    "topic": _ACTION + r"(?!環境|書|会)",
    "headline": _ACTION + r"(?=は|日は|予定日は|日程は|の(?:日程|予定)は|については)",
    "edition": r"第[一二三四五六七八九十0-9０-９]{1,4}(?:版|稿|校)|(?:初|最終|改訂|修正|確定|暫定|正式|完成|更新)(?:版|稿|校)|ドラフト(?:版)?|(?:古い|新しい)(?=資料|原稿|図面|契約書|見積書|手順書|マニュアル)",
    "datePrefix": r"^(?:" + _WHEN + r")",
    "note": r"(?:こと|の)(?:が|を|は)(?:前提|条件)(?:です|となります|になります)$",
    "join": r"^(?:と|および|及び|・)$",
    "scheduled": r"(?:に|と)なります(?!か)",
    "joint": r"どちらも|いずれも|まとめて|一括で|も[、,，]?[^、,，も]{1,48}も(?=[^ぁ-ん]|$)|(?:の)?(?:両方|双方)を",
    "object": (
        rf"(?:見積(?:も?り)?書|(?:概算|正式|詳細|再)?見積(?:も?り)?|{_NAME}(?:書|票|表|資料|図面|(?:一覧|詳細)(?:画面|ページ)?|リスト|計画|(?:向け|宛て?)(?:資料|書類|原稿|報告書)?)|"
        r"日報|週報|月報|議事録|議事メモ|録画|原稿|資料|図面|製品|商品|機能|見積案|提案)"
        r"[a-zA-ZＡ-Ｚａ-ｚ0-9０-９]{0,6}(?=の|を|は|が|も|に|で|と|および|及び|・|提出|送付|発送|納品|出荷|[、,，\s]|$)"
    ),
    # A request to stop contact has its own scope. 「連絡先は不要」 is not a prohibition.
    "noContact": (
        r"(?:連絡|返信|折り返し|返事|回答|報告|通知|メール|電話)(?:を|は|も|などは|するのは|については)?\s*"
        r"(?:しない|(?:いた|致)?しません|しなくて|なさらない|不要|無用|禁止|お?控え|ご?遠慮|いりません|"
        r"要りません|結構です|必要(?:は|が)?(?:ない|ありません)|なし|お断り)(?!(?:で|じゃ)は?(?:ない|ありません))"
    ),
    "otherCase": r"別件|別案件|他件|(?:別|ほか|他)の(?:件|案件|用件|話題)",
    "party": r"(?:営業|開発|QA|サポート|お客様|顧客|経理|法務|部長|課長|[a-zA-Z]{1,16}社|[一-龠々]{1,5}さん)(?=の|からの|で確認|が?承認|が?決裁)",
    # (claim, named item, exclusion marker). Only compare explicitly named items.
    "scope": (
        r"(?:^|[、,，])\s*(([^、,，]{2,48}?)(?:については|にも|には|は|を|も)(?:今回(?:の|は|では)?)?"
        r"(?:(対象外(?:です|とします)?|範囲外(?:です)?|除外(?:します)?|含めません|含みません|含まれません|対応しません)"
        r"|対象(?:内)?(?:です|とします|にします|に含めます)|範囲内です|含めます|含みます|含まれます|"
        r"(?:対応|実装|追加|実施)(?:いた)?します))$"
    ),
    # Bare environment names occur in short requests. Do not let "prod" in
    # product names, or bare verbs such as 検証, identify an environment.
    "env": (r"(?:[a-zA-Zａ-ｚＡ-Ｚ0-9０-９_-]{1,24}|本番|検証|開発|試験|ステージング|テスト)\s*環境|"
            r"(?<![A-Za-z0-9_])(?:ステージング|本番|[Pp][Rr][Oo][Dd](?:[Uu][Cc][Tt][Ii][Oo][Nn])?|"
            r"[Ss][Tt](?:[Gg]|[Aa][Gg][Ii][Nn][Gg]))(?=の|で|を|に|から|へ|だけ|のみ|は|と|も|[、,，\s]|$)"),
    "platform": r"(?:スマホ|スマートフォン|モバイル|パソコン|[PpＰｐ][CcＣｃ]|[Ww][Ee][Bb]|ウェブ|iOS|Android|タブレット|デスクトップ)(?:版|アプリ)|(?<![A-Za-z0-9])(?:iOS|Android)(?![A-Za-z0-9])",
    "scopeLabel": r"対象(?!外)|範囲(?!外)",
    "assignment": r"担当(?:者)?(?=は|が|:|：)",
    "feasibility": r"可否|可能か|できるか|行えるか|間に合うか|できる(?:の)?かどうか",
    "handIn": r"出します(?!か)",
    # The particle is important. In 「営業が顧客に連絡」 only 顧客 is the recipient.
    "recipient": (
        rf"(?:{_NAME}(?:チーム|部門|担当者|部内|部|課|窓口|リーダー)|営業|開発|運用|広報|サポート|経理|法務|総務|人事|購買|QA|社内|社外|"
        r"お客様|お客さま|顧客|協力会社|取引先|代理店|販売代理店|開発会社|関係者|利用者|ユーザー|先方|"
        r"(?:参加者|出席者|招待者|欠席者|希望者|社員)(?:全員)?|[一-龠々]{1,5}さん)"
        r"(?=に|へ|宛|と|及び|および|・|のみ|だけ|も|です$|まで|[、,，]|$)"
    ),
    "progress": r"進捗(?:状況)?|途中経過|経過|状況|中間報告|どこまで進んだか",
    "resultReport": (r"(?:完了|終了)(?=(?:を(?:[、,，]?\s*(?:" + _WHEN + r")(?:中|まで)?に?)?)?"
                     r"の?ご?(?:連絡|報告|共有|通知)|した(?:こと|旨)|の旨)"),
    "approvalPair": (
        rf"({_NAME})(?:と|及び|および|・)({_NAME})の(両方|双方|両者|(?:どちらか|いずれか)(?:一方)?)"
        r"(?:の|からの?|による)(承認|決裁|同意|許可)(?:が必要(?:です)?|を得る必要があります|があれば|を得れば)"
    ),
    "approvalWork": rf"^[、,，]?({_NAME}?)(?:を|の)?(?:開始|始める)?(?:する)?(?:には|できます|が可能です)[、,，]?$",
    "both": r"^(?:両方|双方|両者)$",
    "perGroup": rf"(?:[1１一]({_NAME})(?:あたり|当たり|につき)|各({_NAME})から)",
    "headcount": (rf"^({_NAME})(?:の(?:人数)?(?:上限|定員)|に参加できるの|に|で)?は[、,，]?"
                  r"(?:最大)?([0-9０-９]{1,6}[人名])(?:まで|以内)?(?:です|とします|参加できます|参加可能です)$"),
    "upperBound": r"(?:上限|定員)は|最大(?=[0-9０-９])|[人名](?:まで|以内)",
    "date": _WHEN,
    "clock": _CLOCK,
    "owner": (
        r"((?:開発|営業|運用|QA|サポート|品質保証|経理|法務|総務|人事|制作|企画)担当(?:者)?)(?:が|は|に(?:依頼|お願い))|"
        rf"({_NAME})(?:さん|氏|様)(?=に決ま|に頼ん(?:であります|でいます|だ|だそうです)$|の(?:進行|担当|司会)|に決定|に(?:お願い|依頼))|"
        rf"担当(?:者)?\s*(?:は|が|:|：)\s*(?!行い|行う|決まり|変わ)({_NAME})|({_NAME})(?:さん|様|氏|部長|課長)\s*(?:が|は|で)|"
        rf"({_NAME}(?:チーム|部門|班|グループ))(?:が|は|で(?!す|は|し)|にて)|"
        r"((?:開発|営業|運用|QA|サポート|品質保証|経理|法務|総務|制作|企画)(?:チーム|部|側)?|私|弊社|当社|当方|こちら)(?:が|で(?!す|は|し)|にて|は)|"
        rf"([一-龠々]{{2,4}})が(?={_ACTION}|担当|本日|明日|今日|[月火水木金土日]曜|[^、,，]{{1,12}}を{_ACTION})"
    ),
    "assigned": rf"(?:は|も|を|が)(?:({_NAME})(?:さん|様|氏)|({_NAME}(?:チーム|部門|班|グループ)))(?:です(?:ね)?|が担当(?:します)?)?$",
    # An actor in 「佐伯さんが水曜の承認後に納品」 is the worker.
    # In 「佐伯さんが承認すれば…」 the actor instead belongs to the condition.
    "beforePremise": r"^.{1,45}(?:が|は)(?=[^、,，がは]{1,30}の[^、,，]{1,12}[前後]$)",
    "beforeApproval": (
        r"[^、,，]{0,40}?(?:承認|審査|決裁|許可|同意|確認|合格|検収)"
        r"(?:(?:の結果)?を待たずに?|を得ずに?|なしで|(?:を得る|を受ける|が出る|が済む|が終わる|の)?前(?!提))"
    ),
    "condition": (
        r"[^、,，]{0,48}?(?:通った|終わった|済んだ|受けた|された|取れた|できた)とき(?:だけ)?|"
        r"[^、,，]{1,30}?(?:のとき|の場合)(?:だけ|のみ)|"
        r"[^、,，]{0,52}?(?:できれば|れば|届けば|揃えば|整えば|間に合えば|済めば|たら|だら|次第|しだい|場合|なら|を条件に|を前提に|てから|済んでから|"
        r"(?:以上|以下|未満)の(?:とき|時)|ことが(?:実施|作業|開始|公開)の条件|"
        r"(?:た|だ)(?:後|あと)(?:で|に)?|(?:得|済ませ|終え|承認し|通過し|完了し)て(?=[、,，])|"
        r"(?:承認|決裁|了承|確認|合格|通過|完了|終了|復旧|検収|再開|テスト|審査|レビュー|受領|実施|納品|公開|リリース|反映|出荷|適用|発行|ログアウト)後)"
    ),
    "tentative": r"見込(?:み|む|まれ|んで)?|見こみ|予定(?!の?(?:通り|どおり))|候補(?:日時?)?(?!者)|想定|目途|めど|目安|目標|目指し|かもしれ|可能性|調整中|検討中|見通し|おそらく|できそう|未定|可能です|できます",
    "approximate": r"ごろ|頃",
    "forecastObject": r"(?:見込み|予定|見通し|目安)(?:を|の確認|について|が分かり)",
    "firm": (
        r"(?:しておきます|取りまとめます|まとめます|止めます|頼みます|伺います|始めます|差し替えます|切り替えます|切替えます|番号を振ります|番号を付けます|直します|に限ります)(?!か)|"
        r"(?:承認|決裁|同意|許可)を得ます(?!か)|"
        r"(?:送ります|返します|お返しします|承ります|引き受けます|引き取ります|受け取ります|受け付けます|終えます|調べます|当てます|知らせます|伝えます)(?!か)|"
        rf"(?:{_ACTION}|完了|決定|確定|約束|保証)?(?:を)?(?:(?:いた|致)?し|させて(?:いただ|頂)き|行い)ます(?!か)|"
        rf"(?:{_ACTION}|実施|完了|確定|決定)する$|確約|確定(?!次第|後|版)|決定(?!次第|後|版)|必ず|お約束"
    ),
    "reported": r"とのこと|と(?:聞き|伺い|承知し|認識し|理解し)ました|(?:と|で)記録します$",
    "done": (
        r"確認できました|お願いしてあります|(?:修正|更新|変更|削除|登録|送付)した(?=のは)|"
        rf"(?:{_ACTION}(?:を|が|は|の)?(?:済み?|(?:され|いたし|致し|し)ました|"
        r"(?:得(?:られ)?|いただき|頂き|終え|終わり)ました|(?:得(?:られ)?|いただい|頂い|取得し|終え|終わっ)て(?:い|おり)?ます|"
        r"(?:完了|終了)(?:しました|です|$))|(?:完了|終了|決定|確定)(?:しました|済み?|です|$))"
        r"(?!み|む|まない|か|なら|の場合|であれば|だったら|を確認|の予定|という条件)"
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
    "communication": ["連絡", "共有", "回答", "確認", "対応", "判断", "調査"],
    "directFields": ["interval", "quantity", "fileType", "contactMethod", "copyMode", "result", "posting",
                     "extent", "audience"],
    "labels": {
        "target": ["対象が変わっています", "元の作業と、返信で引き受ける作業を照らし合わせてください。"],
        "certainty": ["見込みが確約に変わっています", "予定を言い切れる根拠があるか確認してください。"],
        "availability": ["対応の可否が変わっています", "原文では対応できないとしています。いつから対応できるようになったか確認してください。"],
        "date": ["日時が追加・変更されています", "この作業の日時として、相手と合意できていますか。"],
        "owner": ["担当者を確認してください", "誰が引き受けるか、関係者と合意できていますか。"],
        "condition": ["前提条件が変わっています", "条件を省いたり、別の条件に置き換えたりしていないか確認してください。"],
        "completion": ["完了・承認の根拠が見当たりません", "すでに済んだと伝えてよいか、記録を確認してください。"],
        "promise": ["新しい約束があります", "この作業を自分が引き受けるか、送る前に決めてください。"],
    },
    "unsettledTitle": "未確定の予定を確約しています",
    "scopeChanges": {
        "approver": {"title": "承認・確認を受ける相手が違います", "detail": "どの人や部門の判断が必要か確認してください。"},
        "company": {"title": "会社名が変わっています", "detail": "別の会社の依頼と混同していないか、案件を確認してください。"},
        "cancelled": {"title": "取りやめた日程を使っていませんか", "detail": "実施する日程が改めて決まっているか確認してください。"},
        "site": {"title": "対象の拠点が変わっています", "detail": "今回どこで実施するのか確認してください。"},
        "started": {"title": "作業の開始を確認してください", "detail": "未着手の作業を開始済みと伝えてよいか、担当者に確認してください。"},
        "duration": {"title": "所要時間が変わっています", "detail": "どの作業にかかる時間か、単位も含めて確認してください。"},
        "requirement": {"title": "必要な手続きが変わっています", "detail": "この手続きが必須か任意か、元の条件を確認してください。"},
        "posting": {"title": "掲載先が変わっています", "detail": "案内を見られる人の範囲を確認してください。"},
        "requested": {"title": "依頼を引き受ける返信です", "detail": "依頼された作業です。実際に対応できるか、送る前に確認してください。"},
        "environment": {"title": "作業先の環境が変わっています", "detail": "作業先を原文と見比べてください。本番環境で行う場合は、事前に依頼者と確認してください。"},
        "differentEnvironment": {"title": "この環境での作業を引き受けますか", "detail": "返信案の作業先が依頼と異なります。この条件で引き受けてよいか、送信前に確認してください。"},
        "interval": {"title": "実施の頻度が変わっています", "detail": "繰り返す間隔を確認してください。"},
        "quantity": {"title": "数量が変わっています", "detail": "単位と数量を確認してください。"},
        "fileType": {"title": "ファイル形式が変わっています", "detail": "どの形式で用意するか確認してください。"},
        "contactMethod": {"title": "連絡手段が変わっています", "detail": "この方法で伝えてよいか確認してください。"},
        "copyMode": {"title": "メールの宛先区分が変わっています", "detail": "アドレスの公開範囲が変わります。宛先欄を確認してください。"},
        "outsideGroup": {"title": "共有する範囲が広がっています", "detail": "範囲外の相手にも伝えてよいか確認してください。"},
        "result": {"title": "結果が変わっています", "detail": "どの結果が正式なものか、記録を確認してください。"},
        "threshold": {"title": "条件となる数が変わっています", "detail": "境界の数を含むかどうかも確認してください。"},
        "refused": {"title": "対応できないとの返信です", "detail": "原文の可否と食い違っています。対応できる範囲を確認してください。"},
        "noSend": {"title": "送信しないよう求められています", "detail": "送信の許可を得るまで、下書きのままにしてください。"},
        "postponed": {"title": "後回しにした作業を今回に含めています", "detail": "今回の対象が増えていないか確認してください。"},
        "deadline": {"title": "期限が実施日に変わっています", "detail": "期限内ならいつでもよい作業を、その日に行うと約束してよいか確認してください。"},
        "reopened": {"title": "確定した予定を見直しています", "detail": "確定した日時を候補に戻す判断を、関係者と共有できていますか。"},
        "reconsidered": {"title": "決定した内容が未確定に変わっています", "detail": "結論を見直すことになったか、関係者と確認してください。"},
        "capability": {"title": "できることを引き受けています", "detail": "対応できると伝えた段階から、実施まで約束してよいか確認してください。"},
        "document": {"title": "対象の書類が増えています", "detail": "追加の書類も作業範囲に含めるか、確認してください。"},
        "platform": {"title": "作業の対象範囲を確認してください", "detail": "原文にない対象でも作業を引き受けるか、確認してください。"},
        "recipient": {"title": "連絡先が変わっています", "detail": "この相手にも内容を伝えてよいか、共有範囲を確認してください。"},
        "report": {"title": "進捗の報告が完了の報告に変わっています", "detail": "その時点で作業を終えられるか、確認してください。"},
        "order": {"title": "承認や確認の順序が変わっています", "detail": "作業を始めてよいタイミングを確認してください。"},
        "workOrder": {"title": "作業の順序が変わっています", "detail": "何を終えてから次に進むのか、元の手順を確認してください。"},
        "accepted": {"title": "返事待ちの依頼です", "detail": "相手が引き受けたことを確認してから、承諾済みと伝えてください。"},
        "combination": {"title": "必要な条件の組み合わせが違います", "detail": "すべての条件が必要か、一つでよいかを確認してください。"},
        "exception": {"title": "含める日の範囲が変わっています", "detail": "休日や休業日が対象か、元の条件を確認してください。"},
        "ordinal": {"title": "何回目の曜日か確認してください", "detail": "同じ曜日でも月内の順番が違います。"},
        "extent": {"title": "作業する範囲が変わっています", "detail": "一部だけか、全体まで含めるか、依頼の範囲を確認してください。"},
        "audience": {"title": "対象の会員区分が変わっています", "detail": "この区分の人を対象にしてよいか、依頼者に確認してください。"},
        "periodPart": {"title": "対象の月が変わっています", "detail": "対象期間の抜けや追加がないか、どの月の分が必要かを確認してください。"},
        "siteExpanded": {"title": "対象の拠点が増えています", "detail": "元の拠点に加えて、この拠点でも実施してよいか確認してください。"},
    },
    "aliases": {"android版": "android", "ios版": "ios",
                "スマートフォン版": "スマホ版", "パソコン版": "pc版", "ウェブ版": "web版", "お客さま": "お客様", "顧客": "お客様"},
    "environments": {"prod": "本番", "production": "本番", "stg": "ステージング", "staging": "ステージング"},
    "reporting": ["連絡", "共有", "回答", "送付", "回覧", "配布"],
    "limits": {
        "condition": {"title": "承認が必要な範囲が変わっています", "detail": "両方の承認が必要か、どちらか一方でよいかを確認してください。"},
        "target": {"title": "参加人数の上限が増えています", "detail": "同じ単位で参加できる人数を確認してください。"},
    },
    "copy": {
        "receipt": "ご連絡ありがとうございます。",
        "offer": "状況を確認後、改めてご連絡します。",
        "receiptLabel": "受け取ったことだけ伝える",
        "offerLabel": "確認後の連絡を引き受ける",
    },
    "periods": ["午前", "午後", "夕方", "夜間", "今朝", "今夜", "正午"],
    "limit": 12,
    "ambiguity": "原文の候補",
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
    if value == "正午":
        return "12:00"
    if value in ("翌営業日", "次の営業日", "次営業日"):
        return "1営業日"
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
            claims[item] = hit[1], bool(hit[3]), sentence[0].strip()
    return claims


def _limits(text):
    """Only standalone requirements with an explicit subject and unit are comparable."""
    for item in _RX["sentence"].finditer(text):
        s = item[0].strip()
        if any(_first(k, s) for k in ("negative", "question", "date")):
            continue
        pair = _RX["approvalPair"].search(s)
        if pair:
            work = _RX["approvalWork"].match(s.replace(pair[0], "", 1))
            if work and pair[1] != pair[2]:
                key = ("condition", work[1], pair[4], *sorted((pair[1], pair[2])))
                yield key, dict(sentence=s, token=pair[3], value=bool(_first("both", pair[3])))
        elif _first("upperBound", s):
            unit = _RX["perGroup"].search(s)
            count = unit and _RX["headcount"].match(s.replace(unit[0], "", 1))
            if count:
                key = ("target", count[1], unit[1] or unit[2])
                yield key, dict(sentence=s, token=count[2], value=int(count[2][:-1]))


def _condition(text):
    rate = _RX["percent"].search(text)
    if rate and _first("thresholdEnding", text[rate.end():]):
        return text[:rate.start()] + "#%", _first("party", text), False
    if _first("pairComplete", text) and not _first("gateWord", text):
        return _RX["pairTail"].sub("", text), _first("party", text), False
    limit = _RX["threshold"].search(text)
    if limit and _first("thresholdEnding", text[limit.end():]):
        # The value and the inclusive/exclusive boundary are compared once,
        # separately from the subject and unit that the limit refers to.
        subject = text[:limit.start()]
        return _TOPICS.get(_topic(subject), subject) + "#" + limit[2], _first("party", text), False
    if "届い" in text or "届けば" in text or "到着" in text:
        return "到着", _first("party", text), False
    word = _topic(text)
    key = "復旧" if _first("recovered", text) else _TOPICS.get(word, text)
    if _first("budgetExceeded", text):
        key = "予算超過"
    key = key.replace("のときだけ", "の場合だけ").replace("のときのみ", "の場合のみ")
    if _first("negativeGate", text):
        key = "!" + key
    return key, _first("party", text), bool(_first("beforeApproval", text) or _first("beforeWork", text))


def _completion(fact, claim):
    if claim == "お願いしてあります":
        return "依頼", False
    return _TOPICS.get(_topic(claim), fact["topic"]), claim.startswith(("決定", "確定"))


def _date_type(key):
    if ":" in key:
        return "clock"
    return "period" if key in _RULES["periods"] else "date"


def _object_key(value):
    normalized = unicodedata.normalize("NFKC", value).lower().replace(" ", "")
    return re.sub("見積(?:も?り)?書?$", "見積", normalized)


def _environment_key(value):
    key = _object_key(value).removesuffix("環境")
    return _RULES["environments"].get(key, key)


def _document(value):
    # 「明日見積書を…」 has no particle separating the date and the document.
    name = _RX["datePrefix"].sub("", value)
    return name if _RX["object"].fullmatch(name) else value


def _work_parts(sentence):
    """Separate independently dated actions and explicit parallel subjects.

    When two named items share a verb (「原稿は火曜、資料は金曜に提出」),
    the right-hand predicate applies to both. Keep offsets in the raw line.
    """
    clauses = list(_RX["clause"].finditer(sentence))
    end, inherited = len(sentence), ""
    parts = []
    for i in range(len(clauses) - 1, 0, -1):
        left, right = clauses[i - 1][0].strip(), clauses[i][0].strip()
        predicate = inherited or right
        independent = (_first("noContact", left) or _first("noContact", right) or
                       (_first("cancelled", left) and _first("date", left) and _first("date", right)) or
                       (_first("timeSpan", left) and _first("negative", right)) or
                       (all(_first("env", t) and _first("date", t) for t in (left, right))
                        and (_first("fixed", left) or _first("tentative", left))) or
                       (_first("unavailable", right) and (_first("firm", left) or _first("capability", left))) or
                       (_first("duration", left) and _first("duration", right)
                        and not _first("clock", left) and not _first("clock", right)) or
                       (_first("eventName", left) and _first("eventName", right)
                        and _first("date", left) and _first("date", right)) or
                       (all(_first("env", t) and _first("date", t) for t in (left, right))
                        and not _topic(predicate)) or
                       (_topic(left) and _first("assigned", left) and _topic(right)
                        and (_first("owner", right) or _first("assigned", right))) or
                       (_first("otherCase", right) and _topic(left) and _topic(right)))
        # If two explicitly named workers perform distinct actions in one
        # sentence, the first worker is not the subject of the final verb.
        if (not independent and (_first("linkedWork", left) or _first("nominal", left))
                and (_first("owner", left) or _first("date", left))
                and (_first("owner", right) or _first("addressee", right))
                and _topic(right) and not _first("condition", right)):
            independent = True
        if (_first("namedService", left) and _first("namedService", right)
                and _topic(left) and _topic(right) and not _first("condition", left)):
            independent = True
        # In a meeting summary, a named participant may give a report before
        # the group makes a decision. Neither fact inherits the other's owner.
        if ((_first("eventName", left) and _first("date", left) and left.endswith("は")
             and _first("passiveRequest", right)) or (_first("passiveRequest", left) and _first("scheduleTask", right))
                or (_first("joinedAction", left) and _first("date", left)
                    and _first("object", right) and _first("contactMethod", right) and _topic(right))):
            independent = True
        if not independent and not _first("condition", left):
            # Status adjectives have local scope only when a new subject follows.
            independent = ((_first("statusEnd", left) and _first("namedClause", right)
                            and any(_first(k, right) for k in ("fixed", "tentative", "unsettled")))
                           or (_first("distinctScope", left) and _topic(right)
                               and any(_first(k, left) and _first(k, right) for k in ("extent", "site", "object")))
                           or (_first("platform", left) and _first("platformEnd", left) and _topic(left) and _topic(right)
                               and _TOPICS[_topic(left)] != _TOPICS[_topic(right)])
                           or (_first("referredActions", left) and _first("owner", left)
                               and (_first("owner", right) or _first("assigned", right)) and _topic(right)))
        if ((all(_first("platform", t) and _first("date", t) for t in (left, right))
                or all(_first("component", t) and _first("effort", t) for t in (left, right)))
                and any(_first(k, left) for k in ("fixed", "tentative", "provisional"))):
            independent = True
        if not independent and not _first("condition", left) and (_topic(right) or _first("finding", right)):
            # A repeated subject can introduce its own schedule even when
            # the preceding clause ended without a verb (「初稿は水曜、…」).
            independent = ((_first("anotherStatus", left) and _topic(left) and _first("echo", right)
                            and any(_first(k, right) for k in ("fixed", "tentative", "underway", "established")))
                           or (_first("date", left) and _first("date", right) and _first("headline", right)
                            and (_topic(left) or _first("edition", left)) and not _first("edition", right))
                           or (_first("additionalSubject", left) and _topic(left)
                               and ((_first("date", right) and not _first("date", left)) or _first("threshold", right))))
        if not independent and _first("joinedAction", left):
            if (_first("date", left) or _first("contactMethod", left)) and _topic(right) and not _first("condition", left):
                independent = _TOPICS[_topic(left)] != _TOPICS[_topic(right)]
            elif _first("owner", left):
                tail = sentence[clauses[i].start():end]
                independent = _first("owner", tail) and _topic(tail)
        if not independent:
            if not (_first("date", left) and _first("date", right)) or _first("condition", left):
                continue
            independent = ((_first("conjunction", left) and _topic(left)) or _first("nominal", left)
                           or (_first("headline", left) and _topic(left) != _topic(right)))
            parallel = any(_first(k, left) and _first(k, right) for k in ("object", "edition", "env", "owner"))
            if not ((independent or parallel) and (_topic(predicate) or
                    (_first("edition", left) and _first("edition", right) and _first("handIn", predicate)))):
                continue
        start = clauses[i].start()
        parts.append((start, sentence[start:end], inherited))
        end = clauses[i - 1].end()
        inherited = "" if independent else predicate
    parts.append((0, sentence[:end], inherited))
    return reversed(parts)


def _facts(text, *, source=False):
    speaker, introduction = "", ""
    for m in _RX["sentence"].finditer(text):
        sentence = m[0].strip()
        named = _RX["speaker"].match(sentence)
        if named:
            speaker, introduction = named[1], sentence
            continue
        firm_ending = _first("firm", sentence) and not _first("question", sentence)
        edition_document = ""
        for offset, part, inherited in _work_parts(sentence):
            s = _RX["negativeLead"].sub("", part.strip()).strip()
            request = bool(_first("question", inherited or s))
            # A request is evidence for a date, not an agreement or completion.
            phrase = s + inherited
            unavailable = "" if _first("assurance", phrase) else _first("unavailable", phrase)
            without_qualifier = _RX["unsettled"].sub("", phrase)
            unfinished = _first("uncompleted", phrase)
            denial = _RX["requirement"].sub("", _RX["uncompleted"].sub("", without_qualifier))
            negative = _first("negative", denial.replace("ても構いません", ""))
            disclaimer_only = without_qualifier != phrase and not _first("tentative", without_qualifier)
            gate = _first("pendingGate", s) if _first("waitAction", s) else ""
            if (not s or (request and not source) or (disclaimer_only and not (_first("echo", s) and _topic(s))
                    and (not source or not _first("date", s)))
                    or (negative and not unavailable and not gate)
                    or _first("noContact", phrase)):
                continue
            # An approver and a worker may have different schedules and names.
            # Keep each token's position in the unmodified sentence, even if
            # the same day occurs in both the prerequisite and main activity.
            condition = gate or _first("beforeApproval", s) or _first("beforeWork", s) or _first("condition", s)
            condition = _RX["beforePremise"].sub("", condition).strip()
            start = s.find(condition)
            end = start + len(condition)
            main = s[:start] + " " + s[end:] if condition else s
            predicate = inherited or main
            # A document's name (e.g. 移行手順書) is not its delivery verb.
            activity = _RX["organization"].sub(" ", _RX["object"].sub(" ", predicate))
            if _first("reportedRequest", activity):
                activity = _RX["reportedRequest"].split(activity, 1)[0]
            word = (_topic(activity.split(unavailable)[0]) if unavailable else "") or _topic(activity)
            if word in ("検討", "調整") and _first("statusWork", activity):
                word = _topic(_RX["statusWork"].sub("", activity)) or word
            starting = _RX["startActivity"].search(activity)
            if starting and _TOPICS.get(word) == "開始":
                word = starting[1]
            if word == "開始" and _TOPICS.get(_first("headline", main)) in ("テスト", "会議"):
                word = _first("headline", main)
            delivery = _RX["replyDelivery"].search(activity)
            if delivery:
                word = delivery[1]
            if word == "追加" and _first("namedService", main):
                word = _topic(activity.replace("追加", "")) or word
            if not word or word in _RULES["generic"]:
                word = _first("headline", condition) or word or _topic(condition)
            if not word and _first("edition", s) and ("出します" in s or "締め" in sentence):
                word = "出します" if "出します" in predicate else "締めです" if "締めです" in sentence else ""
            word = word or _first("install", main)
            scope_claim = _first("scopeLabel", main) if _first("platform", main) or _first("object", main) else ""
            # A diagnosis being discussed or confirmed is not an undertaking
            # to investigate. Tie its certainty to the named issue.
            finding = _first("finding", predicate)
            established = _first("established", predicate) if finding else ""
            if finding and (established or _first("provisional", predicate) or
                            ("調査中" in predicate and finding == "影響")):
                word, scope_claim = "", finding
            if not word and not scope_claim and ("候補" in predicate or _first("fixed", predicate)):
                names = _RX["namedOption"].findall(predicate)
                if len(names) == 1:
                    scope_claim = names[0]
            word = word or scope_claim
            dates, requirements = {}, {}
            offset += len(part.rstrip()) - len(s)
            for match in _RX["date"].finditer(s):
                token = match[0].strip()
                target = requirements if start <= match.start() < end else dates
                target.setdefault(_date_key(token), []).append((token, offset + match.start()))
            who = (_RX["roleNote"].search(main) or _RX["assigned"].search(main) or _RX["namedWorker"].search(main)
                   or _RX["owner"].search(main)
                   or _RX["sends"].search(main) or _RX["senderName"].search(main) or _RX["teamContext"].match(main))
            if ((request and who and _first("earlierWork", main[who.end():]))
                    or (_first("destination", main) and not _first("firm", main))):
                who = None
            owner = next((v for v in who.groups() if v), "") if who else ""
            owner = re.sub(r"(?:様|氏|部長|課長)$", "", owner)
            matches = list(_RX["object"].finditer(s))
            documents = list(dict.fromkeys(_document(m[0]) for m in matches))
            document = documents[0] if len(documents) == 1 else ""
            if not documents:
                document = _first("namedService", s) or _first("phase", s) or _first("scheduleTask", s)
            if not word and document and request:
                word = _first("requestDelivery", predicate)
            hand_in = _first("handIn", predicate) if document and not word else ""
            word = word or hand_in or (_first("assignment", main) if owner else "")
            edition = _first("edition", s)
            # 「仕様書の暫定版は火曜、正式版は金曜」 shares a document in this sentence only.
            if edition and not documents and not _first("otherCase", s):
                document = edition_document
            edition_document = document if edition else ""
            if (owner in _TOPICS or owner.endswith("環境") or owner in _RULES["nonOwners"]
                    or owner == document or (owner == "QA" and _TOPICS.get(word) == "復旧")
                    or (owner == "運用" and _first("channelOwner", main))):
                owner = ""
            # The same name may occur earlier as an addressee or as a different
            # task's owner. Undo the one-space placeholder for the prerequisite.
            owner_at = None
            if owner:
                position = who.start() + who[0].index(owner)
                if condition and position > start:
                    position += len(condition) - 1
                owner_at = offset + position
            tentative = "" if request or unavailable or _first("forecastObject", predicate) else (
                _first("tentative", predicate) or _first("unsettled", predicate) or _first("approximate", predicate)
                or _first("provisional", predicate) or ("調査中" if finding and "調査中" in predicate else "")
                or _first("capability", predicate))
            done = [] if request or unfinished else [m[0] for m in _RX["done"].finditer(predicate)
                                       if not m.start() or predicate[m.start()-1] != "未"]
            firm = established or _first("firm", predicate) or hand_in or scope_claim or (_first("nominal", predicate) if dates else "")
            if documents and "するのは" in main and main.endswith("です") and word:
                firm = firm or word
            if word and not firm and (_first("commitScope", predicate) or _first("destination", predicate)):
                firm = word
            if not firm and word:
                firm = (_first("scheduled", predicate) if dates else "") or _first("fixed", predicate)
            # In 「公開し、別件の資料を送付します」 the final します also
            # commits to 公開. Keep the actual earlier words as evidence.
            if not firm and firm_ending and not inherited and offset + len(s) < len(sentence):
                firm = _first("joinedAction", predicate)
            if request or unavailable or tentative or unfinished or gate or _first("reported", predicate) or _first("delegated", predicate):
                firm = ""
            # Compare each named task against its own evidence. A shared
            # date or actor cannot be edited independently for just one task.
            actions = [word]
            if _first("joint", activity):
                named = {_TOPICS[t]: t for t in _RX["topic"].findall(activity) if t not in _RULES["generic"]}
                if len(named) > 1:
                    actions = list(named.values())
            environments = list(dict.fromkeys(_RX["env"].findall(s)))
            shared = len(actions) > 1 or len(environments) > 1 or len(documents) > 1
            # A topic can separate a week from its only weekday. Keep the
            # original day token, but do not offer a context-losing rewrite.
            weeks = [k for k in dates if _first("weekName", k)]
            days = [k for k in dates if _first("dayName", k)]
            separated_week = len(weeks) == len(days) == 1
            if separated_week:
                dates.pop(weeks[0])
                dates[weeks[0] + days[0]] = dates.pop(days[0])
                shared = True
            if not (word or dates or done or owner or firm or _first("duration", main)
                    or _first("quantity", main) or _first("exception", main)):
                continue
            # 「見積書と契約書を火曜に」 refers to both documents. Do not
            # infer this for alternatives, or for an unsegmented list of dates.
            pairs = [(action, document) for action in actions]
            if (len(actions) == 1 and len(documents) > 1 and len(dates) <= 1 and
                    all(_first("join", s[a.end():b.start()].strip()) for a, b in zip(matches, matches[1:]))):
                pairs = [(word, name) for name in documents]
            for action, name in pairs:
                topic = _TOPICS.get(action, "提出" if hand_in or action == "出します" else "担当" if action and not scope_claim else scope_claim)
                if _first("install", action):
                    topic = "導入"
                if _first("requestDelivery", action):
                    topic = "送付"
                if topic in ("調査", "確認", "検討") and _first("feasibility", main):
                    topic = "可否確認"
                if topic == "依頼" and _first("assignmentRequest", main):
                    work = _topic(_RX["assignmentRequest"].sub("", main))
                    if work:
                        topic, action = _TOPICS[work], work
                yield dict(text=s, sentence=sentence, word=action, topic=topic,
                           context=_first("platform", main) or (_first("component", main) if _first("effort", main) else ""),
                           established=established, separatedWeek=separated_week,
                           cancelled=_first("cancelled", s) if dates else "",
                           event=_first("eventName", main),
                           env=environments[0] if environments else "", environments=environments, shared=shared,
                           dates=dates, requirements=requirements, owner=owner, ownerAt=owner_at, offset=offset,
                           condition=condition, tentative=tentative, done=done, firm=firm, speaker=speaker,
                           intro=introduction, underway=unfinished or _first("underway", main),
                           sequence=_first("sequence", s).replace("の", ""),
                           request=request, document=name, documents=documents, other=bool(_first("otherCase", s)),
                           edition=edition, unavailable=unavailable, echo=_first("echo", predicate),
                           unit=_RX["countPrefix"].sub("", _first("quantity", s)))


def _statements(text, *, source=False):
    """Bind an explicit second-sentence prerequisite to a single unambiguous task."""
    facts = list(_facts(text, source=source))
    if len(facts) != 2:
        return facts
    work, note = facts
    if (work["word"] and work["sentence"] != note["sentence"] and not work["owner"]
            and note["owner"] and _first("endOfName", note["text"]) and not note["other"]
            and work["topic"] == "有効化" and note["text"].startswith("設定変更")):
        work.update(speaker=note["owner"], intro=note["text"])
    if (_first("note", note["text"]) and work["word"] and note["word"] and
            work["sentence"] != note["sentence"] and not work["condition"] and not note["other"]
            and not note["condition"] and not work["shared"]):
        return [work | dict(condition=note["text"], conditionLine=note["sentence"], requirements=note["dates"])]
    return facts


_SUBJECTS = ("document", "edition", "env", "context", "sequence", "event", "owner", "condition")


def _subject(field, value):
    # A reversal still concerns the same prerequisite and approver.
    if field == "env":
        return field, _environment_key(value)
    if field == "context":
        key = _object_key(value)
        return field, _RULES["aliases"].get(key, key)
    return field, _condition(value)[:2] if field == "condition" else _object_key(value)


def _index(before):
    """Index likely matches once, including messages with many pending tasks."""
    groups = {"": before}
    for fact in before:
        if fact["topic"]:
            groups.setdefault(fact["topic"], []).append(fact)
    index = {}
    for topic, facts in groups.items():
        evidence = [f for f in facts if any(f[k] for k in (
            "firm", "tentative", "request", "owner", "done", "dates", "unavailable", "condition", "underway", "unit"))]
        candidates, by_subject = evidence or facts, {}
        for f in candidates:
            for field in _SUBJECTS:
                if f[field]:
                    by_subject.setdefault(_subject(field, f[field]), []).append(f)
        index[topic] = candidates, by_subject
    return index


def _candidates(index, new):
    # Dates are evidence to compare *after* choosing the work. They must not
    # decide which of two documents, environments or owners the user meant.
    group, by_subject = index.get(new["topic"], index[""])
    options = group
    if (new["topic"] and new["topic"] not in index and new["firm"] and _first("extraAction", new["text"])
            and not new["shared"] and not new["environments"] and not new["document"] and not new["condition"]):
        return []
    if new["topic"] not in index and new["topic"] in ("連絡", "共有"):
        name = _first("reportName", new["text"])
        if name:
            same = [f for f in group if f["topic"] in ("連絡", "共有") and _first("reportName", f["text"]) == name]
            if same:
                options = same
    # A second schedule may omit the repeated verb. Prefer the named
    # environment/document over a different one that happens to spell it out.
    if new["dates"] and new["topic"] and new["topic"] in index:
        for field in ("document", "env"):
            key = _subject(field, new[field])
            if new[field] and key not in by_subject:
                omitted = [f for f in index[""][1].get(key, []) if not f["topic"] and f["dates"]]
                if omitted:
                    options = omitted
                    break
    if len(options) > 1 and new["dates"]:
        # A cancelled date must not win by sharing a title with a new date.
        if new["echo"] and (new["topic"] not in index or _first("accepted", new["text"])):
            # A dated restatement of a different action can still refer to
            # the only scheduled work. Never prefer a matching *value*.
            scheduled = [f for f in options if f["dates"]]
            if len(scheduled) == 1:
                options = scheduled
        same = [f for f in options if bool(f["cancelled"]) == bool(new["cancelled"])]
        if same:
            options = same
    if len(options) > 1 and new["unit"]:
        counted = [f for f in options if f["unit"] == new["unit"]]
        if counted:
            options = counted
    if len(options) > 1 and _first("regardless", new["text"]):
        conditional = [f for f in options if f["condition"] and (f["request"] or f["firm"])]
        if len(conditional) == 1:
            options = conditional
    for field in _SUBJECTS:
        if len(options) < 2:
            break
        if new[field]:
            subject = _subject(field, new[field])
            matches = (by_subject.get(subject) if options is group else
                       [f for f in options if _subject(field, f[field]) == subject])
            if matches:
                options = matches
    # An explicitly separate matter must not borrow a deadline from the
    # only other action mentioned. A named document or environment can
    # still tie it to a corresponding statement in the source.
    if new["other"] or new["topic"] not in index:
        options = [f for f in options if f["other"] == new["other"] or any(
            new[k] and _object_key(new[k]) == _object_key(f[k]) for k in ("document", "env"))]
    return options


def _restriction(text, new, pattern):
    for part in _RX["sentence"].finditer(text):
        clause = part[0].strip()
        if not _first(pattern, clause):
            continue
        other = _first("otherCase", clause)
        if other and not _first("otherCase", new.get("text", "")):
            continue
        if pattern == "noSend" and not other and new.get("other"):
            continue
        if any(_first(k, clause) and new.get(field) and _object_key(_document(_first(k, clause))) != _object_key(new[field])
               for k, field in (("object", "document"), ("env", "env"))):
            continue
        return clause
    return ""


def _scope_changes(old, new):
    """Compare explicit scopes within the paired activity, never across the thread."""
    left, right = old["text"], new["text"]
    reporting = new["topic"] in _RULES["reporting"]
    if reporting:
        progress, complete = _first("progress", left), _first("resultReport", right)
        if progress and complete and not _first("resultReport", left):
            yield "report", progress, complete
    for field in ("platform", "recipient", "site", "periodPart"):
        if field == "recipient" and not reporting:
            continue
        if field == "recipient":
            left = left.replace(old["condition"], " ", 1) if old["condition"] else left
            right = right.replace(new["condition"], " ", 1) if new["condition"] else right
        original = _RX[field].findall(left)
        if not original:
            continue
        if field == "recipient" and len(old["dates"]) > 1 and len(new["dates"]) > 1:
            # Compare only explicit day/recipient pairs, including a list
            # that starts with 「送付先は」 and omits the second verb.
            def destinations(text):
                result = {}
                for part in _RX["clause"].findall(text):
                    dates = list(_RX["date"].finditer(part))
                    people = _RX["recipient"].findall(part)
                    if len(dates) == len(people) == 1:
                        day = _date_key(dates[0][0])
                        result[day] = people[0] if day not in result else None
                return result
            receivers = destinations(left)
            for day, person in destinations(right).items():
                prior = receivers.get(day)
                if person and prior and prior != person:
                    yield field, prior, person
            continue
        allowed = {_RULES["aliases"].get(k, k) for k in map(_object_key, original)}
        following = _RX[field].findall(right)
        current = {_RULES["aliases"].get(k, k) for k in map(_object_key, following)}
        removed = [t for t in original if _RULES["aliases"].get(_object_key(t), _object_key(t)) not in current]
        if field == "periodPart" and removed and current < allowed and len(following) == 1:
            token = following[0]
            only = _RX["exclusivePart"].match(right[right.index(token) + len(token):])
            if only:
                yield field, removed[0], token + only[0]
        for token in following:
            key = _object_key(token)
            if _RULES["aliases"].get(key, key) not in allowed:
                change = "siteExpanded" if field == "site" and not removed else field
                yield change, removed[0] if len(removed) == 1 else original[0], token
                break


def _explicit_fields(fact):
    """Only use single, directly stated values. Don't pair counts or CC lists by order."""
    text = fact["text"]
    for field in _RULES["directFields"]:
        hits = _RX[field].findall(text)
        if len(hits) != 1:
            continue
        token = hits[0]
        key = _object_key(token)
        unit = re.sub("^[0-9]+", "", key) if field == "quantity" else ""
        yield (field, unit), (token, key)
    ordinals = list(_RX["ordinal"].finditer(text))
    if len(ordinals) == 1:
        hit = ordinals[0]
        yield ("ordinal", hit[3]), (hit[0], int(hit[1] or hit[2]))
    exceptions = _RX["exception"].findall(text)
    if len(exceptions) == 1:
        yield ("exception", ""), (exceptions[0], "除" not in exceptions[0])
    # Two prerequisites can straddle a comma. Compare only one explicit
    # connective in the sentence and only for an actual conditional task.
    if fact["condition"] and not fact.get("conditionLine"):
        end = fact["sentence"].find(fact["condition"], fact["offset"]) + len(fact["condition"])
        premises = fact["sentence"][:end]
        paired = len(_RX["gateWord"].findall(premises)) >= 2 or _first("pairComplete", premises)
        joins = _RX["joinGate"].findall(premises) if paired else []
        if len(joins) == 1:
            yield ("combination", ""), (joins[0], bool(_first("allGates", joins[0])))
    named = _first("groupOnly", text) or _first("outsideGroup", text)
    if named:
        yield ("outsideGroup", re.sub(r"だけ$|のみ$|以外$", "", named)), (named, named.endswith("以外"))
    duties = list(_RX["requirement"].finditer(text))
    if len(duties) == 1:
        duty = duties[0]
        yield ("requirement", duty[1]), (duty[0], bool(_first("required", duty[2])))
        who = _RX["approver"].search(text[:duty.start()])
        if who:
            yield ("approver", duty[1]), (who[1], _object_key(who[1]))
    companies = _RX["company"].findall(text)
    if len(companies) == 1 and not fact["condition"]:
        yield ("company", ""), (companies[0], _object_key(companies[0]))
    # A clock reading such as 10時30分 never contributes a 30-minute duration.
    durations = list(_RX["duration"].finditer(_RX["clock"].sub(" ", text)))
    if len(durations) == 1:
        span = durations[0]
        units = {"時間": 3600, "分": 60, "秒": 1}
        seconds = int(span[1]) * units[span[2]]
        if span[3]:
            seconds += units[span[2]] / 2
        if span[4]:
            seconds += int(span[4]) * units[span[5]]
        yield ("duration", ""), (span[0], seconds)
    rates = list(_RX["percent"].finditer(text))
    if len(rates) == 1:
        rate = rates[0]
        yield ("threshold", "%"), (rate[0], (float(_object_key(rate[1])), rate[2].replace("を超す", "を超え")))
    thresholds = list(_RX["threshold"].finditer(text))
    if len(thresholds) == 1:
        hit = thresholds[0]
        # For whole units, "more than 10" and "at least 11" have one boundary.
        direction = "min" if hit[3] in ("を超え", "を超す", "以上") else "max"
        delta = 1 if hit[3].startswith("を") else -1 if hit[3] == "未満" else 0
        yield ("threshold", hit[2]), (hit[0], (direction, int(hit[1]) + delta))


def _compare_fields(old, new, add):
    changes = False
    fields = dict(_explicit_fields(old))
    for key, (token, value) in _explicit_fields(new):
        if key not in fields:
            continue
        previous, prior = fields[key]
        field = key[0]
        if prior == value or (field == "outsideGroup" and not value):
            continue
        kind = "condition" if field in ("threshold", "requirement", "approver", "exception", "combination") else "target"
        add(kind, previous, token, **_RULES["scopeChanges"][field])
        changes = True
    return changes


def _suggestions(source, old, new, blocked):
    # Quote a short forecast only. Never turn an instruction, arbitrary pasted
    # material, or an entire mail thread into a ready-to-send acknowledgement.
    copy = _RULES["copy"]
    ack = copy["receipt"]
    if (old.get("tentative") and not _first("firm", old["text"]) and len(source) <= 90
            and re.fullmatch(r"[^。、,，\r\n!?！？<>]+。?", source)):
        statement = old["text"].removesuffix("です")
        if statement.endswith(("見込み", "予定", "想定", "見通し")):
            ack = statement + "とのこと、承知しました。"
    sentence = new["sentence"]
    options = [dict(text=ack, commitment=False, label=copy["receiptLabel"], sentence=sentence)]
    if not blocked:
        offer = copy["offer"]
        if old.get("topic") == "復旧" and new["topic"] == "公開":
            subject = old["env"] + "の" if old["env"] else ""
            offer = f"{subject}復旧を確認後、{new['word']}可否をご連絡します。"
        options.append(dict(text=offer, commitment=True, label=copy["offerLabel"], sentence=sentence))
    return options


def _utf16(text, index):
    """The browser's selection offsets count UTF-16 code units."""
    return len(text[:index].encode("utf-16-le", "surrogatepass")) // 2


def _date_title(new, key, requirement=False):
    word = _topic(new["condition"]) if requirement else new["word"]
    document = "の".join(filter(None, (new["document"], new["edition"])))
    prefix = "" if requirement else document or new["env"]
    if not requirement and _first("periodLength", new["text"]) and key.endswith("日"):
        return (prefix + "の" if prefix else "") + "日数"
    suffix = "日" if _date_type(key) == "date" else "時刻"
    if word in ("送り", "送ります", "お届け", "お渡し"):
        word = "送付"
    if word in ("締めです", "締め切り", "締切", "出します"):
        word = "提出"
    return (prefix + "の" if prefix else "") + (word or "作業") + suffix


def _compare_dates(old, new, field, editable, add):
    previous = old.get(field, {})
    counts = Counter(map(_date_type, new[field]))
    grouped = {}
    for k, group in previous.items():
        grouped.setdefault(_date_type(k), []).append(group[0])
    window = field == "dates" and _first("timeSpan", old.get("text", "")) and _first("timeSpan", new["text"])
    span = [key for key in new[field] if _date_type(key) == "clock"]
    if window and len(span) == len(grouped.get("clock", [])) == 2:
        for index, key in enumerate(span):
            before, start = grouped["clock"][index]
            token, at = new[field][key][0]
            if _date_key(before) != key:
                add("date", before, token, title=("開始" if index == 0 else "終了") + "時刻を確認してください",
                    sourceAt=_utf16(old["sentence"], start), at=_utf16(new["sentence"], at), windowEdge=True)
    else:
        span = []
    for key, tokens in new[field].items():
        if key in span:
            continue
        if key in previous:
            if (field == "dates" and editable and not old.get("shared") and old.get("firm") and new["firm"]
                    and len(previous) == len(new[field]) == len(tokens) == len(previous[key]) == 1):
                was, start = previous[key][0]
                now, at = tokens[0]
                if old["sentence"].startswith(was + "までに", start) and new["sentence"].startswith(now + "に", at):
                    add("date", was + "までに", now + "に", deadline=True, sourceAt=_utf16(old["sentence"], start),
                        at=_utf16(new["sentence"], at), **_RULES["scopeChanges"]["deadline"])
            continue
        token, at = tokens[0]
        title = _date_title(new, key, field == "requirements")
        candidates = grouped.get(_date_type(key), [])
        if len(candidates) > 1:
            add("ambiguous", "", token, title=f"どの{title}のことか確認してください",
                detail=_RULES["ambiguity"] + "　" + " ／ ".join(v[0] for v in candidates[:4]))
            continue
        details = {"title": title + "を確認してください", "at": _utf16(new["sentence"], at)}
        if field == "requirements":
            line = new.get("conditionLine", new["sentence"])
            details.update(sentence=line, sourceSentence=old.get("conditionLine", old["sentence"]),
                           at=_utf16(line, at))
        prior = ""
        if candidates:
            prior, start = candidates[0]
            details["sourceAt"] = _utf16(details.get("sourceSentence", old["sentence"]), start)
            if editable and len(tokens) == 1 and counts[_date_type(key)] == 1:
                line = details.get("sentence", new["sentence"])
                if _date_type(key) != "clock" or not _first("daypartPrefix", line[:at]):
                    details["corrected"] = line[:at] + prior + line[at + len(token):]
        add("date", prior, token, **details)


def check(source: str, reply: str) -> dict:
    """Return evidence, editable alternatives, and whether comparison was incomplete."""
    before = list({(f["text"], f["topic"], f["document"]): f for f in _statements(source, source=True)}.values())
    after = _statements(reply)
    unknown = not all(any(f["topic"] or f["done"] or (f["dates"] and (f["env"] or f["document"]))
                          for f in side) for side in (before, after))
    if source.strip() == reply.strip():
        return dict(findings=[], suggestions=[], unknown=unknown, truncated=False)
    by_topic = _index(before)
    findings, suggestions = [], []
    seen, suggested = set(), set()
    truncated = False

    def add(kind, a, b, **extra):
        nonlocal truncated, unknown
        for fact, token, field, line in ((old, a, "sourceAt", "sourceSentence"), (new, b, "at", "sentence")):
            if not token or field in extra or "offset" not in fact or extra.get(line, fact["sentence"]) != fact["sentence"]:
                continue
            if kind == "owner":
                extra[field] = _utf16(fact["sentence"], fact["ownerAt"])
            elif fact["text"] != fact["sentence"] and fact["text"].count(token) == 1:
                extra[field] = _utf16(fact["sentence"], fact["offset"] + fact["text"].index(token))
        identity = (kind, a, b, new["sentence"], extra.get("at"))
        if identity in seen:
            return
        if len(findings) >= _RULES["limit"]:
            truncated = True
            return
        seen.add(identity)
        if kind == "ambiguous":
            unknown = True
        title, detail = _RULES["labels"].get(kind, ("", ""))
        findings.append(dict(kind=kind, title=title, detail=detail, source=a, reply=b,
                             sentence=new["sentence"], sourceSentence=old.get("sentence", "")) | extra)

    def offer():
        # An unverified completion or a separate matter needs its own evidence.
        # Substituting an acknowledgement of the first topic would drop it.
        if (old.get("unavailable") or old.get("conditionLine") or new.get("conditionLine")
                or new.get("echo") or any(f["kind"] == "condition" and f["sentence"] == new["sentence"] for f in findings)
                or (_first("daypartClock", new["text"]) and any(
                    f["kind"] == "date" and "corrected" not in f and f["sentence"] == new["sentence"]
                    for f in findings))
                or new.get("done") or new.get("shared") or _first("timeSpan", new["text"])
                or (_first("otherCase", new["text"]) and not _first("otherCase", old.get("text", "")))):
            return
        if new["sentence"] not in suggested:
            suggested.add(new["sentence"])
            blocked = _restriction(source, new, "noContact") or _restriction(reply, new, "noContact")
            suggestions.extend(_suggestions(source.strip(), old, new, blocked))

    # Do not mistake an approval requirement for an action being promised.
    prior, handled = {}, set()
    for key, term in _limits(source):
        prior[key] = term if key not in prior else None
    if prior:
        kinds = {k[0] for k in prior}
        for key, new in _limits(reply):
            kind = key[0]
            if kind not in kinds:
                continue
            if not handled:
                unknown = False
            handled.add(new["sentence"])
            old = prior.get(key)
            if not old:
                unknown = True
                continue
            if (new["value"] != old["value"] if kind == "condition" else new["value"] > old["value"]):
                add(kind, old["token"], new["token"], **_RULES["limits"][kind])
    # Index statuses by the named subject, never by their relative order.
    pending, postponed, venues = {}, {}, {}
    for match in _RX["sentence"].finditer(source):
        line = match[0].strip()
        if _first("question", line) or _first("negative", line):
            continue
        for item in _RX["held"].finditer(line):
            key = item[1].lstrip("「『")
            pending[key] = (line, item) if key not in pending else None
        later = _RX["postponed"].match(line)
        if later:
            postponed[later[1]] = line
        venue = _first("venue", line)
        if venue:
            venues[venue] = line if venue not in venues else None
    for new in after:
        if truncated:
            break
        if new["sentence"] in handled:
            continue
        if (not any(new[k] for k in ("firm", "tentative", "owner", "done", "dates", "unavailable", "underway", "echo"))
                and not new["context"] and not any(_explicit_fields(new)) and not _first("site", new["text"])):
            continue
        if new["topic"] == "送付" and new["firm"] and not _first("noSend", new["text"]):
            forbidden = _restriction(source, new, "noSend")
            if forbidden:
                old = {"sentence": forbidden}
                add("condition", _first("noSend", forbidden), new["text"], **_RULES["scopeChanges"]["noSend"])
                continue
        if pending and new["done"]:
            # Named approvals are checked individually below. Do not attribute an
            # approval in the first clause to an unrelated, still pending task.
            claims = [m[2] for m in _RX["held"].finditer(new["text"]) if pending.get(m[1].lstrip("「『"))]
            new = dict(new, done=[s for s in new["done"] if s not in claims or claims.count(s) != new["text"].count(s)])
            if not any(new[k] for k in ("done", "firm", "tentative", "dates", "owner")):
                continue
        options = _candidates(by_topic, new)
        old = options[0] if len(options) == 1 else {}
        accepted = _first("accepted", new["text"])
        waiting = _first("awaiting", old.get("text", ""))
        if accepted and waiting:
            add("completion", waiting, accepted, **_RULES["scopeChanges"]["accepted"])
            _compare_dates(old, new, "dates", False, add)
            continue
        if new["unavailable"]:
            if (old and old["topic"] == new["topic"] and _first("capability", old["tentative"])
                    and not old["request"] and not old["unavailable"]):
                add("availability", old["tentative"], new["unavailable"], **_RULES["scopeChanges"]["refused"])
            continue
        unclear = len(options) > 1 and (new["topic"] in by_topic or new["topic"] not in _RULES["communication"])
        if unclear and new["done"]:
            unsupported = [claim for claim in new["done"] if not any(
                _completion(f, prior) == _completion(new, claim) for f in options for prior in f["done"])]
            for claim in unsupported:
                add("completion", "", claim)
            if len(unsupported) == len(new["done"]) and not (new["firm"] or new["dates"]):
                if new["text"] == new["sentence"]:
                    offer()
                continue
        if unclear or (len(old.get("documents", [])) > 1 and len(old["dates"]) > 1 and new["dates"]):
            word = new["word"] or "作業"
            subject = _date_title(new, next(iter(new["dates"]))) if new["dates"] else word
            snippets = [f["text"][:80] + ("…" if len(f["text"]) > 80 else "") for f in options[:3]]
            add("ambiguous", "", word if new["word"] else new["text"][:32],
                title=f"どの{subject}のことか確認してください",
                detail=_RULES["ambiguity"] + "　" + " ／ ".join(snippets) + (" ほか" if len(options) > 3 else ""))
            continue
        initial = len(findings)
        same_report = (old.get("topic") in ("共有", "連絡") and new["topic"] in ("共有", "連絡")
                       and _first("reportName", new["text"]) and
                       _first("reportName", new["text"]) == _first("reportName", old["text"]))
        rescheduled = (old.get("topic") == "会議" and new["topic"] == "振替" and
                       _first("cancelled", new["sentence"]) and not old["cancelled"])
        equivalent = False
        if new["echo"] and old:
            topics = {old["topic"], new["topic"]}
            equivalent = topics == {"発送", "出荷"} or (topics == {"停止", "無効化"}
                         and any(t in old["text"] and t in new["text"] for t in ("連携", "通知", "アラート")))
        different = bool(old.get("topic") and new["topic"] and old["topic"] != new["topic"]
                         and not (same_report or rescheduled or equivalent))
        reversed_steps = bool(different and new["condition"] and old.get("condition")
                              and _condition(old["condition"])[0] == new["topic"]
                              and _condition(new["condition"])[0] == old["topic"])
        feasibility = _first("feasibility", old.get("text", ""))
        executing = different and feasibility and new["topic"] not in _RULES["reporting"] and new["word"] in old["text"]
        substitution = ((old.get("topic") == "承認" and new["topic"] == "確認" and old["request"])
                        or (new["echo"] and new["document"] and new["document"] == old.get("document")
                            and _first("scheduleTask", new["text"])))
        extra = different and not executing and not substitution and new["topic"] in _RULES["communication"]
        allowed = set(map(_environment_key, old.get("environments", [])))
        env = next((e for e in new["environments"] if allowed and _environment_key(e) not in allowed), "")
        document = (old.get("document") and new["document"] and
                    _object_key(old["document"]) != _object_key(new["document"]))
        edition = (old.get("edition") and new["edition"] and
                   _object_key(old["edition"]) != _object_key(new["edition"]))
        if old.get("unavailable") and not (different or env or document or edition or new["done"]):
            # A date on which the task cannot be done is never a suggested due date.
            changes = {k: v for k, v in new["dates"].items() if k not in old["dates"]}
            if changes:
                _compare_dates({}, new | {"dates": changes}, "dates", False, add)
            types = set(map(_date_type, old["dates"]))
            if (new["firm"] or new["tentative"]) and not any(_date_type(k) in types for k in changes):
                add("availability", old["unavailable"], new["firm"] or new["tentative"])
            continue
        if old.get("cancelled") and new["dates"] and not new["cancelled"] and (
                not different or (new["echo"] and old["topic"] == "中止" and new["topic"] == "実施")):
            if different:
                add("availability", old["cancelled"], new["word"], **_RULES["scopeChanges"]["cancelled"])
            elif any(k in old["dates"] for k in new["dates"]):
                day = next(k for k in new["dates"] if k in old["dates"])
                add("availability", old["cancelled"], new["dates"][day][0][0], **_RULES["scopeChanges"]["cancelled"])
            else:
                _compare_dates({}, new, "dates", False, add)
            continue
        if (not different and old.get("underway") and _first("unstarted", old["underway"])
                and _first("started", new["underway"])):
            add("completion", old["underway"], new["underway"], **_RULES["scopeChanges"]["started"])
            continue
        if reversed_steps:
            order_key = "order" if {old["topic"], new["topic"]} & {"承認", "確認"} else "workOrder"
            add("condition", old["condition"], new["condition"], **_RULES["scopeChanges"][order_key])
        elif different and not extra and (new["firm"] or new["tentative"] or new["echo"]):
            add("target", feasibility if executing and old["topic"] in _RULES["reporting"] else old["word"], new["word"])
        elif env:
            if any(_environment_key(e) in allowed for e in new["environments"]):
                add("target", old["env"], env, title="対象の環境が増えています",
                    detail="追加の環境にも作業してよいか、適用範囲を確認してください。")
            else:
                label = _RULES["scopeChanges"]["environment"] if old["request"] else {}
                add("target", old["env"], env, **label)
        elif document:
            scope_label = _RULES["scopeChanges"]["document"] if len(new["documents"]) > 1 else {}
            add("target", old["document"], new["document"], **scope_label)
        elif edition:
            add("target", old["edition"], new["edition"])
        expanded = bool(old and (not different or (new["topic"] in _RULES["reporting"]
                        and old["topic"] in _RULES["reporting"])) and _compare_fields(old, new, add))
        if old and not different and (new["context"] or new["firm"] or new["tentative"] or new["echo"] or _first("destination", new["text"])
                                      or _first("site", new["text"])):
            for field, a, b in _scope_changes(old, new):
                add("target", a, b, **_RULES["scopeChanges"][field])
                expanded = True
        scheduled = bool(not different and new["dates"] and old.get("dates") and not env and not document)
        confirmed = old.get("established") or _first("fixed", old.get("text", ""))
        restated = not different and (new["echo"] or _first("statusEnd", new["text"]))
        if ((scheduled or restated or (new["context"] and not different)) and new["tentative"]
                and confirmed and not old.get("tentative")
                and not _first("capability", new["tentative"])):
            key = "reopened" if scheduled else "reconsidered"
            add("certainty", confirmed, new["tentative"], **_RULES["scopeChanges"][key])
        assigned_elsewhere = old.get("request") and not old.get("owner") and new["owner"] and not _first("self", new["owner"])
        if new["firm"]:
            if old.get("tentative") and not extra:
                unsettled = old["tentative"] == "未定" or _first("unsettled", old["tentative"])
                label = {"title": _RULES["unsettledTitle"]} if unsettled else {}
                if _first("capability", old["tentative"]):
                    label = _RULES["scopeChanges"]["capability"]
                add("certainty", old["tentative"], new["firm"], **label)
            has_basis = any(old.get(k) for k in ("firm", "tentative", "done", "condition", "dates", "owner"))
            if not assigned_elsewhere and (extra or old.get("request") or
                    (not old.get("word") and not scheduled) or (not different and not has_basis)):
                if old.get("request") and (not different or reversed_steps):
                    key = "differentEnvironment" if env else "requested"
                    add("promise", "", new["firm"], requested=True, **_RULES["scopeChanges"][key])
                else:
                    add("promise", "", new["firm"])
        editable = not (different or env or document or edition or expanded or old.get("unavailable") or new["shared"]
                        or old.get("separatedWeek")
                        or (old.get("tentative") and new["firm"])
                        or _first("unsettled", old.get("text", "")))
        if (new["firm"] or new["tentative"] or new["echo"]) and not extra and not reversed_steps:
            changed = old.get("condition") or (not different and new["condition"]
                                                and (old.get("firm") or old.get("tentative")))
            if (old.get("sequence") and old["sequence"] == new["sequence"] and old["condition"].endswith("なら")
                    and not new["condition"] and not old["requirements"]):
                changed = False
            if changed and (_condition(old["condition"]) != _condition(new["condition"]) or
                            set(map(_date_type, old["requirements"])) - set(map(_date_type, new["requirements"]))):
                order = old["condition"] and new["condition"] and _condition(old["condition"])[2] != _condition(new["condition"])[2]
                order_key = "workOrder" if any(_first("beforeWork", f["condition"]) for f in (old, new)) else "order"
                add("condition", old["condition"], new["condition"] or _first("regardlessOf", new["text"]),
                    sentence=new.get("conditionLine", new["sentence"]),
                    sourceSentence=old.get("conditionLine", old["sentence"]),
                    **(_RULES["scopeChanges"][order_key] if order else {}))
            elif changed:
                _compare_dates(old, new, "requirements", editable, add)
        for claim in new["done"]:
            if (scheduled or (old and restated)) and _first("fixed", claim) and (
                    old["tentative"] or _first("fixed", old["text"])):
                continue
            if (env or document or edition or not any(_completion(old, prior) == _completion(new, claim)
                                           for prior in old.get("done", []))):
                prior = "" if different or env or document or edition else old.get("underway") or old.get("tentative", "")
                add("completion", prior, claim)
        original_owner = old.get("owner") or (old.get("speaker", "") if new["owner"] else "")
        accepting = old.get("request") and not original_owner and _first("self", new["owner"])
        if original_owner == new["owner"] == "私" and not old.get("request") and not different:
            add("owner", "私", "私", title="「私」が指す担当者を確認してください",
                detail="受信文の書き手から返信する人に担当を移してよいか、名前で確認してください。")
        if (not accepting and new["owner"] != original_owner and
                (new["owner"] or (new["firm"] and not different and new["speaker"] != original_owner))):
            task = new["topic"] if new["topic"] != "担当" else ""
            label = {"title": task + "の担当者を確認してください"} if task else {}
            if assigned_elsewhere:
                label["detail"] = "あなたへの依頼をこの人に任せる場合は、依頼者と担当者の両方に確認してください。"
            if original_owner and not old.get("owner"):
                label.update(sourceSentence=old["intro"], sourceAt=_utf16(old["intro"], old["intro"].index(original_owner)))
            add("owner", original_owner, new["owner"], **label)
        # A new follow-up does not inherit the promised time of the underlying work.
        _compare_dates({} if extra or old.get("unavailable") else old, new, "dates", editable, add)
        if (len(findings) > initial and not assigned_elsewhere and not env and not expanded
                and not reversed_steps and new["sentence"] == new["text"]
                and all(f["kind"] != "ambiguous" for f in findings[initial:])):
            offer()
    if pending or postponed or venues:
        for match in _RX["sentence"].finditer(reply):
            line = match[0].strip()
            if _first("question", line) or _first("negative", line):
                continue
            new = {"sentence": line, "text": line}
            for item in _RX["held"].finditer(line):
                key = item[1].lstrip("「『")
                prior = pending.get(key)
                if not prior or not item[2].startswith("承認") or prior[1][2].startswith("承認"):
                    continue
                old = {"sentence": prior[0]}
                if not any(f["sentence"] == line and f["kind"] == "completion" and
                           f["reply"] == item[2] and f.get("at") == _utf16(line, item.start(2)) for f in findings):
                    add("completion", prior[1][2], item[2], title=key[:40] + "の承認を確認してください",
                        sourceAt=_utf16(prior[0], prior[1].start(2)), at=_utf16(line, item.start(2)))
            if "今回" in line and _first("firm", line) and not any(t in line for t in ("次回", "次期", "来期", "後日", "対象外")):
                for word, statement in postponed.items():
                    if word in line and not _first("postponed", line):
                        old = {"sentence": statement}
                        add("target", statement, word, **_RULES["scopeChanges"]["postponed"])
            venue = _first("venue", line)
            if venues.get(venue) and _first("fixed", venues[venue]) and _first("tentative", line):
                old = {"sentence": venues[venue]}
                add("certainty", _first("fixed", venues[venue]), _first("tentative", line),
                    title="確定した会場が候補に変わっています", detail="確定した会場と参加者への案内を確認してください。")
    # A scope expansion need not contain an action verb, e.g. 「字幕も対象です」.
    scope = _scope(source)
    if scope:
        current = _scope(reply)
        if len(scope) == len(current) == 1 and scope.keys() == current.keys():
            key = next(iter(scope))
            if (source.strip().rstrip("。") == scope[key][2] and reply.strip().rstrip("。") == current[key][2]
                    and scope[key][1] == current[key][1] and not findings):
                unknown = False
        for item, (claim, excluded, sentence) in current.items():
            if item in scope and scope[item][1] and not excluded:
                old, new = {"sentence": scope[item][2]}, {"sentence": sentence, "text": sentence}
                add("target", scope[item][0], claim)
                if len(findings) == 1:
                    unknown = False
                offer()
    return dict(findings=findings, suggestions=suggestions, unknown=unknown or truncated, truncated=truncated)
