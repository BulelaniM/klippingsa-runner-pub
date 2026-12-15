# KlippingSA Editorial Pro v7.3 — Phase 1 tooling patch

**Type:** overlay patch for the merged v7.2 project + v7.3 long-form zoom fix  
**Status:** opt-in diagnostic/planning tools; not a production Director release. The build was exercised under Python 3.13.5; Python 3.11 / Windows 11 must still be verified on the target machine.

## Included

- `style_fingerprint.py`: FFprobe/FFmpeg/OpenCV fingerprints, audio activity/loudness, style-distance comparison and optional contact sheet.
- `edl_schema.json`, `edl_contract.py`: EDL v1.0.0 schema and strict validation.
- `edl_normalize.py`: deterministic 40 ms word-boundary snapping when timings are supplied, whitelisted event types, spacing/duration budgets.
- `edl_author.py`: deterministic rule-based EDL proposal generation.
- `edl_example_short.json`, new focused tests and CLI commands.
- Draft Editing Style Guide, five format profiles, measured reference fingerprints, two recipe drafts and audit notes.

The bundled guide and profiles are drafts assembled from the attached Advanced AI Build Prompt, Plan V2 and measured reference videos. They are not copies of a separate existing style guide: that guide was not a standalone file in the supplied baseline archive.

## Before installing

1. Back up the entire Windows project folder. Keep a second copy of `bot.py` at minimum.
2. Confirm the project folder already contains the v7.2 release with the v7.3 overlay installed.
3. Extract `klippingsa_editorial_pro_v7_3_phase1_director_patch.zip` into a **development copy** of that merged project. Allow the patch's `bot.py` to replace the copied `bot.py`, and add the new files/folders. Do not extract over your only working installation.
4. Do not copy media, `config.json`, `.env`, `state.json`, caches, token files or credentials into this patch; none are included.
5. Run the commands below. Keep normal production runs unchanged while evaluating the new tools.

## Commands (Python 3.11 / PowerShell)

```powershell
python -m py_compile bot.py style_fingerprint.py edl_contract.py edl_normalize.py edl_author.py
python -m pytest -q test_edl_contract.py test_style_fingerprint.py test_phase1_cli.py test_longform_pacing.py test_longform_punch_in.py test_animated_end_card.py

python bot.py style-check "path\to\short.mp4" --profile "styles\shorts_energy_v1.json" --out "work\short_fingerprint.json" --contact-sheet "work\short_contact_sheet.jpg"
python bot.py style-check "path\to\landscape.mp4" --profile "styles\conversation_multicam_v1.json" --out "work\landscape_fingerprint.json"
python bot.py edl-check "edl_example_short.json"
python bot.py edl-check "edl_example_short.json" --normalize --out "work\edl_normalized.json"
```

`style-check` runs only when explicitly selected. Normal `python bot.py run` does not import the scanner through this CLI branch. The EDL checker can validate JSON and produce a separately normalized EDL; no render consumes that EDL in this phase.

## Rollback

Restore the backed-up `bot.py` and delete the additive `style_fingerprint.py`, `edl_schema.json`, `edl_contract.py`, `edl_normalize.py`, `edl_author.py`, `edl_example_short.json`, `test_phase1_cli.py`, `test_edl_contract.py`, `test_style_fingerprint.py`, `styles/`, `recipes/`, `EDITING_STYLE_GUIDE.md` and Phase 1 docs. `PIPELINE_VERSION` remains `7.3`, so the diagnostic-only patch does not request a render cache version change. Preserve all existing project `styles/` or `recipes/` folders before replacing them; merge rather than delete unrelated local files.

## Known limits

- The full historical suite is not claimed as passing. Only the specific test command result in `PHASE1_TEST_REPORT.md` is claimed.
- Live Gemini/Groq/OpenRouter, Azure/Kokoro, live YouTube, actual Windows configuration and external API behaviour were not tested.
- The full visual fingerprint for the 7:36 high-resolution long-form output did not complete within the available execution window. FFprobe and audio-only checks did complete, and the prior sampled render QA remains in place.
- The style distance is exploratory, not a professional-quality score. The scanner's visual-change count is sensitive to motion/lighting.
- Reference loudness is not copied. Output targets stay Shorts -12.5 LUFS ±1.5, long-form -14 LUFS ±1.0, true peak ≤ -1 dBTP.
