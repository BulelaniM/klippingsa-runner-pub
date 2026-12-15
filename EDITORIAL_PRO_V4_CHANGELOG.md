# Editorial Pro v4 — implementation notes

## Added or strengthened

- Integrated `editorial_vision.py` as an optional companion module.
- Fast keyframe-scan and fuller fixed-interval scan modes.
- Scene-boundary estimates with timestamps.
- Potential duplicate-shot pairs based on perceptual hashing and color histograms.
- Haar cascade face detection signals for crop framing and thumbnail composition.
- Subtitle/lower-third text-band heuristics; duplicate script captions can be suppressed when embedded subtitle-like text appears repeatedly in the source segment.
- Contact sheet output and machine-readable visual QA reports.
- Final loudness pass targeting configurable integrated LUFS and true peak, with re-probing and media decode validation.
- Extended technical QA with loudness, peak, LRA, near-silence and visual metrics.
- Source ledger and richer edit decision list for traceability.
- Lower-resolution blur background workflow for performance.
- Render-cache verification using pipeline version, streams, duration, audio-master state and SHA-256 content hash.
- CSV quality history migration and expanded automated tests.
- Updated workflow documentation to reflect Private-only uploads and manual publication.

## Validation executed

- `python -m py_compile bot_editorial_pro.py editorial_vision.py test_bot_editorial_pro.py`: passed.
- `python -m unittest -v test_bot_editorial_pro.py`: 20 tests passed.
- Local synthetic render: audio-master pass; stream/duration/hash manifest checks passed; cache reuse worked; altered cached bytes were rejected and rebuilt.
- Sample clip cut smoke test: completed successfully with face detection and source subtitle suppression features available.
- Supplied sample analysis: keyframe visual analysis and audio measurement completed, with reports and contact sheets emitted.

## Heuristic limitations

- Keyframe mode may miss scene changes that occur between encoded keyframes; full mode is slower but samples at a regular time interval.
- Similar frame appearance is not proof of duplicate footage or editorial redundancy. Interviews often use the same camera angle repeatedly.
- Text-band detection may label title cards, lower-thirds or original captions as subtitles. It is designed as a signal, not a semantic classifier.
- Face detection can miss profiles, occlusions, small faces and non-frontal people. It can also produce false positives; crop fallback is required.
- Loudness normalization adjusts measured levels but cannot fix poor source recording, clipping already present in source material, bad narration or poor editorial mixing by itself.

## Not verified

No live run against external discovery APIs, LLM/TTS accounts, the project's uploader, OAuth credentials or the user's YouTube channel was performed in this environment. Do not infer successful real-world upload from local tests alone.
