# v7.0 Phase 1 — Development test report

## Passed

- Python compilation passed for both entry points, new modules, and tests.
- All changed Python files passed an AST grammar compatibility check using Python 3.11 feature grammar.
- Combined focused suite: **84 tests passed in 23.903 seconds**. This includes the new bounded public-video extraction tests plus prior directive, randomized face/safe-zone placement, FFmpeg render, audio, model fallback, transition, saved-plan rerender, music-bed, Shorts reframe, QA, and end-card tests.
- `test_edit_director.py`: **18 tests passed**, including mocked yt-dlp search/detail/short-section download with real FFmpeg frame extraction and image caching; exact-name source matching; unknown-person multi-channel verification; and separate source-video credit output.
- The actual local `python bot.py edit-preview` command rendered `out/edit_preview/edit_preview_20s.mp4`; FFmpeg overlay QA applied all four sample overlays and produced `edit_preview_contact_sheet.png`.
- The actual local `python bot.py people-missing` command completed without network calls when the history file was empty.
- A real synthetic FFmpeg overlay render retained video/audio streams and planned duration.
- Randomized placement tests confirmed that approved placements avoid sampled faces plus 10% margin, obey Shorts safe zones, and skip overlays when the detector is unavailable.
- All ten synthesized SFX assets generated offline with FFmpeg; they are not mixed into the output in Phase 1.
- Five targeted bot integration tests passed in the preceding validation run. No upload was attempted.

## Not tested / not claimed

- The new public-video fallback was exercised through a mocked yt-dlp metadata/section download and real FFmpeg synthetic footage. **No live YouTube search, actual video download, or real online person's cutout was performed here.**
- No live Gemini API call, Wikimedia lookup, Azure TTS request, or YouTube upload was performed.
- No real user footage was rendered or reviewed in this environment.
- The full legacy `test_bot_editorial_pro` suite was previously attempted but timed out during heavier FFmpeg integration tests. This is not claimed as passing in full.
- Development tests ran under Python 3.13 in the container; changed Python files passed Python 3.11 grammar parsing, but a full test run is still needed on the user's Windows 11/Python 3.11 PC.
