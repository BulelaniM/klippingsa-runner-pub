# Sample-video diagnostic findings — Editorial Pro v4

**Input:** `20261010_1800_long.mp4`  
**Analysis mode:** fast encoded-keyframe scan plus audio measurement  
**Video duration:** approximately 346.97 seconds (5 minutes 47 seconds)  
**Resolution / frame rate:** 1920×1080, approximately 29.964 fps  
**Important:** this was a diagnostic scan. It did not run a fresh full-file decode as part of this specific QA invocation, so it is not a final upload-acceptance report.

## Measurements returned

- File size: approximately 68.73 MB.
- Video codec: H.264; audio codec: AAC.
- Integrated loudness measurement: approximately -16.6 LUFS.
- True peak measurement: approximately -1.3 dBFS.
- Loudness range: approximately 3.9 LU.
- Near-silence estimate: approximately 6.8% of measured audio samples/windows.
- Estimated scene changes: 44; estimated average shot duration approximately 7.71 seconds.
- Potential similar/repeated shot pairs: 10.
- Face detected in 18 of 57 sampled frames (approximately 31.6%); no detections near frame edges in this sample.
- Subtitle-like text regions detected in 48 of 60 sampled frames (80%). Multiple lower-frame text bands appeared in 25 of 60 sampled frames (approximately 41.7%). These may include embedded captions, lower-thirds and title cards; they are not proof of duplicate captions.
- No sampled frames were classified as black in this scan.

## What these results suggest

1. Inspect the repeated-shot pairs around the flagged timestamps. Several may simply be recurring interview shots; use the contact sheets and source timeline before removing anything.
2. Check the title cards and subtitle/lower-third combinations for text competition. Repeated text cards around the opening are worth investigating, but not every repeated design is automatically a defect.
3. If the current delivery target is -14 LUFS integrated and -1.5 dB true peak, the measured integrated loudness is quieter than that target and the true peak is close to the target ceiling. Check the post-master readings of a newly rendered output rather than applying another pass blindly to this source file.
4. The video is about 347 seconds, materially below a 540-second long-form target if that target is enabled. Do not pad the video with repetition merely to reach a target. Fix the target or create a story with enough substantive material.
5. The high subtitle-like-text rate likely reflects the source's style (cards, lower thirds, captions and embedded titles). Human interpretation of the contact sheets is needed before global caption-suppression settings are tightened.

## Files emitted

- `20261010_1800_long_qa.json` — technical/audio summary and QA flags.
- `20261010_1800_long_visual_qa.json` — timestamped visual analysis.
- `20261010_1800_long_contact_sheet_01.jpg` through `_04.jpg` — sampled frame overviews.

These numbers describe a heuristic sample, not an objective score of storytelling quality or a definitive determination of visual defects.
