# Phase 2 test report — contracts and timeline safety

**Date:** 14 October 2026.

## New Phase 2 test group

- `python -m py_compile plan_v2_contracts.py test_plan_v2_contracts.py test_plan_v2_contracts_cli.py`: passed.
- `python -m pytest -q test_plan_v2_contracts.py test_plan_v2_contracts_cli.py`: **38 passed in 6.59 seconds**.
- `python plan_v2_contracts.py validate-bundle ... --model-payload ...`: returned `valid: true`, `errors: []`.
- `resolve-word-range` sample: source 0.10–1.55 seconds from zero-based inclusive word indexes 0–4; returned `resolved_by_code: true`.

## Regression suite against the v7.4.2 development copy

**Command groups:** Phase 2 tests/CLI, EDL contract, style fingerprint, Plan V2 quality policy, Phase 1 CLI, saved rerender, long-form pacing, long-form punch-in, animated end-card, and final quality gate.

**Result:** **98 passed, 3 subtests passed in 27.48 seconds**.

The `bot.py` SHA-256 remained identical before and after copying the Phase 2 files into the integration test tree: `53824bc9b6efbb06ea4655534de95c56114db649d22c2bd998a81012429a07aa`. This supports that the production bot source was not modified by Phase 2.

A separate broader run that also included an additional `test_bot_editorial_pro` render-oriented test did not return before its execution window expired. It is not counted as passed. The full historical suite and target Windows 11/Python 3.11 environment are not verified in this build.

## Coverage

Unknown story/beat/chapter/claim/evidence/source/asset IDs; cross-document story ID mismatch; unsafe asset paths; non-cleared rights; unverified claim publication blocking; missing support for verified facts; unknown model references; raw model timestamps/filtergraph rejection; invalid source/timeline ranges; timeline overflow; primary-video overlap without explicit transition; estimated word timings; invalid word indices; deterministic phrase-to-word time mapping; and CLI examples.

## Exit decision

The Phase 2 contract layer is runnable and tested in the development container. It is **not yet connected to production rendering**. Keep production feature-off and compare actual Windows bundle validation before any adapter or renderer integration.
