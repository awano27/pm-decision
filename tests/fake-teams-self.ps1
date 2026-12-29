<#
  Test double for tools/teams-self.ps1: same parameters and JSON output, but the
  "self chat" is a JSON file ($env:KIMERU_FAKE_CHAT) instead of the Teams window.
#>
param(
  [Parameter(Mandatory = $true)][string]$Action,
  [string]$Text = '',
  [string]$ChatId = '',
  [string]$TextFile = '',
  [string]$Numbers = '',
  [string]$Preview = '',
  [int]$Count = 5,
  [switch]$Send,
  [switch]$Interactive   # read: accepted like the real script (the fake has no screen to open)
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$path = $env:KIMERU_FAKE_CHAT
$chat = if (Test-Path $path) { Get-Content $path -Raw -Encoding UTF8 | ConvertFrom-Json } else { [pscustomobject]@{ messages = @() } }
function Out-Json($o) { $o | ConvertTo-Json -Compress -Depth 5 }
# testreply: the same whitelist as tools/teams-self.ps1 (tests/test_check_self_reply.py compares the two strings)
$ReplyWhitelist = '^(OK|NG|保留|詳細|聞き返し|違う|不要|着手|完了|延期|送った|再実行|済) ?(#)?([1-9][0-9]{2})( [^\r\n]{1,12})?$|^(停止|再開)$'
function Save { $chat | ConvertTo-Json -Depth 5 | Set-Content -Path $path -Encoding UTF8 }

switch ($Action) {
  'post' {
    if (-not $Text.StartsWith('[kimeru')) { Out-Json @{ ok = $false; error = 'refusing' }; exit 2 }
    $Text = $Text -replace '\\n', "`r`n"
    $messageId = ''
    if ($Send) {
      $chat.messages = @($chat.messages) + $Text
      $messageId = 'fake-' + $chat.messages.Count
      Save
    }
    Out-Json @{ ok = $true; typed = $true; sent = [bool]$Send
                readback = @{ matched = [bool]$Send; message_id = $messageId } }
  }
  'testreply' {
    # the same refusals as the real script, before anything is written: the whitelist, no line break or backslash, a number of this run
    if ($TextFile) { $Text = [IO.File]::ReadAllText($TextFile, (New-Object Text.UTF8Encoding $false)) }
    if ($Text -match '[\\\r\n]' -or $Text -cnotmatch $ReplyWhitelist) { Out-Json @{ ok = $false; error = 'testreply: the text is not on the whitelist; nothing typed'; typed = $false; sent = $false }; exit 2 }
    $allowed = @(([string]$Numbers -split ',') | Where-Object { $_ -match '^[1-9][0-9]{2}$' } | ForEach-Object { [int]$_ })
    if (-not $allowed.Count) { Out-Json @{ ok = $false; error = 'testreply: no number of this run was given; nothing typed'; typed = $false; sent = $false }; exit 2 }
    $mNum = [regex]::Match($Text, '[1-9][0-9]{2}')
    if ($mNum.Success -and ([int]$mNum.Value -gt 998 -or $allowed -notcontains [int]$mNum.Value)) { Out-Json @{ ok = $false; error = 'testreply: the number is not one this run posted; nothing typed'; typed = $false; sent = $false }; exit 2 }
    $chat.messages = @($chat.messages) + $Text
    Save
    Out-Json @{ ok = $true; typed = $true; sent = $true; readback = @{ matched = $true; message_id = 'fake-' + $chat.messages.Count } }
  }
  'read' {
    # like the real screen: only the last KIMERU_FAKE_TAIL messages are visible, and consecutive identical lines are folded into one
    $msgs = @($chat.messages)
    $tail = [int]$env:KIMERU_FAKE_TAIL
    if ($tail -gt 0 -and $msgs.Count -gt $tail) { $msgs = @($msgs | Select-Object -Last $tail) }
    $tl = New-Object System.Collections.Generic.List[string]
    foreach ($m in $msgs) {
      $first = ($m -split "`r?`n")[0].Trim()
      $c = $null
      if ($first -match '^\[kimeru #(\d+)\]') { $c = "P:" + $Matches[1] }
      elseif ($first -match '^\[kimeru 詳細 #(\d+)\]') { $c = "D:" + $Matches[1] }
      elseif ($first -match '^\[kimeru 未送信((?:\s+#\d+)+)\]') { $nums = @([regex]::Matches($Matches[1], '\d+') | ForEach-Object { $_.Value }); $c = 'U:' + ($nums -join ',') }
      elseif ($first -match '^\[kimeru 回答候補 #(\d+) ([0-9a-f]{16})\]') { $c = 'Q:{0}:{1}' -f $Matches[1], $Matches[2] }
      elseif ($first -match '^\[kimeru 期限((?:\s+#\d+)+)\]') { $nums = @([regex]::Matches($Matches[1], '\d+') | ForEach-Object { $_.Value }); $c = 'K:' + ($nums -join ',') }
      elseif ($first -match '^\[kimeru 試験 #(\d+)\]') { $c = "T:" + $Matches[1] }
      elseif ($first -match '^\[kimeru 試験 実行 #(\d+)(?:\s+(\d+))?\]') { $c = 'TX:{0}:{1}' -f $Matches[1], $(if ($Matches[2]) { [int]$Matches[2] } else { 0 }) }
      elseif ($first -match '^\[kimeru 確認 S(\d+)\]') { $c = 'S:' + $Matches[1] }
      elseif ($first -match '^\[kimeru 実行 #(\d+)(?:\s+(\d+))?\]') { $c = 'X:{0}:{1}' -f $Matches[1], $(if ($Matches[2]) { [int]$Matches[2] } else { 0 }) }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC).Trim() -match '^(停止|再開)$') { $c = 'C:' + $Matches[1] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC).Trim() -match '^休み\s+(\S+)$') { $c = 'C:休み ' + $Matches[1] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^再実行\s*#?(\d+)\s*[-ー−‐‑‒–—―─ｰ]\s*(\d+)\s*[.。!！]*$') { $c = 'R:再実行 {0}-{1}' -f $Matches[1], $Matches[2] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^再実行\s*#?(\d+)(\s*[^\d\s.。!！]{1,6}\s*|\s+)(\d*)\s*[.。!！]*$') { $c = 'R:再実行形式 {0} {1}' -f $Matches[1], (($Matches[2] + $Matches[3]).Trim()) }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^(?i)(OK|NG|保留|聞き返し|詳細|再実行|済|不要)\s*#?(\d+)$') { $c = 'R:{0} {1}' -f $Matches[1].ToUpper(), $Matches[2] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^(?i)保留\s*#?(\d+)\s+(\S{1,10})$') { $c = 'R:保留 {0} {1}' -f $Matches[1], $Matches[2] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^(着手|完了)\s*#?(\d+)(?:\s+(\d+))?\s*[.。!！]*$') { $c = if ($Matches[3]) { 'R:{0} {1} {2}' -f $Matches[1], $Matches[2], $Matches[3] } else { 'R:{0} {1}' -f $Matches[1], $Matches[2] } }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^延期\s*#?(\d+)\s+(\S{1,10})\s*[.。!！]*$') { $c = 'R:延期 {0} {1}' -f $Matches[1], $Matches[2].TrimEnd('.', '。', '!', '！') }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^違う\s*#?(\d+)(?:\s+(\d+))?$') { $c = if ($Matches[2]) { 'R:違う {0} {1}' -f $Matches[1], $Matches[2] } else { 'R:違う {0}' -f $Matches[1] } }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^(正しい|違う)\s*S(\d+)$') { $c = 'R:{0} S{1}' -f $Matches[1], $Matches[2] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^送る\s*#?(\d+)\s*[.。!！]*$') { $c = 'R:送る {0}' -f $Matches[1] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^(回答|別件)\s*#?([1-9][0-9]*)\s*[.。!！]*$') { $c = 'R:{0} {1}' -f $Matches[1], $Matches[2] }
      elseif ($first.Normalize([Text.NormalizationForm]::FormKC) -match '^送った\s*#?(\d+)\s*[.。!！]*$') { $c = 'R:送った {0}' -f $Matches[1] }
      if ($c -and ($tl.Count -eq 0 -or $tl[$tl.Count - 1] -ne $c)) { $tl.Add($c) }
    }
    Out-Json @{ ok = $true; posts = @(); replies = @(); timeline = @($tl) }
  }
  'status' {
    # N2: KIMERU_FAKE_TEAMS = window (the default) | tray (the process runs, no window on screen) | none (not running)
    $st = if ($env:KIMERU_FAKE_TEAMS) { $env:KIMERU_FAKE_TEAMS } else { 'window' }
    $win = [bool]($st -eq 'window')
    # N5: self_open: the fake's self chat is open whenever its window is shown (as selfChatOpen)
    Out-Json @{ ok = $true; teams = $win; teams_process = [bool]($st -ne 'none'); teams_window = $win; selfChatOpen = $win; self_open = $win }
  }
  'chats' {
    if ($env:KIMERU_FAKE_TEAMS -in 'tray', 'none') { Out-Json @{ ok = $false; error = 'Teams window not found' }; exit 2 }
    $f = $env:KIMERU_FAKE_CHATS
    $rows = if ($f -and (Test-Path $f)) { @((Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json).chats) } else { @() }
    Out-Json @{ ok = $true; chats = @($rows | ForEach-Object { @{ id = $_.id; kind = $_.kind; title = $_.title; preview = $_.preview; time = $_.time; unread = [bool]$_.unread; mention = [bool]$_.mention } }) }
  }
  'readchat' {
    $f = $env:KIMERU_FAKE_CHATS
    $c = if ($f -and (Test-Path $f)) { @((Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json).chats) | Where-Object { $_.id -eq $ChatId } | Select-Object -First 1 } else { $null }
    if (-not $c) { Out-Json @{ ok = $false; error = 'the chat is not in the list on screen; nothing was opened' }; exit 2 }
    $log = $env:KIMERU_FAKE_OPENLOG
    if ($log) { Add-Content -Path $log -Value $ChatId -Encoding UTF8 }
    # a chat entry may say how putting the original chat back went ("restore": restored | self | failed) or that reading fails ("error")
    $rs = if ($c.restore) { [string]$c.restore } else { 'restored' }
    $ret = [bool]($rs -eq 'restored')
    if ($c.error) { Out-Json @{ ok = $false; error = [string]$c.error; restore = $rs; returned = $ret; hadOriginal = $true }; exit 2 }
    Out-Json @{ ok = $true; opened = $true; how = 'fake'; messages = @(@($c.messages) | Select-Object -Last $Count | ForEach-Object { @{ text = $_; sender = ''; time = '' } }); returned = $ret; restore = $rs; hadOriginal = $true; preview = $Preview }
  }
  'sendto' {
    # the answer contract of the real script (S2): result done = ok true, exit 0; failed / unknown = ok false, exit 2. KIMERU_FAKE_SENDTO
    # picks the answer (done is the default): failed = the wrong chat, draft = the person's own draft in that chat's box (both paste
    # nothing); prefail = a failure before any attempt (the UI lock timed out: the same answer shape as the real script's Fail, result
    # failed); unknown = the send is not seen (the text was pasted). Every attempt is kept in KIMERU_FAKE_SENDLOG (the chat id, the
    # text, the mode, and whether the text reached the box), for the test
    $mode = if ($env:KIMERU_FAKE_SENDTO) { $env:KIMERU_FAKE_SENDTO } else { 'done' }
    $sendBody = if ($TextFile -and (Test-Path $TextFile)) { [IO.File]::ReadAllText($TextFile, (New-Object Text.UTF8Encoding $false)) } else { '' }
    $pasted = [bool]($mode -in 'done', 'unknown')
    if ($env:KIMERU_FAKE_SENDLOG) { Add-Content -Path $env:KIMERU_FAKE_SENDLOG -Value (@{ chat = $ChatId; text = $sendBody; mode = $mode; pasted = $pasted } | ConvertTo-Json -Compress) -Encoding UTF8 }
    if ($mode -eq 'done') { Out-Json @{ ok = $true; result = 'done'; restore = 'restored'; returned = $true }; exit 0 }
    if ($mode -eq 'prefail') {
      Out-Json @{ ok = $false; error = 'another kimeru Teams operation is running; Teams was not touched'; typed = $false; sent = $false
                  readback = @{ matched = $false; message_id = '' }; result = 'failed' }; exit 2
    }
    $result = if ($mode -in 'failed', 'draft') { 'failed' } else { 'unknown' }
    $err = switch ($mode) {
      'failed' { 'wrong chat' }
      'draft' { 'the input box of that chat holds a draft; nothing pasted' }
      default { 'not seen in the chat list' }
    }
    Out-Json @{ ok = $false; result = $result; error = $err; restore = 'restored'; returned = $true }; exit 2
  }
  default { Out-Json @{ ok = $false; error = "unsupported $Action" }; exit 2 }
}
