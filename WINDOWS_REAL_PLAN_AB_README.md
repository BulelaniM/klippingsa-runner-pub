# Windows A/B render using the same saved KlippingSA plan

Use `RUN_PHASE3_MOTION_AB_DEV.ps1` from a **development copy** of the v7.5.0 Phase 3 project. The script temporarily sets `phase3_motion_continuity_enabled` off and on, forces `upload=false` during both rerenders, copies both outputs and QA artifacts to `work\phase3_ab\...`, and restores the original config, saved plan, EDL, rendered output, render manifest and tracked QA artifacts in a `finally` block.

## Command

Run from the project root in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\RUN_PHASE3_MOTION_AB_DEV.ps1 -Stamp 20261013_1145 -OutputId teaser -Kind short
```

For long form, use `-Stamp 20261012_1800 -OutputId story -Kind long` if that output is represented by a non-empty `story` item list in `out\20261012_1800_meta.json`.

## Output

The script creates a uniquely timestamped folder under `work\phase3_ab\<stamp>_<id>_<runid>\` containing `motion_off\render.mp4`, `motion_on\render.mp4`, the per-mode QA JSON/log/visual QA artifacts/contact sheets, and `AB_SUMMARY.json`. The summary records the SHA-256 of the saved plan items and hashes of each rendered output. Each rerender can have a non-zero exit code because known QA defects may still block acceptance; the script keeps the report if the output file exists.

## Safety and limits

- Run only in a development copy, not the production folder.
- The rerender CLI itself does not upload; the script also sets the `upload` config value to false while running.
- It toggles only the motion-continuity flag, so timing, source list, captions and all other settings stay the same.
- It backs up/restores only tracked files related to this specific output and the config/meta/EDL/render manifest. It does not erase caches, state or assets.
- Inspect the generated contact sheets and compare QA reports. A different hash proves the flag affected output, not that the flag-on output is automatically better.
- This script has not been executed on Windows in this environment. Inspect the script before running and keep a folder backup.
