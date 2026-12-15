# SA Viral Bot — Real Investigation Readiness Gate

**Date:** 2026-11-13  
**Target Working Directory:** `C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223`  
**Evaluation Scope:** Verification of the investigative engine for genuine real-world, evidence-led documentary investigation.  
**Readiness Verdict:** **NOT READY FOR LIVE AUTONOMOUS EXECUTION**  
*(The offline investigative engine, schema validator, contradiction detector, and provenance graph are fully implemented and passing 71 regression tests. However, live retrieval is currently unwired in the main entrypoint, configuration gates remain locked, and live research authorization has not yet been granted.)*

---

## 1. Executive Summary & Readiness Assessment

| Area | Status | Evidence / Notes |
| :--- | :--- | :--- |
| **Question Decomposition** | **READY** | Deterministic entity extraction, sub-question expansion, and 4 query angles (`sources/investigative_engine.py:decompose_question`). |
| **Contradiction Detection** | **READY** | Automated detection of direct negations, monetary figure discrepancies (e.g., R500M vs R850M), and on-record denials (`sources/investigative_engine.py:ContradictionDetector`). |
| **Evidence Ledger & Schema** | **READY** | 100% compliant with canonical `validate_dossier` contract (`sources/dossier.py`). Preserves source URLs, quotes, timeline, and risk flags. |
| **Provenance Graph & Anti-Syndication** | **READY** | Tarjan SCC dependency graph detects circular reporting and wire attribution (`sources/provenance.py:build_graph`, `claim_independence`). |
| **Offline Pipeline Regression** | **READY** | 71/71 tests passing (`test_investigative_engine.py`, `test_v853_investigation_worklist.py`, `test_v852_claim_candidates.py`, `test_v851_claim_evidence.py`). |
| **Live External Web Retrieval** | **NOT READY (UNWIRED)** | `run_investigation()` defaults to synthetic source fixtures when `sources is None`. It is not yet connected to `SearchRouter.research_leads()`. |
| **Official PDF & Document Extraction** | **NOT READY (UNWIRED)** | Standalone modules (`official_index_v845.py`, `pdf_evidence_v847.py`) exist but are not invoked in `investigative_engine.py`. |
| **Live Network Configuration** | **BLOCKED** | `config/search.json` has `article_fetch_enabled: false` and `use_multi_source: false`. Operator authorization required. |
| **Safety Locks & Guardrails** | **LOCKED (HOLD)** | Hard-coded fail-closed: `publication: FORBIDDEN`, `real_queue_writes: 0`, `release_gate.status: HOLD`. |

---

## 2. Trace of Available Discovery & Verification Tools

### 2.1 Primary Documents, Government Records & Court Filings
- **Index Discovery:** `sources/official_index_v845.py` parses official anchor indexes from AGSA (`https://www.agsa.co.za/reports/mfma-reports`) and SIU (`https://www.siu.org.za/investigation-reports/`).
- **Triage & Classification:** `sources/evidence_triage_v846.py:classify_lead()` categorizes links into `OFFICIAL_PDF_LINK_UNOPENED`, `OFFICIAL_INDEX_NAVIGATION`, and `OFFICIAL_HTML_CANDIDATE_UNOPENED`.
- **PDF Extraction:** `sources/pdf_evidence_v847.py` parses official PDFs in an isolated, timeout-bounded subprocess via `SafeFetcher`.
- **Search Routing:** `sources/search_router.py:SearchRouter` routes queries across official hosts (`gov.za`, `siu.org.za`, `agsa.co.za`, `saflii.org`, `judiciary.org.za`, `parliament.gov.za`).
- *Status:* Implemented in standalone modules; **needs wiring into `investigative_engine.py`**.

### 2.2 Original Interviews, Speeches & Video Statements
- **YouTube / Podcast Intake:** `tools/local_story_research.py:search()` invokes `yt_dlp` (`extract_info('ytsearch...')`) to query video metadata, descriptions, and upload dates.
- **Metadata Normalization:** `tools/local_story_research.py:normalize_info()` filters out control videos, validates duration (22s to 5400s), and cleans uploader/channel names.
- **Media Cataloging:** `sources/investigative_engine.py:MediaDiscovery.catalog_assets()` tags discovered broadcast videos with visual roles (`primary_footage`) and rights status `CLEARED_DEV_IGNORE_RIGHTS`.
- *Status:* Operational via `yt_dlp`; **requires dynamic query execution from the open-ended question**.

