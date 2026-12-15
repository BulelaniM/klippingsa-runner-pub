# Plan V2 Phase 2 — Build Report

**Date:** 14 October 2026  
**Scope:** standalone contract schemas and validators; no production render-path changes.

## Delivered

- StoryGraph 2.0.0, ClaimLedger 2.0.0, AssetManifest 2.0.0 and linked Timeline EDL 2.0.0 schemas.
- Restricted model director proposal schema with no final timecode, local path, command, code or raw filtergraph properties.
- Cross-document validators with optional Draft 2020-12 schema conformance; core reference, duration and path checks use the standard library.
- Deterministic word-time resolver that accepts aligned/manual timings by default; estimated timings require an explicit opt-in.
- Source-vs-timeline separation, local path safety, source duration boundaries, ID existence and publication restrictions for unverified claims and uncleared assets.
- Synthetic example bundle, four JSON/CLI examples, 38 new passing tests and regression evidence.

## Verification

- New Phase 2 suite: **38 passed in 6.59 seconds**.
- Combined selected Phase 1/2 regression suite: **98 passed, 3 subtests passed in 27.48 seconds**.
- Example bundle plus restricted model payload: CLI returned valid with no errors.
- `bot.py` was unchanged by the Phase 2 patch. Its SHA-256 before/after copying the new files into the integration test tree remained `53824bc9b6efbb06ea4655534de95c56114db649d22c2bd998a81012429a07aa`.
- Archive integrity and manifest hashes are checked at packaging time.

## Preserved

- No changes to `bot.py`, `PIPELINE_VERSION`, `config.json`, state, caches, rerender code, render commands or upload logic.
- Existing compiler-facing EDL v1.0.0 (`edl_schema.json` and `edl_contract.py`) stays intact. The linked Plan V2 EDL is a separate 2.0.0 format to avoid silently breaking older EDL readers.
- `python bot.py run` remains unchanged; new contracts run only via explicit CLI/API invocation.

## Limits

- Example bundle is synthetic, not real reporting evidence. Sample local asset paths are placeholders.
- A separate broader run including an additional render-oriented bot test did not return before the execution window expired; it is not counted as a pass.
- Windows 11/Python 3.11 validation, user's real file paths/rights state, the Louaista documentary reference, and live services remain unverified.
- Phase 1 remains open; this phase does not claim full Plan V2 production acceptance.

## Exit decision

The standalone Phase 2 contract layer meets its development-test gate. Next, validate the user's real StoryGraph/claim/asset/EDL bundle in a Windows development copy, then plan an adapter behind a feature flag and prove feature-off output remains unchanged before rendering integration.
