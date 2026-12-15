# SA Viral Bot — development checkout

The 26 October 2026 free research implementation and safe verification commands
are documented in [README_FREE_RESEARCH.md](README_FREE_RESEARCH.md). Run
`python scripts/verify_free_complete.py` for the consolidated offline campaign.
Actual results, production hashes, limitations and deployment review artifacts
are in `reports/plan_v3_free_complete_20261026/FINAL_PLAN_V3_COMPLETION_REPORT.md`.
Keep production deployment and scheduler activation disabled until separately
reviewed and explicitly approved. The release history below describes earlier
Editorial Pro behavior; follow the current development guide for deployment.

# Editorial Pro v5.2 history

Editorial Pro v5.2 extends the existing Python/FFmpeg bot instead of replacing its source discovery, caption extraction, Gemini planning, text-to-speech, visual QA, or YouTube integration. The pipeline is built for private-first production: renders and reports are automated, uploads (when available) are set to **Private**, and you decide when to publish publicly.

## Concurrent rendering

`python bot.py run` creates the shared topic research/editorial plan once, then renders all eligible output tiers concurrently using a bounded thread pool. The default is 2 render workers with 2 FFmpeg encoder threads each. This means the bot builds the common research and plan once, then starts the eligible story/hot-clip/teaser/compilation/documentary render jobs together in the same `bot.py run` process. Set `max_parallel_renders` to 1 to run sequentially, or raise to 3 only if the PC has sufficient CPU/RAM; the implementation caps it at 4. Source downloads and TTS are serialized where they use shared files/state; uploads remain serial to preserve private-visibility checks and daily upload quotas. Results and reports are written in editorial priority order even when render completion order differs.

## Five editorial tiers

The bot does **not** force every topic to produce all tiers. It creates the outputs supported by the available distinct, usable material, up to six outputs per topic.

1. **Standalone hot clips** — one complete, self-contained podcast/interview statement per output. No unrelated statements are spliced together to manufacture a contradiction. High-scoring fragments without a credible sentence boundary are rejected for this tier. Subtle punch-ins, captions and at most a small number of reaction stickers can be used where appropriate.
2. **Coming-soon teaser montage** — a short montage of at least three complete transcript-backed sentences, with no generated voice-over. The first/last segments receive restrained “COMING SOON” text. The rendered duration is budgeted with clip lead-in/tail time so the Short stays below the 60-second limit.
3. **Existing story edit** — preserves the project's current contextual clip-and-card style, with a long-form target of at least ten minutes when enough useful material exists. It does not pad the timeline with repeated or irrelevant clips just to reach the target.
4. **Extended compilation** — uses additional, non-duplicate moments not already used in the main story. It is omitted unless at least 6.5 minutes of additional usable clips can be assembled.
5. **Research documentary** — optional research-grounded narration over supporting source footage. It is only created when source coverage is rich enough and grounded research returns enough explicit source URLs and usable beats. If evidence is weak, references are missing or the script falls below its validation thresholds, this tier is skipped.

The default maximum is six outputs: one story, up to two standalone hot clips, one teaser, one additional compilation and one documentary. Some topics will produce fewer outputs. This is deliberate: output count follows the material rather than an arbitrary quota. The current ordering gives the complete story priority when only some outputs can be uploaded automatically.

## Why section endings have changed

The earlier editor relied mainly on transcript/caption timestamps and a fixed post-roll. Speech recognition timestamps are not always exact, so a clip can end while the speaker is finishing a word or sentence.

The current bundle includes:

- Transcript-boundary expansion toward a complete sentence, with a boundary-confidence label.
- A configurable lead-in and post-roll.
- An optional FFmpeg `silencedetect` scan around each planned ending. If a natural pause is found shortly after the transcript boundary, the clip ends near that pause; if continuous background music/noise makes silence unreliable, it uses the safe post-roll fallback.
- A cache for repeated source/end checks within a run.
- Captions, punch-ins and subtitle detection use the extended clip end so the final words do not lose their captions or framing treatment.
- Standalone hot clips require a punctuation-backed or otherwise verified sentence boundary. Uncertain fragments are not promoted just because the AI scores them as dramatic.

