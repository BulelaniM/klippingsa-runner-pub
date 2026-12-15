# Install the v7.3 long-form zoom fix

This is a small overlay patch for a working Editorial Pro v7.2 installation. It replaces the renderer/pacing files and related tests. It does **not** include `config.json`, `.env`, credentials, assets, state, cache, or your custom `style_profile.py`.

## 1. Stop the bot and back up the files

In PowerShell:

```powershell
Set-Location "C:\Users\Bulel\sa_viral_bot"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item .\bot.py ".\bot.py.pre-v73-zoom-$stamp"
Copy-Item .\bot_editorial_pro.py ".\bot_editorial_pro.py.pre-v73-zoom-$stamp"
Copy-Item .\edit_compiler.py ".\edit_compiler.py.pre-v73-zoom-$stamp"
Copy-Item .\longform_pacing.py ".\longform_pacing.py.pre-v73-zoom-$stamp"
Copy-Item .\test_longform_pacing.py ".\test_longform_pacing.py.pre-v73-zoom-$stamp"
Copy-Item .\test_animated_end_card.py ".\test_animated_end_card.py.pre-v73-zoom-$stamp"
Copy-Item .\test_bot_editorial_pro.py ".\test_bot_editorial_pro.py.pre-v73-zoom-$stamp"
```

## 2. Apply the patch

Download `klippingsa_longform_zoom_fix_v7_3_patch.zip`, extract it to a temporary folder, and copy its included files over the matching files in `C:\Users\Bulel\sa_viral_bot`. Copy the new `test_longform_punch_in.py` into that folder too.

Do not replace your working `style_profile.py`, `config.json`, `.env`, or state files.

## 3. Optional explicit config values

The code defaults already stop arbitrary long-form zooms. To make the policy visible in your existing `config.json`, merge these keys into its existing outer JSON object; do not replace the file:

```json
"longform_face_zoom_enabled": true,
"longform_face_zoom_mention_window_words": 8,
"longform_face_zoom_scale": 1.18,
"longform_zoom_ease_seconds": 0.24,
"longform_pattern_interrupts_enabled": false,
"longform_random_pattern_interrupts_enabled": false
```

The legacy `longform_pattern_interrupts_enabled` flag alone does not activate scheduled zooms after this update. Shorts retain their previous zoom behavior.

## 4. Compile and test

```powershell
python -m py_compile bot.py bot_editorial_pro.py edit_compiler.py longform_pacing.py test_longform_pacing.py test_longform_punch_in.py test_animated_end_card.py test_bot_editorial_pro.py

python -m unittest -v test_longform_pacing test_longform_punch_in
python -m unittest -v test_animated_end_card
python -m unittest -v test_shorts_effects test_cut_audio_regression test_model_fallback_503 test_rerender_output test_background_music_mix
python -m unittest -v test_edit_director test_final_quality_gate test_short_smart_reframe test_natural_editing_v9
python -m unittest -v test_smooth_edit_v9 test_transition_quality
python -m unittest -v test_cut_scorer test_media_pipeline test_long_source_alignment
```

The listed regression groups passed in the current development workspace, including the new v7.3 face-zoom tests and targeted legacy bot render/version tests. The full historical `test_bot_editorial_pro` suite was not run as one command because a longer cache-reuse/FFmpeg integration test can time out in the test environment.

## 5. Review a real existing story

Back up the output MP4, keep uploads disabled, then reuse the saved plan:

```powershell
Copy-Item .\out\20261012_1800_story.mp4 .\out\20261012_1800_story.pre-v73-zoom.mp4
python rerender_output.py 20261012_1800 story
```

Review around named-person mentions. A punch-in should occur only when a transcript-linked person is near a suitable emphasis/reveal cue and a face is detected in the assembled frame at that time. It should ease in/out, target the detected face centre, and otherwise be omitted. The detector locates faces but does not verify identity, so confirm that the shot actually shows the person being discussed.

The rerender reuses the saved plan and disables uploads; it should not repeat news discovery or scriptwriting. If saved metadata is missing, stop and share the error rather than starting a fresh production cycle.

## Not tested in development

- The complete long-form production render on your Windows PC.
- Live Gemini, Azure TTS, online video search, or YouTube upload.
- Identity matching: the face detector returns locations only, not a person's identity.
