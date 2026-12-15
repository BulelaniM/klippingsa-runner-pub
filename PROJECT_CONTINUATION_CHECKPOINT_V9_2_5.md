# KlippingSA Editorial Pro continuation checkpoint — v9.2.5

## Current project state
- Windows project path: `C:\Users\Bulel\sa_viral_bot`
- Python 3.11 system-wide; user explicitly does not want a virtual environment.
- Do not ask routine permission for normal, reversible project edits; avoid replacing local config or credential files.
- Do not publish automatically. Private-only policy is preserved. Keep uploads disabled for test renders.
- Research/discovery and scriptwriting must remain unchanged; work is focused on video editing quality.
- `bot.py` and `bot_editorial_pro.py` are byte-identical in this patch.

## Existing confirmed progress
- v9.2.2 transition-quality patch: opt-in chapter pause and contiguous-source join handling.
- Gemini 503 fallback hotfix: a model that returns 503 is temporarily cooled down before trying the next model.
- v9.2.3 audio seek fix: smooth clip-seek path preserves source audio; near-silent renders are critical QA failures.
- v9.2.4 animated long-form end card / subscribe animation. User's working `style_profile.py` changes for Windows filter escaping and a static fallback have been merged into the included style_profile.py.
- User reported local tests for the v9.2.4 style-profile compatibility fix passed.

## v9.2.5 addition
Smart Shorts reframing: sparse repeated face detections yield a smoothed, speed-limited FFmpeg crop track for Shorts. Long-form crops are unchanged. Low-confidence tracking falls back to static face-aware/center crop. Uses current optional OpenCV/NumPy detection; no additional package installation is required.

## Tests run in development workspace
- `py_compile` for bot entry points, editorial_vision, short_reframe, style_profile and the updated tests: passed.
- `test_short_smart_reframe`: 5 passed, including an actual FFmpeg render to vertical 360x640.
- `test_animated_end_card`: 6 passed, including animated video/audio output, Windows filter path escaping, static fallback and long-form-only insertion.
- `test_model_fallback_503`, `test_cut_audio_regression`, `test_rerender_output`: 5 passed.
- Selected bot integration tests for tracked crop, private upload policy and master audio: 3 passed.
- Full `test_bot_editorial_pro` was attempted but timed out during a later, long FFmpeg caption-render test; do not claim the full suite passed.
- No production video or live Gemini request was run for this patch.

## Next actions
1. Install the patch on the user's Windows PC after backing up the files.
2. Run syntax, smart-reframe, end-card, audio/model/rerender tests and the three targeted bot integration tests.
3. Inspect saved metadata to find a short output ID, then rerender that saved output with uploads forced off using `python rerender_output.py <stamp> <short_output_id>`. This reuses the saved plan and does not rerun research/Gemini.
4. Review actual vertical framing: whether the face stays in frame, the crop movement is smooth, and it falls back appropriately on missed detections. Adjust based on actual footage before claiming the feature verified on Windows.
5. After Shorts framing is accepted, perform final quality validation (audio continuity, captions, transitions, 9:16 crop, private-only safeguards).
