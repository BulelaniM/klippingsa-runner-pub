# Editorial Pro v5.1 — changelog

## Main changes

### End-cut repair
- Added `natural_clip_end()` with a cached FFmpeg `silencedetect` scan after each transcript boundary.
- Added configurable lead-in, post-roll, max tail, silence threshold and minimum silence duration.
- Caption rendering, punch-in timing and embedded-subtitle sampling now use the extended ending.
- Standalone hot clips are rejected when the transcript does not have a reliable complete-sentence boundary.
- Added tests for natural-pause handling and safe fallback tails.

### Five adaptive output tiers
1. Standalone hot clips: complete, high-value, independent moments; no artificial contradictory mashups.
2. Teaser montage: at least three complete transcript sentences, no generated voice-over, “COMING SOON” messaging, rendered-duration budgeting.
3. Existing context-led story edit: target at least 600 seconds when there is enough content; no filler is inserted to force runtime.
4. Extended compilation: additional unused/non-duplicate material only when enough duration is available.
5. Research documentary: requires multi-source coverage, sufficiently many moments, distinct source duration, explicit grounded research URLs and a validated narration outline.

### Render and upload
- Teaser segments use a tighter maximum audio tail; standalone hot clips retain the more generous normal tail.
- Hot clip selection reserves time for render lead-in and audio tail so the result remains safely below the 60-second short threshold.
- All eligible output files are rendered even when the daily YouTube upload quota is exhausted. Automatic uploading is limited to available slots; other files and reports are retained locally.
- Upload remains Private-only; no auto-publication is introduced.
- Long-form target helper retains a 10-minute planning goal when older local config still contains a smaller target.
- Documentary source reference IDs are validated against the URLs actually returned in the research dossier.
- Corrected the tier-3 label to describe the existing story edit without claiming a voice-over where the existing EDL only contains source clips/cards.

## Verification

- Syntax compilation passed.
- 30/30 credential-free automated tests passed after these changes.
- `natural_clip_end()` tested locally against sample MP4 audio at several points. Synthetic MP4 render/cache tests passed. Existing live source, TTS and YouTube OAuth integrations still require a run in the user's project environment.
