# KlippingSA Editorial Style Guide (Phase 1 Draft)

**Status:** Draft, not an accepted production contract. The supplied v7.2 archive did not include a standalone `EDITING_STYLE_GUIDE.md`, `styles/*.json`, or recipe files beyond `style.json`. This guide is newly assembled from the supplied Advanced AI Build Prompt, the current Plan V2 rules, and observable measurements from the two supplied reference videos. It must be refined after the Louaista documentary reference and golden renders are reviewed.

## 1. Editorial principles

1. Preserve complete thoughts, conversational context, factual qualifications and source provenance.
2. Editing must follow semantic, speaker-turn or visual purpose—not arbitrary timers.
3. An AI may propose beat labels and whitelisted effects; Python validates identifiers, times, budgets and source/claim references. Never execute model-written shell commands, filtergraphs or code.
4. A style profile is configuration data, not a separate autonomous editor. Every profile starts with `evidence_status: draft`; a real reviewed render is required before acceptance.
5. Do not copy reference branding, watermarks, proprietary graphics or footage. Adapt only general editorial principles.

## 2. Shorts (`shorts_energy_v1`)

- Canvas: 1080×1920, 30 fps. Scale proportionally; never stretch source media.
- Use an early relevant hook and preserve the intended meaning.
- Caption in uppercase phrase groups of up to six words; use one or two emphasis words when useful, with a clear hard shadow and optional restrained glow.
- Place captions near 60% of frame height by default, but avoid faces, interface controls and important evidence.
- Changes should serve the spoken thought, context or reaction. Do not zoom on every caption change.
- Re-measuring the reference with the bundled `style_fingerprint.py` (scene/face samples at 2 Hz and luminance/flash samples at 8 Hz) produced about 85.71 visual changes/minute and a roughly 0.69-second approximate shot interval. An earlier sparse/contact-sheet estimate in the reference notes was 28.93/minute and 2.0 seconds. This discrepancy shows the metric is detector-sensitive; neither number is a human-verified cut count. Treat the profile distance as an exploratory diagnostic, never an acceptance score.
- Output audio target: −12.5 LUFS ±1.5; true peak no higher than −1 dBTP. Do not copy the reference Short's louder measured level/over-0 dBTP peak.

## 3. Long-form / conversation (`longform_narrative_v1`, `conversation_multicam_v1`)

- Canvas: 1920×1080, 30 fps unless a separate profile explicitly requires otherwise.
- Preserve a wide/master view as spatial context; use speaker close-ups, reactions and inserts when they contribute meaning.
- Default to sentence case, bottom-centred subtitles, no more than two lines. Detect likely source-burned subtitles conservatively; warn instead of repositioning when confidence is low.
- Hard cuts are the default. Use dissolves only for meaningful chapter changes.
- Long-form zoom is not timer-driven. A punch-in must be motivated by an appropriate editorial cue and pass the current v7.3 face-location gates. Detection finds a face region; it does not identify a person.
- Output audio target: −14 LUFS ±1; true peak no higher than −1 dBTP.
- A complete final thought precedes an animated outro of at least eight seconds, with a readable CTA where appropriate and audio carry into a gradual fade. Static-only fallback does not count as success.

## 4. Documentary (`documentary_evidence_v1`)

- Organise around a question, progression and resolution; narration and visuals should inform one another.
- Prefer authentic sourced footage, documents, photographs, maps, timelines and data when each item explains the narration.
- Every material factual claim must map to source records and a claim status. Disputed or unknown claims must not be silently presented as established facts.
- Never fabricate receipts, screenshots, quotations or source attribution. A source credit is not proof of permission.
- Record provenance and rights state. Unresolved rights required for publication must block release.
- The Louaista reference remains outstanding; do not infer its exact timing or visual design.

## 5. Captions, effects and sound

- ASS is the planned caption output format; keep the planning representation independent from FFmpeg.
- Only whitelisted effect builders may be compiled to filters. Keep effects bounded per segment (12 filter-cost units and six overlays by default).
- At most three flash events per second and at least five seconds between white flashes. Prefer no flash when there is no clear purpose.
- Sound effect spacing defaults: one per 2.5 seconds for Shorts, about one per six seconds for long-form. Duck effects/music under speech; do not mask key words.
- A failed effect should be removed before the segment is retried without all effects, then plain. Effect failures must not terminate an upload path.

