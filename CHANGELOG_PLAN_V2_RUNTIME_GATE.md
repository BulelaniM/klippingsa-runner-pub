# Changelog — Plan V2 Render-Boundary Integration v7.6.0

- Connects Plan V2 validation to the normal render boundary and the saved-plan rerender boundary behind `plan_v2_render_gate_enabled` (default false).
- Adds a conservative legacy-plan adapter for primary clip structure; writes validation artifacts under `work/plan_v2_runtime_gate/`.
- Adds a strict publication mode that requires manually reviewed contracts, approved beat/claim status, cleared local assets, matching saved-plan digest, and explicit mapping coverage for legacy clips/cards/visuals/overlays/effects.
- Bumps `PIPELINE_VERSION` to 7.6.0 for cache/signature separation.
- Adds 10 new unit tests for opt-in behavior, legacy mapping, range checks, draft bundle outputs, and strict publication review/binding.
- Labels draft reports as structural-only and states coverage separately so a draft cannot be mistaken for publication approval.
- Installer preflights all required Phase 2 schemas/examples and runs collision-analyzer regression tests too. Latest combined simulated-tree result: 75 passed.
- Does not change or replace config, environment, state, media or upload settings; the feature remains disabled by default.
