# KlippingSA Editorial Pro v7.3 — Phase 1 build report

**Date:** 14 October 2026  
**Build:** Phase 1 isolated Editing Director tools  
**Baseline:** v7.2 project plus v7.3 long-form zoom overlay  
**Status:** Code and targeted regression checks pass; Phase 1/production acceptance remains open.

## What was built

- `style_fingerprint.py`: reproducible FFprobe/FFmpeg/OpenCV-based visual and audio measurements, profile scoring, and contact-sheet output.
- `edl_schema.json` + `edl_contract.py`: strict EDL schema version `1.0.0` and deterministic structural/timeline validation.
- `edl_normalize.py`: snaps to known word boundaries only within 40 ms, enforces event/effect/overlay budgets and spacing rules, clamps durations and drops unknown effect types.
- `edl_author.py`: deterministic rule-based EDL proposal. It does not invent cut timecodes when reliable source timing is absent.
- Five distinct draft profiles, two measured reference-fingerprint records, two recipe drafts and a new draft Editing Style Guide.
- Opt-in `python bot.py style-check` and `python bot.py edl-check` commands.

The EDL and profiles remain **outside the default `python bot.py run` render path**. The patch does not add live AI providers, upload behaviour, new dependencies or publishing paths. `PIPELINE_VERSION` remains `7.3`; this tooling-only patch does not alter render-cache semantics.

## Verification

| Check | Result |
|---|---|
| Python compilation | Passed under Python 3.13.5 for `bot.py`, the new/updated modules and tests |
| Focused test group | **40 passed, 3 subtests passed** |
| `python bot.py --help` | Passed; new commands listed and v7.3 retained |
| `python bot.py edl-check edl_example_short.json` | Passed; valid EDL |
| `edl-check --normalize --out ...` | Passed; writes normalized copy to a separate file |
| Reference Short `style-check` | Passed; same-source target comparison returned style-distance 0.0 |
| Current teaser `style-check` | Passed; report and contact sheet produced |
| Current long-form FFprobe metadata | Passed |
| Current long-form audio-only FFmpeg loudness/activity measurement | Passed |
| Full historical test suite | **Not confirmed**; prior environment run timed out. Only the focused group above is claimed |

An initial CLI regression test found and fixed a literal escaped-newline bug in normalized JSON output; the regression and complete focused suite passed after the fix. The environment emitted an unrelated spreadsheet-runtime warmup warning to stderr while starting Python processes; it did not change the passing test exit code.

## Measured media results

### Portrait reference

- File: `The-ENDING-is-SnapYT.App.mp4`
- SHA-256: `9ea68aa99295e637a0fee239e1cd831965b351501bb4e3e89bac0e0e09b77652`
- 56.0 s, 360×480, 30 fps, H.264/AAC.
- Bundled scanner at 2 Hz scene/face sample and 8 Hz luminance sample: **85.714 visual changes/min**, approximate shot interval **0.691 s**.
- Reference audio measured **-8.72 LUFS**, true peak **1.22 dBTP**. These are observations only; the reference's loudness/peak are not output targets.

**Method discrepancy noted:** an earlier sparse/contact-sheet estimate in the project notes was 28.93 changes/minute and 2.0 seconds. The bundled scanner's rerun estimates 85.714/minute and 0.691 seconds. These should not be silently combined; the scanner is sensitive to motion/lighting and its counts need human validation before becoming mandatory edit goals. The profile therefore remains `draft`.

### Landscape conversation reference

- File: `NAQUEEDA-CLAPS-BACK-SnapYT.App.mp4`
- SHA-256: `821547a7a07cbf674137a5568a15e1f1b0021d2fe1aa1f175a2181802d032ac8`
- 668.033 s, 640×360, 30 fps, H.264/AAC.
- Bundled scanner: **9.97 visual changes/min**, approximate shot interval **5.965 s**; sampled monochrome beat rate **0.449/min**.
- Reference audio measured **-14.01 LUFS**, true peak **2.45 dBTP**. As above, do not copy loudness/peak.

### Current teaser

- File: `20261013_1145_teaser.mp4`
- SHA-256: `fde59daaf80a0b4b374ab9160bea45a8bbb9b7ce32c54e4964956107e5d4bf9a`
- 46.6 s, 1080×1920, 30 fps, H.264/AAC.
- Bundled scanner: **30.901 visual changes/min**, approximate shot interval **1.864 s**.
- Audio measured **-13.06 LUFS**, true peak **-0.95 dBTP**. LUFS sits in the configured Shorts window (-12.5 ±1.5); displayed true peak is about 0.05 dB above the -1 dBTP ceiling, so apply/verify a limiter rather than round it away.
- Profile style-distance: **0.8897**. This is high against the measured fast-montage reference, largely because scene-change cadence differs. It is **not** a pass/fail quality score, and the source scan itself is heuristic.
- Separate sampled render review still flags the oversized/cropped legal-text insert at about 34.5–38.0 s and the unfinished final caption (“Personally, I think a…”).

### Current long-form

- File: `20261012_1800_story.rendering.mp4`
- SHA-256: `d27e03a86d3ad2fcce0d38a49e993f7f587a194a5c61ce67f2d98ce187fb53a7`
- FFprobe: **456.2 s**, 1920×1080, 30 fps, H.264/AAC.
- Full 8 Hz visual fingerprint did not finish within the available execution window; its values are **not reported**.
- Audio-only FFmpeg checks completed: integrated loudness **-9.13 LUFS**, loudness range **19.9 LU**, true peak **1.72 dBTP**, and approximately **9.4038%** of analysis windows below roughly -50 dBFS RMS. That percentage includes ordinary pauses/quiet moments and is not a direct count of bad gaps.
- The -9.13 LUFS level is materially above the -14 ±1 long-form target; +1.72 dBTP exceeds the -1 dBTP ceiling. The previously inspected tail has ~4.08 s of silence and a ~4 s end card, failing the 6–8+ s animated-outro requirement.

## Required next actions before production use

1. Re-render long-form with loudness normalization/limiting enabled; retain a natural speech/music tail under a 6–8+ second animated outro.
2. Repair the teaser's cropped legal text, opening crop and mid-thought ending; ensure true peak at or below -1 dBTP.
3. Compare both repaired exports against saved source footage/transcript/edit plan for caption sync, relevance of cutaways, and any source-burned subtitle collisions.
4. Obtain/inspect an accessible representative Louaista documentary reference.
5. After Phase 1 inputs are complete, decide whether profiles and golden cases are accepted. EDL/StoryGraph contracts must remain feature-off until they have their own integration gate.

## Honest limits

The available runtime was Python 3.13.5; Python 3.11 and Windows 11 were not available for direct test. The added source uses Python 3.10+ language features and was compiled in this runtime, but Python 3.11 compatibility remains unverified by execution.

No live Gemini, Groq, OpenRouter, Azure, Kokoro, YouTube API or Windows-installed configuration was tested. No source video, uploaded file, `config.json`, `.env`, state/cache or asset folder is included in the overlay ZIP. No external upload was made. The build is an isolated first increment, not a completed production director.
