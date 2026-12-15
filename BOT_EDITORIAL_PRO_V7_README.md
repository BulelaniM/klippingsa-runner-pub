# Editorial Pro v7.0 — story, teaser and documentary improvements

## What changed

- **Teaser design:** removes the giant opening “COMING SOON” label and the duplicate closing “FULL HIGHLIGHTS COMING SOON” overlay. The teaser is limited to at most four complete highlights and aims for 45 seconds or less. It lets the moments sell themselves and applies one compact `FULL CONVERSATION SOON` label during the final tail only.
- **Context-triggered loading gag:** language suggesting confusion, a mix-up, a misheard statement, a wrong name or a misunderstanding can select a short `BUFFERING...` progress effect. It uses an original locally generated two-tone sound effect at low volume. The effect is only triggered by transcript/summary cues; it is not added randomly to every clip.
- **Original meme-style PNGs:** generic face-emoji assets are replaced in active selection with original text badges such as `WAIT. WHAT?`, `PLOT TWIST`, `SIDE EYE`, and `I CAN'T...`. They are generated locally with Pillow. No third-party meme video is downloaded or cut into the footage.
- **Generated captions:** caption cues can split into readable phrase-sized chunks. If the visual subtitle heuristic detects source-burned subtitles, generated captions are still rendered but moved to a top-safe zone rather than silently suppressed.
- **Output quality:** H.264 encoding defaults to CRF 18, `yuv420p`, and a bounded `veryfast` preset to balance quality with your concurrent render workload. Scaling uses Lanczos where the main clip and thumbnail filters support it, and source downloads can use up to 1080p instead of an artificial 720p ceiling.
- **Documentary tier:** the existing researched-documentary output remains tier 5; its writing instruction now explicitly calls for original chronology, explanation, competing interpretations and implications rather than a stitched compilation. It still skips when the research/source threshold is not met.
- **Private upload policy and concurrency:** preserved. Uploads remain forced Private, the bot never auto-publishes publicly, and tiers render concurrently within one bot process.

## Important copyright note

Subtitles, overlays, sound effects, reframing and a loading gag do **not** guarantee protection from copyright claims or make a video automatically transformative. The story tier still includes source footage. For stronger originality, the documentary tier adds researched narrative and context; prefer licensed or permissioned B-roll, cite sources, and avoid using clips beyond what is necessary for commentary. Source links are traceability, not reuse permission. This version does not attempt to remove watermarks or bypass platform restrictions.

## Install on Windows

Project path: `C:\Users\Bulel\sa_viral_bot`.

1. Stop the bot and back up the whole project, including `config.json`, `upload.py`, credentials, `state.json`, `work`, `cache` and `out`.
2. Extract this bundle into a new folder first. Copy `bot.py`, `editorial_formats.py`, `editorial_vision.py`, and `test_bot_editorial_pro.py` into the working project. A same-content `bot_editorial_pro.py` copy is provided for older launch scripts, but the supported command remains `python bot.py ...`.
3. Keep the existing `config.json`, `upload.py`, OAuth credentials and state/output directories. Merge desired values from `config.editorial_pro_v7.example.json`; do not replace the live config wholesale.
4. Optional visual/meme dependencies:

   ```bat
   python -m pip install -r requirements-vision.txt
   ```

5. Validate:

   ```bat
   python -m py_compile bot.py editorial_formats.py editorial_vision.py test_bot_editorial_pro.py
   python -m unittest -v test_bot_editorial_pro.py
   python bot.py doctor
   ```

6. Run one cycle:

   ```bat
   python bot.py run
   ```

7. Inspect the story, teaser and QA reports. Verify the uploads are Private in YouTube Studio, then publish manually only when you choose.

## Runtime details

- Pipeline version is `7.0`, so prior versioned render manifests will not be silently reused.
- The custom buffering sound effect is generated locally at first use in `assets\sfx\buffering_chirp_v1.wav`.
- Original text-meme PNGs are generated locally in `assets\reactions\` when Pillow is installed. If Pillow is absent, text captions and the loading graphic still work; only PNG badges may be unavailable.
- No external meme clip downloads are needed.
- Start with two concurrent render workers; don't launch multiple bot processes against the same state/cache.

## Limitations

- Confusion detection is keyword-based over the LLM-extracted transcript summary/text, not a dedicated gesture/emotion-recognition model. It may miss subtle facial confusion or falsely flag a phrase; it is intentionally brief and easy to disable by setting `loading_sfx_enabled` to false and/or turning off `reaction_overlays`.
- Captions are transcript-aligned estimates and may not be word-level forced alignment. Audio-first tail logic helps but cannot guarantee every boundary is perfect in noisy/overlapping speech.
- CRF 18 improves encoding quality but cannot restore detail absent from a low-resolution source. AI super-resolution is not enabled automatically in this bundle because its runtime/model requirements and source-specific artifacts need separate validation. Lanczos is a conventional high-quality resizer, not AI upscaling.
- The documentary tier uses the existing researched-source dossier and may skip if the source/reference threshold is not met. It does not fabricate ten minutes of content merely to hit duration.
- Full end-to-end production still depends on your own API keys, TTS provider, YouTube OAuth and `upload.py`. Local tests do not validate those credentials.

## Rollback

Stop all bot processes and restore the backed-up Python modules. Keep your credentials and live `config.json`. If reverting code, do not delete source caches or state to “clean up”; restore the backup consistently so render manifests and pipeline version align.
