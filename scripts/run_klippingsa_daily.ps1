$ErrorActionPreference = 'Stop'
$env:SA_BOT_NO_UPLOAD = '1'
$env:SA_BOT_NO_PUBLISH = '1'
$env:SA_VIRAL_BOT_DISABLE_UPLOADS = '1'
$env:SA_VIRAL_BOT_NO_UPLOAD = '1'
$env:SA_VIRAL_BOT_NO_PUBLISH = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:SA_BOT_KLIPPINGSA_MODAL_RENDER = '0'
$env:SA_BOT_KLIPPINGSA_DAILY_POLICY = '1'
$env:SA_BOT_KLIPPINGSA_SOURCE_DIALOGUE = '1'
$env:SA_BOT_KLIPPINGSA_FREE_AV_REVIEW = '1'
$env:SA_BOT_KLIPPINGSA_FREE_TRANSCRIPT_FALLBACK = '1'
$env:SA_BOT_KLIPPINGSA_AUDIO_DIPS = '1'
$env:SA_BOT_KLIPPINGSA_COLD_OPEN = '1'
$env:SA_BOT_KLIPPINGSA_LOW_RISK_FALLBACK = '1'
Remove-Item Env:SA_BOT_KLIPPINGSA_STORY_CONFIG -ErrorAction SilentlyContinue

$devRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if ($devRoot -ne 'C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223') {
    throw 'KlippingSA daily runner requires the approved DEV checkout'
}
$logFolder = 'D:\SA_Viral_Bot\KlippingSA\story_first_refresh_20261117\reports\klippingsa_daily'
New-Item -ItemType Directory -Path $logFolder -Force | Out-Null
$logFile = Join-Path $logFolder ((Get-Date -Format 'yyyy-MM-dd_HHmmss') + '.log')
$previousErrorAction = $ErrorActionPreference
$ErrorActionPreference = 'Continue' # Windows PowerShell sends Python warnings through stderr.
$sast = [TimeZoneInfo]::ConvertTime((Get-Date), [TimeZoneInfo]::FindSystemTimeZoneById('South Africa Standard Time'))
if ($sast.Hour -ge 20) {
    & py -3.11 -B (Join-Path $devRoot 'bot.py') klip-live --bank-cutoff > $logFile 2> ($logFile + '.stderr')
    exit $LASTEXITCODE
}
& py -3.11 -B (Join-Path $devRoot 'bot.py') run --channel klippingsa --daily > $logFile 2> ($logFile + '.stderr')
$exitCode = $LASTEXITCODE
$ErrorActionPreference = $previousErrorAction
$dailyResult = Get-Content -LiteralPath $logFile -Raw | ConvertFrom-Json
if ($dailyResult.status -in @('WAITING_FOR_TOPIC', 'HOLD')) {
    $ErrorActionPreference = 'Continue'
    & py -3.11 -B (Join-Path $devRoot 'bot.py') klip-live --force-fresh > ($logFile + '.discovery.log') 2> ($logFile + '.discovery.stderr')
    exit $LASTEXITCODE
}
exit $exitCode
