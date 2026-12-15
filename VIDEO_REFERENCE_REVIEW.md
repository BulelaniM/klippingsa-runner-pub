# Reference video and thumbnail review — 12 October 2026

## Reference video: `GHOST-HLUBI-SnapYT.App.mp4`

- Duration: approximately 506.2 seconds (8:26).
- Source stream: 640x360 at 30 fps, H.264 video, AAC stereo audio.
- Inspection: sampled frames through the full duration and reviewed the contact sheet. This is a structure/style analysis, not a claim of a manual word-by-word review of every second.

## What the example communicates about the target long-form format

The style is a commentary/evidence hybrid rather than a pure cinematic documentary: a brief cold open, group podcast moments and reactions, social-platform posts as receipts, and transitions to related footage or another speaker. That structure suits the existing story tier when the topic relies on a discussion and public reaction.

## What Editorial Pro should take from it

1. Open with a real, high-value source moment. A teaser phrase may be used briefly when justified, but it should not occupy several opening shots or leak into later chapters.
2. Use podcast footage as the narrative spine. Let complete statements play and use cuts to show reactions only when the reaction is part of the same context.
3. Use social posts as evidence inserts, not as long, mostly static screen recordings. Keep them long enough to read, highlight the relevant line and preserve the account/date/source where available.
4. Return to speakers after a receipt. The screenshot should support the point and the edit should explain why it matters; don't let a social profile page replace the story.
5. Differentiate the evidence-led story and researched documentary. The story tier can preserve a conversational, clip-led rhythm; the documentary tier should add sourced narration, chronology, context, competing interpretations and original explanation.
6. Do not imply generic stock footage depicts the specific incident. Label illustrative B-roll in the source ledger and credits.

## Limitation in the reference

The 640x360 source is materially below 1080p and several sampled sections show social/profile interfaces taking up most of the frame. It is useful as an editorial structure reference, not as a quality benchmark to copy pixel-for-pixel. AI upscaling can make edges look cleaner, but cannot reliably recreate missing original detail.

## Thumbnail critique: `20261012_1415_thumb.jpg`

The three-line phrase “SANDPAPER / SCANDAL / RETURNS” is bright and high-contrast but too large: it covers both the newspaper/source image and presenter, while the orange lower news strap already contains competing text. The thumbnail has multiple visual claims competing for attention, an inconsistent text hierarchy and too little unobstructed subject area.

The v8.1 thumbnail engine now creates separate thumbnails for each long-form output. Where two distinct source moments exist, it uses a split-frame composition at 1280x720, one restrained lower title band, a maximum four-word headline, and one accent colour. It writes a `.json` thumbnail report alongside each JPEG. This is a deterministic layout improvement; it does not yet semantically verify that every chosen frame perfectly matches the headline, so the owner's normal private-video review remains useful.

## Files and report conventions

- Long-form thumbnails: `<run_stamp>_<output_id>_thumb.jpg`
- Thumbnail metadata: `<run_stamp>_<output_id>_thumb.json`
- Video quality reports and source ledgers remain separate from thumbnail metadata.
