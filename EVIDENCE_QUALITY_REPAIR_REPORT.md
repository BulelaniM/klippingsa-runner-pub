# Evidence Quality Repair Report — Paper Trail Documentary Engine

**Date:** 2026-11-14  
**Working Directory:** `C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223`  
**Mission:** Repair evidence selection, contradiction reasoning, media verification, and documentary structure without rewriting the research pipeline.  
**Safety Status:** Fail-Closed Active (`publication: FORBIDDEN`, `release_gate.status: HOLD`, `real_queue_writes: 0`, `SA_BOT_NO_UPLOAD=1`, `SA_BOT_NO_PUBLISH=1`).

---

## 1. Executive Summary of Corrections

The evidence selection and documentary reasoning of the investigative documentary engine have been repaired and verified against the regression input `dossiers/paper_trail_investigative_dossier.json` (pre-repair backup preserved at `dossiers/paper_trail_investigative_dossier.backup_pre_repair.json`):

1. **Source Relevance & Demarcation:**
   - Implemented `assess_source_relevance()` in `sources/investigative_engine.py` requiring a demonstrable direct relationship between candidate sources and the central investigative inquiry.
   - Rejected unrelated cases (UIF/TERS Ambleton Farm fraud, SAA-Flyfofa dry-leasing, SARS branch appointment booking, generic cellphone video op-eds) and 10 irrelevant YouTube broadcast search returns from case evidence.
   - Isolated contextual statutory material (Public Audit Act, AGSA Audit Insights, AGSA Audit Methodology) and explicitly labelled them as `relevance: "background"`, `is_background: True`. Contextual background is barred from serving as proof of case-specific allegations.

2. **Strict Contradiction Verification:**
   - Overhauled `ContradictionDetector.find_contradictions()` to compare statements only when referring to the **same factual proposition, entity, event, transaction, and relevant period**.
   - Eliminated false discrepancies across disparate matters: the R13 million UIF/TERS farm preservation order and the R100,000 Tembisa bribe forfeiture are recognized as distinct cases/transactions and are NOT flagged as contradictory (`contradictions_count: 0`).
   - Preserved original verbatim statements, source attribution, and neutral editorial guidance.

3. **Original Footage & Video Excerpt Verification:**
   - Separated discovered video leads from verified usable excerpts in `MediaDiscovery.catalog_assets()`.
   - Prevented promotion of videos to `case_specific_video_verified` merely because a search query returned them. Promotion now requires verified speaker/context and verified transcript/content evidence showing case relevance.
   - Removed invented 45.0-second durations and invented clip timestamps; unknown durations and timestamps remain `None`.
   - Marked unverified/unavailable video candidates honestly (`footage_status: "unavailable"`, `usable_excerpt_verified: False`, `visual_basis: "unverified_search_candidate"`).
   - Ensured all 10 irrelevant YouTube search results are rejected and not approved as case footage.

4. **Primary-Source Prioritization & Substantive Lead Extraction:**
   - Prioritized primary official documents: SIU Proclamation 136 of 2023 investigation report, Special Tribunal preservation orders (Hangwani Maumela syndicate), and NPA asset forfeiture orders.
   - Refined `LeadFollower` to filter out broad keyword noise ("case against", "case is", "report alleging") and extract substantive legal instruments (proclamations, tribunal rulings, specific contract notices).
   - Preserved open investigative leads in `unresolved_leads`.

5. **Publication vs. Retrieval Dates:**
   - Separated publication dates from retrieval timestamps: `published_at` records verified article/document publication datetimes, while `retrieved_at` records the fetch/capture timestamp.
   - Terminated clock fallback (`datetime.now(UTC)` / `fetched_at` substitution) in `_clean_iso_published()`; sources without verified publication dates remain `published_at: None`.
   - Timeline entries are strictly limited to verified publication/event dates and sorted chronologically.

