# KlippingSA v7.4.1 Shorts collision-gate fix

This is a small overlay for a development copy already running the v7.4.0 Plan V2 QA guards and the earlier Phase 1 tooling/profile files.

## What changed

When `qa_block_caption_text_collisions` is enabled for Shorts:

- visual QA uses full interval sampling instead of sparse keyframes;
- any reported multiple-text collision timestamp blocks approval, not just cases where the rate reaches 15%;
- timestamps appear in the QA failure message;
- pipeline version is now `7.4.1`.

This improves detection. It does **not** automatically remove an oversized legal-text graphic, repair a mid-thought ending, or create an outro.

## Apply safely

1. Back up the whole project folder and use a development copy.
2. Extract the patch ZIP over the existing v7.4.0 development copy. Do not replace `config.json` wholesale.
3. Run:

```powershell
python -m py_compile bot.py test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_bot_editorial_pro.py
python -m pytest -q test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used
python bot.py qa "out\20261013_1145_teaser.mp4" short
```

The final QA command is expected to return a non-zero exit code for the old teaser while its peak/collision defects remain. That is the intended gate behavior.

## For a proper render repair

The current video files do not contain enough source-plan information to decide which source insert to replace. Locate the matching `out\*_meta.json` and `out\*_edit_decision_list.json` for the 20261013_1145 teaser and upload those plan files (not `config.json`). The long-form requires a permitted local music track for the audio-carry rule before rerender.

## Rollback

Restore the backed-up `bot.py` and test/docs files. If you keep the new `bot.py`, do not manually revert the pipeline version: render/cache manifests must match the source version that produced them.
