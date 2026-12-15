# KlippingSA Editorial Pro v7.4.1 — Plan V2 QA guards

**Purpose:** targeted QA fixes for the currently observed output problems: loud long-form audio/true peak, an incomplete teaser sentence, risky caption/background text collisions, and the too-short/silent long-form outro.

**Entry point:** `python bot.py` is the supported pipeline entry point. `bot_editorial_pro.py` is an older alternate script and is not updated by this patch.

## What changed

- **v7.4.1:** when `qa_block_caption_text_collisions` is enabled for Shorts, QA forces interval-based `full` visual sampling even if the general config says `keyframes`. Any reported multi-text collision timestamp now blocks a Short; it no longer has to cross a 15% sample-rate threshold. This addresses brief but obvious legal-text/subtitle collisions that sparse keyframe sampling missed.

- Bumped the main pipeline version from `7.3` to `7.4.0` and then `7.4.1` so stale render manifests/cache signatures do not masquerade as renders produced with the current code.
- Added an opt-in Plan V2 mastering policy: Shorts target `-12.5 LUFS ±1.5`; long-form targets `-14 LUFS ±1`; QA blocks measured true peak above `-1 dBFS`. The encoder is asked for `-2 dB` true-peak headroom (or lower on its one bounded retry).
- Mastered audio is re-probed and decoded, then measured with FFmpeg EBU R128. If final metrics still miss the opted-in range, mastering returns a warning and the upload QA gate blocks it.
- Teaser sentence extraction no longer counts a standalone trailing ellipsis (`...` or `…`) as a complete sentence. This avoids treating phrases such as `Personally, I think a...` as finished thoughts.
- Added optional short-form caption/background text-collision blocking, using the existing sampled text-band heuristic. This is a review gate; it does not automatically remove or redesign a document/legal-text visual.
- Added optional long-form outro acceptance: at least eight seconds; animated rather than a static fallback; complete final thought recorded in the plan metadata; and an approved local audio track successfully mixed and verified under the outro. When the flag is enabled, a long silent tail ending the output is a critical QA failure.
- New flags are all **off by default** so the legacy render path does not silently acquire new blocking rules.

## Safe installation

1. Back up the complete project directory, including `config.json`, `state.json`, `work`, `out`, assets and logs. Do not upload or share the config file: it may contain credentials.
2. Apply this ZIP overlay only to a development copy of the v7.3 project that already contains the Phase 1 Director/EDL tools and profile JSON files. This archive replaces `bot.py`, `editorial_formats.py`, and test files and adds the opt-in QA test/docs.
3. Do **not** replace your whole `config.json`. Merge the values from `PLAN_V2_QA_CONFIG_EXAMPLE.json` into your existing config manually, preserving current secrets and unrelated settings.
4. Put a track you are permitted to use under `assets/music/` before enabling the required outro/audio-carry gate. The code does not download music. If no approved local track is found or mixing fails, it retains the original audio but Plan V2 QA will block that long-form output.
5. Run the commands below on your Windows Python 3.11 environment. The QA pack records what passed in the development environment and what did not receive a full-suite run.

## Opt-in settings

See `PLAN_V2_QA_CONFIG_EXAMPLE.json`. The main toggles are:

- `plan_v2_audio_targets_enabled`: enforces the Plan V2 LUFS and true-peak range in mastering and QA.
- `plan_v2_outro_required`: adds a long-form card with a duration of at least eight seconds and makes outro/last-thought/audio-carry evidence blocking.
- `qa_block_caption_text_collisions`: turns the existing heuristic for multiple lower-frame text bands into a Shorts upload gate.
- `background_music_enabled`: mixes a local selected track with sidechain ducking and a fade. For this policy, enable it only after checking the file's licensing/permission and verifying the fade in the actual output.

The visual collision heuristic is imperfect and can raise false alarms. When this blocking flag is enabled for Shorts, QA forces full interval sampling and any collision timestamp blocks. A missing/failed visual analyzer also fails closed instead of silently passing. A block means inspect the QA JSON/contact sheet and correct the edit; it does not automatically remove or redesign the frame.

## Tests

```powershell
python -m py_compile bot.py editorial_formats.py edl_contract.py edl_normalize.py edl_author.py
python -m pytest -q test_plan_v2_quality_policy.py test_bot_editorial_pro.py::EditorialProTests::test_master_audio_normalization_targets_youtube_loudness test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used test_natural_editing_v9.py::NaturalEditingV9Tests::test_features_off_preserve_legacy_timeline_content test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py
```

`pytest` must be installed in the selected environment (`python -m pip install pytest`) before the second command can run. `py_compile` does not require pytest.

## Rollback

Restore the full backup, or restore the backed-up versions of `bot.py` and `editorial_formats.py` and remove the added Plan V2 test/docs. Set the four new Plan V2 flags to `false` before rollback if retaining the updated `bot.py` temporarily. The version bump deliberately invalidates old render cache manifests; do not edit the version marker back manually to reuse old outputs.

## Limitations

- This patch does not automatically redesign the oversized legal-text visual in the supplied teaser. It can block publishing based on a heuristic; the offending insert/caption placement still needs an editorial fix and a rerender.
- The final thought check relies on the saved clip transcript text/punctuation, not semantic understanding of the full video. Inspect ambiguous endings manually.
- An eight-second card is not sufficient on its own: QA also requires animation evidence, a completed final-thought record, and a successfully mixed local audio track.
- The target Windows 11/Python 3.11 run, live Gemini/TTS/YouTube APIs, and a full completion of the entire historical test suite have not been verified in this build environment. See `PHASE1_5_TEST_REPORT.md` for exact test results.