## 6. Thumbnails

- Compose to a complete 1280×720 canvas, with no black bars.
- Compare 2–3 meaningfully different compositions, not colour-only variants.
- Check factual consistency, contrast, crop, mobile-scale legibility and a face height of at least 30% where a face is relevant.
- Use short headline text (four words maximum) and do not fabricate expressions, events or evidence.

## 7. Evidence status and targets

- `draft`: initial hypotheses or single-reference measurements.
- `observed`: a property directly observed in a source sample.
- `render-tested`: the profile has been checked against a real KlippingSA render and relevant QA.
- `accepted`: expected behaviour was observed and prohibited regressions were not found.
- Do not accept a golden case on the basis of source footage alone.

The `styles/reference_*_fingerprint.json` files contain measurements re-run with the bundled scanner. The current landscape reference measured about 9.97 visual changes/minute and a 5.97-second approximate shot interval under that scanner. Approximate shot changes, flash detection, black frames, and face/caption-anchor overlap are heuristic. Audio LUFS/true peak values from references are recorded for context only; recipes use the output targets specified above. Black-frame percentage is a quality check, not a style target.


## 8. Contact-sheet-driven profile refinement — 14 October 2026

### Shorts reference versus current bot teaser

**Observed in reference contact sheet:** frequent contextual, speaker/action and reaction changes; bold short phrase captions with selective colour emphasis; close-ups and wider context; occasional monochrome/colour treatments with visible editorial intent. Do not reproduce the reference creator's watermark or graphic identity.

**Observed in current 46.6-second bot teaser:** a blue opening with an oversized cropped word; the same close visual holds around 2–6 s; a document/stamp visual holds across approximately 7.5–16.5 s while captions advance; the source image around 22–26 s and portrait around 28–30 s remain relatively stable; cropped legal/disclaimer text collides with captions around 34.5–38 s; a source entertainment ident occupies around 38–40 s; the final close-up continues under “Personally, I think a” through the end. The boat and glamour-portrait cutaways need transcript/source verification before their relevance is accepted.

**Profile refinements:** treat opening readability, long static evidence holds, text/caption collisions, source-ident interruptions and complete-thought endings as review gates. A 2.5-second still-hold threshold is only a review trigger, not a mandatory cut timer. Keep the measured reference cadence as an aspiration, not a cut list.

**Measurements:** the bundled scanner returned 85.714 visual changes/min and 0.691 s approximate shot interval for the reference; the bot teaser returned 30.901/min and 1.864 s. The high difference is a useful diagnostic but not a direct hard-cut count. The output's −13.06 LUFS is within the specified Shorts loudness window; its −0.95 dBTP true peak is marginally above the ≤−1 dBTP ceiling.

### Conversation reference versus current long-form story

**Observed in reference contact sheet:** a landscape studio conversation using master/wide views, active-speaker close-ups, reaction shots, occasional external/inset clips, existing graphics/subtitles, and selected monochrome treatment. Its measured values are 9.97 visual changes/min and 5.965 s approximate shot interval.

**Observed in current 456.2-second bot output:** mixed-source story structure with long sections anchored on a radio/interview speaker, sourced video and image cutaways, monochrome treatment, document/text visuals, portrait media in a landscape canvas, and an end-card. Portrait side treatment changes to black sidebars late in the video. The end card is about four seconds and is silent for about 4.08 seconds.

**Comparison decision:** `conversation_multicam_v1` is retained for continuous podcast/interview footage. Use `longform_narrative_v1` for the current multi-source story's editorial rules. The reported 0.7648 style-distance score against the podcast profile should not be treated as a valid quality grade because the source structures are not matched and the metric is detector-sensitive. The narrative profile intentionally has no numeric style target until a format-matched story reference is available.

**Audio QA:** current long-form measured −9.13 LUFS / +1.72 dBTP against the −14 LUFS ±1 and ≤−1 dBTP targets. This is a clear remaster/limiter QA failure independent of visual similarity. Its current outro also fails the 8+ second animated audio-carry requirement.

### Confidence and limits

These findings come from contact sheets, metadata and targeted audio checks. They do not establish exact cut timecodes, full caption/audio sync, asset rights, or whether each visual substantiates a claim. Verify the flagged teaser visuals against transcript and provenance before a final edit decision. Phase 1 remains open; the Louaista documentary reference and post-repair renders remain outstanding.
