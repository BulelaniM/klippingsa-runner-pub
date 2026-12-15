# Phase 1 build changelog

## Added

- `style_fingerprint.py` with FFprobe/FFmpeg/OpenCV metrics, audio checks, measured target-distance reporting and contact-sheet output.
- EDL v1.0.0 schema, strict contract checks, deterministic word-boundary normalizer and local rule-based author.
- CLI commands `python bot.py style-check ...` and `python bot.py edl-check ...`.
- Draft `EDITING_STYLE_GUIDE.md`, five distinct format profiles, two measurement records, and two recipe JSONs.
- Tests for EDL contracts, fingerprints/profile consistency and CLI behaviour.
- Phase 1 architecture map, measured build report, QA reports, installation and rollback notes.

## Preserved

- v7.3 zoom safety policy and `PIPELINE_VERSION = "7.3"`.
- Default `python bot.py run` render path, parallel rendering/caching behaviour and source Private-only upload controls.
- No new network providers, package installs, external publishing or credential/config handling.

## Not completed

- EDL is not wired into production renders.
- Caption/SFX/FX additions are not newly integrated into the production renderer in this phase.
- No Groq/OpenRouter adapters or Thumbnail Studio rewrite.
- No full long-form visual fingerprint in this environment.
- Phase 1 is not closed: Louaista documentary reference and source-level/manual review plus corrected renders are still needed.
