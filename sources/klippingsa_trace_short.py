"""Compile a source-audio Short from a research trace using the existing editor."""
import json
import os
import re
import subprocess
from datetime import date, datetime, time, timedelta, timezone

from cut_scorer import sentence_completeness
from klippingsa_story_first import SPINE, _norm, _quote_matches, _transcript_rows, run
from klippingsa_story_paths import Storage
from newsroom.common import digest, file_sha, write_json

from .klippingsa_trending import topic_tokens


END = re.compile(r"""[.!?]['"”’)]*$""")
CTA = re.compile(r"\b(?:subscribe|notification bell|turn on notifications|check out my channel)\b", re.I)
OPENING = re.compile(r"^(?:now[, ]+)?(?:a|the) clip (?:surfaced|appeared)|^(?:here(?:'s| is) what|it started)", re.I)
DEPENDENT_OPENING = re.compile(r"^(?:and on this clip|and on that clip|and then|so this clip|then he|and he)\b", re.I)
WEAK_HOOK_OPENING = re.compile(
    r"^(?:(?:bro|bruh|man|yeah|nah|no|wait|like|uh|um|mm|hmm|mhm|right|exactly)[,\s]+)*(?:and|but|so|or|because|cause|cuz|'cause|which|that|if|when|while|there'?s|it'?s|that'?s|they'?re|this\s+thing)\b",
    re.I,
)
CONTINUATION_OPENING = re.compile(
    r"^(?:initially|basically|actually|honestly|okay|ok|alright|anyway|besides|meanwhile|mm|hmm|mhm|oh\s+yeah"
    r"|i'?m\s+not\s+saying|i\s+don'?t\s+even\s+think|i\s+mean"
    r"|remember\s+(?:last|two|when|that|the)"
    r"|(?:is|are|was|were|did|does)\s+there\s+a\b"
    r"|like\s+i\s+said\b|forget\s+the\b|you\s+know\s+what\s+i'?m\s+saying\b"
    r"|everything\s*[.!?])",
    re.I,
)
PRONOUN_OPENING = re.compile(r"^(?:he|she|they|him|her|them|it)(?:'s|'re|'d|'ll|'ve)?\b", re.I)
STUTTER_OPENING = re.compile(r"^\s*([A-Za-z']+)[,\s]+\1\b", re.I)
FILLER_PHRASE = re.compile(r"\b(?:you know|uh+|um+)\b", re.I)
PAYOFF = re.compile(r"\b(?:called|calls|texted|texts|told|replied|responded|posted|confirmed|denied)\b", re.I)
_DANGLING_END_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "because", "but", "for", "from", "if",
    "in", "into", "is", "like", "my", "of", "on", "or", "our", "so", "that",
    "the", "their", "this", "to", "was", "were", "when", "which", "while",
    "with", "you", "your",
})
_CROSSTALK_STUTTER_RE = re.compile(r"\b(no|wait|yeah|bro)[,.!?]?\s+\1\b.*\b(no|wait|yeah|bro)[,.!?]?\s+\2\b", re.I)


def _is_messy_crosstalk_opener(text, selected):
    """Reject cross-talk, false-start ellipsis, or repeated-clause stutters in opening words."""
    head_words = list(selected[:30])
    if any("…" in str(w.get("word", "")) or "..." in str(w.get("word", "")) for w in head_words[:22]):
        return True
    head_text = " ".join(str(w.get("word", "")).strip() for w in head_words[:28])
    if _CROSSTALK_STUTTER_RE.search(head_text):
        return True
    toks = [t for t in (re.sub(r"[^a-z0-9']", "", str(w.get("word", "")).casefold()) for w in head_words[:26]) if t]
    for n in (2, 3, 4):
        for idx in range(0, max(0, len(toks) - n)):
            gram = tuple(toks[idx:idx + n])
            max_gap = 6 if n >= 3 else 1
            for pos in range(idx + n, min(len(toks) - n + 1, idx + n + max_gap)):
                if tuple(toks[pos:pos + n]) == gram:
                    return True
    return False


