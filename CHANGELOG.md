# KlippingSA Editorial Pro v7.3 — Long-form zoom fix

## What changed
- Disabled the per-source-clip smooth punch-in on long-form. It reset at every cut and looked like arbitrary zoom-in/zoom-out motion when consecutive clips were scored as important. Shorts retain their existing per-clip zoom policy.
- Disabled fixed-timestamp long-form push/punch pattern interrupts by default. The previous `longform_pattern_interrupts_enabled` setting alone no longer triggers automatic zooms; the legacy schedule is available only through the new explicit opt-in `longform_random_pattern_interrupts_enabled` (default `false`).
- A long-form `punch_in` or `push` is now admitted only when the Edit Director marks a suitable semantic reason (`new_entity`, `emphasis`, `punchline`, `reveal`), a person entity is mentioned within the configured word window, and the assembled output has a detected face at that transcript cue.
- The crop is directed toward the detected face centre, with a default 1.18x punch-in (push is a little subtler) and a native FFmpeg alpha fade at entry/exit. No detector, no face, or no nearby person mention means no zoom.
- Long-form `freeze_zoom` and `shake` suggestions are dropped because they are center-only or disruptive rather than subject-directed. Chapter cards, lower thirds, quote/timeline graphics, transcript-timed SFX, transition handling, audio, and story order remain unchanged.
- Overlay QA includes `face_overlap_verified` for actual overlay placements; synthetic geometry-only preview placements remain explicitly unverified.
- Pipeline version bumped from 7.2 to 7.3 to invalidate stale render metadata.

## Important limitation
The detector locates the largest visible face at the selected output timestamp; it does not identify the person biometrically. The timing is tied to a named-person mention in the directive, and the zoom is skipped if no face is visible. If the selected footage shows the wrong subject at that moment, human review is still necessary.
