# KlippingSA Plan V2 — Phase 2 Contracts and Timeline Safety

**Baseline:** existing v7.4.2 code tree plus the separately applied QA/profile overlays.  
**Contract package:** StoryGraph 2.0.0, ClaimLedger 2.0.0, AssetManifest 2.0.0, Timeline EDL 2.0.0.  
**Status:** standalone, opt-in validators and schemas; not connected to `bot.py run` or the renderer.

## What this phase adds

- `schemas/storygraph.schema.json`: chapters and ordered beats with narrative role, narration references, claims, evidence, source and candidate asset IDs, visual intent, motion/subtitle policy, transition intent, continuity and warnings.
- `schemas/claim_ledger.schema.json`: typed claims and explicit supporting, contrary, response/denial source references. Claim status is separate from claim wording and model confidence.
- `schemas/asset_manifest.schema.json`: stable asset IDs, local paths/source URLs, source provenance, rights status, attribution, digest and media duration/dimensions.
- `schemas/edl_timeline.schema.json`: timeline/source clock distinction, track, asset/beat references, timing basis, deterministic-resolution marker, transitions, overlays and validation result.
- `schemas/model_director_payload.schema.json`: a restricted director proposal payload. It has no final timecode, path, command, code or raw filtergraph fields.
- `plan_v2_contracts.py`: cross-document ID validation, claim approval enforcement, asset rights checks, path traversal/out-of-root rejection, source/timeline duration checks, deterministic word-range resolution and CLI.
- `test_plan_v2_contracts.py`, `test_plan_v2_contracts_cli.py`: positive and negative cases, including unknown IDs, fabricated timing ranges, unverified claims, non-cleared rights, unsafe paths and executable model payload fields.

## Important version distinction

The existing compiler-facing `edl_schema.json`/`edl_contract.py` remain EDL v1.0.0 for the Phase 1 EDL format. `schemas/edl_timeline.schema.json` is a separate, linked Plan V2 timeline contract at 2.0.0. Do not overwrite or reinterpret the existing EDL v1 schema in production; migration/adaptation should be a separately tested follow-up.

The package does **not** change `bot.py`, `PIPELINE_VERSION`, `config.json`, cache keys, render functions, model providers or upload logic. Running `python bot.py run` stays on its existing path. Contracts are opt-in through explicit invocation of `plan_v2_contracts.py` until a later integration step is approved.

## Requirements

- Python 3.11 compatible; validator relies on the standard library.
- `pytest` is required to run the test suite. If absent in the target Python environment: `python -m pip install pytest`.
- If `jsonschema` is installed, the module also validates directly against Draft 2020-12 schema files. The module's cross-reference, range, rights and path-safety checks run either way.

## Install into a development copy

1. Back up the full project directory; work in a development copy of the existing v7.4.2 project.
2. Extract this overlay ZIP into the development copy. It only adds `plan_v2_contracts.py`, `schemas/`, `examples/`, tests and documentation; it does not replace `bot.py` or configuration.
3. From the project root run:

```powershell
python -m py_compile plan_v2_contracts.py test_plan_v2_contracts.py test_plan_v2_contracts_cli.py
python -m pytest -q test_plan_v2_contracts.py test_plan_v2_contracts_cli.py
```

## Validate the illustrative bundle

The example assets/URLs and claim are entirely synthetic and are not reporting evidence. Do not use them in a real video. The local asset paths are placeholders; therefore do not use `--check-files` on these fixtures.

```powershell
python plan_v2_contracts.py validate-bundle `
  --storygraph examples\plan_v2\storygraph.json `
  --claim-ledger examples\plan_v2\claim_ledger.json `
  --asset-manifest examples\plan_v2\asset_manifest.json `
  --edl examples\plan_v2\edl_timeline.json `
  --base-dir . `
  --model-payload examples\plan_v2\model_director_payload.json
```

Expected output is `"valid": true`, empty errors and `"production_render_path_integrated": false`.

For a real bundle, set `--base-dir` to the project directory and use `--check-files` only after assets have actually been downloaded/prepared. Use `--draft` when validating work-in-progress research: it relaxes publication-status and asset-rights acceptance only. It does not relax unknown ID, invalid time, unsafe path, malformed schema, or model payload checks. A bundle without `--draft` is validated under publication rules.

## Deterministic timing

`resolve-word-range` expects zero-based, inclusive word indexes into an existing word-timing list. By default it accepts only `timing_source` values `aligned` and `manual`; `estimated` requires the explicit `--allow-estimated` override and should not be treated as ground-truth timing.

```powershell
python plan_v2_contracts.py resolve-word-range `
  --word-timings examples\plan_v2\word_timings.json `
  --start-word 0 --end-word 4 --source-duration 20
```

`validate_model_payload()` accepts only declared planning fields and known registry IDs. Models may select phrase IDs and propose visual intent; `resolve_model_beat_timings()` maps those phrase IDs to known word indexes and Python derives source times. Unknown phrase IDs, final timestamps provided by the model, paths, commands, executable snippets and raw FFmpeg filtergraphs are rejected.

## Publication gates

The linked-bundle publication mode rejects:

- Story/beat/chapter/asset/claim/evidence/source IDs that are unknown or mismatched.
- Claims referenced by story beats whose `fact_check_status` is not `approved`.
- A `verified_fact` without supporting source IDs.
- Approved allegation/attributed/disputed/unknown claims without a narration phrase that preserves attribution or uncertainty.
- Selected assets whose rights state is not one of `user_owned`, `permission_obtained`, `licensed`, `cc0`, `public_domain_verified`.
- Unsafe or out-of-root paths, path traversal, and asset/file ranges exceeding known durations.
- EDL events that have unresolved-by-code timing, invalid ranges, events beyond EDL duration, unsupported status/errors, unknown references or overlapping primary video without an explicit transition.

A passing schema does not prove a factual claim is true, permission is legally sufficient, or a render looks professional. Human/source review remains required.

## Rollback

Delete the new `plan_v2_contracts.py`, `schemas/`, `examples/`, `test_plan_v2_contracts.py`, `test_plan_v2_contracts_cli.py`, and Phase 2 documentation files. No production code or output paths were modified by this overlay, and no pipeline-version/cache reset is necessary.

## Phase decision

Phase 2 contract validation is ready for a development test. It is intentionally **not production-integrated** yet. The next integration gate is to design an adapter from current documentary output/source ledger/EDL v1 into these 2.0 contracts, prove the feature-off output is byte/behaviour equivalent, and test with a real source/asset inventory. Phase 1 remains open until the Louaista reference and the outstanding output repairs/source-level checks are completed.