def _published_datetime(source):
    """Parse an exact timestamp, falling back to conservative UTC midnight for date-only metadata."""
    value = source.get("published_at")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        except ValueError:
            try:
                parsed_date = date.fromisoformat(raw[:10])
                return datetime.combine(parsed_date, time.min, tzinfo=timezone.utc)
            except ValueError:
                pass
    fallback = source.get("published")
    if isinstance(fallback, str):
        try:
            parsed = datetime.fromisoformat(fallback.strip().replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        except ValueError:
            try:
                parsed_date = (date.fromisoformat(fallback[:10]) if "-" in fallback[:10]
                               else datetime.strptime(fallback[:8], "%Y%m%d").date())
                return datetime.combine(parsed_date, time.min, tzinfo=timezone.utc)
            except (ValueError, TypeError):
                return None
    return None


def _published_within(source, *, now, window_hours):
    published = _published_datetime(source)
    if published is None:
        return False
    current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    published = published.astimezone(timezone.utc)
    current = current.astimezone(timezone.utc)
    cutoff = current - timedelta(hours=float(window_hours))
    return cutoff <= published <= current


def _passages(words, anchors, subject, review_anchors=(), *, min_seconds=6, max_seconds=45,
              source_led=False, verified_audio_ends=(), clean_hooks_override=None):
    words = [word for word in words if float(word["end"]) > float(word["start"])]
    audio_ends = set(verified_audio_ends) if source_led else set()
    def terminal(word):
        return bool(END.search(word["word"].strip()) or round(float(word["end"]), 6) in audio_ends)
    if clean_hooks_override is None:
        clean_hooks = source_led and os.environ.get("SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS") == "1"
    else:
        clean_hooks = bool(source_led and clean_hooks_override)
    allow_zero = bool(source_led and words and (
        not clean_hooks or float(words[0]["start"]) >= 0.4 or str(words[0]["word"]).strip()[:1].isupper()
    ))
    starts = ([0] if allow_zero else []) + [
        index for index in range(1, len(words)) if terminal(words[index - 1])]
    for first in starts:
        start = float(words[first]["start"])
        for index in range(first, len(words)):
            end = float(words[index]["end"])
            duration = end - start
            if duration > max_seconds:
                break
            if duration < min_seconds or not terminal(words[index]):
                continue
            selected = words[first:index + 1]
            last_raw = str(words[index]["word"]).strip()
            has_punct_end = bool(END.search(last_raw))
            last_token = last_raw.strip(".,!?;:\"'”’)").casefold()
            next_gap = (float(words[index + 1]["start"]) - end) if index + 1 < len(words) else 1.0
            if clean_hooks and not has_punct_end and last_token in _DANGLING_END_WORDS:
                continue
            if clean_hooks and last_raw.endswith("?"):
                continue
            first_char = str(words[first]["word"]).strip()[:1]
            text = " ".join(str(word["word"]).strip() for word in selected)
            if clean_hooks and PRONOUN_OPENING.search(text):
                opening_tokens = [str(w["word"]).strip(".,!?;:\"'”’)") for w in selected[1:8]]
                has_named_subject = any(
                    tok and tok[:1].isupper() and tok.casefold() not in {"i", "i'm", "i've", "i'd", "i'll"}
                    for tok in opening_tokens
                )
                if not has_named_subject:
                    continue
            if (CTA.search(text) or DEPENDENT_OPENING.search(text)
                    or (clean_hooks and (
                        WEAK_HOOK_OPENING.search(text)
                        or CONTINUATION_OPENING.search(text)
                        or STUTTER_OPENING.search(text)
                        or _is_messy_crosstalk_opener(text, selected)
                        or (len(FILLER_PHRASE.findall(text)) / max(1, len(selected)) > 0.06)
                        or (first_char and not (first_char.isupper() or first_char.isdigit()))
                    ))
                    or not sentence_completeness(text)[0]):
                continue
            tokens = topic_tokens(text)
            coverage = len(subject & tokens)
            references = anchors & tokens
            review_only = bool(tokens.intersection(review_anchors) and PAYOFF.search(text))
            if source_led or coverage >= 2 or (coverage >= 1 and references) or review_only:
                max_gap = max((float(b["start"]) - float(a["end"]) for a, b in zip(selected, selected[1:])), default=0.0)
                if clean_hooks:
                    opening_gap = max(
                        (float(b["start"]) - float(a["end"])
                         for a, b in zip(selected, selected[1:])
                         if float(a["start"]) < start + 4.0),
                        default=0.0,
                    )
                    max_word_dur = max((float(w["end"]) - float(w["start"]) for w in selected), default=0.0)
                    if max_gap > 3.2 or opening_gap > 1.6 or max_word_dur > 2.2:
                        continue
                ending = " ".join(word["word"] for word in selected[-18:])
                story_shape = 2 * bool(OPENING.search(text)) + 2 * bool(PAYOFF.search(ending))
                target = (36 if clean_hooks else 38) if min_seconds >= 30 else 28
                boundary_quality = (int(has_punct_end) + int(max_gap < 1.4)) if clean_hooks else (max_gap < 1.4)
                final_end = end
                if clean_hooks and index + 1 < len(words) and next_gap >= 0.25:
                    candidate_pad = round(min(end + 0.35, float(words[index + 1]["start"]) - 0.06), 3)
                    if candidate_pad > end and candidate_pad - start <= max_seconds:
                        final_end = candidate_pad
                yield ((story_shape, coverage, len(references), boundary_quality, -abs(duration - target)), start, final_end, text)


_BASELINE_SA_CREATORS = (
    "MacG", "Sol Phenduka", "Podcast and Chill", "Spreading Humours",
    "Read The Room", "Phil Mphela", "Londie", "L-Tido", "Sonwabile",
    "Glitch Africa", "Sun-EL Musician", "Murumba Pitch", "Cyan Boujee",
    "Naqueeda", "DJ Zinhle", "Shebeshxt", "Nota Baloyi", "Usimamane",
    "Morda", "Black Coffee", "Cassper Nyovest", "Kabza De Small", "DJ Maphorisa",
)
_GENERIC_TOPIC_TERMS = frozenset({
    "episode", "update", "full", "video", "podcast", "talks", "talk", "vs",
    "news", "live", "latest", "part", "reaction", "reacts", "interview",
})


def _asr_vocab_prompt(trace, source):
    """Build an opt-in punctuated SA proper-noun prompt for Modal Whisper transcription."""
    if os.environ.get("SA_BOT_KLIPPINGSA_ASR_VOCAB_PROMPT") != "1":
        return None
    raw_fields = [
        source.get("publisher") if isinstance(source, dict) else None,
        trace.get("topic") if isinstance(trace, dict) else None,
        trace.get("search_anchor") if isinstance(trace, dict) else None,
        source.get("public_title") if isinstance(source, dict) else None,
    ]
    terms = []
    seen = set()

    def _add(term):
        cleaned = re.sub(r"[^\w\s&'.-]", " ", str(term or ""))
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -.,:|/")
        if len(cleaned) < 2:
            return
        words = [w for w in cleaned.split() if w.casefold() not in _GENERIC_TOPIC_TERMS]
        if not words:
            return
        phrase = " ".join(words[:4])
        key = phrase.casefold()
        if key not in seen:
            seen.add(key)
            terms.append(phrase)

    for value in raw_fields:
        if not value:
            continue
        for chunk in re.split(r"[|\-:;/,\n+&]+|\b(?:vs\.?|on|and|with)\b", str(value), flags=re.I):
            _add(chunk)
            if len(terms) >= 10:
                break
        if len(terms) >= 10:
            break
    joined = " ".join(str(v or "") for v in raw_fields).casefold()
    if len(terms) < 10 and ("read the room" in joined or "macg" in joined):
        _add("Spreading Humours")

    prefix = "Welcome to Podcast and Chill. Today we discuss "
    body = ""
    for term in terms[:10]:
        addition = term if not body else f", {term}"
        if len(prefix) + len(body) + len(addition) + 1 > 220:
            break
        body += addition
    return f"{prefix}{body}." if body else None


def _evidence_quote(rows, start, end, targets):
    cut = [word for word in rows if start <= float(word["start"]) < float(word["end"]) <= end]
    quotes = []
    for index in range(len(cut) - 3):
        excerpt = " ".join(word["word"].strip() for word in cut[index:index + 4])
        if _quote_matches(rows, _norm(excerpt), start, end):
            quotes.append((len(topic_tokens(excerpt) & targets), excerpt))
    return max(quotes, key=lambda item: item[0])[1] if quotes else None


def _semantic_boundary_metadata(selection):
    candidate = selection["candidate"]
    return {"boundary_basis": "SEMANTIC_INFERENCE", "av_hold": True, "production_ready": False,
        "semantic_boundary_review": {"candidate_id": candidate["candidate_id"],
            "source_sha256": candidate["source"]["media_sha256"],
            "transcript_sha256": candidate["source"]["transcript_sha256"],
            "first_word_id": candidate["first_word_id"], "last_word_id": candidate["last_word_id"],
            "proof_path": selection["proof_path"], "proof_sha256": selection["proof_sha256"],
            "provider": selection["provider"], "model": selection["model"],
            "supporting_spans": selection["supporting_quotes"],
            "confidence_is_completeness_proof": False}}


def _persist_semantic_boundary_hold(storage, result, selection):
    """Persist the semantic-only hold alongside EDL and technical render receipts."""
    from newsroom.common import write_json

    if not isinstance(result, dict) or not result.get("run_dir"):
        return False
    try:
        run_dir = storage.output(result["run_dir"])
        edl_path = storage.output(run_dir / "edl.json")
        receipt_path = storage.output(run_dir / "receipt.json")
    except (OSError, ValueError, TypeError):
        return False
    if not edl_path.is_file() or not receipt_path.is_file():
        return False
    try:
        edl = json.loads(edl_path.read_text(encoding="utf-8-sig"))
        receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
        projects = edl.get("projects") or []
        semantic_projects = []
        for project in projects:
            if project.get("boundary_basis") != "SEMANTIC_INFERENCE":
                continue
            if project.get("av_hold") is not True or project.get("production_ready") is not False:
                return False
            semantic_projects.append({"project_id": project.get("project_id"),
                "kind": project.get("kind"), "boundary_basis": "SEMANTIC_INFERENCE",
                "av_hold": True, "production_ready": False,
                "semantic_boundary_review_receipt": selection["proof_path"]})
        if not semantic_projects:
            return False
        receipt.update(status="HOLD_FOR_AUDIOVISUAL_BOUNDARY_REVIEW",
            boundary_basis="SEMANTIC_INFERENCE", av_hold=True, production_ready=False,
            confidence_is_completeness_proof=False,
            semantic_boundary_review_receipt=selection["proof_path"],
            semantic_boundary_projects=semantic_projects)
        for output in receipt.get("rendered", []) or []:
            if output.get("kind") == "short":
                output.update(boundary_basis="SEMANTIC_INFERENCE", av_hold=True, production_ready=False)
        write_json(receipt_path, receipt)
        return True
    except (OSError, TypeError, ValueError, KeyError):
        return False


def review_short(root, trace, *, editor=run, dialogue_batch=False):
    from klippingsa_daily_slots import SAST

    storage = Storage(root)
    if not isinstance(trace, dict):
        trace = json.loads(storage.input(trace).read_text(encoding="utf-8"))
    choices = []
    subject = topic_tokens(trace["search_anchor"])
    daily = os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1"
    source_led_enabled = os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED") == "1"
    source_led_candidates = []
    source_led_rows = {}
    source_led_selection = None
    source_led_by_interval = {}
    semantic_sources = []
    semantic_boundary_selection = None
    semantic_by_interval = {}
    checked_sources = []
    duration_limits = {"min_seconds": 30, "max_seconds": 60} if daily else {}
    now = datetime.now(SAST)
    anchors = set().union(*(set(item.get("match_terms", [])) for item in trace["queries"]))

    source_led_payloads = []
    source_led_strict_only = [True]

    def _prepare_source_led(src, src_payload, *, clean_hooks_override=None):
        src_rows = _transcript_rows(src_payload)
        source_led_rows[src["transcript_sha256"]] = src_rows
        if os.environ.get("SA_BOT_KLIPPINGSA_SEMANTIC_BOUNDARIES") == "1":
            semantic_sources.append({"source": src, "words": src_rows})
        audio_ends = set()
        if storage.is_dev:
            from .klippingsa_source_led import source_pause_evidence
            try:
                audio_ends, audio_proof = source_pause_evidence(src, src_rows, storage)
                src = {**src, "audio_boundary_evidence": audio_proof}
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                return None, {"status": "HOLD", "reason": "SOURCE_LED_AUDIO_BOUNDARY_FAILED",
                              "issue": type(exc).__name__, "rendered": []}
        source_led_max_s = 60
        added = []
        for sc, st, en, txt in _passages(
                src_rows, set(), set(), min_seconds=30, max_seconds=source_led_max_s, source_led=True,
                verified_audio_ends=audio_ends, clean_hooks_override=clean_hooks_override):
            added.append({"score": sc, "source": src, "start": st, "end": en, "text": txt})
        if (
            not added
            and clean_hooks_override is None
            and os.environ.get("SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS") == "1"
        ):
            for sc, st, en, txt in _passages(
                    src_rows, set(), set(), min_seconds=30, max_seconds=source_led_max_s, source_led=True,
                    verified_audio_ends=audio_ends, clean_hooks_override=False):
                added.append({"score": sc, "source": src, "start": st, "end": en, "text": txt})
            if added:
                source_led_strict_only[0] = False
        elif clean_hooks_override is False:
            source_led_strict_only[0] = False
        source_led_candidates.extend(added)
        source_led_payloads.append((src, src_payload))
        return src, None

    primary_only = os.environ.get("SA_BOT_KLIPPINGSA_PRIMARY_STUDIOS_ONLY") == "1"
    if primary_only:
        from .klippingsa_trending import PRIMARY_CREATOR_FEEDS
    for check in trace["source_checks"]:
        path = storage.input(check["report_path"])
        report = json.loads(path.read_text(encoding="utf-8"))
        for source in [*report["sources"], *report["attributed_sources"]]:
            from klippingsa_drama_research import CONTROL_IDS
            if (source.get("source_id") in CONTROL_IDS
                    or any(blocked in str(source.get("url", "")) for blocked in CONTROL_IDS)):
                continue
            if "eligible_source_urls" in trace and source["url"] not in trace["eligible_source_urls"]:
                continue
            if primary_only and source.get("publisher") not in PRIMARY_CREATOR_FEEDS:
                continue
            title = source.get("public_title") or ""
            if daily:
                from .klippingsa_trending import discovery_hours
                if not _published_within(source, now=now, window_hours=discovery_hours()):
                    continue
                if not source_led_enabled and len(subject & topic_tokens(title)) < 2:
                    continue
            media = storage.input(source["path"])
            transcript = storage.input(source["transcript_path"])
            if file_sha(media) != source["media_sha256"] or file_sha(transcript) != source["transcript_sha256"]:
                continue
            if storage.is_dev:
                from klippingsa_drama_research import require_hd_video
                try:
                    require_hd_video(media)
                except (OSError, ValueError, subprocess.SubprocessError):
                    continue
            payload = json.loads(transcript.read_text(encoding="utf-8"))
            if payload.get("source_sha256") != source["media_sha256"]:
                continue
            if storage.is_dev and os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") == "1":
                from .klippingsa_asr_refresh import refresh_requested_asr
                vocab_prompt = _asr_vocab_prompt(trace, source)
                refresh_kwargs = {"initial_prompt": vocab_prompt} if vocab_prompt else {}
                source, payload = refresh_requested_asr(source, payload, storage, **refresh_kwargs)
            if storage.is_dev and os.environ.get("SA_BOT_KLIPPINGSA_GEMINI_ASR_AUDIT") == "1":
                from .klippingsa_asr_polish import polish_asr_with_audio
                source, payload = polish_asr_with_audio(source, payload, storage)
            checked_sources.append(source)
            if source_led_enabled:
                source, boundary_hold = _prepare_source_led(source, payload)
                if boundary_hold is not None:
                    return boundary_hold
            proper_refs = topic_tokens(title) - subject - {"episode", "returns", "addresses", "reply", "answers"}
            captured_anchors = anchors | set(source.get("matched_reference_terms", []))
            matching_anchors = captured_anchors & proper_refs
            titled_reply = bool(source.get("publisher_id") and subject & topic_tokens(title)
                                and re.search(r"\b(?:addresses|answers|responds?|reply)\b", title, re.I))
            for score, start, end, text in _passages(
                    _transcript_rows(payload), captured_anchors, subject,
                    review_anchors=matching_anchors if titled_reply else (),
                    **duration_limits,
            ):
                choices.append((score, source, start, end, text))
    if source_led_enabled:
        # Lexical matches can rank discovery candidates, but source-led mode
        # always replaces them with candidates that passed the semantic gate.
        choices = []

        def _run_source_led_selection():
            nonlocal semantic_boundary_selection, source_led_selection
            if (not source_led_candidates and semantic_sources
                    and os.environ.get("SA_BOT_KLIPPINGSA_SEMANTIC_BOUNDARIES") == "1"):
                from .klippingsa_semantic_boundaries import select as select_semantic_boundaries
                semantic_boundary_selection = select_semantic_boundaries(
                    storage.root, trace, semantic_sources, dialogue_batch=dialogue_batch)
                for selected in semantic_boundary_selection["arcs"]:
                    chosen = selected["candidate"]
                    key = (chosen["source"]["media_sha256"], float(chosen["start"]), float(chosen["end"]))
                    semantic_by_interval[key] = {**selected,
                        "provider": semantic_boundary_selection["provider"],
                        "model": semantic_boundary_selection["model"],
                        "proof_path": semantic_boundary_selection["proof_path"],
                        "proof_sha256": semantic_boundary_selection["proof_sha256"]}
                    choices.append(((1, 0, 0, 0, -abs((chosen["end"] - chosen["start"]) - 38)),
                                    chosen["source"], chosen["start"], chosen["end"], chosen["text"]))
            else:
                from .klippingsa_source_led import select as select_source_led
                select_kwargs = {"dialogue_batch": True} if dialogue_batch else {}
                source_led_selection = select_source_led(storage.root, trace, source_led_candidates,
                                                         rows_by_transcript=source_led_rows, **select_kwargs)
                for selected in source_led_selection["selections"]:
                    chosen = selected["candidate"]
                    key = (chosen["source"]["media_sha256"], float(chosen["start"]), float(chosen["end"]))
                    source_led_by_interval[key] = {**selected, "provider": source_led_selection["provider"],
                                                   "model": source_led_selection["model"],
                                                   "topic": source_led_selection.get("topic")}
                    choices.append(((1, 1, 0, 0, -abs((chosen["end"] - chosen["start"]) - 38)),
                                    chosen["source"], chosen["start"], chosen["end"], chosen["text"]))

        def _retry_alt_window(first_exc):
            if os.environ.get("SA_BOT_KLIPPINGSA_ALT_WINDOW_FALLBACK") != "1":
                return False
            issue_code = (str(first_exc) if str(first_exc).startswith(("SOURCE_LED_", "SEMANTIC_BOUNDARY_"))
                          else type(first_exc).__name__)
            if issue_code not in {
                    "SOURCE_LED_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT",
                    "SEMANTIC_BOUNDARY_NON_EDITORIAL_PROMO_OR_ANNOUNCEMENT",
                    "SOURCE_LED_CONTEXT_MISSING",
                    "SOURCE_LED_NO_COMPLETE_CANDIDATES"}:
                return False
            for src in checked_sources:
                if float(src.get("provider_duration_seconds") or 0) <= 600:
                    continue
                cap_ref = src.get("caption_index_path")
                if not cap_ref or not storage.input(cap_ref).is_file():
                    continue
                old_off = float(src.get("source_time_offset") or 0.0)
                excluded = [[0.0, 120.0]]
                if old_off > 0:
                    excluded.append([old_off, old_off + 110.0])
                from klippingsa_drama_research import _acquire, _source_evidence, require_hd_video
                from .klippingsa_source_evidence import _default_transcriber
                alt_dir = storage.output("research/creator_evidence/alt_" + digest([src["url"], old_off])[:12])
                alt_dir.mkdir(parents=True, exist_ok=True)
                terms = sorted(t for t in subject if t not in {"calls", "drama", "finally", "new", "reacts", "speaks", "viral"})
                model_name = "small.en" if storage.input("cache/models/faster-whisper-small.en/model.bin").is_file() else "base"
                transcriber = _default_transcriber(storage, model_name)
                try:
                    captured = _acquire({
                        "url": src["url"],
                        "publisher": src["publisher"],
                        "publisher_id": src.get("publisher_id"),
                        "discovery_title": trace.get("topic") or src.get("public_title") or "",
                        "questions": [{"terms": terms, "alternate_terms": []}],
                        "excluded_caption_ranges": excluded,
                    }, alt_dir)
                    alt_src = _source_evidence(captured, storage, alt_dir, transcriber)
                    if storage.is_dev:
                        require_hd_video(storage.input(alt_src["path"]))
                    alt_payload = json.loads(storage.input(alt_src["transcript_path"]).read_text(encoding="utf-8"))
                    if storage.is_dev and os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") == "1":
                        from .klippingsa_asr_refresh import refresh_requested_asr
                        vocab_prompt = _asr_vocab_prompt(trace, alt_src)
                        refresh_kwargs = {"initial_prompt": vocab_prompt} if vocab_prompt else {}
                        alt_src, alt_payload = refresh_requested_asr(alt_src, alt_payload, storage, **refresh_kwargs)
                except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
                    continue
                source_led_candidates.clear()
                source_led_rows.clear()
                semantic_sources.clear()
                _, boundary_hold = _prepare_source_led(alt_src, alt_payload)
                if boundary_hold is not None:
                    return False
                return True
            return False

        def _retry_relaxed_hooks(first_exc):
            if not source_led_strict_only[0] or os.environ.get("SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS") != "1":
                return False
            issue_code = (str(first_exc) if str(first_exc).startswith(("SOURCE_LED_", "SEMANTIC_BOUNDARY_"))
                          else type(first_exc).__name__)
            if issue_code not in {
                    "SOURCE_LED_CONTEXT_MISSING",
                    "SOURCE_LED_SELECTION_COUNT_INVALID",
                    "SOURCE_LED_NO_COMPLETE_CANDIDATES",
                    "SOURCE_LED_SETUP_PAYOFF_EVIDENCE_MISSING",
                    "SOURCE_LED_SUPPORTING_QUOTE_UNGROUNDED"}:
                return False
            prev_keys = {(c["source"]["media_sha256"], round(float(c["start"]), 3), round(float(c["end"]), 3))
                         for c in source_led_candidates}
            rebuilt = []
            for src, src_payload in source_led_payloads:
                src_rows = source_led_rows.get(src["transcript_sha256"]) or _transcript_rows(src_payload)
                for sc, st, en, txt in _passages(
                        src_rows, set(), set(), min_seconds=30, max_seconds=60, source_led=True,
                        clean_hooks_override=False):
                    rebuilt.append({"score": sc, "source": src, "start": st, "end": en, "text": txt})
            new_keys = {(c["source"]["media_sha256"], round(float(c["start"]), 3), round(float(c["end"]), 3))
                        for c in rebuilt}
            if not rebuilt or new_keys.issubset(prev_keys):
                return False
            source_led_strict_only[0] = False
            source_led_candidates[:] = rebuilt
            return True

        try:
            _run_source_led_selection()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if _retry_alt_window(exc) or _retry_relaxed_hooks(exc):
                try:
                    semantic_boundary_selection = None
                    source_led_selection = None
                    choices.clear()
                    _run_source_led_selection()
                except (OSError, RuntimeError, TypeError, ValueError) as retry_exc:
                    return {"status": "HOLD", "reason": "SOURCE_LED_SELECTION_FAILED",
                            "source_led_selection_report": getattr(retry_exc, "selection_report", None),
                            "source_led_issue": (str(retry_exc) if str(retry_exc).startswith(("SOURCE_LED_", "SEMANTIC_BOUNDARY_"))
                                                 else type(retry_exc).__name__), "rendered": []}
            else:
                return {"status": "HOLD", "reason": "SOURCE_LED_SELECTION_FAILED",
                        "source_led_selection_report": getattr(exc, "selection_report", None),
                        "source_led_issue": (str(exc) if str(exc).startswith(("SOURCE_LED_", "SEMANTIC_BOUNDARY_"))
                                             else type(exc).__name__), "rendered": []}
    if not choices:
        return {"status": "NO_GROUNDED_SHORT_PASSAGE", "rendered": []}
    choices.sort(key=lambda item: item[0], reverse=True)
    framing_plans = {}
    if storage.is_dev and os.environ.get("SA_BOT_KLIPPINGSA_SPEAKER_FRAMING") == "1":
        from .klippingsa_trace_framing import plan_short_camera
        from .klippingsa_framing_selection import select_framed_choices
        choices, framing_plans, selection_report = select_framed_choices(
            choices, storage, _transcript_rows, plan_short_camera, require_companion=dialogue_batch)
        if not choices:
            return {"status": "HOLD", "reason": "AUTOMATIC_SPEAKER_FRAMING_UNRESOLVED",
                    "framing_selection_report": str(selection_report), "rendered": []}
    primary = choices[0]
    companion = None
    if dialogue_batch:
        for primary in choices:
            _, candidate_source, a, b, _ = primary
            companion = next((row for row in choices if row[1]["media_sha256"] == candidate_source["media_sha256"]
                              and (0 <= a - row[3] <= 12 or 0 <= row[2] - b <= 12)), None)
            if companion:
                break
        if not companion:
            return {"status": "NO_DISTINCT_COMPANION_PASSAGE", "rendered": []}
    _, source, start, end, text = primary
    payload = json.loads(storage.input(source["transcript_path"]).read_text(encoding="utf-8"))
    rows = [r for r in _transcript_rows(payload) if float(r["end"]) > float(r["start"])]
    targets = subject | anchors | set(source.get("matched_reference_terms", []))
    primary_led = source_led_by_interval.get((source["media_sha256"], float(start), float(end)))
    primary_semantic = semantic_by_interval.get((source["media_sha256"], float(start), float(end)))

    def _pick_grounded_quote(win_start, win_end, *selections):
        window_text = _norm(" ".join(
            str(r.get("word", r.get("text", "")))
            for r in rows
            if float(r["end"]) > win_start - 0.02 and float(r["start"]) < win_end + 0.02
        ))
        raw_quotes = []
        for sel in selections:
            if sel is not None:
                raw_quotes.extend(q.get("quote") for q in sel.get("supporting_quotes") or [])
        for cand_q in raw_quotes:
            norm_q = _norm(cand_q)
            if norm_q and norm_q in window_text and _quote_matches(rows, norm_q, win_start, win_end):
                return cand_q
        return _evidence_quote(rows, win_start, win_end, targets)

    quote = _pick_grounded_quote(start, end, primary_semantic, primary_led)
    if not quote:
        return {"status": "NO_CONTIGUOUS_SOURCE_QUOTE", "rendered": []}
    topic_id = "klippingsa-" + digest([source["url"], start, end, source["media_sha256"]])[:20]
    evidence_id = topic_id + "-source"
    record = {
        "source_id": source["source_id"], "path": source["path"], "sha256": source["media_sha256"],
        "original_url": source["url"], "published_at": source.get("published_at", source["published"]),
        "source_time_offset": source["source_time_offset"],
        "transcript": {"path": source["transcript_path"], "sha256": source["transcript_sha256"],
                       "source_sha256": source["media_sha256"]},
    }
    segment = {
        "id": evidence_id, "source_id": source["source_id"], "beat_type": "receipt",
        "source_start": start, "source_end": end, "sentence_start": start, "sentence_end": end,
        "evidence_ids": [evidence_id], "text": text, "evidence_quote": quote, "quote_verified": True,
        "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
        "quote_audio_verified": False, "evidence_attribution": source["publisher"],
    }
    manifest = {"channel": "klippingsa", "topic_id": topic_id, "primary_source_id": record["source_id"],
                "sources": [record], "story_spine": list(SPINE),
                "projects": [{"channel": "klippingsa", "kind": "short", "parent_story_id": topic_id,
                              "parent_evidence_ids": [evidence_id], "segments": [segment],
                              "caption_profile": {"channel": "klippingsa", "font_size": 96,
                                                  "high_contrast": True}}]}
    if trace.get("short_context_label"):
        manifest["projects"][0]["source_context_label"] = trace["short_context_label"]
    aliases = trace.get("caption_aliases", [])
    extension = None
    if aliases and source.get("publisher_id"):
        segment["caption_aliases"] = [rule for rule in aliases
                                      if rule.get("publisher_id") == source["publisher_id"]]
    if companion:
        _, _, second_start, second_end, second_text = companion
        companion_led = source_led_by_interval.get((source["media_sha256"],
                                                     float(second_start), float(second_end)))
        companion_semantic = semantic_by_interval.get((source["media_sha256"],
                                                        float(second_start), float(second_end)))
        second_quote = _pick_grounded_quote(second_start, second_end, companion_semantic, companion_led)
        if not second_quote:
            return {"status": "NO_CONTIGUOUS_COMPANION_QUOTE", "rendered": []}
        second = {**segment, "id": evidence_id + "-second", "source_start": second_start,
                  "source_end": second_end, "sentence_start": second_start, "sentence_end": second_end,
                  "text": second_text, "evidence_quote": second_quote}
        first_short = manifest["projects"][0]
        second_short = {**first_short, "segments": [second]}
        if primary_led is not None:
            first_short.update(topic_basis="SOURCE_AUDIO_ASR",
                source_led_selection={"candidate_id": primary_led["candidate"]["candidate_id"],
                    "provider": primary_led["provider"], "model": primary_led["model"],
                    "source_sha256": source["media_sha256"],
                    "transcript_sha256": source["transcript_sha256"],
                    "supporting_spans": primary_led["supporting_quotes"],
                    "audio_boundary_evidence": source.get("audio_boundary_evidence")})
            if os.environ.get("SA_BOT_KLIPPINGSA_SMART_CAPTIONS") == "1" and str(primary_led.get("topic") or "").strip():
                first_short["clip_headline"] = str(primary_led["topic"]).strip()
        if companion_led is not None:
            second_short.update(topic_basis="SOURCE_AUDIO_ASR",
                source_led_selection={"candidate_id": companion_led["candidate"]["candidate_id"],
                    "provider": companion_led["provider"], "model": companion_led["model"],
                    "source_sha256": source["media_sha256"],
                    "transcript_sha256": source["transcript_sha256"],
                    "supporting_spans": companion_led["supporting_quotes"],
                    "audio_boundary_evidence": source.get("audio_boundary_evidence")})
            if os.environ.get("SA_BOT_KLIPPINGSA_SMART_CAPTIONS") == "1" and str(companion_led.get("topic") or "").strip():
                second_short["clip_headline"] = str(companion_led["topic"]).strip()
        if primary_semantic is not None:
            first_short.update(_semantic_boundary_metadata(primary_semantic))
        if companion_semantic is not None:
            second_short.update(_semantic_boundary_metadata(companion_semantic))
        low, high = min(start, second_start), max(end, second_end)
        long_words = [w for w in _transcript_rows(payload) if w["start"] >= low and w["end"] <= high]
        long_text = " ".join(w["word"].strip() for w in long_words)
        if CTA.search(long_text) or not sentence_completeness(long_text)[0]:
            return {"status": "NO_INTACT_LONG_PASSAGE", "rendered": []}
        long_segment = {**segment, "id": evidence_id + "-long", "beat_type": "hook", "source_start": low,
                        "source_end": high, "sentence_start": low, "sentence_end": high, "text": long_text}
        if storage.is_dev and os.environ.get("SA_BOT_KLIPPINGSA_EXTENDED_LONG") == "1" and not trace.get("verified_receipt_cues"):
            from klippingsa_extended_source import capture, select_body

            origin = float(source["source_time_offset"])
            try:
                extended = capture(storage, source, origin + low)
                shift = origin - float(extended["source_time_offset"])
                expanded = _transcript_rows(json.loads(storage.input(extended["transcript_path"]).read_text(encoding="utf-8")))
                chosen = select_body(expanded, low + shift, high + shift, blocked=CTA)
                if chosen is None:
                    raise ValueError("No complete extended body contains both companion clips")
                _, body_start, body_end, text_body = chosen
                long_quote = _evidence_quote(expanded, body_start, min(body_end, high + shift + 5), targets)
                if long_quote is None:
                    raise ValueError("Extended body has no transcript-verifiable quote")
                alternate = source["source_id"] + "-extended"
                manifest["sources"].append({**record, "source_id": alternate, "path": extended["path"],
                    "sha256": extended["media_sha256"], "source_time_offset": extended["source_time_offset"],
                    "transcript": {"path": extended["transcript_path"], "sha256": extended["transcript_sha256"],
                                   "source_sha256": extended["media_sha256"]}})
                long_segment.update(source_id=alternate, source_start=body_start, source_end=body_end,
                    sentence_start=body_start, sentence_end=body_end, text=text_body, evidence_quote=long_quote)
                extension = {"status": "EXTENDED_BODY_SELECTED", "body_duration_seconds": round(body_end - body_start, 3)}
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
                extension = {"status": "EXTENSION_HELD", "reason": type(exc).__name__}
        manifest["projects"] = [{"channel": "klippingsa", "kind": "long", "source_dialogue_mode": "single_source",
                                 "story_spine": list(SPINE), "segments": [long_segment]}, first_short, second_short]
        if trace.get("verified_receipt_cues"):
            from klippingsa_receipt_plan import link_receipts

            vetted = []
            catalog = {}
            for cue in trace["verified_receipt_cues"]:
                row = dict(cue)
                try:
                    proof_path = storage.input(cue["proof_path"])
                    if file_sha(proof_path) != cue["proof_sha256"]:
                        raise ValueError("Receipt verification proof changed")
                    row["proof"] = json.loads(proof_path.read_text(encoding="utf-8"))
                    asset = cue["source"]
                    if (cue["receipt"]["source_id"] != asset["source_id"] or cue["receipt"]["source_sha256"] != asset["sha256"]
                            or file_sha(storage.input(asset["path"])) != asset["sha256"]):
                        raise ValueError("Receipt source binding failed")
                    catalog[asset["source_id"]] = asset
                except (OSError, ValueError, KeyError):
                    row["proof"] = {}
                vetted.append(row)
            sequence, missing = link_receipts({**long_segment, "cut_words": long_words}, vetted)
            long_project = manifest["projects"][0]
            if len(sequence) > 1:
                long_project.update(source_dialogue_mode="conversation_with_receipts", verified_receipt_sequence=True,
                                    segments=sequence)
                manifest["sources"].extend(catalog[key] for key in sorted({row["source_id"] for row in sequence} - {source["source_id"]}))
            if missing:
                long_project["unavailable_receipts"] = missing
    elif primary_led is not None:
        manifest["projects"][0].update(topic_basis="SOURCE_AUDIO_ASR",
            source_led_selection={"candidate_id": primary_led["candidate"]["candidate_id"],
                "provider": primary_led["provider"], "model": primary_led["model"],
                "source_sha256": source["media_sha256"],
                "transcript_sha256": source["transcript_sha256"],
                "supporting_spans": primary_led["supporting_quotes"],
                "audio_boundary_evidence": source.get("audio_boundary_evidence")})
        if os.environ.get("SA_BOT_KLIPPINGSA_SMART_CAPTIONS") == "1" and str(primary_led.get("topic") or "").strip():
            manifest["projects"][0]["clip_headline"] = str(primary_led["topic"]).strip()
    elif primary_semantic is not None:
        manifest["projects"][0].update(_semantic_boundary_metadata(primary_semantic))
    path_mode = "dialogue" if dialogue_batch else "shorts"
    if semantic_boundary_selection is not None:
        manifest.update(boundary_basis="SEMANTIC_INFERENCE", av_hold=True,
                        production_ready=False, confidence_is_completeness_proof=False,
                        semantic_boundary_review_receipt=semantic_boundary_selection["proof_path"])
    path = storage.output(f"research/story_trace/{path_mode}/{topic_id}.json")
    if storage.is_dev:
        from .klippingsa_trace_framing import plan_short_camera
        for index, project in enumerate(manifest["projects"]):
            if project["kind"] != "short":
                continue
            clip = project["segments"][0]
            a, b = clip["source_start"], clip["source_end"]
            anchors = [float(w["end"]) for w in _transcript_rows(payload) if a <= w["start"] <= w["end"] <= b]
            proof = path.with_suffix(".framing.json" if not dialogue_batch else f".{index}.framing.json")
            scene_aware = os.environ.get("SA_BOT_KLIPPINGSA_SPEAKER_FRAMING") == "1"
            framing = framing_plans.get((source["media_sha256"], a, b))
            if framing is None:
                framing = plan_short_camera(storage.input(source["path"]), a, b, anchors, source["media_sha256"], proof,
                                            **({"scene_aware": True} if scene_aware else {}))
            if scene_aware and framing is None:
                return {"status": "HOLD", "reason": "AUTOMATIC_SPEAKER_FRAMING_UNRESOLVED",
                        "framing_receipt": str(proof), "rendered": []}
            if framing:
                project["reviewed_camera_plan"] = framing
                if framing.get("framing_mode") == "SOURCE_FIT_PREVIEW":
                    project.update(framing_mode="SOURCE_FIT_PREVIEW", av_hold=True, production_ready=False)
                    manifest.update(framing_mode="SOURCE_FIT_PREVIEW", av_hold=True, production_ready=False)
    write_json(path, manifest)
    config = json.loads((storage.root / "config/klippingsa_story_first.json").read_text(encoding="utf-8-sig"))
    config.update(enabled=True, independent_short=True, upload_enabled=False, publish_enabled=False)
    if dialogue_batch:
        config.update(independent_short=False, source_dialogue_profile=True, shorts_per_topic=2, minimum_long_seconds=None)
        if daily:
            config["companion_short_duration"] = (30, 60)
    if os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_DIALOGUE") == "1":
        config["source_dialogue_profile"] = True
    if os.environ.get("SA_BOT_KLIPPINGSA_FREE_AV_REVIEW") == "1":
        config["quality_review"] = {**config.get("quality_review", {}), "allow_free_multimodal": True}
    if os.environ.get("SA_BOT_KLIPPINGSA_AUDIO_DIPS") == "1":
        config["source_dialogue_audio_dips"] = True
    if os.environ.get("SA_BOT_KLIPPINGSA_COLD_OPEN") == "1":
        config["source_dialogue_cold_open"] = True
    if dialogue_batch and os.environ.get("SA_BOT_KLIPPINGSA_QSV_LONG") == "1":
        config["render"] = {**config.get("render", {}), "long_width": 1280, "long_height": 720, "long_encoder": "h264_qsv"}
    result = editor(storage.root, manifest=manifest, config=config)
    if manifest.get("framing_mode") == "SOURCE_FIT_PREVIEW":
        output = dict(result)
        output.update(status="HOLD_FOR_AUDIOVISUAL_FRAMING_REVIEW", framing_mode="SOURCE_FIT_PREVIEW",
                      av_hold=True, production_ready=False)
        if output.get("run_dir"):
            receipt_path = storage.output(output["run_dir"]) / "receipt.json"
            if receipt_path.is_file():
                receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
                receipt.update(status=output["status"], framing_mode="SOURCE_FIT_PREVIEW",
                               av_hold=True, production_ready=False)
                write_json(receipt_path, receipt)
        result = output
    if semantic_boundary_selection is not None:
        output = dict(result) if isinstance(result, dict) else {"editor_result": result}
        persisted = _persist_semantic_boundary_hold(storage, output, semantic_boundary_selection)
        output.update(status="HOLD_FOR_AUDIOVISUAL_BOUNDARY_REVIEW", production_ready=False,
            boundary_basis="SEMANTIC_INFERENCE", confidence_is_completeness_proof=False,
            av_hold=True, semantic_boundary_marker_persisted=persisted,
            semantic_boundary_review_receipt=semantic_boundary_selection["proof_path"])
        return {**output, "source_url": source["url"], "manifest_path": str(path),
                **({"extended_long": extension} if extension is not None else {})}
    return {**result, "source_url": source["url"], "manifest_path": str(path),
            **({"extended_long": extension} if extension is not None else {})}
