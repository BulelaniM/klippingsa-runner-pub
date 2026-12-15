# SA Viral Bot — Live Research Integration Report

**Date:** 2026-11-13  
**Working Directory:** `C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223`  
**Integration Status:** COMPLETED (Offline Regression & Integration Verified)  
**Safety Status:** Fail-Closed Active (`publication: FORBIDDEN`, `release_gate.status: HOLD`, `real_queue_writes: 0`, `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1`)  

---

## 1. Summary of Completed Integration

The live research architecture has been fully integrated into the investigative documentary engine without modifying functioning offline components or compromising safety gates:

1. **Explicit Opt-In Live Research:**
   - Programmatic: `run_investigation(..., live=True)` and `produce_channel_episode(..., live=True)`.
   - CLI: `python bot.py investigate "<question>" --live` and `python bot.py bible-pipeline --question "<question>" --live`.
   - Default is strictly `live=False` (offline).

2. **Actual Source Retrieval via Existing Research Components:**
   - Ingests leads through `SearchRouter.research_leads()` across 4 query angles: official primary records, investigative journalism, denials/right-of-reply, and footage/interviews.
   - Dispatches polite, domain-paced requests via `SafeFetcher` with SSRF validation, Windows Schannel TLS, and robots compliance.

3. **Genuine Documents & Official PDF Parsing:**
   - Probes official anchor indexes (`https://www.agsa.co.za/reports/mfma-reports`, `https://www.siu.org.za/investigation-reports/`) using `sources/official_index_v845.py:parse_index_html`.
   - Direct download and parsing of official PDFs via `sources/pdf_evidence_v847.py` and fallback stream text extraction. Sets `record_type: "official_document"`, verified SHA-256 fingerprint, and catalogs as `source_document` assets under `CLEARED_DEV_IGNORE_RIGHTS`.

4. **Authentic Video Statements & Timestamp Alignment:**
   - Queries broadcast statements and press briefings via `tools/local_story_research.py`.
   - Normalizes channel metadata, durations, and ISO-8601 UTC timestamps ending in `Z`. Catalogs as `source_video` assets.

5. **Bounded Multi-Hop Lead Following:**
   - `LeadFollower` scans initial findings for cited official instruments (e.g. SIU proclamations, court cases) and right-of-reply denials.
   - Enforces strict execution bounds: `<= 18` network requests, `<= 15 MB` transferred, and `<= 90s` wall-clock timeout.
   - Unresolved leads are recorded in `dossier["investigative_metadata"]["unresolved_leads"]`.

6. **Strict Refusal of Synthetic Fallback in Live Mode:**
   - In `run_investigation(..., live=True)`, if external evidence cannot be retrieved, the engine raises `LiveRetrievalError`.
   - Synthetic mock sources are strictly prohibited in live mode.

7. **Offline Behavior & Full Pipeline Compatibility:**
   - Offline executions (`live=False`) remain 100% deterministic, passing all legacy regression suites.
   - Resulting dossiers conform to `validate_dossier` in `sources/dossier.py` and feed directly into `tools/script_builder.py` and `tools/produce_full_video.py`.

---

## 2. Files Modified

| File | Changes Made |
| :--- | :--- |
| `sources/investigative_engine.py` | Added official index discovery, direct PDF bytes ingest and text extraction, ISO-8601 UTC timestamp sanitizer, verbatim quote slice extractor, fail-closed live network authorization gate (`SA_BOT_ALLOW_LIVE_NETWORK=1`), and strict `LiveRetrievalError` enforcement. |
| `tools/produce_full_video.py` | Updated `claim_verification` metadata tag in `produce_channel_episode` to distinguish `INVESTIGATIVE_DOSSIER_VERIFIED_LIVE` from `INVESTIGATIVE_DOSSIER_VERIFIED_OFFLINE`. |
| `tests/test_investigative_engine.py` | Added 7 comprehensive regression unit tests covering bounded live execution, official PDF extraction, multi-hop following, synthetic refusal, contract compliance, CLI fail-closed behavior, and offline preservation. |

---

## 3. Test & Verification Results

Consolidated offline test suite execution:
```bash
python -m pytest tests/test_investigative_engine.py tests/test_v853_investigation_worklist.py tests/test_v852_claim_candidates.py tests/test_v851_claim_evidence.py tests/test_v847_pdf_evidence.py tests/test_producer_script_manifest.py
```

### Result: **95 passed, 2 skipped in 11.65s**

- `tests/test_investigative_engine.py`: **16 passed** (including 7 new live integration tests).
- `tests/test_v853_investigation_worklist.py`: **24 passed**.
- `tests/test_v852_claim_candidates.py`: **19 passed**.
- `tests/test_v851_claim_evidence.py`: **19 passed**.
- `tests/test_v847_pdf_evidence.py`: **8 passed, 2 skipped** (optional `pypdf` dependency skips).
- `tests/test_producer_script_manifest.py`: **9 passed**.

### CLI Verification:
- **Offline CLI:** `python bot.py investigate "<question>" --channel paper_trail`  
  *Status:* 0 (PASS), saved verified dossier to `dossiers/paper_trail_investigative_dossier.json`, `status: HOLD`, `publication: FORBIDDEN`.
- **Live CLI (Fail-Closed Guard):** `python bot.py investigate "<question>" --channel paper_trail --live`  
  *Status:* 2 (FAIL-CLOSED HOLD), outputs `LIVE_RETRIEVAL_HOLD: LIVE_RESEARCH_NOT_AUTHORIZED`, zero unauthorized network egress, zero queue writes.

---

## 4. Safety & Remaining Blockers

1. **Safety Enforcements:**
   - `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1` enforced.
   - Outbound network egress blocked in DEV without explicit `SA_BOT_ALLOW_LIVE_NETWORK=1`.
   - Real queue writes remain `0`, publication remains `FORBIDDEN`.
2. **Real-World Capability Notice:**
   - **Real-world investigative capability has NOT been claimed or verified.** Verification was conducted against offline deterministic fixtures and mock network adapters.
3. **Remaining Blockers for Live Autonomous Execution:**
   - Operator grant of live research authorization (`SA_BOT_ALLOW_LIVE_NETWORK=1`) with verified external connectivity.
   - Installation of production PDF parsing runtime (`pypdf` or `pymupdf`) in the host Python environment.
