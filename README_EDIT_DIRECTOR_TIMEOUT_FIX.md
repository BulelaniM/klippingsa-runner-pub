# KlippingSA Edit Director — timeout loop fix (development overlay)

## What this fixes

The prior `edit_compiler.overlay_events()` runs FFmpeg with `timeout=max(120, duration*2.5)`. Its generic exception handler catches `subprocess.TimeoutExpired`, removes the last visual from the filter graph, and reruns the entire render. With a 43.13-second teaser, the budget is 120 seconds, matching the repeated ~2m26s log pattern after setup. Since the timeout concerns the combined graph, dropping the last visual is not a valid diagnosis and can repeat once per visual.

This overlay:

- uses a bounded event-aware timeout: `max(300s, min(1800s, duration*3 + 8s per prepared visual))`;
- treats `TimeoutExpired` separately from ordinary FFmpeg/filter failures;
- on timeout, removes the temporary output and immediately returns `status=fallback`, with the original source render preserved unchanged;
- records all prepared events as skipped due to a whole-pass timeout and emits a clear non-looping log line;
- preserves existing drop-and-retry behavior for non-timeout render errors, where dropping a particular failing event may still help.

## Important behavior

On a timeout, the Edit Director graphics/motion effects for that output will not be applied. The base source render is preserved so the outer pipeline can continue and complete its normal finalization/QA path if supported by the current pipeline. QA must still decide whether that output is acceptable; do not disable QA or upload it automatically.

This change does not fix the reason FFmpeg is slow. It prevents the known repeated full-render timeout loop and gives one longer bounded attempt before falling back. If it still times out, diagnose resource pressure/filter complexity and consider rendering effect groups separately or reducing heavy full-frame transforms.

## Installation

Use a backed-up development copy only. Do not replace `config.json`, `.env`, `state.json`, the working output videos, or credentials. Copy the provided `edit_compiler.py` to the development copy after checking that its other local customizations match the current file. Copy `test_edit_compiler_timeout.py` alongside the existing tests.

## Validation

Run:

```powershell
python -m py_compile edit_compiler.py test_edit_compiler_timeout.py
python -m pytest -q test_edit_compiler_timeout.py test_edit_director.py
```

`test_edit_director.py` is from the existing project suite. A full historical test suite has not been claimed here. Keep uploads disabled. A timed-out overlay result is a fallback, not a successful visual-effects pass.
