# Changelog — v7.4.2 teaser tail fix

## Changed
- Added a default 0.35-second `teaser_sentence_tail_seconds` policy.
- Applied the cap to fresh teaser plans and previously saved teaser plans during rerender.
- Corrected `natural_clip_end()` to honor small tail overrides on the detected-silence path.
- Corrected teaser `transcript_excerpt` to represent the selected sentence interval.
- Preserved the v7.4.1 full-scan caption/background collision gate.
- Bumped `PIPELINE_VERSION` to `7.4.2`.

## Preserved
- Default `bot.py run` upload flow and Private-only safety checks (the QA helper settings keep upload disabled during development).
- Longer post-roll policy for normal clips and hot clips.
- v7.3 long-form zoom policy and v7.4 Plan V2 audio/outro QA contracts.
- No arbitrary source-time cuts, new dependencies or network publishing path.

## Known gap
The oversized legal-text insert requires a source-aware edit-plan decision. This patch catches the collision and prevents a saved teaser plan's post-roll from leaking into the next unfinished thought, but does not guess which source image to replace.
