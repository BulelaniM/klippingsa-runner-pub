# Phase 2 contracts changelog

## Added
- Versioned StoryGraph, ClaimLedger, AssetManifest, linked Timeline EDL and restricted model-director schemas.
- Cross-document IDs and story ID checks; source/timeline range and duration checks; primary-video overlap guards.
- Claim support/status gates; rights-status checks; safe path handling.
- Deterministic word/phrase time resolver; model proposal validator that rejects final timestamps, paths, commands and raw filtergraphs.
- CLI examples and synthetic bundle fixture.

## Verified
- 38 Phase 2 tests passed.
- Selected combined Phase 1/2 regression set: 98 passed, 3 subtests passed.
- Example bundle/model proposal CLI validation passed.

## Preserved
- No `bot.py`, `PIPELINE_VERSION`, config, state/cache, renderer or upload changes.
- Compiler EDL v1.0.0 remains separate and unchanged; linked Plan V2 timeline EDL is schema v2.0.0.
- Production pipeline remains feature-off; no model provider or external publishing integration was added.
