# v7.2 Phase 3 Test Results

## Verification summary

- `python -m py_compile *.py`: passed after the Phase 3 changes.
- `python bot.py edit-preview`: passed. Generated the 20-second combined edit preview, the 20-second Shorts effects preview, and the 30-second long-form pacing preview. The long-form preview verified audio/video streams and applied six example events.
- `test_longform_pacing`: 9 passed.
- `test_transition_quality test_smooth_edit_v9`: 12 passed.
- `test_final_quality_gate`: 7 passed.
- `test_shorts_effects`: 13 passed (including real FFmpeg synthetic render/mix and all ten synthesized SFX types).
- `test_edit_director`: 18 passed.
- `test_cut_audio_regression test_model_fallback_503 test_background_music_mix test_short_smart_reframe test_rerender_output`: 15 passed.
- `test_animated_end_card test_cut_scorer test_natural_editing_v9`: 19 passed after updating the expected pipeline cache version to 7.2.
- `test_media_pipeline test_long_source_alignment`: 16 passed.
- Nine targeted `test_bot_editorial_pro.EditorialProTests` for private-only policy, QA upload blocking, and visibility correction: 9 passed.

**Total: 118 passing focused tests**, across separate invocations. The syntax compile passed. A single combined run across multiple FFmpeg-heavy test modules timed out, so the suites were run independently; the independent runs above passed.

## Phase 3 behaviors covered

- Pattern interrupts deterministic and interval bounded between 15 and 25 seconds.
- Explicit-only chapter cards and chapter pauses.
- Director effects snapped to transcript timing, keep required reason, and respect effect budgets.
- Long-form SFX are word-aligned, hook-guarded and spaced.
- Real synthetic FFmpeg J-cut and adaptive transition rendering.
- Editing QA metrics for visual events/minute, face overlap samples and SFX loudness fields.
- All 13 Shorts visual effects and ten SFX generators retained their focused tests.
- Audio/video/duration preservation, fallbacks, private-only upload gates and `edit-preview` are exercised by the focused suites.

## Failure found and fixed during final validation

1. QA metrics initially failed because `bot.py` used `math.isfinite` without importing `math`. Added the import; the QA regression test passed.
2. Loudness comparison originally ran a full EBU R128 scan and reference-bank render on every SFX mix by default. This could materially lengthen rendering. It is now opt-in (`qa_sfx_loudness_enabled: false` by default); the QA report includes the measurement when enabled and successful. The SFX media mix test passes in about 11 seconds when the expensive diagnostic is off.
3. Updated stale end-card test expectation from pipeline `7.1` to `7.2`, matching the deliberate cache invalidation bump.

## Not tested

- The entire historical `test_bot_editorial_pro` suite was not run to completion due to heavy FFmpeg tests/timeouts; nine targeted privacy/QA policy tests passed.
- Live Gemini calls, Azure TTS, real online-video image extraction, YouTube upload, the user's Windows environment, a real production-length long-form source, and the <=1.6x render-time target were not tested here.
- The preview is synthetic; visual taste/coverage on real footage needs human review.
