# KlippingSA Editorial Pro — v7.5.1 spatial collision evidence patch

## Purpose

The supplied v7.5.0 source counted any two bright horizontal bands in the lower frame as a caption/background collision. On the supplied frames, bright baby clothing and car reflections were enough to create extra bands. Meanwhile, the oversized saturated pink disclaimer text at approximately 32.25 seconds was filtered out as too large to be a glyph.

This patch adds a second vision signal for broad rows of large, saturated text components, and blocks only when one of those rows overlaps a lower caption-like bright band in both x and y. Generic bright-band counts remain QA warnings rather than being mislabelled as confirmed collisions. The gate still fails closed if the analyzer is unavailable or its report lacks the new spatial-overlap evidence schema.

The detector is still a heuristic, not OCR or source-layer ground truth. It is targeted to large colored text such as the observed pink disclaimer; monochrome, low-saturation or unusual text treatments can still require a human review. Keep uploads disabled until the teaser's underlying disclaimer visual is corrected and final QA passes.

## Files in this overlay

- `bot.py` — uses the new spatial-overlap evidence for the critical collision check; pipeline version bumped to 7.5.1.
- `editorial_vision.py` — emits `large_saturated_background_text_overlap_v1` evidence and separate timestamps for generic multi-band candidates.
- `test_plan_v2_quality_policy.py` — regression tests the blocking policy and legacy-schema fail-closed behavior.
- `test_bot_editorial_pro.py` — updates the pipeline version source assertion.
- `test_editorial_vision_collision.py` — synthetic CV regressions for overlapping disclaimer text, non-overlapping text rows, and ordinary bright scene details.

## Safe installation

1. Make a full backup and use a separate development copy of `C:\Users\Bulel\sa_viral_bot`. This overlay replaces complete copies of `bot.py`, `editorial_vision.py`, and the named tests from the review bundle. Compare local changes first; do not apply over a working copy that has newer edits.
2. Extract the ZIP into that development copy, preserving its root paths. Do **not** replace `config.json`, `.env`, `state.json`, credentials, plans, assets, or media. Keep `upload` set to `false`.
3. The pipeline version bump invalidates version-specific caches/manifests. This is intentional; do not copy generated cache files from the older version.
4. Run in PowerShell from the development project root:

```powershell
python -m py_compile bot.py editorial_vision.py test_plan_v2_quality_policy.py test_bot_editorial_pro.py test_editorial_vision_collision.py
python -m pytest -q test_editorial_vision_collision.py test_plan_v2_quality_policy.py test_bot_editorial_pro.py -k "not render_and_cache_reuse_with_local_fixture"
```

5. Run QA on the **existing A/B outputs** (no rerender needed to test QA detection):

```powershell
$abRoot = "work\phase3_ab\20261013_1145_teaser_20261014_103029"
python bot.py qa "$abRoot\motion_off\render.mp4" short
python bot.py qa "$abRoot\motion_on\render.mp4" short
```

A non-zero exit is expected if the actual disclaimer collision or other critical failures remain. Inspect the newly written `render_visual_qa.json` and `render_qa.json` inside each mode folder. The spatial detector should be reported as `large_saturated_background_text_overlap_v1`; check whether the known disclaimer moment appears in `collision_timestamps`.

## What this does not fix

This patch improves detection; it does not remove the disclaimer slide, change captions, or identify which planned insert generated the frame. The ZIP uploaded for review did **not** include the matching saved plan files (`out\20261013_1145_teaser_meta.json` and `out\20261013_1145_teaser_edit_decision_list.json`), so the original source asset and placement cannot yet be traced. Use the separate metadata-only collection helper to send those two files for the source-edit step. Never include `config.json` or `.env`.

## QA artifact caveat

The two QA JSONs inside `qa_collision_review_20261014_112256.zip` describe the earlier 46.6-second output (`-12.9 LUFS`, true peak `-0.9 dBFS`, `scan_mode: keyframes`). The A/B logs you shared describe different 43.13-second renders (`-13.1 LUFS`, true peak `-1.5 dBFS`). Do not use those older JSON measurements to represent either A/B render.
