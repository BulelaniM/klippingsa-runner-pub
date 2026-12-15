# Project continuation checkpoint — KlippingSA Editorial Pro v7.0 Phase 1

## User goal and environment
- Upgrade the existing SA Viral Bot / Editorial Pro in three separately testable phases. Windows 11, Python 3.11, CPU only, FFmpeg 9.x, yt-dlp + Deno, Pillow, optional OpenCV, Gemini structured JSON, existing TTS routes; no venv. Keep the five editorial tiers, parallel rendering, caching/resume, PRIVATE-only upload policy, and research/scriptwriting unchanged.
- User requested more visual editing and automatic pull-up images for persons/things mentioned, including less-famous public people whose imagery is not in Wikipedia. They asked to continue from checkpoints rather than restart. Do not ask routine questions.
- Windows project path: `C:\Users\Bulel\sa_viral_bot`. This development workspace is `/mnt/data/klippingsa_v7_phase1_work/`; user PC is not directly accessible.

## Current state: Phase 1 implementation updated and tested in development
Files: `bot.py`, byte-identical `bot_editorial_pro.py`, `edit_director.py`, `entity_assets.py`, `fx_library.py`, `edit_compiler.py`, `sfx_library.py`, `style.json`, `style_profile.py`, `test_edit_director.py`, `test_animated_end_card.py`, `test_bot_editorial_pro.py`, docs/manifest.

### Phase 1 features
- `PIPELINE_VERSION = "7.0"`.
- Edit Director is inserted between fixed EDL construction and render; one cached structured Gemini directive per output/format; directive time/word validation; max overlays and spacing restraint; no research, narration, source/clip selection, or EDL reordering changes.
- Transparent Pillow pull-up cards, lower thirds, chapter tags and quote cards with brand tokens in `style.json`.
- Placement is deterministic and face-aware; samples rendered output every 0.5 seconds, uses 10% face margin, honors Shorts right 14% and bottom 22% safe zones, protects the hook, limits two overlays at once, retries by dropping failed overlays, and retains the source render on failure.
- `python bot.py edit-preview` renders a 20-second synthetic demo plus contact sheet; `python bot.py people-missing` lists entities missing images.
- Existing Windows-safe `style_profile.py` is included, preserving animated/static end-card compatibility and explicit durations 1–10 seconds.

### Image sourcing update for user's request
- Source order: curated `assets/people/<name>.png`; exact identity-checked Wikipedia/Wikimedia with license and attribution; bounded public YouTube video search via existing yt-dlp; then nameplate.
- Video search accepts exact entity-name title matches, examines at most five results, downloads only an up-to-eight-second section, extracts at most four stills, chooses the sharpest suitable frame (face-based for persons), and caches the PNG plus metadata. It never invokes a browser or site login, and no cookies/access restriction bypasses are used.
- Private persons are never searched/pictured. A person marked `unknown` requires exact title matches across at least two independent public channels before a video still is accepted; otherwise the nameplate fallback is used. For other entity types, an exact-name title match is required.
- OpenCV GrabCut attempts a transparent CPU cutout. It is heuristic, not model-based; a normal framed still is retained when the mask is poor. Person candidates without a detected face are skipped.
- Title/channel/source URL/license metadata is stored and appended to video description credits. If a source has no verified reuse license, the description marks that; attribution alone does not grant reuse rights.
- Config: `entity_video_search_enabled` defaults true; max results 5, video search timeout 10 s. Turn off with `"entity_video_search_enabled": false`. Search misses are cached for 24 hours.

## Testing status
- `python -m py_compile` passed for changed files.
- Python 3.11 `ast.parse(..., feature_version=(3,11))` passed for 11 changed Python files.
- Focused suite passed **84 tests in 23.903 seconds**.
- `test_edit_director.py` passed 18 tests, including a mocked yt-dlp public search/metadata/short-section download and real FFmpeg frame extraction/caching.
- `python bot.py edit-preview` passed in the workspace: synthetic preview rendered; all four overlays applied and contact sheet generated.
- `python bot.py people-missing` completed, empty history.
- Full `test_bot_editorial_pro` suite timed out in an earlier attempt during heavier FFmpeg tests, so it is not claimed passing in full.
- No live Gemini, Wikimedia, Azure TTS, YouTube lookup/download/upload, or real user footage testing was performed. Full Windows Python 3.11 verification remains pending.

## Next phases (do not silently jump ahead)
- Phase 2: actual Shorts FX compiler (punch-in/push/whip/freeze zoom/shake/flash/speed ramp/highlight box/kinetic text/stat/date/quote/emoji), synthesize or use CC0 SFX, speech-aware ducking, 0.3s silence before reveal, flash/SFX/effect budgets, expanded preview, FFmpeg synthetic test for each effect.
- Phase 3: long-form pattern interrupts 15–25s, chapter title transitions, J-cut/audio bridges, quote/timeline/date cards, measured -16 LUFS/-1.5 dBTP target, QA metrics for effects/minute, sampled face overlaps and SFX vs speech loudness.
- After each phase, make a runnable patch, run focused regressions, refresh this checkpoint, and clearly identify live integrations not tested.
