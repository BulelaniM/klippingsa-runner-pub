param(
    [Parameter(Mandatory=$true)][string]$ProductionRoot,
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$ReleaseSha256
)
$ErrorActionPreference = 'Stop'
$resolvedRoot = (Resolve-Path -LiteralPath $ProductionRoot).Path
if ($resolvedRoot -ne 'C:\Users\Bulel\sa_viral_bot') { throw 'Production root mismatch' }
$env:SA_BOT_PRODUCTION_RELEASE_SHA256 = $ReleaseSha256
$env:SA_BOT_SHARED_QUOTA_ROOT = $resolvedRoot
# Every external readiness/identity/real-proof check runs before a task change.
& $Python (Join-Path $resolvedRoot 'production_controller.py') activation-check --root $resolvedRoot
if ($LASTEXITCODE -ne 0) { throw 'Activation gates failed; no scheduled task changed' }
$existing = Get-ScheduledTask -TaskName 'sa_viral_bot' -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq 'Running') { throw 'Existing controller is running; no replacement performed' }
$backupDir = Join-Path $resolvedRoot 'reports\scheduler_rollback'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
if ($existing) {
    Export-ScheduledTask -TaskName 'sa_viral_bot' | Set-Content -LiteralPath (Join-Path $backupDir ('sa_viral_bot_' + (Get-Date -Format 'yyyyMMddHHmmss') + '.xml')) -Encoding Unicode
}
# Pin the manifest for future independent Python invocations. No secrets are
# placed in the scheduler arguments or the generated launcher.
$launcher = Join-Path $resolvedRoot 'scripts\run_autonomous.ps1'
$content = @"
`$env:SA_BOT_PRODUCTION_RELEASE_SHA256 = '$ReleaseSha256'
`$env:SA_BOT_SHARED_QUOTA_ROOT = '$resolvedRoot'
`$env:SA_BOT_SCHEDULED = '1'
& '$Python' '$resolvedRoot\scripts\autonomous_runtime.py' tick --root '$resolvedRoot'
exit `$LASTEXITCODE
"@
Set-Content -LiteralPath $launcher -Value $content -Encoding UTF8
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $launcher + '"') -WorkingDirectory $resolvedRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 55)
# Reuse one task name; never leave two independently active controllers.
Register-ScheduledTask -TaskName 'sa_viral_bot' -Action $action -Trigger @($trigger,$logonTrigger) -Settings $settings -Description 'Private-only quota-aware SA Viral Bot; production manifest pinned' -Force | Out-Null
$monitor = Join-Path $resolvedRoot 'scripts\monitor_autonomous.ps1'
$monitorContent = @"
`$env:SA_BOT_PRODUCTION_RELEASE_SHA256 = '$ReleaseSha256'
`$env:SA_BOT_SHARED_QUOTA_ROOT = '$resolvedRoot'
& '$Python' '$resolvedRoot\scripts\autonomous_runtime.py' monitor --root '$resolvedRoot'
exit `$LASTEXITCODE
"@
Set-Content -LiteralPath $monitor -Value $monitorContent -Encoding UTF8
$monitorAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $monitor + '"') -WorkingDirectory $resolvedRoot
$monitorTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes 5)
$monitorSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName 'sa_viral_bot_monitor' -Action $monitorAction -Trigger $monitorTrigger -Settings $monitorSettings -Description 'Read runtime health and maintain existing ntfy deadman; no production or paid work' -Force | Out-Null
$readback = Get-ScheduledTask -TaskName 'sa_viral_bot'
if (-not $readback.Settings.Enabled -or $readback.Actions.Execute -ne 'powershell.exe') { throw 'Scheduler readback failed' }
$readback | Select-Object TaskName,State
Get-ScheduledTask -TaskName 'sa_viral_bot_monitor' | Select-Object TaskName,State
