# Editorial Pro v9.2.2 — Natural Editing & Transition Quality Add-on

This is an incremental update to the existing KlippingSA / `sa_viral_bot` project. `bot.py` remains the entry point. New editing code is isolated in optional modules; the v9 editing path stays off unless explicitly enabled in `config.json`.

## Profile-aware narration (v9.2.1, retained in v9.2.2)

The TTS selector is profile-aware and keeps your configured South African Edge voice (`en-ZA-LukeNeural`) first:

- **Long-form:** Edge → Azure → Piper → Windows SAPI. Kokoro is never used for long-form narration.
- **Shorts:** Edge → Kokoro → Azure → Piper → Windows SAPI. Kokoro is the immediate fallback after Edge.

The relative order of configured non-Edge/non-Kokoro fallback engines is preserved. A successful synthesis logs the selected engine and output profile. The v9.2.1 version bump invalidated render manifests created under the previous narration routing policy.

## What's included

- `cut_scorer.py`: per-source word-timing cache; faster-whisper word alignment when installed; YouTube caption timing as an explicitly marked fallback; FFmpeg `silencedetect`; sentence-safe boundary repair; join scoring with factor breakdowns; caption-ID-to-timestamp resolution.
- `smooth_renderer.py`: accurate re-encoding / normalized part concatenation, hard video cuts, adaptive short audio overlaps, optional held-frame/silence breaths at explicit long-form chapter changes, and edge fades; H.264 CRF output in `yuv420p`.
- `transition_planner.py` (v9.2.2): plans one transition per adjacent rendered part without changing EDL order or source timestamps. It uses a shorter 15 ms overlap for near-contiguous cuts from the same source, a brief configurable hold/silence only when adjacent long-form clips carry different explicit chapter labels, and flags suspicious sentence-boundary text for review.
- `join_judge.py`: optional post-render Gemini review of short join windows. Gemini returns quality scores and issue labels only; it never returns or changes cut timestamps. At most two retry rounds.
- `style_profile.py`: shot-length / cut-density / hook / loudness profile, warning report and fixed end-card renderer.
- `edit_telemetry.py`: append-only JSONL rows for join factors, Gemini score, final action, retry count, issues and an empty human-feedback field.
- `run_join_test.py`: diagnostic runner that crops a two-minute sample and prints each chosen join's factor scores.

## Install into Windows project

1. Stop the bot and back up `C:\Users\Bulel\sa_viral_bot` completely (including `config.json`, `upload.py`, OAuth credentials, `state.json`, `work`, `out`, and `logs`).
2. Extract this bundle into a separate folder first. Copy `bot.py`, `bot_editorial_pro.py`, the v9 modules, tests, requirements files and README into the existing project. Keep your live configuration, uploader, credentials, state and outputs.
3. Install FFmpeg/ffprobe if not already available on PATH, or use the project's local `ffmpeg.exe` and `ffprobe.exe`.
4. For word-level alignment, install the optional dependencies:

   ```bat
   python -m pip install -r requirements-smooth-edit.txt
   ```

   First-run faster-whisper downloads the selected model (`base.en` by default). This requires network access and disk space. If the model can't load, the bot falls back to caption-derived estimated timestamps and writes that lower confidence to logs; estimated timestamps cannot guarantee an acoustically perfect cut.

5. Merge the v9 values from `config.editorial_pro_v9.example.json` into `config.json`. Do not replace the whole live config.

## Recommended feature settings

The source-code `DEFAULTS` intentionally keeps all v9 switches off to satisfy backward compatibility. To activate the new editing path, use this config block:

