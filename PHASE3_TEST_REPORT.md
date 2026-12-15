# Phase 3 test report (completed groups)

| Group | Result | Time |
|---|---:|---:|
| Phase 3 source timing / cut / motion / transitions | 48 passed, 3 subtests | 22.31 s |
| Phase 1/2 contracts, CLI, style fingerprint, QA policy | 66 passed | 12.21 s |
| Rerender / end card / QA / audio / natural edit regression | 23 passed | 4.99 s |
| Targeted integration methods in `test_bot_editorial_pro.py` | 5 passed | 0.08 s |
| **Sum of completed groups** | **142 passed, 3 subtests** | separately run |

`py_compile` passed for `bot.py`, `cut_scorer.py`, `short_reframe.py`, `transition_planner.py`, `longform_pacing.py`, `test_phase3_natural_motion.py`, `test_long_source_alignment.py` and `test_short_smart_reframe.py`.

A broad combined pytest invocation timed out after about 52% progress. It is explicitly not counted as passed. Full historical suite and Windows 11/Python 3.11 validation remain outstanding.
