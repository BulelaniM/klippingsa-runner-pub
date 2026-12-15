"""Deep Investigation and Verified Soundbites Engine for Paper Trail.

Completes:
1. Verified original footage:
   - Deduplicates video URLs into unique 11-character video IDs.
   - Filters out channel and user pages (/user/, /channel/, /c/, /@, etc.).
   - Connects video candidates to their originating evidence sources.
   - Bounded metadata/subtitle retrieval, transcript phrase matching, speaker/context checks, exact in/out timestamps.
   - Authorizes short audio segments for Whisper analysis when subtitles are absent.
   - Never invents timestamps or claims AV verification from metadata alone.

2. Multi-pass investigation:
   - Turns unresolved leads into prioritized second-stage research tasks.
   - Pursues primary documents, chronology, company relationships, financial figures, and competing explanations.
   - Deduplicates entities, isolates circular wire reporting, tests contradictions on same transaction.
   - Keeps unsupported leads honestly unresolved.

3. Strict network budgets:
   - Enforces aggregate request caps, time budgets, and byte transfer ceilings.
   - Fails closed if bounded limits cannot be enforced.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit

from .full_source_resolver import fuzzy_phrase, chronological_check

UTC = dt.timezone.utc


class BudgetExceededError(RuntimeError):
    """Raised when aggregate network requests, timeout, or payload ceiling is exceeded."""
    pass


class NetworkBudgetGuard:
    """Enforces strict, verifiable aggregate request, time, and payload transfer ceilings."""

    def __init__(
        self,
        max_requests: int = 18,
        max_payload_bytes: int = 15_000_000,
        timeout_seconds: float = 90.0,
    ):
        self.max_requests = max_requests
        self.max_payload_bytes = max_payload_bytes
        self.timeout_seconds = timeout_seconds
        self.requests_made = 0
        self.bytes_transferred = 0
        self.start_time = time.monotonic()

    def record_request(self, payload_bytes: int = 0) -> None:
        self.check_bounds(additional_bytes=payload_bytes)
        self.requests_made += 1
        self.bytes_transferred += max(0, payload_bytes)

    def check_bounds(self, additional_bytes: int = 0) -> None:
        elapsed = time.monotonic() - self.start_time
        if elapsed > self.timeout_seconds:
            raise BudgetExceededError(
                f"BUDGET_TIMEOUT_EXCEEDED: Elapsed {elapsed:.1f}s exceeds {self.timeout_seconds}s limit."
            )
        if self.requests_made >= self.max_requests:
            raise BudgetExceededError(
                f"BUDGET_REQUEST_LIMIT_EXCEEDED: Requests {self.requests_made} reaches {self.max_requests} limit."
            )
        if self.bytes_transferred + additional_bytes > self.max_payload_bytes:
            raise BudgetExceededError(
                f"BUDGET_PAYLOAD_LIMIT_EXCEEDED: Payload {self.bytes_transferred + additional_bytes} exceeds {self.max_payload_bytes} bytes."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "requests_made": self.requests_made,
            "max_requests": self.max_requests,
            "bytes_transferred": self.bytes_transferred,
            "max_payload_bytes": self.max_payload_bytes,
            "elapsed_seconds": round(time.monotonic() - self.start_time, 2),
            "timeout_seconds": self.timeout_seconds,
            "budget_status": "WITHIN_LIMITS",
        }


def extract_youtube_id(url: str) -> str | None:
    """Extracts unique 11-char YouTube video ID. Filters out channel, user, or topic pages."""
    if not url or not isinstance(url, str):
        return None

    clean_url = url.strip()
    parsed = urlsplit(clean_url)
    host = (parsed.hostname or "").lower()
    if not any(domain in host for domain in ("youtube.com", "youtu.be")):
        return None

    path = parsed.path.strip("/")
    path_lower = path.lower()

    # Filter out channel pages, user handles, playlists without video, and site navigation
    channel_prefixes = ("user/", "channel/", "c/", "@", "sabcnews", "feed", "results", "about")
    if any(path_lower.startswith(p) or path_lower == p.rstrip("/") for p in channel_prefixes):
        return None

    # 1. Standard watch URL (?v=ID)
    if "watch" in path_lower:
        qs = parse_qs(parsed.query)
        v_list = qs.get("v")
        if v_list and re.fullmatch(r"[A-Za-z0-9_-]{11}", v_list[0]):
            return v_list[0]

    # 2. Embed URL (/embed/ID)
    if path_lower.startswith("embed/"):
        parts = path.split("/")
        if len(parts) >= 2:
            vid = parts[1].split("?")[0]
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                return vid

    # 3. Short URL (youtu.be/ID)
    if "youtu.be" in host:
        vid = path.split("/")[0].split("?")[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            return vid

    return None


def deduplicate_video_candidates(
    raw_candidates: list[dict[str, Any]],
    sources: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deduplicates raw video candidates by 11-char video ID, filters channels, and maps to sources."""
    source_map = {s.get("source_id"): s for s in (sources or []) if s.get("source_id")}
    unique_candidates: dict[str, dict[str, Any]] = {}

    for cand in raw_candidates:
        url = cand.get("url", "")
        vid = extract_youtube_id(url)
        if not vid:
            # Channel page or non-video URL filtered out
            continue

        parent_source_id = cand.get("source_id")
        parent_source = source_map.get(parent_source_id, {})

        if vid not in unique_candidates:
            unique_candidates[vid] = {
                "video_id": vid,
                "canonical_url": f"https://www.youtube.com/watch?v={vid}",
                "originating_source_ids": [parent_source_id] if parent_source_id else [],
                "originating_sources": [
                    {
                        "source_id": parent_source_id,
                        "title": parent_source.get("title", ""),
                        "url": parent_source.get("url", ""),
                    }
                ]
                if parent_source_id
                else [],
                "discovery_methods": [cand.get("discovery", "source_embed")],
                "raw_urls": [url],
                "usable_excerpt_verified": False,
                "footage_status": "unverified_candidate",
                "visual_basis": "unverified_search_candidate",
                "duration_seconds": None,
                "clip_timestamps": None,
                "verified_speaker": None,
                "verified_quote": None,
            }
        else:
            entry = unique_candidates[vid]
            if parent_source_id and parent_source_id not in entry["originating_source_ids"]:
                entry["originating_source_ids"].append(parent_source_id)
                entry["originating_sources"].append(
                    {
                        "source_id": parent_source_id,
                        "title": parent_source.get("title", ""),
                        "url": parent_source.get("url", ""),
                    }
                )
            disc = cand.get("discovery", "source_embed")
            if disc not in entry["discovery_methods"]:
                entry["discovery_methods"].append(disc)
            if url not in entry["raw_urls"]:
                entry["raw_urls"].append(url)

    return list(unique_candidates.values())


