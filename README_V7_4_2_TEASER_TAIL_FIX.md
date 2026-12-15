# KlippingSA Editorial Pro v7.4.2 — teaser sentence-tail repair

**Type:** small overlay for a v7.4.0/v7.4.1 Plan V2 QA-gates project. The included `bot.py` contains the v7.4.1 full-scan caption-collision gate as well as this v7.4.2 tail change.

## What this fixes

The user's QA showed a teaser that ended in the fragment “Personally, I think a…”. The planner selects a complete transcript sentence, but the source renderer then appended up to 1.9 seconds of post-roll. That tail can capture the speaker's next unfinished thought after the sentence selector has already stopped.

Changes:

- Adds `teaser_sentence_tail_seconds` (default `0.35`) separately from ordinary clip post-roll.
- Uses this tail in teaser duration budgeting and the final end-slate timing.
- Clamps **previously saved teaser plans** at render time, so their saved `max_tail_seconds: 1.9` cannot silently override the new safety cap.
- Corrects teaser clip `transcript_excerpt` metadata to use the selected interval (`a` to `b`) rather than the wider source moment (`m['s']` to `m['e']`). This makes render manifests/review metadata represent the sentence actually selected.
- Fixes `natural_clip_end()` so its historical 0.65-second minimum tail cannot exceed a short caller-specified cap.
- Carries forward v7.4.1: the Shorts caption/background collision gate forces full interval visual sampling and fails on any reported collision timestamp.
- Bumps `PIPELINE_VERSION` to `7.4.2` to invalidate stale render-cache metadata.

The change does **not** invent source footage, replace the oversized legal-text visual, or claim a render passes. The v7.4.1 collision gate is designed to block a teaser with a suspected collision pending a source-aware correction.

## Install safely on Windows

1. Close the bot and make a development copy of the entire project first. Keep the production folder unchanged.
2. Extract this ZIP into that development copy, overwriting only the included code/test/docs files. Do not replace `config.json`, `.env`, `state.json`, cache folders, or media.
3. Use Python 3.11 in that folder:

```powershell
python -m py_compile bot.py editorial_formats.py test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_bot_editorial_pro.py
python -m pytest -q test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used
python -m pytest -q test_rerender_output.py
```

If `pytest` is not installed in that Python environment: `python -m pip install pytest`.

## Rerender the saved teaser from its saved plan

Confirm the saved plans exist first:

```powershell
Test-Path "out\20261013_1145_meta.json"
Test-Path "out\20261013_1145_edit_decision_list.json"
```

If the metadata file exists, run in the development copy:

```powershell
python rerender_output.py 20261013_1145 teaser
python bot.py qa "out\20261013_1145_teaser.mp4" short
```

The rerender tool reuses the saved plan and never uploads. The updated collision gate may still return a critical failure because the legal-text insert itself has not been removed. That is expected: automated detection is not an automatic visual replacement.

For long form, add a music file you have permission to use under `assets\music`, enable the already-documented Plan V2 music/outro flags in the *development* config, then rerender:

```powershell
python rerender_output.py 20261012_1800 story
python bot.py qa "out\20261012_1800_story.mp4" long
```

A complete-final-thought and outro manifest are only validated on the new rerender. The old file is not repaired by running QA.

## Rollback

Restore the backed-up `bot.py`, `editorial_formats.py`, and test files. No existing source video is modified by this patch. `PIPELINE_VERSION` is intentionally `7.4.2`; don't manually downgrade it while retaining v7.4.2 code because cache manifests must match their producing version.

## Validation evidence and limits

- Focused command above: 52 passed and 3 subtests passed in the development container.
- A wider timing/audio regression set timed out at 83% without a final pytest summary; it is not counted as a pass.
- The full historical test suite, Windows Python 3.11, live services and fresh user-machine rerenders remain unverified.
- The actual video render has not been regenerated here because the user's saved source plans and local permitted music track are not present in this workspace.

## Test correction note (2026-10-14)

The rerender runtime already restores `upload` and `gemini_join_review_enabled` to the values present at function entry using `finally`. A test failed because it captured the expected `upload` value before deliberately changing it for the test, then compared against that older value. The corrected test now checks call-entry restoration, confirms upload and Gemini join review are off during the render call, and checks restoration on an exception. No production runtime change was required for this test fix. See `V7_4_2_TEST_REPORT.md`.
