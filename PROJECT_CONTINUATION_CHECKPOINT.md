# Project checkpoint — Editorial Pro v7.3 long-form zoom correction

## Current state
- Base reference: consolidated Editorial Pro v7.2 release.
- Pipeline version changed to 7.3 in `bot.py` and `bot_editorial_pro.py`.
- Long-form per-clip `smooth_punch_ins` are disabled via `should_smooth_punch_in()`; Shorts behavior is preserved.
- Fixed-time push/punch cadence no longer runs from the legacy `longform_pattern_interrupts_enabled` flag. It is off unless `longform_random_pattern_interrupts_enabled` is explicitly set true.
- Long-form punch-in/push effects from Edit Director require a semantic reason, a nearby named `person` entity, and successful face detection at the cue timestamp in the assembled output. Coordinates are passed to the compiler to crop around that face.
- Zoom uses a short native FFmpeg alpha fade in/out rather than a hard overlay toggle or full-frame per-pixel cosine blend.
- Center-only long-form `freeze_zoom` and `shake` suggestions are dropped. Chapters/cards/SFX/transitions remain available.
- Custom `style_profile.py` is not included or changed by this patch.

## Changed files
- `bot.py`
- `bot_editorial_pro.py`
- `longform_pacing.py`
- `edit_compiler.py`
- `test_longform_pacing.py`
- `test_longform_punch_in.py` (new)
- `test_animated_end_card.py` (pipeline version assertion)
- `test_bot_editorial_pro.py` (pipeline version assertion)

## Next action
Install the small patch into the user's Windows folder, run the grouped tests from the README, then rerender `20261012_1800_story` from its saved plan with uploads disabled. Verify on real footage that random zooms are gone, and that any remaining zoom is timed to a named-person emphasis cue and eases toward the visible face. Do not claim face identity matching; the detector only provides a face location.
