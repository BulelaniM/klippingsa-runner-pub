$ErrorActionPreference = 'Stop'

# Read-only collection helper for KlippingSA collision-QA investigation.
# It intentionally excludes config.json, .env, state files, logs, credentials, and videos.
$root = 'C:\Users\Bulel\sa_viral_bot'
$stamp = '20261013_1145_teaser'

if (-not (Test-Path -LiteralPath (Join-Path $root 'bot.py'))) {
    throw "bot.py not found under $root. Run this script without changing the configured project path."
}

$workRoot = Join-Path $root 'work'
New-Item -ItemType Directory -Force -Path $workRoot | Out-Null
$runId = Get-Date -Format 'yyyyMMdd_HHmmss'
$bundleDir = Join-Path $workRoot "qa_collision_review_$runId"
$srcDir = Join-Path $bundleDir 'source'
$metaDir = Join-Path $bundleDir 'output_metadata'
New-Item -ItemType Directory -Force -Path $srcDir, $metaDir | Out-Null

$sourceFiles = @(
    'bot.py',
    'editorial_vision.py',
    'test_plan_v2_quality_policy.py',
    'test_bot_editorial_pro.py'
)
$copiedSource = @()
foreach ($name in $sourceFiles) {
    $src = Join-Path $root $name
    if (Test-Path -LiteralPath $src -PathType Leaf) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $srcDir $name) -Force
        $copiedSource += $name
    } else {
        Write-Warning "Optional source/test file not found: $name"
    }
}

$metadataFiles = @(
    "out\${stamp}_meta.json",
    "out\${stamp}_edit_decision_list.json",
    "out\${stamp}_visual_qa.json",
    "out\${stamp}_qa.json",
    "out\${stamp}_render.json",
    "run\${stamp}_render.json"
)
$copiedMetadata = @()
foreach ($rel in $metadataFiles) {
    $src = Join-Path $root $rel
    if (Test-Path -LiteralPath $src -PathType Leaf) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $metaDir ([IO.Path]::GetFileName($rel))) -Force
        $copiedMetadata += $rel
    }
}

$readme = @"
KlippingSA caption/background collision QA review bundle
Created: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
Project stamp: $stamp

Source files copied:
$($copiedSource -join "`r`n")

Output metadata copied:
$($copiedMetadata -join "`r`n")

This bundle intentionally excludes config.json, .env, state.json, credentials, logs, cache files, and media/video files.
It is for source-level collision detector review and tracing the known disclaimer/text-heavy section to its saved plan.
"@
Set-Content -LiteralPath (Join-Path $bundleDir 'README_REVIEW_SCOPE.txt') -Value $readme -Encoding UTF8

$zipPath = Join-Path $workRoot "qa_collision_review_$runId.zip"
Compress-Archive -Path (Join-Path $bundleDir '*') -DestinationPath $zipPath -CompressionLevel Optimal

Write-Host ''
Write-Host 'Collision-QA review bundle created:' -ForegroundColor Green
Write-Host $zipPath
Write-Host ''
Write-Host 'Included source files:'
$copiedSource | ForEach-Object { Write-Host "  - $_" }
Write-Host 'Included metadata files:'
$copiedMetadata | ForEach-Object { Write-Host "  - $_" }
Write-Host ''
Write-Host 'Please inspect the ZIP contents before sharing. Do not add config.json, .env, state.json, or credentials.'
