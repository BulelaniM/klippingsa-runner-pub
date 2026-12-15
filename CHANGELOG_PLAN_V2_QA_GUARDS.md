# Changelog — Plan V2 QA guards

## v7.4.0

### Added
- Feature-flagged Plan V2 LUFS and true-peak mastering/QA target contract.
- Post-encode EBU R128 measurement and bounded lower-TP retry for audio mastering.
- A stricter teaser sentence-end check that rejects a trailing ellipsis as sentence completion.
- Optional caption/background text collision blocking for Shorts.
- Optional long-form outro gates for 8+ seconds, animation evidence, final-thought completion, audio carry, and trailing silence.
- Synthetic QA tests for Plan V2 audio range blocking, EDL/QA guard defaults, final-thought punctuation, and outro policy.

### Preserved
- Plan V2 audio/outro/collision flags default to `false`; legacy behavior remains unless explicitly enabled.
- Existing `bot.py run` entry point, private-only upload enforcement, and v7.3 zoom policy remain in place.
- Rendering does not download music; audio-carry evidence requires a successfully mixed local track.

### Known limits
- The supplied oversized legal-text visual is detected only heuristically; this patch gates risky Shorts and does not auto-reframe or replace the insert.
- Full historical test suite is not yet verified end-to-end; a broad real-FFmpeg test group timed out in this environment.


## v7.4.1 — 14 October 2026

- Shorts with the Plan V2 text-collision gate enabled now force full interval visual sampling rather than inheriting sparse keyframe-only scans.
- Any non-empty `collision_timestamps` list is a blocking signal for the enabled Shorts gate, even when the percentage is below 15%.
- Added regression coverage for a single collision timestamp at 11.1% sample prevalence; it must block and must call the analyzer with `scan_mode="full"`.
- This is a QA sensitivity correction only. It does not automatically replace background text or repair the teaser ending; those still require an edited plan and fresh render.
