$ErrorActionPreference = "Stop"

$project = (Get-Location).Path
$sourcePath = Join-Path $project "edit_compiler.py"
$testSource = Join-Path $PSScriptRoot "test_edit_compiler_timeout.py"
$testPath = Join-Path $project "test_edit_compiler_timeout.py"

if (-not (Test-Path -LiteralPath $sourcePath)) {
    throw "edit_compiler.py not found in current directory: $project. Run this from the project root."
}
if (-not (Test-Path -LiteralPath $testSource)) {
    throw "Test payload not found next to installer: $testSource"
}

$text = [System.IO.File]::ReadAllText($sourcePath, [System.Text.Encoding]::UTF8).Replace("`r`n", "`n")

function Replace-ExactlyOnce([string]$Content, [string]$Old, [string]$New, [string]$Label) {
    $count = ([regex]::Matches($Content, [regex]::Escape($Old))).Count
    if ($count -ne 1) {
        throw "Expected exactly one match for '$Label' in edit_compiler.py; found $count. No project files were changed. Check this file's version before applying."
    }
    return $Content.Replace($Old, $New)
}

$oldLoop = @'
        last_error = "FFmpeg overlay render failed"
        while prepared:
            tmp.unlink(missing_ok=True)
'@
$newLoop = @'
        last_error = "FFmpeg overlay render failed"
        # A timeout is a whole-graph failure, not proof that the last event caused it.
        # Give complex graphs a bounded budget, then abort on timeout rather than retrying
        # the complete render once per visual.
        overlay_timeout_seconds = max(300.0, min(1800.0, duration * 3.0 + 8.0 * len(prepared)))
        while prepared:
            tmp.unlink(missing_ok=True)
'@

$oldTimeout = 'timeout=max(120, duration*2.5)'
$newTimeout = 'timeout=overlay_timeout_seconds'

$oldHandler = @'
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
                tmp.unlink(missing_ok=True)
                dropped = prepared.pop()
                skipped.append({"reason": "render failed; dropped and retried", "event": dropped.get("label", ""),
                                "error": last_error[:220]})
                if log_fn: log_fn("Edit Director dropped one failed visual and is retrying:", last_error[:180])
'@
$newHandler = @'
            except subprocess.TimeoutExpired as exc:
                # The combined FFmpeg graph exceeded its time budget. Do not blame/drop
                # the last event and do not loop through the same expensive render again.
                last_error = (
                    f"TimeoutExpired: Edit Director overlay pass exceeded "
                    f"{overlay_timeout_seconds:.0f}s; original render retained"
                )
                tmp.unlink(missing_ok=True)
                timeout_details = list(skipped)
                timeout_details.extend({
                    "reason": "overlay pass timed out; not individually blamed; original render retained",
                    "event": event.get("label", ""),
                } for event in prepared)
                if log_fn:
                    log_fn("Edit Director overlay pass timed out; aborting overlay retries and retaining original render:", last_error[:220])
                return {
                    "status": "fallback", "reason": last_error, "applied": 0,
                    "skipped": len(timeout_details), "details": timeout_details, "credits": [],
                    "face_detection_available": face_detection_available,
                    "face_detection_reason": face_detection_reason or None,
                    "geometric_only_events": geometry_only_events,
                    "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                         "synthetic_preview_face_detector_available" if face_detection_available else
                         "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required",
                }
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
                tmp.unlink(missing_ok=True)
                dropped = prepared.pop()
                skipped.append({"reason": "render failed; dropped and retried", "event": dropped.get("label", ""),
                                "error": last_error[:220]})
                if log_fn: log_fn("Edit Director dropped one failed visual and is retrying:", last_error[:180])
'@

# Normalize here-string leading/trailing newline to match the normalized Python source.
$oldLoop = $oldLoop.Trim([char[]]"`r`n")
$newLoop = $newLoop.Trim([char[]]"`r`n")
$oldHandler = $oldHandler.Trim([char[]]"`r`n")
$newHandler = $newHandler.Trim([char[]]"`r`n")

$newText = Replace-ExactlyOnce $text $oldLoop $newLoop "timeout-budget insertion"
$newText = Replace-ExactlyOnce $newText $oldTimeout $newTimeout "FFmpeg timeout expression"
$newText = Replace-ExactlyOnce $newText $oldHandler $newHandler "TimeoutExpired handler"

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backup = "$sourcePath.backup_timeoutfix_$stamp"
Copy-Item -LiteralPath $sourcePath -Destination $backup

try {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($sourcePath, ($newText + "`n"), $utf8NoBom)
    & python -m py_compile $sourcePath
    if ($LASTEXITCODE -ne 0) { throw "python -m py_compile failed." }

    if (Test-Path -LiteralPath $testPath) {
        $testBackup = "$testPath.backup_timeoutfix_$stamp"
        Copy-Item -LiteralPath $testPath -Destination $testBackup
        Write-Host "Existing test backed up: $testBackup"
    }
    Copy-Item -LiteralPath $testSource -Destination $testPath -Force
    Write-Host "Edit Director timeout fix installed in: $sourcePath"
    Write-Host "Backup retained: $backup"
    Write-Host "Test installed: $testPath"
    Write-Host "Next: python -m pytest -q test_edit_compiler_timeout.py test_edit_director.py"
    Write-Host "No config, state, media, or upload settings were changed."
} catch {
    Copy-Item -LiteralPath $backup -Destination $sourcePath -Force
    throw "Installation rolled back; original edit_compiler.py restored from backup. Cause: $($_.Exception.Message)"
}
