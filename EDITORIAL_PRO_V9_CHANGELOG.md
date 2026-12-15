# Editorial Pro v9.2.2 change log

## v9.2.2 — adaptive transitions and chapter breaths

- Added optional `transition_planner.py` for deterministic transition choices based on existing EDL chapter labels and source timestamps; it never reorders clips or invents footage.
- Same-source clips with near-contiguous source timestamps use a short configurable 15 ms audio overlap instead of a default 50 ms overlap, reducing duplicated/phasey speech around continuous cuts.
- Adjacent long-form clips with two explicit, different chapter labels can use a configurable 160 ms held-frame/silence beat so the audience has a tiny processing moment at a real section change. Shorts and unlabeled transitions do not receive chapter pauses.
- Render manifests and plan signatures record the transition settings; the pipeline version is `9.2.2` to invalidate prior render-cache assumptions.
- Added planner/unit tests plus a real FFmpeg mixed-transition integration test. Sentence-fragment checks generate diagnostic flags only; they do not rewrite dialogue or automatically delete clips.
- New feature remains opt-in via `transition_quality_enabled`; source-code defaults preserve prior behavior.


## v9.2.1 — profile-aware narration routing

- Edge TTS is the first-choice engine for long-form and Shorts, using the configured voice (currently `en-ZA-LukeNeural`).
- Kokoro is the immediate fallback after Edge for Shorts only; it is excluded from long-form narration.
- Azure, Piper and Windows SAPI retain their configured relative order as later fallbacks.
- Narration entry points pass the actual `long`/`short` render profile to the TTS selector, and successful selections are logged with the profile.
- Pipeline version is `9.2.1` so old render manifests are invalidated instead of silently reusing narration generated under the previous routing policy.
- Added regression coverage for profile-specific order and profile propagation.

## New modules

- `cut_scorer.py`: faster-whisper word-level timestamp cache; YouTube caption fallback with estimated timing markers; FFmpeg silence detection; `snap_cut`; incomplete-fragment checks; complete-sentence span extraction for optional teasers; weighted `score_join` with factor-level diagnostics; ID-based caption selection mapped to code-owned timestamps.
- `smooth_renderer.py`: re-encoded H.264/yuv420p parts, 40–60 ms edge fades, hard video cuts with short audio crossfades, output verification.
- `join_judge.py`: optional rendered-join sampling and Gemini scoring, never timing suggestions; bounded retries.
- `style_profile.py`: cut density, average shot duration, hook duration and loudness profile; fixed FFmpeg end-card template.
- `edit_telemetry.py`: append-only per-join and per-video JSONL logs with feedback placeholder.
- `run_join_test.py`: 120-second source test runner with printed per-factor join scores and JSON report.
- `test_cut_scorer.py`, `test_natural_editing_v9.py`, `test_smooth_edit_v9.py`: focused regression coverage for word boundaries, optional template toggles, JSONL logging, Gemini response parsing and real FFmpeg renders.

## Minimal hooks in `bot.py`

- Optional imports use `try/except` and degrade safely if modules are missing.
- Added v9 feature switches and tuning keys to `DEFAULTS`.
- Optional caption-ID selection hides timestamps from the model; code resolves the chosen IDs to source times.
- Optional local word timing and silence snapping refines selected source moments.
- Added the `prepare_natural_edit_items()` pre-render hook, weighted join checks, deterministic re-snap/drop decision and JSONL log hook.
- Smooth render mode moves seeking to the output side after all inputs, re-encodes and verifies the final file.
- Optional Gemini review inspects rendered ±3 s join excerpts; fixes are deterministic and limited to two retries.
- Optional long-form teaser, subscribe overlay and end card templates are injected only when their specific keys are enabled and only for long-form outputs.
- Optional style reports record measured cut-density/shot/loudness stats; legacy rendering remains the default with new feature switches off.

## Correctness fixes during follow-up

- `snap_cut()` checks the final edges again after preroll/postroll and silence snapping; it moves a start before an overlapped word and shortens post-roll into a safe pre-next-word gap where possible.
- `score_join()` does not grant a perfect word-boundary score when no word-timestamp evidence exists.
- Two-minute runner caption fallback shifts original-source timestamps into the cropped sample's clock when `--start` is nonzero.
- Subscribe overlay uses valid FFmpeg drawbox/drawtext variables and has an actual integration test.
- Current pipeline version is `9.2`; this invalidates previous render manifests once so stale cached videos are not treated as current output. Added context-padded regional transcription for selected moments in source videos longer than the configured word-alignment cap; caches include source size/mtime and region bounds, and all local word times are shifted back to the source clock. Gemini rendered-video review now uses the official uploaded-file URI video input flow and times out rather than scoring a still-processing file.

## Backward compatibility

All v9 behaviour flags in `DEFAULTS` are `false`. New modules are optional imports; with `natural_editing_enabled=false` the old timing, renderer and planning path remains active. Enabling individual child settings does not implicitly turn on the master switch.

## Not claimed

The 2-minute runner is included but has not been run with genuine word alignment in this environment because faster-whisper/model download was unavailable here. Install dependencies and run it against a real local source to validate speech-specific timings. Gemini review requires a valid API key/model and is not exercised by unit tests.
