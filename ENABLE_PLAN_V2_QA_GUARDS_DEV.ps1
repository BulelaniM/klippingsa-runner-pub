# KlippingSA — enable Plan V2 QA gates in a DEVELOPMENT COPY only.
# This script backs up config.json, merges only the required QA keys,
# forces uploads off, verifies JSON parseability, and rolls back on failure.
$ErrorActionPreference = "Stop"

$project = (Get-Location).Path
$configPath = Join-Path $project "config.json"
$botPath = Join-Path $project "bot.py"

if (-not (Test-Path $botPath)) { throw "bot.py not found in current directory: $project" }
if (-not (Test-Path $configPath)) { throw "config.json not found. Copy your normal config into this development folder first." }

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupPath = Join-Path $project "config.json.backup_planv2qa_$stamp"
Copy-Item -LiteralPath $configPath -Destination $backupPath

try {
    $cfgText = [System.IO.File]::ReadAllText($configPath, [System.Text.Encoding]::UTF8)
    $cfg = $cfgText | ConvertFrom-Json

    $settings = [ordered]@{
        # Safe diagnostics: the QA CLI never uploads; also make a later full run in this dev
        # copy non-publishing by default until an operator explicitly changes it.
        upload = $false

        # Mastering and QA contracts, aligned to the build prompt.
        plan_v2_audio_targets_enabled = $true
        short_master_loudness_lufs = -12.5
        plan_v2_master_true_peak_db = -2.0
        plan_v2_audio_true_peak_ceiling_db = -1.0
        master_audio_normalization = $true

        # Make the existing visual collision a review/blocking signal, not a silent pass.
        qa_block_caption_text_collisions = $true

        # Require a genuine 8+ second animated long-form outro and verify its audio carry.
        plan_v2_outro_required = $true
        end_card_seconds = 8.0
        qa_long_silence_critical_seconds = 3.0
    }

    foreach ($key in $settings.Keys) {
        $property = $cfg.PSObject.Properties[$key]
        if ($null -ne $property) {
            $cfg.$key = $settings[$key]
        } else {
            $cfg | Add-Member -MemberType NoteProperty -Name $key -Value $settings[$key]
        }
    }

    $json = $cfg | ConvertTo-Json -Depth 100
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($configPath, ($json + "`n"), $utf8NoBom)

    & python -c "import json; json.load(open('config.json', encoding='utf-8')); print('config.json parse: PASS')"
    if ($LASTEXITCODE -ne 0) { throw "Python could not parse the merged config; restoring backup." }

    Write-Host ""
    Write-Host "Plan V2 QA gates enabled in this development copy."
    Write-Host "Upload forced off. Backup: $backupPath"
    Write-Host "A permitted local music track is NOT enabled/selected by this script."
    Write-Host "Before expecting outro audio-carry to pass, add a track you have permission to use under assets\music and enable background_music_enabled in this dev config."
    Write-Host ""
    Write-Host "Next run these diagnostics (a non-zero exit is expected when the current render fails a critical gate):"
    Write-Host 'python bot.py qa "out\20261013_1145_teaser.mp4" short'
    Write-Host 'python bot.py qa "out\20261012_1800_story.rendering.mp4" long'
} catch {
    Copy-Item -LiteralPath $backupPath -Destination $configPath -Force
    throw "Settings were rolled back. Backup retained at $backupPath. Cause: $($_.Exception.Message)"
}
