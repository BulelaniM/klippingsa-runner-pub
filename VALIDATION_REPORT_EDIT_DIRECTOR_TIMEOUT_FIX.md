# Validation Report — Edit Director Timeout Loop Fix

## Root cause

The previous code used `timeout=max(120, duration*2.5)` for the complete FFmpeg overlay graph. It caught `subprocess.TimeoutExpired` in a generic exception handler, removed the last visual from `prepared`, and rendered the entire graph again. For a 43.13-second teaser, the timeout is 120 seconds. The user's logs repeated at roughly 146-second intervals, matching the timeout plus setup/processing overhead.

A whole-graph timeout does not identify which event is faulty. Dropping one visual and rerunning the entire graph can repeat many times and progressively remove effects without fixing the cause.

## Change

- Uses a bounded time budget: `max(300 seconds, min(1800 seconds, duration * 3 + 8 seconds per prepared visual))`.
- Handles `subprocess.TimeoutExpired` before generic exceptions.
- On timeout, removes only the temporary overlay file, returns `status=fallback`, marks the prepared events as skipped due to a whole-pass timeout, and does not retry or mutate the source render.
- Retains existing drop-and-retry behavior for non-timeout FFmpeg errors.
- Includes an installer that makes a timestamped backup, validates exact source anchors before writing, compiles the resulting file, and restores the backup automatically if installation fails.

## Tests run

- `python -m py_compile edit_compiler.py test_edit_compiler_timeout.py` — passed.
- `python -m pytest -q test_edit_compiler_timeout.py` — **2 passed**.
- In a test copy of the supplied v7.2 baseline with the patched `edit_compiler.py`: `python -m pytest -q test_edit_compiler_timeout.py test_edit_director.py` — **21 passed**.

These are focused tests in the build container, not a run against the user's Windows working copy. A Windows validation run is still required.

## Operational notes

The patch prevents the repeated timeout retry loop. It does not guarantee the expensive overlay graph will finish. If the extended pass also times out, the compiler returns fallback and leaves the source render unchanged for the caller to finalize/QA if the surrounding pipeline supports that path. Overlays may therefore be absent on that output; QA and visual review still determine acceptance.
