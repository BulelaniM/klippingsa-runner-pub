# Editorial Pro v8.2 — Intro bumper, TikTok-style captions, stock B-roll and quality validation

This version builds on the v7 codebase. It retains FFmpeg as the production renderer, parallel video renders, documentary generation, QA reports, and Private-only YouTube uploads.

## What's new

- **Per-output thumbnails:** each eligible long-form output receives a distinct 1280x720 split-frame thumbnail built from two different source moments where available. Headline text is limited to four words and uses a clean lower title band, reducing the oversized three-line text shown in the supplied example. Thumbnail metadata reports layout and dimensions.

- **Pixabay API:** searches photos and videos through the official API; queries are cached for 24 hours, downloads use provider domains only, and creator/source/license metadata is kept in sidecar JSON. Search/download volume is intentionally limited rather than bulk-scraping the catalog.
- **Optional Pexels API:** set `PEXELS_API_KEY`; video and photo searches use the documented API endpoints. Description credits include a Pexels link and the contributor/source when used.
- **Optional Unsplash API adapter:** set `UNSPLASH_ACCESS_KEY` and explicitly add `unsplash` to `stock_providers` only after reviewing the current API guidelines and confirming the automated use is permitted. It is intentionally excluded from the default provider list.
- **Documentary B-roll:** when a research documentary qualifies and stock API keys are present, the bot downloads a small set of checked, relevant illustrative assets. Assets are not described as footage of the specific event. Credits and references are appended to the documentary description and source ledger.
- **Smart ingestion:** downloaded videos are probed for dimensions, frame rate, duration, video/audio streams and full decode integrity. Low-frame-rate, low-resolution and corrupt media are rejected. Photos are image-validated when Pillow is installed.
- **X public-post receipts:** optional X API v2 lookup/recent-search support creates transparent, attributed source cards, not fake screenshots of the X interface. Requires `X_BEARER_TOKEN` and access to the required X API endpoints. `x_receipts_enabled` is `false` by default; enable it only after verifying API access and current developer/content terms.
- **Social/video URL inspection:** `inspect-url` uses yt-dlp metadata only. `ingest-url` requires explicit `--rights-confirmed` before downloading, then validates the output. It does not remove watermarks or bypass platform controls.
- **AI super-resolution:** optional Real-ESRGAN NCNN/Vulkan executable support for stills and video frames. No binary or model is bundled. Upscaling can take significant CPU/GPU and disk resources and may create artifacts; it cannot restore detail that was never in the source.
- **Encoder quality:** CRF 18, H.264 High profile, `yuv420p`, AAC stereo and fast-start MP4 output are preserved. Lanczos handles normal resizing. AI SR is separate and opt-in.

## Thumbnail quality (v8.2)

Long-form outputs get a separate 1280x720 thumbnail. When the edit contains two distinct source moments, the engine composes a split-frame layout with a restrained lower title band, a maximum four-word headline and one accent colour. Each image gets a JSON sidecar describing the chosen headline, layout and dimensions. The selection step rewards visible, sufficiently large faces and penalizes text-dense social UI frames. This addresses the former behavior of reusing one thumbnail for all outputs and covering most of the frame with oversized text.

The design is deterministic, not a semantic AI guarantee: frame/headline relevance still depends on the selected source moments. UI and face signals are heuristics and can be wrong. The source-frame choice is strongest when the EDL contains distinct clips from different sources.


## Long-form brand intro and TikTok-style captions (v8.2)

The bundle includes `assets/intro/KlippingSA_Intro.mp4`. By default it is inserted **after the opening content hook** for long-form outputs (story, compilation, research documentary). Shorts and teasers do not use the intro. To put the intro at the very beginning instead, set `long_intro_placement` to `start`. To disable it, set `long_intro_enabled` to `false`. The code normalizes the bumper to 1920×1080/30 fps and AAC stereo for clean concatenation.

