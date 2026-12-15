$ErrorActionPreference = "Stop"

$project = (Get-Location).Path
$installer = Join-Path $PSScriptRoot "apply_plan_v2_runtime_gate.py"

if (-not (Test-Path (Join-Path $project "bot.py"))) {
    throw "Run this installer from the project root; bot.py was not found in $project"
}
if (-not (Test-Path $installer)) {
    throw "The package is incomplete; missing $installer"
}

Write-Host "Target project: $project" -ForegroundColor Cyan
Write-Host "Precondition: pipeline v7.5.2 and installed Phase 2 contract files are required."
Write-Host "This installer will make timestamped backups and run focused tests."
Write-Host "It will not edit config.json, .env, state.json, media, or upload settings."
Write-Host ""

& python $installer --root $project
if ($LASTEXITCODE -ne 0) {
    throw "Plan V2 runtime gate installer or validation failed. Review the message above; changed files should have been rolled back."
}