```json
{
  "natural_editing_enabled": true,
  "caption_id_selection_enabled": true,
  "word_timestamp_scoring_enabled": true,
  "cut_silence_snap_enabled": true,
  "join_scoring_enabled": true,
  "join_autoresnap_enabled": true,
  "join_drop_weak_clip_enabled": true,
  "smooth_rendering_enabled": true,
  "transition_quality_enabled": true,
  "transition_chapter_pause_seconds": 0.16,
  "transition_chapter_tail_max_seconds": 0.75,
  "transition_contiguous_source_tolerance_seconds": 0.15,
  "transition_contiguous_crossfade_seconds": 0.015,
  "gemini_join_review_enabled": false,
  "style_profile_enabled": true,
  "join_logging_enabled": true,
  "long_teaser_template_enabled": true,
  "subscribe_overlay_enabled": true,
  "end_card_enabled": true,
  "join_score_threshold": 70,
  "cut_silence_threshold_db": -35,
  "cut_silence_min_seconds": 0.15,
  "cut_silence_snap_tolerance_seconds": 0.30,
  "cut_preroll_word_seconds": 0.12,
  "cut_postroll_word_seconds": 0.25,
  "join_audio_crossfade_seconds": 0.05,
  "clip_edge_fade_seconds": 0.05,
  "smooth_master_loudness_lufs": -12.0,
  "long_teaser_seconds": 20.0,
  "long_teaser_min_seconds": 15.0,
  "long_teaser_max_clips": 3,
  "long_teaser_text": "Coming up....",
  "subscribe_overlay_text": "SUBSCRIBE FOR MORE",
  "subscribe_overlay_seconds": 4.0,
  "end_card_text": "THANKS FOR WATCHING",
  "end_card_seconds": 4.0,
  "join_max_retries": 2,
  "join_gemini_max_per_video": 12,
  "join_gemini_min_overall": 70,
  "join_gemini_model": "gemini-3.8-flash"
}
```

