# Review of the supplied story and teaser — 12 October 2026

## Files inspected

- `20261012_1052_story.mp4`: 452.721 seconds; H.264; 1920×1080; 30 fps; AAC stereo.
- `20261012_1052_teaser(1).mp4`: 48.287 seconds; H.264; 1080×1920; 30 fps; AAC stereo.

The review used metadata, an evenly spaced visual contact sheet (story: every 10 seconds; teaser: every 3 seconds), and full-track FFmpeg loudness/silence measurement. This is a structured sampled inspection, not a claim that every frame was manually reviewed like a human editor sitting through both complete videos.

## My ratings

- Story edit: **5.5/10 overall**. The source's podcast multi-camera coverage and progression are useful; the visual material is real and the guest changes are generally trackable. The edit still relies heavily on the original podcast's own visual language and long continuous source moments. That leaves room for better generated captions, purposeful emphasis, restrained contextual sound and more distinct editorial commentary. Copyright/monetization risk from reusing source footage remains a separate issue from presentation quality.
- Teaser: **4/10 overall**. It has relevant close-ups and enough material to preview a longer episode, but at the moment it feels closer to a sequence of cuts than a deliberately constructed promise. The `FULL HIGHLIGHTS COMING SOON` overlay near the end is generic, and the repeated teaser wording does not add information. The teaser should open directly on its strongest complete statement, use three or four distinct highlights with readable generated captions, and resolve with one small end label.

## Technical observations

- Story integrated loudness measured about **−14.2 LUFS**, with measured peak about **−1.2 dBFS**.
- Teaser integrated loudness measured about **−14.2 LUFS**, with measured peak about **−1.5 dBFS**.
- The FFmpeg silence scan did not report any single interval of at least one second below −42 dBFS in either supplied file. This does not prove that every moment has useful dialogue; a segment may still be editorially weak even when sound is present.

## Implemented for v7

1. Phrase-sized generated captions; if source-burned captions are likely, generated text moves to the top safe zone instead of being silently suppressed.
2. A single `FULL CONVERSATION SOON` end label during the final tail of the teaser. No opening `COMING SOON` overlay. Teaser selection is capped at four moments with a 45-second target.
3. A brief buffering/progress graphic and quiet, locally generated two-note sound effect when the selected moment's transcript/summary text indicates a mix-up or confusion.
4. Original text-meme PNG overlays (`WAIT. WHAT?`, `PLOT TWIST`, `SIDE EYE`, `I CAN'T...`) instead of the default smiley-face art. No third-party meme footage is inserted automatically.
5. CRF 18 H.264 output, `yuv420p`, Lanczos scaling in the main clip/thumbnail paths and downloads allowed up to 1080p.
6. The existing tier-5 researched documentary is retained and its writing prompt strengthens original context, chronology and interpretation.

## Important limitation

Captions, overlays, SFX, reframing and a loading animation do **not** guarantee avoidance of copyright claims or monetization rejection. The story output still uses copyrighted source material if you do not have permission. Use only the amount of footage needed for commentary, ensure the documentary contributes original research and analysis, use licensed or permissioned B-roll where helpful, and understand that linking to a source does not grant reuse rights.
