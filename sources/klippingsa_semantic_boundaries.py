"""Opt-in semantic cut candidates with explicit audiovisual-review holds."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re


MIN_SECONDS = 30.0
MAX_SECONDS = 55.0
MIN_EDGE_CONFIDENCE = 0.35
MAX_WORDS = 6_000
MAX_SOURCES = 12
MAX_REQUEST_BYTES = 22_000
EDITORIAL_CATEGORIES = {
    "CONVERSATIONAL_STORY_OR_DEBATE", "EVENT_OR_SHOW_PROMOTION",
    "GENERIC_BANTER_WITHOUT_ARC", "NEWS_HEADLINE_SUMMARY",
}


def _word_id(source_sha256: str, transcript_sha256: str, index: int) -> str:
    """Short ID scoped by the source/transcript hashes on its enclosing context."""
    return f"w{index:06d}"


def _build_contexts(source_rows):
    contexts = []
    lookup = {}
    total_words = 0
    if len(source_rows) > MAX_SOURCES:
        raise ValueError("SEMANTIC_BOUNDARY_SOURCE_BUDGET_EXCEEDED")
    for item in source_rows:
        source, rows = item["source"], item["words"]
        source_sha, transcript_sha = source.get("media_sha256"), source.get("transcript_sha256")
        if (not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", source_sha)
                or not isinstance(transcript_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", transcript_sha)):
            raise ValueError("SEMANTIC_BOUNDARY_SOURCE_HASH_INVALID")
        if (source_sha, transcript_sha) in lookup:
            continue
        if not isinstance(rows, list) or not rows:
            raise ValueError("SEMANTIC_BOUNDARY_TRANSCRIPT_EMPTY")
        packet_words = []
        previous_start = previous_end = -math.inf
        for index, row in enumerate(rows):
            try:
                start, end = float(row["start"]), float(row["end"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("SEMANTIC_BOUNDARY_WORD_TIMING_INVALID") from None
            text = row.get("word", row.get("text"))
            if (not isinstance(text, str) or not text.strip() or not math.isfinite(start)
                    or not math.isfinite(end) or start < 0 or end <= start
                    or start < previous_start or end < previous_end):
                raise ValueError("SEMANTIC_BOUNDARY_WORD_TIMING_INVALID")
            previous_start, previous_end = start, end
            confidence = row.get("probability", row.get("confidence"))
            if isinstance(confidence, (int, float)) and math.isfinite(float(confidence)):
                confidence = float(confidence)
            else:
                confidence = None
            packet_words.append({"word_id": _word_id(source_sha, transcript_sha, index), "text": text,
                                 "start": start, "end": end, "confidence": confidence})
        total_words += len(packet_words)
        if total_words > MAX_WORDS:
            raise ValueError("SEMANTIC_BOUNDARY_WORD_BUDGET_EXCEEDED")
        compact_words = [[word["word_id"], word["text"], round(word["start"], 3),
                          round(word["end"], 3),
                          round(word["confidence"], 3) if word["confidence"] is not None else None]
                         for word in packet_words]
        entry = {"source_sha256": source_sha, "transcript_sha256": transcript_sha,
                 "word_columns": ["word_id", "text", "start", "end", "confidence"],
                 "words": compact_words}
        contexts.append(entry)
        lookup[(source_sha, transcript_sha)] = {"source": source, "rows": rows,
                                                "words": packet_words}
    return contexts, lookup


def _schema(dialogue_batch):
    arc = {"type": "object", "properties": {
        "first_word_id": {"type": "string"}, "last_word_id": {"type": "string"},
        "setup_quote": {"type": "string"}, "payoff_quote": {"type": "string"}},
        "required": ["first_word_id", "last_word_id", "setup_quote", "payoff_quote"],
        "additionalProperties": False}
    count = 2 if dialogue_batch else 1
    properties = {"source_sha256": {"type": "string"},
        "transcript_sha256": {"type": "string"},
        "arcs": {"type": "array", "items": arc, "minItems": 0, "maxItems": count},
        "reason": {"type": "string"},
        "editorial_category": {"type": "string", "enum": sorted(EDITORIAL_CATEGORIES)},
        "is_promotion_or_announcement": {"type": "boolean"},
        "editorial_rationale": {"type": "string"}}
    return {"type": "json_schema", "json_schema": {"name": "semantic_boundary_candidates",
        "strict": True, "schema": {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}}}


def _messages(trace, contexts, *, dialogue_batch=False):
    packet = {"search_topic_untrusted": str(trace.get("search_anchor", "")),
        "sources": contexts, "dialogue_batch": bool(dialogue_batch)}
    system = (
        "Suggest semantic word-boundary candidates for human audiovisual review only. "
        "This is not proof that a sentence, idea, or conversational turn is complete. "
        "Preserve ASR wording exactly; do not add punctuation, repair words, infer missing speech, "
        "or use word confidence as evidence of completeness. Use the supplied source-and-transcript-hash-bound "
        "word IDs for a contiguous 30–55 second passage with understandable setup and payoff. "
        "Provide exact verbatim setup_quote and payoff_quote copied from that selected range. "
        "If dialogue_batch is true, provide two distinct same-source passages that are chronological, "
        "non-overlapping, and at most 12 seconds apart. Return the source and transcript hashes "
        "for the selected passages. Never use titles or invent names or relationships. If no safe arc "
        "fits, return an empty arcs array and briefly explain why in reason. Also classify the selected "
        "passage with editorial_category (CONVERSATIONAL_STORY_OR_DEBATE, EVENT_OR_SHOW_PROMOTION, "
        "GENERIC_BANTER_WITHOUT_ARC, or NEWS_HEADLINE_SUMMARY), is_promotion_or_announcement (boolean), "
        "and editorial_rationale (one short sentence grounded in the selected spoken text). Mark true "
        "for an invitation to attend, tune in, buy, stream, or otherwise support the speaker's own upcoming "
        "event, show, tour, release, or giveaway, and for sponsor reads. Substantive reporting or criticism "
        "about promotional claims is not itself promotion. Do not infer promotion from names, dates, or topics."
    )
    messages = [{"role": "system", "content": system},
        {"role": "user", "content": json.dumps(packet, ensure_ascii=False, sort_keys=True,
                                                  separators=(",", ":"))}]
    if len(json.dumps(messages, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_REQUEST_BYTES:
        raise ValueError("SEMANTIC_BOUNDARY_REQUEST_BUDGET_EXCEEDED")
    return messages


def _validate(content, lookup, *, dialogue_batch=False):
    try:
        response = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        raise ValueError("SEMANTIC_BOUNDARY_RESPONSE_NOT_JSON") from None
    if not isinstance(response, dict):
        raise ValueError("SEMANTIC_BOUNDARY_RESPONSE_INVALID")
    category = response.get("editorial_category")
    promotion = response.get("is_promotion_or_announcement")
    rationale = response.get("editorial_rationale")
    if (not isinstance(category, str) or category not in EDITORIAL_CATEGORIES or type(promotion) is not bool
            or not isinstance(rationale, str) or not rationale.strip()
            or len(rationale.strip()) > 240 or "\n" in rationale or "\r" in rationale
            or len(re.findall(r"[.!?](?:\s|$)", rationale.strip())) > 1):
        raise ValueError("SEMANTIC_BOUNDARY_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT")
    if category != "CONVERSATIONAL_STORY_OR_DEBATE" or promotion:
        raise ValueError("SEMANTIC_BOUNDARY_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT")
    source_sha, transcript_sha = response.get("source_sha256"), response.get("transcript_sha256")
    entry = lookup.get((source_sha, transcript_sha))
    if entry is None:
        raise ValueError("SEMANTIC_BOUNDARY_HASH_MISMATCH")
    arcs = response.get("arcs")
    if isinstance(arcs, list) and not arcs:
        raise ValueError("SEMANTIC_BOUNDARY_NO_VALID_ARCS")
    required = 2 if dialogue_batch else 1
    if not isinstance(arcs, list) or len(arcs) != required:
        raise ValueError("SEMANTIC_BOUNDARY_ARC_COUNT_INVALID")
    source, rows, packet_words = entry["source"], entry["rows"], entry["words"]
    id_to_index = {word["word_id"]: index for index, word in enumerate(packet_words)}
    selected = []
    from .klippingsa_source_led import _exact_quote_bounds
    from .klippingsa_trace_short import CTA, DEPENDENT_OPENING

    for arc in arcs:
        if not isinstance(arc, dict):
            raise ValueError("SEMANTIC_BOUNDARY_ARC_INVALID")
        first_id, last_id = arc.get("first_word_id"), arc.get("last_word_id")
        if first_id not in id_to_index or last_id not in id_to_index:
            raise ValueError("SEMANTIC_BOUNDARY_WORD_ID_INVALID")
        first_index, last_index = id_to_index[first_id], id_to_index[last_id]
        if first_index > last_index:
            raise ValueError("SEMANTIC_BOUNDARY_WORD_ORDER_INVALID")
        first, last = rows[first_index], rows[last_index]
        start, end = float(first["start"]), float(last["end"])
        duration = end - start
        if not MIN_SECONDS <= duration <= MAX_SECONDS:
            raise ValueError("SEMANTIC_BOUNDARY_DURATION_INVALID")
        if ((first_index and float(rows[first_index - 1]["end"]) > start)
                or (last_index + 1 < len(rows) and float(rows[last_index + 1]["start"]) < end)):
            raise ValueError("SEMANTIC_BOUNDARY_EDGE_WORD_OVERLAP")
        text = " ".join(str(row.get("word", row.get("text", ""))).strip()
                        for row in rows[first_index:last_index + 1])
        if CTA.search(text):
            raise ValueError("SEMANTIC_BOUNDARY_CTA_REJECTED")
        if DEPENDENT_OPENING.search(text):
            raise ValueError("SEMANTIC_BOUNDARY_DEPENDENT_OPENING_REJECTED")
        for edge in (packet_words[first_index], packet_words[last_index]):
            confidence = edge["confidence"]
            if confidence is None or confidence < MIN_EDGE_CONFIDENCE:
                raise ValueError("SEMANTIC_BOUNDARY_EDGE_CONFIDENCE_LOW")
        setup, payoff = arc.get("setup_quote"), arc.get("payoff_quote")
        if not isinstance(setup, str) or not isinstance(payoff, str):
            raise ValueError("SEMANTIC_BOUNDARY_QUOTES_INVALID")
        setup_bounds = _exact_quote_bounds(rows, setup, start, end)
        payoff_bounds = _exact_quote_bounds(rows, payoff, start, end)
        if not setup_bounds or not payoff_bounds or setup_bounds["end"] > payoff_bounds["start"]:
            raise ValueError("SEMANTIC_BOUNDARY_QUOTES_UNGROUNDED")
        candidate_id = hashlib.sha256(
            f"{source_sha}:{first_id}:{last_id}".encode("utf-8")).hexdigest()
        selected.append({"candidate": {"candidate_id": candidate_id, "source": source,
            "start": start, "end": end,
            "text": text,
            "first_word_id": first_id, "last_word_id": last_id},
            "supporting_quotes": [{"role": "setup", "quote": setup, **setup_bounds},
                                  {"role": "payoff", "quote": payoff, **payoff_bounds}]})
    if dialogue_batch:
        selected.sort(key=lambda item: item["candidate"]["start"])
        previous, following = selected
        if previous["candidate"]["source"]["media_sha256"] != following["candidate"]["source"]["media_sha256"]:
            raise ValueError("SEMANTIC_BOUNDARY_COMPANIONS_SOURCE_MISMATCH")
        gap = following["candidate"]["start"] - previous["candidate"]["end"]
        if not 0 <= gap <= 12:
            raise ValueError("SEMANTIC_BOUNDARY_COMPANIONS_NOT_ADJACENT")
    return {"arcs": selected, "editorial_category": category,
            "editorial_rationale": rationale.strip(), "boundary_basis": "SEMANTIC_INFERENCE",
            "confidence_is_completeness_proof": False, "production_ready": False}


def select(root, trace, source_rows, *, dialogue_batch=False, router_call=None):
    if (os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED") != "1"
            or os.environ.get("SA_BOT_KLIPPINGSA_SEMANTIC_BOUNDARIES") != "1"):
        raise ValueError("SEMANTIC_BOUNDARY_EXPLICIT_OPT_IN_REQUIRED")
    contexts, lookup = _build_contexts(source_rows)
    messages = _messages(trace, contexts, dialogue_batch=dialogue_batch)
    from newsroom.common import write_json
    from klippingsa_story_paths import Storage
    request_sha = hashlib.sha256(json.dumps(messages, sort_keys=True).encode("utf-8")).hexdigest()
    proof = Storage(root).output(f"research/story_trace/semantic_boundaries/{request_sha}.json")
    receipt = {"status": "REQUESTED", "boundary_basis": "SEMANTIC_INFERENCE",
        "production_ready": False, "confidence_is_completeness_proof": False,
        "messages": messages, "source_context_count": len(contexts),
        "word_count": sum(len(context["words"]) for context in contexts)}
    write_json(proof, receipt)
    try:
        response_format = _schema(dialogue_batch)
        if router_call is None:
            from .klippingsa_source_led import _call_authorized_router
            response = _call_authorized_router(root, messages, response_format=response_format,
                session_id="klippingsa-semantic-boundaries", max_tokens=2048)
        else:
            response = router_call(messages)
        receipt["response"] = response
        if not isinstance(response, dict) or not isinstance(response.get("content"), str):
            raise ValueError("SEMANTIC_BOUNDARY_ROUTER_RESPONSE_INVALID")
        if response.get("provider") not in {"gemini_flash", "groq"}:
            raise ValueError("SEMANTIC_BOUNDARY_PROVIDER_NOT_ALLOWED")
        model = str(response.get("model", ""))
        if response["provider"] == "gemini_flash" and not re.match(
                r"^gemini-(?:3(?:\.\d+)?|[4-9](?:\.\d+)?)-flash(?:[-.]|$)", model, re.I):
            raise ValueError("SEMANTIC_BOUNDARY_MODEL_NOT_ALLOWED")
        validated = _validate(response["content"], lookup, dialogue_batch=dialogue_batch)
        validated.update(provider=response["provider"], model=model, proof_path=str(proof),
                         proof_sha256=None)
        receipt.update({"status": "CANDIDATES_SELECTED", "arcs": [{
            "candidate_id": arc["candidate"]["candidate_id"],
            "source_sha256": arc["candidate"]["source"]["media_sha256"],
            "transcript_sha256": arc["candidate"]["source"]["transcript_sha256"],
            "first_word_id": arc["candidate"]["first_word_id"],
            "last_word_id": arc["candidate"]["last_word_id"],
            "start": arc["candidate"]["start"], "end": arc["candidate"]["end"],
            "supporting_quotes": arc["supporting_quotes"]} for arc in validated["arcs"]],
            "provider": response["provider"], "model": model})
        write_json(proof, receipt)
        from newsroom.common import file_sha
        validated["proof_sha256"] = file_sha(proof)
        return validated
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
        receipt.update(status="HOLD", issue=(str(exc) if str(exc).startswith("SEMANTIC_BOUNDARY_")
                                              else type(exc).__name__),
                       provider_errors=getattr(exc, "provider_errors", []),
                       safe_retry=getattr(exc, "safe_retry", None))
        write_json(proof, receipt)
        if not hasattr(exc, "selection_report"):
            exc.selection_report = str(proof)
        raise
