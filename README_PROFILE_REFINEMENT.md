# Profile-only refinement overlay — KlippingSA v7.3

This overlay refines editorial profiles based on side-by-side contact-sheet inspection of the two reference clips and the two bot outputs. It does not modify Python rendering code, production defaults, `config.json`, caches or `PIPELINE_VERSION`.

## Files
- `styles/shorts_energy_v1.json` — updated to v1.1.0 with review gates for cropped hooks, static evidence holds, caption/text collisions and complete-thought endings.
- `styles/longform_narrative_v1.json` — updated to v1.1.0 for multi-source narrative stories. Numeric style targets are intentionally absent until a format-matched narrative reference exists.
- `styles/conversation_multicam_v1.json` — updated to v1.1.0 and scoped to continuous podcast/interview content.
- `recipes/short_edit_fast.json`, `recipes/long_podcast_pro.json` — version 1.1.0 notes and applicability.
- `EDITING_STYLE_GUIDE.md`, `PROFILE_REFINEMENT_REPORT.md` and `PROFILE_REFINEMENT_MANIFEST.txt`.

## Install
1. Back up your current `styles`, `recipes` and `EDITING_STYLE_GUIDE.md`.
2. Extract the ZIP into a development copy of `C:\Users\Bulel\sa_viral_bot`, preserving folder paths and allowing the listed profile/guide files to be replaced.
3. Do not copy this into your only production folder until you have reviewed the report.
4. Keep the current output video/audio defects in the QA backlog; changing a profile does not fix or rerender a video by itself.

## Validation
All JSON files parse, and archive integrity is verified. These are editorial-profile-only changes, so they were not represented as Python render changes or as an end-to-end production test.

## Rollback
Restore your backed-up versions of the five JSON files and `EDITING_STYLE_GUIDE.md`. No cache invalidation or pipeline-version bump is expected because render code and cache behaviour are unchanged.
