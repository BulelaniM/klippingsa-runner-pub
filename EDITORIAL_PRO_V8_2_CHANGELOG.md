# Editorial Pro v8.2 — Change log

## New in this build

- Included the user-provided six-second KlippingSA intro at `assets/intro/KlippingSA_Intro.mp4`.
- Added optional long-form bumper insertion after the opening hook for all eligible `profile=long` outputs, including story, compilation, and research documentary. Short-form hot clips and teaser montage are unchanged.
- Added a dedicated FFmpeg intro normalization path: 1920×1080, 30 fps, Lanczos scaling, `yuv420p`, AAC stereo. If the configured intro is missing or fails conversion, the bumper is skipped and the content render continues.
- Introduced a consistent TikTok-inspired caption theme to source clips and documentary voice-over: larger bold type, thick black outline/shadow, safe-zone positioning, 2–4-word phrase chunks, and one-word-at-a-time gold highlight. Highlight timing is estimated within the original caption cue; it is not claimed to be true word-level forced alignment.
- Added configuration for caption style, font, sizes, margins, outline, shadow, highlight colour, and intro placement.
- Added render-plan signatures so a changed intro asset or caption style invalidates stale cached renders.
- Bumped `PIPELINE_VERSION` to `8.3`.

## Preserved

- Pixabay/Pexels stock-media ingestion and optional Real-ESRGAN integration.
- Parallel rendering, quality reports, source ledger, individual thumbnails, existing documentary tier, and private-only upload protection.

## Known limitations

- The provided intro is inserted after the first opening item by default (`long_intro_placement=after_hook`). This keeps the original content hook ahead of channel branding; set to `start` if the bumper should be the first frame.
- Caption highlight positions are evenly estimated by word length inside line-level transcript cues when word-level alignment is unavailable.
- The project has not been run against the user's live API credentials or YouTube account in this build environment.
