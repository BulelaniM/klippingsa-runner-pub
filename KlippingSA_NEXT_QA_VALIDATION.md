# Next validation step — Plan V2 QA guards

**Purpose:** check the currently generated teaser and long-form output against the newly added QA contracts before rerendering. This is an inspection step only; it does not repair visual inserts and does not upload.

## Evidence from the latest bot outputs

| Output | Measurement | Plan V2 implication |
|---|---:|---|
| Teaser | 46.6 s, 30.901 visual changes/min, average shot estimate 1.864 s | Considered slower than the reference montage; this metric alone should not trigger blind cuts. |
| Teaser loudness | −13.06 LUFS | Within the requested Shorts target of −12.5 LUFS ±1.5. |
| Teaser peak | −0.95 dBTP | 0.05 dB above the −1 dBTP ceiling; remaster with headroom and verify the encoded result. |
| Long-form story | 456.2 s, 19.728 visual changes/min, average shot estimate 3.021 s | Do not compare its style distance to the podcast profile; it is a multi-source story. |
| Long-form loudness | −9.13 LUFS | Above the requested long-form target of −14 LUFS ±1. |
| Long-form true peak | +1.72 dBTP (previous technical scan) | Fails the −1 dBTP ceiling. |
| Visual review | Cropped oversized intro text; disclaimer-text collision near 34.5–38.0 s; partial ending `Personally, I think a…` | The visual collision must be edited, not only detected. The stricter teaser sentence selector should be exercised by generating a new teaser. |
| Long-form ending | About 4 s end card and about 4.08 s of silence | Fails the required animated 8+ second outro with audio carry/fade. |

## Run safely on Windows

1. Make a development copy. Do not install these gates into your only working folder.
2. Copy this script into the development folder, open PowerShell there, and run:
   ```powershell
   .\ENABLE_PLAN_V2_QA_GUARDS_DEV.ps1
   ```
   It backs up `config.json`, merges only the QA flags, forces `upload=false`, and verifies that Python can parse the resulting JSON. It does not copy any API keys to output.
3. Run the two `python bot.py qa ...` commands printed by the script. The existing clips are expected to fail one or more enabled gates; that is the point of this diagnostic.
4. Keep the full JSON printed by each command. The report files/contact sheets under `work` identify the actual checks that fired.
5. Add a permitted local music file under `assets/music` and enable `background_music_enabled` only after confirming the asset is licensed/approved for the project. The config script deliberately does not assume that a music file is permitted or available.
6. Only after you inspect the QA JSON and correct the teaser's legal-text insert/source selection should you rerender. Do not run a full daily `python bot.py run` as the first test; first confirm the inputs/config and keep upload disabled in the dev copy.

## What this step does not do

- It does not automatically replace the teaser's legal-text insert. The current vision method is a heuristic; the editor must choose a relevant and legible visual.
- It does not prove the new sentence selector improved a new output until the teaser has been rerendered.
- It does not consider Phase 1 complete or authorize Phase 2 schema integration. The representative documentary-style reference and source-level checks are still outstanding.
