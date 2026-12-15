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

## Next actions
1. Download/install `klippingsa_editorial_pro_v7_2_phase3_patch.zip` after reading `README_INSTALL_PHASE3.md`.
2. Back up project; extract to temp; copy source/test files only. Preserve config, `.env`, state, local media, user assets and repaired `style_profile.py` customization.
3. Run compile and tests listed in install guide on Windows.
4. Review synthetic `longform_pacing_preview.mp4`, then one real long-form saved-plan rerender with uploads disabled.
5. Adjust chapter interrupt cadence/graphics only based on real footage feedback.

## Archive policy
Only source `.py`, tests, `style.json`, documentation and SHA-256 manifest are intended for release. Never package live config/keys, `.env`, state, logs, generated outputs or caches.
