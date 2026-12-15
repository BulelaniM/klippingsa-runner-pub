# KlippingSA Editorial Pro v7.1 — Phase 2 changelog

## Shorts viral FX and synthesized SFX

- Added a deterministic Shorts-only effects layer after assembly and before final mastering. It reuses the cached Phase 1 Edit Director directive; no second Gemini call, research change, narration rewrite, clip reselection, or EDL reordering is performed.
- Implemented 13 effect types: `punch_in`, `push`, `whip`, `freeze_zoom`, `shake`, `flash`, `speed_ramp`, `highlight_box`, `kinetic_text`, `stat_pop`, `date_stamp`, `quote_card`, and `emoji_pop`.
- Uses transcript-derived wording for hook text, quote cards, kinetic text and statistics. Dates require a source date or a date visible in nearby transcript text; otherwise the date effect is dropped. It does not invent a number/date or generate factual text for an automatic fallback.
- Adds a compact hook text card with a quiet hit cue where word timing is available, a safe non-factual opening motion/hit fallback when it isn't, and alternating low-intensity visual changes at a configurable interval (default ~2.6 seconds).
- Adds a loop-friendly ending that echoes up to four exact opening transcript words near the final 0.7 seconds, only when transcript timing is available and the effect spacing/variety budget permits it. It is controlled by `short_loop_friendly_ending`.
- Enforces spacing of at least 1.5 seconds between accepted visual effects, prevents identical consecutive effect types, limits white flashes to at most one every five seconds, and respects the Shorts hook guard.
- Added all 10 locally synthesized SFX types using FFmpeg lavfi generators: `whoosh`, `riser`, `hit`, `boom`, `record_scratch`, `pop`, `ding`, `shutter`, `glitch`, `swell`. No sound downloads are required. Optional local files can be placed under `assets/sfx/`.
- SFX events require 2.5 seconds of spacing, are limited per video, mixed below the existing audio with `sidechaincompress`, and are filtered through limiters. Explicit reveals receive a 300 ms SFX-free lead-in; the narration is never muted or truncated to create this lead-in.
- If an effect, SFX generation, or audio mix fails, the broken effect is dropped and the original render/audio is retained. Video stream copy is used during the SFX-only mix.
- Added a 20-second `edit-preview` Shorts effects montage and contact sheet with all 13 visual types and a synthesized-SFX mix; labels/data are expressly marked synthetic placeholders.
- `edit_level=off` now takes precedence over feature switches and suppresses automatic opening fallback effects as well.
- Bumped `PIPELINE_VERSION` from `7.0` to `7.1` to invalidate old edit/render manifests for this render-path change.

## Preserved behavior

- Long-form rendering is not modified by the Phase 2 FX compiler; Phase 1 stills/lower thirds/cards remain available in both formats.
- Existing narration, caption generation/word highlights, clip choices/order, five editorial tiers, parallel scheduler, caching/resume, audio recovery, prior transition work, end card and optional background music are retained.
- Upload visibility remains forced to `private`; public publishing remains manual.
