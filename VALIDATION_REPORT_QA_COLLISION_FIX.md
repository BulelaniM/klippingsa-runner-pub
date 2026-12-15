# Validation report — v7.5.1 spatial caption/background overlap

## Local checks completed

- Python compilation passed for `bot.py`, `editorial_vision.py`, `test_plan_v2_quality_policy.py`, `test_bot_editorial_pro.py`, and `test_editorial_vision_collision.py`.
- Command:

  `python -m pytest -q -rs test_editorial_vision_collision.py test_plan_v2_quality_policy.py test_bot_editorial_pro.py -k 'not render_and_cache_reuse_with_local_fixture'`

- Result: **78 passed, 1 skipped, 1 deselected**. The skip was an existing test requiring a brand intro asset unavailable in the source bundle. The heavier `render_and_cache_reuse_with_local_fixture` test was deliberately deselected.
- The bundle omitted `editorial_formats.py` and `short_reframe.py`; those existing project dependencies were supplied from prior matching KlippingSA overlays for this isolated test run only. They are not included in this patch and are not being replaced.

## Review of supplied A/B evidence frames

The patched detector was run on the uploaded frame PNGs with the same OpenCV vision functions used by `editorial_vision.py`:

| Frame | Bright lower-frame bands | Broad saturated-text rows | Spatial overlap candidate |
|---|---:|---:|---|
| `motion_off_1_50s.png` | 0 | 0 | No |
| `motion_off_3_75s.png` | 2 | 0 | No |
| `motion_off_22_50s.png` | 3 | 0 | No |
| `motion_off_23_25s.png` | 3 | 0 | No |
| `motion_off_32_25s.png` | 1 | 5 | **Yes** |

This confirms the targeted heuristic catches the observed large saturated disclaimer/caption overlap and does not treat the other four sampled frames' bright content as a spatial overlap. It is still a heuristic, so monochrome or low-saturation background text must receive human review.

## Not yet verified

- Windows Python 3.11 test execution in the user's development copy.
- Fresh QA reports produced by v7.5.1 against both full A/B videos.
- Editing/removing the actual disclaimer insert in the saved plan. The submitted review ZIP did not contain the saved plan metadata or EDL.
- Full historical test suite and any upload flow; uploads remain disabled.
