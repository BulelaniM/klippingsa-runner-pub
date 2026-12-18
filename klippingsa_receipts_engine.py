from __future__ import annotations

"""Strict proof-gated video receipts, verified SA public figure cutouts, and restrained shock-moment planning for KlippingSA 16:9 long-form."""

import base64
from difflib import SequenceMatcher
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import klippingsa_gemini_pool
from klippingsa_thumbnail import _detect_all
from klippingsa_viral_inserts import (
    _apply_subject_sticker_outline,
    _clean_text,
    _draw_rounded_card_base,
    _load_font,
    _sha256_file,
    _word_timeline,
)

GEMINI_MODEL = "gemini-3-flash-preview"
DEFAULT_MIN_CONFIDENCE = 0.85
MAX_RECEIPTS_PER_EPISODE = 3
MAX_CUTOUTS_PER_EPISODE = 3
MAX_BASS_DROPS_PER_EPISODE = 2
MIN_BASS_DROP_GAP_S = 90.0

_NOISE_LABEL_SUFFIXES = frozenset({
    "MONEY", "NEWS", "DRAMA", "DISCUSSION", "CLIP", "CLIPS", "VIDEO",
    "PHOTOS", "PHOTO", "PICTURES", "INTERVIEW", "PODCAST", "UPDATE",
    "STORY", "EXPOSED", "REACTIONS", "REACTION",
})


def _clean_receipt_display_label(label: str) -> str:
    """Strip trailing search-query keywords from PiP receipt headers while keeping the entity name."""
    raw = _clean_text(label or "RECEIPT", 28).upper()
    tokens = raw.split()
    while len(tokens) > 1 and re.sub(r"[^A-Z0-9]+", "", tokens[-1]) in _NOISE_LABEL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens) if tokens else "RECEIPT"


