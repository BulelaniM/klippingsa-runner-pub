<#
.SYNOPSIS
    Registers or removes the recurring Windows Scheduled Task that runs
    The Paper Trail V3 autonomous pipeline headlessly on Google Colab Ultra GPU.
    Zero local rendering; SA_BOT_NO_UPLOAD=1 and SA_BOT_NO_PUBLISH=1 locked by default.
#>
param(
    [switch]$Uninstall,
    [switch]$LocalOnly,
    [string]$DailyAt = "06:00",
    [ValidateSet("L4", "A100", "T4", "H100")]
    [string]$Gpu = "L4",
    [int]$Episodes = 1,
    [string]$TaskName = "PaperTrail_ColabUltra_AutoDraft"
)

$ErrorActionPreference = "Stop"
$DevRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $DevRoot "work\colab_outputs"
$LogFile = Join-Path $LogDir "scheduler.log"
$RunnerScript = Join-Path $DevRoot "tools\colab_production_runner.py"

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task: $TaskName"
    exit 0
}

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

$PythonExe = (Get-Command python -ErrorAction Stop).Source
if ($LocalOnly) {
    $CmdInner = "set SA_BOT_NO_UPLOAD=1 && set SA_BOT_NO_PUBLISH=1 && cd /d `"$DevRoot`" && `"$PythonExe`" `"$RunnerScript`" --autonomous --execute --gpu $Gpu --episodes $Episodes >> `"$LogFile`" 2>&1"
    $TaskDesc = "Autonomous Google AI Ultra Colab GPU documentary draft generator (SA_BOT_NO_UPLOAD=1)"
} else {
    $CmdInner = "set SA_BOT_NO_PUBLISH=1 && cd /d `"$DevRoot`" && `"$PythonExe`" `"$RunnerScript`" --autonomous --execute --upload-draft --gpu $Gpu --episodes $Episodes >> `"$LogFile`" 2>&1"
    $TaskDesc = "Autonomous Google AI Ultra Colab GPU documentary generator + YouTube Private draft upload (SA_BOT_NO_PUBLISH=1)"
}

$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $CmdInner" -WorkingDirectory $DevRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $DailyAt
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description $TaskDesc `
    -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName' daily at $DailyAt on GPU $Gpu -> $LogFile"
