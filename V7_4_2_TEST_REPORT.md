# v7.4.2 focused verification report — rerender test correction

**Verification command:**

```text
python -m py_compile bot.py editorial_formats.py test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_bot_editorial_pro.py rerender_output.py test_rerender_output.py
python -m pytest -q test_plan_v2_quality_policy.py test_phase1_cli.py test_animated_end_card.py test_longform_pacing.py test_longform_punch_in.py test_edl_contract.py test_style_fingerprint.py test_bot_editorial_pro.py::EditorialProTests::test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used test_rerender_output.py
```

**Result:** 54 passed, 3 subtests passed in 21.37 seconds.

**Separate rerender tests:** 2 passed in 0.09 seconds.

## Failure diagnosis and correction

The Windows run's failed assertion was a test-fixture expectation error, not a runtime restoration bug. The test saved `prior_upload` while the original config value was false, then set `bot.CFG["upload"] = True` before calling the function. `rerender_saved_output()` captures the value at function entry, disables upload and join review while rendering, and restores those call-entry values in `finally`. The previous assertion compared against the value from before the test changed it.

The corrected test now:

- captures expected flag values immediately before invoking the function;
- verifies that both flags are false inside the render callback;
- verifies that the caller's call-entry values are restored afterward;
- includes a second test proving flag restoration if rendering raises an exception.

No runtime change was needed in `rerender_output.py`; its `try/finally` restoration was already present.

## Limits

- The focused test groups and Python compilation listed above passed in the development container.
- The user's Windows 11/Python 3.11 checkout still needs to re-run the same focused commands with the corrected test file.
- The full historical suite and fresh user-machine video renders remain separate validation steps; this is not evidence that the current teaser or long-form render has been repaired.
