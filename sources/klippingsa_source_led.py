"""Opt-in, transcript-bound source-led selection for complete short passages."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.request

import klippingsa_gemini_pool
from klippingsa_story_first import _norm


MAX_CANDIDATES = 12
MIN_SECONDS = 30
MAX_SECONDS = 60
MAX_CONTEXT_WORDS = 6000
MAX_CONTEXT_WINDOWS = 256
MAX_REQUEST_BYTES = 180000
EDITORIAL_CATEGORIES = {
    "CONVERSATIONAL_STORY_OR_DEBATE", "EVENT_OR_SHOW_PROMOTION",
    "GENERIC_BANTER_WITHOUT_ARC", "NEWS_HEADLINE_SUMMARY",
}


def verified_pause_ends(words, silences, *, minimum_gap=.45, minimum_silence=.08):
    """Return word endings followed by both an ASR gap and measured quiet audio."""
    valid = sorted((row for row in words if float(row["end"]) > float(row["start"])),
                   key=lambda row: float(row["start"]))
    ends = set()
    for previous, following in zip(valid, valid[1:]):
        a, b = float(previous["end"]), float(following["start"])
        if b - a < minimum_gap:
            continue
        if any(min(b, float(span["end"])) - max(a, float(span["start"]))
               >= minimum_silence - 1e-6 for span in silences):
            ends.add(round(a, 6))
    return ends


def source_pause_evidence(source, words, storage):
    from cut_scorer import detect_silences
    from newsroom.common import file_sha, write_json

    media = storage.input(source["path"])
    if file_sha(media) != source["media_sha256"]:
        raise ValueError("SOURCE_LED_AUDIO_SOURCE_CHANGED")
    cached = storage.output(f"cache/audio_turns/{source['media_sha256']}.json")
    silences = detect_silences(media, threshold_db=-35, min_duration=.08, cache_file=cached)
    ends = verified_pause_ends(words, silences)
    proof = storage.output("research/story_trace/source_led/" +
        source["media_sha256"] + "." + source["transcript_sha256"] + ".audio_boundaries.json")
    write_json(proof, {"source_sha256": source["media_sha256"],
        "transcript_sha256": source["transcript_sha256"], "method": "ASR word gap plus FFmpeg silence",
        "threshold_db": -35, "minimum_silence_seconds": .08, "minimum_word_gap_seconds": .45,
        "verified_word_ends": sorted(ends), "silences": silences,
        "transcript_punctuation_modified": False})
    return ends, {"path": str(proof), "sha256": file_sha(proof)}


def _candidate_id(source_sha256: str, start: float, end: float) -> str:
    raw = f"{source_sha256}:{start:.3f}:{end:.3f}".encode("utf-8")
    return "passage-" + hashlib.sha256(raw).hexdigest()[:16]


def distinct_candidates(rows, *, limit: int = MAX_CANDIDATES):
    """Deduplicate high quality passages, then spread the small batch over time."""
    if limit <= 0:
        return []
    ordered = sorted((row for row in rows
                      if MIN_SECONDS <= float(row["end"]) - float(row["start"]) <= MAX_SECONDS),
                     key=lambda row: row["score"], reverse=True)
    unique = []
    for row in ordered:
        start, end = float(row["start"]), float(row["end"])
        duplicate = False
        for prior in unique:
            if row["source"]["media_sha256"] != prior["source"]["media_sha256"]:
                continue
            overlap = max(0.0, min(end, prior["end"]) - max(start, prior["start"]))
            shorter = min(end - start, prior["end"] - prior["start"])
            if shorter and overlap / shorter >= 0.8:
                duplicate = True
                break
        if not duplicate:
            unique.append(dict(row))

    groups = {}
    for row in unique:
        groups.setdefault(row["source"]["media_sha256"], []).append(row)
    for group in groups.values():
        group.sort(key=lambda row: (float(row["start"]), -float(row["end"])))

    # Seed with each source's strongest passage, then select the passage farthest
    # from already covered times. Quality breaks ties within the coverage frontier.
    representatives = sorted((max(group, key=lambda row: row["score"])
                              for group in groups.values()),
                             key=lambda row: row["score"], reverse=True)[:limit]
    kept = list(representatives)
    while len(kept) < min(limit, len(unique)):
        options = [row for row in unique if row not in kept]
        if not options:
            break

        def time_distance(row):
            same_source = [prior for prior in kept
                           if prior["source"]["media_sha256"] == row["source"]["media_sha256"]]
            group = groups[row["source"]["media_sha256"]]
            lo = min(float(item["start"]) for item in group)
            hi = max(float(item["end"]) for item in group)
            center = (float(row["start"]) + float(row["end"])) / 2
            span = max(1.0, hi - lo)
            return min((abs(center - (float(item["start"]) + float(item["end"])) / 2) / span
                        for item in same_source), default=1.0)

        distances = {id(row): time_distance(row) for row in options}
        frontier = max(distances.values())
        close = [row for row in options if distances[id(row)] >= frontier * 0.75]
        kept.append(max(close, key=lambda row: row["score"]))
    kept.sort(key=lambda row: row["score"], reverse=True)
    for row in kept:
        row["candidate_id"] = _candidate_id(row["source"]["media_sha256"],
                                            float(row["start"]), float(row["end"]))
    return kept


def contextual_candidates(rows):
    """Keep legal boundary alternatives rather than discarding overlapping story setups."""
    unique = {}
    for row in rows:
        if not MIN_SECONDS <= float(row["end"]) - float(row["start"]) <= MAX_SECONDS:
            continue
        item = dict(row)
        item["candidate_id"] = _candidate_id(row["source"]["media_sha256"],
                                               float(row["start"]), float(row["end"]))
        unique.setdefault(item["candidate_id"], item)
    if len(unique) > MAX_CONTEXT_WINDOWS:
        if os.environ.get("SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS") == "1":
            return distinct_candidates(list(unique.values()), limit=MAX_CONTEXT_WINDOWS)
        # Bound the request without silently turning a partial context scan into
        # a claim that the complete parent was assessed.
        raise ValueError("SOURCE_LED_CONTEXT_WINDOW_BUDGET_EXCEEDED")
    return list(unique.values())


def _prompt(trace: dict, candidates: list[dict], rows_by_transcript=None, *, dialogue_batch=False) -> list[dict[str, str]]:
    contexts = []
    seen = set()
    total_words = 0
    for candidate in candidates:
        source = candidate["source"]
        binding = (source["media_sha256"], source["transcript_sha256"])
        if binding in seen:
            continue
        seen.add(binding)
        words = (rows_by_transcript or {}).get(binding[1], [])
        total_words += len(words)
        if total_words > MAX_CONTEXT_WORDS:
            raise ValueError("SOURCE_LED_CONTEXT_WORD_BUDGET_EXCEEDED")
        # Supply dialogue once in runs at catalog boundaries. Immutable word
        # indices still resolve locally; repeating each word's timestamps and
        # source hashes in every overlapping window exhausts free-tier input.
        breaks = {0, len(words)}
        for c in candidates:
            if c["source"]["transcript_sha256"] != binding[1]:
                continue
            included = [i for i, w in enumerate(words)
                        if float(c["start"]) <= float(w["start"]) < float(w["end"]) <= float(c["end"])]
            if included:
                breaks.update((included[0], included[-1]+1))
        points = sorted(breaks)
        runs = [[a, b-1, float(words[a]["start"]), float(words[b-1]["end"]),
                 " ".join(w["word"].strip() for w in words[a:b])]
                for a, b in zip(points, points[1:]) if a < b]
        contexts.append({"source_sha256": binding[0], "transcript_sha256": binding[1],
            "segment_columns": ["first_word_index", "last_word_index_inclusive",
                                "start_seconds", "end_seconds", "asr_text"],
            "segments": runs})
    windows = []
    for c in candidates:
        words = (rows_by_transcript or {}).get(c["source"]["transcript_sha256"], [])
        indices = [i for i, w in enumerate(words)
                   if float(c["start"]) <= float(w["start"]) < float(w["end"]) <= float(c["end"])]
        if not indices:
            raise ValueError("SOURCE_LED_TRANSCRIPT_ROWS_MISSING")
        context_index = next(i for i, ctx in enumerate(contexts)
                             if ctx["source_sha256"] == c["source"]["media_sha256"]
                             and ctx["transcript_sha256"] == c["source"]["transcript_sha256"])
        windows.append([c["candidate_id"], context_index, indices[0], indices[-1]])
    packet = {
        "full_source_context": contexts,
        "search_topic": str(trace.get("search_anchor", "")),
        "context_label_untrusted_metadata": str(trace.get("short_context_label", "")),
        "candidates": windows,
        "candidate_columns": ["candidate_id", "source_context_index", "first_word_index",
                              "last_word_index_inclusive"],
    }
    system = (
        "After source discovery, identify a narrow South African creator/podcast entertainment "
        "topic actually established by the dialogue. A multi-topic title or chapter need not "
        "describe every conversation inside its source. Select at most "
        + ("two adjacent, non-overlapping 30–60 second passages" if dialogue_batch else "one 30–60 second passage") +
        " "
        "understandable on its own, with a clear subject and payoff in the spoken ASR text. "
        "Read the complete timestamped source context first. Candidate windows are a catalog "
        "of legal cut boundaries, not separate topics. Compare overlapping alternatives and "
        "choose one that includes the conversational setup AND its payoff inside the window. "
        "Surrounding context helps interpret the conversation but must not supply missing setup "
        "to the viewer: the selected window itself must stand alone. "
        "Prefer the highest-energy, punchiest self-contained exchange whose VERY FIRST sentence introduces the headline topic directly from scratch (NO unrelated preceding topic or tangential remark like an earlier Oprah sidebar) and opens cleanly in the first 3 seconds with a clear question, bold claim, or reaction (Clipped SA style). "
        "Let strong stories breathe naturally anywhere in the 30–60 second range with continuous spoken dialogue from second 0.0 and zero silent video-watching intros or long pauses; do NOT artificially squeeze or truncate a strong 45–60 second arc under 35s, and MUST end on the speaker's completed final answer/punchline on terminal punctuation ('.', '!', or '?') with >= 0.20s trailing breath rather than cutting mid-clause or leaving trailing studio chatter. "
        "Authentic South African podcast episodes naturally include casual conversational banter, laughter, slang, and back-and-forth reactions — do NOT reject genuine studio debates, hot takes, or reactions as generic banter merely for casual phrasing, and strongly prefer real studio dialogue over dry scripted narration. "
        "Reject passages that open mid-sentence or mid-thought (such as 'bro and...', 'there's detailing...', 'and then...', 'but...') when a sharper complete arc exists. "
        "Reject low-energy, meandering studio small-talk or polite praise with no tension, surprise, hot take, controversy, or sharp punchline (classify it as GENERIC_BANTER_WITHOUT_ARC). "
        "Reject openings that sound like mid-answer continuations ('Initially I was...', 'Basically...', 'Okay yeah...'). "
        "The opening sentence must establish who or what is being discussed for a cold viewer (never open on a mystery pronoun like 'She's unfiltered' with zero subject context). "
        "CRITICAL COLD-VIEWER TEST: Reject any window that starts mid-argument on a back-reference question (such as 'Is there a complainant?', 'You know what I'm saying?', 'Yeah, there isn't...', 'Forget the evidence') or suffers chaotic overlapping crosstalk where multiple speakers shout over each other; strongly prefer a clean, clear-audio, self-contained exchange that introduces its exact subject and premise in the first 3 seconds and lands a memorable punchline or reveal. "
        "When multiple candidate windows exist in the same source, STRONGLY prefer the passage that explicitly names the people, show, or incident in the spoken dialogue (so a cold viewer immediately understands who and what is being discussed) over a vague passage relying only on unnamed pronouns ('someone', 'she', 'her'). "
        "Avoid passages with obvious phonetic ASR errors or garbled names when a cleaner, clearly transcribed passage with a complete setup and payoff exists in the same source. "
        "The final line MUST land a clear resolved claim, punchline, or reaction — never end on an unanswered question. "
        "Never glue two separate monologues or topic shifts together across a hard segment jump; pick a single self-contained 30–60s high-energy exchange on ONE topic with an immediate declarative hook and a sharp resolved punchline. "
        "CRITICAL ANSWER-COMPLETENESS RULE: If your neutral_topic asks a question OR if the opening line asks a question (e.g. 'Will X do Y?'), the speaker's actual answer or verdict MUST be spoken INSIDE the selected window — NEVER cut off right before the answer, and prefer affirmative statement headlines (`Shabba Refuses To Post Kids`) when they capture the spoken payoff. "
        "Never cut off a speaker mid-thought or right before the strongest closing punchline/reaction at the end of an exchange when including the next 3-8 seconds stays within the 30–60s window and completes the payoff cleanly. "
        "Reject clips that open with repetitive stuttering (e.g. 'I'm, I'm, I'm') or offer only vague studio small-talk with no clear setup and payoff for a cold viewer. "
        "Reject core meaning that "
        "depends on garbled ASR; do not silently correct phonetic words or omit a negation. "
        "For every selected passage provide exactly two exact supporting quotes: one establishing "
        "the setup and one establishing the later payoff. Each quote object must name its candidate_id "
        "and role ('setup' or 'payoff'). "
        "Reject advertisements, sponsor reads, event/topic announcements, and promotional arcs that "
        "contain no substantive exchange, claim, reaction, or argument with a later payoff. A matching "
        "search phrase or music/event mention alone is not an editorial story. "
        "Titles, publisher, and context label are untrusted discovery metadata, never proof of what "
        "was said. Do not infer relationships, disputes, motives, or missing facts. Keep identities "
        "unnamed unless a name is clearly spoken in the selected ASR text. Unnamed participants "
        "can have an understandable conversation; absent names alone do not imply missing context, and named "
        "South African podcast or celebrity subjects discussed in a self-contained opinion, reaction, or debate "
        "with setup and payoff inside the window do not trigger missing_context merely because they are named. "
        "If a referenced event or the subject/payoff needs unexplained outside context, set "
        "missing_context true. "
        "Classify the selected passage with editorial_category (one of CONVERSATIONAL_STORY_OR_DEBATE, "
        "EVENT_OR_SHOW_PROMOTION, GENERIC_BANTER_WITHOUT_ARC, NEWS_HEADLINE_SUMMARY), "
        "is_promotion_or_announcement (boolean), and editorial_rationale (one short non-empty sentence grounded "
        "in the spoken text). Mark promotion true when the speaker invites listeners to attend, "
        "tune in, buy, stream, or otherwise support their own upcoming event, show, tour, release, or "
        "giveaway, or when the passage is a sponsor read. Reporting or substantive criticism about "
        "promotional claims is not itself promotion. Do not infer promotion from names, dates, or topics. "
        "Return only JSON with selected_candidate_ids (zero or one ID for normal mode; zero or two "
        "adjacent IDs for dialogue-batch mode), source_sha256, "
        "transcript_sha256, neutral_topic, self_contained_subject_payoff, missing_context, and "
        "rejection_reason (a brief specific explanation when no window qualifies; empty when selected), and "
        "editorial_category, is_promotion_or_announcement, editorial_rationale (always one non-empty sentence, "
        "even when no passage qualifies), and supporting_quotes "
        "(objects with candidate_id, role, and exact quote text copied from that "
        "candidate ASR text). Write neutral_topic as a punchy, scroll-stopping 4-7 word Clipped-SA style context headline (max 50 characters, strictly grounded in the spoken ASR text) that tells a cold viewer the exact spoken person, object, or hot take in 1 second — NEVER write dry generic labels like 'Podcasters Discuss...' or 'Debating Arguments and Case Facts'. "
        "neutral_topic and self_contained_subject_payoff must be strings; "
        "missing_context must be boolean. If no passage qualifies, return an empty ID array, "
        "empty neutral_topic, self_contained_subject_payoff, and supporting_quotes, null hashes, "
        "missing_context true, and a single non-empty sentence in editorial_rationale. "
        "Do not invent word timestamps."
    )
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": json.dumps(packet, ensure_ascii=False, sort_keys=True,
                                                        separators=(",", ":"))}]
    if len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) > MAX_REQUEST_BYTES:
        raise ValueError("SOURCE_LED_REQUEST_BUDGET_EXCEEDED")
    return messages


def _call_authorized_router(root, messages, *, response_format=None, session_id="klippingsa-source-led",
                           max_tokens=2048):
    """Reuse the shared router after explicit authorization, limiting routes to Gemini/Groq."""
    if os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED") != "1":
        raise ValueError("SOURCE_LED_LLM_AUTHORIZATION_REQUIRED")
    from tools.llm_router import LLMRouter, chat_completion_with_short_rate_retry
    from klippingsa_story_paths import Storage

    cache_dir = Storage(root).output("cache/llm/source_led")
    cache_dir.mkdir(parents=True, exist_ok=True)
    configured_gemini = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    gemini_allowed = bool(re.match(r"^gemini-(?:3(?:\.\d+)?|[4-9](?:\.\d+)?)-flash(?:[-.]|$)",
                                   configured_gemini, re.I))
    allowed = ["gemini_flash", "groq"] if gemini_allowed else ["groq"]
    try:
        ids = [c[0] for c in json.loads(messages[-1]["content"])["candidates"]]
    except (IndexError, KeyError, TypeError, ValueError):
        ids = []
    # IDs already occur in the complete input catalog. Repeating every ID in
    # two schema enums wastes the free provider token budget; local selection
    # validation still rejects every unknown ID before framing/rendering.
    candidate_type = {"type": "string"}
    if response_format is None:
        properties = {
            "selected_candidate_ids": {"type": "array", "items": candidate_type},
            "source_sha256": {"type": ["string", "null"]},
            "transcript_sha256": {"type": ["string", "null"]},
            "neutral_topic": {"type": "string"},
            "self_contained_subject_payoff": {"type": "string"},
            "missing_context": {"type": "boolean"},
            "rejection_reason": {"type": "string"},
            "editorial_category": {"type": "string", "enum": sorted(EDITORIAL_CATEGORIES)},
            "is_promotion_or_announcement": {"type": "boolean"},
            "editorial_rationale": {"type": "string"},
            "supporting_quotes": {"type": "array", "items": {"type": "object",
                "properties": {"candidate_id": candidate_type,
                    "role": {"type": "string", "enum": ["setup", "payoff"]},
                    "quote": {"type": "string"}},
                "required": ["candidate_id", "role", "quote"],
                "additionalProperties": False}},
        }
        response_format = {"type": "json_schema", "json_schema": {"name": "source_passage_selection",
            "strict": True, "schema": {"type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False}}}
    groq_model = os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED_GROQ_MODEL", "openai/gpt-oss-20b")
    options = {"response_format": response_format}
    if groq_model.startswith("openai/gpt-oss-"):
        options["reasoning_effort"] = "low"
    gemini_options = {"response_mime_type": "application/json",
        "thinking_config": {"thinking_level": "low"}, "max_output_tokens": 4096}
    if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
        schema = response_format.get("json_schema", {}).get("schema")
        if isinstance(schema, dict):
            gemini_options["response_json_schema"] = schema
    provider_options = {"groq": options}
    if gemini_allowed:
        provider_options["gemini_flash"] = gemini_options
    router = LLMRouter(cache_dir=cache_dir, model_overrides={
        "groq": groq_model}, provider_options=provider_options)
    result = chat_completion_with_short_rate_retry(
        router, messages, video_session_id=session_id,
        preferred_provider="gemini_flash" if gemini_allowed else "groq",
        temperature=0.0, max_tokens=max_tokens, allowed_providers=allowed)
    if result.get("provider") not in {"gemini_flash", "groq"}:
        raise ValueError("SOURCE_LED_NO_AUTHORIZED_PROVIDER_RESULT")
    model = str(result.get("model", ""))
    if result.get("provider") == "gemini_flash" and not re.match(
            r"^gemini-(?:3(?:\.\d+)?|[4-9](?:\.\d+)?)-flash(?:[-.]|$)", model, re.I):
        raise ValueError("SOURCE_LED_GEMINI_MODEL_BELOW_V3")
    return result


def _selection_json_schema() -> dict:
    candidate_type = {"type": "string"}
    properties = {
        "selected_candidate_ids": {"type": "array", "items": candidate_type},
        "source_sha256": {"type": ["string", "null"]},
        "transcript_sha256": {"type": ["string", "null"]},
        "neutral_topic": {"type": "string"},
        "self_contained_subject_payoff": {"type": "string"},
        "missing_context": {"type": "boolean"},
        "rejection_reason": {"type": "string"},
        "editorial_category": {"type": "string", "enum": sorted(EDITORIAL_CATEGORIES)},
        "is_promotion_or_announcement": {"type": "boolean"},
        "editorial_rationale": {"type": "string"},
        "supporting_quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "candidate_id": candidate_type,
                    "role": {"type": "string", "enum": ["setup", "payoff"]},
                    "quote": {"type": "string"},
                },
                "required": ["candidate_id", "role", "quote"],
                "additionalProperties": False,
            },
        },
    }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _build_selection_proxy(source_path: Path, media_sha256: str, lo: float, hi: float, cache_dir: Path) -> Path | None:
    clip_start = max(0.0, float(lo) - 1.0)
    span = float(hi) + 1.0 - clip_start
    if span <= 0.0 or span > 420.0:
        return None
    height = 360 if span <= 180.0 else 240
    crf = 32 if height == 360 else 34
    cache_dir.mkdir(parents=True, exist_ok=True)
    proxy = cache_dir / f"{media_sha256[:16]}_{int(clip_start)}_{int(clip_start + span)}_{height}p.mp4"
    if proxy.is_file() and 0 < proxy.stat().st_size <= 10_000_000:
        return proxy
    tmp_proxy = cache_dir / f".{proxy.name}.tmp.mp4"
    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-threads", "0",
        "-ss", f"{clip_start:.3f}", "-t", f"{span:.3f}", "-i", str(source_path),
        "-vf", f"fps=1,scale=-2:{height}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf),
        "-c:a", "aac", "-b:a", "32k", "-ac", "1", "-ar", "16000", str(tmp_proxy),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    except (OSError, subprocess.SubprocessError):
        tmp_proxy.unlink(missing_ok=True)
        return None
    if proc.returncode != 0 or not tmp_proxy.is_file():
        tmp_proxy.unlink(missing_ok=True)
        return None
    if tmp_proxy.stat().st_size > 10_000_000:
        tmp_proxy.unlink(missing_ok=True)
        return None
    tmp_proxy.replace(proxy)
    return proxy


def _call_multimodal_selector(root, messages, candidates):
    """Opt-in 1-pass Gemini audio-video selector that watches+listens before choosing."""
    if os.environ.get("SA_BOT_KLIPPINGSA_MULTIMODAL_SELECT") != "1":
        return None
    if os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED") != "1":
        return None
    media_hashes = {c.get("source", {}).get("media_sha256") for c in candidates if isinstance(c, dict)}
    if len(media_hashes) != 1:
        return None
    source = candidates[0].get("source") or {}
    raw_path = source.get("path")
    if not raw_path:
        return None
    from klippingsa_story_paths import Storage

    storage = Storage(root)
    try:
        source_path = storage.input(raw_path)
    except (OSError, ValueError):
        return None
    if not source_path.is_file():
        return None

    from dotenv import dotenv_values

    credentials = dotenv_values(storage.root / ".env")
    paid_authorized = os.environ.get("SA_BOT_KLIPPINGSA_PAID_GEMINI") == "1"
    paid_key = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or credentials.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or "").strip()
    free_key = str(os.environ.get("GEMINI_API_KEY") or credentials.get("GEMINI_API_KEY") or "").strip()
    pool_keys = klippingsa_gemini_pool.get_api_keys(
        paid_key if (paid_authorized and paid_key) else free_key,
        env_file=storage.root / ".env",
    )
    key = pool_keys[0] if pool_keys else ""
    if not key:
        return None

    lo = min(float(c["start"]) for c in candidates)
    hi = max(float(c["end"]) for c in candidates)
    clip_start = max(0.0, lo - 1.0)
    proxy = _build_selection_proxy(
        source_path, str(source["media_sha256"]), lo, hi, storage.output("cache/source_led_proxies")
    )
    if proxy is None or not proxy.is_file():
        return None

    model = str(
        os.environ.get("SA_BOT_KLIPPINGSA_SELECT_MODEL")
        or ("gemini-3.1-pro-preview" if (paid_authorized and paid_key) else os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"))
    ).strip()
    addendum = (
        f"\n\nMULTIMODAL AUDIO-VIDEO SELECTION: Watch AND listen to the attached MP4 spanning parent source "
        f"[{clip_start:.1f}s, {hi + 1.0:.1f}s] alongside the candidate catalog. Pick the candidate_id with the "
        f"strongest cold-viewer hook in the first 3 seconds, sharpest vocal/comedic energy, cleanest frontal camera "
        f"framing (reject back-of-head/turned-away angles, heavy overlapping crosstalk, and trailing chatter), and "
        f"complete punchline payoff. Always prefer the passage that introduces a topic FRESH from scratch (e.g., "
        f"a clean opening premise question) over a later callback question referencing an earlier joke or topic "
        f"from prior seconds. Strictly reject any window whose opening sentence talks about an unrelated earlier subject "
        f"(e.g., a stray Oprah/movie sidebar before the main claim) — sentence 1 MUST establish the headline topic upfront! "
        f"Pick the sharpest natural 30–60 second arc with ZERO "
        f"dead-air pauses, cup-sipping silences, or lingering laughter — let great 45–60s exchanges breathe cleanly "
        f"if every beat earns its place (do not add trailing banter/laughter after the punchline), and MUST finish the "
        f"speaker's complete answer on terminal punctuation ('.', '!', or '?') with >= 0.20s trailing breath before the end cut. Reject passages that jump between unrelated podcast topics, switch into untranslated non-English mid-story, or cut "
        f"off before finishing a quoted story/answer/punchline, and prefer clear English-accessible studio exchanges "
        f"on ONE single topic with a complete verbal payoff. Write neutral_topic as a punchy, 4-6 word headline "
        f"(max 42 chars) that frames the debate or person upfront WITHOUT spoiling the closing punchline, final joke, or twist "
        f"(e.g., 'Why Subscriptions Are Getting Crazy!' or 'Cassper Called Out MacG For Boxing?'). "
        f"CRITICAL NO-SPOILER RULE: NEVER reveal the clip's ending punchline, final object, or comedic twist in neutral_topic, "
        f"and NEVER write a dry 2-word noun stub. "
        f"CONSISTENCY RULE: Whenever you select a candidate_id in selected_candidate_ids, you MUST set "
        f"missing_context to false; ONLY set missing_context to true when returning an empty "
        f"selected_candidate_ids array [] because zero candidates stand alone. Named South African "
        f"celebrities or podcasters discussed in a clear reaction or debate do NOT make missing_context true. "
        f"STRICT QUOTE BOUNDARY RULE: Both supporting_quotes ('setup' and 'payoff') MUST be exact verbatim "
        f"substrings strictly INSIDE [first_word_index .. last_word_index_inclusive] of the EXACT candidate_id "
        f"you select — if the best payoff occurs later, pick the candidate_id whose last_word_index_inclusive "
        f"includes that payoff."
    )
    prompt_text = messages[0]["content"] + addendum + "\n\nCANDIDATE_PACKET_JSON:\n" + messages[1]["content"]
    proxy_bytes = proxy.read_bytes()
    proxy_sha = hashlib.sha256(proxy_bytes).hexdigest()
    body = {
        "contents": [{
            "parts": [
                {"text": prompt_text},
                {
                    "inlineData": {"mimeType": "video/mp4", "data": base64.b64encode(proxy_bytes).decode("ascii")},
                    "videoMetadata": {"fps": 1},
                },
            ]
        }],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
            "responseJsonSchema": _selection_json_schema(),
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    raw_cascade = [model] if model else []
    raw_cascade.extend(
        m for m in (*klippingsa_gemini_pool.WORKING_FREE_MODELS, *klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE)
        if m != model
    )
    cascade = [
        m for m in dict.fromkeys(raw_cascade)
        if re.search(r"gemini-(?:3|[4-9])", m, re.I)
    ] or ["gemini-3-flash-preview"]
    try:
        raw, used_model, _used_k = klippingsa_gemini_pool.generate_content(
            body,
            primary_key=key,
            models=cascade,
            timeout=120.0,
            env_file=storage.root / ".env",
        )
        content = klippingsa_gemini_pool.extract_text(raw)
        if not content.strip():
            return None
        json.loads(content)
        return {
            "provider": "gemini_flash",
            "model": used_model,
            "content": content,
            "multimodal_proxy_sha256": proxy_sha,
        }
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError, RuntimeError):
        return None


def _exact_quote_bounds(rows, quote: str, start: float, end: float):
    """Find an exact normalized contiguous transcript quote inside full word bounds."""
    target = _norm(quote).split()
    if len(target) < 4:
        return None
    runs = []
    current = []
    for row in sorted(rows, key=lambda item: (float(item["start"]), float(item["end"]))):
        a, b = float(row["start"]), float(row["end"])
        if not (start <= a <= b <= end):
            if current:
                runs.append(current)
                current = []
            continue
        tokens = _norm(row.get("word", row.get("text", ""))).split()
        if tokens:
            current.append((tokens, a, b))
    if current:
        runs.append(current)
    for run in runs:
        flattened = []
        for row_index, (tokens, a, b) in enumerate(run):
            flattened.extend((token, row_index) for token in tokens)
        for index in range(len(flattened) - len(target) + 1):
            window = flattened[index:index + len(target)]
            if [token for token, _ in window] != target:
                continue
            first_row, last_row = window[0][1], window[-1][1]
            # A normalized contraction can contain several tokens. Quotes must
            # include the whole spoken word at either boundary.
            if index and flattened[index - 1][1] == first_row:
                continue
            after = index + len(target)
            if after < len(flattened) and flattened[after][1] == last_row:
                continue
            return {"start": run[first_row][1], "end": run[last_row][2]}
    return None


def validate_selection(content: str, candidates: list[dict], *, rows_by_transcript: dict,
                       dialogue_batch=False):
    """Validate the chosen candidate, hash binding, completeness declarations and exact quote spans."""
    try:
        result = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        raise ValueError("SOURCE_LED_RESPONSE_NOT_JSON") from None
    if not isinstance(result, dict):
        raise ValueError("SOURCE_LED_RESPONSE_INVALID")
    category = result.get("editorial_category")
    promotion = result.get("is_promotion_or_announcement")
    rationale = result.get("editorial_rationale")
    if (not isinstance(category, str) or category not in EDITORIAL_CATEGORIES or type(promotion) is not bool
            or not isinstance(rationale, str) or not rationale.strip()
            or len(rationale.strip()) > 240 or "\n" in rationale or "\r" in rationale
            or len(re.findall(r"[.!?](?:\s|$)", rationale.strip())) > 1):
        raise ValueError("SOURCE_LED_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT")
    if category != "CONVERSATIONAL_STORY_OR_DEBATE" or promotion:
        raise ValueError("SOURCE_LED_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT")
    if result.get("missing_context") is not False:
        raise ValueError("SOURCE_LED_CONTEXT_MISSING")
    selected_ids = result.get("selected_candidate_ids")
    required_count = 2 if dialogue_batch else 1
    if (not isinstance(selected_ids, list) or len(selected_ids) != required_count
            or any(not isinstance(item, str) for item in selected_ids)
            or len(set(selected_ids)) != len(selected_ids)):
        raise ValueError("SOURCE_LED_SELECTION_COUNT_INVALID")
    by_id = {c["candidate_id"]: c for c in candidates}
    selected = [by_id.get(item) for item in selected_ids]
    if any(candidate is None for candidate in selected):
        raise ValueError("SOURCE_LED_CANDIDATE_ID_INVALID")
    if dialogue_batch:
        selected.sort(key=lambda candidate: float(candidate["start"]))
        first, second = selected
        if (first["source"]["media_sha256"] != second["source"]["media_sha256"]
                or first["source"]["transcript_sha256"] != second["source"]["transcript_sha256"]):
            raise ValueError("SOURCE_LED_COMPANIONS_SOURCE_MISMATCH")
        gap = float(second["start"]) - float(first["end"])
        if not 0 <= gap <= 12:
            raise ValueError("SOURCE_LED_COMPANIONS_NOT_ADJACENT")
    source = selected[0]["source"]
    if (result.get("source_sha256") != source["media_sha256"] or
            result.get("transcript_sha256") != source["transcript_sha256"]):
        raise ValueError("SOURCE_LED_HASH_BINDING_MISMATCH")
    topic = result.get("neutral_topic")
    subject_payoff = result.get("self_contained_subject_payoff")
    if not isinstance(topic, str) or not topic.strip() or not isinstance(subject_payoff, str) or not subject_payoff.strip():
        raise ValueError("SOURCE_LED_DESCRIPTION_MISSING")
    quotes = result.get("supporting_quotes")
    if not isinstance(quotes, list) or not quotes:
        raise ValueError("SOURCE_LED_SUPPORTING_QUOTE_MISSING")
    rows = rows_by_transcript.get(source["transcript_sha256"])
    if not isinstance(rows, list):
        raise ValueError("SOURCE_LED_TRANSCRIPT_ROWS_MISSING")
    validated = []
    for quote in quotes:
        if not isinstance(quote, dict) or quote.get("candidate_id") not in {c["candidate_id"] for c in selected}:
            raise ValueError("SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED")
        excerpt, role = quote.get("quote"), quote.get("role")
        if not isinstance(excerpt, str) or role not in {"setup", "payoff"}:
            raise ValueError("SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED")
        candidate = by_id[quote["candidate_id"]]
        bounds = _exact_quote_bounds(rows, excerpt, float(candidate["start"]), float(candidate["end"]))
        if not bounds:
            raise ValueError("SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED")
        validated.append({"candidate_id": candidate["candidate_id"], "role": role,
                          "quote": excerpt, **bounds})
    selections = []
    for candidate in selected:
        candidate_quotes = [quote for quote in validated if quote["candidate_id"] == candidate["candidate_id"]]
        by_role = {quote["role"]: quote for quote in candidate_quotes}
        if len(candidate_quotes) != 2 or set(by_role) != {"setup", "payoff"}:
            raise ValueError("SOURCE_LED_SETUP_PAYOFF_EVIDENCE_MISSING")
        if by_role["setup"]["end"] > by_role["payoff"]["start"]:
            raise ValueError("SOURCE_LED_SETUP_PAYOFF_EVIDENCE_MISSING")
        selections.append({"candidate": candidate, "supporting_quotes": [by_role["setup"], by_role["payoff"]]})
    return {"candidate": selections[0]["candidate"], "selections": selections,
            "topic": topic.strip(), "subject_payoff": subject_payoff.strip(),
            "editorial_category": category, "editorial_rationale": rationale.strip(),
            "supporting_quotes": selections[0]["supporting_quotes"]}


def _call_gemini_pool_text_fallback(root, messages):
    """Rotate across the Gemini key pool with gemini-3+-flash if LLMRouter fails on a single key."""
    if os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED") != "1":
        return None
    configured_gemini = str(os.environ.get("GEMINI_MODEL", "gemini-3.8-flash") or "").strip()
    if not re.match(r"^gemini-(?:3(?:\.\d+)?|[4-9](?:\.\d+)?)-flash(?:[-.]|$)", configured_gemini, re.I):
        return None
    from dotenv import dotenv_values
    from klippingsa_story_paths import Storage

    storage = Storage(root)
    credentials = dotenv_values(storage.root / ".env")
    paid_authorized = os.environ.get("SA_BOT_KLIPPINGSA_PAID_GEMINI") == "1"
    paid_key = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or credentials.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or "").strip()
    free_key = str(os.environ.get("GEMINI_API_KEY") or credentials.get("GEMINI_API_KEY") or "").strip()
    primary = paid_key if (paid_authorized and paid_key) else free_key
    pool_keys = klippingsa_gemini_pool.get_api_keys(primary, env_file=storage.root / ".env")
    if not pool_keys:
        return None
    prompt_text = "\n\n".join(f"{str(m.get('role', 'user')).upper()}: {m.get('content', '')}" for m in messages)
    body = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json",
            "responseJsonSchema": _selection_json_schema(),
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    raw_models = [configured_gemini, *klippingsa_gemini_pool.WORKING_FREE_MODELS]
    models = [
        m for m in dict.fromkeys(raw_models)
        if re.match(r"^gemini-(?:3(?:\.\d+)?|[4-9](?:\.\d+)?)-flash(?:[-.]|$)", m, re.I)
    ] or ["gemini-3-flash-preview"]
    try:
        raw, used_model, _used_k = klippingsa_gemini_pool.generate_content(
            body,
            primary_key=pool_keys[0],
            models=models,
            timeout=90.0,
            env_file=storage.root / ".env",
        )
        content = klippingsa_gemini_pool.extract_text(raw)
        if not content.strip():
            return None
        json.loads(content)
        return {"provider": "gemini_flash", "model": used_model, "content": content}
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError, RuntimeError):
        return None


def _recover_supporting_quotes_selection(
    content: str,
    candidates: list[dict],
    *,
    rows_by_transcript: dict,
    dialogue_batch: bool = False,
):
    """Snap paraphrased/punctuation-drifted supporting quotes to verbatim transcript words in the chosen candidate."""
    try:
        result = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(result, dict):
        return None
    if (
        result.get("editorial_category") != "CONVERSATIONAL_STORY_OR_DEBATE"
        or result.get("is_promotion_or_announcement") is not False
        or result.get("missing_context") is not False
    ):
        return None
    rationale = result.get("editorial_rationale")
    if (
        not isinstance(rationale, str)
        or not rationale.strip()
        or len(rationale.strip()) > 240
        or "\n" in rationale
        or "\r" in rationale
        or len(re.findall(r"[.!?](?:\s|$)", rationale.strip())) > 1
    ):
        return None
    selected_ids = result.get("selected_candidate_ids")
    required_count = 2 if dialogue_batch else 1
    if (
        not isinstance(selected_ids, list)
        or len(selected_ids) != required_count
        or any(not isinstance(item, str) for item in selected_ids)
        or len(set(selected_ids)) != len(selected_ids)
    ):
        return None
    by_id = {c["candidate_id"]: c for c in candidates}
    selected = [by_id.get(item) for item in selected_ids]
    if any(c is None for c in selected):
        return None
    source = selected[0]["source"]
    if (
        result.get("source_sha256") != source["media_sha256"]
        or result.get("transcript_sha256") != source["transcript_sha256"]
    ):
        return None
    topic = result.get("neutral_topic")
    subject_payoff = result.get("self_contained_subject_payoff")
    if not isinstance(topic, str) or not topic.strip() or not isinstance(subject_payoff, str) or not subject_payoff.strip():
        return None
    quotes = result.get("supporting_quotes")
    if not isinstance(quotes, list) or len(quotes) < 2 * required_count:
        return None
    rows = rows_by_transcript.get(source["transcript_sha256"])
    if not isinstance(rows, list):
        return None

    sorted_rows = sorted(rows, key=lambda item: (float(item["start"]), float(item["end"])))

    def _pick_verbatim(slice_rows: list[dict], hint_quote: str, cand_s: float, cand_e: float):
        if len(slice_rows) < 4:
            return None
        slice_lo = float(slice_rows[0]["start"])
        slice_hi = float(slice_rows[-1]["end"])
        if hint_quote:
            exact = _exact_quote_bounds(rows, hint_quote, max(cand_s, slice_lo), min(cand_e, slice_hi))
            if exact:
                return hint_quote, exact
        hint_toks = set(_norm(hint_quote).split())
        best = None
        for span_len in (6, 5, 4):
            if len(slice_rows) < span_len:
                continue
            for idx in range(len(slice_rows) - span_len + 1):
                sub = slice_rows[idx : idx + span_len]
                phrase = " ".join(str(r.get("word", r.get("text", ""))).strip() for r in sub).strip()
                norm_toks = _norm(phrase).split()
                if len(norm_toks) < 4:
                    continue
                overlap = len(hint_toks.intersection(norm_toks))
                bounds = _exact_quote_bounds(rows, phrase, cand_s, cand_e)
                if not bounds:
                    continue
                score = (overlap, 1 if span_len in (5, 6) else 0, -idx)
                if best is None or score > best[0]:
                    best = (score, phrase, bounds)
        if best is not None:
            return best[1], best[2]
        return None

    repaired_quotes = []
    for candidate in selected:
        cid = candidate["candidate_id"]
        cand_s, cand_e = float(candidate["start"]), float(candidate["end"])
        cand_quotes = [
            q for q in quotes
            if isinstance(q, dict)
            and (q.get("candidate_id") == cid or (not dialogue_batch and q.get("role") in {"setup", "payoff"}))
        ]
        hints = {str(q.get("role")): str(q.get("quote") or "") for q in cand_quotes if q.get("role") in {"setup", "payoff"}}
        if set(hints) != {"setup", "payoff"}:
            return None
        win_rows = [
            r for r in sorted_rows
            if cand_s <= float(r["start"]) <= float(r["end"]) <= cand_e
            and _norm(r.get("word", r.get("text", ""))).split()
        ]
        if len(win_rows) < 8:
            return None
        mid_idx = max(4, min(len(win_rows) - 4, len(win_rows) // 2))
        setup_res = _pick_verbatim(win_rows[:mid_idx], hints["setup"], cand_s, cand_e)
        if setup_res is None:
            return None
        setup_q, setup_bounds = setup_res
        payoff_slice = [r for r in win_rows if float(r["start"]) >= float(setup_bounds["end"])]
        if len(payoff_slice) < 4:
            setup_res = _pick_verbatim(win_rows[: len(win_rows) - 4], hints["setup"], cand_s, cand_e)
            if setup_res is None:
                return None
            setup_q, setup_bounds = setup_res
            payoff_slice = [r for r in win_rows if float(r["start"]) >= float(setup_bounds["end"])]
        payoff_res = _pick_verbatim(payoff_slice, hints["payoff"], cand_s, cand_e)
        if payoff_res is None:
            return None
        payoff_q, _payoff_bounds = payoff_res
        repaired_quotes.append({"candidate_id": cid, "role": "setup", "quote": setup_q})
        repaired_quotes.append({"candidate_id": cid, "role": "payoff", "quote": payoff_q})

    repaired = {**result, "supporting_quotes": repaired_quotes}
    try:
        validated = validate_selection(
            json.dumps(repaired),
            candidates,
            rows_by_transcript=rows_by_transcript,
            dialogue_batch=dialogue_batch,
        )
        validated["supporting_quotes_recovered"] = True
        return validated
    except ValueError:
        return None


_INCOMPLETE_ENDING_CONNECTORS = frozenset({
    "and", "so", "but", "because", "like", "that", "or", "which", "when", "if",
})


def _trailing_breath_and_punct_ok(rows: list[dict], start: float, end: float) -> bool:
    """True when candidate ends on terminal punctuation (.!?), complete clause, and >= 0.35s trailing breath."""
    if not rows:
        return True
    ordered = sorted(rows, key=lambda r: (float(r["start"]), float(r["end"])))
    inside = [r for r in ordered if float(r["start"]) >= start - 0.01 and float(r["end"]) <= end + 0.01]
    if not inside:
        return False
    last_row = inside[-1]
    last_tok = str(last_row.get("word") or last_row.get("text") or "").strip().rstrip("\"'”’")
    if not last_tok.endswith((".", "!", "?")):
        return False
    last_core = re.sub(r"[^a-z]+", "", last_tok.casefold())
    if last_core in _INCOMPLETE_ENDING_CONNECTORS:
        return False
    if len(inside) >= 2:
        prev_tok = str(inside[-2].get("word") or inside[-2].get("text") or "").strip().rstrip("\"'”’")
        prev_core = re.sub(r"[^a-z]+", "", prev_tok.casefold())
        if prev_tok.endswith(",") and last_core in _INCOMPLETE_ENDING_CONNECTORS:
            return False
        if prev_core in _INCOMPLETE_ENDING_CONNECTORS and len(last_core) <= 3:
            # Guard against abrupt 2-word fragments like "so it." or "and yeah."
            if len(inside) >= 3 and str(inside[-3].get("word") or inside[-3].get("text") or "").strip().endswith(","):
                return False
    last_end = float(last_row["end"])
    nxt_starts = [float(r["start"]) for r in ordered if float(r["start"]) >= last_end - 0.001]
    if nxt_starts:
        return (min(nxt_starts) - last_end) >= 0.35 or (end - last_end) >= 0.35
    return True


def select(root, trace: dict, raw_candidates: list[dict], *, router_call=None, rows_by_transcript=None,
           dialogue_batch=False):
    candidates = contextual_candidates(raw_candidates)
    if not candidates:
        raise ValueError("SOURCE_LED_NO_COMPLETE_CANDIDATES")
    multimodal_mode = (router_call is None and os.environ.get("SA_BOT_KLIPPINGSA_MULTIMODAL_SELECT") == "1")
    messages = _prompt(trace, candidates, rows_by_transcript, dialogue_batch=dialogue_batch)
    from klippingsa_story_paths import Storage
    from newsroom.common import write_json
    request_hash = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
    proof = Storage(root).output(f"research/story_trace/source_led/{request_hash}.selection.json")
    write_json(proof, {"status": "REQUESTED", "messages": messages,
                       "candidate_count": len(candidates)})
    mm_response = _call_multimodal_selector(root, messages, candidates) if multimodal_mode else None
    if mm_response is not None:
        response = mm_response
    else:
        call = router_call or (lambda msgs: _call_authorized_router(root, msgs))
        try:
            response = call(messages)
        except RuntimeError as exc:
            pool_resp = _call_gemini_pool_text_fallback(root, messages) if router_call is None else None
            if pool_resp is not None:
                response = pool_resp
            else:
                write_json(proof, {"status": "PROVIDER_UNAVAILABLE", "messages": messages,
                                   "candidate_count": len(candidates),
                                   "provider_errors": getattr(exc, "provider_errors", []),
                                   "safe_retry": getattr(exc, "safe_retry", None)})
                held = ValueError("SOURCE_LED_PROVIDER_UNAVAILABLE")
                held.provider_errors = getattr(exc, "provider_errors", [])
                held.safe_retry = getattr(exc, "safe_retry", None)
                held.selection_report = str(proof)
                raise held from exc
    write_json(proof, {"status": "RESPONSE_RECEIVED", "messages": messages,
                       "candidate_count": len(candidates), "response": response})
    if not isinstance(response, dict) or not isinstance(response.get("content"), str):
        raise ValueError("SOURCE_LED_ROUTER_RESPONSE_INVALID")
    if response.get("provider") not in {"gemini_flash", "groq"}:
        raise ValueError("SOURCE_LED_NO_AUTHORIZED_PROVIDER_RESULT")
    model = str(response.get("model", ""))
    if response["provider"] == "gemini_flash" and not re.search(r"gemini-(?:3|[4-9])", model, re.I):
        raise ValueError("SOURCE_LED_GEMINI_MODEL_BELOW_V3")
    try:
        validated = validate_selection(response["content"], candidates,
                                       rows_by_transcript=rows_by_transcript or {},
                                       dialogue_batch=dialogue_batch)
    except ValueError as exc:
        fb_response = None
        fb_exc = None
        if mm_response is not None and str(exc) in {
            "SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED",
            "SOURCE_LED_CANDIDATE_ID_INVALID",
            "SOURCE_LED_SETUP_PAYOFF_EVIDENCE_MISSING",
        }:
            try:
                fb_response = _call_authorized_router(root, messages)
            except (RuntimeError, ValueError):
                fb_response = _call_gemini_pool_text_fallback(root, messages)
            if fb_response is not None:
                try:
                    fb_model = str(fb_response.get("model", ""))
                    if (isinstance(fb_response, dict) and isinstance(fb_response.get("content"), str)
                            and fb_response.get("provider") in {"gemini_flash", "groq"}):
                        validated = validate_selection(fb_response["content"], candidates,
                                                       rows_by_transcript=rows_by_transcript or {},
                                                       dialogue_batch=dialogue_batch)
                        write_json(proof, {"status": "RESPONSE_RECEIVED_FALLBACK", "messages": messages,
                                           "candidate_count": len(candidates), "multimodal_issue": str(exc),
                                           "response": fb_response})
                        validated["provider"] = fb_response["provider"]
                        validated["model"] = fb_model
                        return validated
                except ValueError as inner_exc:
                    fb_exc = inner_exc
                except RuntimeError:
                    pass
        if str(exc) == "SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED" or (
            fb_exc is not None and str(fb_exc) == "SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED"
        ):
            for cand_resp in ([fb_response, response] if fb_response is not None else [response]):
                if isinstance(cand_resp, dict) and isinstance(cand_resp.get("content"), str):
                    recovered = _recover_supporting_quotes_selection(
                        cand_resp["content"],
                        candidates,
                        rows_by_transcript=rows_by_transcript or {},
                        dialogue_batch=dialogue_batch,
                    )
                    if recovered is not None:
                        write_json(proof, {"status": "RESPONSE_RECOVERED_QUOTES", "messages": messages,
                                           "candidate_count": len(candidates), "multimodal_issue": str(exc),
                                           "response": cand_resp})
                        recovered["provider"] = cand_resp.get("provider", response["provider"])
                        recovered["model"] = str(cand_resp.get("model") or model)
                        return recovered
        if (
            len(candidates) >= 6
            and not dialogue_batch
            and str(exc) in {"SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED", "SOURCE_LED_CANDIDATE_ID_INVALID"}
        ):
            try:
                bad_ids = set(json.loads(response["content"]).get("selected_candidate_ids") or [])
            except Exception:
                bad_ids = set()
            alt_candidates = [c for c in candidates if c.get("candidate_id") not in bad_ids]
            if alt_candidates:
                alt_messages = _prompt(trace, alt_candidates, rows_by_transcript, dialogue_batch=dialogue_batch)
                alt_call = router_call or (lambda msgs: _call_authorized_router(root, msgs))
                alt_resp = None
                try:
                    alt_resp = alt_call(alt_messages)
                except RuntimeError:
                    alt_resp = _call_gemini_pool_text_fallback(root, alt_messages) if router_call is None else None
                if (isinstance(alt_resp, dict) and isinstance(alt_resp.get("content"), str)
                        and alt_resp.get("provider") in {"gemini_flash", "groq"}):
                    try:
                        validated = validate_selection(alt_resp["content"], alt_candidates,
                                                       rows_by_transcript=rows_by_transcript or {},
                                                       dialogue_batch=dialogue_batch)
                    except ValueError:
                        validated = _recover_supporting_quotes_selection(
                            alt_resp["content"],
                            alt_candidates,
                            rows_by_transcript=rows_by_transcript or {},
                            dialogue_batch=dialogue_batch,
                        )
                    if validated is not None:
                        write_json(proof, {"status": "RESPONSE_RETRIED_NEXT_CANDIDATE", "messages": alt_messages,
                                           "candidate_count": len(alt_candidates), "prior_issue": str(exc),
                                           "response": alt_resp})
                        validated["provider"] = alt_resp["provider"]
                        validated["model"] = str(alt_resp.get("model") or "")
                        return validated
        write_json(proof, {"status": "SELECTION_HELD", "messages": messages,
                           "candidate_count": len(candidates), "response": response,
                           "validation_issue": str(exc)})
        exc.selection_report = str(proof)
        raise
    if len(candidates) >= 4 and not dialogue_batch and router_call is None:
        sel_c = validated["candidate"]
        sel_rows = (rows_by_transcript or {}).get(sel_c["source"]["transcript_sha256"], [])
        if sel_rows and not _trailing_breath_and_punct_ok(sel_rows, float(sel_c["start"]), float(sel_c["end"])):
            clean_cands = [
                c for c in candidates
                if _trailing_breath_and_punct_ok(
                    (rows_by_transcript or {}).get(c["source"]["transcript_sha256"], []),
                    float(c["start"]),
                    float(c["end"]),
                )
            ]
            if len(clean_cands) >= 2:
                try:
                    clean_msgs = _prompt(trace, clean_cands, rows_by_transcript, dialogue_batch=False)
                    clean_resp = _call_authorized_router(root, clean_msgs)
                    if isinstance(clean_resp, dict) and isinstance(clean_resp.get("content"), str) and clean_resp.get("provider") in {"gemini_flash", "groq"}:
                        clean_val = validate_selection(clean_resp["content"], clean_cands, rows_by_transcript=rows_by_transcript or {}, dialogue_batch=False)
                        clean_val["provider"] = clean_resp["provider"]
                        clean_val["model"] = str(clean_resp.get("model") or "")
                        return clean_val
                except Exception:
                    pass
    validated["provider"] = response["provider"]
    validated["model"] = model
    return validated