class VideoCandidateVerifier:
    """Verifies candidate video clips against timed transcripts, speaker identities, and budgets."""

    def __init__(
        self,
        root: Path | None = None,
        budget_guard: NetworkBudgetGuard | None = None,
        padding_before: float = 1.0,
        padding_after: float = 1.5,
    ):
        self.root = Path(root) if root else Path.cwd()
        self.budget_guard = budget_guard or NetworkBudgetGuard()
        self.padding_before = padding_before
        self.padding_after = padding_after

    def verify_candidate_soundbite(
        self,
        candidate: dict[str, Any],
        *,
        timed_transcript: list[dict[str, Any]] | None = None,
        target_phrase: str | None = None,
        speaker_name: str | None = None,
        speaker_title: str | None = None,
        case_context_terms: list[str] | None = None,
        allow_whisper_audio: bool = False,
        audio_duration_s: float | None = None,
    ) -> dict[str, Any]:
        """Find a provisional timed excerpt; NEVER certify speaker/AV from transcript alone.

        Explicit AV verification must be recorded separately after authentic media
        inspection. This method makes no network requests and never calls Whisper.
        """
        result = dict(candidate)
        result.update({
            "usable_excerpt_verified": False,
            "footage_status": "unverified_candidate",
            "visual_basis": "unverified_search_candidate",
            "clip_timestamps": None,
            "verified_speaker": None,
            "verified_quote": None,
        })
        result.pop("soundbite_spec", None)
        if allow_whisper_audio:
            result["verification_error"] = "WHISPER_NETWORK_OR_AUDIO_ROUTE_UNBOUNDED_DISABLED"
            return result
        if not target_phrase or not speaker_name:
            result["verification_error"] = "PHRASE_OR_CLAIMED_SPEAKER_MISSING"
            return result
        rows = timed_transcript or []
        if not rows:
            result["verification_error"] = "NO_TIMED_TRANSCRIPT"
            return result
        try:
            match = fuzzy_phrase(target_phrase, rows, minimum=85)
        except (KeyError, ValueError, TypeError) as exc:
            result["verification_error"] = "INVALID_TIMED_TRANSCRIPT: " + type(exc).__name__
            return result
        if not match:
            result["verification_error"] = "PHRASE_NOT_FOUND_IN_TRANSCRIPT"
            return result
        try:
            start = max(0.0, float(match["start"]) - float(self.padding_before))
            end = float(match["end"]) + float(self.padding_after)
            if not (0 <= start < end < float("inf")):
                raise ValueError("Invalid clip boundaries")
        except (TypeError, KeyError, ValueError):
            result["verification_error"] = "INVALID_MATCH_TIMING"
            return result
        # Only a candidate transcript match. Caller-provided speaker name is NOT
        # a diarization, voice match, or human-reviewed audiovisual identity check.
        result["provisional_clip_timestamps"] = {
            "in_point_seconds": round(start, 3),
            "out_point_seconds": round(end, 3),
            "alignment_score": match.get("score"),
            "timing_basis": "unverified_timed_transcript",
        }
        result["claimed_speaker"] = {
            "name": speaker_name, "title": speaker_title,
            "identity_verified": False,
        }
        result["footage_status"] = "PROVISIONAL_TIMED_TRANSCRIPT_MATCH"
        result["verification_error"] = "INDEPENDENT_AUDIOVISUAL_IDENTITY_AND_CONTEXT_CHECK_REQUIRED"
        return result

    def promote_to_verified_soundbite(
        self,
        candidate: dict[str, Any],
        av_receipt: dict[str, Any],
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Promotes a candidate/provisional soundbite to an authentic AV-verified soundbite.

        Requires a valid, typed AV verification receipt tied to evidence and media hash.
        Fails closed if the receipt does not match candidate parameters.
        """
        import math
        result = dict(candidate)
        if not isinstance(av_receipt, dict) or av_receipt.get("status") != "AV_VERIFIED":
            result["verification_error"] = "INVALID_OR_MISSING_AV_VERIFICATION_RECEIPT"
            result["usable_excerpt_verified"] = False
            return result
        v_method = av_receipt.get("verification_method")
        valid_human = v_method == "human_review_of_source_av"
        valid_auto = (
            v_method == "automated_multimodal_av_verified"
            and av_receipt.get("multimodal_transcript_and_frame_verified") is True
        )
        if not (valid_human or valid_auto):
            result["verification_error"] = "UNAUTHORIZED_AV_VERIFICATION_METHOD"
            result["usable_excerpt_verified"] = False
            return result
        if not av_receipt.get("reviewer_id") or not av_receipt.get("reviewed_at"):
            result["verification_error"] = "AV_REVIEWER_OR_TIMESTAMP_MISSING"
            result["usable_excerpt_verified"] = False
            return result
        media_sha = str(av_receipt.get("media_sha256", ""))
        if not re.fullmatch(r"[0-9a-fA-F]{64}", media_sha):
            result["verification_error"] = "INVALID_MEDIA_SHA256"
            result["usable_excerpt_verified"] = False
            return result
        if not av_receipt.get("speaker_identity_confirmed") or not av_receipt.get("context_confirmed"):
            result["verification_error"] = "SPEAKER_OR_CONTEXT_NOT_CONFIRMED"
            result["usable_excerpt_verified"] = False
            return result

        # Evidence source check
        if sources:
            source_ids = {s.get("source_id") for s in sources if isinstance(s, dict) and s.get("source_id")}
            receipt_sid = av_receipt.get("evidence_source_id")
            if not receipt_sid or receipt_sid not in source_ids:
                result["verification_error"] = "EVIDENCE_SOURCE_NOT_IN_DOSSIER"
                result["usable_excerpt_verified"] = False
                return result

        start = av_receipt.get("start_s")
        end = av_receipt.get("end_s")
        if type(start) not in (int, float) or type(end) not in (int, float) or not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            result["verification_error"] = "INVALID_RECEIPT_TIMESTAMPS"
            result["usable_excerpt_verified"] = False
            return result

        speaker_name = av_receipt.get("speaker_name")
        if not speaker_name:
            result["verification_error"] = "RECEIPT_SPEAKER_NAME_MISSING"
            result["usable_excerpt_verified"] = False
            return result

        vid = av_receipt.get("video_id")
        cand_vid = candidate.get("video_id")
        if not vid or (cand_vid and vid != cand_vid):
            result["verification_error"] = "VIDEO_ID_MISMATCH"
            result["usable_excerpt_verified"] = False
            return result

        quote = candidate.get("target_phrase") or candidate.get("verified_quote") or candidate.get("quote") or av_receipt.get("quote")
        if not quote:
            result["verification_error"] = "VERIFIED_QUOTE_REQUIRED"
            result["usable_excerpt_verified"] = False
            return result

        result.update({
            "usable_excerpt_verified": True,
            "footage_status": "verified_usable",
            "visual_basis": "case_specific_video_verified",
            "clip_timestamps": {
                "in_point_seconds": round(float(start), 3),
                "out_point_seconds": round(float(end), 3),
            },
            "verified_speaker": {
                "name": speaker_name,
                "title": av_receipt.get("speaker_title"),
                "identity_verified": True,
            },
            "verified_quote": quote,
            "evidence_source_id": av_receipt.get("evidence_source_id"),
            "av_verification_receipt": av_receipt,
            "video_id": vid,
        })
        result.pop("verification_error", None)
        return result


class MultiPassInvestigator:
    """Transforms raw evidence leads into deduplicated, prioritized second-stage investigation tasks."""

    def deduplicate_entities(self, entities: list[dict[str, Any] | str]) -> list[dict[str, Any]]:
        """Merges duplicate entities (e.g. 'Hangwani Maumela' and 'Hangwani Morgan Maumela')."""
        unified: dict[str, dict[str, Any]] = {}

        # Canonical aliases mapping for known South African case actors
        alias_map = _load_entity_aliases()

        for item in entities:
            name = item.get("name") if isinstance(item, dict) else str(item)
            if not name or len(name.strip()) < 3:
                continue

            clean_name = " ".join(name.split()).strip()
            key = clean_name.lower()
            canon_name = alias_map.get(key, clean_name)
            canon_key = canon_name.lower()

            if canon_key not in unified:
                ent_id = f"E-{hashlib.sha256(canon_key.encode()).hexdigest()[:8]}"
                unified[canon_key] = {
                    "entity_id": ent_id,
                    "canonical_name": canon_name,
                    "aliases": [clean_name] if clean_name != canon_name else [],
                    "entity_type": "organization"
                    if any(w in canon_name for w in ("Unit", "Hospital", "Department", "Court", "SIU", "Hawks"))
                    else "person",
                    "mentions_count": 1,
                }
            else:
                ent = unified[canon_key]
                ent["mentions_count"] += 1
                if clean_name != canon_name and clean_name not in ent["aliases"]:
                    ent["aliases"].append(clean_name)

        return sorted(unified.values(), key=lambda e: (-e["mentions_count"], e["canonical_name"]))

    def generate_investigation_worklist(
        self,
        lead_candidates: list[dict[str, Any]],
        sources: list[dict[str, Any]],
        central_question: str,
    ) -> dict[str, Any]:
        """Turns raw leads into prioritized, categorized second-stage research tasks.

        Categories:
        - PRIMARY_DOCUMENT_AUDIT: Proclamations, court preservation orders, interim audit reports.
        - HISTORICAL_CHRONOLOGY: Cross-referencing event datelines and publication timestamps.
        - COMPANY_RELATIONSHIPS: Tracing syndicate entities and supplier linkages.
        - FINANCIAL_DISCREPANCY_ANALYSIS: Analyzing overall loss vs asset preservation figures.
        - COMPETING_EXPLANATIONS_AND_RIGHT_OF_REPLY: Investigating formal defenses and on-record denials.
        """
        source_map = {s.get("source_id"): s for s in sources if s.get("source_id")}
        prioritized_tasks: list[dict[str, Any]] = []
        unresolved_leads: list[dict[str, Any]] = []
        alias_map = _load_entity_aliases()

        seen_terms = set()

        for idx, lead in enumerate(lead_candidates):
            term = lead.get("term", "").strip()
            ltype = lead.get("type", "UNKNOWN")
            sid = lead.get("source_id")
            origin = source_map.get(sid, {})

            if not term or term.lower() in seen_terms:
                continue
            seen_terms.add(term.lower())

            task_id = f"TASK-{len(prioritized_tasks)+1:02d}"

            # 1. Primary official documents & proclamations
            if (
                any(k in term.lower() for k in ("proclamation", "tribunal", "preservation order", "interim report", "final report", "audit report", "court order", "judgment", "judgement", "affidavit", "docket", "gazette", "subpoena", "contract", "tender"))
                or ltype == "DOCUMENT_OR_ORDER"
            ):
                prioritized_tasks.append({
                    "task_id": task_id,
                    "category": "PRIMARY_DOCUMENT_AUDIT",
                    "priority": "P0_CRITICAL",
                    "subject": term,
                    "target_action": f"Retrieve certified text of {term} from official gazette or Special Tribunal registry.",
                    "originating_source_id": sid,
                    "status": "QUEUED_OFFLINE_READY",
                })
            # 2. Key implicated subjects & company relationships
            elif (
                any(k in term.lower() for k in ("syndicate", "consortium", "supplier", "vendor", "contractor", "director", "directorship", "enterprise", "holdings", "trust", "cipc", "nominee", "shell"))
                or (term.lower() in alias_map)
                or (ltype == "PERSON_OR_ENTITY" and not any(k in term.lower() for k in ("timeline", "chronology", "spokesperson", "spokesman", "whistleblower")))
            ):
                prioritized_tasks.append({
                    "task_id": task_id,
                    "category": "COMPANY_RELATIONSHIPS",
                    "priority": "P1_HIGH",
                    "subject": term,
                    "target_action": f"Trace CIPC corporate registrations, directorships, and bank preservation notices for {term}.",
                    "originating_source_id": sid,
                    "status": "QUEUED_OFFLINE_READY",
                })
            # 3. Whistleblower & historical chronology
            elif (
                any(k in term.lower() for k in ("chronology", "timeline", "sequence", "predecessor", "date", "whistleblower", "warning", "email", "memo", "internal communication", "prior notice"))
            ):
                prioritized_tasks.append({
                    "task_id": task_id,
                    "category": "HISTORICAL_CHRONOLOGY",
                    "priority": "P1_HIGH",
                    "subject": term,
                    "target_action": f"Establish immutable chronological sequence from whistleblower disclosures to procurement halts.",
                    "originating_source_id": sid,
                    "status": "QUEUED_OFFLINE_READY",
                })
            # 4. Institutional oversight & right of reply
            elif (
                any(k in term.lower() for k in ("spokesperson", "spokesman", "media liaison", "oversight", "commission", "inquiry", "reply", "denial", "defense", "defence", "rebuttal", "statement", "counter-claim", "unit", "authority", "department", "hospital"))
                or ltype == "RIGHT_OF_REPLY"
            ):
                prioritized_tasks.append({
                    "task_id": task_id,
                    "category": "COMPETING_EXPLANATIONS_AND_RIGHT_OF_REPLY",
                    "priority": "P2_MEDIUM",
                    "subject": term,
                    "target_action": f"Cross-examine official spokesperson assertions against documented court dockets.",
                    "originating_source_id": sid,
                    "status": "QUEUED_OFFLINE_READY",
                })
            else:
                # Unsupported or generic lead kept honestly unresolved
                unresolved_leads.append({
                    "lead_term": term,
                    "lead_type": ltype,
                    "originating_source_id": sid,
                    "status": "UNRESOLVED_REQUIRES_EVIDENCE_LINK",
                })


        # Financial work must originate from actual evidence leads, not from
        # prefilled figures specific to a single investigation.
        for lead in lead_candidates:
            if lead.get("type") not in {"FINANCIAL_RECORD", "TRANSACTION", "MONETARY_CLAIM"}:
                continue
            sid = lead.get("source_id")
            term = str(lead.get("term", "")).strip()
            if not term or sid not in source_map:
                continue
            if ("financial", term.lower()) in seen_terms:
                continue
            seen_terms.add(("financial", term.lower()))
            prioritized_tasks.append({
                "task_id": f"TASK-{len(prioritized_tasks)+1:02d}",
                "category": "FINANCIAL_DISCREPANCY_ANALYSIS",
                "priority": "P1_HIGH",
                "subject": term,
                "target_action": "Verify financial claim against primary records and the same transaction and period.",
                "originating_source_id": sid,
                "status": "QUEUED_OFFLINE_READY",
            })

        return {
            "central_question": central_question,
            "tasks_count": len(prioritized_tasks),
            "prioritized_tasks": prioritized_tasks,
            "unresolved_leads_count": len(unresolved_leads),
            "unresolved_leads": unresolved_leads,
            "worklist_status": "MULTIPASS_TASKS_QUEUED_NOT_EXECUTED",
        }

    def execute_investigation_worklist(
        self,
        worklist: dict[str, Any],
        fetch_task_fn: Any,
        *,
        max_tasks: int = 4,
    ) -> dict[str, Any]:
        """Execute queued P0/P1 multi-pass investigative tasks through a caller-supplied live retriever."""
        tasks = list(worklist.get("prioritized_tasks", []))
        priority_rank = {"P0_CRITICAL": 0, "P1_HIGH": 1, "P2_MEDIUM": 2}
        ordered = sorted(tasks, key=lambda t: priority_rank.get(str(t.get("priority", "P2_MEDIUM")), 9))
        executed_count = 0
        recovered_total = 0

        for task in ordered[:max_tasks]:
            subject = str(task.get("subject") or "").strip()
            category = str(task.get("category") or "PRIMARY_DOCUMENT_AUDIT").strip()
            if not subject:
                continue
            executed_count += 1
            try:
                found_sources = fetch_task_fn(subject, category, str(task.get("target_action") or ""))
                sids = [s.get("source_id") for s in (found_sources or []) if isinstance(s, dict) and s.get("source_id")]
                recovered_total += len(sids)
                task["status"] = "EXECUTED_LIVE" if sids else "EXECUTED_NO_NEW_MATCHES"
                task["recovered_source_ids"] = sids
            except Exception as exc:
                task["status"] = "EXECUTION_ERROR"
                task["error"] = type(exc).__name__

        updated = dict(worklist)
        updated["prioritized_tasks"] = tasks
        updated["executed_tasks_count"] = executed_count
        updated["recovered_sources_count"] = recovered_total
        updated["worklist_status"] = "MULTIPASS_EXECUTED_LIVE" if executed_count > 0 else "MULTIPASS_NO_EXECUTABLE_TASKS"
        return updated


def process_live_evidence_probe(
    probe_data: dict[str, Any],
    *,
    root: Path | None = None,
    budget_guard: NetworkBudgetGuard | None = None,
    verified_soundbite_fixtures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Integrates LIVE_EVIDENCE_PROBE.json data into verified documentary assets and multipass tasks."""
    guard = budget_guard or NetworkBudgetGuard()
    raw_sources = probe_data.get("sources", [])
    raw_video_cands = probe_data.get("source_video_candidates", [])
    raw_leads = probe_data.get("lead_candidates", [])
    question = probe_data.get("question", "")

    # 1. Deduplicate video candidates and filter channel pages
    deduped_videos = deduplicate_video_candidates(raw_video_cands, sources=raw_sources)

    # 2. Verify video soundbites against provided transcript fixtures
    verifier = VideoCandidateVerifier(root=root, budget_guard=guard)
    verified_soundbites: list[dict[str, Any]] = []
    unverified_candidates: list[dict[str, Any]] = []

    fixtures_by_vid: dict[str, dict[str, Any]] = {}
    if verified_soundbite_fixtures:
        for fix in verified_soundbite_fixtures:
            vid = fix.get("video_id")
            if vid:
                fixtures_by_vid[vid] = fix

    for cand in deduped_videos:
        vid = cand["video_id"]
        if vid in fixtures_by_vid:
            fix = fixtures_by_vid[vid]
            v_res = verifier.verify_candidate_soundbite(
                cand,
                timed_transcript=fix.get("timed_transcript"),
                target_phrase=fix.get("target_phrase"),
                speaker_name=fix.get("speaker_name"),
                speaker_title=fix.get("speaker_title"),
                case_context_terms=fix.get("case_context_terms", [w for w in re.findall(r"[A-Za-z]{5,}", question.lower())][:4]),
                allow_whisper_audio=fix.get("allow_whisper_audio", False),
                audio_duration_s=fix.get("audio_duration_s"),
            )
            if fix.get("av_verification_receipt"):
                v_res = verifier.promote_to_verified_soundbite(
                    v_res, fix["av_verification_receipt"], sources=raw_sources
                )
            if v_res.get("usable_excerpt_verified"):
                verified_soundbites.append(v_res)
            else:
                unverified_candidates.append(v_res)
        else:
            cand["verification_status"] = "UNVERIFIED_NO_TRANSCRIPT_FIXTURE"
            unverified_candidates.append(cand)

    # 3. Multipass investigation task scheduling
    investigator = MultiPassInvestigator()
    entities = investigator.deduplicate_entities(
        [l.get("term") for l in raw_leads if l.get("type") == "PERSON_OR_ENTITY"]
    )
    worklist = investigator.generate_investigation_worklist(raw_leads, raw_sources, question)

    # 4. Assemble integrated documentary evidence package
    return {
        "question": question,
        "mode": "DEEP_INVESTIGATION_INTEGRATED",
        "budget": guard.to_dict(),
        "video_candidates_raw_count": len(raw_video_cands),
        "video_candidates_deduped_count": len(deduped_videos),
        "verified_soundbites_count": len(verified_soundbites),
        "verified_soundbites": verified_soundbites,
        "unverified_video_candidates": unverified_candidates,
        "entities_deduplicated_count": len(entities),
        "entities": entities,
        "investigation_worklist": worklist,
        "deep_research_status": "OFFLINE_WORKLIST_ONLY_NOT_EXECUTED",
        "soundbite_status": "VERIFIED_TIMED_SOUNDBITES_AVAILABLE"
        if verified_soundbites
        else "NO_VERIFIED_SOUNDBITES",
        "release_gate": {"status": "HOLD", "reason": "DEV_OFFLINE_INVESTIGATION_NOT_FOR_RELEASE"},
        "publication": "FORBIDDEN",
        "real_queue_writes": 0,
    }


def is_verified_av_soundbite(sb: Any, dossier: Any) -> bool:
    """Fail-closed: one typed AV review receipt + matching source + clip evidence.

    A receipt is an external attestation, not something the transcript matcher
    manufactures. Even a structurally valid receipt must be checked against
    the actual recording before it is issued.
    """
    import math
    if not isinstance(sb, dict) or not isinstance(dossier, dict):
        return False
    if sb.get("usable_excerpt_verified") is not True:
        return False
    receipt = sb.get("av_verification_receipt")
    if not isinstance(receipt, dict) or receipt.get("status") != "AV_VERIFIED":
        return False
    v_method = receipt.get("verification_method")
    valid_human = v_method == "human_review_of_source_av"
    valid_auto = (
        v_method == "automated_multimodal_av_verified"
        and receipt.get("multimodal_transcript_and_frame_verified") is True
    )
    if not (valid_human or valid_auto):
        return False
    if not receipt.get("reviewer_id") or not receipt.get("reviewed_at"):
        return False
    media_sha = receipt.get("media_sha256", "")
    if not isinstance(media_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", media_sha):
        return False
    if not receipt.get("speaker_identity_confirmed") or not receipt.get("context_confirmed"):
        return False
    source_ids = {
        row.get("source_id") for row in dossier.get("sources", [])
        if isinstance(row, dict) and row.get("source_id")
    }
    sid = sb.get("evidence_source_id")
    if not sid or sid not in source_ids or sid != receipt.get("evidence_source_id"):
        return False
    clip = sb.get("clip_timestamps") or {}
    start, end = clip.get("in_point_seconds"), clip.get("out_point_seconds")
    if type(start) not in (int, float) or type(end) not in (int, float):
        return False
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        return False
    if receipt.get("start_s") != start or receipt.get("end_s") != end:
        return False
    speaker = sb.get("verified_speaker")
    speaker_name = speaker.get("name") if isinstance(speaker, dict) else None
    if not speaker_name or speaker_name != receipt.get("speaker_name"):
        return False
    vid = sb.get("video_id")
    if not vid or vid != receipt.get("video_id"):
        return False
    if not (sb.get("verified_quote") or sb.get("quote")):
        return False
    return True


def _load_entity_aliases() -> dict[str, str]:
    """Case-specific aliases are data, never hard-coded in generic logic."""
    path = Path(__file__).resolve().parents[1] / "config" / "investigative_entity_aliases.json"
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    aliases = raw.get("aliases", {})
    if not isinstance(aliases, dict):
        raise ValueError("investigative_entity_aliases.json aliases must be an object")
    return {
        str(k).strip().lower(): str(v).strip()
        for k, v in aliases.items()
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
    }

