# Editorial Pro v7.0 changelog

## Video-specific changes from v6.0

1. Replaced repeated teaser overlays with a single compact end-slate label on the last highlight. The first highlight is no longer covered by “COMING SOON”.
2. Added keyword-driven confusion/mix-up detection. Relevant clips can show an original buffering/progress gag for under two seconds with a locally generated, low-volume two-note sound.
3. Added original text-meme overlays for `WAIT. WHAT?`, `PLOT TWIST`, `SIDE EYE`, and `I CAN'T...`; active selection maps legacy emoji keys to these text PNGs, avoiding the prior smiley-face default.
4. Reworked generated captions into phrase-sized chunks and keeps generating them even when burned-in source captions are suspected. Those generated captions move to the upper safe zone to reduce direct overlap.
5. Increased encoder quality default to CRF 18, retained `yuv420p`, and bounded threads/preset for parallel performance. Main source scaling and thumbnails use Lanczos; downloads allow up to 1080p.
6. Retained and strengthened the researched documentary tier prompt rather than duplicating a tier already implemented in v6.
7. Added tests for confusion-triggered loading, end-slate placement, original meme assets, phrase captions, encoder settings and real FFmpeg render with the loading effect/SFX.
8. Pipeline version bumped to 7.0 to invalidate old versioned render metadata safely.

## Copyright and licensing

No change claims that overlays/captions avoid copyright claims. The story format continues to use source video. For more substantive transformation, use the sourced documentary tier with original research/narration, limit excerpts to what commentary requires, and use licensed/permissioned supporting imagery. The project intentionally does not strip watermarks or insert arbitrary third-party meme clips.

## Testing

Run the local regression suite using `python -m unittest -v test_bot_editorial_pro.py`. Full production with the user's external AI services and YouTube credentials is not asserted unless actually performed on their machine.
