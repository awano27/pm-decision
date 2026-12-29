# This check runs in a private process launched by verify-update.cmd.
[CmdletBinding(PositionalBinding = $false)]
param([string]$SourceRoot = '')

$ErrorActionPreference = 'Stop'
$bundle = Split-Path -Parent $PSScriptRoot
$stage = $null
$status = 1
try {
    . (Join-Path $PSScriptRoot 'start-kimeru-day.ps1') -SourceRoot $SourceRoot
    # Block the launcher's remote fallback even if both files disappear after the initial check.
    function Get-KimeruMainCommit { Stop-KimeruDay 'オフライン検証のため、更新を取得できません。' }
    function Save-KimeruArchive { Stop-KimeruDay 'オフライン検証のため、更新を取得できません。' }
    foreach ($name in @('kimeru-update.json', 'kimeru-update.zip')) {
        if (-not (Test-Path -LiteralPath (Join-Path $bundle $name) -PathType Leaf)) {
            Stop-KimeruDay "$name がありません。配布 ZIP 全体を新しいフォルダーに展開してください。"
        }
    }
    $base = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $name = 'kimeru-verify-' + [guid]::NewGuid().ToString('N')
    $stage = New-Item -ItemType Directory -Path (Join-Path $base $name) -ErrorAction Stop
    $update = Stage-KimeruUpdate -SourceRoot $bundle -StageDirectory $stage.FullName
    if (-not $update.Bundled) { Stop-KimeruDay '同梱版を確認できませんでした。' }

    # Do not load the operator's config, providers, Python path or local records.
    foreach ($key in [Environment]::GetEnvironmentVariables('Process').Keys) {
        if ($key -like 'KIMERU_*' -or $key -in @('PYTHONPATH','PYTHONHOME','PYTHONSAFEPATH')) {
            [Environment]::SetEnvironmentVariable($key, $null, 'Process')
        }
    }
    $env:KIMERU_STATE_DIR = Join-Path $stage.FullName 'state'
    $env:PYTHONNOUSERSITE = '1'
    $runtimeRoot = if ($SourceRoot) { Get-KimeruAbsolutePath $SourceRoot (Get-Location).Path } else { $stage.FullName }
    $python = Select-KimeruPython -SourceRoot $runtimeRoot -StageRoot $update.Root
    Test-KimeruRuntime -Python $python -StageRoot $update.Root
    $check = Invoke-KimeruPython -Python $python -WorkingDirectory $update.Root -Arguments @('-B','-m','kimeru','--backend','stub','validate') -Capture
    if ($check.ExitCode -ne 0) { Stop-KimeruDay '判断グラフまたは進め方の型を確認できませんでした。' }
    Write-Host '検証成功　同梱 ZIP の SHA-256、Python、本体、判断グラフ、進め方の型を確認しました。'
    Write-Host '実際の Teams 連携とモデルの動作は検証対象外です。本番処理は開始していません。'
    $status = 0
} catch {
    $reason = $_.Exception.Message
    if (-not $reason.StartsWith('KIMERU: ')) { $reason = '配布ファイルの構成と一時フォルダーの利用権限を確認してください。' }
    Write-Host "検証失敗　$reason" -ForegroundColor Red
} finally {
    if ($null -ne $stage) {
        try {
            $resolved = (Resolve-Path -LiteralPath $stage.FullName -ErrorAction Stop).ProviderPath
            $expected = [IO.Path]::GetFullPath((Join-Path $base $name))
            if ($resolved -ne $expected -or $name -notmatch '^kimeru-verify-[a-f0-9]{32}$' -or
                ((Get-Item -LiteralPath $resolved -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'Unverified temporary path'
            }
            Remove-Item -LiteralPath $resolved -Recurse -Force -ErrorAction Stop
        } catch {
            Write-Warning "検証用の一時フォルダーを消去できませんでした。$($stage.FullName)"
            $status = 1
        }
    }
}
exit $status
