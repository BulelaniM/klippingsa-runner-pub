# Phase 1.5 — Plan V2 QA guards test report

**Pipeline version:** `7.4.0`
**Test date:** 14 October 2026
**Working copy:** merged v7.2 + v7.3 overlay + Phase 1 Director tooling + profile refinement, under `klippingsa_phase1_fixwork`.

## Focused verified run

Command:

```text
python -m pytest -q test_plan_v2_quality_policy.py test_bot_editorial_pro.py::EditorialProTests::test_master_audio_normalization_targets_youtube_loudness test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used test_natural_editing_v9.py::NaturalEditingV9Tests::test_features_off_preserve_legacy_timeline_content test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py
```

Result: **50 passed, 3 subtests passed in 21.44 seconds**.

Python compilation passed for `bot.py`, `editorial_formats.py`, `test_bot_editorial_pro.py`, and `test_plan_v2_quality_policy.py` in the same development copy. The test run includes synthetic FFmpeg fixtures for audio mastering/QA, verifies that an enabled caption-collision gate fails closed when visual analysis is unavailable, and includes the existing v7.3 zoom/pacing tests. The legacy feature-off timeline invariant passed.

## Broader suite status

A previous broader run excluding `test_bot_editorial_pro.py` was stopped by the 300-second execution limit while running the real-FFmpeg test `test_shorts_effects::TestRealFFmpegShortsEffects::test_every_effect_renders_and_sfx_mix_keeps_media_intact`. No failure was recorded before the timeout, but that command **did not complete**. Therefore the full historical test suite is not claimed to pass.

## Not tested

- The user's live Windows 11/Python 3.11 working tree after applying this patch.
- Live Gemini, Groq, OpenRouter, Azure TTS, Kokoro TTS, or YouTube APIs/uploads.
- Whether a permitted local music track is available in the user's project; the required-outro QA should block if there is no successful local music mix.
- A rerender of the supplied source story/teaser after enabling these flags.
- Fully automated correction of legal-text/caption collisions. Detection remains heuristic and editorial correction requires a new render.
