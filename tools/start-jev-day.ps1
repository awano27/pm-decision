<# Compatibility entry point. The production runner is local Kev only. #>
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$SourceRoot = '', [string]$Out = '', [string]$Inbox = '', [string]$StateDir = '',
    [ValidateRange(0.01, 24)][double]$Hours = 8, [ValidateRange(1, 60)][int]$Minutes = 5,
    [switch]$DisableExistingTasks, [string]$KevDir = '',
    [ValidateSet('kev-4b', 'kev-0.8b')][string]$KevModel = '',
    [ValidateRange(1, 1800)][int]$KevWaitSec = 600
)
$generic = [IO.Path]::Combine($PSScriptRoot, 'start-kimeru-day.ps1')
if ($MyInvocation.InvocationName -eq '.') { . $generic; return }
& $generic @PSBoundParameters
exit $LASTEXITCODE
