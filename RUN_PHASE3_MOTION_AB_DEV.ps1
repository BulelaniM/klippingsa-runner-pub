param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9A-Za-z_-]+$')][string]$Stamp,
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9A-Za-z_-]+$')][string]$OutputId,
    [Parameter(Mandatory = $true)][ValidateSet('short', 'long')][string]$Kind,
    [string]$ProjectRoot = (Get-Location).Path
)

# Re-renders one saved plan twice, changing ONLY phase3_motion_continuity_enabled.
# Upload is forced off while the test runs. config/meta/EDL/original output and report
# artifacts are restored exactly in finally; A/B copies are kept in work\phase3_ab\...
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath $ProjectRoot).Path
$scriptPath = Join-Path $project 'rerender_output.py'
$configPath = Join-Path $project 'config.json'
$outDir = Join-Path $project 'out'
$metaPath = Join-Path $outDir ("{0}_meta.json" -f $Stamp)
$edlPath = Join-Path $outDir ("{0}_edit_decision_list.json" -f $Stamp)
$outputName = "{0}_{1}" -f $Stamp, $OutputId
$outputPath = Join-Path $outDir ($outputName + '.mp4')
$runDir = Join-Path (Join-Path (Join-Path $project 'work') 'runs') $Stamp
$renderManifestPath = Join-Path $runDir ($outputName + '_render.json')
$directivePath = Join-Path $runDir ($outputName + '_edit_directive.json')

foreach ($p in @($scriptPath, $configPath, $metaPath, $outputPath)) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "Required file missing: $p" }
}

$metaOriginal = Get-Content -LiteralPath $metaPath -Raw -Encoding UTF8 | ConvertFrom-Json
$specs = $metaOriginal.plan.outputs
$spec = @($specs | Where-Object { [string]$_.id -eq $OutputId } | Select-Object -First 1)
if ($spec.Count -eq 0) { throw "Output ID '$OutputId' not found in saved plan $metaPath" }
if (@($spec[0].items).Count -eq 0) { throw "Saved plan output '$OutputId' has no items" }

$runId = Get-Date -Format 'yyyyMMdd_HHmmss'
$abRoot = Join-Path (Join-Path $project 'work\phase3_ab') ("{0}_{1}_{2}" -f $Stamp, $OutputId, $runId)
New-Item -ItemType Directory -Path $abRoot -Force | Out-Null
$backupDir = Join-Path $abRoot 'original_state'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$tracked = @{}
$backupCounter = 0

