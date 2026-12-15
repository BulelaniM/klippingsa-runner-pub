# Changelog — Plan V2 Phase 3: Natural Cuts and Motion Continuity

## Pipeline
- Bumped `PIPELINE_VERSION` from `7.4.2` to `7.5.0` for cache/signature separation.
- All Phase 3 behaviour is opt-in; the legacy path is preserved when the new flags are false.

## Cut and timing safety
- Added region-local word timestamp to source-time conversion with bounds validation, small configurable tolerance, diagnostics and a no-double-shift guard.
- Added matching source-time conversion and bounds checks for regional silence intervals.
- Strict mode requires word-aligned timing and rejects a cut boundary that intersects a detected word; missing/estimated/invalid boundaries are left unchanged and annotated for manual review.
- A trailing ellipsis (`…` or `...`) is no longer treated as proof of sentence completion.
- Transition review records flag trailing ellipses and boundaries that require timing review.

## Motion continuity
- Added configurable keyframe stabilization: normalized bounds, ordering, near-duplicate merging, smoothing and a maximum pan velocity.
- Added opt-in smoothstep easing for dynamic crop expressions; the legacy linear expression is retained when Phase 3 motion is disabled.
- Added a long-form motion gate that rejects timer-driven/unverified zooms and spaces verified semantic/face-centred zoom events.
- The stricter gate runs only when `phase3_motion_continuity_enabled=true`. Legacy explicitly opted-in pattern interrupts remain intact when the new feature flag is false.
- New motion settings are included in render signature/cache invalidation.

## Tests
- Added `test_phase3_natural_motion.py` for source offsets, invalid/out-of-bounds timestamps, silence offset bounds, ellipsis handling, strict review flags, stabilized tracks, bad event timestamps and long-form zoom spacing.
- Existing real FFmpeg short-reframe fixture now renders with smoothstep interpolation.
- Updated pipeline-version assertions in focused tests.
