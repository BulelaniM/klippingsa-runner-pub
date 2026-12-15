# Editorial Pro v8.1 — changelog

## Core integration
- Bumped pipeline version to 8.1 for thumbnail plan/cache changes. Automatic stock provider defaults are Pixabay and Pexels; Unsplash adapter remains opt-in due current API-guideline fit for automated use.
- Added `thumbnail_engine.py`: distinct per-long-form-output 1280x720 split-frame thumbnails when two sources are available, a max-four-word headline, constrained lower title band, restrained one-accent typography, and JSON metadata. `upload_stamp` now uses each output’s own thumbnail path.
- Pipeline version updated to 8.0 to invalidate old versioned render plans.
- Added `stock_media.py`: Pixabay image/video API, optional Pexels photo/video API, optional Unsplash photo API (not enabled by default for automated use), 24-hour cached API result metadata, allow-listed HTTPS media downloads, asset sidecars and creator/source/license provenance.
- Automatically queries a small set of topic/chapter terms and adds relevant, explicitly labelled illustrative stock footage to qualifying research-documentary beats. Provider and creator credits are appended to descriptions, and local assets appear in the source ledger.
- Added `media_ingestion.py`: ffprobe media inspection, full FFmpeg decode checks, resolution/frame-rate filtering, yt-dlp metadata-only URL inspection and rights-confirmed source downloads.
- Added `super_resolution.py`: optional Real-ESRGAN NCNN/Vulkan image and full-video frame processing. No executable/model is bundled or enabled by default.
- Added `social_receipts.py`: optional X API v2 single-post lookup and recent search, attributed PNG cards and source metadata; documentary use is opt-in.
- Added CLI commands: `stock-search`, `stock-ingest`, `stock-watch`, `inspect-url`, `ingest-url --rights-confirmed`, `x-receipt`, `x-search`, and `upscale`.
- Added environment-only API secrets for `PIXABAY_API_KEY`, `PEXELS_API_KEY`, `UNSPLASH_ACCESS_KEY`, and `X_BEARER_TOKEN`; values are not written to configuration or logged.
- Encoded outputs use H.264 High profile, CRF 18 by default, `yuv420p`, AAC stereo and fast-start MP4.
- Private-only upload policy and concurrent output rendering are preserved.

## Deliberate limitations
- Thumbnail frame selection is source-based and automatic; the thumbnail layout is improved but does not yet use a vision-language model to verify every title/frame pairing.
- Stock B-roll is used in the research documentary tier only and labelled as illustrative; no stock asset is represented as actual footage of the specific event.
- X receipts are attributed statement cards, not fact checks. X access depends on current API endpoint eligibility and token permissions.
- Social media downloads require explicit rights confirmation; no watermark removal or access-control bypass was added.
- AI SR is optional and can be slow; standard Lanczos resizing remains fallback.
- Official stock provider keys were not available in this build environment, so live provider calls were not performed. Provider code was tested using mocks.
