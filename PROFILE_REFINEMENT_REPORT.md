# KlippingSA Phase 1 — Contact-sheet comparison and profile refinement

**Date:** 14 October 2026  
**Baseline:** v7.3 over v7.2  
**Status:** Draft profile refinement only; production render path unchanged.

## What was compared

- Portrait target/reference: `The-ENDING-is-SnapYT.App.mp4`, 56.0 s, measured 85.714 visual changes/min, approximate shot interval 0.691 s, −8.72 LUFS.
- Actual bot teaser: `20261013_1145_teaser.mp4`, 46.6 s, 30.901 visual changes/min, approximate shot interval 1.864 s, −13.06 LUFS, −0.95 dBTP, style distance 0.8897 against `shorts_energy_v1`.
- Landscape target/reference: `NAQUEEDA-CLAPS-BACK-SnapYT.App.mp4`, 668.03 s, measured 9.97 visual changes/min, approximate shot interval 5.965 s, −14.01 LUFS, +2.45 dBTP.
- Actual bot long-form: `20261012_1800_story.rendering.mp4`, 456.2 s, 19.728 visual changes/min, approximate shot interval 3.021 s, −9.13 LUFS, +1.72 dBTP, style distance 0.7648 when incorrectly compared to the continuous-conversation profile.

These fingerprint rates are algorithmic frame-change metrics, not human-verified hard-cut counts. Changes of lighting, camera motion, color grade or scene content can affect them. Treat `style_distance` as a relative metric diagnostic only, not a professional-quality grade.

## Observed Shorts differences

| Observation | Reference | Current bot teaser | Action in v1.1 profile |
|---|---|---|---|
| Opening | Subject and dialogue captions are presented in a readable visual context | Begins with oversized cropped blue lettering | Make the hook/word readable; remove accidental crop |
| Shot grammar | Frequent contextual/action/reaction shifts | Some sections retain one image as several captions advance | Review long low-information holds; move only for semantic reason, not timer |
| Evidence visual | Individual scenes and close-ups; caption text remains primary | Stamp/document visual lasts several caption phrases; later legal/disclaimer text fills frame | Evidence must be legible; no giant cropped paragraph behind generated captions |
| Graphics | Caption styling and color emphasis form a coherent hierarchy | Source entertainment ident interrupts the last third | Keep source branding/idents only when relevant and planned; never copy their identity |
| Ending | Sampled reference continues dialogue into a subsequent beat | Ends at “Personally, I think a” with CTA already on screen | Require complete thought or a deliberate paused cliffhanger, then a clean CTA hold |
| Sound | Reference measures far above safe output target | −13.06 LUFS, −0.95 dBTP | Keep the specified Shorts loudness; correct true peak to ≤−1 dBTP |

The relevance of the boat/lifestyle footage and glamour portrait cannot be established from a contact sheet; source/transcript and asset provenance checks remain required.

## Observed long-form differences and the right profile

The landscape reference is a continuous studio conversation: master/wide, close-up, reaction, and occasional inset/cutaway grammar. The bot's 7:36 story is a multi-source narrative with a presenter/interview anchor, external footage, portraits, document/text images and color-treatment shifts. Consequently, the prior numeric score of 0.7648 against `conversation_multicam_v1` is not a valid acceptance score for this story type.

Use `conversation_multicam_v1` only for continuous podcast/interview footage. Use `longform_narrative_v1` for the current story's editorial rules. That narrative profile deliberately has no numeric fingerprint target until a format-matched narrative reference has been measured. This prevents an unsupported score from looking authoritative.

The high-confidence long-form failures remain independent of style score:

- Loudness −9.13 LUFS vs −14 ±1 target.
- True peak +1.72 dBTP vs maximum −1 dBTP.
- End card approximately 4 seconds, with approximately 4.08 seconds of silence; required target is an animated 8+ second card after the final complete thought with audio carry/fade.
- The portrait-source side treatment is inconsistent late in the render (black sidebars after earlier blurred side fill).
- Source-burned graphics/tickers and evidence text need explicit double-caption/collision review.

## Files refined

- `styles/shorts_energy_v1.json` — version 1.1.0; added readable-hook, evidence hold, caption/background and ending review gates; numeric reference targets left intact as aspirational.
- `styles/longform_narrative_v1.json` — version 1.1.0; added multi-source story grammar, side-fill consistency, source text/caption conflict rules and hard QA gates; numeric style targets intentionally omitted.
- `styles/conversation_multicam_v1.json` — version 1.1.0; explicitly scoped to continuous conversational/multicam projects.
- `recipes/short_edit_fast.json` and `recipes/long_podcast_pro.json` — version 1.1.0; notes clarify use and limitations. No production code or render path is connected to these profile-only changes.
- `EDITING_STYLE_GUIDE.md` — added contact-sheet observation and comparison section.

## Recommended sequence

1. Apply this profile-only overlay to a backed-up development copy; leave `bot.py`, `config.json`, caches and `PIPELINE_VERSION` untouched.
2. Re-run style-check on the teaser with `shorts_energy_v1`. Treat high distance as a review flag, not a pass/fail grade.
3. Run style-check on the story with `longform_narrative_v1`; it should report no comparable measured targets, which is intentional until a matching narrative reference exists.
4. Fix the teaser text collision and ending; fix long-form loudness, true peak, side-fill consistency and animated audio-carry outro; rerender.
5. Inspect new contact sheets and verify flagged imagery against source transcript/provenance.
6. Keep Phase 1 open until the accessible Louaista documentary reference and targeted source-level checks are complete.

## What was not done

- No change to `bot.py`, the FFmpeg production filters, the active user configuration or the production run path.
- No claim that a contact sheet proves word-level sync, factual relevance, rights permission, or hard-cut timing.
- No claim that the profile is accepted; all profiles remain `draft`.


## Validation after profile refinement

After writing the v1.1 profile files, the current teaser was rescanned using the revised `styles/shorts_energy_v1.json` with `--sample-fps 2 --analysis-fps 8`. The command completed and returned the same measured values: 46.6 seconds, 30.901 visual changes/minute, approximate shot interval 1.864 seconds, −13.06 LUFS and style distance 0.8897. This confirms the revised profile is loadable and the reported comparison is reproducible; it does not mean the output was changed by the profile. The profile patch contains guidance/configuration only and does not change the renderer. The saved recheck is `qa_teaser_recheck.json`.

The `longform_narrative_v1` profile intentionally has no numeric targets, so the style-distance function should return `available: false` with a reason that the profile has no comparable measured targets. That is the expected safe behaviour until a format-matched narrative reference is measured.
