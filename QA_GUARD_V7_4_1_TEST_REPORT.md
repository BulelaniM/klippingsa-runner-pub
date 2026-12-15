# KlippingSA Editorial Pro v7.4.1 — targeted QA regression report

**Date:** 14 October 2026  
**Based on:** the user's Windows QA logs plus a full-sampling cross-check on the uploaded teaser MP4.  
**Scope:** collision-gate detection improvement only; no automatic replacement of visual material.

## Windows QA results provided

### Existing teaser (`20261013_1145_teaser.mp4`)
- Duration 46.6 s, 1080×1920, 30 fps, H.264/AAC: expected portrait technical format.
- Integrated loudness -12.9 LUFS: within Plan V2 Shorts range (-14 to -11 LUFS).
- True peak -0.90 dBFS: fails the -1.0 dBFS ceiling by 0.10 dB.
- The earlier `keyframes` scan sampled only nine frames for subtitle-like text. It reported one multiple-text timestamp near 40.53 s, or 11.1% of sampled frames. Because the prior gate required >=15%, it did not block this visual issue. The contact sheet separately shows an oversized, cropped legal-text insert around 36.6–37.6 s and a branding ident around 38–40 s; the final captions end at “Personally, I think a”.

### Existing long-form (`20261012_1800_story.rendering.mp4`)
- Duration 456.2 s, 1920×1080, 30 fps: expected landscape technical format.
- Integrated loudness -9.10 LUFS: outside the Plan V2 long-form range (-15 to -13 LUFS).
- True peak +1.70 dBFS: fails the -1.0 dBFS ceiling.
- Near-silence from 452.076 to 456.141 s, approximately 4.064 s.
- QA found no current render manifest/outro evidence, so the 8-second animated outro, complete final thought and audio carry have not been demonstrated for this render.
- It also reported possible repeated-shot pairs and lower-frame multiple-text bands. These are review flags, not proof that every flagged pair is an editorial defect; the heuristic can detect intentionally reused studio backgrounds or embedded captions.

## Cross-check run on uploaded teaser

The local v7.4.1 development copy was run against the uploaded teaser file with the collision gate enabled while the general scan mode was set to `keyframes`. The patched QA code correctly forced `scan_mode=full`.

Result: 62 sampled frames, 35.5% with multiple lower-frame text bands, and collision timestamps including 36.00, 36.75, 37.50, 40.50, 41.25, 42.00, 43.50, 44.25, 45.00 and 45.75 seconds. QA returned `critical_failure`, citing both the caption/background collision gate and the audio true-peak ceiling. This supports the finding that sparse keyframe-only scanning was missing short-duration text-heavy material.

**Important caveat:** full interval sampling improves detection but still uses heuristics. A collision flag blocks approval and prompts inspection; it does not itself establish which source graphic is wrong or automatically repair the edit.

## v7.4.1 change

- When `qa_block_caption_text_collisions=true` for a short, visual QA forces `scan_mode="full"` even if the general scan-mode setting is `keyframes`.
- Any non-empty `embedded_subtitles.collision_timestamps` list now blocks the short while this gate is enabled, even when the event percentage is under 15%.
- The collision message includes timestamps to aid contact-sheet review.
- The `PIPELINE_VERSION` value is bumped to `7.4.1` to invalidate stale render/cache manifests.
- No source footage, saved story plan, config secrets or production render is modified by this change.

## Test evidence

Command:

```text
python -m pytest -q test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used
```

Result: **49 passed, 3 subtests passed in 21.62 seconds**. Python compilation passed for the changed Python files. A local full-sampling run of the teaser produced a critical QA result as expected.

This is not a claim that the full historical suite or the user's Windows Python 3.11 suite has been independently rerun for v7.4.1. Live model services, uploads and a fresh production-length rerender were not tested here.

## Next required work

1. Install this overlay into a backed-up development copy of the v7.4.0 project, then repeat the short QA command. It should report a full scan and block the detected multi-text collisions.
2. Correct the teaser plan so the legal-text visual is replaced or treated as a readable evidence insert, and so the clip ends on a complete thought. A saved plan/meta file is needed to identify the responsible source segment precisely.
3. Before a long-form rerender, add a locally stored track with verified permission under `assets/music` and enable the provided background-music settings. Render through v7.4.1; mastering/outro checks will then measure the new output, not the old file.
4. Re-run QA on the fresh renders. Do not upload unless every critical failure is resolved.