All content clips and documentary voice-over use the same TikTok-inspired subtitle theme: bold, outlined captions, short phrase chunks, and a gold word highlight that advances through the phrase. Existing embedded subtitles trigger alternate safe-zone placement where detected. The word highlight is estimated from the supplied caption cue duration; the system uses true word timings only when the source transcript provider supplies them. This is a stylistic treatment, not a guarantee of precise forced alignment.

Merge these keys into your existing `config.json` if you want to customize the defaults: `long_intro_enabled`, `long_intro_path`, `long_intro_placement`, `caption_theme`, `caption_font_name`, `caption_font_size_short`, `caption_font_size_long`, `caption_chunk_words_short`, `caption_chunk_words_long`, `caption_word_highlight`, `caption_word_highlight_color`, `caption_outline_px`, `caption_shadow_px`, `caption_bottom_margin_short`, and `caption_bottom_margin_long`. Do not replace your whole `config.json`.

## IMPORTANT: rotate the Pixabay key before using it

The Pixabay API key was pasted into a chat. For safety, regenerate/revoke that key in your Pixabay account and use the replacement only on your own PC. **Do not paste it into `config.json`, Python files, screenshots, or this conversation.** This code reads secrets from environment variables and does not log or save their values.

Open a new Windows Command Prompt after running `setx`:

```bat
setx PIXABAY_API_KEY "PASTE_YOUR_NEW_PIXABAY_KEY_HERE"
```

Optional Pexels provider:

```bat
setx PEXELS_API_KEY "YOUR_PEXELS_API_KEY"
setx UNSPLASH_ACCESS_KEY "YOUR_UNSPLASH_ACCESS_KEY"
setx X_BEARER_TOKEN "YOUR_X_API_V2_BEARER_TOKEN"
```

Close that terminal and open a fresh one after `setx`, then go to `C:\Users\Bulel\sa_viral_bot`. For a temporary variable in the current Command Prompt only, use `set PIXABAY_API_KEY=...` (avoid keeping the secret in shell history). If a provider is not configured, that provider is simply skipped.

## Merge configuration

Do **not** replace your existing `config.json`. Merge these keys from `config.editorial_pro_v8_2.example.json` only where useful:

- `stock_media_enabled`, `stock_broll_enabled`, `stock_providers`, `stock_broll_max_assets`
- `stock_min_width`, `stock_min_height`, `stock_min_fps`, `stock_max_asset_mb`
- `stock_ingestion_queries`, `stock_ingestion_interval_minutes`, `stock_ingestion_items_per_query`
- `x_receipts_enabled`, `x_receipts_max_per_documentary`
- `ai_upscale_enabled`, `ai_upscale_stock_assets`, `realesrgan_executable`, `realesrgan_model`, `realesrgan_scale`
- `encoder_crf`, `encoder_preset`, `encoder_pixel_format`, `thumbnail_max_words`

The built-in defaults are conservative. Stock API calls occur for the documentary tier only; set `stock_broll_enabled` to `false` if you want to disable automatic B-roll entirely. Automatic stock providers default to Pixabay and Pexels. To explicitly opt in to Unsplash after reviewing current API guidance, add `"unsplash"` to `stock_providers`; this is intentionally not the default for an automated pipeline.

## Commands

From `C:\Users\Bulel\sa_viral_bot`:

```bat
python -m pip install -r requirements-media.txt
python -m py_compile bot.py bot_editorial_pro.py editorial_formats.py editorial_vision.py stock_media.py media_ingestion.py social_receipts.py super_resolution.py thumbnail_engine.py test_bot_editorial_pro.py test_media_pipeline.py
python -m unittest -v test_bot_editorial_pro.py test_media_pipeline.py
python bot.py doctor
```

See `VIDEO_REFERENCE_REVIEW.md` for the review of the provided Ghost Hlubi reference and thumbnail.

Search for video B-roll without downloading:

```bat
python bot.py stock-search "podcast studio microphone" video
python bot.py stock-search "Johannesburg skyline" photo
```

