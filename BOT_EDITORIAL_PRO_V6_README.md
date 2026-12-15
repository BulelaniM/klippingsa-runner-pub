# Editorial Pro v6.0 — Realism-first editing (Windows)

This is an upgrade to the existing SA Viral Bot. It preserves the five editorial tiers, parallel rendering, your existing YouTube upload integration and **Private-only upload policy**. It does not require a person to approve each video inside the automation; you continue to review private uploads yourself before public release.

## Key changes

- Extends selected moments to a transcript punctuation boundary where available and adds a more conservative audio-aware tail. A short FFmpeg silence scan helps find a natural tail; when silence detection is unreliable, it uses a safe post-roll fallback.
- Removes the prior blurred duplicate-background layout as the default. Portrait footage in landscape stories receives a restrained dark matte; fill-crops use a face-aware focus when detection succeeds.
- Replaces hard on/off punch-in switches with eased, restrained zooms on selected high-importance moments only. Clean cuts remain the default.
- Disables full-screen cards in the main story by default. Teaser language is prevented from leaking into ordinary story cards.
- Adds conservative source-interval detection for UI-heavy, mostly silent sections. Automatic rejection requires both a high-confidence screen/UI heuristic and substantial silence; evidence/context moments are shortened instead of dropped. Ambiguous intervals are retained.
- Adds long-silence intervals and suspected UI-heavy sections to QA reports.
- Adds a real FFmpeg regression test for overlay text + eased zoom in a fresh project root.
- Bumps the pipeline version to 6.0 so old render manifests/cache decisions are invalidated safely.

## Verification performed for this bundle

- Syntax compilation passed for all five Python files.
- `python -m unittest -v test_bot_editorial_pro.py`: **40 tests passed**. The suite includes local synthetic FFmpeg renders, concurrent output rendering, cache verification/rebuild, audio mastering and overlay + eased-zoom output.
- These local results do not validate external services, live credentials or actual YouTube account behavior.

## Install safely

1. Stop any running bot.
2. Back up the entire `C:\Users\Bulel\sa_viral_bot` directory, especially `config.json`, `upload.py`, OAuth credentials, `state.json`, `work\` and `out\`.
3. Extract this bundle to a separate folder first.
4. Copy the following files into your existing project after backing up their current versions:
   - `bot.py`
   - `bot_editorial_pro.py`
   - `editorial_formats.py`
   - `editorial_vision.py`
   - `test_bot_editorial_pro.py`
5. Keep your existing `config.json`, `upload.py`, credentials, `state.json`, source caches and output directories. Do not copy a sample configuration over your live configuration. If desired, merge the new settings from `config.editorial_pro_v6.example.json` into your existing config.
6. Optional visual-analysis dependencies (face/UI/subtitle heuristic, contact sheets and generated transparent stickers) can be installed with:

   ```bat
   python -m pip install -r requirements-vision.txt
   ```

7. Run the supplied verification batch or type the commands directly:

   ```bat
   python -m py_compile bot.py bot_editorial_pro.py editorial_formats.py editorial_vision.py test_bot_editorial_pro.py
   python -m unittest -v test_bot_editorial_pro.py
   python bot.py doctor
   ```

8. When the checks and `doctor` pass, run one production cycle:

   ```bat
   python bot.py run
   ```

   Verify in YouTube Studio that each video is Private. Review it yourself and change visibility manually when ready. Do not start `watch` mode until one production run completes successfully.

## Suggested settings

`config.editorial_pro_v6.example.json` includes the new settings. Important defaults are:

- `clip_postroll_seconds`: `1.8`
- `clip_max_tail_seconds`: `5.0`
- `max_fullscreen_cards_per_story`: `0`
- `smooth_punch_ins`: `true`; `smooth_zoom_scale`: `1.08`; `smooth_zoom_seconds`: `0.55`
- `reject_ui_silent_segments`: `true`; `ui_silent_min_segment_seconds`: `5.0`; `ui_silent_ratio_threshold`: `0.55`
- `qa_flag_long_silence_seconds`: `2.5`
- `max_parallel_renders`: `2`
- `privacy`: `private`

The project should be run from its own directory and **only one bot process should manage a shared state/cache at a time**. Parallel workers inside that process are supported.

## Important limitations

- Sentence punctuation in transcripts is a useful signal, not proof of flawless word-level alignment. The extra tail significantly reduces premature cutoffs, but noisy, overlapped or badly transcribed speech can still need a better source moment.
- The UI detector is an OpenCV visual heuristic rather than full OCR/semantic screen understanding. It only automatically alters a segment when strong UI evidence and a high silence ratio agree. QA findings remain warnings, not absolute truth.
- A UI/silence heuristic can miss cases where the screen has low text density or where audio is present but irrelevant. Inspect the timecoded report.
- The provided tests validate local logic and FFmpeg operations; they do not prove that external AI credentials, source downloads, TTS, account quota or live YouTube OAuth all work.
- Private visibility does not establish content rights or monetization eligibility. Retain relevant source attribution and ensure your use of source footage is appropriate.

## Rollback

Stop the bot and restore the backed-up Python modules. Keep the configuration, OAuth credentials, `state.json`, `work\` and `out\` from your backup. Do not restore only an old script while leaving new run metadata shared with it unless you know how those files are used. The v6 pipeline version invalidates version-sensitive cache metadata without intentionally deleting your source downloads.
