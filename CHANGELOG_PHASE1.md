# KlippingSA Editorial Pro v7.0 — Phase 1 changelog

## Phase 1: Edit Director, entity pull-ups, lower thirds, animated cards

- Added an optional Edit Director layer between the fixed EDL and render stage. It makes one cached structured Gemini request per output/format; research discovery, scripts, clip selection, and EDL ordering remain unchanged.
- Added directive validation for entity types, word indices, effect reasons, bounded duration/intensity, repeat mentions, effect/SFX budgets, and restrained card text.
- Added curated PNG priority, exact-identity Wikipedia/Wikimedia lookup with license/artist metadata, and a new bounded public-video still fallback for non-famous public figures and relevant objects/brands/places/events.
- Public-video fallback uses yt-dlp public YouTube search, up to five results and a short section of up to eight seconds; only exact entity-name title matches are accepted. Unknown people require exact-name title evidence from at least two independent public channels; private people are never searched or pictured.
- The online video candidate is sampled into up to four stills. OpenCV attempts a CPU-only GrabCut foreground cutout; poor masks fall back to a normal framed still, and missing faces on person candidates fall back to a nameplate.
- Public-video image metadata stores title, channel, URL, frame time, and the license field when available. It is appended to video description credits; unknown/unverified licenses are explicitly marked for the creator to verify. Attribution is not represented as a grant of reuse rights.
- Bounded lookups and frames are cached. No browser cookies, private credentials, Google Images scraping, private/social-media pages, or access restriction bypasses are used.
- Added Pillow-rendered transparent pull-up/lower-third/chapter/quote cards using `style.json` brand tokens.
- Added face-aware placement with 0.5-second output-frame sampling, 10% face margin, Shorts right/bottom safe zones, hook protection, two-overlay concurrency limit, ease-out-back animation, and retry/drop fallback.
- Added `python bot.py people-missing` and `python bot.py edit-preview`.
- Kept the locally synthesized ten-SFX library foundation for Phase 2; Phase 1 does not mix SFX into program audio.
- Bumped `PIPELINE_VERSION` to `7.0` as requested.
- Preserved the prior audio-seeking fix, Gemini 503 fallback, chapter transition behavior, optional background-music feature (off by default), end-card behavior, Shorts smart reframing, QA, and private-only upload policy.

## Deliberate Phase-1 limits

- Shorts kinetic effects/SFX mixing and long-form pattern interrupts/chapter pacing remain for Phases 2 and 3.
- GrabCut is an approximate CPU segmentation heuristic, not a learned background remover; fallback is a framed still, not a guaranteed clean cutout.
- Public video availability, title matches, and license metadata vary by source. If the result is uncertain, the pipeline uses a nameplate. The creator must verify that reuse of a video still is allowed.
