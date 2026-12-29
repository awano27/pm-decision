<#
.SYNOPSIS
  Verify a bundled update (or download current main) into a separate folder and run local Kev for one day.
  Existing data and settings are reused. No task is registered and no source is overwritten.
  -DisableExistingTasks disables the two old Kimeru tasks; after a live run they stay disabled.
  The foreground run finishes the current cycle before its time limit. Ctrl+C stops it earlier.
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$SourceRoot = '',
    [string]$Out = '',
    [string]$Inbox = '',
    [string]$StateDir = '',
    [ValidateRange(0.01, 24)][double]$Hours = 8,
    [ValidateRange(1, 60)][int]$Minutes = 5,
    [switch]$DisableExistingTasks,
    [string]$KevDir = '',
    [ValidateSet('kev-4b', 'kev-0.8b')][string]$KevModel = '',
    [ValidateRange(1, 1800)][int]$KevWaitSec = 600
)

function Stop-KimeruDay([string]$Message) { throw "KIMERU: $Message" }

function Get-KimeruAbsolutePath([string]$Path, [string]$Base) {
    try {
        if (-not [IO.Path]::IsPathRooted($Path)) { $Path = Join-Path $Base $Path }
        $full = [IO.Path]::GetFullPath($Path)
        if (Test-Path -LiteralPath $full -PathType Leaf) { Stop-KimeruDay 'フォルダーとして指定した場所がファイルです。パスを確認してください。' }
        return $full.TrimEnd([IO.Path]::DirectorySeparatorChar) + $(if ($full -match '^[A-Za-z]:\\$') { '\' } else { '' })
    } catch {
        if ($_.Exception.Message.StartsWith('KIMERU: ')) { throw }
        Stop-KimeruDay 'フォルダーのパスを解決できません。-SourceRoot / -Out / -Inbox / -StateDir を確認してください。'
    }
}

function Test-KimeruRecords([string]$Path) {
    foreach ($name in @('decisions.jsonl', 'approvals.json', 'queue.jsonl', 'pull_state.json', 'daily_state.json', 'daily.log.jsonl', 'notices.jsonl', 'actions.jsonl', 'work.json')) {
        $file = Join-Path $Path $name
        if ((Test-Path -LiteralPath $file -PathType Leaf) -and (Get-Item -LiteralPath $file -ErrorAction Stop).Length -gt 0) { return $true }
    }
    return $false
}

function Test-KimeruInboxData([string]$Path) {
    foreach ($dir in @($Path, (Join-Path $Path 'done'))) {
        if (Test-Path -LiteralPath $dir -PathType Container) {
            if ((Get-Item -LiteralPath $dir -Force -ErrorAction Stop).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                Stop-KimeruDay '取り込み先の自動判別にリンク先は使いません。実際のフォルダーを -Inbox で指定してください。'
            }
            if (@(Get-ChildItem -LiteralPath $dir -File -Force -ErrorAction Stop | Select-Object -First 1).Count) { return $true }
        }
    }
    return $false
}

function Get-KimeruUniquePaths([string[]]$Paths) {
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($path in $Paths) { if ($seen.Add($path)) { $path } }
}

function Split-KimeruTaskExtra([string]$Text) {
    $tokens = New-Object 'System.Collections.Generic.List[string]'
    $word = New-Object Text.StringBuilder
    $quoted = $false
    $started = $false
    foreach ($character in $Text.ToCharArray()) {
        if ($character -in @([char]'%', [char]'!') -or ([int]$character -lt 32 -and $character -ne [char]9)) { Stop-KimeruDay '既存タスクに未対応の展開式または制御文字があります。起動しません。' }
        if ($character -eq [char]'"') { $quoted = -not $quoted; $started = $true; continue }
        if (-not $quoted -and [char]::IsWhiteSpace($character)) {
            if ($started) { $tokens.Add($word.ToString()); $word.Clear() | Out-Null; $started = $false }
            continue
        }
        if (-not $quoted -and $character -in @([char]'&', [char]'|', [char]'<', [char]'>', [char]'^', [char]'(', [char]')')) { Stop-KimeruDay '既存タスクに未対応のコマンド構文があります。起動しません。' }
        $word.Append($character) | Out-Null
        $started = $true
    }
    if ($quoted) { Stop-KimeruDay '既存タスクの引用符を解釈できません。起動しません。' }
    if ($started) { $tokens.Add($word.ToString()) }
    return $tokens.ToArray()
}

function Resolve-KimeruTaskContext {
    param([object[]]$Tasks)
    $daily = @($Tasks | Where-Object { $_.Name -eq 'kimeru-daily' })
    if (-not $daily.Count) { return [pscustomobject]@{ Out = ''; Inbox = ''; StateDir = ''; DailyArguments = @(); WorkingDirectory = '' } }
    if ($daily.Count -ne 1) { Stop-KimeruDay '既存 Kimeru タスクを一意に識別できません。起動しません。' }
    try {
        $actions = @($daily[0].Actions)
        if ($actions.Count -ne 1 -or $null -eq $actions[0]) { Stop-KimeruDay '既存タスクの実行処理が生成時の形と一致しません。起動しません。' }
        $action = $actions[0]
        $wscript = Join-Path ([Environment]::SystemDirectory) 'wscript.exe'
        if ([string]$action.Execute -notin @('wscript.exe', $wscript) -or -not [string]::IsNullOrWhiteSpace([string]$action.WorkingDirectory)) { Stop-KimeruDay '既存タスクは対応する Kimeru 起動形式ではありません。起動しません。' }
        $argument = [string]$action.Arguments
        if ($argument -match '\A"(?<runner>[^"\r\n]+)"\z') { $runner = $Matches.runner }
        elseif ($argument -match '\A[^\s"\r\n]+\z') { $runner = $argument }
        else { Stop-KimeruDay '既存タスクの起動ファイルを解釈できません。起動しません。' }
        if (-not [IO.Path]::IsPathRooted($runner) -or [IO.Path]::GetFileName($runner) -ne 'run-daily.vbs' -or $runner -match '[%!]') { Stop-KimeruDay '既存タスクの起動ファイルが生成時の形と一致しません。起動しません。' }
        $file = Get-Item -LiteralPath $runner -Force -ErrorAction Stop
        if ($file.PSIsContainer -or $file.Length -gt 65536 -or $file.Attributes -band [IO.FileAttributes]::ReparsePoint) { Stop-KimeruDay '既存タスクの起動ファイルを安全に読み取れません。起動しません。' }
        $bytes = [IO.File]::ReadAllBytes($file.FullName)
        if ($bytes.Length -lt 2 -or $bytes[0] -ne 255 -or $bytes[1] -ne 254 -or $bytes.Length % 2) { Stop-KimeruDay '既存タスクの起動ファイルが生成時の文字形式と一致しません。起動しません。' }
        $vbs = [Text.Encoding]::Unicode.GetString($bytes, 2, $bytes.Length - 2)
        $outer = [regex]::Match($vbs, '\AWScript\.Quit CreateObject\("WScript\.Shell"\)\.Run\("(?<command>(?:""|[^"\r\n])*)", 0, True\)\r?\n?\z')
        if (-not $outer.Success) { Stop-KimeruDay '既存タスクの起動ファイルが生成時の内容と一致しません。起動しません。' }
        $line = $outer.Groups['command'].Value.Replace('""', '"')
        $pattern = '\Acmd /c (?:set "KIMERU_STATE_DIR=(?<state>[^"\r\n]+)" && )?cd /d "(?<cwd>[^"\r\n]+)" && "(?<python>[^"\r\n]+)" -m kimeru --out "(?<out>[^"\r\n]+)" --backend (?:stub|jev|kev|clm) daily --once --send --inbox "(?<inbox>[^"\r\n]+)"(?: (?<extra>.*))?\z'
        $parsed = [regex]::Match($line, $pattern)
        if (-not $parsed.Success -or $line -match '[%!]') { Stop-KimeruDay '既存タスクの引数が対応する生成形式ではありません。起動しません。' }
        if ($parsed.Groups['python'].Value -notmatch '\A(?:[A-Za-z]:[\\/]|\\\\[^\\]+\\[^\\]+)' -or [IO.Path]::GetExtension($parsed.Groups['python'].Value) -ne '.exe') { Stop-KimeruDay '既存タスクの Python 起動パスが生成時の形と一致しません。起動しません。' }
        $working = $parsed.Groups['cwd'].Value
        if ($working -notmatch '\A(?:[A-Za-z]:[\\/]|\\\\[^\\]+\\[^\\]+)') { Stop-KimeruDay '既存タスクの作業フォルダーを絶対パスとして解釈できません。起動しません。' }
        $working = Get-KimeruAbsolutePath $working $working
        $taskOut = Get-KimeruAbsolutePath $parsed.Groups['out'].Value $working
        $taskInbox = Get-KimeruAbsolutePath $parsed.Groups['inbox'].Value $working
        $taskState = if ($parsed.Groups['state'].Success) { Get-KimeruAbsolutePath $parsed.Groups['state'].Value $working } else { '' }
        if ((Get-KimeruAbsolutePath ([IO.Path]::GetDirectoryName($file.FullName)) $working) -ne $taskOut) { Stop-KimeruDay '既存タスクの出力先と起動ファイルの場所が一致しません。起動しません。' }
        $tokens = @(Split-KimeruTaskExtra $parsed.Groups['extra'].Value)
        $allowed = @('--ado-org', '--ado-project', '--subscription', '--brief-hour')
        $values = @{}
        for ($index = 0; $index -lt $tokens.Count; $index++) {
            $token = $tokens[$index]
            $equals = $token.IndexOf('=')
            if ($equals -gt 0) { $flag = $token.Substring(0, $equals); $value = $token.Substring($equals + 1) }
            else {
                $flag = $token
                $index++
                if ($index -ge $tokens.Count) { Stop-KimeruDay '既存タスクの追加引数に値がありません。起動しません。' }
                $value = $tokens[$index]
            }
            if (-not ($allowed -ccontains $flag) -or -not $value -or $value.StartsWith('--')) { Stop-KimeruDay '既存タスクに未対応の追加引数があります。起動しません。' }
            if ($flag -ceq '--brief-hour' -and ($value -notmatch '\A\d{1,2}\z' -or [int]$value -gt 23)) { Stop-KimeruDay '既存タスクの朝のまとめ時刻を解釈できません。起動しません。' }
            $values[$flag] = $value
        }
        $dailyArguments = New-Object 'System.Collections.Generic.List[string]'
        foreach ($flag in $allowed) { if ($values.ContainsKey($flag)) { $dailyArguments.Add($flag); $dailyArguments.Add($values[$flag]) } }
        return [pscustomobject]@{ Out = $taskOut; Inbox = $taskInbox; StateDir = $taskState; DailyArguments = @($dailyArguments.ToArray()); WorkingDirectory = $working }
    } catch {
        if ($_.Exception.Message.StartsWith('KIMERU: ')) { throw }
        Stop-KimeruDay '既存タスクの運用先と引数を確認できません。起動ファイルやアクセス権を確認してください。'
    }
}

function Resolve-KimeruDataPaths {
    param([string]$SourceRoot, [string]$Out = '', [string]$Inbox = '', [string]$StateDir = '')
    if (-not $SourceRoot) { $SourceRoot = Split-Path -Parent $PSScriptRoot }
    $SourceRoot = Get-KimeruAbsolutePath $SourceRoot (Get-Location).Path
    if (-not (Test-Path -LiteralPath (Join-Path $SourceRoot 'kimeru\cli.py') -PathType Leaf)) {
        Stop-KimeruDay '-SourceRoot は既存の Kimeru フォルダー（kimeru\cli.py がある場所）にしてください。'
    }
    if (-not $StateDir) { $StateDir = $env:KIMERU_STATE_DIR }
    if (-not $StateDir) {
        if (-not $env:LOCALAPPDATA) { Stop-KimeruDay '状態フォルダーを -StateDir で指定してください。' }
        $StateDir = Join-Path $env:LOCALAPPDATA 'kimeru'
    }
    $StateDir = Get-KimeruAbsolutePath $StateDir $SourceRoot
    if (-not $Out) {
        $candidates = @(Get-KimeruUniquePaths @((Join-Path $SourceRoot 'out'), $StateDir))
        $used = @($candidates | Where-Object { Test-KimeruRecords $_ })
        if ($used.Count -gt 1) { Stop-KimeruDay ('運用記録が複数あります。-Out で既存の出力先を指定してください: ' + ($used -join ' / ')) }
        $Out = if ($used.Count) { $used[0] } else { $StateDir }
    }
    $Out = Get-KimeruAbsolutePath $Out $SourceRoot
    if (-not $Inbox) {
        $candidates = @(Get-KimeruUniquePaths @((Join-Path $Out 'inbox'), (Join-Path $SourceRoot 'inbox')))
        $used = @($candidates | Where-Object { Test-KimeruInboxData $_ })
        if ($used.Count -gt 1) { Stop-KimeruDay ('取り込み記録が複数あります。-Inbox で既存の取り込み先を指定してください: ' + ($used -join ' / ')) }
        if ($used.Count) { $Inbox = $used[0] }
        elseif ($Out -eq (Join-Path $SourceRoot 'out')) { $Inbox = Join-Path $SourceRoot 'inbox' }
        else { $Inbox = Join-Path $Out 'inbox' }
    }
    $Inbox = Get-KimeruAbsolutePath $Inbox $SourceRoot
    return [pscustomobject]@{ SourceRoot = $SourceRoot; Out = $Out; Inbox = $Inbox; StateDir = $StateDir }
}

function Get-KimeruMainCommit {
    $tls = [Net.ServicePointManager]::SecurityProtocol
    try {
        [Net.ServicePointManager]::SecurityProtocol = $tls -bor [Net.SecurityProtocolType]::Tls12
        $response = Invoke-RestMethod -Uri 'https://api.github.com/repos/awano27/pm-decision/branches/main' -Headers @{ 'User-Agent' = 'kimeru-day'; Accept = 'application/vnd.github+json' } -TimeoutSec 60 -ErrorAction Stop
    } catch { Stop-KimeruDay 'GitHub から最新版の情報を取得できませんでした。接続を確認してから実行してください。' }
    finally { [Net.ServicePointManager]::SecurityProtocol = $tls }
    $commit = [string]$response.commit.sha
    if ($commit -notmatch '^[a-fA-F0-9]{40}$') { Stop-KimeruDay 'GitHub の応答に有効なコミット番号がありません。起動しません。' }
    return $commit.ToLowerInvariant()
}

function Save-KimeruArchive {
    param([string]$Commit, [string]$Destination)
    if ($Commit -notmatch '^[a-f0-9]{40}$') { Stop-KimeruDay '取得するコミット番号が不正です。' }
    if (Test-Path -LiteralPath $Destination) { Stop-KimeruDay '更新用 ZIP の保存先がすでに存在します。上書きしません。' }
    $tls = [Net.ServicePointManager]::SecurityProtocol
    try {
        [Net.ServicePointManager]::SecurityProtocol = $tls -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri "https://codeload.github.com/awano27/pm-decision/zip/$Commit" -OutFile $Destination -UseBasicParsing -Headers @{ 'User-Agent' = 'kimeru-day' } -TimeoutSec 120 -ErrorAction Stop | Out-Null
    } catch { Stop-KimeruDay '最新版の ZIP を取得できませんでした。既存のコードと記録はそのままです。' }
    finally { [Net.ServicePointManager]::SecurityProtocol = $tls }
}

function Expand-KimeruArchive {
    param([string]$Archive, [string]$Destination, [string]$Commit = '', [string]$ArchiveRoot = '')
    if ($ArchiveRoot) {
        if ($ArchiveRoot -cne 'kimeru-source' -or $Commit) { Stop-KimeruDay '同梱 ZIP のルートが不正です。' }
        $expectedRoot = $ArchiveRoot
    } else {
        if ($Commit -notmatch '^[a-f0-9]{40}$') { Stop-KimeruDay '展開するコミット番号が不正です。' }
        $expectedRoot = "pm-decision-$Commit"
    }
    if (Test-Path -LiteralPath $Destination) { Stop-KimeruDay '更新の展開先がすでに存在します。上書きしません。' }
    $zip = $null
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction Stop
        $zip = [IO.Compression.ZipFile]::OpenRead($Archive)
        $base = [IO.Path]::GetFullPath($Destination).TrimEnd('\') + '\'
        $names = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
        [long]$total = 0
        if ($zip.Entries.Count -eq 0 -or $zip.Entries.Count -gt 20000) { Stop-KimeruDay '更新 ZIP のファイル数が不正です。' }
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName.Replace('\', '/')
            $parts = $name.TrimEnd('/').Split('/')
            $mode = ($entry.ExternalAttributes -shr 16) -band 0xF000
            if ($name.StartsWith('/') -or $name.Contains(':') -or $name.Contains([char]0) -or $parts[0] -ne $expectedRoot -or $mode -notin @(0, 0x4000, 0x8000)) {
                Stop-KimeruDay '更新 ZIP に許可されないパスまたはリンクが含まれています。'
            }
            foreach ($part in $parts) {
                if (-not $part -or $part -in @('.', '..') -or $part -match '[ .]$' -or $part -match '^(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)') {
                    Stop-KimeruDay '更新 ZIP に許可されないパスが含まれています。'
                }
            }
            $target = [IO.Path]::GetFullPath((Join-Path $Destination ($parts -join '\')))
            if (-not $target.StartsWith($base, [StringComparison]::OrdinalIgnoreCase) -or -not $names.Add($target)) { Stop-KimeruDay '更新 ZIP のパスが重複しているか、展開先の外を指しています。' }
            $total += $entry.Length
            if ($total -gt 536870912 -or $entry.Length -gt 134217728) { Stop-KimeruDay '更新 ZIP が許容サイズを超えています。起動しません。' }
        }
        $zip.Dispose(); $zip = $null
        [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $Destination)
        $root = Join-Path $Destination $expectedRoot
        foreach ($name in @('kimeru\__init__.py', 'kimeru\__main__.py', 'kimeru\cli.py', 'kimeru\ai_suitability.py')) {
            if (-not (Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) { Stop-KimeruDay '最新版 ZIP に必要な Kimeru ファイルがありません。' }
        }
        foreach ($name in @('graphs', 'playbooks')) {
            if (-not (Test-Path -LiteralPath (Join-Path $root $name) -PathType Container)) { Stop-KimeruDay '最新版 ZIP に判断グラフまたは進め方の型がありません。' }
        }
        return $root
    } catch {
        if ($_.Exception.Message.StartsWith('KIMERU: ')) { throw }
        Stop-KimeruDay '更新 ZIP を安全に展開できませんでした。既存のコードと記録はそのままです。'
    } finally { if ($null -ne $zip) { $zip.Dispose() } }
}

function Stage-KimeruUpdate {
    param([string]$SourceRoot, [string]$StageDirectory)
    $manifestFile = Join-Path $SourceRoot 'kimeru-update.json'
    $bundledArchive = Join-Path $SourceRoot 'kimeru-update.zip'
    $hasManifest = Test-Path -LiteralPath $manifestFile
    $hasArchive = Test-Path -LiteralPath $bundledArchive
    $archive = Join-Path $StageDirectory 'source.zip'
    if (Test-Path -LiteralPath $archive) { Stop-KimeruDay '更新用 ZIP の保存先がすでに存在します。上書きしません。' }
    if ($hasManifest -or $hasArchive) {
        if (-not ($hasManifest -and $hasArchive)) { Stop-KimeruDay '同梱更新には kimeru-update.json と kimeru-update.zip の両方が必要です。取得先を切り替えず停止します。' }
        try {
            $manifestInfo = Get-Item -LiteralPath $manifestFile -Force -ErrorAction Stop
            $archiveInfo = Get-Item -LiteralPath $bundledArchive -Force -ErrorAction Stop
            if ($manifestInfo.PSIsContainer -or $archiveInfo.PSIsContainer -or $manifestInfo.Length -gt 32768 -or $archiveInfo.Length -gt 536870912 -or
                ($manifestInfo.Attributes -band [IO.FileAttributes]::ReparsePoint) -or ($archiveInfo.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'invalid bundled files' }
            $manifest = [IO.File]::ReadAllText($manifestFile, [Text.Encoding]::UTF8) | ConvertFrom-Json -ErrorAction Stop
            if ($manifest -isnot [pscustomobject] -or @($manifest.PSObject.Properties.Name | Where-Object { $_ -notin @('schema_version', 'archive', 'sha256', 'root', 'label') }).Count) { throw 'invalid manifest fields' }
            if (($manifest.schema_version -isnot [int] -and $manifest.schema_version -isnot [long]) -or $manifest.schema_version -ne 1 -or
                $manifest.archive -isnot [string] -or $manifest.archive -cne 'kimeru-update.zip' -or
                $manifest.root -isnot [string] -or $manifest.root -cne 'kimeru-source' -or
                $manifest.sha256 -isnot [string] -or $manifest.sha256 -notmatch '\A[a-fA-F0-9]{64}\z') { throw 'invalid manifest' }
            $label = '同梱更新版'
            if ($null -ne $manifest.label) {
                if ($manifest.label -isnot [string] -or $manifest.label.Length -gt 128 -or $manifest.label -match '[\x00-\x1f\x7f]') { throw 'invalid label' }
                if ($manifest.label) { $label = [string]$manifest.label }
            }
            Copy-Item -LiteralPath $bundledArchive -Destination $archive -ErrorAction Stop
            $hashAlgorithm = $null
            $hashStream = $null
            try {
                $hashAlgorithm = [Security.Cryptography.SHA256]::Create()
                $hashStream = [IO.File]::OpenRead($archive)
                $hash = [BitConverter]::ToString($hashAlgorithm.ComputeHash($hashStream)).Replace('-', '')
            } finally {
                if ($null -ne $hashStream) { $hashStream.Dispose() }
                if ($null -ne $hashAlgorithm) { $hashAlgorithm.Dispose() }
            }
            if ($hash -ine $manifest.sha256) { Stop-KimeruDay '同梱更新 ZIP の SHA-256 が一致しません。取得先を切り替えず停止します。' }
            $root = Expand-KimeruArchive -Archive $archive -Destination (Join-Path $StageDirectory 'source') -ArchiveRoot $manifest.root
            return [pscustomobject]@{ Root = $root; Label = $label; Commit = ''; Bundled = $true }
        } catch {
            if ($_.Exception.Message.StartsWith('KIMERU: ')) { throw }
            Stop-KimeruDay '同梱更新ファイルが不正か、読み取れません。取得先を切り替えず停止します。'
        }
    }
    $commit = Get-KimeruMainCommit
    if ($commit -notmatch '^[a-f0-9]{40}$') { Stop-KimeruDay '取得したコミット番号が不正です。' }
    Save-KimeruArchive -Commit $commit -Destination $archive
    $root = Expand-KimeruArchive -Archive $archive -Destination (Join-Path $StageDirectory 'source') -Commit $commit
    return [pscustomobject]@{ Root = $root; Label = $commit; Commit = $commit; Bundled = $false }
}

function Invoke-KimeruPython {
    param($Python, [string[]]$Arguments, [string]$WorkingDirectory, [switch]$Capture)
    Push-Location -LiteralPath $WorkingDirectory -ErrorAction Stop
    try {
        $ErrorActionPreference = 'Continue'
        $global:LASTEXITCODE = $null
        $output = @(& $Python.Executable @($Python.Arguments) @Arguments 2>&1 | ForEach-Object { [string]$_ })
        if ($null -eq $global:LASTEXITCODE) { Stop-KimeruDay 'Python を開始できませんでした。' }
        $code = [int]$global:LASTEXITCODE
        if (-not $Capture) { foreach ($line in $output) { Write-Host $line }; $output = @() }
        return [pscustomobject]@{ ExitCode = $code; Output = @($output) }
    } finally { Pop-Location }
}

function Select-KimeruPython {
    param([string]$SourceRoot, [string]$StageRoot)
    $embedded = Join-Path $SourceRoot '.python'
    if (Test-Path -LiteralPath (Join-Path $embedded 'python.exe') -PathType Leaf) {
        $destination = Join-Path $StageRoot '.python'
        if (Test-Path -LiteralPath $destination) { Stop-KimeruDay '更新先に想定外の Python フォルダーがあります。上書きしません。' }
        try { Copy-Item -LiteralPath $embedded -Destination $destination -Recurse -ErrorAction Stop }
        catch { Stop-KimeruDay '既存の持ち込み用 Python を更新先へコピーできませんでした。' }
        return [pscustomobject]@{ Executable = (Join-Path $destination 'python.exe'); Arguments = @() }
    }
    foreach ($name in @('python', 'py')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $command) { continue }
        if ($command.Source -match '\\Microsoft\\WindowsApps\\python(?:3)?\.exe$') { continue }
        $candidate = [pscustomobject]@{ Executable = $command.Source; Arguments = @($(if ($name -eq 'py') { '-3' })) }
        $probe = Invoke-KimeruPython -Python $candidate -WorkingDirectory $StageRoot -Capture -Arguments @('-B', '-c', "import json,sys; print(json.dumps({'python':sys.executable,'version':list(sys.version_info[:2])}))")
        if ($probe.ExitCode -ne 0) { continue }
        try { $info = ($probe.Output -join "`n") | ConvertFrom-Json -ErrorAction Stop } catch { continue }
        if ($info.version.Count -ge 2 -and $info.version[0] -eq 3 -and $info.version[1] -ge 10 -and (Test-Path -LiteralPath $info.python -PathType Leaf)) {
            return [pscustomobject]@{ Executable = [IO.Path]::GetFullPath($info.python); Arguments = @() }
        }
    }
    Stop-KimeruDay 'Python 3.10 以上が見つかりません。既存の .python フォルダーまたは Python の配置を確認してください。'
}

function Test-KimeruRuntime {
    param($Python, [string]$StageRoot)
    $code = "import json,sys; from pathlib import Path; from types import SimpleNamespace; import kimeru; from kimeru import ai_suitability; print(json.dumps({'python':str(Path(sys.executable).resolve()),'version':list(sys.version_info[:2]),'package':str(Path(kimeru.__file__).resolve()),'suitability':str(Path(ai_suitability.__file__).resolve()),'supports_kev':bool(ai_suitability.requires_assessment({},SimpleNamespace(NAME='Kev')))}))"
    $probe = Invoke-KimeruPython -Python $Python -Arguments @('-B', '-c', $code) -WorkingDirectory $StageRoot -Capture
    if ($probe.ExitCode -ne 0) { Stop-KimeruDay '更新した Kimeru を Python で読み込めませんでした。起動しません。' }
    try {
        $info = ($probe.Output -join "`n") | ConvertFrom-Json -ErrorAction Stop
        $base = [IO.Path]::GetFullPath($StageRoot).TrimEnd('\') + '\'
        $valid = $info.version.Count -ge 2 -and $info.version[0] -eq 3 -and $info.version[1] -ge 10
        $valid = $valid -and $info.supports_kev -is [bool] -and $info.supports_kev
        $valid = $valid -and ([IO.Path]::GetFullPath($info.python) -eq [IO.Path]::GetFullPath($Python.Executable))
        foreach ($field in @('package', 'suitability')) {
            $valid = $valid -and ([IO.Path]::GetFullPath([string]$info.$field)).StartsWith($base, [StringComparison]::OrdinalIgnoreCase)
        }
    } catch { $valid = $false }
    if (-not $valid) { Stop-KimeruDay 'Python・Kimeru の読み込み先または Kev の AI 判断適性対応を確認できません。旧版では起動しません。' }
}

function Resolve-KimeruAz {
    param($Python, [string]$StageRoot, [string]$SourceRoot, [string]$TaskWorkingDirectory = '')
    $legacyRoot = if ($TaskWorkingDirectory) { $TaskWorkingDirectory } else { $SourceRoot }
    $code = @'
import json, os, sys
from pathlib import Path
from kimeru import config, pull
config.apply([])
base = Path(sys.argv[1]).resolve()
if not base.is_dir():
    sys.exit(3)
os.chdir(base)
configured = config.value('az')
if configured.strip():
    selected = Path(configured)
    if not selected.is_absolute():
        selected = base / selected
    if not selected.is_file():
        sys.exit(3)
else:
    pull.AZ_FALLBACKS = (str(base.parent / 'az' / 'bin' / 'az.cmd'), str(base / 'az' / 'bin' / 'az.cmd'), r'C:\az\bin\az.cmd')
    found = pull.find_az()
    selected = Path(found) if found else None
print(json.dumps(str(selected.resolve()) if selected else None))
'@
    $probe = Invoke-KimeruPython -Python $Python -WorkingDirectory $StageRoot -Arguments @('-B', '-c', $code, $legacyRoot) -Capture
    if ($probe.ExitCode -ne 0) { Stop-KimeruDay '既存の Azure CLI の配置または設定を確認できません。設定した az のパスと旧フォルダーを確認してください。' }
    try {
        $selected = ($probe.Output -join "`n") | ConvertFrom-Json -ErrorAction Stop
        if ($null -ne $selected -and ($selected -isnot [string] -or -not [IO.Path]::IsPathRooted($selected) -or -not (Test-Path -LiteralPath $selected -PathType Leaf))) { throw 'invalid path' }
    } catch { Stop-KimeruDay '既存の Azure CLI の場所を解釈できません。起動しません。' }
    return $selected
}

function Resolve-KimeruKevSettings {
    param($Python, [string]$StageRoot, [string]$SourceRoot, [string]$TaskWorkingDirectory = '')
    $legacyRoot = if ($TaskWorkingDirectory) { $TaskWorkingDirectory } else { $SourceRoot }
    $code = @'
import json, os, sys
from pathlib import Path
from urllib.parse import urlsplit
from kimeru import backends, config
try:
    base = Path(sys.argv[1]).resolve()
    if not base.is_dir():
        raise ValueError()
    os.chdir(base)
    config.apply([])
    url = config.value('kev_url').rstrip('/')
    parsed = urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment
            or any(ord(c) < 33 for c in url) or '\\' in url or parsed.port == 0):
        raise ValueError()
    key_file = backends.kev_key_file()
    if key_file:
        key_file = str(Path(key_file).resolve())
    print(json.dumps({'Url': url, 'KeyFile': key_file}))
except (Exception, SystemExit):
    sys.exit(3)
'@
    $probe = Invoke-KimeruPython -Python $Python -WorkingDirectory $StageRoot -Arguments @('-B', '-c', $code, $legacyRoot) -Capture
    if ($probe.ExitCode -ne 0) { Stop-KimeruDay 'Kev の接続先または鍵ファイルの設定を確認できません。この起動方法では、この PC の loopback 接続だけを使います。' }
    try {
        $settings = ($probe.Output -join "`n") | ConvertFrom-Json -ErrorAction Stop
        if ($settings -isnot [pscustomobject] -or $settings.Url -isnot [string] -or -not $settings.Url -or $settings.KeyFile -isnot [string]) { throw 'invalid settings' }
        if ($settings.KeyFile -and -not [IO.Path]::IsPathRooted($settings.KeyFile)) { throw 'invalid key file path' }
    } catch { Stop-KimeruDay 'Kev の設定を読み取れません。起動しません。' }
    return $settings
}

function Get-KimeruKevProbeCode {
    return @'
import json, os, socket, sys
import urllib.error, urllib.request
from urllib.parse import urlsplit
from kimeru import backends, config
status = 'INVALID'
try:
    url, key_file, timeout = sys.argv[1], sys.argv[2], float(sys.argv[3])
    parsed = urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment
            or any(ord(c) < 33 for c in url) or '\\' in url or parsed.port == 0 or not 0 < timeout <= 30):
        raise ValueError()
    config.apply([])
    os.environ['KIMERU_KEV_URL'] = url
    os.environ['KIMERU_KEV_KEY_FILE'] = key_file
    os.environ['KIMERU_KEV_URL_REMOTE_OK'] = '0'
    request = urllib.request.Request(url.rstrip('/') + '/models', headers=backends.kev_headers(url))
    with backends._urlopen(request, timeout) as response:
        if response.status != 200:
            raise ValueError()
        raw = response.read(1048577)
    if len(raw) > 1048576:
        raise ValueError()
    payload = json.loads(raw.decode('utf-8'))
    models = payload.get('models') if isinstance(payload, dict) else None
    if (not isinstance(models, list) or not models
            or any(not isinstance(model, dict) or not isinstance(model.get('name'), str) or not model['name'].strip() for model in models)):
        raise ValueError()
    status = 'READY'
except urllib.error.HTTPError:
    pass
except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError):
    status = 'UNAVAILABLE'
except (Exception, SystemExit):
    pass
print(status)
'@
}

function Get-KimeruKevStatus {
    param($Python, [string]$StageRoot, $Settings, [ValidateRange(1, 30)][int]$TimeoutSec = 5)
    $code = Get-KimeruKevProbeCode
    $keyFile = [string]$Settings.KeyFile
    if (-not $keyFile) { Stop-KimeruDay 'Kev の鍵ファイルの場所を確認できません。LOCALAPPDATA または kev_key_file を確認してください。' }
    $probe = Invoke-KimeruPython -Python $Python -WorkingDirectory $StageRoot -Arguments @('-B', '-c', $code, [string]$Settings.Url, $keyFile, [string]$TimeoutSec) -Capture
    $status = ($probe.Output -join "`n").Trim()
    if ($probe.ExitCode -ne 0 -or $status -cnotin @('READY', 'UNAVAILABLE', 'INVALID')) { Stop-KimeruDay 'Kev の応答確認を実行できません。起動しません。' }
    return $status
}

function Resolve-KimeruKevDir {
    param([string]$SourceRoot, [string]$TaskWorkingDirectory = '', [string]$KevDir = '')
    if ($KevDir) { $candidates = @((Get-KimeruAbsolutePath $KevDir $SourceRoot)) }
    else {
        $candidates = @()
        foreach ($base in @($TaskWorkingDirectory, $SourceRoot)) {
            if ($base) { $candidates += @((Join-Path (Split-Path -Parent $base) 'kev'), (Join-Path $base 'kev')) }
        }
        $candidates += 'C:\kev'
        $candidates = @(Get-KimeruUniquePaths $candidates)
    }
    foreach ($candidate in $candidates) {
        $starter = Join-Path $candidate 'start-kev.cmd'
        if (Test-Path -LiteralPath $starter -PathType Leaf) {
            if (-not (Test-Path -LiteralPath (Join-Path $candidate 'python\python.exe') -PathType Leaf)) { Stop-KimeruDay '既存 Kev フォルダーに持ち込み用 Python がありません。-KevDir で完全な持ち込み用フォルダーを指定してください。' }
            return Get-KimeruAbsolutePath $candidate $SourceRoot
        }
    }
    Stop-KimeruDay 'Kev が応答せず、既存の start-kev.cmd が見つかりません。-KevDir で持ち込み用フォルダーを指定してください。モデルの再取得は行いません。'
}

function Start-KimeruKev {
    param($Python, [string]$StageRoot, $Settings, [string]$KevDir, [string]$KevModel = '')
    $code = @'
import os, re, subprocess, sys
from pathlib import Path
from kimeru import backends, config
try:
    directory = Path(sys.argv[1]).resolve()
    model = sys.argv[2]
    if model == 'default':
        model = ''
    if (model not in ('', 'kev-4b', 'kev-0.8b') or any(c in str(directory) for c in '%!\r\n')
            or chr(34) in str(directory)):
        raise ValueError()
    starter = directory / 'start-kev.cmd'
    if (not starter.is_file() or not (directory / 'python' / 'python.exe').is_file()
            or not (directory / 'models' / (model or 'kev-4b') / 'head.pt').is_file()):
        raise ValueError()
    config.apply([])
    url, key_file = sys.argv[3], sys.argv[4]
    os.environ['KIMERU_KEV_URL'] = url
    os.environ['KIMERU_KEV_KEY_FILE'] = key_file
    os.environ['KIMERU_KEV_URL_REMOTE_OK'] = '0'
    headers = backends.kev_headers(url)
    authorization = headers.get('Authorization', '')
    child_env = dict(os.environ)
    if authorization:
        if not authorization.startswith('Bearer '):
            raise ValueError()
        key = authorization[7:]
        if not re.fullmatch(r'[A-Za-z0-9._~+/=-]{1,4096}', key):
            raise ValueError()
        child_env['KEV_API_KEY'] = key
    else:
        default_key = Path(os.environ['LOCALAPPDATA']) / 'kev' / 'api-key'
        if Path(key_file).resolve() != default_key.resolve():
            raise ValueError()
    command = Path(os.environ['SystemRoot']) / 'System32' / 'cmd.exe'
    if not command.is_file():
        raise ValueError()
    argument = (' ' + model) if model else ''
    quote = chr(34)
    command_line = quote + str(command) + quote + ' /d /v:off /s /c ' + quote + quote + str(starter) + quote + argument + quote
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    subprocess.Popen(command_line, cwd=directory, env=child_env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
except (Exception, SystemExit):
    sys.exit(3)
'@
    $model = if ($KevModel) { $KevModel } else { 'default' }
    $started = Invoke-KimeruPython -Python $Python -WorkingDirectory $StageRoot -Arguments @('-B', '-c', $code, $KevDir, $model, [string]$Settings.Url, [string]$Settings.KeyFile) -Capture
    if ($started.ExitCode -ne 0) { Stop-KimeruDay '既存 Kev を起動できません。指定モデルの配置・鍵ファイル・start-kev.cmd を確認してください。設定やモデルの取得は変更していません。' }
}

function Ensure-KimeruKev {
    param($Python, [string]$StageRoot, $Settings, [string]$SourceRoot, [string]$TaskWorkingDirectory = '',
          [string]$KevDir = '', [ValidateRange(1, 1800)][int]$KevWaitSec = 600, [string]$KevModel = '')
    $status = Get-KimeruKevStatus -Python $Python -StageRoot $StageRoot -Settings $Settings
    if ($status -ceq 'READY') { Write-Host '起動済みのローカル Kev を使います。モデルと計算精度は変更しません。'; return }
    if ($status -cne 'UNAVAILABLE') { Stop-KimeruDay 'Kev の認証または応答形式を確認できません。別の Kev を起動せず停止します。' }
    if ($Settings.Url -cnotin @('http://127.0.0.1:8009/v1', 'http://localhost:8009/v1')) { Stop-KimeruDay '設定したローカル Kev が応答しません。既存 start-kev.cmd は 8009 番で起動するため、設定先の Kev を先に起動してください。' }
    $directory = Resolve-KimeruKevDir -SourceRoot $SourceRoot -TaskWorkingDirectory $TaskWorkingDirectory -KevDir $KevDir
    $description = if ($KevModel) { $KevModel } else { 'start-kev.cmd の既定（kev-4b）' }
    Write-Host "既存の Kev を画面を開かず起動します。モデル: $description。応答を最大 $KevWaitSec 秒待ちます。"
    Start-KimeruKev -Python $Python -StageRoot $StageRoot -Settings $Settings -KevDir $directory -KevModel $KevModel
    $deadline = (Get-KimeruNow).AddSeconds($KevWaitSec)
    while ($true) {
        $remaining = ($deadline - (Get-KimeruNow)).TotalSeconds
        if ($remaining -le 0) { Stop-KimeruDay '待機時間内に Kev が応答しませんでした。モデルの配置・起動設定を確認してから再実行してください。' }
        $status = Get-KimeruKevStatus -Python $Python -StageRoot $StageRoot -Settings $Settings -TimeoutSec ([int][Math]::Max(1, [Math]::Min(5, [Math]::Ceiling($remaining))))
        if ($status -ceq 'READY') { Write-Host 'ローカル Kev の応答を確認しました。'; return }
        if ($status -cne 'UNAVAILABLE') { Stop-KimeruDay 'Kev の起動後に認証または応答形式の問題がありました。日次運用を開始せず停止します。' }
        Wait-KimeruSeconds -Seconds ([Math]::Min(2, [Math]::Max(0, ($deadline - (Get-KimeruNow)).TotalSeconds)))
    }
}

function Get-KimeruScheduledTasks {
    try {
        Import-Module ScheduledTasks -ErrorAction Stop | Out-Null
        $tasks = @(Get-ScheduledTask -ErrorAction Stop | Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -in @('kimeru-daily', 'kimeru-trial-end') })
        foreach ($task in $tasks) {
            if ([string]$task.State -notin @('Disabled', 'Ready', 'Running', 'Queued') -or $null -eq $task.Settings.Enabled) { Stop-KimeruDay '既存タスクの状態を確認できません。起動しません。' }
            [pscustomobject]@{ Name = $task.TaskName; Enabled = [bool]$task.Settings.Enabled; Running = ([string]$task.State -in @('Running', 'Queued')); Actions = @($task.Actions) }
        }
    } catch {
        if ($_.Exception.Message.StartsWith('KIMERU: ')) { throw }
        Stop-KimeruDay 'タスクスケジューラを確認できません。既存の自動運転との重複を確認してから実行してください。'
    }
}

function Set-KimeruTaskEnabled {
    param([string]$Name, [bool]$Enabled)
    if ($Name -notin @('kimeru-daily', 'kimeru-trial-end')) { Stop-KimeruDay '操作できるタスク名ではありません。' }
    try {
        if ($Enabled) { Enable-ScheduledTask -TaskPath '\' -TaskName $Name -ErrorAction Stop | Out-Null }
        else { Disable-ScheduledTask -TaskPath '\' -TaskName $Name -ErrorAction Stop | Out-Null }
    } catch { Stop-KimeruDay '既存 Kimeru タスクの有効・無効を変更できませんでした。タスクスケジューラで確認してください。' }
}

function Get-KimeruNow { return [DateTimeOffset]::Now }
function Wait-KimeruSeconds([double]$Seconds) { if ($Seconds -gt 0) { Start-Sleep -Milliseconds ([int][Math]::Ceiling($Seconds * 1000)) } }

function Invoke-KimeruDay {
    [CmdletBinding(PositionalBinding = $false)]
    param(
        [string]$SourceRoot = '', [string]$Out = '', [string]$Inbox = '', [string]$StateDir = '',
        [ValidateRange(0.01, 24)][double]$Hours = 8, [ValidateRange(1, 60)][int]$Minutes = 5,
        [switch]$DisableExistingTasks, [string]$KevDir = '',
        [ValidateSet('kev-4b', 'kev-0.8b')][string]$KevModel = '',
        [ValidateRange(1, 1800)][int]$KevWaitSec = 600
    )
    $ErrorActionPreference = 'Stop'
    $resultCode = 0
    $liveStarted = $false
    $disabled = New-Object 'System.Collections.Generic.List[string]'
    $oldState = [Environment]::GetEnvironmentVariable('KIMERU_STATE_DIR', 'Process')
    $oldAz = [Environment]::GetEnvironmentVariable('KIMERU_AZ', 'Process')
    $oldKev = @{}
    foreach ($name in @('KIMERU_KEV_URL', 'KIMERU_KEV_KEY_FILE', 'KIMERU_KEV_URL_REMOTE_OK')) {
        $oldKev[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    $mutex = $null
    $haveLock = $false
    try {
        $mutex = New-Object Threading.Mutex($false, 'Local\Kimeru.Day')
        try { $haveLock = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $haveLock = $true }
        if (-not $haveLock) { Stop-KimeruDay 'このログイン環境で、別の一日運転がすでに動いています。' }
        $tasks = @(Get-KimeruScheduledTasks)
        $taskContext = Resolve-KimeruTaskContext -Tasks $tasks
        $effectiveOut = if ($Out) { $Out } else { $taskContext.Out }
        $effectiveInbox = if ($Inbox) { $Inbox } else { $taskContext.Inbox }
        $effectiveState = if ($StateDir) { $StateDir } elseif ($taskContext.StateDir) { $taskContext.StateDir } else { '' }
        $paths = Resolve-KimeruDataPaths -SourceRoot $SourceRoot -Out $effectiveOut -Inbox $effectiveInbox -StateDir $effectiveState
        if (-not $DisableExistingTasks -and @($tasks | Where-Object { $_.Enabled -or $_.Running }).Count) {
            Stop-KimeruDay '既存の自動運転があります。停止して今日の運転へ切り替える場合は -DisableExistingTasks を付けてください。'
        }
        $env:KIMERU_STATE_DIR = $paths.StateDir
        Write-Host '最新版の取得と起動前の確認を行います。'
        $stage = Join-Path $paths.StateDir ('updates\kimeru-day-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null
        $update = Stage-KimeruUpdate -SourceRoot (Split-Path -Parent $PSScriptRoot) -StageDirectory $stage
        $newRoot = $update.Root
        $python = Select-KimeruPython -SourceRoot $paths.SourceRoot -StageRoot $newRoot
        Test-KimeruRuntime -Python $python -StageRoot $newRoot
        $validation = Invoke-KimeruPython -Python $python -WorkingDirectory $newRoot -Arguments @('-B', '-m', 'kimeru', '--backend', 'stub', 'validate') -Capture
        if ($validation.ExitCode -ne 0) { Stop-KimeruDay '判断グラフ・設定の検証に失敗しました。起動しません。更新先で validate と config show を確認してください。' }
        $az = Resolve-KimeruAz -Python $python -StageRoot $newRoot -SourceRoot $paths.SourceRoot -TaskWorkingDirectory $taskContext.WorkingDirectory
        if ($az) { $env:KIMERU_AZ = $az }
        $kev = Resolve-KimeruKevSettings -Python $python -StageRoot $newRoot -SourceRoot $paths.SourceRoot -TaskWorkingDirectory $taskContext.WorkingDirectory
        $env:KIMERU_KEV_URL = $kev.Url
        $env:KIMERU_KEV_KEY_FILE = $kev.KeyFile
        $env:KIMERU_KEV_URL_REMOTE_OK = '0'
        Ensure-KimeruKev -Python $python -StageRoot $newRoot -Settings $kev -SourceRoot $paths.SourceRoot -TaskWorkingDirectory $taskContext.WorkingDirectory -KevDir $KevDir -KevWaitSec $KevWaitSec -KevModel $KevModel
        $tasks = @(Get-KimeruScheduledTasks)
        $latestContext = Resolve-KimeruTaskContext -Tasks $tasks
        foreach ($field in @('Out', 'Inbox', 'StateDir', 'WorkingDirectory')) {
            if ($latestContext.$field -ne $taskContext.$field) { Stop-KimeruDay '更新の確認中に既存タスクの運用先が変わりました。起動しません。' }
        }
        if (($latestContext.DailyArguments -join [char]0) -cne ($taskContext.DailyArguments -join [char]0)) { Stop-KimeruDay '更新の確認中に既存タスクの追加引数が変わりました。起動しません。' }
        if (-not $DisableExistingTasks -and @($tasks | Where-Object { $_.Enabled -or $_.Running }).Count) { Stop-KimeruDay '更新の確認中に既存タスクが有効になりました。重複を避けるため起動しません。' }
        if (@($tasks | Where-Object { $_.Enabled }).Count) {
            Write-Host '既存の Kimeru 定期実行を無効にします。今日の運転を開始した後は、旧フォルダーのタスクを無効のまま残します。'
        }
        foreach ($task in $tasks) {
            if ($task.Enabled) {
                $disabled.Add([string]$task.Name)
                Set-KimeruTaskEnabled -Name $task.Name -Enabled $false
            }
        }
        $waitUntil = (Get-KimeruNow).AddMinutes(5)
        $waitingShown = $false
        while ($true) {
            $currentTasks = @(Get-KimeruScheduledTasks)
            if (@($currentTasks | Where-Object { $_.Enabled }).Count) { Stop-KimeruDay '既存タスクが有効のため起動できません。タスクスケジューラで確認してください。' }
            if (-not @($currentTasks | Where-Object { $_.Running }).Count) { break }
            if (-not $waitingShown) { Write-Host '実行中の既存サイクルが終了するまで待ちます（最大 5 分）。'; $waitingShown = $true }
            if ((Get-KimeruNow) -ge $waitUntil) { Stop-KimeruDay '既存タスクが 5 分以内に終了しませんでした。強制終了せず、今日の運転を中止します。' }
            Wait-KimeruSeconds -Seconds 1
        }
        $finishAt = (Get-KimeruNow).AddHours($Hours)
        Write-Host "更新版: $($update.Label)"
        Write-Host "コード: $newRoot"
        Write-Host "記録: $($paths.Out)"
        Write-Host "取り込み: $($paths.Inbox)"
        Write-Host "設定: $($paths.StateDir)"
        Write-Host "終了予定: $($finishAt.ToLocalTime().ToString('yyyy-MM-dd HH:mm'))（実行中のサイクルは完了を待ちます）"
        Write-Host 'この PC の Kev で判断し、自分との Teams チャットへ投稿します。設定済みの承認後の外部操作も対象です。'
        Write-Host 'PowerShell を開いたままにしてください。途中で止める場合は、サイクル後の待機中に Ctrl+C を押します。'
        $seconds = $Minutes * 60
        while ((Get-KimeruNow) -lt $finishAt) {
            if (@(Get-KimeruScheduledTasks | Where-Object { $_.Enabled -or $_.Running }).Count) { Stop-KimeruDay '既存タスクが再開したため、次のサイクルを開始せず停止します。' }
            $liveStarted = $true
            $cycleArguments = @('-B', '-m', 'kimeru', '--out', $paths.Out, '--backend', 'kev', 'daily', '--once', '--send', '--inbox', $paths.Inbox, '--interval', [string]$seconds) + @($taskContext.DailyArguments)
            $cycle = Invoke-KimeruPython -Python $python -WorkingDirectory $newRoot -Arguments $cycleArguments
            if ($cycle.ExitCode -ne 0) { Stop-KimeruDay 'サイクルに失敗または判断待ちがありました。直前の結果を確認してください。自動で続行せず停止します。' }
            $remaining = ($finishAt - (Get-KimeruNow)).TotalSeconds
            if ($remaining -le 0) { break }
            Write-Host "次のサイクルまで待機します（最大 $Minutes 分）。"
            Wait-KimeruSeconds -Seconds ([Math]::Min($seconds, $remaining))
        }
    } catch {
        $resultCode = 1
        $message = $_.Exception.Message
        if (-not $message.StartsWith('KIMERU: ')) { $message = 'KIMERU: 処理を続けられなかったため停止しました。コード・フォルダーのアクセス権と起動条件を確認してください。' }
        Write-Host $message -ForegroundColor Red
    } finally {
        if ($liveStarted) {
            try {
                $report = Invoke-KimeruPython -Python $python -WorkingDirectory $newRoot -Arguments @('-B', '-m', 'kimeru', '--out', $paths.Out, 'report') -Capture
                if ($report.ExitCode -eq 0) { Write-Host ('確認用レポート: ' + (Join-Path $paths.Out 'report.html')) }
                else { $resultCode = 1; Write-Host 'レポートを作成できませんでした。記録は既存の出力先に残ります。' -ForegroundColor Yellow }
            } catch { $resultCode = 1; Write-Host 'レポートの作成が中断されました。後で report コマンドを実行してください。' -ForegroundColor Yellow }
            if ($disabled.Count) { Write-Host ('旧フォルダーのタスクは無効のままです: ' + ($disabled -join ', ') + '。自動運転を続ける場合は新しいコードで再登録してください。') }
        } else {
            foreach ($name in $disabled) {
                try { Set-KimeruTaskEnabled -Name $name -Enabled $true }
                catch { $resultCode = 1; Write-Host "タスク $name を元の有効状態へ戻せませんでした。タスクスケジューラで確認してください。" -ForegroundColor Yellow }
            }
        }
        try { [Environment]::SetEnvironmentVariable('KIMERU_STATE_DIR', $oldState, 'Process') }
        catch { $resultCode = 1; Write-Host 'この PowerShell の状態フォルダー設定を戻せませんでした。新しい PowerShell で設定を確認してください。' -ForegroundColor Yellow }
        try { [Environment]::SetEnvironmentVariable('KIMERU_AZ', $oldAz, 'Process') }
        catch { $resultCode = 1; Write-Host 'この PowerShell の Azure CLI 設定を戻せませんでした。新しい PowerShell で設定を確認してください。' -ForegroundColor Yellow }
        foreach ($name in $oldKev.Keys) {
            try { [Environment]::SetEnvironmentVariable($name, $oldKev[$name], 'Process') }
            catch { $resultCode = 1; Write-Host 'この PowerShell の Kev 接続設定を戻せませんでした。新しい PowerShell で設定を確認してください。' -ForegroundColor Yellow }
        }
        try { if ($haveLock) { $mutex.ReleaseMutex() } }
        catch { $resultCode = 1; Write-Host '一日運転のロックを解除できませんでした。この PowerShell を終了してください。' -ForegroundColor Yellow }
        finally {
            try { if ($null -ne $mutex) { $mutex.Dispose() } }
            catch { $resultCode = 1; Write-Host '一日運転のロック処理を終了できませんでした。この PowerShell を終了してください。' -ForegroundColor Yellow }
        }
    }
    return $resultCode
}

if ($MyInvocation.InvocationName -ne '.') {
    $arguments = @{}
    foreach ($name in $PSBoundParameters.Keys) { $arguments[$name] = $PSBoundParameters[$name] }
    exit (Invoke-KimeruDay @arguments)
}
