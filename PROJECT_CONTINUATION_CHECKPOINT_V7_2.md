# Project Continuation Checkpoint — Editorial Pro v7.2 Phase 3

## User/project constraints
- Project path on user PC: `C:\Users\Bulel\sa_viral_bot`.
- Windows 11, Python 3.11 system-wide, no virtual environment, FFmpeg 9.x, CPU only.
- Preserve user's repaired `style_profile.py`; it uses Windows-safe escaping for FFmpeg drawtext paths and supports animated end-card fallback.
- Preserve research, scriptwriting/narration, EDL order, five editorial tiers, parallel rendering, caching/resume and Private-only uploads.
- Never include `config.json`, `.env`, API keys, notification tokens, user state or local video/media/cache artifacts in patches.
- User prefers progress/checkpoints so timeout recovery does not restart work.

## Current state
- Phase 1: edit director/graphic cards, entity pull-ups, sourced/cached public-video still fallback and `python bot.py people-missing`.
- Phase 2: 13 Shorts visual effects, ten synthesized SFX sounds, spaced/ducked mixing and loop-friendly short ending logic.
- Phase 3: long-form chapter cards, timeline/quote/lower-third graphics, deterministic 15–25s pattern interrupts, word-aligned long-form SFX, optional 0.28s J-cuts, 0.20s chapter breathing pause, -16 LUFS long-form master target, plus expanded QA metrics.
- `PIPELINE_VERSION = "7.2"`; bot entry files are intended to be byte-identical.
- `qa_sfx_loudness_enabled` is `false` by default because EBU R128 scanning plus an SFX reference render can increase render time. Turn it on only for diagnostics.
- Do not add new keys by replacing config; `load_config` merges project defaults. See install doc for optional JSON snippet.

## Phase 3 verification completed in dev workspace
- Compile all Python files: passed.
- `python bot.py edit-preview`: passed, including phase 1/2 previews and long-form preview with audio/video streams.
- 118 focused tests passed in individually run suites (see `TEST_RESULTS_PHASE3.md`).
- Nine targeted bot private-upload/QA policy tests passed.
- Full legacy `test_bot_editorial_pro` suite was not confirmed to completion; combined FFmpeg-heavy suites can time out when run together, so suites were isolated.
- Live Gemini/Azure TTS/YouTube and user's Windows PC / actual source footage not tested. Production render-time multiplier is unknown.

## Most recent bug fixes
- Added missing `math` import to `bot.py` QA helper.
- Loudness-vs-SFX metering is now opt-in; QA still reports it when measured and present in manifest.
- `test_animated_end_card.py` now asserts pipeline version 7.2.

## Latest checkpoint after user's Windows test output
- Windows preview showed all card overlays skipped because face detection was unavailable, while six transform effects and seven SFX cues passed.
- Fixed synthetic previews only: geometry-based placement is now allowed for generated faceless preview sources and clearly labelled `synthetic_preview_geometry_only` / `face_overlap_verified: false`.
- Production placement remains unchanged and conservative; it still skips face-sensitive graphics without a usable detector.
- Added `python bot.py face-detector-check`, richer diagnostic reasons from `sample_face_boxes`, and long-form preview JSON fields for placement mode.
- Targeted regression after the fix: 118 tests passed in separate groups, including a new explicit no-detector fallback test. Full legacy suite remains unconfirmed.

## Next actions
1. Package Phases 1–3 into the consolidated v7.2 release bundle, excluding config, secrets, state, logs, and generated preview outputs.
2. Back up project; extract to temp; copy source/test files only. Preserve config, `.env`, state, local media, user assets and repaired `style_profile.py` customization.
3. Run `python bot.py face-detector-check` on Windows. Keep face-sensitive overlay skipping if unavailable; resolve the OpenCV/cascade issue before judging real-video pull-ups/cards.
4. Run compile and test commands listed in the consolidated install guide.
5. Review synthetic previews and one real long-form saved-plan rerender with uploads disabled.

## Archive policy
Only source `.py`, tests, `style.json`, documentation and SHA-256 manifest are intended for release. Never package live config/keys, `.env`, state, logs, generated outputs or caches.


## Consolidated release checkpoint
- Phases 1–3 source, tests, style.json, and docs are in `klippingsa_editorial_pro_v7_2_complete_release.zip`.
- Latest Windows-reported issue (OpenCV face detector unavailable) was addressed in synthetic previews without weakening real-media placement policy.
- Diagnostic: `python bot.py face-detector-check`. Production card overlays remain skipped if no detector is available; install/repair optional OpenCV only after reviewing that command's exact reason.
- 118 tests passed in grouped development runs; full legacy bot suite and live Windows/source tests remain incomplete.
