$ErrorActionPreference = "Stop"

$testPath = Join-Path (Get-Location).Path "test_bot_editorial_pro.py"
if (-not (Test-Path -LiteralPath $testPath -PathType Leaf)) {
    throw "test_bot_editorial_pro.py not found in current directory. Run this from the project root."
}

$text = [System.IO.File]::ReadAllText($testPath, [System.Text.Encoding]::UTF8)
$methodMarker = "    def test_real_media_integrity_check(self):"
$methodStart = $text.IndexOf($methodMarker, [System.StringComparison]::Ordinal)
if ($methodStart -lt 0) {
    throw "Could not locate test_real_media_integrity_check; no file was changed."
}

$methodEnd = $text.IndexOf("    def ", $methodStart + $methodMarker.Length, [System.StringComparison]::Ordinal)
if ($methodEnd -lt 0) { $methodEnd = $text.Length }
$method = $text.Substring($methodStart, $methodEnd - $methodStart)
if ($method.Contains('"-af", "volume=9dB"')) {
    Write-Host "The fixture loudness fix is already present; no change made."
    exit 0
}

$newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
$old = '                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",' + $newline +
       '                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",'
$count = ([regex]::Matches($method, [regex]::Escape($old))).Count
if ($count -ne 1) {
    throw "Expected exactly one audio/video fixture command in this test method; found $count. No file was changed."
}

$replacement = '                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",' + $newline +
               '                "-af", "volume=9dB",' + $newline +
               '                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",'
$newMethod = $method.Replace($old, $replacement)
$newText = $text.Substring(0, $methodStart) + $newMethod + $text.Substring($methodEnd)

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupPath = "$testPath.backup_fixture_loudness_$stamp"
Copy-Item -LiteralPath $testPath -Destination $backupPath
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($testPath, $newText, $utf8NoBom)

Write-Host "Applied the test-only loudness fixture fix."
Write-Host "Backup: $backupPath"
Write-Host "Changed file: $testPath"
Write-Host "Only test_real_media_integrity_check was changed; bot.py and config.json were not touched."