6. **Evidence-Driven Documentary Structure & Narration:**
   - Reconstructed 5 evidence-driven documentary beats anchored strictly in documented findings:
     * **B01 (Act 1: The Question):** Grounds the investigation in the SIU inquiry and public evidence question (`SRC-13778087ed36`).
     * **B02 (Act 2: The Paper Trail):** Documents procurement bypasses, Babita Deokaran's disclosures, and Stefan Govindraju tender probes (`SRC-e747b9da4b12`).
     * **B03 (Act 3: Key Revelations):** Details Special Tribunal preservation orders over R503 million in syndicate assets and NPA bribe forfeitures (`SRC-13778087ed36`).
     * **B04 (Act 4: Status of Right of Reply):** Replaced fabricated party confrontation with documented reality: notes that while the Special Tribunal ordered full asset disclosure under oath, formal right of reply from implicated parties remains absent from the public docket. Linked strictly to case sources, barring generic AGSA guidance pages from proving right of reply.
     * **B05 (Act 5: Unanswered Questions):** Focuses on tracing the eight hidden luxury vehicles and recovering public healthcare funds (`SRC-13778087ed36`).
   - Added `verify_documentary_narration()` to automatically reject narration making claims unsupported by linked evidence.

---

## 2. Regression Input & Repaired Evidence Ledger

Regression input: `dossiers/paper_trail_investigative_dossier.json` (Preserved pre-repair backup at `dossiers/paper_trail_investigative_dossier.backup_pre_repair.json`).

### Evidence Ledger Summary

| Source ID | Title | Relevance / Status | Published At | Retrieved At |
| :--- | :--- | :--- | :--- | :--- |
| `SRC-13778087ed36` | SIU pursues finding eight luxury cars Hangwani Maumela has allegedly hidden | **Retained (Case-Specific)** | `2026-11-02T07:06:08Z` | `2026-11-13T22:24:41Z` |
| `SRC-e747b9da4b12` | tembisa hospital looting who stefan govindraju | **Retained (Case-Specific)** | `2026-09-30T08:00:00Z` | `2026-11-13T21:54:58Z` |
| `SRC-8767dda7c149` | npa secures forfeiture order r100k bribe linked tembisa hospital corruption | **Retained (Case-Specific)** | `2026-11-03T17:45:00Z` | `2026-11-13T21:55:00Z` |
| `SRC-ec139b02b4f0` | Public Audit Act | **Retained (Background)** | `2019-04-01T00:00:00Z` | `2026-11-13T21:55:07Z` |
| `SRC-8d375cdfb202` | Audit insights | **Retained (Background)** | `None` (Unknown) | `2026-11-13T21:55:09Z` |
| `SRC-c5f2a945e738` | Audit methodology and related guidance - CWC | **Retained (Background)** | `None` (Unknown) | `2026-11-13T21:55:11Z` |
| `SRC-8c2812a4a39b` | SIU order freezing farm linked to R13M UIF TERS fraud | **Rejected (Unrelated Case)** | N/A | N/A |
| `SRC-52786f860ebc` | SIU judgment R85M SAA-Flyfofa dry-leasing contract | **Rejected (Unrelated Case)** | N/A | N/A |
| `SRC-1a0a0698b715` | Cellphone videos as evidence commentary | **Rejected (Generic Op-Ed)** | N/A | N/A |
| `SRC-5ff534d19cb6` | Guide to book appointment at SARS branch | **Rejected (Unrelated Guide)**| N/A | N/A |
| `SRC-878b5f631d87` .. `SRC-086444e7d246` (10 YouTube videos) | 10 Broadcast Videos (PNG virus, WHO boss, driving rules, floods, Fadiel Adams, Matt Hancock, Nashville, UK care homes, whistleblower, Boris Johnson) | **Rejected (Unrelated / Unverified Footage)** | `None` | N/A |

- **Admitted Sources Count:** 6 (3 Case-Specific + 3 Contextual Background)
- **Rejected Sources Count:** 14 (4 Unrelated Cases/Guides + 10 Irrelevant Video Broadcasts)
- **Contradictions Count:** 0 (False UIF/TERS vs Tembisa contradiction eliminated)
- **Approved Case Video Footage Count:** 0 (All 10 YouTube candidates marked `unavailable` / `unverified_search_candidate`)
- **Documentary Beats Count:** 5 (Evidence-driven, 0 narration violations)
- **Schema Validation:** Strict PASS via `validate_dossier()`

