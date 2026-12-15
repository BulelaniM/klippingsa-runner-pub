# Editorial Pro v8.2 — KlippingSA intro + TikTok-inspired captions

This bundle extends the v8.1/v8.2 pipeline while preserving parallel rendering, stock-media connectors, optional Real-ESRGAN, research documentary, thumbnail generation, QA reports, and Private-only YouTube uploads. Internal pipeline version is `8.3` so old cached renders are invalidated.

## Included features

- **KlippingSA intro:** included at `assets/intro/KlippingSA_Intro.mp4` (six seconds, 1920×1080, audio included). It is added to long-form story, compilation, and research-documentary outputs after the opening content item. Hot clips and teaser montages do not get the intro. If you prefer the logo bumper before the opening content, set `long_intro_placement` to `start`. Disable it with `long_intro_enabled: false`. Missing or failed intro conversion is logged and skipped, so the main story can still render.
- **TikTok-inspired subtitles across content:** source clips and narrated documentary segments use bold, high-contrast captions, thick black outlines, safe margins, compact phrase chunks and a moving gold word highlight. If source subtitles are detected, generated captions move to an alternate safe zone. The word highlight is estimated inside the transcript cue when precise word-level alignment is not available; do not assume this is perfect phoneme-level timing.
- **Cache safety:** render manifest signatures include the intro-file hash and caption style settings, preventing an old render from being silently reused after the intro or caption configuration changes.
- **Unchanged stock-media capabilities:** Pixabay/Pexels are still environment-key driven; Unsplash and X remain optional. AI upscaling remains opt-in and requires a separately installed Real-ESRGAN executable/model.

## Install on Windows

1. Stop the running bot. Back up `C:\Users\Bulel\sa_viral_bot` completely.
2. Extract the ZIP to a separate temporary folder first.
3. Copy the updated `bot.py`, `bot_editorial_pro.py`, `editorial_formats.py`, `editorial_vision.py`, `stock_media.py`, `media_ingestion.py`, `social_receipts.py`, `super_resolution.py`, `thumbnail_engine.py`, test files, requirements files, and the **entire `assets\intro\` folder** into `C:\Users\Bulel\sa_viral_bot`. Replace code files only after backup.
4. Keep your existing `config.json`, `upload.py`, OAuth files, state, cache and output folders. Merge new settings only when you want to override defaults. Never replace the live config with the example.
5. Install runtime packages and run checks from the project directory:

```bat
python -m pip install -r requirements-media.txt
python -m py_compile bot.py bot_editorial_pro.py editorial_formats.py editorial_vision.py stock_media.py media_ingestion.py social_receipts.py super_resolution.py thumbnail_engine.py test_bot_editorial_pro.py test_media_pipeline.py
python -m unittest -v test_media_pipeline.py
python bot.py doctor
```

The test suite for `test_bot_editorial_pro.py` contains video-rendering integration tests. On some environments, its visual-analysis test can keep the Python process alive after it has printed a completed summary; run that visual-analysis test separately if the suite appears to linger. Test commands should be run from only one bot project at a time.

Then run one production cycle:

```bat
python bot.py run
```

Check the story/compilation/documentary render, verify captions are readable and word highlights follow the speech closely enough, and confirm each YouTube upload is **Private** in Studio. You decide when to make a video public.

## Optional settings to merge into `config.json`

```json
{
  "long_intro_enabled": true,
  "long_intro_path": "assets/intro/KlippingSA_Intro.mp4",
  "long_intro_placement": "after_hook",
  "long_intro_max_seconds": 12.0,
  "caption_theme": "tiktok",
  "caption_font_name": "Arial",
  "caption_font_size_short": 78,
  "caption_font_size_long": 60,
  "caption_chunk_words_short": 4,
  "caption_chunk_words_long": 4,
  "caption_word_highlight": true,
  "caption_word_highlight_color": "yellow",
  "caption_outline_px": 5,
  "caption_shadow_px": 2,
  "caption_bottom_margin_short": 350,
  "caption_bottom_margin_long": 112
}
```

## Security and rights reminders

- Pixabay key is read from `PIXABAY_API_KEY`; never place the key in this config. Since a key was shared in chat, rotate it in Pixabay and set the replacement with `setx PIXABAY_API_KEY "NEW_KEY"`, then open a fresh Command Prompt.
- Stock footage and social receipts require their own terms, attribution and license review; stock B-roll is illustrative, not evidence of a specific event.
- `yt-dlp` ingestion requires `--rights-confirmed`; this does not bypass a platform's access controls.
- CRF 18, Lanczos, captions and an intro do not guarantee a claim-free video or restore missing source detail.
