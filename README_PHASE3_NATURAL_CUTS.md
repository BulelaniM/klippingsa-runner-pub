# KlippingSA Editorial Pro — Plan V2 Phase 3 overlay

**Version:** v7.5.0  
**Phase:** Natural Cuts and Motion Continuity  
**Delivery type:** overlay patch for the validated Phase 1 + Phase 2 workspace; not a standalone clean-room installer.

## Included changes

- Word/silence timestamp bounds and source-time conversion in `cut_scorer.py` and `bot.py`.
- Sentence-completeness rules that do not accept a trailing ellipsis as a sentence stop.
- Strict, opt-in boundary review mode: estimated timing or a cut through a detected word retains original cut timing and adds `boundary_review_required` plus diagnostics.
- Stabilized crop keyframes and optional smoothstep motion expression in `short_reframe.py`.
- Long-form semantic/face-evidence motion gate in `longform_pacing.py`.
- New unit tests, updated version assertions, config example, build report, and SHA-256 manifest.

## Safety / compatibility

The new config keys default to `false` or conservative values in `bot.py`. Do not enable Phase 3 flags in the working production config during first validation. The feature-off branch retains the earlier behavior, including the earlier explicit opt-in for legacy timer-pattern interrupts. The stricter zoom gate only runs when `phase3_motion_continuity_enabled` is true.

`PIPELINE_VERSION` is now `7.5.0` so cached plans/renders from v7.4.2 are not mistakenly reused under the new compiler/editing rules.

The Phase 2 StoryGraph/claim ledger/asset manifest/EDL contracts remain validation-only and are not connected to the default production render path by this patch.

## Install in Windows development copy

1. Back up the project folder. Use a development copy of the already Phase 2-validated tree.
2. Extract `klippingsa_plan_v2_phase3_natural_cuts_patch.zip` into that development copy, preserving relative paths. Do not replace `config.json`, `.env`, `state.json`, work/cache, output media or assets.
3. From the project root:

```powershell
python -m py_compile bot.py cut_scorer.py short_reframe.py transition_planner.py longform_pacing.py test_phase3_natural_motion.py test_long_source_alignment.py test_short_smart_reframe.py

python -m pytest -q test_phase3_natural_motion.py test_cut_scorer.py test_short_smart_reframe.py test_longform_pacing.py test_transition_quality.py test_long_source_alignment.py

python -m pytest -q test_plan_v2_contracts.py test_plan_v2_contracts_cli.py test_plan_v2_quality_policy.py test_phase1_cli.py test_edl_contract.py test_style_fingerprint.py

python -m pytest -q test_rerender_output.py test_animated_end_card.py test_final_quality_gate.py test_cut_audio_regression.py test_natural_editing_v9.py
```

Expected development-environment results were 48 passed plus 3 subtests for the first group (including timing/motion), 66 passed for Phase 1/2 contracts, 23 passed for the audio/render QA group, and 5 additional targeted `test_bot_editorial_pro.py` methods passed. Windows/Python 3.11 must confirm these results on the target environment.

4. Test the new feature flags in a development config by selectively merging values from `PHASE3_CONFIG_EXAMPLE.json`. Do not overwrite existing config keys wholesale. In particular, strict boundary mode can leave an item unchanged and mark it for manual review when true word timestamps are unavailable; inspect those diagnostics.
5. Render a representative fixture with Phase 3 flags off and compare to the current baseline; then test the motion/timing flags on in a separate development output. Keep YouTube upload disabled.

## Rollback

Restore the backed-up `bot.py`, `cut_scorer.py`, `short_reframe.py`, `transition_planner.py`, `longform_pacing.py` and the changed test files, remove `test_phase3_natural_motion.py` and this phase's documentation/config example, and restore the previous `PIPELINE_VERSION`. Restore your backup rather than hand-editing `config.json`.

## Limitations

- This phase has no fresh full-length user-source render attached to the development environment. A synthetic FFmpeg crop render is covered by a test, but visual quality on the user's own story must be reviewed after Windows validation.
- Face detection estimates a face box; it does not identify a person. `face_cue_verified` and the semantic reason are gates that must be supplied by the already-existing trusted planner/vision logic, not invented from a face box alone.
- Strict boundary flags mark manual review; they do not by themselves perform a manual review or prove that all source speech is cut perfectly.
- The combined very broad pytest command timed out at around 52% in this environment. Completed subgroups are recorded separately; no claim is made that the complete historical suite passed.
