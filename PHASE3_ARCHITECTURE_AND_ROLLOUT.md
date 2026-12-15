# Phase 3 architecture and rollout notes

## Timing contract

Regional alignment returns times relative to a temporary media region. The Phase 3 helpers translate local start/end times to the original full-source timebase by adding the region offset exactly once. Rows are dropped if they have missing/inverted timestamps or fall outside source/region bounds beyond a configurable tolerance. Each row is annotated with `timebase="source"` to prevent another offset pass.

## Boundary contract

Word-level alignment is the trusted mode for strict edits. When the strict switch is active and the source timing is estimated—or a candidate boundary crosses a detected word—the source interval remains unchanged and diagnostics include `phase3_boundary_status="manual_review_required"`. The transition planner propagates the review requirement. An ellipsis is not accepted as terminal sentence punctuation.

## Motion contract

Short smart-reframe paths may stabilize crop keyframes and apply smoothstep easing. The feature-off linear expression retains the prior form. Long-form strict motion validation allows only `push`/`punch_in` with supported semantic reasons, a verified face cue, normalized `face_center`, valid duration and a minimum gap. This is not identity recognition; source/semantic validation is still required. Other overlays pass through the gate.

## Rollout

- Version: `7.5.0` to isolate render cache/signatures.
- Flags default false. Test baseline outputs with all Phase 3 switches off first.
- Enable strict boundaries in a dev config only after confirming word alignment quality. Review, not silently override, the `manual_review_required` items.
- Enable stabilized/eased crop motion and long-form continuity on a short fixture first, then one longer output.
- Keep YouTube upload off until new renders pass technical and visual QA.