### 2.3 Transcript Extraction & Millisecond Timestamp Matching
- **Subtitle / Transcript Intake:** `sources/full_source_resolver.py:FullSourceResolver` runs `yt_dlp` with `--skip-download` to extract timed subtitles.
- **Fuzzy Phrase Alignment:** `sources/full_source_resolver.py:fuzzy_phrase()` matches target word windows against rolling subtitle entries with SequenceMatcher (minimum ratio >= 88%) to determine exact `start` and `end` timestamps.
- **Audio/Visual Cut Snapping:** `bot.py` and `tools/footage_planner.py` snap footage boundaries to caption edges.
- *Status:* Working logic exists in `sources/full_source_resolver.py`; **ready to connect to video discovery**.

### 2.4 Cross-Source Corroboration, Contradictions & Lead Following
- **Contradiction Detection:** `sources/investigative_engine.py:ContradictionDetector.find_contradictions()` compares claim pairs for direct negation, numerical variance (e.g. R500M vs R850M), and on-record denials.
- **Claim Assessment:** `sources/claim_assessment.py:assess()` classifies `truth_status` (`ESTABLISHED_BY_OFFICIAL_RECORD`, `ALLEGED`, `DISPUTED`, `UNKNOWN`) and `occurrence_status` (`ON_RECORD_OFFICIAL`, `SAID_ON_CAMERA`, `REPORTED_BY_ROOTS`, `UNSOURCED`).
- **Closed Worklist Generation:** `sources/investigation_worklist_v853.py:compile_worklist()` compiles actionable research tasks without hallucinating facts.
- *Status:* **Fully operational and verified offline**.

### 2.5 Relationship Mapping & Chronological Reconstruction
- **Provenance Graph:** `sources/provenance.py:build_graph()` constructs a directed graph using Tarjan's Strongly Connected Components algorithm, identifying `SHARED_CREDITED_UPSTREAM`, `NAMED_ATTRIBUTION`, and `LATER_NEAR_DUPLICATE`.
- **Claim Independence:** `sources/provenance.py:claim_independence()` calculates independent root groups and flags circular wire syndication.
- **Chronology Check:** `sources/full_source_resolver.py:chronological_check()` verifies event dates against publication timestamps to detect archival resurfacing.
- *Status:* **Fully operational and verified offline**.

---

## 3. Evidence Ledger Integrity Check

Inspection of `sources/investigative_engine.py` and `sources/dossier.py` confirms that the evidence ledger faithfully preserves:
1. **Source URLs:** Exact canonical HTTPS URLs without credentials or secret query parameters (`_public_url` validation).
2. **Primary Passages:** Verbatim excerpts stored in `article_excerpt` and `text_excerpt_unverified`; verbatim quotes strictly limited to <= 25 words matching the source substring.
3. **Publication Timestamps:** Validated ISO-8601 UTC dates ending in `Z` (`published_at`, `timeline[i].at`).
4. **Authors & Outlets:** Preserved publisher metadata (`outlet`, `publisher`, `cited_entities`).
5. **Truth & Occurrence Confidence:** Scored via `claim_assessment.py` into distinct truth and occurrence states. Repetition is explicitly rejected as proof of truth.
6. **Source Independence:** Documented via `provenance_audit.independent_root_count` and `claim_independence_verified`.
7. **Visual Evidence Candidates:** Discovered documents, video clips, and evidence cards cataloged in `investigative_metadata.discovered_media` with SHA-256 fingerprints.

---

## 4. Key Blockers Before Live Execution

1. **Synthetic Fixture Decoupling:**  
   In `sources/investigative_engine.py:run_investigation()`, lines 643-670 automatically generate synthetic mock sources when `sources is None`. To retrieve live data, an opt-in live search branch must be wired to `SearchRouter.research_leads()` and `SafeFetcher`.
2. **Search Configuration Flags:**  
   `config/search.json` currently has:
   ```json
   {
     "use_multi_source": false,
     "article_fetch_enabled": false,
     "paid_request_budget": 0
   }
   ```
   Live fetching requires enabling `article_fetch_enabled: true` under controlled operator opt-in.
3. **Official PDF Downloader Opt-In:**  
   `sources/pdf_evidence_v847.py` requires an explicit `--allow-live-pdf-downloads` CLI flag to pull remote PDFs through `SafeFetcher`.
