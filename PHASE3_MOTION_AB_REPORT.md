# Phase 3 Motion Continuity A/B Render Validation

## Outcome
A controlled A/B render was completed from the same 4-second synthetic panorama source. Both files are 360×640, 30 fps, 4.000 seconds and pass full FFmpeg decode. The flag-on clip uses the Phase 3 keyframe stabilizer and smoothstep expression; the flag-off clip uses raw keyframes with linear interpolation.

## Measured rendered-frame movement
Phase correlation was run on every decoded frame after downscaling grayscale frames to 180×320. Values below are pixel movement/proxies, not editorial quality scores.

| Metric | Flag off | Flag on | Change with flag on |
|---|---:|---:|---:|
| Mean absolute horizontal shift/frame | 13.300px | 1.985px | -85.07% |
| P95 absolute horizontal shift/frame | 35.642px | 4.990px | -86.00% |
| Maximum absolute horizontal shift/frame | 79.029px | 5.007px | -93.66% |
| Mean absolute change in shift | 3.845px | 0.673px | -82.49% |
| Mean absolute acceleration proxy | 5.679 | 1.081 | -80.97% |
| Full decode | PASS | PASS | — |

The flag-on output reduces measured crop shift and shift-change substantially. This synthetic test confirms the enabled path is not identical to the legacy path, the filters render/decode, and movement is constrained. It also shows motion becomes substantially slower. This is not proof that it is the right speed for a specific story; human review of real footage is still necessary.

## Deliverables
- `synthetic_panorama_source.mp4` — shared source
- `motion_off_linear.mp4` — raw keyframes / linear interpolation
- `motion_on_stabilized_smoothstep.mp4` — stabilized keyframes / smoothstep interpolation
- `motion_off_on_contact_sheet.jpg` — matched-time visual comparison
- `motion_ab_metrics.png` — quantitative comparison chart
- `motion_ab_report.json` — full report, expressions and keyframes
- `run_motion_ab.py` — reproducible harness

## Limits
Python 3.13.5 and FFmpeg 7.1.5 were used here, not Windows 11/Python 3.11. Test footage is synthetic, with no narration, real faces, transcript boundaries or story edits. The production flag remains opt-in. The next acceptance test is an off/on A/B render from the user's same real saved plan on Windows.
