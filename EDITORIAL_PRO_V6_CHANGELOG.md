# Editorial Pro v6.0 — Realism-first implementation

## Changes from v5.2

1. **Speech ending and post-roll:** keeps punctuation-aligned complete-statement selection in place; increases the default tail from 1.15 seconds to 1.8 seconds, allows up to 5 seconds of scan/tail, and holds 0.42 seconds after a detected silence onset where possible. Falls back to the conservative post-roll when music/noise makes silence unreliable.
2. **Framing:** removes the default blurred duplicate-background filter. Landscape story clips use safe fill crops where appropriate; portrait-in-landscape clips use a consistent dark matte. Face-aware crop focus is used only when detection succeeds.
3. **Punch-ins:** replaces instantaneous zoom toggles with an eased zoom expression (default 1.08x over 0.55 seconds). High-importance-only behavior is retained and zoom remains optional.
4. **Cards:** full-screen story cards default to zero. Text cards remain configurable; teaser words are filtered from the main-story cards.
5. **UI/dead-air gate:** source intervals of at least five seconds are inspected by an optional heuristic. Only when UI confidence is high and detected silence ratio is at least 0.55 does it shorten evidence/context to four seconds or reject a non-evidence segment. Exceptions or low-confidence results do not delete source footage.
6. **QA reports:** stores intervals of low audio at/above the configured threshold and includes suspected UI-heavy sections from visual QA. These are reported as suspected, not certain defects.
7. **Fresh directory reliability:** `make_ass()` creates the target subtitle folder before writing the ASS file.
8. **Render filtergraph fix:** correctly builds connected `[fg]` → optional drawtext/subtitle → `[v0]` filtergraph stages. This repairs a stale variable reference that blocked FFmpeg render tests and supports retrying without subtitles if subtitle rendering fails.
9. **Cache safety:** sets `PIPELINE_VERSION` to `6.0`; stale render manifests are rebuilt under the existing cache invalidation logic.
10. **Regression tests:** test suite increased to 40 tests, adding exact silence-interval parser coverage, sentence-tail behavior, UI/silence gating, teaser text checks, new visual defaults, QA schema and an actual fresh-root FFmpeg render with overlay text and eased zoom.

## Verification performed here

- Python syntax compilation passed for all five Python files.
- `python -m unittest -v test_bot_editorial_pro.py`: **40 tests passed**.
- Includes a real local FFmpeg synthetic-video render, cache verification/rebuild, concurrent rendering, audio mastering, and overlay/eased-zoom render.

## Not claimed

No end-to-end production run was executed against the user's live source accounts, AI services, TTS configuration or YouTube channel. The local tests do not prove those external integrations are configured. The UI and subtitle classifiers are heuristics and should not be described as semantic truth detectors.
