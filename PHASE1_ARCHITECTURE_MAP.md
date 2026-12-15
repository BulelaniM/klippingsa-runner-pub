# KlippingSA Editorial Pro — Phase 1 architecture map

**Baseline:** v7.2 source plus the v7.3 long-form zoom overlay. This is mapped from the supplied project copy; the user's live Windows tree was not available for direct verification.

| Stage | Existing files/functions | Role / integration boundary |
|---|---|---|
| Research and narrative planning | `bot.py:build_documentary_output`; research dossier, source ledger and edit decision list writers | Collects story/narration/research data. Existing records do not by themselves prove a visual is contextually correct. |
| Word/source timing | `cut_scorer.py:get_word_timestamps`; `bot.py:_natural_source_data` | Provides word timing and long-source regional alignment. Estimated timing remains labelled as estimated rather than ground truth. |
| Editorial planning | `edit_director.py`; `longform_pacing.py`; `transition_planner.py` | Builds contextual event/effect proposals and transition intent. AI output is data only, not executable instructions. |
| Deterministic compilation | `edit_compiler.py`, `fx_library.py`, `sfx_library.py`, `smooth_renderer.py`, Shorts effect modules | Translates permitted events into deterministic effect/filter/render jobs. |
| Render orchestration | `bot.py`'s existing FFmpeg paths and `render_outputs_concurrently` | Runs/cache-resumes output jobs with bounded concurrency. This Phase 1 patch does not replace these paths. |
| QA/telemetry | `bot.py:qa_report`, `bot.py:qa_blocks_upload`, `qa_batch.py`, `edit_telemetry.py` | Records technical checks and gates uploads. Plan V2-specific claim, rights, framing, motion and outro gates remain incomplete. |
| Upload/privacy | Existing `bot.py` upload path and private visibility enforcement | Source code forces Private visibility, but no live YouTube request was made in this build. |

## Added opt-in boundary

- `style_fingerprint.py`: measures media, sampled visual changes/lighting, approximate monochrome/flash rates, audio loudness/activity, and optional style distance/contact sheet.
- `edl_schema.json` / `edl_contract.py`: versioned EDL v1.0.0 structural and timeline checks.
- `edl_normalize.py`: word-boundary snapping (only within 40 ms), duration/budget/spacing guards, and unknown-effect removal.
- `edl_author.py`: deterministic `rule_based_edl()` proposal generation from supplied timing and metadata.
- `python bot.py style-check` and `python bot.py edl-check`: explicit commands to run the tools.
- `styles/*.json` and `recipes/*.json`: distinct draft profiles and recipes. Two reference fingerprint JSON files store measured observations; profiles are not accepted until real renders are reviewed.

No new module is called by the normal production `run` command. `PIPELINE_VERSION` remains `7.3`; this tooling-only patch deliberately does not change cache invalidation.

## Important methodological boundary

The scene-change detector uses sampled image differences and can mistake camera motion, lighting, or an insert change for a cut. Face boxes locate faces but do not identify named people; the caption overlap measure is only a proxy band. `style_distance` compares measurable metrics with provisional target/tolerance/weight values and cannot certify editorial quality.
