# Plan V2 QA evidence summary — 14 October 2026

## User-confirmed fingerprint outputs

Reference portrait: 56.0s, 85.714 visual changes/min, 0.691s approximate average shot, -8.72 LUFS.
Bot teaser: 46.6s, 30.901 visual changes/min, 1.864s approximate average shot, -13.06 LUFS, style distance 0.8897 against the current Shorts profile.

Reference conversation: 668.033s, 9.97 visual changes/min, 5.965s approximate average shot, -14.01 LUFS.
Bot story: 456.2s, 19.728 visual changes/min, 3.021s approximate average shot, -9.13 LUFS, true peak previously measured at +1.72 dBTP. The conversation profile is not a valid numeric target for this multi-source narrative; with the long-form narrative draft profile, style distance is intentionally null because no numeric target baseline has been approved.

## Inspected visual issues

- Teaser starts with cropped oversized lettering.
- A legal/disclaimer text insert around 34.5–38.0 seconds competes with generated captions.
- The ending has a caption fragment `Personally, I think a…` rather than a verified complete thought.
- Landscape reference is a conversation edit (wide, speaker close-ups, reactions, inserts); the bot's long video is a multi-source narrative and should use its own profile.
- Long-form end card was sampled at roughly four seconds, with the final roughly 4.08 seconds silent. That fails the current Plan V2 outro requirement.

## Behaviour of this patch

The patch improves enforcement/diagnostics, not automatic visual repair. It rejects ellipsis-only teaser endings from the sentence extractor; adds a shared, opt-in audio policy; makes high-confidence sampled caption text collision a configurable upload blocker; and validates the long-form outro's duration, animation evidence, final-thought metadata, local audio carry and trailing silence. Flags are off by default, so the project owner must explicitly opt in after installing into a backup development copy.

## Next validation

1. Apply the patch to a backed-up dev copy in the same version lineage that already has Phase 1 Director/profile files.
2. Add one approved/licensed track to `assets/music/`, then merge the example config settings without replacing secrets/settings.
3. Enable QA flags, render a short and a long example, and inspect QA JSON/contact sheets.
4. Correct the legal-text insert in the edit/source assignment itself; collision detection does not auto-fix it.
5. Rerun tests and run a Windows Python 3.11 smoke test before enabling any production uploads. Upload visibility remains Private.
