# KlippingSA Editorial Pro v7.2 — Consolidated Release

## What this is

This is the consolidated code release for Editorial Pro Phases 1–3. It brings together the Edit Director, entity pull-up graphics, Shorts visual effects and synthesized SFX, long-form pacing/chapter graphics, audio/QA safeguards, the Gemini 503 fallback, smart Shorts reframing, end cards, optional ducked music, and prior rendering fixes. Research, scriptwriting/narration, the EDL sequence, the five editorial tiers, parallel rendering, caching/resume, and PRIVATE-only upload policy are retained.

## Important Windows/project rules

- Expected project folder: `C:\Users\Bulel\sa_viral_bot`
- Windows 11; Python 3.11; system-wide Python is supported; no virtual environment required.
- FFmpeg/ffprobe must be available on PATH or configured in the existing config.
- Keep `config.json`, `.env`, API keys, OAuth data, cookies, `state.json`, run state, logs, output video, cached assets, and your media library from the working project. They are deliberately not in this release ZIP.
- Back up your working `style_profile.py` and compare it with this merged compatible version before replacing it. The included version preserves Windows filter-path escaping and static fallback behavior while retaining the animated end-card feature.
- Do not enable uploads for the first real-media test. The code enforces PRIVATE visibility, but keep `upload` false during initial review.
- Background music remains off unless explicitly enabled and a licensed local music file is provided.

## Safe install

1. Stop the bot.
2. In PowerShell, back up your working folder or at least `bot.py`, `bot_editorial_pro.py`, `style_profile.py`, `config.json`, `.env`, and `state.json` somewhere outside the project.
3. Extract this ZIP to a separate temporary folder first.
4. Copy the Python source/test files and `style.json` from that folder into the project folder, reviewing any local customization before overwriting. Do not copy any sample config over your live `config.json`.
5. Keep your live secrets, state, assets, and caches intact. Existing render cache signatures are versioned by pipeline version `7.2`, so some metadata will be refreshed on the next run.

## Validate the optional face detector first

Run:

```powershell
python bot.py face-detector-check
```

If this reports `available: false`, the app will still render, but on real footage it deliberately skips image/card overlays that require face-safe placement. This is safer than guessing and covering a face. The diagnostic tells you whether OpenCV cannot import or its Haar cascade is missing.

If the reason is an import failure, inspect what is installed first:

```powershell
python -m pip show opencv-python opencv-python-headless opencv-contrib-python
```

If none is installed, use the CPU-only/headless wheel and verify again:

```powershell
python -m pip install opencv-python-headless
python bot.py face-detector-check
```

Only install one OpenCV package variant because they share the `cv2` namespace; see the [official PyPI installation notes](https://pypi.org/project/opencv-python-headless/). If a variant is already installed but the cascade fails, don't stack another variant on top—use the exact diagnostic to repair the existing installation.

Do not confuse the synthetic preview fallback with real-footage face detection: the previews use generated faceless patterns and may use `synthetic_preview_geometry_only`; those events explicitly have `face_overlap_verified: false`. The preview's `placement_mode` also tells you whether its geometry-only fallback was actually used.

Run the preview:

```powershell
python bot.py edit-preview
```

It creates the phase previews/contact sheets under `out\edit_preview`, and does not run live Gemini research or upload. Use its top-level `face_detector` report to check whether production face-safe graphics can run.

## Compile and run tests

PowerShell, from the project folder:

```powershell
python -c "import pathlib, py_compile; [py_compile.compile(str(p), doraise=True) for p in pathlib.Path('.').glob('*.py')]"
python -m unittest -v test_edit_director
python -m unittest -v test_shorts_effects
python -m unittest -v test_longform_pacing
python -m unittest -v test_transition_quality test_smooth_edit_v9 test_media_pipeline test_long_source_alignment
python -m unittest -v test_final_quality_gate test_short_smart_reframe test_model_fallback_503 test_cut_audio_regression test_rerender_output
python -m unittest -v test_background_music_mix test_animated_end_card test_cut_scorer test_natural_editing_v9
```

Targeted legacy bot policy/render tests:

```powershell
python -m unittest -v test_bot_editorial_pro.EditorialProTests.test_upload_policy_is_private_only test_bot_editorial_pro.EditorialProTests.test_public_config_is_overridden_to_private test_bot_editorial_pro.EditorialProTests.test_critical_media_failure_blocks_upload test_bot_editorial_pro.EditorialProTests.test_missing_or_invalid_qa_blocks_upload test_bot_editorial_pro.EditorialProTests.test_fast_qa_without_prior_decode_proof_blocks_upload test_bot_editorial_pro.EditorialProTests.test_run_version_invalidation_only_removes_versioned_caches test_bot_editorial_pro.EditorialProTests.test_overlay_and_eased_zoom_render_on_a_fresh_project_root test_bot_editorial_pro.EditorialProTests.test_tiktok_captions_render_in_real_ffmpeg_clip
```

Run the groups separately. Combining every FFmpeg-heavy test into a single command has previously hit timeout limits; that alone is not a test failure. Do not state the entire legacy suite passed unless its full command exits successfully.

## Feature notes

- `edit_level`: `off`, `light`, `standard`, `pro`; defaults are format-aware (long-form standard, Shorts pro).
- Synthetic Shorts effects: 13 visuals plus up to 10 synthesized/cached SFX types; spacing, flash and SFX budgets apply. Effect/SFX failures fall back safely.
- Entity stills: curated assets, exact Wikimedia matches, or public-video stills when identity/public-status checks pass. YouTube source still reuse licenses may remain unverified; attribution is not permission. Private-person images are not searched for; nameplate fallback only.
- `people-missing` lists missing entities for the curated `assets\people` library.
- Long-form includes explicit chapter/title/timeline/quote/lower-third cards, pattern interrupts, optional J-cuts and short chapter breathing pauses.
- SFX-vs-speech loudness analysis is opt-in (`qa_sfx_loudness_enabled: false` by default) to avoid an extra full audio scan during every render.
- `style.json` carries brand tokens. No assets are invented as actual story images in synthetic previews.

## Verified here vs. not verified

After the last preview fallback fix, 118 grouped tests passed in the development workspace. Python compilation passed, all preview components produced valid media with audio/video streams, and the focused no-face-detector regression confirmed production skipping plus synthetic-preview-only geometric placement. The full legacy bot test suite was not confirmed to completion. This package has not been live-tested on the user's Windows PC, with live Gemini, Azure TTS, online YouTube extraction, YouTube upload, or a production-length real-footage render. The requested <=1.6x render-time target is not yet proven.

## Continuation

See `docs/PROJECT_CONTINUATION_CHECKPOINT_PHASE3.md` and `docs/TEST_RESULTS_PHASE3.md`. Phase 3 is complete in development; the next validation milestone is a real saved-plan render with uploads disabled, after `face-detector-check` confirms the production detector is available.