function Track-Original([string]$Path) {
    if ($script:tracked.ContainsKey($Path)) { return }
    $script:tracked[$Path] = @{ Exists = (Test-Path -LiteralPath $Path -PathType Leaf); Backup = $null }
    if ($script:tracked[$Path].Exists) {
        $script:backupCounter++
        $safeName = ('{0:D3}_{1}' -f $script:backupCounter, [System.IO.Path]::GetFileName($Path))
        $backup = Join-Path $script:backupDir $safeName
        Copy-Item -LiteralPath $Path -Destination $backup -Force | Out-Null
        $script:tracked[$Path].Backup = $backup
    }
}
function Get-OutputArtifacts {
    $list = [System.Collections.Generic.List[string]]::new()
    foreach ($p in @($script:outputPath, $script:renderManifestPath, $script:directivePath)) { $list.Add($p) }
    foreach ($suffix in @('_qa.json', '_visual_qa.json', '_visual_report.json', '_image_credits.json')) {
        $list.Add((Join-Path $script:outDir ($script:outputName + $suffix)))
    }
    if (Test-Path -LiteralPath $script:outDir -PathType Container) {
        foreach ($file in Get-ChildItem -LiteralPath $script:outDir -File) {
            if ($file.Name -like ($script:outputName + '_contact_sheet_*.jpg') -or
                $file.Name -like ($script:outputName + '_visual_contact_sheet*.jpg')) { $list.Add($file.FullName) }
        }
    }
    return @($list | Select-Object -Unique)
}
function Write-ConfigFlag([bool]$Enabled) {
    $cfg = [System.IO.File]::ReadAllText($script:configPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $updates = [ordered]@{ phase3_motion_continuity_enabled = $Enabled; upload = $false }
    foreach ($key in $updates.Keys) {
        $value = $updates[$key]
        if ($null -ne $cfg.PSObject.Properties[$key]) { $cfg.$key = $value }
        else { $cfg | Add-Member -MemberType NoteProperty -Name $key -Value $value }
    }
    $json = $cfg | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText($script:configPath, ($json + "`n"), $script:utf8NoBom)
    $null = Get-Content -LiteralPath $script:configPath -Raw -Encoding UTF8 | ConvertFrom-Json
}
function Restore-PlanBaseline {
    Copy-Item -LiteralPath (Join-Path $script:backupDir 'original_plan_meta.json') -Destination $script:metaPath -Force | Out-Null
    if (Test-Path -LiteralPath (Join-Path $script:backupDir 'original_plan_edl.json') -PathType Leaf) {
        Copy-Item -LiteralPath (Join-Path $script:backupDir 'original_plan_edl.json') -Destination $script:edlPath -Force | Out-Null
    } elseif (Test-Path -LiteralPath $script:edlPath -PathType Leaf) {
        Remove-Item -LiteralPath $script:edlPath -Force
    }
    # Reset render signature to its original value so each pass starts from the same state.
    if ($script:tracked.ContainsKey($script:renderManifestPath) -and $script:tracked[$script:renderManifestPath].Exists) {
        Copy-Item -LiteralPath $script:tracked[$script:renderManifestPath].Backup -Destination $script:renderManifestPath -Force | Out-Null
    } elseif (Test-Path -LiteralPath $script:renderManifestPath -PathType Leaf) {
        Remove-Item -LiteralPath $script:renderManifestPath -Force
    }
}
function Run-One([string]$Label, [bool]$Enabled) {
    Write-Host "`n=== Phase 3 motion A/B: $Label (phase3_motion_continuity_enabled=$Enabled) ==="
    Restore-PlanBaseline
    Write-ConfigFlag -Enabled $Enabled
    $start = Get-Date
    $renderOutput = & python $scriptPath $Stamp $OutputId 2>&1
    $renderExit = $LASTEXITCODE
    $renderOutput | Out-File -LiteralPath (Join-Path $script:abRoot ($Label + '_rerender.log')) -Encoding UTF8
    if (-not (Test-Path -LiteralPath $script:outputPath -PathType Leaf)) {
        throw "Rerender did not produce $script:outputPath. See $Label`_rerender.log"
    }
    $modeDir = Join-Path $script:abRoot $Label
    New-Item -ItemType Directory -Path $modeDir -Force | Out-Null
    Copy-Item -LiteralPath $script:outputPath -Destination (Join-Path $modeDir 'render.mp4') -Force | Out-Null
    $qaOutput = & python (Join-Path $script:project 'bot.py') qa $script:outputPath $script:Kind 2>&1
    $qaExit = $LASTEXITCODE
    $qaOutput | Out-File -LiteralPath (Join-Path $modeDir 'qa_stdout.txt') -Encoding UTF8
    foreach ($artifact in Get-OutputArtifacts) {
        if (Test-Path -LiteralPath $artifact -PathType Leaf) {
            Copy-Item -LiteralPath $artifact -Destination $modeDir -Force | Out-Null
        }
    }
    $qaPath = Join-Path $script:outDir ($script:outputName + '_qa.json')
    $q = $null
    if (Test-Path -LiteralPath $qaPath -PathType Leaf) {
        try { $q = Get-Content -LiteralPath $qaPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch {}
    }
    $renderHash = (Get-FileHash -LiteralPath (Join-Path $modeDir 'render.mp4') -Algorithm SHA256).Hash
    $result = [ordered]@{
        mode = $Label; phase3_motion_continuity_enabled = $Enabled
        render_exit_code = $renderExit; qa_exit_code = $qaExit
        output = (Join-Path $modeDir 'render.mp4'); sha256 = $renderHash
        duration_seconds = if ($null -ne $q) { $q.seconds } else { $null }
        scene_change_count = if ($null -ne $q -and $null -ne $q.visual_analysis) { $q.visual_analysis.scene_cut_count } else { $null }
        lufs = if ($null -ne $q) { $q.lufs } else { $null }
        true_peak_dbfs = if ($null -ne $q) { $q.true_peak_dbfs } else { $null }
        qa_status = if ($null -ne $q) { $q.status } else { 'missing_report' }
        critical_failures = if ($null -ne $q) { @($q.critical_failures) } else { @('QA report missing') }
        render_seconds = [math]::Round(((Get-Date) - $start).TotalSeconds, 2)
    }
    $result | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath (Join-Path $modeDir 'summary.json') -Encoding UTF8
    Write-Host ("Saved {0}; render exit={1}, QA={2}" -f $Label, $renderExit, $result.qa_status)
    return $result
}

# Track key input/state files and output artifacts before changes.
Track-Original $configPath
Track-Original $metaPath
Track-Original $edlPath
foreach ($p in Get-OutputArtifacts) { Track-Original $p }
Copy-Item -LiteralPath $metaPath -Destination (Join-Path $backupDir 'original_plan_meta.json') -Force | Out-Null
if (Test-Path -LiteralPath $edlPath -PathType Leaf) { Copy-Item -LiteralPath $edlPath -Destination (Join-Path $backupDir 'original_plan_edl.json') -Force | Out-Null }
else { Set-Content -LiteralPath (Join-Path $backupDir 'original_edl_was_missing.txt') -Value 'EDL did not exist before A/B test.' -Encoding UTF8 }
# Plan hash shows both renders originated from the same serialized output items.
$planJson = $metaOriginal.plan | ConvertTo-Json -Depth 100 -Compress
$planBytes = [System.Text.Encoding]::UTF8.GetBytes($planJson)
$sha = [System.Security.Cryptography.SHA256]::Create()
$planHash = ([System.BitConverter]::ToString($sha.ComputeHash($planBytes))).Replace('-', '').ToLowerInvariant()

try {
    $offResult = Run-One -Label 'motion_off' -Enabled $false
    $onResult = Run-One -Label 'motion_on' -Enabled $true
    $summary = [ordered]@{
        stamp = $Stamp; output_id = $OutputId; kind = $Kind
        same_saved_plan_sha256 = $planHash
        upload_enabled_during_test = $false
        motion_off = $offResult; motion_on = $onResult
        output_hashes_differ = ($offResult.sha256 -ne $onResult.sha256)
        note = 'QA critical failures can be expected for current known defects; inspect both QA JSON files and contact sheets. Different hashes show the renderer output changed, not that the on version is automatically better.'
    }
    $summary | ConvertTo-Json -Depth 40 | Set-Content -LiteralPath (Join-Path $abRoot 'AB_SUMMARY.json') -Encoding UTF8
} finally {
    # Restore the main project's relevant output/report files exactly to their pre-test state.
    $current = @(Get-OutputArtifacts)
    foreach ($p in $current) {
        if (-not $script:tracked.ContainsKey($p)) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
    }
    foreach ($p in @($script:tracked.Keys)) {
        $item = $script:tracked[$p]
        if ($item.Exists -and (Test-Path -LiteralPath $item.Backup -PathType Leaf)) {
            $parent = Split-Path -Parent $p
            if (-not (Test-Path -LiteralPath $parent -PathType Container)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
            Copy-Item -LiteralPath $item.Backup -Destination $p -Force | Out-Null
        } elseif (-not $item.Exists -and (Test-Path -LiteralPath $p -PathType Leaf)) {
            Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host "`nA/B render files and reports saved to: $abRoot"
Write-Host 'Original config, saved plan, EDL, output render and tracked QA artifacts have been restored.'
Write-Host 'Review the two contact sheets. A lower movement metric does not by itself mean better editorial framing.'
