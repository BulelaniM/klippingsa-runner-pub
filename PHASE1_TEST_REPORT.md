# Phase 1 focused test report

**Run date:** 14 October 2026  
**Command:**

```powershell
python -m py_compile bot.py style_fingerprint.py edl_contract.py edl_normalize.py edl_author.py test_edl_contract.py test_style_fingerprint.py test_phase1_cli.py
python -m pytest -q test_edl_contract.py test_style_fingerprint.py test_phase1_cli.py test_longform_pacing.py test_longform_punch_in.py test_animated_end_card.py
```

**Final result: PASS — 40 passed, 3 subtests passed in 29.72 seconds.**  
Python compilation also passed for all eight listed source/test files.

## Verified in this run

- EDL schema and contract validator tests.
- EDL normalizer tests, including timing/budget safeguards.
- Style fingerprint and profile scoring tests.
- CLI help exposes `style-check` and `edl-check` without downgrading `PIPELINE_VERSION`.
- EDL example validates.
- EDL `--normalize --out` writes valid JSON to a separate file; a regression test caught and then verified the fix for a literal escaped newline.
- Existing v7.3 `test_longform_pacing.py`, `test_longform_punch_in.py`, and `test_animated_end_card.py` regression tests.
- Real-video fingerprint: the supplied portrait reference returned style-distance 0.0 against its own measured profile; the teaser returned a numeric distance and a contact sheet.

## Not claimed

- The entire historical `pytest` suite was not run to completion.
- Full visual fingerprint of the current 7:36 long-form render did not finish within the available execution window. FFprobe and audio-only FFmpeg checks did complete.
- Live Gemini, Groq, OpenRouter, Azure/Kokoro, YouTube API, credentials, the user's live Windows config and full production workflow were not tested.
- Style-distance is a comparison heuristic, not a professional-quality score. Profile targets/tolerances remain draft.

The environment printed a spreadsheet-runtime warmup warning to stderr during Python startup; it did not alter the passing exit code or reported test result.
