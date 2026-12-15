# Investigative Documentary Engine Integration Report

**Date:** 2026-11-13  
**Status:** COMPLETED (DEV Offline Research & Production Integration)  
**Safety Locks:** `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1`, `release_gate.status: HOLD`, `publication: FORBIDDEN`, `real_queue_writes: 0`  

---

## 1. Summary of Changes

Connected the modular investigative research components in `sources/` into an end-to-end investigative documentary engine accessible from `bot.py` and downstream pipelines:
1. **Open-Ended Question Decomposition (`InvestigativeQuestion`, `decompose_question`):**
   - Transforms open-ended research questions (e.g., *"How did R500M in Tembisa Hospital procurement contracts bypass controls?"*) into structured hypotheses, targeted South African institutional entities (SIU, AGSA, SAPS, NPA), and 4 query angles (official primary records, investigative journalism, denials/right-of-reply, and authentic footage/interviews).
2. **Multi-Hop Lead Following (`LeadFollower`):**
   - Automatically uncovers and schedules investigation of cited official instruments (proclamations, case numbers, tender references), right-of-reply denials, and financial discrepancy leads.
3. **Contradiction & Discrepancy Detection (`ContradictionDetector`):**
   - Compares claims across sources to detect direct negation/denial conflicts, monetary figure discrepancies, and on-record denials. Formulates editorial guidance requiring both accounts to be presented.
4. **Evidence Verification & Provenance Analysis (`EvidenceVerifier`):**
   - Employs `sources/provenance.py` dependency graphs (`build_graph`, `claim_independence`) to detect circular wire reporting (e.g. syndicated wire copies attributing the same police statement) and assess claims using `sources/claim_assessment.py` (classifying truth vs occurrence).
5. **Authentic Media Discovery (`MediaDiscovery`):**
   - Catalogs official documents (`source_document`), on-the-record broadcast interviews (`source_video`), and contextual evidence cards (`evidence_card`), tagging assets with rights status `CLEARED_DEV_IGNORE_RIGHTS` (release HOLD).
6. **Dossier Builder (`InvestigativeEngine`):**
   - Assembles and validates full dossiers conforming strictly to `validate_dossier` schema in `sources/dossier.py`.
7. **Pipeline & CLI Integration:**
   - Added `python bot.py investigate "<question>"` with `--channel`, `--output`, `--render`, `--format`, and `--target-seconds` options.
   - Connected investigative questions and pre-built dossiers to `run_bot_bible_pipeline` in `bot.py` and `produce_channel_episode` in `tools/produce_full_video.py`.
   - Wired investigative dossier evidence directly into script narrative pools in `tools/script_builder.py`.

---

## 2. Files Modified & Created

- **Created:** `sources/investigative_engine.py` (Core engine: question decomposition, lead following, contradiction detection, evidence verification, media discovery, dossier generation).
- **Created:** `tests/test_investigative_engine.py` (9 offline regression unit tests covering all components and safety locks).
- **Modified:** `bot.py` (Added `investigate` CLI command, updated `bible-pipeline` to support `--question` and `--investigative-dossier`, forwarded parameters in `run_bot_bible_pipeline`).
- **Modified:** `tools/produce_full_video.py` (Integrated `investigative_question` and `investigative_dossier_path` to load/build dossiers for episode production).
- **Modified:** `tools/script_builder.py` (Injected investigative dossier claims, timeline, contradictions, and quotes into narrative pools).

---

## 3. Test & Verification Evidence

Consolidated offline regression run:
```bash
python -m pytest -o pythonpath=. tests/test_investigative_engine.py tests/test_v853_investigation_worklist.py tests/test_v852_claim_candidates.py tests/test_v851_claim_evidence.py tests/test_producer_script_manifest.py
```
- **Results:** 80 passed in 5.62s.
  * `tests/test_investigative_engine.py`: 9 passed
  * `tests/test_v853_investigation_worklist.py`: 24 passed
  * `tests/test_v852_claim_candidates.py`: 19 passed
  * `tests/test_v851_claim_evidence.py`: 19 passed
  * `tests/test_producer_script_manifest.py`: 9 passed

CLI verification:
```bash
python bot.py investigate "How did R500M in Tembisa Hospital procurement contracts bypass controls?" --channel paper_trail
```
- **Output:** Dossier saved to `dossiers/paper_trail_investigative_dossier.json`, `sources_count: 2`, `claims_count: 2`, `contradictions_count: 1`, `beats_count: 5`, `release_gate.status: HOLD`, `publication: FORBIDDEN`.

---

## 4. Safety & Scope Guard

- All tests and executions were strictly offline using synthetic fixtures and deterministic mocks.
- Production publication remains hard-blocked (`publication: FORBIDDEN`, `real_queue_writes: 0`, `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1`).
- Real-world investigative capability has NOT been claimed: verification was performed exclusively against offline synthetic fixtures and deterministic engines.

---

## 5. Next Steps / Remaining Work

1. Authorize live network queries through SafeFetcher with rate-limiting and robots compliance when moving beyond offline DEV mode.
2. Connect external PDF document fetcher to live AGSA/SIU repositories under operator opt-in.
3. Wire Whisper soundbite timestamps to automatically extract clip windows from discovered broadcast videos.
