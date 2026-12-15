# Editorial and real native-queue integration contract

This is a **development integration** for the owner's existing Windows SA Viral Bot, not a new bot and not a claim of an independently completed film.

## Core goal

Start from one actual job in `work/cloud_production/queue.db`, correlate it with an episode in `work/research/shared_quota.sqlite3` and/or an existing dossier, and run the **original native high-level runner** at `work/experiments/paper_trail_v860_atomic/engine/RUN_FINAL_WINDOWS_ATOMIC_SPRINT.py`. Preserve the existing V11, V10, five-tier output path, and source-led evidence systems. Do not use the hand-fed Maumela preview, a synthetic render, or a fabricated story identity as proof.

The complete documentary production chain is: real queue or story discovery -> researched primary sources -> claim evidence/provenance -> script and natural narration -> five-bucket visual harvest and graphics -> natural pacing / audio-first cut -> full 16:9 video -> 9:16 Short -> independent QC -> local files. A queued job is **not** automatically admitted for rendering: it may be blocked by missing source evidence, rights, identity, time windows or provider outages. Do not remove those release conditions merely to get a green result.

## Acceptance criteria

- One identifiable, genuine waiting story (not a test fixture) reaches a fresh locally rendered 16:9 documentary `.mp4` and 9:16 Short `.mp4`. The job identity must be linked by native job artifacts, output filenames or native receipts, and the queue status transition must be evidenced.
- Natural speech: no chopped final syllables; J/L cuts preserve dialogue across meaningful visual transitions. Timestamps are owned by deterministic editing code, not guessed by the LLM.
- Visuals: distinct source-grounded B-roll and contextual graphics; no repetitive photo loop, blank walls, clipped badges, empty/oversized cards, or stock-only montage.
- Audio: narration intelligible, sound balanced near -14 LUFS / true peak at or below -1.5 dBTP. Full decoder and freeze/black checks are required before production promotion.
- Research: source provenance, contradictory evidence, rights provenance and correct story identity. No simulated evidence or unsupported allegations.
- Preserve original working entrypoints, five output tiers and queue contract; run independent regression tests and media QC on real output.
- **Never YouTube-upload or publish**, including private uploads. Save both video files locally. Do not use paid Google AI Studio API without an explicit project spending allowance. Existing RunPod Qwen Ollama is the engineer.
- Production code promotion must be conditional on unchanged code after a verified native queue render plus runtime tests, with recoverable source backups. Video publishing remains disabled after deployment.

## How the package works

`RUN_UNIFIED_NATIVE.ps1` runs the offline tests then copies the bridge/controller into the ORIGINAL Windows development checkout at `tools/sa_autonomy_native`. It then reads the existing queue in SQLite read-only mode and resumes the persistent Qwen engineering loop using the existing SSH tunnel. The worktree remains disposable; a native queue test can stage changed source into DEV, run the original native producer, verify candidate-linked documentary + Short, and roll back staged DEV code on failed verification. Automatic source copy into production remains gated.

The native runner may HOLD because of missing source evidence, lack of a candidate, expired quota authorisation or an unavailable original bridge. Such holds are **not** successes. The agent must improve missing integration where possible and report external blockers instead of bypassing provenance or asserting a video exists.

## Limits of the environment

The uploaded Claude V2 controller and library scripts were available to build this package, but your actual Windows DEV/PROD trees, queue database, and production credentials are not available in this environment. No true Windows deployment, Gemini calls, real native render or production promotion was executed here. The controller retains full Windows-user shell access and therefore application-level upload/paid-provider checks are *not* an OS-level guarantee. Remove uploader credentials and use actual Google billing caps for hard account cost control. Real rights provenance is still necessary for use of third-party content.