def _gemini_json_call(
    parts: list[dict[str, Any]],
    schema: dict[str, Any],
    *,
    api_key: str = "",
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Call Gemini model cascade returning parsed JSON, or {} on failure."""
    keys = klippingsa_gemini_pool.get_api_keys(api_key)
    if not keys:
        return {}
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.15,
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    try:
        body, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=keys[0],
            timeout=timeout_s,
        )
        text = klippingsa_gemini_pool.extract_text(body)
        return json.loads(text) if text else {}
    except Exception as exc:
        print(f"[editorial_plan] gemini_err={type(exc).__name__}: {str(exc)[:140]}", flush=True)
        return {}


def _gemini_pro_json_call(
    parts: list[dict[str, Any]],
    schema: dict[str, Any],
    *,
    api_key: str = "",
    timeout_s: float = 55.0,
) -> dict[str, Any]:
    """Call Gemini model cascade for high-precision visual receipt verification."""
    keys = klippingsa_gemini_pool.get_api_keys(api_key)
    if not keys:
        return {}
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    try:
        body, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=keys[0],
            timeout=timeout_s,
        )
        text = klippingsa_gemini_pool.extract_text(body)
        parsed = json.loads(text) if text else {}
        return parsed if isinstance(parsed, dict) and parsed else {}
    except Exception:
        return {}


def _inline_jpeg_part(image_path: Path) -> dict[str, Any]:
    raw = Path(image_path).read_bytes()
    return {
        "inlineData": {
            "mimeType": "image/jpeg",
            "data": base64.b64encode(raw).decode("ascii"),
        }
    }


def _editorial_plan_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "receipt_requests": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "trigger_time_s": {"type": "NUMBER"},
                        "duration_s": {"type": "NUMBER"},
                        "claim_summary": {"type": "STRING"},
                        "search_query": {"type": "STRING"},
                        "alt_search_query": {"type": "STRING"},
                        "verification_question": {"type": "STRING"},
                        "display_label": {"type": "STRING"},
                        "badge_context": {"type": "STRING"},
                        "is_person": {"type": "BOOLEAN"},
                        "angle_type": {"type": "STRING"},
                    },
                    "required": [
                        "trigger_time_s",
                        "claim_summary",
                        "search_query",
                        "verification_question",
                        "display_label",
                        "badge_context",
                        "is_person",
                    ],
                },
            },
            "investigative_angles": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "angle_type": {"type": "STRING"},
                        "target_person": {"type": "STRING"},
                        "claim_in_clip": {"type": "STRING"},
                        "question": {"type": "STRING"},
                        "search_query": {"type": "STRING"},
                        "lore_caption": {"type": "STRING"},
                        "trigger_time_s": {"type": "NUMBER"},
                    },
                    "required": ["angle_type", "target_person", "claim_in_clip", "question", "search_query"],
                },
            },
            "person_requests": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "trigger_time_s": {"type": "NUMBER"},
                        "duration_s": {"type": "NUMBER"},
                        "person_name": {"type": "STRING"},
                        "search_query": {"type": "STRING"},
                        "context_note": {"type": "STRING"},
                    },
                    "required": ["trigger_time_s", "person_name", "search_query"],
                },
            },
            "shock_moments": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "trigger_time_s": {"type": "NUMBER"},
                        "reason": {"type": "STRING"},
                    },
                    "required": ["trigger_time_s", "reason"],
                },
            },
            "editorial_callouts": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "trigger_time_s": {"type": "NUMBER"},
                        "badge_tag": {"type": "STRING"},
                        "headline": {"type": "STRING"},
                        "body": {"type": "STRING"},
                    },
                    "required": ["trigger_time_s", "badge_tag", "headline", "body"],
                },
            },
        },
        "required": ["receipt_requests", "person_requests", "shock_moments"],
    }


_TRIVIAL_RECEIPT_BLOCKLIST = frozenset({
    "cocomelon", "popeye", "popayi", "mickey mouse", "spongebob",
    "cartoon", "barbie", "peppa pig", "bluey", "looney tunes",
})


_CIRCULAR_QUESTION_RE = re.compile(
    r"\b(?:"
    r"what\s+(?:happened|did\s+[a-z0-9']+\s+(?:say|do|mean))\s+(?:next|here|in\s+this\s+clip|right\s+here)|"
    r"did\s+you\s+(?:catch|hear|see)\s+what|"
    r"watch\s+(?:what|how)\s+happens\s+next|"
    r"what\s+will\s+happen\s+next|"
    r"let'?s\s+see\s+what\s+happens|"
    r"stay\s+tuned|"
    r"can\s+you\s+believe\s+what|"
    r"notice\s+how\s+the\s+key\s+claims"
    r")\b",
    re.IGNORECASE,
)
_EXTERNAL_EVIDENCE_CUE_RE = re.compile(
    r"\b(?:contradict|receipt|proof|tweet|flyer|video|photo|statement|deni|admit|before|actually|"
    r"court|arrest|bail|invoice|record|contract|year|month|19\d{2}|20\d{2}|january|february|"
    r"march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
_OFFTOPIC_SNIPPET_RE = re.compile(
    r"\b(?:chillers\s+lager|namibia\s+(?:launch|beer|tour)|alcohol\s+brand\s+launch)\b",
    re.IGNORECASE,
)


def _load_sl_mem_safe(state_dir: Path | None = None) -> dict[str, Any]:
    try:
        from klippingsa_neural_director import load_self_learning_memory

        eff_sd = state_dir or (Path(os.environ["KLIPPINGSA_STATE_DIR"]) if os.environ.get("KLIPPINGSA_STATE_DIR") else None)
        return load_self_learning_memory(eff_sd)
    except Exception:
        return {}


def _find_learned_mismatch_hit(
    cand_text: str,
    entity_text: str,
    *,
    ctx_text: str = "",
    state_dir: Path | None = None,
) -> str | None:
    mem = _load_sl_mem_safe(state_dir)
    em_map = mem.get("entity_mismatches") if isinstance(mem, dict) else None
    if not isinstance(em_map, dict) or not em_map:
        return None
    ent_low = re.sub(r"\s+", " ", str(entity_text or "")).strip().casefold()
    ent_toks = set(re.findall(r"[a-z0-9]{3,}", ent_low))
    cand_low = str(cand_text or "").casefold()
    ctx_low = str(ctx_text or "").casefold()
    for key, bad_list in em_map.items():
        k_low = re.sub(r"\s+", " ", str(key or "")).strip().casefold()
        if not k_low:
            continue
        k_toks = set(re.findall(r"[a-z0-9]{3,}", k_low))
        if not (k_low == "*" or k_low in ent_low or (k_toks and (k_toks & ent_toks))):
            continue
        for bad in (bad_list if isinstance(bad_list, list) else [bad_list]):
            b_low = re.sub(r"\s+", " ", str(bad or "")).strip().casefold()
            if b_low and b_low in cand_low and b_low not in ctx_low:
                return b_low
    return None


def _is_circular_callout_question(
    text: str,
    *,
    topic_anchor: str = "",
    claim: str = "",
    state_dir: Path | None = None,
) -> bool:
    """Reject circular questions merely asking what the clip just showed or echoing the topic anchor."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return False
    if _CIRCULAR_QUESTION_RE.search(raw):
        return True
    raw_low = raw.casefold()
    for bp in (_load_sl_mem_safe(state_dir).get("banned_callout_patterns") or []):
        bs = re.sub(r"\s+", " ", str(bp or "")).strip().casefold()
        if bs and bs in raw_low:
            return True
    if "?" not in raw or _EXTERNAL_EVIDENCE_CUE_RE.search(raw):
        return False
    anchor_blob = re.sub(r"\s+", " ", f"{topic_anchor} {claim}".strip()).casefold()
    if not anchor_blob:
        return False
    _Q_STOP = frozenset({
        "what", "why", "how", "did", "does", "was", "were", "will", "when", "where",
        "this", "that", "here", "really", "actually", "about", "after", "with", "from",
        "their", "they", "them", "clip", "story", "just", "said", "show", "told", "happen",
    })
    q_toks = {t for t in re.findall(r"[a-z0-9]{4,}", raw.casefold()) if t not in _Q_STOP}
    a_toks = {t for t in re.findall(r"[a-z0-9]{4,}", anchor_blob) if t not in _Q_STOP}
    if len(q_toks) >= 2 and a_toks and (len(q_toks & a_toks) / float(len(q_toks))) >= 0.70:
        return True
    return False


def _trim_words_clean(text: str, max_len: int = 34) -> str:
    """Truncate text cleanly on word boundaries without chopping mid-word."""
    s = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(":-•,; ")
    if not s or max_len <= 0:
        return ""
    if len(s) <= max_len:
        return s
    kept: list[str] = []
    for w in s.split(" "):
        cand = " ".join([*kept, w]) if kept else w
        if len(cand) <= max_len:
            kept.append(w)
        else:
            break
    out = " ".join(kept) if kept else s[:max_len]
    return out.rstrip(":-•,; ")


def _extract_relevant_title_segment(
    raw_title: str,
    *,
    topic_anchor: str,
    transcript_text: str,
) -> str:
    """Split multi-topic titles (|, •, //, —, -) and return the first segment relevant to topic_anchor/transcript."""
    raw = re.sub(r"\s+", " ", str(raw_title or "")).strip()
    if not raw:
        return ""
    segments = [
        seg.strip(" |•/-—")
        for seg in re.split(r"\s*(?:\||•|//|\s+—\s+|\s+-\s+)\s*", raw)
        if seg and seg.strip(" |•/-—")
    ]
    if not segments:
        segments = [raw]
    for seg in segments:
        if _is_callout_topic_relevant(seg, topic_anchor=topic_anchor, transcript_text=transcript_text):
            return seg
    return ""


def _is_callout_topic_relevant(
    text: str,
    *,
    entity: str = "",
    topic_anchor: str = "",
    transcript_text: str = "",
) -> bool:
    """Ensure snippets and callouts share entity + topic context with topic_anchor/transcript."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return False
    raw_low = raw.casefold()
    ctx_blob = f"{topic_anchor} {transcript_text}".strip()
    ctx_low = ctx_blob.casefold()
    if _OFFTOPIC_SNIPPET_RE.search(raw_low) and not _OFFTOPIC_SNIPPET_RE.search(ctx_low):
        return False
    if re.search(r"\b(?:shabba\s+ranks|dancehall|reggae)\b", raw_low) and "shabba ranks" not in ctx_low:
        return False
    if not (entity or ctx_blob):
        return True
    _STOP_REL = frozenset({
        "this", "that", "with", "from", "what", "when", "where", "which", "about",
        "podcast", "chill", "macg", "south", "africa", "mzansi", "episode", "show",
        "video", "clip", "story", "drama", "live", "single", "update", "news",
        "breaks", "opens", "silence", "reacts", "speaks", "over", "after",
    })
    allowed_ctx_low = f"{entity} {ctx_blob}".casefold()
    for known in _KNOWN_SA_ENTITIES:
        k_low = known.casefold()
        if len(k_low) >= 4 and re.search(rf"\b{re.escape(k_low)}\b", raw_low) and k_low not in allowed_ctx_low:
            return False
    ent_toks = [t for t in re.findall(r"[a-z0-9]{3,}", str(entity or "").casefold()) if t not in _STOP_REL]
    ctx_toks = {t for t in re.findall(r"[a-z0-9]{4,}", ctx_low) if t not in _STOP_REL and t not in ent_toks}
    ent_hit = (not ent_toks) or any(re.search(rf"\b{re.escape(t)}\b", raw_low) for t in ent_toks)
    topic_hits = sum(
        1 for ct in ctx_toks if re.search(rf"\b{re.escape(ct[:5] if len(ct) >= 6 else ct)}", raw_low)
    )
    if ent_hit:
        return (not ctx_toks) or topic_hits >= 1
    return bool(ctx_toks) and topic_hits >= min(2, len(ctx_toks))


_SHOW_HOSTS_BY_CHANNEL: dict[str, tuple[str, ...]] = {
    "read the room": ("Phil Mphela", "Somizi", "Somizi Mhlongo"),
    "podcast and chill": ("MacG", "Sol Phenduka", "Ghost Lady", "Shabba"),
    "macg": ("MacG", "Sol Phenduka", "Shabba"),
    "spreading humours": ("Yanda Woods", "Seemah", "Mohau"),
    "open chats": ("Mtho", "Sino"),
    "penuel": ("Penuel Mlotshwa",),
}

_CLICKBAIT_OFFTOPIC_BANNER_RE = re.compile(
    r"\b(?:the\s+da\s+outsmarted|da\s+outsmarted|botswana|general\s+election|parliament\s+vote|"
    r"anc\s+coalition|mk\s+party|springboks|bafana\s+bafana|kaizer\s+chiefs|orlando\s+pirates|"
    r"premier\s+league\s+table)\b",
    re.IGNORECASE,
)

_HOST_OUTSIDER_FRAMING_RE = re.compile(
    r"\b(?:outsider|outside\s+(?:critic|source|guest|commentator)|rival\s+host|external\s+(?:guest|host))\b",
    re.IGNORECASE,
)


def _resolve_show_hosts(source_meta: dict[str, Any] | str | None, *, publishers: list[str] | None = None) -> list[str]:
    blobs: list[str] = []
    explicit_hosts: list[str] = []
    if isinstance(source_meta, dict):
        for k in ("channel_title", "publisher", "source_channel", "title"):
            if source_meta.get(k):
                blobs.append(str(source_meta[k]))
        for h in (source_meta.get("hosts") or []):
            if str(h or "").strip():
                explicit_hosts.append(str(h).strip())
    elif isinstance(source_meta, str) and source_meta.strip():
        blobs.append(source_meta)
    for p in (publishers or []):
        if str(p or "").strip():
            blobs.append(str(p))
    joined = " ".join(blobs).casefold()
    hosts: list[str] = list(explicit_hosts)
    seen = {h.casefold() for h in hosts}
    for chan_key, host_names in _SHOW_HOSTS_BY_CHANNEL.items():
        if chan_key in joined:
            for hn in host_names:
                if hn.casefold() not in seen:
                    seen.add(hn.casefold())
                    hosts.append(hn)
    return hosts


def _violates_host_identity_lock(text: str, *, show_hosts: list[str]) -> bool:
    if not text or not show_hosts or not _HOST_OUTSIDER_FRAMING_RE.search(text):
        return False
    low = text.casefold()
    for h in show_hosts:
        toks = [t for t in re.findall(r"[a-z0-9]{3,}", h.casefold()) if t not in {"the", "and", "with"}]
        if toks and any(re.search(rf"\b{re.escape(t)}\b", low) for t in toks):
            return True
    return False


def _clamp_editorial_plan(
    raw: dict[str, Any],
    duration: float,
    *,
    max_receipts: int = MAX_RECEIPTS_PER_EPISODE,
    max_cutouts: int = MAX_CUTOUTS_PER_EPISODE,
    max_bass_drops: int = MAX_BASS_DROPS_PER_EPISODE,
    min_bass_drop_gap_s: float = MIN_BASS_DROP_GAP_S,
    topic_anchor: str = "",
    state_dir: Path | None = None,
    show_hosts: list[str] | None = None,
) -> dict[str, Any]:
    """Normalize, deduplicate, space, and cap planned receipts, cutouts, and bass drops."""
    safe_dur = max(12.0, float(duration or 0.0))
    min_t = 4.0
    max_t = max(min_t + 1.0, safe_dur - 5.5)

    receipts: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for item in raw.get("receipt_requests") or []:
        try:
            t = float(item.get("trigger_time_s", -1.0))
        except Exception:
            continue
        if t < min_t or t > max_t:
            continue
        query = _clean_text(item.get("search_query", ""), 96)
        claim = _clean_text(item.get("claim_summary", ""), 140)
        if not query or not claim:
            continue
        clean_label = _clean_receipt_display_label(expand_sa_celeb_aliases(str(item.get("display_label") or "RECEIPT")))
        lbl_key = re.sub(r"[^a-z0-9]+", " ", clean_label.casefold()).strip()
        if lbl_key and lbl_key in seen_labels:
            continue
        while t <= max_t and any(abs(t - float(prev["trigger_time_s"])) < 18.0 for prev in receipts):
            t += 18.0
        if t > max_t:
            continue
        query = expand_sa_celeb_aliases(query)
        alt_q = _clean_text(expand_sa_celeb_aliases(item.get("alt_search_query", "")), 96)
        combined_norm = " ".join([clean_label.lower(), alt_q.lower(), query.lower()])
        if any(bad in combined_norm for bad in _TRIVIAL_RECEIPT_BLOCKLIST):
            continue
        if lbl_key:
            seen_labels.add(lbl_key)
        dur = max(3.5, min(6.2, float(item.get("duration_s", 4.6) or 4.6)))
        receipts.append(
            {
                "trigger_time_s": round(t, 2),
                "duration_s": round(min(dur, max(2.8, safe_dur - t - 1.5)), 2),
                "claim_summary": claim,
                "search_query": query,
                "alt_search_query": alt_q,
                "verification_question": _clean_text(
                    item.get("verification_question") or claim, 160
                ),
                "display_label": clean_label,
                "badge_context": _clean_text(item.get("badge_context") or "", 54),
                "is_person": bool(item.get("is_person", False)),
                **({"angle_type": str(item.get("angle_type")).strip().lower()} if item.get("angle_type") else {}),
            }
        )
        if len(receipts) >= max_receipts:
            break

    cutouts: list[dict[str, Any]] = []
    seen_people: set[str] = set()
    for item in raw.get("person_requests") or []:
        try:
            t = float(item.get("trigger_time_s", -1.0))
        except Exception:
            continue
        if t < min_t or t > max_t:
            continue
        person = _clean_text(expand_sa_celeb_aliases(item.get("person_name", "")), 48)
        norm_person = re.sub(r"[^a-z0-9]+", " ", person.lower()).strip()
        if not norm_person or norm_person in seen_people:
            continue
        if any(abs(t - float(prev["trigger_time_s"])) < 14.0 for prev in cutouts):
            continue
        query = _clean_text(expand_sa_celeb_aliases(item.get("search_query") or f"{person} South Africa interview"), 96)
        dur = max(2.6, min(4.0, float(item.get("duration_s", 3.2) or 3.2)))
        seen_people.add(norm_person)
        cutouts.append(
            {
                "trigger_time_s": round(t, 2),
                "duration_s": round(min(dur, max(2.2, safe_dur - t - 1.5)), 2),
                "person_name": person,
                "search_query": query,
                "context_note": _clean_text(item.get("context_note", ""), 100),
            }
        )
        if len(cutouts) >= max_cutouts:
            break

    shocks: list[dict[str, Any]] = []
    for item in raw.get("shock_moments") or []:
        try:
            t = float(item.get("trigger_time_s", -1.0))
        except Exception:
            continue
        if t < min_t or t > max_t:
            continue
        if any(abs(t - float(prev["trigger_time_s"])) < min_bass_drop_gap_s for prev in shocks):
            continue
        reason = _clean_text(item.get("reason", ""), 120)
        if not reason:
            continue
        shocks.append(
            {
                "trigger_time_s": round(t, 2),
                "kind": "bass_drop",
                "reason": reason,
            }
        )
        if len(shocks) >= max_bass_drops:
            break

    editorial_callouts: list[dict[str, Any]] = []
    seen_ed_heads: set[str] = set()
    for item in raw.get("editorial_callouts") or []:
        try:
            t = float(item.get("trigger_time_s", -1.0))
        except Exception:
            continue
        if t < 6.0 or t > max(7.0, safe_dur - 6.0):
            continue
        badge_tag = _clean_text(item.get("badge_tag") or "STORY THESIS", 22).upper()
        headline_c = _clean_text(item.get("headline") or "", 32).upper()
        body_c = _clean_text(item.get("body") or "", 165)
        if len(headline_c) < 3 or len(body_c) < 12:
            continue
        if _is_circular_callout_question(body_c, topic_anchor=topic_anchor, claim=headline_c, state_dir=state_dir):
            continue
        if _violates_host_identity_lock(f"{headline_c} {body_c}", show_hosts=list(show_hosts or [])):
            continue
        h_key = re.sub(r"[^a-z0-9]+", " ", headline_c.lower()).strip()
        if h_key in seen_ed_heads:
            continue
        if any(abs(t - float(prev["trigger_time_s"])) < 26.0 for prev in editorial_callouts):
            continue
        seen_ed_heads.add(h_key)
        editorial_callouts.append(
            {
                "trigger_time_s": round(t, 2),
                "duration_s": 5.2,
                "badge_tag": badge_tag,
                "headline": headline_c,
                "body": body_c,
            }
        )
        if len(editorial_callouts) >= 4:
            break

    inv_angles: list[dict[str, Any]] = []
    seen_inv_q: set[str] = set()
    for item in raw.get("investigative_angles") or []:
        if not isinstance(item, dict):
            continue
        ang_t = str(item.get("angle_type") or "").strip().lower()
        if ang_t not in {"contradiction", "backstory", "lore_callback"}:
            ang_t = "backstory"
        tgt_p = _clean_text(item.get("target_person") or "", 42)
        claim_c = _clean_text(item.get("claim_in_clip") or "", 140)
        q_c = _clean_text(item.get("question") or "", 140)
        sq_c = _clean_text(item.get("search_query") or "", 80)
        lore_c = _clean_text(item.get("lore_caption") or "", 64)
        if not (tgt_p and sq_c and (claim_c or q_c)):
            continue
        if _violates_host_identity_lock(f"{tgt_p} {claim_c} {q_c}", show_hosts=list(show_hosts or [])):
            continue
        if q_c and _is_circular_callout_question(q_c, topic_anchor=topic_anchor, claim=claim_c, state_dir=state_dir):
            q_c = ""
            if not claim_c:
                continue
        qk = re.sub(r"[^a-z0-9]+", " ", sq_c.casefold()).strip()
        if not qk or qk in seen_inv_q:
            continue
        seen_inv_q.add(qk)
        try:
            trig_a = float(item.get("trigger_time_s", 18.0) or 18.0)
        except Exception:
            trig_a = 18.0
        inv_angles.append({
            "angle_type": ang_t,
            "target_person": tgt_p,
            "claim_in_clip": claim_c,
            "question": q_c,
            "search_query": sq_c,
            "lore_caption": lore_c,
            "trigger_time_s": round(max(4.0, min(max(5.0, safe_dur - 5.0), trig_a)), 2),
        })
        if len(inv_angles) >= 5:
            break

    return {
        "receipt_requests": receipts,
        "person_requests": cutouts,
        "shock_moments": shocks,
        "editorial_callouts": editorial_callouts,
        "investigative_angles": inv_angles,
    }


_GENERIC_PERSON_TOKENS = frozenset({
    "the", "and", "man", "woman", "guy", "girl", "lady", "boy", "friend",
    "host", "guest", "person", "people", "podcast", "show", "channel",
    "video", "clip", "mrs", "sir", "bro", "sis", "king", "queen", "baby",
    "south", "africa", "african", "mzansi", "creator", "streamer", "celeb",
})


def _person_distinctive_tokens(person_name: str) -> list[str]:
    raw_tokens = [re.sub(r"[^a-z0-9]+", "", tok.lower()) for tok in str(person_name or "").split()]
    kept = [t for t in raw_tokens if len(t) >= 3 and t not in _GENERIC_PERSON_TOKENS]
    joined = "".join(t for t in raw_tokens if t and t not in _GENERIC_PERSON_TOKENS)
    if len(joined) >= 4 and joined not in kept:
        kept.append(joined)
    return kept


def _person_mentioned_near_trigger(
    person_name: str,
    timeline: list[tuple[float, str]],
    trigger_time_s: float,
    *,
    window_s: float = 12.0,
) -> bool:
    """Return True iff a distinctive token of person_name was spoken near trigger_time_s."""
    tokens = _person_distinctive_tokens(person_name)
    if not tokens or not timeline:
        return False
    nearby = [
        re.sub(r"[^a-z0-9]+", "", w.lower())
        for t, w in timeline
        if abs(float(t) - float(trigger_time_s)) <= window_s
    ]
    nearby = [w for w in nearby if w]
    if not nearby:
        return False
    pairs = [nearby[i] + nearby[i + 1] for i in range(len(nearby) - 1)]
    haystack = nearby + pairs
    for target in tokens:
        for spoken in haystack:
            if target == spoken or (len(target) >= 4 and target in spoken):
                return True
            if len(target) >= 4 and len(spoken) >= 4:
                if SequenceMatcher(None, target, spoken).ratio() >= 0.80:
                    return True
    return False


_KNOWN_SA_ENTITIES: tuple[str, ...] = (
    "Nota Baloyi", "MacG", "Sol Phenduka", "Cyan Boujee", "Ghost Hlubi",
    "Shebeshxt", "Lasizwe", "Cassper Nyovest", "DJ Maphorisa", "Minnie Dlamini",
    "Bonang Matheba", "L-Tido", "Sonwabile", "Slik Talk", "Mpho Popps",
    "Berita", "DJ Zinhle", "Prince Kaybee", "Kabza De Small", "Inno Morolong",
    "Naledi Mallela", "Zillewizzy", "DJ Myztro", "Patrice Motsepe", "Musa Khawula",
    "Somizi", "Don Design", "AKA", "Sfiso Ndlovu", "K.O", "Thakgi",
    "Pearl Thusi", "Banele Ndaba", "Steve Biko", "Steve Bantu Biko", "Brandy",
    "DJ Shimza", "Shimza", "Sjava", "Makhadzi", "Boity Thulo", "Boity",
    "Khanyi Mbau", "Kelly Khumalo", "Nadia Nakai", "Priddy Ugly", "Bontle Modiselle",
    "Mihlali Ndamase", "Tyla", "Nasty C", "A-Reece", "Emtee", "Big Zulu", "Kwesta",
    "Focalistic", "DBN Gogo", "Uncle Waffles", "Kelvin Momo", "Oscar Mbo",
    "Young Stunna", "Zee Nxumalo", "Robot Boii", "Sizwe Dhlomo", "Anele Mdoda",
    "Pabi Cooper", "Dineo Ranaka", "Thando Thabethe", "Gogo Maweni", "Faith Nketsi",
    "Ntsiki Mazwai", "Phil Mphela", "Seemah", "Yanda Woods", "Mohau",
    "Lamiez Holworthy", "Khuli Chana", "Black Coffee", "Enhle Mbali",
    "Lerato Kganyago", "Moozlie", "Kamo Mphela",
)

_SA_CELEB_ALIASES: dict[str, str] = {
    "phori": "DJ Maphorisa",
    "porry": "DJ Maphorisa",
    "kabza": "Kabza De Small",
    "sol": "Sol Phenduka",
    "thukzin": "Dlala Thukzin",
    "shebe": "Shebeshxt",
    "cassper": "Cassper Nyovest",
    "cyan": "Cyan Boujee",
    "bonang": "Bonang Matheba",
    "zinhle": "DJ Zinhle",
    "tido": "L-Tido",
    "musa": "Musa Khawula",
}


def expand_sa_celeb_aliases(text: str) -> str:
    """Expand short SA artist/podcast nicknames (e.g. Phori -> DJ Maphorisa) for image/web discovery."""
    out = str(text or "").strip()
    if not out:
        return ""
    low = out.casefold()
    for alias, full in _SA_CELEB_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", low) and full.casefold() not in low:
            out = re.sub(rf"\b{re.escape(alias)}\b", full, out, count=1, flags=re.I)
            low = out.casefold()
    return out


_NON_ENTITY_PROPER_WORDS = frozenset({
    "the", "this", "that", "how", "why", "when", "what", "with", "from",
    "leads", "explosive", "prison", "behind", "scenes", "podcast", "chill",
    "episode", "south", "africa", "african", "really", "camera", "accusation",
    "clash", "on", "air", "vs", "over", "after", "before", "about", "drama",
    "interview", "explained", "network", "chillers", "mzansi", "live", "rant",
    "defend", "defending", "inside", "darkest", "feuds", "heated", "phone",
    "call", "changed", "everything", "speaks", "will", "catch", "hands",
    "set", "truths", "lie", "limits", "claims", "studio", "feud", "explode",
    "baby", "mama", "room", "read", "dark", "ndas", "isthembu", "prison", "network",
    "exposes", "exposed", "breakup", "breaks", "shares", "explains", "reacts",
    "denies", "addresses", "slams", "calls", "clears", "admits", "reveals",
    "confirms", "drops", "truth", "split", "airing", "blasts",
    "single", "silence", "fridge", "meme", "broken", "heartbreak", "opens",
    "part", "viral", "exclusive", "rumor", "rumours", "story",
})


_GENERIC_ROLE_RE = re.compile(
    r"^\s*(?:plastic\s+surgeon|surgeon|doctor|dr|lawyer|advocate|judge|manager|promoter|"
    r"host|guest|presenter|dj|artist|influencer|youtuber|podcaster|streamer)\s*$",
    re.IGNORECASE,
)

_SHOW_OR_CHANNEL_RE = re.compile(
    r"\b(?:open\s+chats?|penuel\s+show|spreading\s+humours?|read\s+the\s+room|"
    r"podcast\s+and\s+chill|rewind\s+streams?(?:\s+rsa)?|upclose\s+za|new\s+gen|"
    r"umgosi(?:\s+entertainment)?|chillers\s+network)\b",
    re.IGNORECASE,
)

_NON_PERSON_ROLE_OR_SHOW_RE = re.compile(
    r"(?:"
    + _GENERIC_ROLE_RE.pattern
    + r"|"
    + _SHOW_OR_CHANNEL_RE.pattern
    + r")",
    re.IGNORECASE,
)


def _build_grounded_receipt_fallback(
    timeline: list[tuple[float, str]],
    duration: float,
    meta: dict[str, Any],
    existing_receipts: list[dict[str, Any]],
    *,
    target_count: int = 3,
) -> list[dict[str, Any]]:
    """Build deterministic transcript-grounded receipt requests when LLM planning leaves < 2 items."""
    safe_dur = max(12.0, float(duration or 0.0))
    if not timeline or safe_dur < 30.0:
        return []
    meta_blob = f"{meta.get('title', '')} {meta.get('topic_anchor', '')} {meta.get('channel_title', '')}".strip()

    candidates: list[str] = []
    seen_norm: set[str] = set()

    def _add_cand(name: str) -> None:
        clean = _clean_text(name, 42)
        if _GENERIC_ROLE_RE.match(clean):
            return
        toks = _person_distinctive_tokens(clean)
        if not toks:
            return
        norm = " ".join(sorted(set(toks)))
        if norm in seen_norm:
            return
        seen_norm.add(norm)
        candidates.append(clean)

    transcript_blob = " ".join(str(w) for _, w in timeline)
    for blob in (meta_blob, transcript_blob):
        for known in _KNOWN_SA_ENTITIES:
            if re.search(rf"\b{re.escape(known)}\b", blob, re.I):
                _add_cand(known)
            else:
                k_first = known.split()[0]
                if len(k_first) >= 4 and re.search(rf"\b{re.escape(k_first)}\b", blob, re.I):
                    _add_cand(known)

    if len(candidates) < 2:
        for m in re.finditer(r"\b([A-Z][a-zA-Z]{2,}\s+[A-Z][a-zA-Z]{2,})\b", meta_blob):
            phrase = m.group(1).strip()
            parts = phrase.split()
            if len(parts) == 2 and all(p.casefold() not in _NON_ENTITY_PROPER_WORDS for p in parts):
                _add_cand(" ".join(parts))

    topic_words = [
        re.sub(r"[^a-zA-Z0-9]+", "", w)
        for w in f"{meta.get('topic_anchor', '')} {meta.get('title', '')}".split()
    ]
    topic_kw = [
        w for w in topic_words
        if len(w) >= 4 and w.casefold() not in _NON_ENTITY_PROPER_WORDS
    ][:4]

    already_tokens: set[str] = set()
    used_triggers: list[float] = []
    for ex in existing_receipts:
        already_tokens |= set(_person_distinctive_tokens(str(ex.get("display_label") or "")))
        used_triggers.append(float(ex.get("trigger_time_s") or 0.0))

    max_trig = max(14.0, safe_dur - 15.0)
    added: list[dict[str, Any]] = []

    def _find_times_for_entity(ent: str, min_gap: float = 30.0) -> list[float]:
        toks = _person_distinctive_tokens(ent)
        hits: list[float] = []
        for wt, ww in timeline:
            ft = float(wt)
            if ft < 12.0 or ft > max_trig:
                continue
            wclean = re.sub(r"[^a-z0-9]+", "", str(ww).lower())
            if not wclean:
                continue
            if any(tok == wclean or (len(tok) >= 4 and tok in wclean) for tok in toks):
                if not any(abs(ft - ut) < min_gap for ut in used_triggers + hits):
                    hits.append(round(ft + 0.25, 2))
        return hits

    # Pass 1: one distinct entity per candidate not yet represented
    for cand in candidates:
        if len(existing_receipts) + len(added) >= target_count:
            break
        cand_toks = set(_person_distinctive_tokens(cand))
        if cand_toks & already_tokens:
            continue
        hits = _find_times_for_entity(cand, min_gap=16.0)
        if not hits:
            continue
        trig = min(max_trig, hits[0])
        lbl = _clean_receipt_display_label(cand)
        is_show = bool(_SHOW_OR_CHANNEL_RE.search(cand))
        extra_kw = [kw for kw in topic_kw if kw.casefold() not in cand.casefold()][:2]
        sq = _clean_text(f"{cand} {' '.join(extra_kw)}" if extra_kw else f"{cand} South Africa", 96)
        badge_ctx = (
            _clean_text(f"Inside the {cand} moment", 54)
            if is_show
            else _clean_text(f"When {cand} sparked major drama", 54)
        )
        added.append({
            "trigger_time_s": trig,
            "duration_s": round(min(4.8, max(3.5, safe_dur - trig - 2.0)), 2),
            "claim_summary": _clean_text(f"{cand} discussion: {meta.get('topic_anchor') or meta.get('title') or cand}", 140),
            "search_query": sq,
            "alt_search_query": _clean_text(f"{cand} South Africa", 96),
            "verification_question": _clean_text(f"Does this clip, post, or photo show {cand} or the discussed South African story?", 160),
            "display_label": lbl,
            "badge_context": badge_ctx,
            "is_person": not is_show,
        })
        used_triggers.append(trig)
        already_tokens |= cand_toks

    # Pass 2: if still < 2, add a second spaced topical angle on the primary subject (>=45s apart)
    if len(existing_receipts) + len(added) < min(2, target_count) and candidates:
        primary = candidates[0]
        lbl = _clean_receipt_display_label(primary)
        is_show_p = bool(_SHOW_OR_CHANNEL_RE.search(primary))
        for trig in _find_times_for_entity(primary, min_gap=45.0):
            if len(existing_receipts) + len(added) >= min(2, target_count):
                break
            sq2 = _clean_text(f"{primary} South Africa X Twitter", 96)
            added.append({
                "trigger_time_s": trig,
                "duration_s": round(min(4.8, max(3.5, safe_dur - trig - 2.0)), 2),
                "claim_summary": _clean_text(f"{primary} viral X reactions and follow-up clips", 140),
                "search_query": sq2,
                "alt_search_query": _clean_text(f"{primary} podcast clash", 96),
                "verification_question": _clean_text(f"Does this post or clip show {primary} or reactions to the clash?", 160),
                "display_label": lbl,
                "badge_context": _clean_text(f"Inside the {primary} moment", 54) if is_show_p else _clean_text(f"When {primary} set off X reactions", 54),
                "is_person": not is_show_p,
            })
            used_triggers.append(trig)

    if not added and len(existing_receipts) < min(2, target_count) and candidates:
        # Final fallback anchored neatly at 18s / 75s when transcript ASR misspelled entity name
        for idx_fb, cand in enumerate(candidates[:2]):
            trig = round(min(max_trig, 18.0 + idx_fb * 56.0), 2)
            if any(abs(trig - ut) < 30.0 for ut in used_triggers):
                continue
            lbl = _clean_receipt_display_label(cand)
            is_show_f = bool(_SHOW_OR_CHANNEL_RE.search(cand))
            added.append({
                "trigger_time_s": trig,
                "duration_s": round(min(4.8, max(3.5, safe_dur - trig - 2.0)), 2),
                "claim_summary": _clean_text(f"{cand}: {meta.get('topic_anchor') or meta.get('title') or cand}", 140),
                "search_query": _clean_text(f"{cand} {' '.join(topic_kw[:2])}", 96),
                "alt_search_query": _clean_text(f"{cand} South Africa", 96),
                "verification_question": _clean_text(f"Does this clip or post show {cand}?", 160),
                "display_label": lbl,
                "badge_context": _clean_text(f"Inside the {cand} moment", 54) if is_show_f else _clean_text(f"When {cand} made headlines", 54),
                "is_person": not is_show_f,
            })
            used_triggers.append(trig)

    return added[: max(0, target_count - len(existing_receipts))]


def plan_long_editorial_enhancements(
    cut_words: list[dict[str, Any]],
    source_start: float,
    duration: float,
    source_meta: dict[str, Any] | None = None,
    *,
    api_key: str = "",
    v3_mode: bool = False,
    strict_mention_gate: bool | None = None,
    max_receipts_override: int | None = None,
    max_cutouts_override: int | None = None,
    learned_rules: list[str] | None = None,
    state_dir: Path | None = None,
    gemini_fn: Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Identify evidence receipts, named public figures, and rare shock reveals relative to long-body start."""
    timeline = _word_timeline(cut_words, source_start)
    if not timeline or float(duration or 0.0) < 20.0:
        return {"receipt_requests": [], "person_requests": [], "shock_moments": []}

    lines: list[str] = []
    bucket: list[str] = []
    bucket_t = timeline[0][0]
    for t, word in timeline:
        if (t - bucket_t) >= 3.0 and bucket:
            lines.append(f"{bucket_t:6.1f}s: {' '.join(bucket)}")
            bucket = []
            bucket_t = t
        bucket.append(word)
    if bucket:
        lines.append(f"{bucket_t:6.1f}s: {' '.join(bucket)}")

    meta = source_meta or {}
    r_cap = max(1, min(5, int(max_receipts_override))) if max_receipts_override is not None else (4 if v3_mode else MAX_RECEIPTS_PER_EPISODE)
    p_cap = max(1, min(6, int(max_cutouts_override))) if max_cutouts_override is not None else (6 if v3_mode else MAX_CUTOUTS_PER_EPISODE)
    sl_mem = _load_sl_mem_safe(state_dir)
    merged_rules = [str(r) for r in (learned_rules or []) if str(r or "").strip()]
    for sr in (sl_mem.get("editorial_rules") or []):
        srs = str(sr or "").strip()
        if srs and srs not in merged_rules:
            merged_rules.append(srs)
    em_items = sl_mem.get("entity_mismatches") or {}
    if isinstance(em_items, dict) and em_items:
        em_str = "; ".join(f"{k} != {'/'.join(v[:3])}" for k, v in list(em_items.items())[:6] if v)
        if em_str:
            merged_rules.append(f"Avoid known entity mismatches ({em_str}).")
    show_hosts = _resolve_show_hosts(meta)
    host_lock_block = ""
    if show_hosts:
        host_lock_block = (
            "\nSHOW HOST IDENTITY LOCK (MANDATORY): "
            + ", ".join(show_hosts)
            + " are HOSTS of this exact source show — NEVER treat them as outsiders, rival guests, or external sources.\n"
        )
    rules_block = ""
    if merged_rules:
        rules_block = "\nSELF-IMPROVING LEARNED LESSONS FROM PAST CRITIQUES:\n- " + "\n- ".join(merged_rules[:8]) + "\n"
    prompt = (
        "You are an investigative South African pop-culture, streamer, celebrity, YouTuber, and podcast journalist & producer "
        "investigating claims, contradictions, breakup/drama backstories, and viral lore callbacks for a 16:9 breakdown.\n"
        f"Episode Title: {_clean_text(meta.get('title', ''), 120)}\n"
        f"Topic Focus: {_clean_text(meta.get('topic_anchor', ''), 80)}\n"
        f"Source Channel: {_clean_text(meta.get('channel_title', ''), 60)}\n"
        f"Body Duration: {float(duration):.1f}s\n\n"
        f"{host_lock_block}{rules_block}"
        "From the timestamped transcript below:\n"
        "0. investigative_angles (MANDATORY 3 to 5 specific investigative angles grounded in claims, mysteries, nicknames, boasts, or drama in the transcript):\n"
        "   Each angle MUST pick `angle_type` in {'contradiction', 'backstory', 'lore_callback'}:\n"
        "   - `contradiction`: challenge or verify what the speaker claims (e.g., if speaker claims 'I am totally fine', investigate breakup signs, partner responses, deleted posts).\n"
        "   - `backstory`: investigate WHY the event happened (e.g., 'why did X and Y break up', ex-partner side, SA entertainment press reports).\n"
        "   - `lore_callback`: trace a nickname, boast, or past viral moment mentioned (e.g., 'Rizz Master' -> search `'<Person> rizz master clip TikTok YouTube'`, set lore_caption='WHEN <PERSON> CALLED HIMSELF THE RIZZ MASTER').\n"
        f"1. receipt_requests (MANDATORY: return 3 to {r_cap} items whenever ANY real South African celebrity, podcaster, streamer, YouTuber, artist, public figure, viral beef, or controversy is discussed — INCLUDING people sitting on the show such as Nota Baloyi, MacG, Sol Phenduka, Sonwabile, or anyone they name! NEVER return an empty receipt_requests list): "
        "KlippingSA uses each request to pull REAL X/Twitter quote cards, TikTok/Instagram/Facebook/YouTube lore origin clips, or news receipts uncovering the backstory or contradiction! "
        "Align each receipt_request's `search_query` and optional `angle_type` with the investigative angles above (e.g. `'Sonwabile Bonita breakup why TikTok'`, `'Sonwabile rizz master clip TikTok YouTube'`) and set `alt_search_query` to `<Name> South Africa`. "
        "ALWAYS include the PRIMARY headline SA public figures named in Episode Title / Topic Focus (e.g., NOTA BALOYI, L-TIDO, MACG) among your first receipt_requests when they appear in the transcript! "
        "NEVER waste a receipt slot on an off-topic throwaway video game, movie, or episode-outline remark (such as 'let\\'s end with GTA 6' when the topic is relationships/blessers), "
        "and NEVER request receipts for children's cartoons, throwaway joke analogies, or generic common nouns (e.g., Cocomelon, Popeye, Mickey Mouse, SpongeBob, generic cash/controllers). "
        "When hosts mention a celebrity's partner or relative (e.g., 'Cyan's boyfriend'), request a clean receipt for the NAMED South African public figure themselves (e.g., display_label='CYAN BOUJEE', alt_search_query='Cyan Boujee South Africa') so verified external clips, tweets, and photography land reliably. "
        "Set trigger_time_s to ~0.2s AFTER the named entity is spoken (NEVER 2-3s early!). "
        "Set display_label ONLY to the clean entity/person/brand title (e.g., 'DJ MYZTRO', 'CYAN BOUJEE', 'NOTA BALOYI') — NEVER append search keywords like 'MONEY', 'NEWS', 'DRAMA', 'PHOTOS', and NEVER label a receipt as an unnamed third party ('BOYFRIEND', 'GIRLFRIEND') unless verified photos of that exact named person exist. "
        "Set badge_context to a punchy 4 to 7 word gossip-story moment caption starting with 'When ...' (max 52 chars, e.g., 'When Nota called out L-Tido live', 'When Cyan dragged her ex on IG', 'When MacG leaked behind-the-scenes tea') — NEVER write 'THE RECEIPT', NEVER write generic labels like 'LIVE CONTEXT' or 'The host mentions...'. "
        "Set is_person=true ONLY for real human public figures (false for brands, games, or institutions). "
        "Provide a focused search_query AND a shorter entity-focused alt_search_query plus a concrete visual verification_question matching the actual pictured subject. Do NOT invent claims.\n"
        f"2. person_requests (1 to {p_cap} items whenever ANY real SA public figure is spoken): Real, named South African public figures/streamers/celebrities/YouTubers/podcasters/co-hosts "
        "EXPLICITLY spoken by name in the transcript near trigger_time_s (rendered as transparent white-outlined floating pop-up stickers; set trigger_time_s ~0.15s after the exact name is spoken). "
        "Include named SA figures discussed in the story even if they are co-hosts or guests (e.g., Nota Baloyi, L-Tido, Cyan Boujee, Ghost Hlubi, Sonwabile, MacG). "
        "NEVER request generic/unnamed people ('the guy', 'a lady', 'her friend', 'plastic surgeon') and NEVER guess unmentioned figures.\n"
        "3. shock_moments (0 to 2 max, at least 90s apart): ONLY genuine jaw-dropping reveals or accusations where a brief "
        "dramatic bass/drum hit accentuates the moment. Never spam.\n"
        "4. editorial_callouts (2 to 4 analytical commentary cards spaced >=30s apart across the episode): "
        "ORIGINAL KlippingSA analysis giving viewers context they do NOT get from watching the raw clip alone — use badge_tag in "
        "{'STORY THESIS', 'THE CONTRADICTION', 'TIMELINE CHECK', 'THE VERDICT'} with a punchy headline (<=32 chars) and concise 1-sentence analytical insight (<=160 chars) grounded in the transcript.\n\n"
        "Transcript:\n" + "\n".join(lines[:160])
    )

    caller = gemini_fn or (
        lambda parts, schema: _gemini_json_call(parts, schema, api_key=api_key)
    )
    raw = caller([{"text": prompt}], _editorial_plan_schema())
    clamped = _clamp_editorial_plan(
        raw or {},
        duration,
        max_receipts=r_cap,
        max_cutouts=p_cap,
        topic_anchor=str(meta.get("topic_anchor") or meta.get("title") or ""),
        state_dir=state_dir,
        show_hosts=show_hosts,
    )
    safe_dur = max(12.0, float(duration or 0.0))
    # Build sentence buckets from timeline to enforce >= 2 distinct sentence mentions (or title/topic grounding)
    sent_texts: list[str] = []
    cur_sent: list[str] = []
    prev_wt = float(timeline[0][0]) if timeline else 0.0
    sent_start_wt = prev_wt
    for wt, ww in timeline:
        wstr = str(ww or "").strip()
        if cur_sent and ((float(wt) - prev_wt) > 1.1 or (float(wt) - sent_start_wt) > 14.0):
            sent_texts.append(" ".join(cur_sent))
            cur_sent = []
            sent_start_wt = float(wt)
        if wstr:
            cur_sent.append(wstr)
        prev_wt = float(wt)
        if wstr.rstrip("\"'”’").endswith((".", "!", "?")):
            sent_texts.append(" ".join(cur_sent))
            cur_sent = []
            sent_start_wt = float(wt)
    if cur_sent:
        sent_texts.append(" ".join(cur_sent))
    title_topic_clean = re.sub(r"[^a-z0-9]+", " ", f"{meta.get('title', '')} {meta.get('topic_anchor', '')}".lower())
    _GENERIC_BANNER_LABELS = frozenset({
        "amapiano pioneers", "pioneers", "legends", "artists", "celebrities",
        "story", "drama", "news", "the receipt", "live context", "featured figure",
    })
    use_strict_mentions = bool(v3_mode) if strict_mention_gate is None else bool(strict_mention_gate)
    kept_receipts: list[dict[str, Any]] = []
    for rr in clamped.get("receipt_requests") or []:
        trig = float(rr.get("trigger_time_s") or 0.0)
        raw_dlbl = re.sub(r"\s+", " ", str(rr.get("display_label") or "")).strip()
        if raw_dlbl.casefold() in _GENERIC_BANNER_LABELS:
            continue
        tokens = set(_person_distinctive_tokens(raw_dlbl))
        tokens |= set(_person_distinctive_tokens(str(rr.get("alt_search_query") or "")))
        if not tokens:
            if not use_strict_mentions:
                kept_receipts.append(rr)
            continue
        title_hit = any(
            (tok in title_topic_clean.split() if len(tok) < 4 else re.search(rf"\b{re.escape(tok)}", title_topic_clean))
            for tok in tokens
        )
        sent_hits = 0
        for st in sent_texts:
            st_words = [re.sub(r"[^a-z0-9]+", "", w.lower()) for w in st.split()]
            if any(
                any(tok == wc or (len(tok) >= 4 and tok in wc) for wc in st_words if wc)
                for tok in tokens
            ):
                sent_hits += 1
        is_investigative_req = str(rr.get("angle_type") or "").strip().lower() in {"contradiction", "backstory", "lore_callback"}
        if use_strict_mentions and len(sent_texts) >= 2 and not title_hit and sent_hits < 2 and not is_investigative_req:
            print(
                f"[receipt_gate] dropped_single_mention label={raw_dlbl!r} sent_hits={sent_hits} trig={trig:.1f}s",
                flush=True,
            )
            continue
        best_spoken: float | None = None
        for wt, ww in timeline:
            if abs(float(wt) - trig) > 10.0:
                continue
            wclean = re.sub(r"[^a-z0-9]+", "", str(ww).lower())
            if not wclean:
                continue
            if any(tok == wclean or (len(tok) >= 4 and tok in wclean) for tok in tokens):
                if best_spoken is None or abs(float(wt) - trig) < abs(best_spoken - trig):
                    best_spoken = float(wt)
        if best_spoken is None and (title_hit or is_investigative_req):
            kw_toks = {
                t for t in re.findall(r"[a-z0-9]{4,}", f"{rr.get('claim_summary', '')} {rr.get('badge_context', '')} {rr.get('verification_question', '')}".lower())
                if t not in {"when", "with", "that", "this", "what", "about", "after", "before", "clip", "does", "show", "said", "claim"}
            } | tokens
            for wt, ww in timeline:
                if abs(float(wt) - trig) > 18.0:
                    continue
                wclean = re.sub(r"[^a-z0-9]+", "", str(ww).lower())
                if wclean and any(tok == wclean or (len(tok) >= 4 and tok in wclean) for tok in kw_toks):
                    if best_spoken is None or abs(float(wt) - trig) < abs(best_spoken - trig):
                        best_spoken = float(wt)
            if best_spoken is None:
                best_spoken = max(4.0, min(max(4.0, safe_dur - 4.0), trig))
                rr["trigger_time_s"] = round(best_spoken, 2)
        if best_spoken is None:
            if v3_mode:
                print(
                    f"[receipt_gate] dropped_unmentioned label={rr.get('display_label')!r} trig={trig:.1f}s",
                    flush=True,
                )
                continue
            kept_receipts.append(rr)
            continue
        if trig < best_spoken + 0.15:
            aligned_t = min(max(4.0, safe_dur - 4.0), round(best_spoken + 0.15, 2))
            if not any(abs(aligned_t - float(other["trigger_time_s"])) < 16.0 for other in kept_receipts):
                rr["trigger_time_s"] = aligned_t
                rr["duration_s"] = round(min(float(rr["duration_s"]), max(2.8, safe_dur - aligned_t - 1.5)), 2)
        kept_receipts.append(rr)

    fb_target = min(4, r_cap) if safe_dur >= 90.0 else min(2, r_cap)
    if v3_mode and gemini_fn is None and len(kept_receipts) < fb_target:
        fb_rows = _build_grounded_receipt_fallback(
            timeline,
            safe_dur,
            meta,
            kept_receipts,
            target_count=fb_target,
        )
        if fb_rows:
            kept_receipts.extend(fb_rows)
            print(
                f"[editorial_plan] grounded_fallback added={len(fb_rows)} labels={[r['display_label'] for r in fb_rows]}",
                flush=True,
            )

    pre_gate_r = len(clamped.get("receipt_requests") or [])
    clamped["receipt_requests"] = kept_receipts
    print(
        f"[editorial_plan] raw_r={len((raw or {}).get('receipt_requests') or [])} "
        f"clamped_r={pre_gate_r} "
        f"kept_r={len(kept_receipts)} raw_p={len((raw or {}).get('person_requests') or [])}",
        flush=True,
    )

    use_strict_mentions = bool(v3_mode) if strict_mention_gate is None else bool(strict_mention_gate)
    if use_strict_mentions:
        kept_people: list[dict[str, Any]] = []
        used_p_times: list[float] = []
        for req in clamped.get("person_requests") or []:
            pname = str(req.get("person_name") or "").strip()
            if not pname or _NON_PERSON_ROLE_OR_SHOW_RE.search(pname):
                continue
            trig_p = float(req.get("trigger_time_s") or 0.0)
            if _person_mentioned_near_trigger(pname, timeline, trig_p):
                kept_people.append(req)
                used_p_times.append(trig_p)
                continue
            tokens = _person_distinctive_tokens(pname)
            if not tokens:
                continue
            best_t: float | None = None
            for wt, ww in timeline:
                ft = float(wt)
                if ft < 4.0 or ft > max(4.5, safe_dur - 4.0):
                    continue
                wclean = re.sub(r"[^a-z0-9]+", "", str(ww).lower())
                if not wclean:
                    continue
                if any(tok == wclean or (len(tok) >= 4 and tok in wclean) for tok in tokens):
                    if not any(abs((ft + 0.15) - ut) < 12.0 for ut in used_p_times):
                        best_t = round(min(max(4.0, safe_dur - 4.0), ft + 0.15), 2)
                        break
            if best_t is not None:
                kept_people.append({
                    **req,
                    "trigger_time_s": best_t,
                    "duration_s": round(min(float(req.get("duration_s", 3.2) or 3.2), max(2.2, safe_dur - best_t - 1.5)), 2),
                })
                used_p_times.append(best_t)
        clamped["person_requests"] = kept_people
    min_cutout_target = min(2, p_cap) if safe_dur >= 120.0 else 1
    if v3_mode and gemini_fn is None and len(clamped["person_requests"]) < min_cutout_target and safe_dur >= 30.0:
        receipt_trigs = [float(r.get("trigger_time_s") or 0.0) for r in kept_receipts]
        p_fallback_cands: list[str] = []
        seen_pf_toks: set[str] = {
            " ".join(sorted(set(_person_distinctive_tokens(str(existing_p.get("person_name") or "")))))
            for existing_p in clamped["person_requests"]
            if str(existing_p.get("person_name") or "").strip()
        }
        seen_pf_toks.discard("")
        for kr in kept_receipts:
            if kr.get("is_person") is False:
                continue
            lbl_k = str(kr.get("display_label") or "").strip()
            if not lbl_k or _NON_PERSON_ROLE_OR_SHOW_RE.search(lbl_k):
                continue
            norm_k = " ".join(sorted(set(_person_distinctive_tokens(lbl_k))))
            if norm_k and norm_k not in seen_pf_toks:
                seen_pf_toks.add(norm_k)
                p_fallback_cands.append(lbl_k.title())
        blob_all = f"{meta.get('title', '')} {meta.get('topic_anchor', '')} " + " ".join(str(w) for _, w in timeline)
        for known in _KNOWN_SA_ENTITIES:
            if re.search(rf"\b{re.escape(known)}\b", blob_all, re.I):
                norm_k = " ".join(sorted(set(_person_distinctive_tokens(known))))
                if norm_k and norm_k not in seen_pf_toks and not _NON_PERSON_ROLE_OR_SHOW_RE.search(known):
                    seen_pf_toks.add(norm_k)
                    p_fallback_cands.append(known)
        pf_limit = min(2, p_cap)
        used_pf_times: list[float] = [float(existing_p.get("trigger_time_s") or 0.0) for existing_p in clamped["person_requests"]]
        for cand_p in p_fallback_cands:
            if len(clamped["person_requests"]) >= pf_limit:
                break
            toks_p = _person_distinctive_tokens(cand_p)
            if not toks_p:
                continue
            hits_p = [
                round(float(wt) + 0.15, 2)
                for wt, ww in timeline
                if 6.0 <= float(wt) <= max(6.5, safe_dur - 4.5)
                and any(tok == re.sub(r"[^a-z0-9]+", "", str(ww).lower()) or (len(tok) >= 4 and tok in re.sub(r"[^a-z0-9]+", "", str(ww).lower())) for tok in toks_p)
            ]
            chosen_t: float | None = None
            for ht in hits_p:
                if any(abs(ht - ut) < 14.0 for ut in used_pf_times):
                    continue
                if any(abs(ht - rt) < 18.0 for rt in receipt_trigs):
                    continue
                chosen_t = ht
                break
            if chosen_t is None:
                for ht in hits_p:
                    if not any(abs(ht - ut) < 14.0 for ut in used_pf_times):
                        chosen_t = ht
                        break
            if chosen_t is None and any(
                (tok in title_topic_clean.split() if len(tok) < 4 else bool(re.search(rf"\b{re.escape(tok)}", title_topic_clean)))
                for tok in toks_p
            ):
                for fallback_t in (14.0, 32.0, 52.0, 74.0):
                    if fallback_t <= max(6.5, safe_dur - 4.5) and not any(abs(fallback_t - ut) < 14.0 for ut in used_pf_times):
                        chosen_t = fallback_t
                        break
            if chosen_t is not None:
                used_pf_times.append(chosen_t)
                clamped["person_requests"].append({
                    "trigger_time_s": round(min(max(4.0, safe_dur - 4.0), chosen_t), 2),
                    "duration_s": round(min(3.2, max(2.2, safe_dur - chosen_t - 1.5)), 2),
                    "person_name": cand_p,
                    "search_query": _clean_text(f"{cand_p} South Africa portrait", 96),
                    "context_note": _clean_text(meta.get("topic_anchor") or cand_p, 100),
                })
    return clamped


_EMPHASIS_POWER_WORDS = frozenset({
    "crazy", "exposed", "expose", "award", "awards", "hell", "attack", "lie", "lying",
    "never", "fight", "money", "millions", "beef", "won", "stole", "stolen", "fake",
    "viral", "arrested", "sued", "cheated", "insane", "seriously", "literally", "bro",
    "embarrassing", "disrespect", "truth", "problem", "scandal", "cheating",
})


def plan_emphasis_zoom_windows(
    cut_words: list[dict[str, Any]],
    source_start: float,
    duration: float,
    *,
    min_gap_s: float = 12.0,
    max_windows: int = 16,
    window_dur_s: float = 6.0,
    backfill_gap_s: float = 17.0,
) -> list[dict[str, float]]:
    """Select clean clause-aligned punch-in zoom windows anchored on emphasis words and static gaps."""
    timeline = _word_timeline(cut_words, source_start)
    safe_dur = float(duration or 0.0)
    if not timeline or safe_dur < 24.0:
        return []

    eff_gap = max(4.5, float(min_gap_s or 12.0))
    w_dur = max(3.5, min(6.5, float(window_dur_s or 6.0)))
    bf_gap = max(5.5, float(backfill_gap_s or 17.0))
    windows: list[dict[str, float]] = []
    last_t = -999.0
    for t, raw_word in timeline:
        if t < 5.0 or t > safe_dur - 5.0:
            continue
        if (t - last_t) < eff_gap:
            continue
        core = re.sub(r"[^a-z]+", "", raw_word.lower())
        if core in _EMPHASIS_POWER_WORDS or "?" in raw_word or "!" in raw_word:
            s = max(5.0 if bf_gap < 12.0 else 6.0, round(t - 0.5, 2))
            e = min(round(safe_dur - 2.0, 2), round(s + w_dur, 2))
            if e - s >= 3.5:
                windows.append({"start": s, "end": e})
                last_t = e
                if len(windows) >= max_windows:
                    break

    # Gap backfill: break up static camera stretches between consecutive windows without overlapping them
    gaps: list[tuple[float, float]] = []
    prev_end = 0.0
    for w in windows:
        gaps.append((prev_end, float(w["start"])))
        prev_end = float(w["end"])
    gaps.append((prev_end, max(0.0, safe_dur - 2.0)))

    filled: list[dict[str, float]] = list(windows)
    min_edge_clear = max(3.5, bf_gap * 0.50) if bf_gap < 12.0 else max(10.0, bf_gap * 0.75)
    start_pad = max(4.5, bf_gap - 1.5) if bf_gap < 12.0 else max(7.5, bf_gap - 2.5)
    for seg_a, seg_b in gaps:
        cur = max(4.5 if bf_gap < 12.0 else 7.5, seg_a + start_pad)
        while cur + w_dur <= seg_b - min_edge_clear and len(filled) < max_windows:
            filled.append({"start": round(cur, 2), "end": round(cur + w_dur, 2)})
            cur += bf_gap
    filled.sort(key=lambda item: item["start"])
    return filled[:max_windows]


def annotate_face_aware_zoom_windows(
    video_path: Path | None,
    source_start: float,
    windows: list[dict[str, Any]],
    *,
    detect_fn: Callable[[Image.Image, tuple[float, float, float, float]], list[tuple[tuple[float, float, float, float], float]]] | None = None,
    sample_fn: Callable[[float], Image.Image | None] | None = None,
    allow_wide_pulse: bool = False,
) -> list[dict[str, Any]]:
    """Filter out wide group-shots/shot-cuts and target active-speaker cx/cy for each zoom window."""
    if not windows:
        return []
    if sample_fn is None and (video_path is None or not Path(video_path).is_file()):
        return list(windows)

    from klippingsa_speaking_frame import mouth_motion
    from klippingsa_thumbnail import _frame_visual_diff

    yunet_cache: dict[str, Any] = {"det": None, "tried": False}

    def _detect_for_zoom(fr: Image.Image, safe_box: tuple[float, float, float, float]) -> list[tuple[tuple[float, float, float, float], float]]:
        if not yunet_cache["tried"]:
            yunet_cache["tried"] = True
            try:
                from sources.klippingsa_face_detection import create_detector, detect_faces
                yunet_cache["det"] = (create_detector(), detect_faces)
            except Exception:
                yunet_cache["det"] = None
        pair = yunet_cache.get("det")
        if pair is not None:
            det_obj, det_fn = pair
            try:
                rgb = np.asarray(fr.convert("RGB"))
                iw, ih = fr.width, fr.height
                lx, ty, rx, by = safe_box
                x0, y0 = round(lx * iw), round(ty * ih)
                x1, y1 = round(rx * iw), round(by * ih)
                sub_bgr = rgb[y0:y1, x0:x1, ::-1].copy()
                if sub_bgr.size > 0:
                    boxes, _ = det_fn(det_obj, sub_bgr)
                    sh, sw = sub_bgr.shape[:2]
                    out_y: list[tuple[tuple[float, float, float, float], float]] = []
                    for bx, by_px, bw, bh in boxes:
                        nx = lx + (bx / max(1, sw)) * (rx - lx)
                        ny = ty + (by_px / max(1, sh)) * (by - ty)
                        nw = (bw / max(1, sw)) * (rx - lx)
                        nh = (bh / max(1, sh)) * (by - ty)
                        if nh >= 0.06:
                            out_y.append(((nx, ny, nw, nh), 5.0))
                    if out_y:
                        return out_y
            except Exception:
                pass
        return _detect_all(fr, safe_box) or []

    detector = detect_fn or _detect_for_zoom
    safe = (0.04, 0.04, 0.96, 0.92)
    cap = None
    if sample_fn is None:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return list(windows)

    def _read_pil(ts: float) -> Image.Image | None:
        if sample_fn is not None:
            return sample_fn(max(0.0, float(ts)))
        assert cap is not None
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, float(ts)) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            return None
        return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    def _cluster_faces(dets_list: list[list[tuple[tuple[float, float, float, float], float]]]) -> list[tuple[float, float, float, float]]:
        clusters: list[list[tuple[float, float, float, float]]] = []
        for dets in dets_list:
            for box, _ in dets:
                cx = box[0] + box[2] / 2.0
                placed = False
                for cl in clusters:
                    cl_cx = sum(b[0] + b[2] / 2.0 for b in cl) / len(cl)
                    if abs(cx - cl_cx) <= 0.10:
                        cl.append(box)
                        placed = True
                        break
                if not placed:
                    clusters.append([box])
        return [
            (
                sum(b[0] for b in cl) / len(cl),
                sum(b[1] for b in cl) / len(cl),
                sum(b[2] for b in cl) / len(cl),
                sum(b[3] for b in cl) / len(cl),
            )
            for cl in clusters
        ]

    annotated: list[dict[str, Any]] = []
    seen_fhs: list[float] = []
    try:
        for zw in windows:
            try:
                ws = float(zw["start"])
                we = float(zw["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if we <= ws + 1.5:
                continue
            mid = (ws + we) * 0.5
            f0 = _read_pil(source_start + ws + 0.35)
            f1 = _read_pil(source_start + mid)
            f2 = _read_pil(source_start + max(ws + 0.40, we - 0.35))
            if f0 is None or f1 is None or f2 is None:
                continue

            cur_s, cur_e = ws, we
            use_frames = [f0, f1, f2]
            if sample_fn is None:
                f_q1 = _read_pil(source_start + ws + (we - ws) * 0.25)
                f_q3 = _read_pil(source_start + ws + (we - ws) * 0.75)
                seq_frs = [fr for fr in (f0, f_q1, f1, f_q3, f2) if fr is not None]
                cut_cnt = sum(
                    1
                    for i_fr in range(len(seq_frs) - 1)
                    if _frame_visual_diff(seq_frs[i_fr], seq_frs[i_fr + 1]) >= 22.0
                )
                if cut_cnt >= 2:
                    continue
            min_sub_dur = 2.0 if sample_fn is not None else 2.5
            if _frame_visual_diff(f0, f2) >= 28.0:
                tb = ws + (we - ws) * 0.33
                tc = ws + (we - ws) * 0.67
                fb = _read_pil(source_start + tb)
                fc = _read_pil(source_start + tc)
                sub_picked = False
                candidates_sub = [
                    (ws, tc - 0.12, [f0, fb, fc], _frame_visual_diff(f0, fc) if (fb is not None and fc is not None) else 999.0),
                    (tb + 0.12, we, [fb, fc, f2], _frame_visual_diff(fb, f2) if (fb is not None and fc is not None) else 999.0),
                    (ws, mid - 0.12, [f0, f1], _frame_visual_diff(f0, f1)),
                    (mid + 0.12, we, [f1, f2], _frame_visual_diff(f1, f2)),
                    (ws, tb - 0.10, [f0, fb], _frame_visual_diff(f0, fb) if fb is not None else 999.0),
                    (tc + 0.10, we, [fc, f2], _frame_visual_diff(fc, f2) if fc is not None else 999.0),
                ]
                for sub_a, sub_b, sub_frs, sub_diff in candidates_sub:
                    if sub_diff < 22.0 and (sub_b - sub_a) >= min_sub_dur and all(fr is not None for fr in sub_frs):
                        cur_s = round(sub_a, 2)
                        cur_e = round(sub_b, 2)
                        use_frames = sub_frs
                        sub_picked = True
                        break
                if not sub_picked:
                    continue

            dets_per_frame = [detector(fr, safe) or [] for fr in use_frames]
            max_simultaneous = max((len(d) for d in dets_per_frame), default=0)
            distinct = _cluster_faces(dets_per_frame)
            if distinct:
                seen_fhs.append(max(float(b[3]) for b in distinct))
            is_wide_shot = (
                not distinct
                or max_simultaneous >= 3
                or len(distinct) >= 3
                or max(float(b[3]) for b in distinct) < 0.125
                or (
                    len(distinct) == 2
                    and abs((distinct[0][0] + distinct[0][2] / 2.0) - (distinct[1][0] + distinct[1][2] / 2.0)) > 0.56
                    and min(float(b[3]) for b in distinct) < 0.155
                )
            )
            if is_wide_shot:
                if allow_wide_pulse:
                    min_face_x = min((float(b[0]) for b in distinct), default=0.14)
                    if min_face_x >= 0.06:
                        pulse_e = min(round(cur_e, 2), round(cur_s + 3.8, 2))
                        if pulse_e >= cur_s + 2.0:
                            annotated.append({
                                "start": round(cur_s, 2),
                                "end": pulse_e,
                                "cx": 0.54,
                                "cy": 0.42,
                                "head_top": round(min((float(b[1]) for b in distinct), default=0.18), 3),
                                "zoom": 1.14,
                                "mode": "wide_pulse",
                            })
                continue

            if len(distinct) == 1:
                b = distinct[0]
                cx = b[0] + b[2] / 2.0
                cy = b[1] + b[3] / 2.0
                mode = "solo_track"
                zoom = 1.18
            else:
                # 2-shot: track active speaking host, or alternate focus on tie instead of zooming empty couch gap
                motions: list[tuple[float, tuple[float, float, float, float]]] = []
                for idx_b, b in enumerate(distinct):
                    b_cx = b[0] + b[2] / 2.0
                    m_scores: list[float] = []
                    for i_fr in range(len(use_frames) - 1):
                        fa_list = dets_per_frame[i_fr]
                        fb_list = dets_per_frame[i_fr + 1]
                        if not fa_list or not fb_list:
                            continue
                        ca = min(fa_list, key=lambda it: abs((it[0][0] + it[0][2] / 2.0) - b_cx))[0]
                        cb = min(fb_list, key=lambda it: abs((it[0][0] + it[0][2] / 2.0) - b_cx))[0]
                        if abs((ca[0] + ca[2] / 2.0) - b_cx) <= 0.12 and abs((cb[0] + cb[2] / 2.0) - b_cx) <= 0.12:
                            m_scores.append(float(mouth_motion(use_frames[i_fr], ca, use_frames[i_fr + 1], cb)))
                    motions.append((max(m_scores, default=0.0), b))
                motions.sort(key=lambda item: item[0], reverse=True)
                best_m, best_b = motions[0]
                second_m = motions[1][0] if len(motions) > 1 else 0.0
                if best_m >= 1.2 and best_m >= second_m * 1.25:
                    cx = best_b[0] + best_b[2] / 2.0
                    cy = best_b[1] + best_b[3] / 2.0
                    mode = "speaker_track"
                    zoom = 1.18
                else:
                    focus_b = distinct[len(annotated) % len(distinct)]
                    cx = focus_b[0] + focus_b[2] / 2.0
                    cy = focus_b[1] + focus_b[3] / 2.0
                    mode = "two_shot_focus"
                    zoom = 1.18

            annotated.append({
                "start": round(cur_s, 2),
                "end": round(cur_e, 2),
                "cx": round(max(0.18, min(0.82, cx)), 3),
                "cy": round(max(0.22, min(0.48, cy)), 3),
                "head_top": round(min(b[1] for b in distinct), 3),
                "zoom": round(zoom, 3),
                "mode": mode,
            })
    finally:
        if cap is not None:
            cap.release()
    if video_path is not None:
        print(
            f"[zoom_dbg] raw={len(windows)} kept={len(annotated)} max_fh_samples={[round(x, 3) for x in seen_fhs[:8]]}",
            flush=True,
        )
    return annotated


def _default_yt_search(query: str, *, cookies_file: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
    """Run yt-dlp metadata search and return normalized candidate entries."""
    cmd = [
        "yt-dlp",
        "--ignore-config",
        "--no-cache-dir",
        "--force-ipv4",
        "--socket-timeout",
        "15",
        "--dump-single-json",
        "--flat-playlist",
        "--no-warnings",
        "--quiet",
        f"ytsearch{max(1, int(limit))}:{query}",
    ]
    if cookies_file and Path(cookies_file).exists():
        cmd[1:1] = ["--cookies", str(cookies_file)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=35, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        entries = data.get("entries") or []
        out: list[dict[str, Any]] = []
        for entry in entries:
            vid = str(entry.get("id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                continue
            thumbs = entry.get("thumbnails") or []
            thumb_url = ""
            if isinstance(thumbs, list) and thumbs:
                thumb_url = str(thumbs[-1].get("url") or "").strip()
            elif entry.get("thumbnail"):
                thumb_url = str(entry.get("thumbnail") or "").strip()
            if thumb_url.startswith("//"):
                thumb_url = "https:" + thumb_url
            if not thumb_url.lower().startswith(("http://", "https://")):
                thumb_url = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            out.append(
                {
                    "id": vid,
                    "title": str(entry.get("title") or ""),
                    "channel": str(entry.get("channel") or entry.get("uploader") or ""),
                    "duration": float(entry.get("duration") or 0.0),
                    "url": str(entry.get("url") or f"https://www.youtube.com/watch?v={vid}"),
                    "thumbnail_url": thumb_url,
                }
            )
        return out
    except Exception:
        return []


def _default_download_receipt_slice(
    video_url: str,
    out_mp4: Path,
    *,
    duration_s: float = 36.0,
    cand_duration_s: float = 0.0,
    cookies_file: str | None = None,
    direct_video_url: str = "",
) -> Path | None:
    """Download a compact H.264 clip slice from YouTube or public X/TikTok/IG/FB/Kick URLs."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_dl = out_mp4.with_suffix(".raw.mp4")
    low_url = str(video_url or "").lower()
    is_youtube = ("youtube.com" in low_url) or ("youtu.be" in low_url)
    browser_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    got_direct = False
    direct_u = str(direct_video_url or "").strip()
    if direct_u.lower().startswith(("http://", "https://")):
        try:
            d_req = urllib.request.Request(direct_u, headers={"User-Agent": browser_ua})
            with urllib.request.urlopen(d_req, timeout=20.0) as resp:
                dl_bytes = resp.read(35_000_000)
            if len(dl_bytes) >= 16_000:
                raw_dl.write_bytes(dl_bytes)
                got_direct = True
        except Exception:
            raw_dl.unlink(missing_ok=True)
            got_direct = False

    if is_youtube:
        if cand_duration_s > 95.0:
            start_s = max(12, int(cand_duration_s * 0.28))
            end_s = min(int(cand_duration_s), start_s + 38)
        else:
            start_s = 2
            end_s = int(min(max(22.0, duration_s), max(22.0, cand_duration_s or duration_s)))
        cmd = [
            "yt-dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--no-playlist",
            "--force-ipv4",
            "--socket-timeout",
            "15",
            "--retries",
            "2",
            "--js-runtimes",
            "node",
            "--remote-components",
            "ejs:github",
            "--no-warnings",
            "--quiet",
            "--force-keyframes-at-cuts",
            "-f",
            "bestvideo[height<=480][ext=mp4]/best[height<=480][ext=mp4]/best[height<=720]",
            "--download-sections",
            f"*{start_s}-{end_s}",
            "-o",
            str(raw_dl),
            video_url,
        ]
        if cookies_file and Path(cookies_file).exists():
            cmd[1:1] = ["--cookies", str(cookies_file)]
    else:
        start_s = 0
        cmd = [
            "yt-dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--no-playlist",
            "--force-ipv4",
            "--user-agent",
            browser_ua,
            "--socket-timeout",
            "15",
            "--retries",
            "2",
            "--max-filesize",
            "50M",
            "--no-warnings",
            "--quiet",
            "-f",
            "best[height<=720][ext=mp4]/best[ext=mp4]/best",
            "-o",
            str(raw_dl),
            video_url,
        ]

    try:
        if not got_direct:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=65, check=False)
            if is_youtube and (res.returncode != 0 or not raw_dl.exists() or raw_dl.stat().st_size < 16_000):
                if 0.0 < cand_duration_s <= 65.0:
                    cmd_retry = [
                        arg for arg in cmd if arg not in ("--force-keyframes-at-cuts", "--download-sections", f"*{start_s}-{end_s}")
                    ]
                else:
                    cmd_retry = [
                        arg if not arg.startswith(f"*{start_s}-") else f"*0-{int(max(12.0, min(30.0, duration_s)))}"
                        for arg in cmd
                    ]
                res = subprocess.run(cmd_retry, capture_output=True, text=True, timeout=65, check=False)
            if res.returncode != 0 or not raw_dl.exists() or raw_dl.stat().st_size < 12_000:
                return None

        w_in, h_in = 0, 0
        cap_p = cv2.VideoCapture(str(raw_dl))
        if cap_p.isOpened():
            w_in = int(cap_p.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h_in = int(cap_p.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            cap_p.release()

        if w_in > 0 and h_in > int(w_in * 1.05):
            vf_str = (
                "split=2[bg][fg];"
                "[bg]scale=640:360:force_original_aspect_ratio=increase,crop=640:360,boxblur=16:2,eq=brightness=-0.16[bgb];"
                "[fg]scale=-2:360[fgv];"
                "[bgb][fgv]overlay=(W-w)/2:(H-h)/2,setsar=1"
            )
        else:
            vf_str = "scale=640:360:force_original_aspect_ratio=increase,crop=640:360,setsar=1"

        ff = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_dl),
                "-t",
                f"{max(4.0, float(duration_s)):.2f}",
                "-an",
                "-vf",
                vf_str,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "22",
                "-pix_fmt",
                "yuv420p",
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        raw_dl.unlink(missing_ok=True)
        return out_mp4 if ff.returncode == 0 and out_mp4.exists() else None
    except Exception:
        raw_dl.unlink(missing_ok=True)
        return None


def _build_contact_sheet(video_path: Path, out_jpg: Path, cols: int = 3, rows: int = 2) -> Path | None:
    """Extract 6 evenly spaced frames into a compact 3x2 JPEG contact sheet for Gemini inspection."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    count = cols * rows
    indices = [max(0, int((i + 0.5) * total / count)) for i in range(count)] if total > 0 else list(range(count))
    tiles: list[np.ndarray] = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if ok and frame is not None:
            tiles.append(cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA))
    cap.release()
    if len(tiles) < 3:
        return None
    while len(tiles) < count:
        tiles.append(tiles[-1].copy())
    grid_rows = [np.hstack(tiles[r * cols : (r + 1) * cols]) for r in range(rows)]
    sheet = np.vstack(grid_rows)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_jpg), sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return out_jpg if out_jpg.exists() else None


def _receipt_verify_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "verified_match": {"type": "BOOLEAN"},
            "confidence": {"type": "NUMBER"},
            "best_frame_index": {"type": "INTEGER"},
            "reason": {"type": "STRING"},
        },
        "required": ["verified_match", "confidence", "reason"],
    }


def _default_verify_receipt(
    sheet_path: Path,
    req: dict[str, Any],
    cand_meta: dict[str, Any],
    *,
    api_key: str = "",
    state_dir: Path | None = None,
) -> dict[str, Any]:
    cand_blob = f"{cand_meta.get('title', '')} {cand_meta.get('channel', '')} {cand_meta.get('url', '')}"
    entity_blob = f"{req.get('display_label', '')} {req.get('search_query', '')}"
    claim_blob = f"{req.get('claim_summary', '')} {req.get('verification_question', '')}"
    bad_hit = _find_learned_mismatch_hit(cand_blob, entity_blob, ctx_text=claim_blob, state_dir=state_dir)
    if bad_hit:
        return {
            "verified_match": False,
            "topic_relevant": False,
            "confidence": 0.05,
            "best_frame_index": 0,
            "reason": f"Learned entity mismatch rejected deterministically: {bad_hit}",
        }
    prompt = (
        "STRICT VISUAL + TOPIC PROOF GATE.\n"
        f"Referenced claim: {req.get('claim_summary', '')}\n"
        f"Verification question: {req.get('verification_question', '')}\n"
        f"Show / Podcast context: {req.get('show_context', '')}\n"
        f"Candidate title: {cand_meta.get('title', '')}\n"
        f"Candidate channel: {cand_meta.get('channel', '')}\n"
        f"Candidate URL: {cand_meta.get('url', '')}\n\n"
        "Inspect this 6-frame contact sheet (tiles 0..5, top-left=0 to bottom-right=5) from the candidate video.\n"
        "Set verified_match=true, topic_relevant=true, and confidence>=0.88 ONLY if you visually verify BOTH:\n"
        "  (a) This footage unambiguously shows the EXACT South African public figure/creator (NEVER a namesake overseas artist like Jamaican musician Shabba Ranks, 'Prince Kaybee' for 'Prince Akeem', a random man in a suit/tie labeled 'Eddie Murphy', or an unrelated person with the same nickname),\n"
        "  (b) The footage/post EXPLICITLY relates to the specific spoken claim above (NEVER generic unverified stock protest/crowd clips).\n"
        "CONCERT / STAGE / MUSIC VIDEO GATE: STRICTLY REJECT (verified_match=false, topic_relevant=false, confidence<=0.10) any live music concert, stage performance, artist holding a concert microphone on stage, festival performance, DJ set, or music video — UNLESS the Referenced claim explicitly asks about a live concert.\n"
        "UNRELATED TIKTOK / REPOST GATE: STRICTLY REJECT (verified_match=false, topic_relevant=false, confidence<=0.10) unrelated gossip/commentary TikTok reposts (e.g. random BBL/cosmetic/unrelated creator clips or channels like @tido_network) that do NOT directly depict the exact named subject and referenced incident.\n"
        "COPYRIGHT / TV DRAMA GATE: STRICTLY REJECT (verified_match=false, confidence<=0.10) any copyrighted South African or international TV drama / soap opera / telenovela (e.g., e.tv, Isitha - The Enemy, Skeem Saam, Generations, Mzansi Magic, DStv, Showmax, Netflix, SABC scripted drama). Accept ONLY authentic podcast interviews, creator clips, social media videos, press/event appearances, or live streams unmistakably showing the exact named person AND topic.\n"
        "ANTI-CHAOS / ANTI-BRAWL GATE: STRICTLY REJECT (verified_match=false) street/club fights, physical brawls, chaotic shaky crowd scenes, random dancing/twerking clips, or generic news B-roll UNLESS the Referenced claim above EXPLICITLY asks about a fight or brawl.\n"
        "Set best_frame_index (0..5) to the tile that clearest shows the referenced moment. "
        "If there is ANY doubt about identity OR topic relevance whatsoever, set verified_match=false, topic_relevant=false, and confidence<0.50."
    )
    return _gemini_pro_json_call(
        [_inline_jpeg_part(sheet_path), {"text": prompt}],
        {
            "type": "OBJECT",
            "properties": {
                "verified_match": {"type": "BOOLEAN"},
                "topic_relevant": {"type": "BOOLEAN"},
                "confidence": {"type": "NUMBER"},
                "best_frame_index": {"type": "INTEGER"},
                "reason": {"type": "STRING"},
            },
            "required": ["verified_match", "confidence", "reason"],
        },
        api_key=api_key,
    )


def _format_receipt_sublabel(sublabel: str) -> str:
    raw = re.sub(r"^https?://(?:www\.)?", "", str(sublabel or "").strip(), flags=re.I)
    raw = raw.split("/", 1)[0] if ("." in raw and " " not in raw) else raw
    low = raw.lower()
    if low in ("wikipedia", "en.wikipedia.org", "wikipedia.org"):
        return "WIKIPEDIA"
    if "." in raw and " " not in raw:
        return _clean_text(raw.upper(), 46)
    return _clean_text(raw.upper() if len(raw) <= 22 else raw, 46)


def render_receipt_badge_png(label: str, sublabel: str, cache_dir: Path) -> Path:
    """Render a bold, box-free cinema memory FLASHBACK banner ('WHEN <PERSON> <ACTION>') — never prints 'RECEIPT'."""
    raw_lbl = re.sub(r"\b(?:the\s+|tweet\s+|video\s+)?receipts?\b", "", str(label or "STORY"), flags=re.I).strip()
    clean_lbl = _clean_receipt_display_label(raw_lbl or "STORY")
    raw_sub = re.sub(r"\s+", " ", str(sublabel or "").strip())
    raw_sub = re.sub(r"\b(?:the\s+|tweet\s+|video\s+)?receipts?\b", "", raw_sub, flags=re.I).strip()
    plat_note = ""
    if re.search(r"(?:^|\s|•)via\s+", raw_sub, re.I):
        parts = re.split(r"(?:\s*•\s*|\s+)via\s+", raw_sub, maxsplit=1, flags=re.I)
        if len(parts) > 1 and parts[1].strip():
            raw_sub = parts[0].strip()
            plat_note = f"FROM {parts[1].strip().upper()}"
        elif raw_sub.upper().startswith("VIA "):
            plat_note = f"FROM {raw_sub[4:].strip().upper()}"
            raw_sub = ""

    def _to_when_headline(text_in: str, ent: str) -> str:
        ent_clean = _clean_text(ent, 24)
        ent_title = ent_clean.title() if ent_clean.isupper() else ent_clean
        s = re.sub(r"^(?:THE\s+RECEIPT|RECEIPT)\s*[•:\-]\s*", "", text_in or "", flags=re.I).strip(" •-:")
        if (
            not s
            or len(s) < 6
            or s.upper()
            in {
                "X", "TWITTER", "X / TWITTER", "TIKTOK", "INSTAGRAM", "FACEBOOK",
                "YOUTUBE", "WIKIPEDIA", "WEB REPORT", "LIVE CONTEXT", "SOCIAL REACTION", "FEATURED FIGURE",
            }
        ):
            return _clean_text(f"WHEN {ent_title} SPARKED THE DRAMA", 62).upper()
        if re.match(r"^when\b", s, re.I):
            cleaned = re.sub(r"^(when\s+[A-Za-z0-9'’.-]+(?:\s+[A-Za-z0-9'’.-]+)?)\s*:\s*", r"\1 ", s, flags=re.I)
            ent_toks = [t for t in re.findall(r"[a-z0-9]+", ent_title.casefold()) if len(t) >= 3]
            cleaned_cf = cleaned.casefold()
            if ent_title and ent_title.casefold() not in {"story", "drama", "pioneers", "legends"}:
                if ent_toks and not any(re.search(rf"\b{re.escape(tok)}", cleaned_cf) for tok in ent_toks):
                    tail_s = re.sub(r"^when\s+", "", cleaned, flags=re.I).strip()
                    return _clean_text(f"WHEN {ent_title}: {tail_s}", 62).upper()
            return _clean_text(cleaned, 62).upper()
        ent_low = ent_title.casefold()
        if ent_low and s.casefold().startswith(ent_low):
            rest = s[len(ent_title):].lstrip(" :,-")
            if rest:
                return _clean_text(f"WHEN {ent_title} {rest}", 62).upper()
        return _clean_text(f"WHEN {ent_title} {s}", 62).upper()

    headline = _to_when_headline(raw_sub, clean_lbl)
    plat_clean = _clean_text(plat_note, 30) if plat_note else ""
    key = f"v9_flashback|{clean_lbl}|{headline}|{plat_clean}"
    out = Path(cache_dir) / "receipts" / f"badge_{abs(hash(key)) & 0xFFFFFFFF:08x}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0:
        return out

    w, h = 920, 92
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    f_tag = _load_font(16, bold=True)
    tag_txt = "FLASHBACK"
    tag_tw = int(draw.textlength(tag_txt, font=f_tag))
    head_sz = 26
    f_head = _load_font(head_sz, bold=True)
    while head_sz > 20 and int(draw.textlength(headline, font=f_head)) > (w - tag_tw - 92):
        head_sz -= 2
        f_head = _load_font(head_sz, bold=True)
    f_plat = _load_font(14, bold=True)

    head_tw = int(draw.textlength(headline, font=f_head))
    plat_tw = int(draw.textlength(plat_clean, font=f_plat)) if plat_clean else 0
    banner_w = min(w - 12, max(tag_tw + head_tw + 66, tag_tw + plat_tw + 66))
    banner_h = 80 if plat_clean else 58

    draw.rounded_rectangle(
        [4, 5, 4 + banner_w, 5 + banner_h],
        radius=15,
        fill=(10, 11, 16, 200),
    )
    # Warm champagne cinema left accent rule instead of boxy enclosed border
    draw.rounded_rectangle([4, 10, 10, banner_h], radius=3, fill=(245, 196, 66, 255))
    draw.rounded_rectangle([18, 15, 36 + tag_tw, 43], radius=8, fill=(245, 196, 66, 255))
    draw.text((27 + tag_tw // 2, 29), tag_txt, font=f_tag, fill=(12, 15, 22, 255), anchor="mm")
    draw.text((48 + tag_tw, 29), headline, font=f_head, fill=(255, 255, 255, 255), anchor="lm")
    if plat_clean:
        draw.text((48 + tag_tw, 62), plat_clean, font=f_plat, fill=(245, 210, 120, 238), anchor="lm")

    canvas.save(out, "PNG")
    return out


def render_flashback_source_watermark_png(attribution: str, cache_dir: Path) -> Path:
    """Render a crisp bottom-right attribution pill ('SOURCE: <Publisher/Platform>') for flashback graphics."""
    raw_attr = re.sub(r"\s+", " ", str(attribution or "")).strip(" •|-:")
    if not raw_attr:
        raw_attr = "PUBLIC ARCHIVE"
    src_txt = f"SOURCE: {_clean_text(raw_attr, 26).upper()}"
    key = f"v1_fb_src_wm|{src_txt}"
    out = Path(cache_dir) / "receipts" / f"fb_wm_{abs(hash(key)) & 0xFFFFFFFF:08x}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0:
        return out

    w, h = 280, 38
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    f_wm = _load_font(15, bold=True)
    while int(draw.textlength(src_txt, font=f_wm)) > (w - 28):
        src_txt = src_txt[:-2].rstrip()
        if len(src_txt) <= 10:
            break
    tw = int(draw.textlength(src_txt, font=f_wm))
    pill_w = min(w - 4, tw + 24)
    x0 = w - pill_w - 2
    draw.rounded_rectangle([x0, 4, x0 + pill_w, h - 4], radius=10, fill=(10, 12, 20, 212), outline=(245, 196, 66, 175), width=2)
    draw.text((x0 + pill_w // 2, h // 2), src_txt, font=f_wm, fill=(246, 238, 214, 245), anchor="mm")
    canvas.save(out, "PNG")
    return out


def _trim_pip_clip(
    src_mp4: Path,
    out_mp4: Path,
    duration_s: float,
    *,
    best_frame_index: int = 0,
    border_hex: str = "0xD4AF37",
) -> Path | None:
    """Encode a full-bleed 1280x720 muted movie-memory flashback (warm desaturated tint + flash-in) 3.5-6.0s."""
    del border_hex
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(src_mp4))
    clip_dur = 0.0
    src_w, src_h = 0, 0
    if cap.isOpened():
        fps_v = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        fc = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        if fps_v > 0 and fc > 0:
            clip_dur = fc / fps_v
        cap.release()

    dur_clamped = max(3.5, min(6.0, float(duration_s or 4.5)))
    idx_clamped = max(0, min(5, int(best_frame_index or 0)))
    target_t = max(0.0, clip_dur * ((idx_clamped + 0.5) / 6.0) - dur_clamped * 0.35) if clip_dur > dur_clamped + 1.0 else 0.0
    tint_grade = (
        f"eq=saturation=0.40:contrast=1.12:brightness=-0.03,"
        f"colorbalance=rs=0.10:gs=0.03:bs=-0.10:rm=0.06:bm=-0.06,"
        f"vignette=PI/3.8,"
        f"fade=t=in:st=0:d=0.22:color=0xFFF3D6,"
        f"fade=t=out:st={max(0.4, dur_clamped - 0.22):.2f}:d=0.20:color=black,"
        f"setsar=1"
    )
    if src_w > 0 and src_h > 0 and src_h > src_w:
        vf = (
            f"split[bg][fg];"
            f"[bg]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,gblur=sigma=24[b];"
            f"[fg]scale=-2:720[f];"
            f"[b][f]overlay=(W-w)/2:(H-h)/2,{tint_grade}"
        )
    else:
        vf = (
            f"scale=1280:720:force_original_aspect_ratio=increase,"
            f"crop=1280:720:x='(iw-ow)/2':y='(ih-oh)*0.18',{tint_grade}"
        )
    res = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{target_t:.2f}",
            "-i",
            str(src_mp4),
            "-t",
            f"{dur_clamped:.2f}",
            "-an",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    return out_mp4 if res.returncode == 0 and out_mp4.exists() else None


_DANGLING_BADGE_ENDWORDS = frozenset({
    "when", "that", "and", "for", "with", "of", "to", "a", "an", "the", "in", "on", "as", "or", "but", "if", "at", "by", "while", "who",
})


def _clean_badge_sublabel(req: dict[str, Any], fallback: str) -> str:
    ctx = re.sub(r"\s+", " ", str(req.get("badge_context") or "").strip()).rstrip(".,;:")
    if ctx:
        return _clean_text(ctx, 54)
    raw = re.sub(
        r"^(?:the\s+)?(?:hosts?|speakers?|podcasters?|guests?)\s+"
        r"(?:mention|discuss|cite|reference|bring\s+up|talk\s+about)s?\s+",
        "",
        str(req.get("claim_summary") or "").strip(),
        flags=re.I,
    ).strip().rstrip(".,;:")
    if not raw:
        return fallback
    toks = _clean_text(raw, 52).split()
    while len(toks) > 2 and re.sub(r"[^a-z]+", "", toks[-1].lower()) in _DANGLING_BADGE_ENDWORDS:
        toks.pop()
    res = " ".join(toks).strip(".,;: ")
    return res or fallback


def _is_blocked_corporate_candidate(cand: dict[str, Any]) -> bool:
    pub = str(cand.get("channel") or cand.get("publisher") or "").strip()
    title = str(cand.get("title") or "").strip()
    cid = str(cand.get("channel_id") or "").strip()
    try:
        from tools.klippingsa_gha_runner import is_clipper_hub_source, is_corporate_copyright_source
        if is_corporate_copyright_source(pub, title, cid) or is_clipper_hub_source(pub, title, cid):
            return True
    except Exception:
        pass
    blob = f"{pub} {title}".casefold()
    return any(tok in blob for tok in ("netflix", "showmax", "dstv", "mzansi magic", "multichoice", "sabc", "etv", "moja love", "sip & relax", "eish trends"))


_PLATFORM_BADGE_MAP = {
    "x": "X / TWITTER",
    "twitter": "X / TWITTER",
    "tiktok": "TIKTOK",
    "instagram": "INSTAGRAM",
    "facebook": "FACEBOOK",
    "kick": "KICK",
    "youtube": "YOUTUBE",
}

_SA_BARE_NICKNAME_RE = re.compile(
    r"^(?:shabba|nota|zille|yanda|mohau|naqueeda|macg|sol|sino|tido|bonita|sonwabile|kelvin|seemo|ghost|cyan)$",
    re.I,
)


def _infer_media_platform(url: str, declared: str = "", direct_url: str = "") -> str:
    """Infer authentic social/video platform from URL rather than trusting a generic container tag."""
    u = f"{url} {direct_url}".lower()
    if "tiktok.com" in u or "tiktokcdn" in u:
        return "tiktok"
    if "instagram.com" in u or "cdninstagram" in u:
        return "instagram"
    if "facebook.com" in u or "fb.watch" in u or "fbcdn.net" in u:
        return "facebook"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "kick.com" in u:
        return "kick"
    if "x.com/" in u or "twitter.com/" in u or "twimg.com" in u:
        return "x"
    d = str(declared or "").strip().lower()
    if d in _PLATFORM_BADGE_MAP:
        return d
    return d or "web"


def _qualify_sa_search_query(query: str, *, show_context: str = "") -> str:
    """Qualify bare SA nicknames/short queries with 'South Africa' and podcast/show context."""
    q = re.sub(r"\s+", " ", str(query or "")).strip()
    if not q:
        return ""
    low = q.casefold()
    toks = re.findall(r"[a-z0-9]+", low)
    needs_sa = ("south africa" not in low and "mzansi" not in low and (
        len(toks) <= 2 or any(_SA_BARE_NICKNAME_RE.match(t) for t in toks)
    ))
    out = q
    sc = re.sub(r"\s+", " ", str(show_context or "")).strip()
    if sc and sc.casefold() not in low and len(out.split()) <= 4:
        out = f"{out} {sc}"
    if needs_sa:
        out = f"{out} South Africa"
    return out


def compute_image_dhash(img: Image.Image) -> int:
    """Compute a 64-bit difference hash (dHash) for fast perceptual duplicate-frame detection."""
    gray = np.asarray(img.convert("L").resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    diff = gray[:, 1:] > gray[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bool(bit))
    return val


def dhash_hamming_distance(h1: int, h2: int) -> int:
    """Return Hamming distance (0..64) between two 64-bit dHashes."""
    return (int(h1) ^ int(h2)).bit_count()


def sample_video_dhashes(video_path: Path, *, max_samples: int = 5) -> list[int]:
    """Sample evenly spaced 64-bit frame dHashes (plus horizontal mirror) from an MP4 clip."""
    p = Path(video_path)
    if not p.is_file():
        return []
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return []
    hashes: list[int] = []
    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        count = max(1, int(max_samples or 5))
        if total_frames > 0:
            indices = sorted({min(total_frames - 1, max(0, int(total_frames * (i + 0.5) / count))) for i in range(count)})
        else:
            indices = [0]
        for f_idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
            ok, bgr = cap.read()
            if not ok or bgr is None:
                continue
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            pil_im = Image.fromarray(rgb)
            hashes.append(compute_image_dhash(pil_im))
            hashes.append(compute_image_dhash(pil_im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)))
    finally:
        cap.release()
    return hashes


def is_perceptually_duplicate_media(
    cand_path: Path,
    ref_hashes: list[int],
    *,
    max_hamming: int = 8,
) -> bool:
    """Return True if a candidate flashback video or photo matches frames from the main source video."""
    if not ref_hashes:
        return False
    p = Path(cand_path)
    if not p.is_file():
        return False
    if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
        try:
            with Image.open(p) as im:
                cand_hashes = [
                    compute_image_dhash(im),
                    compute_image_dhash(im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)),
                ]
        except Exception:
            return False
    else:
        cand_hashes = sample_video_dhashes(p, max_samples=4)
    for ch in cand_hashes:
        for rh in ref_hashes:
            if dhash_hamming_distance(ch, rh) <= max_hamming:
                return True
    return False


def _try_verify_video_candidate(
    cand: dict[str, Any],
    *,
    tag: str,
    idx: int,
    c_idx: int,
    req: dict[str, Any],
    base_dir: Path,
    work_dir: Path,
    source_video_id: str,
    excluded_source_ids: set[str] | None = None,
    main_frame_hashes: list[int] | None = None,
    min_confidence: float,
    downloader: Callable[[dict[str, Any], Path], Path | None],
    verifier: Callable[[Path, dict[str, Any], dict[str, Any]], dict[str, Any]],
    strict_live: bool = False,
    allow_yt_thumb_fallback: bool = False,
    api_key: str = "",
    photo_verifier: Callable[[Path, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if _is_blocked_corporate_candidate(cand):
        return None
    cid = str(cand.get("id") or "").strip()
    blocked_ids = set(excluded_source_ids or ())
    if source_video_id:
        blocked_ids.add(source_video_id)
    if cid and cid in blocked_ids:
        return None
    dur = float(cand.get("duration") or 0.0)
    min_dur = 3.0 if tag == "web" else 6.0
    if dur and (dur < min_dur or dur > 3600.0):
        return None

    cand_title_low = str(cand.get("title") or "").casefold()
    cand_chan_low = str(cand.get("channel") or "").casefold()
    cand_url_low = str(cand.get("url") or "").casefold()
    req_blob_low = f"{req.get('claim_summary', '')} {req.get('display_label', '')} {req.get('verification_question', '')}".casefold()
    # Hard pre-filter obvious unrelated international lookalikes (e.g. Shabba Ranks) & unrelated TikTok gossip reposters
    if "shabba ranks" in f"{cand_title_low} {cand_chan_low}" and "shabba ranks" not in req_blob_low:
        return None
    if re.search(r"@?tido[_\s-]*network", f"{cand_title_low} {cand_chan_low} {cand_url_low}") and "tido" not in req_blob_low:
        return None

    slice_path = base_dir / f"cand_{tag}_{idx}_{c_idx}.mp4"
    dl_path = downloader(cand, slice_path)
    if dl_path is None or not Path(dl_path).exists():
        cand_meta_txt = f"{cand.get('title', '')} {cand.get('description', '')} {cand.get('channel', '')}".casefold()
        ent_drop = {
            t
            for t in re.findall(r"[a-z0-9]{3,}", str(req.get("display_label") or "").casefold())
        } | {"south", "africa", "mzansi", "podcast", "chill", "macg", "read", "room", "show", "story", "clip", "video", "Drama".lower(), "drama", "spoke", "reacts"}
        req_topic_src = " ".join(str(req.get(k) or "") for k in ("claim_summary", "verification_question", "topic_anchor", "badge_context"))
        topic_kw = [
            t
            for t in re.findall(r"[a-z0-9]{4,}", req_topic_src.casefold())
            if t not in ent_drop and t not in {"what", "when", "where", "which", "with", "from", "about", "does", "this", "that", "during", "mentioned", "sparked"}
        ]
        if _CLICKBAIT_OFFTOPIC_BANNER_RE.search(cand_meta_txt) and not _CLICKBAIT_OFFTOPIC_BANNER_RE.search(req_blob_low):
            return None
        if _find_learned_mismatch_hit(cand_meta_txt, str(req.get("display_label") or ""), ctx_text=req_blob_low):
            return None
        has_topic_overlap = (not topic_kw) or any(
            re.search(rf"\b{re.escape(tk[:5] if len(tk) >= 6 else tk)}", cand_meta_txt)
            for tk in topic_kw
        )
        yt_thumb_allowed = (
            bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", cid))
            and has_topic_overlap
            and (allow_yt_thumb_fallback or os.environ.get("SA_BOT_KLIPPINGSA_YT_THUMB_FALLBACK") == "1")
        )
        if yt_thumb_allowed:
            from klippingsa_web_receipts import encode_photo_receipt_clip

            thumb_img_p: Path | None = None
            t_conf = 0.0
            for t_name in ("1.jpg", "2.jpg", "3.jpg", "maxresdefault.jpg", "hqdefault.jpg"):
                t_url = f"https://i.ytimg.com/vi/{cid}/{t_name}"
                cand_img = _default_fetch_image(t_url, base_dir / f"yt_thumb_{idx}_{cid}_{t_name}")
                if cand_img is None or not cand_img.is_file():
                    continue
                if main_frame_hashes and is_perceptually_duplicate_media(cand_img, main_frame_hashes):
                    continue
                if photo_verifier is not None:
                    tv_verdict = photo_verifier(cand_img, req, cand) or {}
                elif strict_live:
                    q_note = (
                        f"{req.get('verification_question') or req.get('claim_summary') or ''} "
                        "(STRICT: Reject thumbnails with unrelated political/clickbait text banners like THE DA OUTSMARTED or BOTSWANA.)"
                    )
                    tv_verdict = _default_verify_person_image(
                        cand_img,
                        str(req.get("display_label") or "STORY"),
                        q_note,
                        api_key=api_key,
                    )
                else:
                    tv_verdict = verifier(cand_img, req, cand) or {}
                tv_reason_low = str(tv_verdict.get("reason") or "").casefold()
                if _CLICKBAIT_OFFTOPIC_BANNER_RE.search(tv_reason_low) and not _CLICKBAIT_OFFTOPIC_BANNER_RE.search(req_blob_low):
                    continue
                if _find_learned_mismatch_hit(tv_reason_low, str(req.get("display_label") or ""), ctx_text=req_blob_low):
                    continue
                t_match = bool(tv_verdict.get("verified_match", False)) and tv_verdict.get("topic_relevant") is not False
                try:
                    t_conf = float(tv_verdict.get("confidence", 0.0) or 0.0)
                except Exception:
                    t_conf = 0.0
                if t_match and t_conf >= max(float(min_confidence or 0.0), 0.80):
                    thumb_img_p = cand_img
                    break
            if thumb_img_p is not None:
                    pip_dur = max(3.5, min(6.0, float(req.get("duration_s", 4.6) or 4.6)))
                    kb_mp4 = base_dir / f"yt_kb_{tag}_{idx}_{cid}.mp4"
                    encoded_kb = encode_photo_receipt_clip(thumb_img_p, kb_mp4, duration_s=pip_dur)
                    if encoded_kb is not None and Path(encoded_kb).is_file():
                        raw_sub_k = _clean_badge_sublabel(req, str(cand.get("channel") or cand.get("title") or ""))
                        badge_png_k = render_receipt_badge_png(str(req.get("display_label") or "STORY"), _clean_text(raw_sub_k, 72), work_dir)
                        wm_attr_k = f"{str(cand.get('channel') or 'YouTube').strip()} • YOUTUBE"
                        wm_png_k = render_flashback_source_watermark_png(wm_attr_k, work_dir)
                        print(f"[receipt_dbg] req={idx} cid={cid} yt_thumb_kb_ok conf={t_conf:.2f}", flush=True)
                        return {
                            "trigger_time_s": float(req["trigger_time_s"]),
                            "duration_s": pip_dur,
                            "clip_path": str(encoded_kb),
                            "badge_path": str(badge_png_k),
                            "source_watermark_path": str(wm_png_k),
                            "raw_photo_path": str(thumb_img_p),
                            "display_label": str(req.get("display_label") or "STORY"),
                            "is_person": bool(req.get("is_person", False)),
                            "source_video_id": cid,
                            "source_title": _clean_text(cand.get("title", ""), 80),
                            "source_channel": _clean_text(cand.get("channel", ""), 48),
                            "platform": "youtube",
                            "media_type": "photo_ken_burns",
                            "confidence": round(t_conf, 3),
                            "reason": _clean_text(tv_verdict.get("reason", ""), 140),
                            "verified_match": True,
                        }
        print(f"[receipt_dbg] req={idx} cid={cid} dl=NONE dur={dur}", flush=True)
        return None

    if main_frame_hashes and is_perceptually_duplicate_media(Path(dl_path), main_frame_hashes):
        print(f"[receipt_dbg] req={idx} cid={cid} drop=perceptual_same_video", flush=True)
        return None

    sheet_path = base_dir / f"sheet_{tag}_{idx}_{c_idx}.jpg"
    sheet = _build_contact_sheet(Path(dl_path), sheet_path)
    if sheet is None:
        print(f"[receipt_dbg] req={idx} cid={cid} sheet=NONE", flush=True)
        return None

    verdict = verifier(sheet, req, cand) or {}
    is_match = bool(verdict.get("verified_match", False))
    if verdict.get("topic_relevant") is False:
        is_match = False
    try:
        conf = float(verdict.get("confidence", 0.0) or 0.0)
    except Exception:
        conf = 0.0
    reason_str = str(verdict.get("reason") or "")
    reason_low = reason_str.casefold()
    _COPYRIGHT_RECEIPT_RE = re.compile(
        r"\b(?:soap\s+opera|television\s+drama|tv\s+drama|telenovela|e\.?tv|isitha|skeem\s+saam|netflix|showmax|dstv|mzansi\s+magic|official\s+music\s+video|music\s+video|live\s+concert|concert\s+stage|stage\s+performance|shabba\s+ranks|reggae|dancehall|bbl\s+surgery|unrelated\s+tiktok|different\s+person|wrong\s+person)\b",
        re.I,
    )
    if is_match:
        m_cp = _COPYRIGHT_RECEIPT_RE.search(f"{reason_low} {cand_title_low}")
        if m_cp and m_cp.group(0).casefold() not in req_blob_low:
            is_match = False
    lbl_low = re.sub(r"\s+", " ", str(req.get("display_label") or "")).strip().casefold()
    if is_match and lbl_low and reason_low:
        lbl_toks = [re.escape(t) for t in re.findall(r"[a-z0-9]+", lbl_low) if len(t) >= 3]
        tok_alt = "|".join([re.escape(lbl_low)] + lbl_toks)
        if re.search(rf"\bnot\s+(?:the\s+|rapper\s+|dj\s+|artist\s+|producer\s+)?(?:{tok_alt})\b", reason_low):
            is_match = False
    print(
        f"[receipt_dbg] req={idx} tag={tag} cid={cid} match={is_match} topic_rel={verdict.get('topic_relevant', True)} conf={conf:.2f} reason={_clean_text(reason_str, 80)!r}",
        flush=True,
    )
    min_floor = 0.88 if strict_live else (0.82 if tag == "web" else 0.0)
    eff_conf = max(float(min_confidence or 0.0), min_floor)
    if not (is_match and conf >= eff_conf):
        return None

    pip_duration = max(3.5, min(6.0, float(req.get("duration_s", 4.6) or 4.6)))
    pip_mp4 = base_dir / f"pip_{tag}_{idx}_{cid or c_idx}.mp4"
    try:
        best_idx = int(verdict.get("best_frame_index", 0) or 0)
    except Exception:
        best_idx = 0
    final_pip = _trim_pip_clip(Path(dl_path), pip_mp4, pip_duration, best_frame_index=best_idx)
    if final_pip is None:
        return None

    plat_raw = _infer_media_platform(
        str(cand.get("url") or ""),
        str(cand.get("platform") or ("youtube" if tag == "yt" else "web")),
        str(cand.get("direct_video_url") or ""),
    )
    plat_lbl = _PLATFORM_BADGE_MAP.get(plat_raw.lower(), plat_raw.upper())
    raw_sub = _clean_badge_sublabel(req, str(cand.get("channel") or cand.get("title") or ""))
    badge_sub = _clean_text(f"{raw_sub} • via {plat_lbl}" if tag == "web" else raw_sub, 72)
    badge_png = render_receipt_badge_png(
        str(req.get("display_label") or "STORY"),
        badge_sub,
        work_dir,
    )
    wm_attr = str(cand.get("channel") or "").strip() or plat_lbl
    if plat_lbl and plat_lbl.lower() not in wm_attr.lower():
        wm_attr = f"{wm_attr} • {plat_lbl}" if wm_attr != plat_lbl else plat_lbl
    wm_png = render_flashback_source_watermark_png(wm_attr, work_dir)
    return {
        "trigger_time_s": float(req["trigger_time_s"]),
        "duration_s": pip_duration,
        "clip_path": str(final_pip),
        "badge_path": str(badge_png),
        "source_watermark_path": str(wm_png),
        "display_label": str(req.get("display_label") or "STORY"),
        "is_person": bool(req.get("is_person", False)),
        "source_video_id": cid,
        "source_title": _clean_text(cand.get("title", ""), 80),
        "source_channel": _clean_text(cand.get("channel", ""), 48),
        "platform": plat_raw,
        "media_type": "web_video" if tag != "yt" else "youtube_video",
        "confidence": round(conf, 3),
        "reason": _clean_text(verdict.get("reason", ""), 140),
        "verified_match": True,
    }


def discover_and_verify_video_receipts(
    receipt_requests: list[dict[str, Any]],
    *,
    work_dir: Path,
    source_video_id: str = "",
    excluded_source_ids: list[str] | set[str] | tuple[str, ...] | None = None,
    main_video_paths: list[Path] | None = None,
    main_frame_hashes: list[int] | None = None,
    api_key: str = "",
    search_fn: Callable[[str], list[dict[str, Any]]] | None = None,
    download_slice_fn: Callable[[dict[str, Any], Path], Path | None] | None = None,
    verify_fn: Callable[[Path, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    max_verified: int = MAX_RECEIPTS_PER_EPISODE,
    max_tweet_cards: int = 3,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    cookies_file: str | None = None,
    enable_web_bridge: bool = False,
    web_discover_fn: Callable[[dict[str, Any]], dict[str, list[dict[str, Any]]]] | None = None,
    fetch_image_fn: Callable[[str, Path], Path | None] | None = None,
    verify_photo_fn: Callable[[Path, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    oembed_fn: Callable[[str], dict[str, Any] | None] | None = None,
    verify_tweet_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    social_cards_out: list[dict[str, Any]] | None = None,
    collected_tweets_out: list[dict[str, Any]] | None = None,
    investigative_dossier_out: dict[str, Any] | None = None,
    investigative_angles: list[dict[str, Any]] | None = None,
    topic_anchor: str = "",
    transcript_text: str = "",
) -> list[dict[str, Any]]:
    """Search YouTube + Tier-2 SA News/X/TikTok/IG/FB/Kick/Photo/Social Post bridge, verify with Gemini, and package flashbacks.

    Unverified, duplicate-video, or low-confidence candidates are silently dropped; never fabricated.
    """
    if investigative_dossier_out is not None:
        investigative_dossier_out.setdefault("angles", list(investigative_angles or []))
        investigative_dossier_out.setdefault("news_snippets", [])
        investigative_dossier_out.setdefault("verified_tweets", [])
        investigative_dossier_out.setdefault("verified_clips", [])
    base_dir = Path(work_dir) / "receipts"
    base_dir.mkdir(parents=True, exist_ok=True)
    verified: list[dict[str, Any]] = []
    added_tweet_urls: set[str] = set()
    tweet_cards_added = 0
    blocked_source_ids = {str(s).strip() for s in (excluded_source_ids or ()) if str(s).strip()}
    if source_video_id:
        blocked_source_ids.add(str(source_video_id).strip())
    ref_hashes: list[int] = list(main_frame_hashes or ())
    if not ref_hashes and main_video_paths:
        for mv_p in main_video_paths[:3]:
            if mv_p and Path(mv_p).is_file():
                ref_hashes.extend(sample_video_dhashes(Path(mv_p), max_samples=4))

    searcher = search_fn or (lambda q: _default_yt_search(q, cookies_file=cookies_file, limit=5))
    downloader = download_slice_fn or (
        lambda cand, out_p: _default_download_receipt_slice(
            str(cand.get("url") or f"https://www.youtube.com/watch?v={cand.get('id', '')}"),
            out_p,
            duration_s=36.0,
            cand_duration_s=float(cand.get("duration") or 0.0),
            cookies_file=cookies_file,
            direct_video_url=str(cand.get("direct_video_url") or ""),
        )
    )
    verifier = verify_fn or (
        lambda sheet, req, cand: _default_verify_receipt(sheet, req, cand, api_key=api_key)
    )
    use_yt_thumb_fb = (
        (download_slice_fn is None and not os.environ.get("PYTEST_CURRENT_TEST"))
        or os.environ.get("SA_BOT_KLIPPINGSA_YT_THUMB_FALLBACK") == "1"
    )

    web_mod = None
    if enable_web_bridge:
        import klippingsa_web_receipts as web_mod

    def _run_yt_search(queries_in: list[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for q_item in queries_in:
            for c_item in (searcher(q_item) or []):
                cid_k = str(c_item.get("id") or c_item.get("url") or "")
                if cid_k and cid_k in seen_ids:
                    continue
                if cid_k:
                    seen_ids.add(cid_k)
                rows.append(c_item)
        rows.sort(
            key=lambda c: (
                0 if 10.0 <= float(c.get("duration") or 0.0) <= 300.0 else 1,
                float(c.get("duration") or 9999.0),
            )
        )
        return rows

    for idx, req in enumerate(receipt_requests or []):
        show_ctx = str(req.get("show_context") or "").strip()
        raw_qs = [
            q
            for q in (
                str(req.get("search_query") or "").strip(),
                str(req.get("alt_search_query") or "").strip(),
            )
            if q
        ]
        queries = (
            list(dict.fromkeys(_qualify_sa_search_query(q, show_context=show_ctx) for q in raw_qs))
            if search_fn is None
            else raw_qs
        )
        if not queries:
            continue

        if not (enable_web_bridge and web_mod is not None):
            if len(verified) >= max_verified:
                break
            raw_cands = _run_yt_search(queries)
            print(f"[receipt_dbg] req={idx} queries={queries} cands={len(raw_cands)}", flush=True)
            for c_idx, cand in enumerate(raw_cands[:4]):
                matched_receipt = _try_verify_video_candidate(
                    cand,
                    tag="yt",
                    idx=idx,
                    c_idx=c_idx,
                    req=req,
                    base_dir=base_dir,
                    work_dir=work_dir,
                    source_video_id=source_video_id,
                    excluded_source_ids=blocked_source_ids,
                    main_frame_hashes=ref_hashes,
                    min_confidence=min_confidence,
                    downloader=downloader,
                    verifier=verifier,
                    strict_live=(verify_fn is None),
                    allow_yt_thumb_fallback=use_yt_thumb_fb,
                    api_key=api_key,
                    photo_verifier=verify_photo_fn,
                )
                if matched_receipt is not None:
                    if req.get("angle_type"):
                        matched_receipt["angle_type"] = str(req["angle_type"])
                    if investigative_dossier_out is not None:
                        investigative_dossier_out["verified_clips"].append({
                            "label": matched_receipt.get("display_label"),
                            "source_title": matched_receipt.get("source_title"),
                            "source_channel": matched_receipt.get("source_channel"),
                            "platform": matched_receipt.get("platform"),
                            "reason": matched_receipt.get("reason"),
                            "angle_type": matched_receipt.get("angle_type") or "",
                        })
                    verified.append(matched_receipt)
                    break
            continue

        # Upgraded V3 Multi-Platform Social/Web Bridge: run on every request for videos, photos & quoted X tweets
        web_req = {
            **req,
            **({"topic_anchor": topic_anchor} if topic_anchor and not req.get("topic_anchor") else {}),
            **({"transcript_excerpt": transcript_text[:400]} if transcript_text and not req.get("transcript_excerpt") else {}),
        }
        web_res = (
            web_discover_fn(web_req)
            if web_discover_fn is not None
            else web_mod.discover_sa_web_sources(web_req, api_key=api_key)
        ) or {}

        fetcher_oembed = oembed_fn or getattr(web_mod, "fetch_social_post_metadata", None) or web_mod.fetch_twitter_oembed
        verifier_tweet = verify_tweet_fn or (
            lambda tw, r: web_mod.verify_tweet_receipt(tw, r, api_key=api_key)
        )
        web_video_cands: list[dict[str, Any]] = list(web_res.get("video_urls") or [])
        photo_pool: list[dict[str, Any]] = list(web_res.get("photo_urls") or [])
        if investigative_dossier_out is not None:
            for ns in (web_res.get("news_snippets") or []):
                if not isinstance(ns, dict):
                    continue
                if not _is_callout_topic_relevant(
                    f"{ns.get('title', '')} {ns.get('snippet', '')}",
                    entity=str(req.get("display_label") or ""),
                    topic_anchor=topic_anchor or str(req.get("claim_summary") or ""),
                    transcript_text=transcript_text,
                ):
                    continue
                if ns not in investigative_dossier_out["news_snippets"]:
                    investigative_dossier_out["news_snippets"].append({
                        **ns,
                        "entity": str(req.get("display_label") or ""),
                        "angle_type": str(req.get("angle_type") or ""),
                    })
        resolved_tweets: list[dict[str, Any]] = []
        seen_tw_u: set[str] = set()
        no_vid_tweet_urls: set[str] = set()
        social_post_refs = list(web_res.get("tweet_urls") or [])[:10]
        if oembed_fn is None:
            for vc in web_video_cands:
                plat_v = str(vc.get("platform") or "").lower()
                u_v = str(vc.get("url") or "").strip()
                if u_v and plat_v in ("tiktok", "instagram", "facebook") and u_v not in seen_tw_u:
                    social_post_refs.append({"url": u_v})
        for tw_ref in social_post_refs[:14]:
            tw_url = str(tw_ref.get("url") or "").strip() if isinstance(tw_ref, dict) else str(tw_ref).strip()
            if not tw_url or tw_url in seen_tw_u:
                continue
            seen_tw_u.add(tw_url)
            tw_obj = fetcher_oembed(tw_url)
            if not tw_obj:
                no_vid_tweet_urls.add(tw_url)
                continue
            inferred_plat = _infer_media_platform(tw_url, str(tw_obj.get("platform") or ""))
            tw_plat_lbl = _PLATFORM_BADGE_MAP.get(inferred_plat, inferred_plat.upper() or "X / TWITTER")
            resolved_tweets.append(tw_obj)
            if collected_tweets_out is not None:
                collected_tweets_out.append({
                    **tw_obj,
                    "platform": tw_plat_lbl,
                    "author": tw_obj.get("handle") or tw_obj.get("author_name") or "@x",
                    "likes": int(tw_obj.get("likes") or 0),
                })
            if investigative_dossier_out is not None:
                investigative_dossier_out["verified_tweets"].append({
                    "author": tw_obj.get("handle") or tw_obj.get("author_name") or "@x",
                    "platform": tw_plat_lbl,
                    "text": _clean_text(tw_obj.get("text") or "", 180),
                    "likes": int(tw_obj.get("likes") or 0),
                })
            if tw_obj.get("video_url"):
                x_cand = {
                    "id": f"{inferred_plat}vid_{abs(hash(tw_url)) & 0xFFFFFF:06x}",
                    "url": tw_url,
                    "direct_video_url": str(tw_obj["video_url"]),
                    "platform": inferred_plat,
                    "title": _clean_text(tw_obj.get("text") or req.get("claim_summary") or "", 80),
                    "channel": str(tw_obj.get("handle") or tw_obj.get("author_name") or f"@{inferred_plat}"),
                    "duration": float(tw_obj.get("video_duration") or 30.0),
                }
                web_video_cands = [x_cand] + [c for c in web_video_cands if c.get("url") != tw_url]
            else:
                no_vid_tweet_urls.add(tw_url)
                if tw_obj.get("url"):
                    no_vid_tweet_urls.add(str(tw_obj["url"]).strip())
            for x_ph in reversed(tw_obj.get("photo_urls") or []):
                if x_ph and not any(p.get("url") == x_ph for p in photo_pool):
                    photo_pool.insert(0, {
                        "url": x_ph,
                        "article_title": _clean_text(tw_obj.get("text") or req.get("display_label") or "", 80),
                        "publisher": f"{tw_plat_lbl} • {tw_obj.get('handle') or '@post'}",
                        "alt": str(req.get("display_label") or ""),
                        "meta_priority": True,
                    })

        if no_vid_tweet_urls:
            web_video_cands = [
                c
                for c in web_video_cands
                if c.get("direct_video_url") or str(c.get("url") or "").strip() not in no_vid_tweet_urls
            ]

        matched_receipt = None
        if len(verified) < max_verified:
            print(
                f"[receipt_web_dbg] req={idx} label={req.get('display_label')!r} "
                f"social_videos={len(web_video_cands)} tweets={len(resolved_tweets)} photos={len(photo_pool)}",
                flush=True,
            )
            # 1. External social videos first (direct X MP4s > non-YT social platforms > YT embeds)
            web_video_cands.sort(
                key=lambda c: (
                    0
                    if c.get("direct_video_url")
                    else (
                        1
                        if str(c.get("platform") or "").lower()
                        in ("x", "twitter", "tiktok", "instagram", "facebook", "kick")
                        else 2
                    )
                )
            )
            for w_idx, w_cand in enumerate(web_video_cands[:6]):
                matched_receipt = _try_verify_video_candidate(
                    w_cand,
                    tag="web",
                    idx=idx,
                    c_idx=w_idx,
                    req=req,
                    base_dir=base_dir,
                    work_dir=work_dir,
                    source_video_id=source_video_id,
                    excluded_source_ids=blocked_source_ids,
                    main_frame_hashes=ref_hashes,
                    min_confidence=min_confidence,
                    downloader=downloader,
                    verifier=verifier,
                    strict_live=(verify_fn is None),
                    allow_yt_thumb_fallback=use_yt_thumb_fb,
                    api_key=api_key,
                    photo_verifier=verify_photo_fn,
                )
                if matched_receipt is not None:
                    if req.get("angle_type"):
                        matched_receipt["angle_type"] = str(req["angle_type"])
                    if investigative_dossier_out is not None:
                        investigative_dossier_out["verified_clips"].append({
                            "label": matched_receipt.get("display_label"),
                            "source_title": matched_receipt.get("source_title"),
                            "source_channel": matched_receipt.get("source_channel"),
                            "platform": matched_receipt.get("platform"),
                            "reason": matched_receipt.get("reason"),
                            "angle_type": matched_receipt.get("angle_type") or "",
                        })
                    verified.append(matched_receipt)
                    break

            # 2. YouTube external reference clips if no social video verified
            raw_cands: list[dict[str, Any]] = []
            if matched_receipt is None:
                raw_cands = _run_yt_search(queries)
                print(f"[receipt_dbg] req={idx} queries={queries} cands={len(raw_cands)}", flush=True)
                for c_idx, cand in enumerate(raw_cands[:4]):
                    matched_receipt = _try_verify_video_candidate(
                        cand,
                        tag="yt",
                        idx=idx,
                        c_idx=c_idx,
                        req=req,
                        base_dir=base_dir,
                        work_dir=work_dir,
                        source_video_id=source_video_id,
                        excluded_source_ids=blocked_source_ids,
                        main_frame_hashes=ref_hashes,
                        min_confidence=min_confidence,
                        downloader=downloader,
                        verifier=verifier,
                        strict_live=(verify_fn is None),
                    )
                    if matched_receipt is not None:
                        verified.append(matched_receipt)
                        break

            # 3. Verified photo Ken-Burns fallback ONLY when neither social nor YouTube video verified
            if matched_receipt is None:
                entity_lbl = str(req.get("display_label") or req.get("alt_search_query") or "").strip()
                seen_pool_u = {str(p.get("url") or "").strip() for p in photo_pool}
                yt_thumb_extras: list[dict[str, Any]] = []
                for rc_c in raw_cands[:6]:
                    t_u = str(rc_c.get("thumbnail_url") or "").strip()
                    if not t_u or t_u in seen_pool_u:
                        continue
                    if entity_lbl and not _candidate_matches_person(rc_c, entity_lbl):
                        continue
                    seen_pool_u.add(t_u)
                    yt_thumb_extras.append({
                        "url": t_u,
                        "article_title": str(rc_c.get("title") or entity_lbl),
                        "publisher": str(rc_c.get("channel") or "YouTube"),
                        "alt": str(rc_c.get("title") or ""),
                        "meta_priority": False,
                        "is_yt_thumb": True,
                    })
                    if len(yt_thumb_extras) >= 3:
                        break
                photo_pool.extend(yt_thumb_extras)
                if photo_pool:
                    photo_receipt = web_mod.build_verified_photo_receipt(
                        req,
                        photo_pool,
                        work_dir=work_dir,
                        api_key=api_key,
                        fetch_image_fn=fetch_image_fn,
                        verify_photo_fn=verify_photo_fn,
                        badge_fn=render_receipt_badge_png,
                        min_confidence=max(min_confidence, 0.85),
                        main_frame_hashes=ref_hashes,
                    )
                    if photo_receipt is not None:
                        p_attr = str(photo_receipt.get("source_channel") or photo_receipt.get("platform") or req.get("display_label") or "WEB ARCHIVE").strip()
                        if not photo_receipt.get("source_watermark_path"):
                            photo_receipt["source_watermark_path"] = str(render_flashback_source_watermark_png(p_attr, work_dir))
                        verified.append(photo_receipt)
                        matched_receipt = photo_receipt

        # Independent quoted X/Twitter Tweet Cards (emitted even if video/photo PiP also landed)
        if social_cards_out is not None and tweet_cards_added < max_tweet_cards and resolved_tweets:
            conf_floor = 0.78 if min_confidence <= 0.82 else max(min_confidence, 0.85)
            for t_idx, tw_obj in enumerate(resolved_tweets[:5]):
                tw_u = str(tw_obj.get("url") or "").strip()
                if tw_u and tw_u in added_tweet_urls:
                    continue
                tv = verifier_tweet(tw_obj, req) or {}
                try:
                    t_conf = float(tv.get("confidence", 0.0) or 0.0)
                except Exception:
                    t_conf = 0.0
                print(
                    f"[tweet_dbg] req={idx} t_idx={t_idx} handle={tw_obj.get('handle')!r} "
                    f"match={bool(tv.get('verified_match'))} conf={t_conf:.2f}",
                    flush=True,
                )
                if tv.get("verified_match") and t_conf >= conf_floor:
                    t_png = base_dir / f"tweet_card_{idx}_{t_idx}.png"
                    web_mod.render_tweet_receipt_card_png(
                        tw_obj,
                        label=str(req.get("display_label") or "LIVE POST"),
                        out_path=t_png,
                    )
                    base_trig = float(req["trigger_time_s"])
                    card_trig = base_trig if matched_receipt is None else round(base_trig + 9.0, 2)
                    social_cards_out.append({
                        "trigger_time_s": card_trig,
                        "orig_trigger_time_s": base_trig,
                        "duration_s": 4.8,
                        "card_kind": "tweet_receipt",
                        "card_path": str(t_png),
                        "sha256": _sha256_file(t_png),
                        "author": tw_obj.get("handle") or tw_obj.get("author_name"),
                        "platform": str(tw_obj.get("platform") or "X / TWITTER"),
                        "likes": int(tw_obj.get("likes") or 0),
                        "text": tw_obj.get("text"),
                        "confidence": round(t_conf, 3),
                    })
                    tweet_cards_added += 1
                    if tw_u:
                        added_tweet_urls.add(tw_u)
                    break

    return verified


def resolve_overlay_collisions(
    video_receipts: list[dict[str, Any]],
    social_cards: list[dict[str, Any]],
    cutouts: list[dict[str, Any]],
    *,
    duration: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Ensure PiP receipts, Tweet cards, Fan cards, and Cutouts never overlap or duplicate the same entity."""
    safe_dur = max(12.0, float(duration or 0.0))
    busy_upper: list[tuple[float, float]] = [(0.0, 4.5)]
    kept_receipts: list[dict[str, Any]] = []
    for vr in sorted(video_receipts or [], key=lambda r: float(r.get("trigger_time_s", 0.0))):
        trig = max(5.0, float(vr.get("trigger_time_s", 0.0)))
        dur_s = float(vr.get("duration_s", 4.6) or 4.6)
        if trig > safe_dur - 1.5:
            continue
        if any((trig - 1.5) < b_end and (trig + dur_s + 1.5) > b_start for b_start, b_end in busy_upper):
            continue
        kept_receipts.append({**vr, "trigger_time_s": round(trig, 2)})
        busy_upper.append((trig, trig + dur_s))

    kept_social: list[dict[str, Any]] = []
    for sc in sorted(social_cards or [], key=lambda c: float(c.get("trigger_time_s", 0.0))):
        base_t = max(5.5, float(sc.get("trigger_time_s", 0.0)))
        dur_s = float(sc.get("duration_s", 4.6) or 4.6)
        placed_t: float | None = None
        for step in range(10):
            cand_t = round(base_t + step * 0.5, 2)
            if cand_t > safe_dur - 5.0:
                break
            win_s = cand_t - 3.5
            win_e = cand_t + dur_s + 2.5
            if not any(win_s < b_end and win_e > b_start for b_start, b_end in busy_upper):
                placed_t = cand_t
                break
        if placed_t is not None:
            kept_social.append({**sc, "trigger_time_s": placed_t})
            busy_upper.append((placed_t, placed_t + dur_s))

    kept_cutouts: list[dict[str, Any]] = []
    for pc in (cutouts or []):
        c_trig = float(pc.get("trigger_time_s", 0.0) or 0.0)
        c_dur = float(pc.get("duration_s", 3.2) or 3.2)
        c_toks = set(_person_distinctive_tokens(str(pc.get("person_name") or "")))
        max_slot_t = max(5.0, safe_dur - max(4.5, c_dur + 1.5))
        cand_trigs = [
            c_trig,
            c_trig + 6.0, c_trig - 6.0,
            c_trig + 12.0, c_trig - 12.0,
            c_trig + 20.0, c_trig - 20.0,
            c_trig + 28.0, c_trig - 28.0,
        ]
        placed_t: float | None = None
        for cand_t in cand_trigs:
            if cand_t < 5.0 or cand_t > max_slot_t:
                continue
            if any((cand_t - 2.5) < b_end and (cand_t + c_dur + 2.5) > b_start for b_start, b_end in busy_upper):
                continue
            same_entity_receipt = any(
                abs(cand_t - float(vr["trigger_time_s"])) <= 18.0
                and bool(c_toks & set(_person_distinctive_tokens(str(vr.get("display_label") or ""))))
                for vr in kept_receipts
            )
            if same_entity_receipt:
                continue
            placed_t = round(cand_t, 2)
            break
        if placed_t is None:
            print(f"[cutout_dbg] collision_drop person={pc.get('person_name')!r} trig={c_trig:.1f}", flush=True)
            continue
        kept_cutouts.append({**pc, "trigger_time_s": placed_t})
        busy_upper.append((placed_t, placed_t + c_dur))

    return kept_receipts, kept_social, kept_cutouts


def ensure_transformative_pacing_coverage(
    *,
    duration: float,
    video_receipts: list[dict[str, Any]],
    social_cards: list[dict[str, Any]],
    person_cutouts: list[dict[str, Any]],
    zoom_windows: list[dict[str, Any]],
    topic_anchor: str = "",
    publishers: list[str] | None = None,
    work_dir: Path | None = None,
    max_gap_s: float = 30.0,
    investigative_dossier: dict[str, Any] | None = None,
    allow_generic_callouts: bool = True,
    transcript_text: str = "",
    show_hosts: list[str] | None = None,
    act_summaries: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Ensure no continuous stretch > max_gap_s lacks a visual/editorial transformation (receipt, investigative card, or cutout)."""
    dur = max(0.0, float(duration or 0.0))
    if dur < 60.0:
        return list(social_cards), list(zoom_windows)

    resolved_hosts = list(show_hosts or _resolve_show_hosts(None, publishers=publishers))
    ctx_known_blob = f"{topic_anchor} {transcript_text}".strip().casefold()

    def _has_unrelated_known_entity(text_val: str) -> bool:
        if not ctx_known_blob or not str(text_val or "").strip():
            return False
        txt_low = str(text_val).casefold()
        for known in _KNOWN_SA_ENTITIES:
            k_low = known.casefold()
            if (
                len(k_low) >= 4
                and re.search(rf"\b{re.escape(k_low)}\b", txt_low)
                and not re.search(rf"\b{re.escape(k_low)}\b", ctx_known_blob)
            ):
                return True
        return False

    out_cards: list[dict[str, Any]] = []
    for c in (social_cards or ()):
        if not isinstance(c, dict):
            continue
        ck = str(c.get("card_kind") or "")
        card_blob = f"{c.get('headline', '')} {c.get('title', '')} {c.get('author', '')} {c.get('body', '')} {c.get('text', '')}"
        if ck == "editorial_callout" and (
            _is_circular_callout_question(
                str(c.get("body") or ""),
                topic_anchor=topic_anchor,
                claim=str(c.get("headline") or ""),
            )
            or _violates_host_identity_lock(card_blob, show_hosts=resolved_hosts)
        ):
            continue
        if ck in ("editorial_callout", "context_callout", "tweet_receipt") and ctx_known_blob:
            if _has_unrelated_known_entity(card_blob):
                continue
        out_cards.append(c)
    out_zooms = list(zoom_windows or ())

    # Compute structural gaps ONLY from surviving visual/editorial overlays (not emphasis zoom pulses).
    overlay_spans: list[tuple[float, float]] = []
    for item in (video_receipts or ()):
        s0 = float(item.get("trigger_time_s", item.get("start", 0.0)) or 0.0)
        overlay_spans.append((s0, s0 + max(1.5, float(item.get("duration_s", 4.5) or 4.5))))
    for item in out_cards:
        s0 = float(item.get("trigger_time_s", 0.0) or 0.0)
        overlay_spans.append((s0, s0 + max(1.5, float(item.get("duration_s", 4.2) or 4.2))))
    for item in (person_cutouts or ()):
        s0 = float(item.get("trigger_time_s", 0.0) or 0.0)
        overlay_spans.append((s0, s0 + max(1.5, float(item.get("duration_s", 3.0) or 3.0))))
    overlay_spans.sort(key=lambda pair: (pair[0], pair[1]))

    inv_pool: list[tuple[str, str, str]] = []
    if isinstance(investigative_dossier, dict):
        for sn in (investigative_dossier.get("news_snippets") or [])[:6]:
            if not isinstance(sn, dict):
                continue
            src_lbl = _clean_text(sn.get("source") or "SA PRESS REPORT", 24).upper()
            head_s = _trim_words_clean(sn.get("title") or "BACKSTORY", 34).upper()
            body_s = _clean_text(sn.get("snippet") or sn.get("title") or "", 155)
            if head_s and body_s:
                if not _is_callout_topic_relevant(
                    f"{head_s} {body_s}",
                    entity=str(sn.get("entity") or ""),
                    topic_anchor=topic_anchor,
                    transcript_text=transcript_text,
                ):
                    continue
                if _is_circular_callout_question(body_s, topic_anchor=topic_anchor, claim=head_s):
                    continue
                inv_pool.append((src_lbl or "PRESS RECEIPT", head_s, body_s))
        for ang in (investigative_dossier.get("angles") or [])[:6]:
            if not isinstance(ang, dict):
                continue
            a_t = str(ang.get("angle_type") or "backstory").upper().replace("_", " ")
            head_s = _trim_words_clean(ang.get("target_person") or "STORY CHECK", 34).upper()
            body_s = _clean_text(ang.get("question") or ang.get("claim_in_clip") or "", 155)
            claim_c = _clean_text(ang.get("claim_in_clip") or "", 155)
            if body_s and _is_circular_callout_question(body_s, topic_anchor=topic_anchor, claim=claim_c):
                body_s = claim_c
            if _violates_host_identity_lock(f"{head_s} {body_s} {claim_c}", show_hosts=resolved_hosts):
                continue
            if head_s and body_s and _is_callout_topic_relevant(
                f"{head_s} {body_s}",
                entity=str(ang.get("target_person") or ""),
                topic_anchor=topic_anchor,
                transcript_text=transcript_text,
            ):
                inv_pool.append((a_t, head_s, body_s))
            lore_c = _clean_text(ang.get("lore_caption") or "", 120)
            if (
                lore_c
                and lore_c.casefold() != body_s.casefold()
                and not _is_circular_callout_question(lore_c, topic_anchor=topic_anchor, claim=claim_c)
                and _is_callout_topic_relevant(
                    f"{head_s} {lore_c}",
                    topic_anchor=topic_anchor,
                    transcript_text=transcript_text,
                )
            ):
                inv_pool.append(("LORE CALLBACK", head_s, lore_c))
            elif (
                claim_c
                and claim_c.casefold() != body_s.casefold()
                and _is_callout_topic_relevant(
                    f"{head_s} {claim_c}",
                    topic_anchor=topic_anchor,
                    transcript_text=transcript_text,
                )
            ):
                inv_pool.append(("CLAIM VS RECEIPT", head_s, claim_c))
        for tw in (investigative_dossier.get("verified_tweets") or [])[:5]:
            if not isinstance(tw, dict):
                continue
            tw_auth = _clean_text(tw.get("author") or "SOCIAL REACTION", 24).upper()
            tw_txt = _clean_text(tw.get("text") or "", 155)
            if tw_txt and _is_callout_topic_relevant(
                f"{tw_auth} {tw_txt}",
                topic_anchor=topic_anchor,
                transcript_text=transcript_text,
            ):
                inv_pool.append(("X RECEIPT", tw_auth, tw_txt))

    pub_label = ", ".join(str(p).strip() for p in (publishers or []) if str(p).strip()) or "the creators"
    clean_topic = _clean_text(topic_anchor or "the public feud", 64)

    act_pool: list[tuple[str, str, str]] = []
    act_windows: list[tuple[float, float, int, str]] = []
    valid_acts = [a for a in (act_summaries or ()) if isinstance(a, dict)]
    if valid_acts:
        slice_dur = dur / max(1, len(valid_acts))
        for i, act in enumerate(valid_acts):
            act_num = int(act.get("act_idx") or act.get("act") or act.get("index") or (i + 1))
            act_pub = _clean_text(
                act.get("publisher") or act.get("creator") or act.get("channel_title") or act.get("channel") or act.get("speaker") or "",
                28,
            )
            raw_act_title = (
                act.get("title")
                or act.get("source_title")
                or act.get("public_title")
                or act.get("headline")
                or act.get("topic_anchor")
                or act.get("topic")
                or ""
            )
            act_title = _extract_relevant_title_segment(
                str(raw_act_title),
                topic_anchor=topic_anchor or clean_topic,
                transcript_text=transcript_text,
            )
            if not act_title:
                act_title = clean_topic
            act_title = _clean_text(act_title, 48)
            act_claim = _clean_text(
                act.get("claim")
                or act.get("evidence_quote")
                or act.get("summary")
                or act.get("perspective")
                or act.get("excerpt")
                or act.get("transcript_excerpt")
                or (act.get("text") if isinstance(act.get("text"), str) else "")
                or "",
                130,
            )
            if _violates_host_identity_lock(f"{act_pub} {act_title} {act_claim}", show_hosts=resolved_hosts):
                continue
            if not act_claim or _is_circular_callout_question(act_claim, topic_anchor=topic_anchor, claim=act_title):
                act_claim = _clean_text(act_title, 130) or f"{act_pub or f'Clip {act_num}'} adds a direct perspective on {clean_topic}."
            a_s = act.get("timeline_start")
            a_e = act.get("timeline_end")
            if a_s is None or a_e is None:
                a_s = act.get("start")
                a_e = act.get("end")
            try:
                win_s = float(a_s) if a_s is not None else (i * slice_dur)
                win_e = float(a_e) if a_e is not None else ((i + 1) * slice_dur)
                if win_e <= win_s:
                    win_s, win_e = i * slice_dur, (i + 1) * slice_dur
            except Exception:
                win_s, win_e = i * slice_dur, (i + 1) * slice_dur
            act_windows.append((win_s, win_e, act_num, act_pub or f"Act {act_num}"))

            pub_upper = (act_pub or f"CLIP {act_num}").upper()
            head_claim = _trim_words_clean(f"{pub_upper} • ACT {act_num}", 34).upper()
            body_claim = _clean_text(f"{act_pub or f'Act {act_num}'}: {act_claim}", 155)
            if _is_callout_topic_relevant(
                f"{head_claim} {body_claim}",
                topic_anchor=topic_anchor,
                transcript_text=transcript_text,
            ):
                act_pool.append((f"ACT {act_num} CLAIM", head_claim, body_claim))

            head_view = _trim_words_clean(f"ANGLE {act_num} • {pub_upper}", 34).upper()
            view_focus = _clean_text(act_title or clean_topic, 85)
            body_view = _clean_text(
                f"Compare {act_pub or f'Clip {act_num}'} on {view_focus or clean_topic} against the competing receipts.",
                155,
            )
            if _is_callout_topic_relevant(
                f"{head_view} {body_view}",
                topic_anchor=topic_anchor,
                transcript_text=transcript_text,
            ):
                act_pool.append((f"VIEWPOINT {act_num}", head_view, body_view))

    raw_inv_entries: list[tuple[str, str, str]] = []
    max_len = max(len(inv_pool), len(act_pool))
    for k in range(max_len):
        if k < len(inv_pool):
            raw_inv_entries.append(inv_pool[k])
        if k < len(act_pool):
            raw_inv_entries.append(act_pool[k])

    callout_angles = (
        ("TIMELINE CHECK", "FOLLOW THE CLAIMS", f"Look closely at how {pub_label} lay out the timeline in {clean_topic}."),
        ("THE CONTRADICTION", "CLAIM VS RECEIPTS", f"Notice how the key claims around {clean_topic} shift here."),
        ("TWO SIDES", "WEIGH BOTH ACCOUNTS", f"Compare what {pub_label} argue next against what was said earlier."),
        ("THE VERDICT", "WHO HAS RECEIPTS?", f"This moment turns the {clean_topic} debate — decide who proved it."),
    )
    perspective_lenses: tuple[tuple[str, str, str], ...] = (
        ("KEY CLAIM", "CLAIM BREAKDOWN", "Verify the core claim here:"),
        ("EVIDENCE CHECK", "RECEIPTS AUDIT", "Check public records for:"),
        ("CONTEXT CHECK", "BROADER CONTEXT", "Trace the backstory behind:"),
        ("CROSS-EXAM", "STORY CROSS-CHECK", "Weigh this point against:"),
        ("TIMELINE AUDIT", "SEQUENCE AUDIT", "Track how events align:"),
        ("COUNTER-VIEW", "ALT PERSPECTIVE", "Compare the counter-angle on:"),
        ("PROOF AUDIT", "CORROBORATION", "Test what stands up in:"),
        ("MOTIVE CHECK", "WHY IT MATTERS", "Follow what drives this clash:"),
        ("FALLOUT CHECK", "PUBLIC REACTION", "See how viewers reacted to:"),
        ("DETAIL CHECK", "KEY DETAIL", "Look closer at this detail:"),
        ("RECORD CHECK", "PUBLIC RECORD", "Compare with the public record:"),
        ("TURNING POINT", "SHIFTING NARRATIVE", "Notice how the debate turns:"),
    )

    def _norm_txt(val: Any) -> str:
        return re.sub(r"[^a-z0-9]+", " ", str(val or "").casefold()).strip()

    used_badges: set[str] = set()
    used_heads: set[str] = set()
    used_bodies: set[str] = set()
    used_sigs: set[tuple[str, str, str]] = set()
    for c in out_cards:
        if not isinstance(c, dict):
            continue
        b_s = str(c.get("badge_tag") or c.get("author") or "").strip().upper()
        h_s = _norm_txt(c.get("headline") or c.get("title") or c.get("author") or "")
        d_s = _norm_txt(c.get("body") or c.get("text") or "")
        if b_s:
            used_badges.add(b_s)
        if h_s:
            used_heads.add(h_s)
        if d_s:
            used_bodies.add(d_s)
        if any((b_s, h_s, d_s)):
            used_sigs.add((b_s.casefold(), h_s, d_s))

    unused_angles = [a for a in callout_angles if a[0] not in used_badges] or list(callout_angles)

    def _act_label_for_time(trig_t: float) -> str:
        for w_s, w_e, a_num, a_pub in act_windows:
            if w_s <= trig_t <= w_e:
                return f"Act {a_num}: {a_pub}" if a_pub and not a_pub.lower().startswith("act ") else f"Act {a_num}"
        mm = int(max(0.0, trig_t)) // 60
        ss = int(max(0.0, trig_t)) % 60
        return f"{mm}:{ss:02d}"

    def _pick_unique_card_fields(trig_t: float, idx: int) -> tuple[str, str, str, bool] | None:
        if raw_inv_entries:
            raw_badge, raw_head, raw_body = raw_inv_entries[idx % len(raw_inv_entries)]
            is_inv = True
        elif allow_generic_callouts:
            pool = unused_angles if idx < len(unused_angles) else callout_angles
            raw_badge, raw_head, raw_body = pool[idx % len(pool)]
            is_inv = False
        else:
            return None

        cand_badge = _clean_text(raw_badge, 24).upper()
        cand_head = _trim_words_clean(raw_head, 34).upper()
        cand_body = _clean_text(raw_body, 155)
        h_n = _norm_txt(cand_head)
        b_n = _norm_txt(cand_body)
        sig = (cand_badge.casefold(), h_n, b_n)
        if h_n and b_n and h_n not in used_heads and b_n not in used_bodies and sig not in used_sigs:
            return cand_badge, cand_head, cand_body, is_inv

        act_lbl = _act_label_for_time(trig_t)
        ts_lbl = f"{int(max(0.0, trig_t)) // 60}:{int(max(0.0, trig_t)) % 60:02d}"
        head_root = _trim_words_clean(raw_head, 16).upper() or "STORY CHECK"
        short_lens_tokens = ("AUDIT", "CONTEXT", "TIMELINE", "COUNTER", "PROOF", "FALLOUT", "RECORD", "TURNING")
        for attempt in range(len(perspective_lenses) * 2):
            lens_badge, lens_head, lens_lead = perspective_lenses[(idx + attempt) % len(perspective_lenses)]
            cand_badge = _clean_text(lens_badge, 24).upper()
            if attempt < len(perspective_lenses):
                cand_head = _trim_words_clean(f"{head_root} • {lens_head}", 34).upper()
                cand_body = _clean_text(f"{lens_lead} ({act_lbl}) {raw_body}", 155)
            else:
                short_tok = short_lens_tokens[(idx + attempt) % len(short_lens_tokens)]
                cand_head = _trim_words_clean(f"{head_root} • {short_tok} {ts_lbl}", 34).upper()
                cand_body = _clean_text(f"{lens_lead} [{act_lbl} @ {ts_lbl}] {raw_body}", 155)
            h_n = _norm_txt(cand_head)
            b_n = _norm_txt(cand_body)
            sig = (cand_badge.casefold(), h_n, b_n)
            if h_n and b_n and h_n not in used_heads and b_n not in used_bodies and sig not in used_sigs:
                return cand_badge, cand_head, cand_body, is_inv

        cand_badge = _clean_text(f"AUDIT {idx + 1}", 24).upper()
        cand_head = _trim_words_clean(f"{head_root} • PT {idx + 1} {ts_lbl}", 34).upper()
        cand_body = _clean_text(f"[{ts_lbl} • Pt {idx + 1}] {raw_body}", 155)
        return cand_badge, cand_head, cand_body, is_inv

    def _make_callout(trig_t: float, idx: int) -> dict[str, Any] | None:
        picked = _pick_unique_card_fields(trig_t, idx)
        if picked is None:
            return None
        badge, head, body, is_inv = picked
        h_n = _norm_txt(head)
        b_n = _norm_txt(body)
        used_badges.add(badge)
        if h_n:
            used_heads.add(h_n)
        if b_n:
            used_bodies.add(b_n)
        used_sigs.add((badge.casefold(), h_n, b_n))

        card: dict[str, Any] = {
            "card_kind": "editorial_callout",
            "trigger_time_s": round(trig_t, 2),
            "duration_s": 4.6,
            "badge_tag": badge,
            "headline": head,
            "body": body,
            "source": "investigative_pacing_backfill" if is_inv else "transformative_pacing_backfill",
            **({"is_investigative": True} if is_inv else {}),
        }
        if work_dir is not None:
            try:
                import klippingsa_web_receipts as web_receipts

                out_png = work_dir / f"pacing_callout_{int(round(trig_t * 10))}.png"
                rendered = web_receipts.render_context_callout_card_png(card, out_path=out_png)
                if rendered and Path(rendered).is_file():
                    card["card_path"] = str(rendered)
            except Exception:
                pass
        return card

    callout_idx = 0
    cursor = 0.0
    for s0, e0 in overlay_spans:
        while (s0 - cursor) > max_gap_s and (cursor + max_gap_s * 0.5) < (s0 - 5.0):
            c_start = round(cursor + min(max(12.0, max_gap_s * 0.55), (s0 - cursor) * 0.5), 2)
            card = _make_callout(c_start, callout_idx)
            callout_idx += 1
            if card is not None:
                out_cards.append(card)
                cursor = c_start + float(card["duration_s"])
            else:
                cursor = c_start + 4.0
            z_start = round(max(2.0, c_start - 1.0), 2)
            z_end = round(min(s0 - 1.5, z_start + 3.8), 2)
            if z_end - z_start >= 2.2:
                out_zooms.append({"start": z_start, "end": z_end, "source": "transformative_pacing_backfill"})
        cursor = max(cursor, e0)

    tail_step = min(18.0, max_gap_s * 0.65)
    while (dur - cursor) > max_gap_s and (cursor + tail_step) < (dur - 5.5):
        c_start = round(cursor + min(max(14.0, max_gap_s * 0.6), (dur - cursor) * 0.5), 2)
        card = _make_callout(c_start, callout_idx)
        callout_idx += 1
        if card is not None:
            out_cards.append(card)
            cursor = c_start + float(card["duration_s"])
        else:
            cursor = c_start + 4.0
        z_start = round(c_start, 2)
        z_end = round(min(dur - 2.0, z_start + 3.8), 2)
        if z_end - z_start >= 2.2:
            out_zooms.append({"start": z_start, "end": z_end, "source": "transformative_pacing_backfill"})

    out_cards.sort(key=lambda c: float(c.get("trigger_time_s", 0.0) or 0.0))
    out_zooms.sort(key=lambda z: float(z.get("start", 0.0) or 0.0))
    return out_cards, out_zooms


def _default_fetch_image(url: str, out_path: Path) -> Path | None:
    norm = str(url or "").strip()
    if norm.startswith("//"):
        norm = "https:" + norm
    if not norm.lower().startswith(("http://", "https://")):
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(norm, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            data = resp.read()
        if len(data) < 2048:
            return None
        out_path.write_bytes(data)
        return out_path
    except Exception:
        return None


def _default_verify_person_image(
    img_path: Path,
    person_name: str,
    context_note: str,
    *,
    api_key: str = "",
) -> dict[str, Any]:
    prompt = (
        "STRICT IDENTITY & PORTRAIT GATE.\n"
        f"Target person: {person_name}\n"
        f"Context: {context_note}\n\n"
        "Set verified_match=true and confidence>=0.85 ONLY if the image unambiguously depicts the EXACT named celebrity/public figure "
        f"{person_name} with a clean visible face suitable for a portrait sticker cutout. "
        f"Accept clean authentic studio, event, interview, or lifestyle portraits unmistakably showing {person_name}.\n"
        "STRICTLY REJECT overseas namesakes (e.g., Jamaican musician Shabba Ranks for SA 'Shabba', 'Prince Kaybee' for 'Prince Akeem'), "
        "random unidentified bystanders (e.g., an unknown man in a suit/yellow tie labeled 'Eddie Murphy'), generic stock protest/crowd images, "
        "text-covered thumbnails, blurry crowds, or unrelated subjects (set verified_match=false, confidence<=0.15)."
    )
    return _gemini_json_call(
        [_inline_jpeg_part(img_path), {"text": prompt}],
        _receipt_verify_schema(),
        api_key=api_key,
    )


def _default_verify_cutout_identity(
    cutout_preview_path: Path,
    person_name: str,
    context_note: str,
    *,
    api_key: str = "",
) -> dict[str, Any]:
    """Stage-2 strict identity audit on the isolated cropped cutout portrait itself."""
    prompt = (
        "STRICT FINAL CUTOUT IDENTITY AUDIT.\n"
        f"Target person: {person_name}\n"
        f"Context: {context_note}\n\n"
        f"You are inspecting the EXACT cropped sticker cutout that will pop up on screen when {person_name} is mentioned. "
        f"Set verified_match=true and confidence>=0.80 ONLY IF you are confident this cropped face is ACTUALLY {person_name} — "
        "NOT a different podcast host, reaction YouTuber, overseas namesake (Shabba Ranks / Prince Kaybee mismatch), "
        "random suit-and-tie bystander mislabeled as Eddie Murphy, or unrelated crowd figure, "
        "NOT a badly clipped or half-face crop, and NOT polluted with large floating thumbnail text/letters attached to the bottom or sides. "
        "If there is ANY doubt whatsoever, set verified_match=false."
    )
    return _gemini_json_call(
        [_inline_jpeg_part(cutout_preview_path), {"text": prompt}],
        _receipt_verify_schema(),
        api_key=api_key,
    )


def _preview_cutout_jpeg(fg_rgba: Image.Image, out_path: Path) -> Path:
    """Composite isolated RGBA cutout onto dark charcoal studio canvas for Stage-2 visual audit."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fg = fg_rgba.convert("RGBA")
    side = max(360, fg.width + 48, fg.height + 48)
    bg = Image.new("RGBA", (side, side), (24, 28, 36, 255))
    bg.alpha_composite(fg, dest=((side - fg.width) // 2, (side - fg.height) // 2))
    bg.convert("RGB").save(out_path, "JPEG", quality=92)
    return out_path


def _candidate_matches_person(cand: dict[str, Any], person_name: str) -> bool:
    """Require candidate title/channel metadata (when present) to reference person_name."""
    meta_txt = f"{cand.get('title') or ''} {cand.get('channel') or ''}".strip().lower()
    if not meta_txt:
        return True
    norm_meta = re.sub(r"[^a-z0-9\s]+", " ", meta_txt)
    compact_meta = re.sub(r"[^a-z0-9]+", "", meta_txt)
    tokens = _person_distinctive_tokens(person_name)
    if not tokens:
        return True
    return any(tok in norm_meta or tok in compact_meta for tok in tokens)


def _isolate_person_foreground(
    pil_img: Image.Image,
    *,
    target_box: tuple[float, float, float, float] | None = None,
    max_faces: int | None = None,
) -> Image.Image | None:
    """Locate primary or targeted person face/torso via _detect_all + strict background-trimmed GrabCut RGBA cutout."""
    rgb = np.array(pil_img.convert("RGB"))
    h, w = rgb.shape[:2]
    if h < 80 or w < 80:
        return None

    if target_box is not None:
        fx, fy, fw, fh = target_box
    else:
        try:
            detections = _detect_all(pil_img.convert("RGB"), (0.0, 0.0, 1.0, 1.0))
            detections.sort(key=lambda item: float(item[1]), reverse=True)
        except Exception:
            detections = []

        if not detections:
            return None
        if max_faces is not None and len(detections) > max_faces:
            return None

        (fx, fy, fw, fh), _ = detections[0]
    face_cx = (fx + fw * 0.5) * w
    face_cy = (fy + fh * 0.5) * h
    bw = max(fw * w * 2.15, w * 0.25)
    x0 = max(2, int(face_cx - bw * 0.5))
    x1 = min(w - 2, int(face_cx + bw * 0.5))
    y0 = max(2, int(fy * h - fh * h * 0.58))
    y1 = min(h - 2, int(fy * h + fh * h * 2.05))

    rect_w = x1 - x0
    rect_h = y1 - y0
    if rect_w < 40 or rect_h < 50:
        return None

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    mask = np.zeros((h, w), np.uint8)
    bg_model = np.zeros((1, 65), np.float64)
    fg_model = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(bgr, mask, (x0, y0, rect_w, rect_h), bg_model, fg_model, 2, cv2.GC_INIT_WITH_RECT)
        # Hard background framing on outer border + upper-left/right head corners to avoid boxy masks
        margin_x = max(5, int(round(rect_w * 0.06)))
        margin_top = max(5, int(round(rect_h * 0.05)))
        mask[y0 : min(y1, y0 + margin_top), x0:x1] = cv2.GC_BGD
        mask[max(y0, y1 - 4) : y1, x0:x1] = cv2.GC_BGD
        mask[y0:y1, x0 : min(x1, x0 + margin_x)] = cv2.GC_BGD
        mask[y0:y1, max(x0, x1 - margin_x) : x1] = cv2.GC_BGD
        corner_w = max(8, int(round(rect_w * 0.22)))
        corner_h = max(8, int(round(rect_h * 0.36)))
        face_left = int(fx * w) - 4
        face_right = int((fx + fw) * w) + 4
        if x0 + corner_w < face_left:
            mask[y0 : min(y1, y0 + corner_h), x0 : x0 + corner_w] = cv2.GC_BGD
        if x1 - corner_w > face_right:
            mask[y0 : min(y1, y0 + corner_h), x1 - corner_w : x1] = cv2.GC_BGD

        # Border-color similarity nudge: suppress studio/backdrop color along outer 14% margins outside face box
        crop_rgb_ref = rgb[y0:y1, x0:x1].astype(np.float32)
        top_strip = crop_rgb_ref[:4, :, :].reshape(-1, 3)
        left_strip = crop_rgb_ref[:, :4, :].reshape(-1, 3)
        right_strip = crop_rgb_ref[:, -4:, :].reshape(-1, 3)
        border_med = np.median(np.vstack([top_strip, left_strip, right_strip]), axis=0)
        color_dist = np.linalg.norm(crop_rgb_ref - border_med, axis=2)
        outer_rim = np.zeros((rect_h, rect_w), dtype=bool)
        rim_x = max(6, int(round(rect_w * 0.14)))
        rim_y = max(6, int(round(rect_h * 0.10)))
        outer_rim[:rim_y, :] = True
        outer_rim[:, :rim_x] = True
        outer_rim[:, -rim_x:] = True
        sub_mask = mask[y0:y1, x0:x1]
        sub_mask[outer_rim & (color_dist < 24.0)] = cv2.GC_BGD

        fx_px = max(x0 + 2, min(x1 - 3, int(round(face_cx))))
        fy_px = max(y0 + 2, min(y1 - 3, int(round(face_cy))))
        rx = max(6, int(round(fw * w * 0.42)))
        ry = max(6, int(round(fh * h * 0.48)))
        cv2.ellipse(mask, (fx_px, fy_px), (rx, ry), 0, 0, 360, int(cv2.GC_FGD), -1)
        neck_y = min(y1 - 5, fy_px + int(round(fh * h * 0.65)))
        cv2.ellipse(
            mask,
            (fx_px, neck_y),
            (max(5, int(rx * 0.72)), max(4, int(ry * 0.42))),
            0,
            0,
            360,
            int(cv2.GC_FGD),
            -1,
        )
        cv2.grabCut(bgr, mask, (x0, y0, rect_w, rect_h), bg_model, fg_model, 3, cv2.GC_INIT_WITH_MASK)
    except Exception:
        return None

    fg_mask = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    crop_mask = fg_mask[y0:y1, x0:x1]

    num_labels, labels, _stats, _ = cv2.connectedComponentsWithStats((crop_mask > 0).astype(np.uint8), connectivity=8)
    if num_labels <= 1:
        return None
    fc_x = max(0, min(rect_w - 1, fx_px - x0))
    fc_y = max(0, min(rect_h - 1, fy_px - y0))
    face_label = int(labels[fc_y, fc_x])
    fb_x0 = max(0, int(fx * w) - x0)
    fb_y0 = max(0, int(fy * h) - y0)
    fb_x1 = min(rect_w, max(fb_x0 + 1, int((fx + fw) * w) - x0))
    fb_y1 = min(rect_h, max(fb_y0 + 1, int((fy + fh) * h) - y0))
    if face_label == 0:
        sub = labels[fb_y0:fb_y1, fb_x0:fb_x1]
        nz = sub[sub > 0]
        if nz.size == 0:
            return None
        vals, counts = np.unique(nz, return_counts=True)
        face_label = int(vals[int(np.argmax(counts))])
    crop_mask = np.where(labels == face_label, 255, 0).astype(np.uint8)

    area_ratio = float(np.count_nonzero(crop_mask)) / float(max(1, crop_mask.size))
    if area_ratio < 0.14 or area_ratio > 0.78:
        return None
    # Reject rectangular bleed where outer edge corners remain opaque
    corner_hits = sum(
        1
        for cy, cx in ((2, 2), (2, rect_w - 3), (rect_h // 2, 2), (rect_h // 2, rect_w - 3))
        if crop_mask[cy, cx] > 128
    )
    if corner_hits >= 3:
        return None
    face_patch = crop_mask[fb_y0:fb_y1, fb_x0:fb_x1]
    face_coverage = float(np.count_nonzero(face_patch)) / float(max(1, face_patch.size))
    if face_coverage < 0.75:
        return None

    kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    crop_mask = cv2.morphologyEx(crop_mask, cv2.MORPH_CLOSE, kernel_close)
    # Trim 1px edge halo before smooth alpha feathering
    kernel_trim = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    crop_mask = cv2.erode(crop_mask, kernel_trim, iterations=1)
    crop_mask = cv2.GaussianBlur(crop_mask, (3, 3), 0.7)

    crop_rgb = rgb[y0:y1, x0:x1]
    rgba = np.dstack([crop_rgb, crop_mask])
    return Image.fromarray(rgba, mode="RGBA")


def render_branded_person_card_png(
    fg_rgba: Image.Image,
    person_name: str,
    context_note: str,
    out_path: Path,
) -> Path:
    """Render a frosted obsidian 420x216 RGBA THE RECEIPT broadcast card around an isolated person cutout."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    w, h, pad = 420, 216, 10
    gold = (255, 208, 71, 255)
    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(w, h, pad, 16, border_rgba=gold)
    draw = ImageDraw.Draw(canvas)

    # Left portrait window with subtle dark-navy backing & gold rim
    px0, py0, px1, py1 = x0 + 12, y0 + 10, x0 + 174, y1 - 10
    draw.rounded_rectangle([px0, py0, px1, py1], radius=12, fill=(18, 25, 42, 255), outline=(255, 208, 71, 180), width=2)
    fg = fg_rgba.convert("RGBA")
    box_w, box_h = (px1 - px0 - 6), (py1 - py0 - 6)
    sc = min(box_w / max(1, fg.width), box_h / max(1, fg.height))
    nw = max(1, int(round(fg.width * sc)))
    nh = max(1, int(round(fg.height * sc)))
    fg_fit = fg.resize((nw, nh), Image.Resampling.LANCZOS)
    dest_x = px0 + 3 + max(0, (box_w - nw) // 2)
    dest_y = py0 + 3 + max(0, (box_h - nh) // 3)
    canvas.alpha_composite(fg_fit, dest=(dest_x, dest_y))

    # Right column: badge pill + person name + short context
    tx0 = x0 + 188
    max_tw = max(80, x1 - tx0 - 14)
    f_badge = _load_font(15, bold=True)
    f_name = _load_font(24, bold=True)
    f_note = _load_font(17, bold=False)
    draw.rounded_rectangle([tx0, y0 + 14, tx0 + 126, y0 + 40], radius=8, fill=gold)
    draw.text((tx0 + 63, y0 + 27), "THE RECEIPT", font=f_badge, fill=(11, 15, 23, 255), anchor="mm")

    def _wrap_lines(txt_in: str, fnt: Any, max_lines: int) -> list[str]:
        out_l: list[str] = []
        cur_line = ""
        for tok in str(txt_in or "").split():
            cand = f"{cur_line} {tok}".strip()
            if cur_line and draw.textlength(cand, font=fnt) > max_tw:
                out_l.append(cur_line)
                cur_line = tok
                if len(out_l) >= max_lines:
                    break
            else:
                cur_line = cand
        if cur_line and len(out_l) < max_lines:
            out_l.append(cur_line)
        return out_l

    name_lines = _wrap_lines(_clean_text(person_name or "SUBJECT", 36).upper(), f_name, 2)
    cur_y = y0 + 50
    for ln in name_lines:
        draw.text((tx0, cur_y), ln, font=f_name, fill=(255, 255, 255, 255))
        cur_y += 28

    note_clean = _clean_text(context_note or "Mentioned in clip", 44)
    note_lines = _wrap_lines(note_clean, f_note, 2)
    cur_y = max(cur_y + 4, y0 + 114)
    for ln in note_lines:
        draw.text((tx0, cur_y), ln, font=f_note, fill=(210, 220, 235, 255))
        cur_y += 22

    canvas.save(out, "PNG")
    return out


def render_flashback_source_watermark_png(attribution: str, cache_dir: Path) -> Path:
    """Render a crisp bottom-right attribution pill ('SOURCE: <Publisher/Platform>') for flashback graphics."""
    raw_attr = re.sub(r"\s+", " ", str(attribution or "")).strip(" •|-:")
    if not raw_attr:
        raw_attr = "PUBLIC ARCHIVE"
    src_txt = f"SOURCE: {_clean_text(raw_attr, 26).upper()}"
    key = f"v1_fb_src_wm|{src_txt}"
    out = Path(cache_dir) / "receipts" / f"fb_wm_{abs(hash(key)) & 0xFFFFFFFF:08x}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0:
        return out

    w, h = 280, 38
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    f_wm = _load_font(15, bold=True)
    while int(draw.textlength(src_txt, font=f_wm)) > (w - 28):
        src_txt = src_txt[:-2].rstrip()
        if len(src_txt) <= 10:
            break
    tw = int(draw.textlength(src_txt, font=f_wm))
    pill_w = min(w - 4, tw + 24)
    x0 = w - pill_w - 2
    draw.rounded_rectangle([x0, 4, x0 + pill_w, h - 4], radius=10, fill=(10, 12, 20, 212), outline=(245, 196, 66, 175), width=2)
    draw.text((x0 + pill_w // 2, h // 2), src_txt, font=f_wm, fill=(246, 238, 214, 245), anchor="mm")
    canvas.save(out, "PNG")
    return out


def _is_boxy_cutout_alpha(png_path: Path) -> bool:
    """Return True if a sticker cutout PNG has opaque corners or boxy non-transparent silhouette."""
    try:
        with Image.open(png_path) as im:
            rgba = im.convert("RGBA")
            w, h = rgba.size
            if w < 32 or h < 32:
                return True
            alpha = np.array(rgba.getchannel("A"), dtype=np.uint8)
            corners = (alpha[2, 2], alpha[2, w - 3], alpha[h - 3, 2], alpha[h - 3, w - 3])
            if any(c > 24 for c in corners):
                return True
            opaque_ratio = float(np.count_nonzero(alpha > 40)) / float(max(1, alpha.size))
            return opaque_ratio > 0.80
    except Exception:
        return True


def render_floating_person_sticker_png(
    fg_rgba: Image.Image,
    person_name: str,
    out_path: Path,
    *,
    outline_px: int = 8,
    max_side: int = 360,
) -> Path:
    """Render a transparent white-outlined floating person sticker cutout + minimal floating name pill (zero rectangular box)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fg = fg_rgba.convert("RGBA")

    # Tightly trim transparent border around isolated person before scaling
    bbox = fg.getbbox()
    if bbox:
        fg = fg.crop(bbox)
    scale = min(max_side / max(1, fg.width), max_side / max(1, fg.height))
    nw = max(48, int(round(fg.width * scale)))
    nh = max(48, int(round(fg.height * scale)))
    fg = fg.resize((nw, nh), Image.Resampling.LANCZOS)

    stroke_px = max(4, min(12, int(outline_px or 8)))
    pad_x = stroke_px + 20
    pad_top = stroke_px + 14
    pad_bot = stroke_px + 34
    cw = nw + pad_x * 2
    ch = nh + pad_top + pad_bot
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    padded_fg = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    padded_fg.paste(fg, (pad_x, pad_top), fg)
    alpha_arr = np.array(padded_fg.getchannel("A"), dtype=np.uint8)
    solid_mask = (alpha_arr >= 108).astype(np.uint8) * 255
    ksize = 2 * stroke_px + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    dilated = cv2.dilate(solid_mask, kernel, iterations=1)
    dilated_smooth = cv2.GaussianBlur(dilated.astype(np.float32), (3, 3), 0.7)
    outline_alpha = np.maximum(
        np.clip(dilated_smooth * 1.15, 0, 255).astype(np.uint8),
        (dilated > 128).astype(np.uint8) * 255,
    )

    outline_arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    outline_arr[:, :, 0] = 255
    outline_arr[:, :, 1] = 255
    outline_arr[:, :, 2] = 255
    outline_arr[:, :, 3] = outline_alpha
    white_contour = Image.fromarray(outline_arr, mode="RGBA")

    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 155))
    shadow.putalpha(Image.fromarray((outline_alpha * 0.48).astype(np.uint8), mode="L"))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=7))
    canvas.alpha_composite(shadow, dest=(5, 7))
    canvas.alpha_composite(white_contour, dest=(0, 0))
    canvas.alpha_composite(padded_fg, dest=(0, 0))

    clean_name = _clean_text(person_name or "SUBJECT", 24).upper()
    f_name = _load_font(18, bold=True)
    draw = ImageDraw.Draw(canvas)
    tw = int(draw.textlength(clean_name, font=f_name))
    pill_w = min(cw - 16, tw + 26)
    pill_h = 28
    px0 = max(8, (cw - pill_w) // 2)
    py0 = ch - pill_h - 6
    draw.rounded_rectangle(
        [px0, py0, px0 + pill_w, py0 + pill_h],
        radius=14,
        fill=(10, 14, 22, 236),
        outline=(255, 255, 255, 195),
        width=1,
    )
    draw.text((px0 + pill_w // 2, py0 + pill_h // 2), clean_name, font=f_name, fill=(255, 214, 92, 255), anchor="mm")
    canvas.save(out, "PNG")
    return out


def render_flashback_source_watermark_png(attribution: str, cache_dir: Path) -> Path:
    """Render a crisp bottom-right attribution pill ('SOURCE: <Publisher/Platform>') for flashback graphics."""
    raw_attr = re.sub(r"\s+", " ", str(attribution or "")).strip(" •|-:")
    if not raw_attr:
        raw_attr = "PUBLIC ARCHIVE"
    src_txt = f"SOURCE: {_clean_text(raw_attr, 26).upper()}"
    key = f"v1_fb_src_wm|{src_txt}"
    out = Path(cache_dir) / "receipts" / f"fb_wm_{abs(hash(key)) & 0xFFFFFFFF:08x}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0:
        return out

    w, h = 280, 38
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    f_wm = _load_font(15, bold=True)
    while int(draw.textlength(src_txt, font=f_wm)) > (w - 28):
        src_txt = src_txt[:-2].rstrip()
        if len(src_txt) <= 10:
            break
    tw = int(draw.textlength(src_txt, font=f_wm))
    pill_w = min(w - 4, tw + 24)
    x0 = w - pill_w - 2
    draw.rounded_rectangle([x0, 4, x0 + pill_w, h - 4], radius=10, fill=(10, 12, 20, 212), outline=(245, 196, 66, 175), width=2)
    draw.text((x0 + pill_w // 2, h // 2), src_txt, font=f_wm, fill=(246, 238, 214, 245), anchor="mm")
    canvas.save(out, "PNG")
    return out


def build_verified_person_cutouts(
    person_requests: list[dict[str, Any]],
    *,
    work_dir: Path,
    source_video_id: str = "",
    api_key: str = "",
    search_fn: Callable[[str], list[dict[str, Any]]] | None = None,
    fetch_image_fn: Callable[[str, Path], Path | None] | None = None,
    verify_fn: Callable[[Path, str, str], dict[str, Any]] | None = None,
    verify_cutout_fn: Callable[[Path, str, str], dict[str, Any]] | None = None,
    segment_fn: Callable[[Image.Image], Image.Image | None] | None = None,
    max_cutouts: int = MAX_CUTOUTS_PER_EPISODE,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    strict_identity: bool = False,
    cookies_file: str | None = None,
    library_dir: Path | None = None,
    tilt_degrees: float = 0.0,
    v3_card: bool = False,
    fallback_photo_receipts: list[dict[str, Any]] | None = None,
    state_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch, Gemini-verify, segment foreground, Stage-2 cutout-verify, white-outline, and cache real SA public figure cutouts."""
    out_dir = Path(work_dir) / "person_cutouts"
    out_dir.mkdir(parents=True, exist_ok=True)
    lib_path = Path(library_dir) if library_dir is not None else None
    if lib_path is not None:
        lib_path.mkdir(parents=True, exist_ok=True)
    cutouts: list[dict[str, Any]] = []

    searcher = search_fn or (lambda q: _default_yt_search(q, cookies_file=cookies_file, limit=5))
    fetcher = fetch_image_fn or _default_fetch_image
    verifier = verify_fn or (
        lambda p, name, note: _default_verify_person_image(p, name, note, api_key=api_key)
    )
    cutout_verifier = verify_cutout_fn or (
        lambda p, name, note: _default_verify_cutout_identity(p, name, note, api_key=api_key)
    )
    segmenter = segment_fn or _isolate_person_foreground
    eff_min_conf = max(float(min_confidence or 0.0), 0.85) if strict_identity else float(min_confidence or 0.0)
    stage2_min_conf = 0.80 if strict_identity else float(min_confidence or 0.0)

    def _try_build_person_sticker(
        raw_img: Path,
        *,
        idx: int,
        c_tag: str,
        person: str,
        note: str,
        source_url: str,
        out_png: Path,
        slug: str,
        req: dict[str, Any],
        skip_stage1_verify: bool = False,
    ) -> dict[str, Any] | None:
        detections: list[tuple[tuple[float, float, float, float], float]] = []
        if strict_identity:
            try:
                import klippingsa_web_receipts as web_mod

                if web_mod.is_ambiguous_sa_nickname_query(person):
                    print(f"[cutout_dbg] person={person!r} drop=ambiguous_single_nickname", flush=True)
                    return None
            except Exception:
                pass
            try:
                with Image.open(raw_img) as det_im:
                    detections = _detect_all(det_im.convert("RGB"), (0.0, 0.0, 1.0, 1.0))
                    detections.sort(key=lambda item: float(item[1]), reverse=True)
            except Exception:
                detections = []
            if not detections or len(detections) > 2:
                print(f"[cutout_dbg] person={person!r} tag={c_tag} drop=faces:{len(detections)}", flush=True)
                return None

        conf = eff_min_conf
        if not skip_stage1_verify:
            verdict = verifier(Path(raw_img), person, note) or {}
            is_match = bool(verdict.get("verified_match", False))
            try:
                conf = float(verdict.get("confidence", 0.0) or 0.0)
            except Exception:
                conf = 0.0
            print(f"[cutout_dbg] person={person!r} tag={c_tag} faces={len(detections)} s1_match={is_match} s1_conf={conf:.2f}", flush=True)
            if not (is_match and conf >= eff_min_conf):
                return None

        fg = None
        final_conf = conf
        s2_info = ""
        if strict_identity:
            try:
                with Image.open(raw_img) as im:
                    src_rgb = im.copy()
            except Exception:
                return None
            for f_idx, (face_box, _) in enumerate(detections[:2]):
                cand_fg = (
                    segment_fn(src_rgb.copy())
                    if segment_fn is not None
                    else _isolate_person_foreground(src_rgb.copy(), target_box=face_box)
                )
                if cand_fg is None:
                    continue
                audit_jpg = _preview_cutout_jpeg(cand_fg, out_dir / f"audit_{idx}_{c_tag}_{f_idx}.jpg")
                v2 = cutout_verifier(audit_jpg, person, note) or {}
                v2_match = bool(v2.get("verified_match", False))
                try:
                    v2_conf = float(v2.get("confidence", 0.0) or 0.0)
                except Exception:
                    v2_conf = 0.0
                s2_info = f" s2_match={v2_match} s2_conf={v2_conf:.2f}"
                eff_s2_min = min(stage2_min_conf, 0.72) if (not skip_stage1_verify and conf >= 0.90) else stage2_min_conf
                if v2_match and v2_conf >= eff_s2_min:
                    fg = cand_fg
                    final_conf = min(conf, v2_conf)
                    break
        else:
            try:
                with Image.open(raw_img) as im:
                    fg = segmenter(im.copy())
            except Exception:
                fg = None
        print(f"[cutout_dbg] person={person!r} tag={c_tag} fg_ok={fg is not None}{s2_info} final_conf={final_conf:.2f}", flush=True)
        if fg is None:
            return None

        if v3_card:
            render_floating_person_sticker_png(fg, person, out_png)
        else:
            outlined = _apply_subject_sticker_outline(
                fg,
                max_side=340,
                outline_px=9,
                outline_rgba=(255, 255, 255, 255),
            )
            if tilt_degrees:
                angle = -abs(float(tilt_degrees)) if (idx % 2 == 0) else abs(float(tilt_degrees))
                outlined = outlined.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
            outlined.save(out_png, "PNG")
        if lib_path is not None:
            try:
                (lib_path / f"{slug}.png").write_bytes(out_png.read_bytes())
            except OSError:
                pass
        return {
            "trigger_time_s": float(req["trigger_time_s"]),
            "duration_s": max(2.6, min(4.0, float(req.get("duration_s", 3.2) or 3.2))),
            "person_name": person,
            "cutout_path": str(out_png),
            "confidence": round(final_conf, 3),
            "source_url": source_url,
            "sha256": _sha256_file(out_png),
            "verified_person": True,
        }

    for idx, req in enumerate(person_requests or []):
        if len(cutouts) >= max_cutouts:
            break
        person = _clean_text(req.get("person_name", ""), 48)
        show_ctx = _clean_text(req.get("show_context") or req.get("context_note") or "", 40)
        raw_q = str(req.get("search_query") or "").strip()
        if raw_q:
            query = _qualify_sa_search_query(raw_q, show_context=show_ctx) if search_fn is None else raw_q
        else:
            query = _qualify_sa_search_query(person, show_context=show_ctx or "South Africa podcast")
        if not person:
            continue
        slug = re.sub(r"[^a-z0-9]+", "_", person.lower()).strip("_") or f"person_{idx}"
        out_png = out_dir / f"{slug}_{idx}.png"
        note = str(req.get("context_note") or "")
        person_toks = set(_person_distinctive_tokens(person))

        # 1. Fast-path: reuse previously verified non-boxy cutout from persistent SA figure library
        if lib_path is not None:
            cached_png = lib_path / f"{slug}.png"
            if cached_png.is_file() and cached_png.stat().st_size > 256 and not _is_boxy_cutout_alpha(cached_png):
                out_png.write_bytes(cached_png.read_bytes())
                cutouts.append(
                    {
                        "trigger_time_s": float(req["trigger_time_s"]),
                        "duration_s": max(2.6, min(4.0, float(req.get("duration_s", 3.2) or 3.2))),
                        "person_name": person,
                        "cutout_path": str(out_png),
                        "confidence": 0.95,
                        "source_url": "library_cache",
                        "sha256": _sha256_file(out_png),
                        "verified_person": True,
                    }
                )
                continue

        built_row: dict[str, Any] | None = None

        # 2. Reuse matching already-verified is_person photo receipt before hitting search
        for fb_idx, vr in enumerate(fallback_photo_receipts or []):
            if not isinstance(vr, dict) or vr.get("is_person") is False:
                continue
            raw_ph = str(vr.get("raw_photo_path") or "").strip()
            if not raw_ph or not Path(raw_ph).is_file():
                continue
            vr_toks = set(_person_distinctive_tokens(str(vr.get("display_label") or "")))
            if not (person_toks and (person_toks & vr_toks)):
                continue
            built_row = _try_build_person_sticker(
                Path(raw_ph),
                idx=idx,
                c_tag=f"fb_{fb_idx}",
                person=person,
                note=note,
                source_url=str(vr.get("source_url") or raw_ph),
                out_png=out_png,
                slug=slug,
                req=req,
                skip_stage1_verify=True,
            )
            if built_row is not None:
                break

        # 3. Search YouTube thumbnails / injected searcher
        if built_row is None:
            candidates = searcher(query) or []
            if not candidates and search_fn is None and "podcast" not in query.lower():
                candidates = searcher(f"{person} South Africa podcast interview") or []
            elif not candidates and "interview" not in query.lower():
                candidates = searcher(f"{person} interview") or []
            for c_idx, cand in enumerate(candidates[:4]):
                cid = str(cand.get("id") or "").strip()
                if cid and source_video_id and cid == source_video_id:
                    continue
                if strict_identity and not _candidate_matches_person(cand, person):
                    continue
                cand_m_blob = f"{cand.get('title') or ''} {cand.get('channel') or ''} {cand.get('thumbnail_url') or ''}"
                if _find_learned_mismatch_hit(cand_m_blob, person, ctx_text=note, state_dir=state_dir):
                    print(f"[cutout_dbg] person={person!r} c_idx={c_idx} drop=learned_entity_mismatch", flush=True)
                    continue
                thumb_url = str(cand.get("thumbnail_url") or "").strip()
                raw_img = fetcher(thumb_url, out_dir / f"raw_{idx}_{c_idx}.jpg")
                if raw_img is None or not Path(raw_img).exists():
                    continue
                built_row = _try_build_person_sticker(
                    Path(raw_img),
                    idx=idx,
                    c_tag=str(c_idx),
                    person=person,
                    note=note,
                    source_url=thumb_url,
                    out_png=out_png,
                    slug=slug,
                    req=req,
                )
                if built_row is not None:
                    break

        # 4. Web & Wikipedia photo fallback when search_fn is not injected
        if built_row is None and search_fn is None:
            web_photos: list[str] = []
            seen_wurls: set[str] = set()
            try:
                import klippingsa_web_receipts as web_mod

                if not web_mod.is_ambiguous_sa_nickname_query(person):
                    for wp in web_mod.search_wikipedia_entity_photos(person, max_items=3, context_text=note, expected_entity=person) or []:
                        wp_blob = f"{wp.get('article_title') or ''} {wp.get('extract') or ''} {wp.get('url') or ''}"
                        if _find_learned_mismatch_hit(wp_blob, person, ctx_text=note, state_dir=state_dir):
                            continue
                        u = str(wp.get("url") or "").strip()
                        if u and u not in seen_wurls:
                            seen_wurls.add(u)
                            web_photos.append(u)
                bundle = web_mod.discover_sa_web_sources(
                    {
                        "display_label": person,
                        "search_query": f"{person} South Africa",
                        "alt_search_query": f"{person} {show_ctx or 'podcast'} South Africa".strip(),
                        "show_context": show_ctx,
                        "claim_summary": note or f"{person} South Africa podcast appearance",
                    },
                    api_key=api_key,
                    max_articles=4,
                )
                for ph in (bundle or {}).get("photo_urls") or []:
                    ph_blob = f"{ph.get('article_title') or ''} {ph.get('alt') or ''} {ph.get('url') or ''}"
                    if _find_learned_mismatch_hit(ph_blob, person, ctx_text=note, state_dir=state_dir):
                        continue
                    u = str(ph.get("url") or "").strip()
                    if u and u not in seen_wurls:
                        seen_wurls.add(u)
                        web_photos.append(u)
            except Exception:
                web_photos = []
            for w_idx, wurl in enumerate(web_photos[:6]):
                raw_wimg = fetcher(wurl, out_dir / f"raw_{idx}_web_{w_idx}.jpg")
                if raw_wimg is None or not Path(raw_wimg).exists():
                    continue
                built_row = _try_build_person_sticker(
                    Path(raw_wimg),
                    idx=idx,
                    c_tag=f"w{w_idx}",
                    person=person,
                    note=note,
                    source_url=wurl,
                    out_png=out_png,
                    slug=slug,
                    req=req,
                )
                if built_row is not None:
                    break

        if built_row is not None:
            cutouts.append(built_row)

    return cutouts


def build_editorial_brief(
    *,
    receipts: list[dict[str, Any]],
    cutouts: list[dict[str, Any]],
    shock_moments: list[dict[str, Any]],
    social_cards: list[dict[str, Any]] | None = None,
    source_title: str = "",
    source_channel: str = "",
    v3_features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build structured Editorial Intent Brief passed into Gemini AV Reviewer."""
    brief = {
        "upgrade_version": "v3_masterclass_1080p" if v3_features else "v2_receipts_1080p",
        "intent": (
            "Match or beat Clipped SA broadcast pop-culture, streamer, celebrity, YouTuber, and podcast drama polish in crisp 1080p: "
            "(1) native source fps + emphasis multi-cam punch-in zooms (zero jitter), "
            "(2) full-frame movie-tinted flashback cutaway receipts (X/TikTok/IG/FB/YouTube + Ken Burns photo flashbacks) labeled with 'When ...' gossip headlines that dissolve cleanly back into the main show, "
            "(3) strict Stage-2 verified transparent white-outlined floating SA public figure sticker cutouts (no dark boxes) when explicitly named, "
            "(4) verified dark-mode Tweet Receipt cards & rare delicate audience contradiction cards when fans refute a claim, "
            "(5) silky cubic ease-out/ease-in + alpha crossfade transitions, readable active-word 16:9 subtitles, ambient tension bed, "
            "(6) restrained dramatic bass drops with micro impact shake (max 1-2 per episode) + bright Face-Pop thumbnail."
        ),
        "source_title": _clean_text(source_title, 100),
        "source_channel": _clean_text(source_channel, 50),
        "verified_receipt_count": len(receipts),
        "verified_receipts": [
            {
                "label": r.get("display_label"),
                "source_channel": r.get("source_channel"),
                "media_type": r.get("media_type", "youtube_video"),
                "confidence": r.get("confidence"),
            }
            for r in receipts
        ],
        "verified_cutout_count": len(cutouts),
        "verified_cutouts": [
            {"person": c.get("person_name"), "confidence": c.get("confidence")}
            for c in cutouts
        ],
        "verified_social_card_count": len(social_cards or []),
        "verified_social_cards": [
            {
                "card_kind": s.get("card_kind"),
                "platform": s.get("platform"),
                "author": s.get("author"),
            }
            for s in (social_cards or [])
        ],
        "bass_drop_count": len(shock_moments),
    }
    if v3_features:
        brief["v3_features"] = v3_features
    return brief
