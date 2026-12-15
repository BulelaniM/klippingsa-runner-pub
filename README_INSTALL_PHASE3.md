# Install KlippingSA Editorial Pro v7.2 — Phase 3

## Before copying files

1. Stop the bot.
2. Back up your working project and at least `bot.py`, `bot_editorial_pro.py`, `style_profile.py`, `config.json`, and `.env` outside the project directory.
3. Extract this ZIP to a temporary folder first and compare the contents.
4. Copy the included source/test files into `C:\Users\Bulel\sa_viral_bot`. Keep your own `config.json`, `.env`, `state.json`, local assets, `style_profile.py` customizations, and credential files unless you have deliberately reviewed a replacement. This archive intentionally does not include live configuration or secrets.

`bot.py` and `bot_editorial_pro.py` are intended to remain byte-identical. The delivered pair has been checked for this.

## What Phase 3 adds

Long-form chapter cards, timeline/quote cards based on supplied metadata, deterministic pattern interrupts, word-time SFX, optional J-cuts, chapter breathing pauses, -16 LUFS long-form target, and editing QA metrics. The change does not change research, scriptwriting, narration generation, or edit-decision-list order.

Most new features have code defaults and do not require adding keys manually. If you need explicit settings, merge these into the existing top-level JSON object (do not replace the whole file):

```json
{
  "longform_pacing_enabled": true,
  "longform_director_effects_enabled": true,
  "longform_chapter_cards_enabled": true,
  "longform_chapter_breaths_enabled": true,
  "longform_pattern_interrupts_enabled": true,
  "longform_pattern_interval_seconds": 20.0,
  "longform_j_cut_enabled": true,
  "longform_j_cut_seconds": 0.28,
  "longform_chapter_pause_seconds": 0.20,
  "longform_master_loudness_lufs": -16.0,
  "longform_sfx_enabled": true,
  "longform_sfx_max_per_video": 18,
  "longform_sfx_min_gap_seconds": 8.0,
  "qa_sfx_loudness_enabled": false
}
```

If your existing config includes explicit `edit_level: off` or `longform_pacing_enabled: false`, those settings intentionally turn new long-form editing off. The diagnostic `qa_sfx_loudness_enabled` is off by default to avoid a second full-length audio scan during every render. Set it to `true` only when you want the SFX-vs-speech LUFS diagnostic; its value may be unavailable if FFmpeg cannot measure a track.

## Syntax and regression checks

Run PowerShell from the project directory:

```powershell
Set-Location "C:\Users\Bulel\sa_viral_bot"
python -c "import pathlib, py_compile; [py_compile.compile(str(p), doraise=True) for p in pathlib.Path('.').glob('*.py')]"
python -m unittest -v test_longform_pacing
python -m unittest -v test_transition_quality test_smooth_edit_v9
python -m unittest -v test_final_quality_gate
python -m unittest -v test_shorts_effects
python -m unittest -v test_edit_director
python -m unittest -v test_cut_audio_regression test_model_fallback_503 test_background_music_mix test_short_smart_reframe test_rerender_output
python -m unittest -v test_animated_end_card test_cut_scorer test_natural_editing_v9
python -m unittest -v test_media_pipeline test_long_source_alignment
```

The above suites were run separately in the development test environment and passed. The full legacy `test_bot_editorial_pro` suite was not confirmed to completion; a full combined FFmpeg-heavy command can exceed the runner's time limit. To test core privacy/QA policy locally, see the targeted test list in `TEST_RESULTS_PHASE3.md`.

## Preview (synthetic media only)

```powershell
python bot.py edit-preview
```

The command renders synthetic phase previews and contact sheets under `out\edit_preview`. It makes no live Gemini request, does not research a topic, and does not upload. Review `longform_pacing_preview.mp4` and `longform_pacing_contact_sheet.png` for chapter/timeline/quote/lower-third and pattern-interrupt examples.

## Safe first real test

Use a saved edit plan to rerender an existing long-form video; do not start a new unattended production cycle just to test the new renderer. Keep uploads disabled and music/SFX diagnostic settings conservative for the first run. Verify the resulting audio, captions, chapter points and QA report manually before resuming normal production.

## What has not been tested live

No live Gemini, Azure TTS, online YouTube query, YouTube upload, user's Windows machine, or real production-length source render was exercised here. The 1.6x render-time target is not established. Synthetic FFmpeg renders and targeted policy tests passed; that is not a substitute for your Windows/source-footage review.
