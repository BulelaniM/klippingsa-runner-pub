# Unified Plan V3 development implementation

The 26 October ZIP master and both addenda are incorporated into this development checkout. Cold Joburg retains its original true-crime/current-affairs strategy. Incident reconstruction is an additional optional format. Paper Trail retains its investigative identity and optionally explains court cases and statutes. Five tier IDs, concurrent rendering and the shared Gemini scheduler remain in place.

All 27 switches in `config/plan_v3_features.json` default to false. This file contains switches only; credentials and account configuration stay in their existing stores. Optional modes require explicit channel strategy fit and an evidence dossier. Enabling a switch does not certify evidence, rights, account eligibility or media quality.

| Area | Implemented entry points | Opt-in switches |
| --- | --- | --- |
| Evidence | immutable claim/beat ledger, exact-script critic, currencies, corrections | CLAIM_LEDGER |
| Models | capability catalog, shared request budget and scheduler, free entitlement proof | CAPABILITY_ROUTER |
| Graphics | native paper/receipt/timeline/financial boards, caption-ID highlight events | TACTILE_COMPOSITOR, EVIDENCE_BOARDS, VISUAL_QA |
| Source imagery | existing contextual asset consumer, local rights checks and entity vault | CONTEXTUAL_CUTOUTS, RIGHTS_GUARDIAN, SA_ASSET_VAULT |
| Portrait edits | verified supplied active-speaker regions, conditional distinct panels, safe letterbox | FACE_TRACKING, SHORTS_TRIPLE_STACK |
| Audio and voices | two-pass final mix verification; pinned local channel voice artifacts | AUDIO_MASTERING, CHANNEL_BRANDING |
| Optional incident format | bounded public lead search, provenance, reconstruction, observation HUD, supplied blur regions | INCIDENT_LOCATOR, INCIDENT_RECONSTRUCTION, TACTICAL_HUD, SAFETY_BLUR |
| Optional legal formats | document hashes, bounded quotes, versioned statute text, qualified scenarios | LEGAL_EXPLAINER, STATUTE_EXPLAINER |
| Existing recipes | transcript/spine/duration gates; durable Feature Story Bible | RECIPE_GATES |
| Delivery | native thumbnail alternatives/covers, measured chapters, private metadata, read-only review | THUMBNAIL_ENGINE, YOUTUBE_PACKAGER, REVIEW_CONTACT_SHEET |
| State | hash-checked stages, uncertain-upload reconciliation, per-output artifacts | DURABLE_JOBS |
| Operations | dry-run temp-file selection, reversible quarantine, manual observed analytics | STORAGE_JANITOR, STORAGE_QUARANTINE, ANALYTICS_FEEDBACK |
| Reuse | shared research with distinct channel-specific angles | CROSS_CHANNEL_DOSSIER_REUSE |

Every switch above has the `ENABLE_` prefix. Existing research controls are documented in `README_FREE_RESEARCH.md`.

## Local commands

Run from this development directory:

```powershell
python bot.py newsroom status
python bot.py newsroom prepare dossiers/example.json --channel cold_joburg --format existing --tier 3 --enable ENABLE_CLAIM_LEDGER --enable ENABLE_TACTILE_COMPOSITOR
python scripts/verify_unified_update.py
python scripts/build_unified_example.py
python scripts/package_unified_update.py
```

`prepare` makes local evidence, scripts, graphics and manifests. It does not render or upload a video. Optional incident/legal formats additionally need the corresponding flags and an explicit `approved_editorial_formats` dossier entry. Legal documents need verified body hashes and supported excerpts. `incident-scan` is an explicit network-capable discovery command, never part of the offline campaign.

`newsroom maintenance job.json --enable ENABLE_STORAGE_JANITOR` is dry-run. Moving eligible temporary files additionally requires `--quarantine --enable ENABLE_STORAGE_QUARANTINE`. Eligibility requires a verified retained master and private receipt, no active lease, minimum 72-hour age and any configured free-disk condition. There is no irreversible purge. `newsroom restore manifest.json` restores the quarantined files. Sources, tokens, databases and retained masters are protected.

## Voice configuration

Non-Klipping channel branding requires `channel_voice_profiles.<channel>.<long|short>` with an explicit voice label, engine order and engine-specific artifacts. Piper requires `model_path`, `config_path` and their `<key>_sha256` values; the JSON must be the model's `.onnx.json` companion. Chatterbox requires `reference_audio` with its hash, verified reference permission, a local `model_cache` and a complete relative-path `cache_sha256` map. All paths stay in the development root. The branded path supports only these local engines, sets offline cache controls for Chatterbox and has no foreign-channel fallback. It never downloads a voice/model. Missing artifacts block synthesis. Existing voices remain unchanged with the flag off. No real TTS was run in this campaign.

## Meaning of verification

`VERIFIED_OFFLINE` means fixture/schema/contract validation. It does not mean a real event, holding, statute, face, permission or API account was independently verified. Supplied face/sensitive-region hints are supported; automatic reliable face/safety detection is not claimed. Unknown regions/captions fall back safely or request review. Timed highlights need matching source word IDs and actual Python timings; unavailable timings remain static. Thumbnail variants without permitted real imagery use neutral source-led cards, not fabricated subjects.

The exact deterministic script critic rejects changed claims and qualifiers. It is not an independent model fact-check. Documentary and real media decode/audio gates remain necessary. Podcast montage generation remains incomplete; recipe validation does not manufacture a montage. Candidate model providers without implemented, verified free routes remain unavailable. No live law, rights, OAuth, free-tier entitlement, feed availability or Windows saved-state collector was verified.

## Deployment and rollback

The generated package is a guarded development delta with original and continuation hashes, backups, diffs, regression evidence and production preconditions. Development and production bases differ: never extract it over production. Port reviewed changes into a separate checkout after separate deployment authorization; keep all optional switches, tasks and worker triggers disabled. Preserve credentials/config/media and take atomic file plus SQLite backups. Rollback restores those snapshots and rechecks hashes with triggers disabled. No task activation, app shutdown, real upload or production mutation is authorized by these commands or this guide.