---

## 3. Verification & Consolidated Regression Test Results

Consolidated offline regression run:
```bash
python -m pytest tests/test_investigative_engine.py tests/test_v853_investigation_worklist.py tests/test_v852_claim_candidates.py tests/test_v851_claim_evidence.py tests/test_v847_pdf_evidence.py tests/test_producer_script_manifest.py
```

### Result: **103 passed in 13.64s**

- `tests/test_investigative_engine.py`: **22 passed** (including 7 new regression tests).
  1. `test_ten_irrelevant_youtube_results_not_approved_as_case_footage`: PASS. Proves none of the 10 YouTube search returns are approved as case footage or marked `case_specific_video_verified`.
  2. `test_uif_ters_and_tembisa_not_flagged_as_contradictory`: PASS. Proves the R13M UIF/TERS farm order and R100k Tembisa bribe are not flagged as contradictory.
  3. `test_generic_agsa_guidance_cannot_prove_case_specific_right_of_reply`: PASS. Proves generic AGSA guidance pages are labelled as background and cannot prove a case-specific right of reply.
  4. `test_unknown_dates_and_clip_timestamps_remain_unknown`: PASS. Proves unknown dates return `None` rather than current clock time, and unverified video timestamps remain `None`.
  5. `test_genuine_relevant_evidence_retained`: PASS. Proves genuine SIU, eNCA, and NPA Tembisa evidence is preserved.
  6. `test_unsupported_documentary_narration_rejected_or_revised`: PASS. Proves narration claiming unrecorded responses is rejected, and documentary beats reflect actual public findings.
  7. `test_legacy_offline_and_live_safety_protections_intact`: PASS. Proves `publication: FORBIDDEN`, `real_queue_writes: 0`, and `release_gate.status: HOLD`.
- `tests/test_v853_investigation_worklist.py`: **24 passed**.
- `tests/test_v852_claim_candidates.py`: **19 passed**.
- `tests/test_v851_claim_evidence.py`: **19 passed**.
- `tests/test_v847_pdf_evidence.py`: **10 passed**.
- `tests/test_producer_script_manifest.py`: **9 passed**.

---

## 4. Files Modified & Created

| Path | Status | Role |
| :--- | :--- | :--- |
| `sources/investigative_engine.py` | Modified | Added source relevance classification (`assess_source_relevance`), strict contradiction reasoning (`ContradictionDetector`), candidate footage verification (`MediaDiscovery`), documentary narration verification (`verify_documentary_narration`), date/timestamp separation (`_clean_iso_published`, `_extract_text_publication_date`), and full dossier quality repair (`repair_investigative_dossier`). |
| `tests/test_investigative_engine.py` | Modified | Added 7 regression unit tests covering all required repairs; updated CLI test to use isolated output path. |
| `dossiers/paper_trail_investigative_dossier.backup_pre_repair.json` | Created | Preserved pristine backup of the pre-repair regression input. |
| `dossiers/paper_trail_investigative_dossier.json` | Modified | Updated with repaired, validated evidence ledger. |
| `EVIDENCE_QUALITY_REPAIR_REPORT.md` | Created | Consolidated repair documentation. |

---

## 5. Safety Locks & Remaining Limitations

1. **Safety Enforcements:**
   - Offline execution only. Zero live network calls, paid API invocations, or cloud offloads occurred.
   - Hard locks remain active: `publication: FORBIDDEN`, `real_queue_writes: 0`, `release_gate.status: HOLD`.
2. **Remaining Real-World Limitations:**
   - Discovered video clips from search remain in `unverified_video_candidates` until timed Whisper/subtitle transcription confirms exact spoken soundbite boundaries.
   - Background statutory documents (Public Audit Act, AGSA methodology) provide regulatory context only and are intentionally isolated from case-specific findings.
   - Genuine right of reply for implicated syndicate members remains unrecorded on the public docket and is documented as an open investigative matter.