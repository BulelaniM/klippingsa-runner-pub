# KlippingSA Editorial Pro v7.1 — Phase 2 Shorts FX and SFX

This is the runnable Phase 2 patch for the Windows 11 / Python 3.11 project. It includes full copies of the runtime modules and tests needed for the consolidated Phase 1 + Phase 2 editing layer. It does **not** include `config.json`, `.env`, credentials, `state.json`, logs, caches, user media, or generated output.

## What Phase 2 adds

- 13 deterministic visual effect types for Shorts: punch-in, push, whip, freeze zoom, shake, flash, speed ramp, highlight box, kinetic text, stat pop, date stamp, quote card and emoji pop.
- A first-1.5-second hook treatment using exact transcript words when available and a quiet synthesized hit. If transcript mapping is missing, the fallback uses non-factual motion and a hit without inventing text.
- Optional low-intensity visual changes about every 2.6 seconds; accepted events remain at least 1.5 seconds apart, same-type consecutive events are discarded, and white flashes are limited to one every 5 seconds.
- A loop-friendly final hook echo based only on the exact opening transcript words, only when word timing is available and effect spacing/variety rules allow it. Disable with `"short_loop_friendly_ending": false`.
- Ten locally synthesized SFX types generated/cached by FFmpeg. No sound download or extra package is required. Optional CC0/licensed files can be put in `assets\\sfx\\` using a matching base name, e.g. `hit.wav` or `whoosh.wav`.
- SFX starts are aligned to word timing, at least 2.5 seconds apart, limited per output, sidechain-ducked under the original speech, and limited to avoid clipping. A requested reveal has an SFX-free 0.3-second lead-in; narration is not muted to manufacture silence.
- The layer reuses the cached Phase 1 directive and runs only for Shorts. It does not change story research, scripts, narration, EDL order, long-form visuals, or word-highlight captions.
- Safe fallback: if a visual effect/SFX fails, it is dropped; if the final SFX mix fails, the original program audio remains. `edit_level=off` disables automatic Shorts effects/SFX even if the individual flags are true.

## Install on Windows

1. Stop the bot. Open PowerShell at `C:\Users\Bulel\sa_viral_bot`.
2. Back up these existing files first:

   ```powershell
   $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
   Copy-Item .\bot.py ".\bot.py.pre-phase2-$stamp"
   Copy-Item .\bot_editorial_pro.py ".\bot_editorial_pro.py.pre-phase2-$stamp"
   Copy-Item .\edit_compiler.py ".\edit_compiler.py.pre-phase2-$stamp"
   Copy-Item .\fx_library.py ".\fx_library.py.pre-phase2-$stamp"
   Copy-Item .\sfx_library.py ".\sfx_library.py.pre-phase2-$stamp"
   Copy-Item .\style_profile.py ".\style_profile.py.pre-phase2-$stamp"
   Copy-Item .\test_bot_editorial_pro.py ".\test_bot_editorial_pro.py.pre-phase2-$stamp"
   ```

3. Extract the ZIP into a **temporary folder first**, review the contents, then copy the files into the project folder, allowing patch files to overwrite corresponding versions.
4. Do not overwrite `config.json`, `.env`, credentials, state files, logs, caches, or local assets. `style.json` is included as the current default brand-token file; if you customized it, keep yours and merge any missing tokens.
5. The bundle preserves the Windows-safe `style_profile.py` fixes. Compare it to your local file if you made additional custom changes since the last passing test.

## Configuration

The patch does not ship or replace `config.json`. Defaults are in `bot.py`:

- Shorts Edit Director defaults to `pro`; long-form defaults to `standard`.
- `edit_effects_enabled`: defaults `true`; set `false` to disable Shorts visual FX.
- `edit_sfx_enabled`: defaults `true`; set `false` to disable Shorts SFX.
- `short_auto_visual_changes`: defaults `true`; disable to stop automatic push/punch fillers.
- `short_visual_change_interval_seconds`: default `2.6`, clamped to a practical 2–3 second range for automatic events.
- `short_loop_friendly_ending`: defaults `true`; set `false` to disable transcript-hook echo at the end.
- `short_sfx_max_per_video`: defaults `30`; SFX are still limited by the 2.5-second spacing guard.
- `edit_sfx_dir`: defaults `assets/sfx` for locally supplied sound files.
- `edit_level=off` or `edit_level_short=off` suppresses the full Shorts effects/SFX layer.

The existing optional music-bed switch/track remains separate. Background music is not enabled by this patch, and Shorts music behavior remains unchanged.

## Checks to run

```powershell
python -m py_compile bot.py bot_editorial_pro.py edit_director.py entity_assets.py fx_library.py edit_compiler.py sfx_library.py shorts_effects.py style_profile.py test_edit_director.py test_shorts_effects.py test_bot_editorial_pro.py
python -m unittest -v test_shorts_effects
python -m unittest -v test_edit_director test_cut_scorer test_natural_editing_v9 test_smooth_edit_v9 test_media_pipeline test_long_source_alignment test_transition_quality test_model_fallback_503 test_cut_audio_regression test_rerender_output test_background_music_mix test_short_smart_reframe test_final_quality_gate test_animated_end_card
```

For a broad legacy regression attempt, run `python -m unittest -v test_bot_editorial_pro`. That test module includes several real FFmpeg render tests and may take substantially longer; the development attempt in this release environment timed out during `test_render_and_cache_reuse_with_local_fixture` after many earlier methods had passed. Do not treat a timeout as a pass.

## Local preview (no Gemini/network/upload required)

```powershell
python bot.py edit-preview
```

This produces `out\\edit_preview\\edit_preview_20s.mp4`, `edit_preview_contact_sheet.png`, `shorts_fx_preview_20s.mp4`, and `shorts_fx_contact_sheet.png`. The synthetic title/number/date/quote examples are placeholders, not story facts.

Keep uploads disabled for your first real Short. Re-render an existing saved plan with `rerender_output.py` only if that story's metadata plan exists, then review the hook, captions, effect changes, speech clarity and final loop motif before normal production.

## Testing scope

Passed in the development environment: all 13 Phase 2-focused tests, the 98-test combined focused regression group, actual FFmpeg renders for all 13 visual effects, valid cached WAV generation for all 10 SFX types, the user-facing `edit-preview` command, and a synthetic `bot.py` render that ran visual overlays plus SFX mix and passed audio/video/duration QA. The separate full legacy `test_bot_editorial_pro` run timed out at the cache-reuse test; it is **not** claimed as fully passing. Live Gemini, live YouTube/Wikimedia, Azure TTS, upload, and your own Windows footage were not tested.
