# KlippingSA Plan V2 — Opt-in Render-Boundary Integration (v7.6.0)

## Purpose

This overlay connects the existing Phase 2 contract validator to both `bot.py`'s normal render boundary and `rerender_output.py`'s saved-output render boundary. The new feature is disabled by default; when the flag is absent or false, the old render path does not import or run the gate.

The overlay advances Phase 2 integration, but it does **not** claim the entire Plan V2 system is production-complete.

## Scope of this bridge

The adapter conservatively maps legacy saved-plan **primary clip items** into a linked StoryGraph, ClaimLedger, AssetManifest and Timeline EDL 2.0 draft. It checks source IDs, clip ranges against the known source duration, stable beat/asset/event links, and sequential timeline ranges. It explicitly records non-clip cards/intros, per-clip auxiliary visuals, overlay text, reactions and effects that it cannot yet represent as separate contract events.

It never infers that a factual claim has been approved or that an asset is cleared for reuse. Draft bundles start with an empty claim list and `rights_status="unknown"`. That is intentional.

### Draft mode

For an offline/development run, add these keys to a **development copy's** `config.json` (merge them into the existing config; do not replace it):

```json
{
  "plan_v2_render_gate_enabled": true,
  "plan_v2_render_gate_mode": "draft",
  "upload": false
}
```

Draft mode validates the legacy primary clip structure and writes audit artifacts here:

`work/plan_v2_runtime_gate/<stamp>/<output_id>/draft/`

Files: `storygraph.json`, `claim_ledger.json`, `asset_manifest.json`, `edl_timeline.json`, and `validation_report.json`.

Draft mode is for offline/private development only. It refuses to run when the caller's `upload` setting is true; it does not constitute claim verification, rights clearance, an approval of omitted visual layers, or publication approval. The report uses `status="draft_structural_pass"` (or `draft_structural_blocked`) and separately reports `coverage_complete`; it never describes a draft as publication approval. The report lists the current bridge's coverage limits.

### Publication mode

Publication mode fails closed unless the operator has prepared a **fully reviewed** bundle for each output:

`work/plan_v2_contracts/<stamp>/<output_id>/`

with the four contract files named above. A practical workflow is:

1. Generate the draft bundle in draft mode.
2. Copy its four JSON files to the publication bundle directory.
3. Review each beat. Set StoryGraph beat `status` to `approved`; link claim IDs to manually reviewed claims, or put `[claim_review:not_applicable]` in the `notes` field only when a beat genuinely has no claim to review.
4. Ensure every claim is reviewed. Allegations, disputed statements, and attributed claims must retain uncertainty in `approved_narration_phrase`; do not mark claims approved without source review.
5. Clear each asset's rights status only when you have evidence for that status and add a real local `path` inside the project root. A source URL or downloadable video is not itself reuse permission.
6. Mark valid EDL events `validation_status="valid"` and clear `validation_errors` only after checking timing and references.
7. Map each primary clip event with `metadata.legacy_item_index` and `metadata.legacy_feature="primary_clip"`. The event's asset and source in/out must still match the saved plan. Any card/intro, auxiliary visual, overlay text, reaction, or effect in the native plan must have an explicit corresponding EDL event with the matching `legacy_item_index` and `legacy_feature` (auxiliary visuals also need `legacy_visual_index`).
8. Preserve `legacy_source_stamp`, `legacy_output_id`, and `legacy_plan_sha256` in all four documents' `metadata`. The gate binds approval to a digest of the selected native output and its source inventory. If the saved plan changes, the digest changes and the old approval bundle is rejected.
9. In the development config set:

   ```json
   {
     "plan_v2_render_gate_enabled": true,
     "plan_v2_render_gate_mode": "publication",
     "plan_v2_contract_bundle_dir": "work/plan_v2_contracts"
   }
   ```

The strict validator also checks source/time bounds, schema versions, cross-document IDs, claim status, local paths, asset rights, source ranges and non-overlapping primary-video events. Passing the gate is still not a substitute for visual review or legal advice.

## Install safely

**Do not install while `bot.py` or `rerender_output.py` is currently running.** Wait for the user's current teaser rerender to finish and all Python/FFmpeg render processes to exit first. Then work in a full development copy of the project.

Required target state:

- `PIPELINE_VERSION = "7.5.2"`
- `plan_v2_contracts.py` exists in the project root.
- All five `schemas/*.schema.json` files and the six required `examples/plan_v2/*.json` fixtures from Phase 2 exist.
- Existing `test_plan_v2_quality_policy.py`, `test_bot_editorial_pro.py`, `test_editorial_vision_collision.py`, `rerender_output.py`, and story-motion tests are present.

Extract the ZIP to Downloads, open PowerShell in the development-copy root, then run:

```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\KlippingSA_Plan_V2_Runtime_Gate_v7_6_0\INSTALL_PLAN_V2_RUNTIME_GATE.ps1"
```

Adjust the extracted path if needed. The Python installer preflights every source anchor, creates timestamped backups in `work/backups`, patches both render entry points, adds the gate/tests, bumps the pipeline to v7.6.0, compiles changed files and runs focused tests. On a post-write validation failure, it restores the backups and removes the newly added files. Do not bypass a failed precondition.

It does not edit `config.json`, `.env`, `state.json`, media, or upload settings. The render-gate flag is off unless you explicitly set it in your development config. The version bump separates cache signatures from v7.5.2 and can invalidate versioned render caches; that's expected.

## Validation evidence

The latest build-environment integration run passed **75 tests in 9.50 seconds** after connection to a simulated v7.5.2 project tree with Phase 2 contracts, all required schemas/examples, story-motion planner, and collision QA tests. Compilation passed. Exact test scope and limitations are documented in `VALIDATION_REPORT_PLAN_V2_RUNTIME_GATE.md`.

This was a simulated integration tree in the build environment—not the user's Windows 11/Python 3.11 runtime. The installer reruns its focused suite in the target environment. A real saved-plan test remains the next step.

## Rollback

Use the four timestamped backups reported by the installer for `bot.py`, `rerender_output.py`, `test_plan_v2_quality_policy.py`, and `test_bot_editorial_pro.py`, then remove the added `plan_v2_runtime_gate.py` and `test_plan_v2_runtime_gate.py`. Restoring the previous `PIPELINE_VERSION` can invalidate caches again when the bot runs, which is expected. Leave config, state, media and render artifacts untouched.
