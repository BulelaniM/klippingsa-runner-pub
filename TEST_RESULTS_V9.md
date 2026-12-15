# Editorial Pro v9.2.2 test results

Test date: 2026-10-13. Tests executed in the available review environment with FFmpeg/ffprobe available; these are not runs on the user's Windows PC.

## Results

The 58 existing-project regression tests were re-run after the final code changes in bounded batches and individual heavy-test runs. All 58 passed after updating the pipeline-version assertion to 9.2.2.

- Python compilation: passed for the main bot, compatibility filename, all new modules, existing support modules, and test modules.
- Focused v9/media tests: **39 passed** (`test_cut_scorer`, `test_natural_editing_v9`, `test_smooth_edit_v9`, `test_media_pipeline`, `test_long_source_alignment`, and `test_transition_quality`). This includes real FFmpeg synthetic render tests for crossfade joins, end cards and subscribe overlays. The long-source alignment test validates regional WAV extraction, source-time offsetting and caching with the ASR engine mocked.
- Existing project regression tests: **58 tests in 3 batches**; after updating the version assertion to v9.2.2, all 58 passed across smaller batches. FFmpeg/media integration coverage includes:
  - `test_tiktok_captions_render_in_real_ffmpeg_clip`
  - `test_master_audio_normalization_targets_youtube_loudness`
  - `test_real_media_integrity_check`
  - `test_render_and_cache_reuse_with_local_fixture`
- TTS-routing tests: **3 passed**, including mock-driven runtime verification that Shorts fall back from Edge to Kokoro, while long-form falls back to Azure without calling Kokoro. The doctor report now labels the selected engine and profile.
- Total confirmed in the v9.2.2 review suite: **97 passing tests** (39 focused/media + 58 existing bot regression tests). The 3 TTS-routing tests are included in the 58-test bot suite, not counted a second time.
- `bot.py` and `bot_editorial_pro.py` compile and remain byte-identical. `transition_planner.py` compiles and is imported optionally.


## v9.2.2 transition-quality verification

- `test_transition_quality`: **6 passed** for explicit chapter pauses, same-source near-contiguous joins, feature-disabled fallback, sentence connector flags, timeline arithmetic, and an end-to-end `bot.render()` synthetic-media integration test.
- `test_smooth_edit_v9`: **4 passed**, including a real FFmpeg render combining one 160 ms chapter breath with one standard 50 ms crossfade; expected output duration and full decode passed.
- The chapter-breath mode only activates for adjacent long-form clips with different, non-empty explicit chapter labels. Shorts and other unmarked joins retain the standard join behavior.
- New transition settings are opt-in in code defaults. `config.editorial_pro_v9.example.json` shows `transition_quality_enabled=true`. Live `config.json` must be merged manually to enable it.
- Audio timing/duration and visual stream validation are covered by synthetic FFmpeg fixtures. The synthetic end-to-end render produced a valid 10.7-second MP4 with three parts, one word-aligned same-source join, and one chapter breath. An actual long-form video has not yet been rendered with this feature on the user's Windows PC, so subjective quality on real footage remains to be reviewed.

## Not verified in this environment

- The `run_join_test.py` runner has not been run against a real two-minute speech segment with faster-whisper word alignment, because `faster-whisper` and its model are not installed in this environment. The runner is included and the underlying timestamp/score logic is unit-tested. Run it on your Windows machine after installing `requirements-smooth-edit.txt` and allowing the first model download.
- A live Gemini review was not executed. `gemini_join_review_enabled` remains `false` by default to prevent unexpected API cost; enable it only after confirming API access/model availability.
- A complete production job using the user's source downloads, TTS provider, existing OAuth credentials and live YouTube channel was not run.
- With all v9 switches off, the new path is bypassed and tests verify that the legacy timeline content stays unchanged.

## Commands used

```bat
python -m py_compile bot.py bot_editorial_pro.py cut_scorer.py smooth_renderer.py transition_planner.py join_judge.py style_profile.py edit_telemetry.py media_ingestion.py stock_media.py social_receipts.py super_resolution.py thumbnail_engine.py editorial_formats.py editorial_vision.py run_join_test.py test_cut_scorer.py test_natural_editing_v9.py test_smooth_edit_v9.py test_media_pipeline.py test_bot_editorial_pro.py test_long_source_alignment.py test_transition_quality.py
python -m unittest -v test_cut_scorer test_natural_editing_v9 test_smooth_edit_v9 test_media_pipeline test_long_source_alignment test_transition_quality
```

The 58-test bot regression suite was re-run after the final code change in bounded batches and individual heavy-test runs; all 58 passed. FFmpeg render/cache, concurrent local output, brand intro transcode and caption-render integration tests passed.


## v9.2.1 TTS routing patch

- Added automated tests for Edge-first routing, Kokoro-for-Shorts-only, fallback ordering, and profile propagation. Verified locally: 3 TTS-routing tests passed; 32 focused v9/media tests passed; all 58 bot regression tests passed in batches.
