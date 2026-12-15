# KlippingSA Editorial Pro v7.2 — Phase 3 Changelog

## Long-form documentary/commentary editing

- Added the deterministic `longform_pacing.py` layer between the saved edit plan and FFmpeg render, without changing research, narration/scriptwriting, or EDL order.
- Added explicit chapter-title cards and restrained timeline/date and quote cards using supplied event/chapter information only; the director does not invent facts.
- Added deterministic pattern interrupts with a configurable interval clamped to 15–25 seconds and a per-video event budget. If planning or rendering an effect fails, it is skipped and the base video is retained.
- Added short chapter breathing pauses only at explicit chapter changes and 0.28-second audio J-cuts at eligible long-form joins. Existing hard-cut/crossfade paths remain available.
- Added word-aligned long-form sound cues using the existing synthesized/local SFX system, with an 8-second default minimum gap and a per-video limit. SFX are ducked below speech and do not modify the narration source.
- Added a configurable -16 LUFS long-form master target; existing master/true-peak safety processing remains responsible for output normalization.
- Extended QA with visual events-per-minute, sampled graphic/face-overlap checks, and an optional SFX-vs-speech loudness diagnostic.
- Set `qa_sfx_loudness_enabled` to `false` by default because full-program EBU R128 measurement adds a complete audio scan and can push render time upward. Enabling it adds the comparison to QA when measurement succeeds.
- Bumped `PIPELINE_VERSION` to `7.2` so old plan/render metadata is invalidated.
- Fixed the missing `math` import in the editing QA metric helper and updated the pipeline-version assertion.

## Safety and compatibility

- New timing is deterministic for the same inputs/configuration.
- Chapter cards require explicit chapter labels; no chapter facts are inferred from silence or guessed.
- New overlays, SFX and QA metrics fail safely; they are not allowed to silently replace an original video with a broken render.
- Private-only visibility enforcement remains unchanged.
- No live config, `.env`, credentials, output media, runtime state or caches are included in this patch.

## Not claimed

Live Gemini, Azure TTS, online YouTube extraction/upload, the user's Windows machine, a real production-long video, and the <=1.6x render-time target were not tested in this development environment.
