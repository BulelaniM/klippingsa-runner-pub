param([Parameter(Mandatory = $true)][string]$Bundle, [switch]$IndependentSlot)
$ErrorActionPreference = 'Stop'
$env:SA_BOT_NO_UPLOAD = '1'
$env:SA_BOT_NO_PUBLISH = '1'
$env:SA_VIRAL_BOT_DISABLE_UPLOADS = '1'
$env:SA_VIRAL_BOT_NO_PUBLISH = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:MODAL_CONFIG_PATH = 'D:\SA_Viral_Bot\KlippingSA\story_first_refresh_20261117\cache\modal\klipza5.toml'
$env:MODAL_PROFILE = 'klipza5'
Remove-Item Env:MODAL_TOKEN_ID,Env:MODAL_TOKEN_SECRET,Env:MODAL_ENVIRONMENT -ErrorAction SilentlyContinue
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$path = (Resolve-Path -LiteralPath $Bundle).Path
$data = 'D:\SA_Viral_Bot\KlippingSA\story_first_refresh_20261117\'
if (-not $path.StartsWith($data, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Bundle must be inside the KlippingSA external data directory'
}
Push-Location -LiteralPath $root
try {
    @'
from pathlib import Path
import sys
from tools.klippingsa_modal_render import _validate_modal_bundle

data = _validate_modal_bundle(Path(sys.argv[1]))
allowed = (["long"], ["short"]) if sys.argv[2] == "True" else (["long", "short", "short"],)
sys.exit(0 if sorted(data["projects"]) in allowed else 2)
'@ | & py -3.11 -B - $path ([string]$IndependentSlot.IsPresent)
    if ($LASTEXITCODE -ne 0) { throw 'Bundle format does not match the KlippingSA queue selected' }
}
finally {
    Pop-Location
}
& py -3.11 -B (Join-Path $root 'tools\klippingsa_modal_profile.py') status --verify
if ($LASTEXITCODE -ne 0) { throw 'The isolated Modal profile could not be verified' }
$job = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
$queue = if ($IndependentSlot) { '/slots/queue' } else { '/queue' }
& py -3.11 -B -m modal volume put --env main klippingsa-dev-review-queue $path "$queue/$job.zip"
exit $LASTEXITCODE