Audio-boundary detection is a safeguard, not perfect speech understanding. It can only detect a quiet gap. Continuous music, overlapping speakers, poor transcription or a sentence longer than the configured selection window may still need your final edit. The code logs each chosen boundary method.

## Visual and audio production

- Scene-change estimates, likely repeated-shot pairs, face positioning signals, text-band/subtitle heuristics, sampled black-frame checks and contact sheets.
- Face-aware framing for eligible punch-ins and thumbnails.
- Detection of subtitle-like text already present in source video, to reduce duplicate captions.
- Original transparent PNG reaction stickers generated locally by the project (`assets/reactions/`), rather than third-party image files. Stickers are intentionally sparse and may be disabled in config.
- Audio-aware clip-tail selection, final loudness normalization, true-peak checks, stream/duration verification and full decoding after master render.
- Per-output EDL/manifest files and cache verification using a SHA-256 hash.
- Private-upload policy: automated uploads explicitly request Private and attempt to verify/correct visibility. There is no automatic change to Public.

## Install into your existing Windows project

1. Stop the existing bot and back up the **entire** `C:\Users\Bulel\sa_viral_bot` folder. Preserve `config.json`, `upload.py`, OAuth/token files, `state.json`, output, logs and work/cache data.
2. Extract this bundle to a separate backup/test folder first. Copy the following into the existing project root only after you have backed it up:
   - `bot.py` (the main entry point you run)
   - `bot_editorial_pro.py` (compatibility copy used by older launch commands)
   - `editorial_formats.py`
   - `editorial_vision.py`
   - `test_bot_editorial_pro.py`
   - the `assets\reactions\` folder
3. Keep your existing `config.json`, `upload.py`, credentials and the rest of the working project. Do not replace your config with the example file; the example is a snippet to merge selectively.
4. In the same Python environment as the bot, install optional visual-analysis dependencies:

   ```bat
   python -m pip install -r requirements-vision.txt
   ```

   FFmpeg and ffprobe must also be installed and available to the project. If optional OpenCV libraries are unavailable, the system should still be able to perform its media/stream QA, but some visual checks may be reported as unavailable.
5. Validate the installed copy:

   ```bat
   python -m py_compile bot.py bot_editorial_pro.py editorial_formats.py editorial_vision.py test_bot_editorial_pro.py
   python -m unittest -v test_bot_editorial_pro.py
   python bot.py --help
   python bot.py doctor
   ```

6. Run **one** real topic cycle first:

   ```bat
   python bot.py run
   ```

7. Review the files in `out\` and `logs\`. Confirm each uploaded video is Private in YouTube Studio. Watch it yourself and publish manually only when ready. Do not run the original and upgraded scripts concurrently because they can share state/cache/output locations.

## Configuration snippet

Merge the following keys into your existing `config.json` if they are not already present. Do not overwrite API keys or unrelated project settings. v5.2 aims for a 10-minute primary long-form target even when older configuration files still specify a smaller target, but it does not pad the video with filler.

```json
{
  "long_target_seconds": 600,
  "max_outputs_per_topic": 6,
  "parallel_rendering": true,
  "max_parallel_renders": 2,
  "ffmpeg_threads_per_render": 2,
  "max_hot_clips_per_topic": 2,
  "hot_clip_max_seconds": 55,
  "teaser_max_seconds": 58,
  "make_teaser": true,
  "make_compilation": true,
  "make_documentary": true,
  "documentary_min_sources": 4,
  "documentary_min_moments": 16,
  "documentary_min_distinct_minutes": 8.0,
  "documentary_target_seconds": 600,
  "sentence_max_seconds": 75,
  "clip_preroll_seconds": 0.45,
  "clip_postroll_seconds": 1.15,
  "clip_max_tail_seconds": 3.5,
  "audio_aware_clip_ends": true,
  "clip_tail_silence_threshold_db": -36,
  "clip_tail_silence_min_seconds": 0.18,
  "reaction_overlays": true,
  "reaction_overlay_max_per_video": 2,
  "upload": true,
  "privacy": "private",
  "max_uploads_per_day": 6
}
```

If the Short/teaser runs too long, lower `teaser_max_seconds`; the system accounts for planned lead-in/tail but codec timing can still differ slightly. Do not set `clip_max_tail_seconds` lower just to hide an end-cut problem; instead inspect the boundary log and source audio.

## How outputs and daily upload limits work

All eligible output formats are rendered and reported even if today's automatic YouTube upload quota has run out. When upload slots remain, the bot uploads up to that number of eligible outputs in priority order, as Private. Other completed MP4s and reports stay in `out\` for your review; the manual upload command can retry them after you decide what to do. Rendering a file does not guarantee it will be uploaded, because critical media-integrity failures block that output.

## Commands

```bat
python bot.py doctor
python bot.py run
python bot.py watch
python bot.py qa out\YOUR_VIDEO.mp4 long
python bot.py qa out\YOUR_SHORT.mp4 short
python bot.py upload YOUR_RUN_STAMP
```

Use the exact run stamp printed in the log or present in file names.

## Files produced

Typical files, depending on the available tier(s):

- `out\<stamp>_story.mp4` — existing story edit.
- `out\<stamp>_hot_01.mp4`, `out\<stamp>_hot_02.mp4` — standalone hot clips.
- `out\<stamp>_teaser.mp4` — no-voiceover teaser, if three or more complete teaser moments exist.
- `out\<stamp>_compilation.mp4` — additional extended compilation when enough unused material exists.
- `out\<stamp>_documentary.mp4` — researched documentary if evidence and research thresholds are met.
- `out\<stamp>_meta.json` — plan, output metadata, QA results and video IDs.
- `out\<stamp>_edit_decision_list.json` — machine-readable edit plan for all outputs.
- `out\<stamp>_source_ledger.json` — source traceability and documentary research URLs.
- `out\<stamp>_<output>_qa.json` and `*_visual_qa.json` — technical/audio and visual diagnostics.
- `out\<stamp>_contact_sheet_*.jpg` — sampled frame sheets.
- `logs\quality.csv` and `logs\bot.log` — run history/logs.

## Test/verification record for this source bundle

Before packaging, the following checks were run in the build environment:

- Python syntax compilation of the main bot, editorial helpers, visual module and test suite.
- **33/33 automated tests passed**, including a real two-output FFmpeg render running through the concurrent scheduler, including clip-boundary extension, natural-pause handling (with FFmpeg output mocked for deterministic tests), fallback post-roll, incomplete hot-clip rejection, real synthetic-media QA, render/cache verification, visual reports, audio mastering and private-upload enforcement.
- The new audio-boundary helper was run against the supplied 5:47 MP4 at several timestamps. It used either a detected natural pause or the post-roll fallback. That test verifies the local FFmpeg path only; it does not validate every real speech section automatically.
- Previous integration testing also rendered a short segment with a locally generated reaction PNG and text overlay.

A complete production cycle using your personal API configuration, narration providers, OAuth token and real YouTube upload has **not** been performed from this build environment. First run `doctor` and a single `run` from your machine, then confirm actual private visibility in YouTube Studio.

## Editorial caveats

- Scene, text-band, subtitle and audio-silence detectors are heuristics. They are useful to locate possible issues, not a guarantee of editorial perfection.
- The research documentary requires explicit URLs and source IDs, but source URLs alone do not prove a claim. Preserve attribution, context and material responses.
- Original PNG reaction assets are included; use reactions sparingly. Avoid adding stickers over faces, important graphics or serious/tragic material.
- Source footage may be copyrighted. Credit and Private visibility do not grant permission or guarantee YouTube monetization eligibility.
- Human review remains your last step before public publication; the bot does not auto-publish publicly.

## Rollback

Stop the bot, restore your backed-up script/config/state. The previous v5.1 script is included under `rollback\` in the bundle for rollback. Do not delete `state.json`, `work\` or `out\` until you have confirmed the v5.2 version works with your own project.


### Concurrent execution (v5.2)

The latest optional development extensions and their safe local commands are documented in [README_UNIFIED_PLAN_V3.md](README_UNIFIED_PLAN_V3.md). All new switches default off; production deployment requires a separate reviewed action.

All eligible video outputs are rendered concurrently during one `python bot.py run`. Topic/source research and the common story plan are intentionally computed once, because the tiers depend on the same verified materials. Individual renders and their QA run in parallel, bounded by `max_parallel_renders`. Thumbnail creation, upload, and YouTube visibility verification remain serialized to protect shared files, enforce the daily upload quota and prevent duplicate uploads.