**Gemini rendered-join review is deliberately off in the example.** Enable it with `"gemini_join_review_enabled": true` only when you want Gemini API usage for short rendered samples. The review uses the current Google Gen AI SDK video-file flow (`client.files.upload`, wait for `ACTIVE`, then `client.interactions.create` with a typed video URI). Update the SDK with `python -m pip install --upgrade google-genai` before enabling; the actual live call has not been tested here. Confirm model availability and access for your API key. Official references: [Gemini video understanding](https://ai.google.dev/gemini-api/docs/video-understanding) and [Google Gen AI Python SDK](https://github.com/googleapis/python-genai).

## Switches: how to turn each stage off

| Setting | To disable | Effect |
|---|---|---|
| `natural_editing_enabled` | `false` | Master switch for v9 render-time word repair/join processing; original render path remains active |
| `caption_id_selection_enabled` | `false` | Returns moment selection to the legacy prompt path. Leave `true` when using the full v9 mode so the LLM only picks IDs, not times |
| `word_timestamp_scoring_enabled` | `false` | No local word-aligned refinement at planning time |
| `cut_silence_snap_enabled` | `false` | Skip `silencedetect` snapping (word timing can still be used if enabled) |
| `join_scoring_enabled` | `false` | Skip the preflight/actual join factor score |
| `join_autoresnap_enabled` | `false` | Do not auto-resnap low-scoring joins |
| `join_drop_weak_clip_enabled` | `false` | Don't drop a weaker clip after a failed join check |
| `smooth_rendering_enabled` | `false` | Use legacy concat/master path, not the v9 audio-overlap concat (unless the separate transition-quality feature is enabled) |
| `transition_quality_enabled` | `false` | Disable adaptive transition planning; default joins remain short audio crossfades |
| `gemini_join_review_enabled` | `false` | No Gemini video uploads/review, no Gemini review cost |
| `style_profile_enabled` | `false` | Don't write the style-profile JSON or target warnings |
| `join_logging_enabled` | `false` | Don't append join/video JSONL telemetry |
| `long_teaser_template_enabled` | `false` | Don't add the sentence-safe 15–25 s long-form opening teaser |
| `subscribe_overlay_enabled` | `false` | Don't add the subscribe pill to the last main-story clip |
| `end_card_enabled` | `false` | Don't append the fixed end-card template |

The transition-quality planner does not change source timestamps, reorder moments, rewrite narration, or insert generated B-roll. It uses explicit EDL chapter labels, source timestamps, and verified word-boundary diagnostics to decide whether an adjacent join should use a normal crossfade, a shorter same-source overlap, or a brief hold-frame/silence pause. Boundary warnings are diagnostic only. Set `transition_quality_enabled` to `true` to enable adaptive joins; the feature remains off in source-code defaults. For the word-aligned same-source optimisation, also enable `natural_editing_enabled` and `word_timestamp_scoring_enabled`; `smooth_rendering_enabled` should be `true` for the adaptive renderer. `cut_silence_snap_enabled` enables silence-assisted boundary refinement.

All of these are in `DEFAULTS` and are independently switchable. `natural_editing_enabled=false` bypasses word-boundary repair; if `transition_quality_enabled=true`, adaptive joins can still be used for explicitly labelled chapter changes, but verified same-source continuity optimisation is unavailable without word diagnostics. To return to the legacy timing/transition behaviour, disable `natural_editing_enabled` and `transition_quality_enabled` (and `smooth_rendering_enabled` if you want the legacy concat path).

## Two-minute sample diagnostic

Run against a real source file from your existing cache or a downloaded local media file:

```bat
python run_join_test.py "C:\path\to\source.mp4" --start 0 --duration 120 --interval 20 --model base.en
```

This creates a two-minute encoded sample in a temporary directory, gets word timestamps, detects silences, picks 20-second target joins by code (silence midpoint first, then word gaps/edges), renders short actual audio/video windows around each join, and prints score factors:

- `word`: is the edge outside the available word intervals?
- `audio`: boundary RMS/sample jump/clipping signal
- `sentence`: transcript completeness/fragment heuristic
- `pause`: natural silence near the edge
- `visual`: boundary-frame colour/histogram jump

It writes `logs/sample_join_scores.json`. The selected test points are a diagnostic set, not an automatically rendered final edit. It returns nonzero if it finds a test point inside a word.

If you have captions already and want to smoke-test without faster-whisper, pass a JSON list of `[start, end, text]` triples or objects with `start`, `end`, and `text`:

```bat
python run_join_test.py "C:\path\to\source.mp4" --captions "C:\path\to\captions.json"
```

Caption fallback times are estimates. It prints a warning and should not be presented as proof that the spoken audio is cut perfectly. If `--start` is nonzero, caption timestamps are interpreted in original-source time and shifted to the sample timebase.

## Tests

```bat
python -m py_compile bot.py bot_editorial_pro.py cut_scorer.py smooth_renderer.py join_judge.py style_profile.py edit_telemetry.py run_join_test.py test_long_source_alignment.py
python -m unittest -v test_cut_scorer test_natural_editing_v9 test_smooth_edit_v9 test_media_pipeline test_long_source_alignment
python -m unittest -v test_bot_editorial_pro test_long_source_alignment
```

The suites include synthetic FFmpeg tests for smooth concat/end cards/subscribe overlays, boundary-repair tests, caption-ID timestamp ownership, JSONL event records, template switches and the existing app's regressions. The two-minute runner requires a real source file and either faster-whisper/model download or a caption JSON fallback.

## Logs and reading the output

- `logs/edit_joins.jsonl`: one row per join decision; includes `clip_a_id`, `clip_b_id`, factor scores, weighted code score, optional Gemini score, chosen action, issues, retry count, `human_feedback: null`, and metadata.
- `logs/video_stats.jsonl`: per-output cut count, cuts/minute, average/median shot length, teaser duration, measured integrated LUFS, true peak, loudness range and warnings. Add your manual reaction later by editing/augmenting the `human_feedback` field for future analysis; no training happens yet.
- `out/<output>_style_profile.json`: the measurable style profile and warning list.
- `work/runs/<run>/<output>_render.json`: final join records, Gemini responses, retry count and render/audio-master facts.
- `logs/sample_join_scores.json`: report from the two-minute test runner.

## v9.2 regional word alignment for long podcasts

Sources longer than `word_timestamp_max_minutes` used to skip local transcription because aligning the entire source could be too expensive. When a selected moment has known source start/end times, v9.2 extracts a context-padded mono 16 kHz WAV region, word-aligns only that region, and shifts timestamps back to source-relative time. Region cache keys include source file size/mtime and region bounds. This behavior is limited to over-limit sources; shorter sources keep the established per-video cache. If regional alignment fails, caption-derived spans remain explicitly marked as estimates.

A local FFmpeg regression test covers regional extraction, timestamp offsetting and reuse. It mocks the ASR engine, so it validates region/cache math and plumbing, not model transcription accuracy.

## Important design limits

- Word timestamps prevent cuts inside detected word intervals; ASR can still misrecognise a word or punctuation. Listen to the private render before publishing.
- Silence detection is an aid, not a semantic sentence detector. Some phrases end without punctuation; uncertain clips should remain flagged.
- 50 ms audio crossfades smooth boundaries but cannot repair an edit that changes meaning or overlaps unrelated speech. Video remains a hard cut.
- Gemini can score rendered joins, but its scores are noisy; code owns all times and fixes. No training is performed.
- The style profile warns if average shot length falls below 15 s or cut density/hook/loudness differs materially from the profile. It does not pad thin topics just to hit a duration.
- Upload privacy remains Private; the owner changes visibility manually after review.

## Rollback

Stop the bot, restore the backed-up `bot.py`, supporting files and configuration, then restore previous state/cache files if needed. Do not reuse v9 JSONL telemetry as the bot state file; it is append-only data.