4. **Owner Live Authorization:**  
   The project requires explicit operator authorization before initiating live network requests or spending any API allowance.

---

## 5. Bounded Execution Plan for Tembisa Hospital Investigation

### Target Investigative Question
> *"What can public evidence establish about procurement irregularities at Tembisa Hospital, the people and organizations involved, and how oversight mechanisms responded?"*

### Neutrality & Due Process Standard
The investigation must strictly preserve the distinction between:
- **Official Findings:** Confirmed by SIU proclamations, Special Tribunal orders, or AGSA reports (`ESTABLISHED_BY_OFFICIAL_RECORD`).
- **Attributed Allegations:** Statements by whistleblowers or media reporting that remain subject to investigation (`ALLEGED`).
- **Disputed Facts & Denials:** Contradictions between reported figures or formal defenses submitted by implicated entities (`DISPUTED`).
- *No person or entity may be characterized as guilty without a certified judicial or tribunal finding.*

### Proposed 5-Step Workflow
```
[Step 1: Decompose Question]
       │
       ▼
[Step 2: Polite Search via SearchRouter]
       │  (4 query angles: SIU/AGSA primary, Daily Maverick/News24, right of reply, footage)
       ▼
[Step 3: SafeFetcher Article & Document Ingest]
       │  (Rate-limited Schannel/WindowsTLS, robots.txt, 2.0s pacing, max 6 articles, max 2 PDFs)
       ▼
[Step 4: Evidence Analysis & Contradiction Detection]
       │  (Extract R500M / R850M variances, negation pairs, SIU preservation orders, denials)
       ▼
[Step 5: Verified Dossier Compilation & Hold Gate]
          (validate_dossier check, release_gate.status = HOLD, publication = FORBIDDEN)
```

---

## 6. Resource Limits & Cost Caps

| Resource | Proposed Cap | Safety Mechanism |
| :--- | :--- | :--- |
| **Max HTTP Network Requests** | **18 requests** | Capped across search queries (4), article fetches (6), PDF checks (2), and video metadata (6). |
| **Domain Pacing** | **>= 2.0s per host** | Enforced by `sources/http_safe.py:SafeFetcher._pace()`. |
| **Max Download Payload** | **15 MB total** | Max 1 MB per HTML article; max 3 MB per official PDF (`sources/pdf_evidence_v847.py`). |
| **Paid API Cost** | **$0.00 (Zero)** | Use only free public endpoints (Google News RSS, GDELT, SIU/AGSA public index). Zero paid Gemini or SerpApi calls. |
| **Total Wall-Clock Timeout** | **90 seconds** | Subprocess and socket timeouts enforced by `SafeFetcher` and `curl.exe`. |
| **Queue / Upload Gate** | **0 writes / PRIVATE** | `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1`, `publication: FORBIDDEN`. |

---

## 7. Proposed Live Test Commands

Once live research authorization is granted:

### Stage 1: Single-Provider Read-Only Probe
```powershell
$env:SA_BOT_NO_UPLOAD="1"; $env:SA_BOT_NO_PUBLISH="1"
python bot.py search "Tembisa Hospital SIU investigation" --hours 72 --json
```

### Stage 2: Official Document Index Triage
```powershell
python -m sources.official_index_v845 --probe
```

### Stage 3: Bounded Live Investigation (Dry-Run / Hold)
```powershell
python bot.py investigate "What can public evidence establish about procurement irregularities at Tembisa Hospital, the people and organizations involved, and how oversight mechanisms responded?" --channel paper_trail --output dossiers/tembisa_live_investigation.json
```

---

## 8. Acceptance Criteria for Live Readiness

1. **Wiring:** `run_investigation()` seamlessly invokes `SearchRouter.research_leads()` when live mode is flagged, falling back safely if offline.
2. **SSRF & DNS Safety:** All outbound requests route through `SafeFetcher` with verified public IP pinning and Windows Schannel TLS.
3. **Attribution Neutrality:** Every allegation is accompanied by its source outlet, and formal denials/responses are automatically paired as contradictions.
4. **Dossier Compliance:** The resulting live JSON file passes `validate_dossier()` without manual intervention.
5. **Zero Leakage:** No uploads, no public queue entries, and zero unauthorized billing charges.