Download a small batch of stock footage and validate it:

```bat
python bot.py stock-ingest "podcast studio microphone" video 2
python bot.py stock-ingest "Johannesburg skyline" photo 2
```

Run the optional stock ingestion watcher (Ctrl+C to stop). The example queries are configured in `config.json` only if you chose to merge them:

```bat
python bot.py stock-watch
```

Inspect a social video link without downloading its video:

```bat
python bot.py inspect-url "https://example.com/your-source-url"
```

Only if you own the content or have explicit permission/license to reuse it, download a source and validate it:

```bat
python bot.py ingest-url "https://example.com/your-source-url" --rights-confirmed
```

Optional X receipts, requiring the X API v2 Bearer Token and corresponding API plan access:

```bat
python bot.py x-receipt "https://x.com/username/status/1234567890123456789"
python bot.py x-search "topic words"
```

X receipt cards preserve the author's statement and attribution; they do not verify its truth. Do not use the mere presence of a public post as proof of the claim, and verify current X content/republication rules.

### Real-ESRGAN setup

Download the official portable Real-ESRGAN NCNN/Vulkan release from the official GitHub project/release page, review the release/model terms, and place `realesrgan-ncnn-vulkan.exe` in the project root or configure `realesrgan_executable` to its full path. The project does not bundle the executable or model.

Run AI upscaling manually on a test copy first:

```bat
python bot.py upscale "out\input.mp4" "out\input_upscaled.mp4" 2
```

The number `2` is the upscale factor. For full-video upscale, every frame is extracted, processed and re-encoded. A multi-minute source may need tens of gigabytes of temporary space and substantial GPU time, especially for 4K output. Do not enable automatic asset upscaling until a short test looks good. For opt-in low-resolution documentary stock assets, set both `ai_upscale_enabled` and `ai_upscale_stock_assets` to `true`; only assets matching the source-size and duration checks are eligible.

## Optional X API

The official X API v2 supports single-post lookup and recent search, but access requires an approved developer app and relevant endpoint access. The code does not attempt to bypass an API access plan. If requests return 401/403, leave `x_receipts_enabled` false until access is resolved. The code does not scrape private accounts.

## Copyright, licensing and provenance

- An API result labelled free or licensed is not an automatic legal clearance for every use. Keep source URL, contributor, provider and terms references; verify model/property releases and any third-party rights before publication.
- Pixabay asks API users to cache requests for 24 hours and does not permit systematic mass downloads; this implementation uses a 24-hour query cache and small fetch batches.
- Pexels asks API users to link prominently to Pexels and credit photographers when possible; credit details are added to the description.
- Unsplash API guidelines currently emphasise non-automated, high-quality experiences, along with attribution and download-location requirements. Because this bot is automated, Unsplash is not queried by default; explicitly opt in only if your intended use meets the current guidelines or you receive confirmation from Unsplash.
- yt-dlp support varies by platform, account/access conditions and terms. A successful download does not establish permission. No code here removes watermarks or bypasses access controls.
- CRF 18 improves encoding quality but does not recover lost source detail, guarantee platform compression behavior, establish fair use, or prevent a copyright claim.
- Shotcut/Kdenlive/OpenShot are optional desktop NLEs; this bot uses FFmpeg for reliable unattended parallel rendering. The EDL and source ledger remain available as handoff records. GUI editors are not added as runtime dependencies because they would fragment unattended rendering and make concurrency less reliable.

## Rollback

Stop the bot, restore the v7 files from your backup and keep your own live `config.json`, OAuth credentials and state files. Do not delete source caches to try to fix a pipeline version mismatch.


### v8.2 thumbnail safeguard

Text-dense social/profile UI frames are excluded from the thumbnail candidate list whenever at least one non-UI alternative exists. If every available frame is UI-dominant, the bot logs a warning and falls back to the least-bad candidate rather than inventing a visual.
