"""Small ASS sidecar writer for grounded KlippingSA story renders.

The module emits role attribution labels and (for an intact short source clip)
word-synchronous captions. It never renders evidence quotes, claims, images, or
insets. Word captions require non-estimated aligned word timestamps.
"""
from __future__ import annotations

import difflib
import math
import os
import re
from pathlib import Path
from typing import Any
from klippingsa_story_paths import Storage

DEFAULT_ACCENT = "&H0000D7FF&"  # ASS AABBGGRR: warm yellow.
_TRAILING_CONNECTORS = frozenset({
    "a", "an", "and", "as", "at", "be", "because", "but", "for", "from", "going", "if",
    "in", "into", "it's", "need", "of", "on", "or", "so", "that", "the", "they're", "to",
    "trying", "want", "we're", "which", "will", "with", "would", "you're",
})
_TERMINAL_PUNCT_RE = re.compile(r"""[.!?]['"”’)]*$""")
_CLAUSE_PUNCT_RE = re.compile(r"""[,;:]['"”’)]*$""")
_PURE_LAUGH_RE = re.compile(r"^(?:ha|he|ho){1,4}[!.?,…]*$", re.I)
_COMMON_STOPWORDS_LOCK = frozenset({
    "the", "that", "this", "with", "from", "have", "what", "where", "there", "their",
    "about", "would", "could", "should", "really", "people", "brother", "because",
    "before", "money", "blesser", "blessers", "someone", "something",
})


def _phonetic_norm(txt: str) -> str:
    s = re.sub(r"[^a-z]", "", txt.casefold())
    s = re.sub(r"([a-z])\1+", r"\1", s)
    return s.replace("k", "g").replace("c", "g").replace("ts", "s").replace("dz", "s").replace("z", "s")


def _apply_term_locks_to_word(word: str, term_locks: list[str]) -> str:
    if not term_locks or not word:
        return word
    m = re.match(r"^([^A-Za-z0-9]*)([A-Za-z0-9'-]+)([^A-Za-z0-9]*)$", word)
    if not m:
        return word
    pre, core, post = m.groups()
    core_low = re.sub(r"[^a-z]", "", core.casefold())
    if len(core_low) < 5 or core_low in _COMMON_STOPWORDS_LOCK:
        return word
    core_ph = _phonetic_norm(core_low)
    for raw_canon in term_locks:
        canon = str(raw_canon or "").strip()
        canon_low = re.sub(r"[^a-z]", "", canon.casefold())
        if len(canon_low) < 5:
            continue
        canon_ph = _phonetic_norm(canon_low)
        if core_low == canon_low:
            rep = canon[:1].upper() + canon[1:] if (canon.islower() and core[:1].isupper()) else canon
            return f"{pre}{rep}{post}"
        if not canon_low.endswith("s") and core_low == canon_low + "s":
            base_rep = canon[:1].upper() + canon[1:] if (canon.islower() and core[:1].isupper()) else canon
            return f"{pre}{base_rep}s{post}"
        if core_low.endswith("s") and not canon_low.endswith("s"):
            ratio_pl = max(
                difflib.SequenceMatcher(None, core_low, canon_low + "s").ratio(),
                difflib.SequenceMatcher(None, core_ph, canon_ph + "s").ratio(),
            )
            if ratio_pl >= 0.72:
                base_rep = canon[:1].upper() + canon[1:] if (canon.islower() and core[:1].isupper()) else canon
                return f"{pre}{base_rep}s{post}"
        ratio_sg = max(
            difflib.SequenceMatcher(None, core_low, canon_low).ratio(),
            difflib.SequenceMatcher(None, core_ph, canon_ph).ratio(),
        )
        if ratio_sg >= 0.72:
            rep = canon[:1].upper() + canon[1:] if (canon.islower() and core[:1].isupper()) else canon
            return f"{pre}{rep}{post}"
    return word


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _safe_text(value: Any, limit: int = 110) -> str:
    text = str(value or "")
    text = text.replace("\\", "／").replace("{", "(").replace("}", ")")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _time(seconds: float) -> str:
    centiseconds = max(0, int(round(seconds * 100)))
    hours, centiseconds = divmod(centiseconds, 360000)
    minutes, centiseconds = divmod(centiseconds, 6000)
    secs, centiseconds = divmod(centiseconds, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centiseconds:02d}"


def _role_label(segment: dict[str, Any]) -> str | None:
    if segment.get("suppress_display_label") is True:
        return None
    display_label = segment.get("display_label")
    if isinstance(display_label, str) and display_label.strip():
        # This is a reviewed editorial attribution label, never a source quote.
        return _safe_text(display_label, 100)
    role = str(segment.get("story_role", segment.get("role", ""))).casefold().replace("-", "_")
    beat_key = str(segment.get("beat_type", "story beat")).casefold()
    beat = _safe_text(beat_key, 36).title()
    attribution = _safe_text(segment.get("evidence_attribution") or segment.get("attribution") or
                             segment.get("source_label") or segment.get("speaker"), 60)
    truth = str(segment.get("truth_status") or "").casefold()
    narration = str(segment.get("audio_mode") or "").casefold() == "narration" or bool(segment.get("narration_path"))
    if role in {"allegation", "source_allegation", "claim"} or "alleg" in role:
        return f"Source allegation — {attribution or 'speaker not verified'}"
    if role in {"response", "official_response", "reply"} or "response" in role:
        return f"Response quoted by {attribution or 'source speaker'}"
    if truth in {"unknown", "unverified", "uncorroborated", "not_established"}:
        if beat_key == "receipt":
            return f"Source allegation — {attribution or 'source speaker (unverified)'}"
        if beat_key == "resolution":
            return f"Response quoted by {attribution or 'source speaker'}"
        if narration:
            return f"Narration — {beat} · unverified, attributed to {attribution or 'source speaker'}"
        return f"Source clip — unverified claim attributed to {attribution or 'source speaker'}"
    if narration:
        return f"Narration — {beat}"
    return f"Source clip — {attribution or _safe_text(segment.get('source_id') or 'source speaker', 60)} · {beat}"


def _project_segments(project: dict[str, Any]) -> tuple[list[tuple[dict[str, Any], float, float]], list[str]]:
    result: list[tuple[dict[str, Any], float, float]] = []
    issues: list[str] = []
    cursor = 0.0
    segments = project.get("segments")
    if not isinstance(segments, list):
        return [], ["project segments are missing"]
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            issues.append(f"segment {index} is not an object")
            continue
        explicit_start = _num(segment.get("output_start", segment.get("timeline_start")))
        explicit_end = _num(segment.get("output_end", segment.get("timeline_end")))
        src_start = _num(segment.get("source_start"))
        src_end = _num(segment.get("source_end"))
        duration = _num(segment.get("duration"))
        if duration is None and src_start is not None and src_end is not None and src_end > src_start:
            duration = src_end - src_start
        start = explicit_start if explicit_start is not None else cursor
        end = explicit_end if explicit_end is not None else (start + duration if duration is not None else None)
        if start < 0 or end is None or not math.isfinite(end) or end <= start:
            issues.append(f"segment {segment.get('id', index)} has invalid output timing")
            continue
        result.append((segment, start, end))
        cursor = end
    return result, issues


def _aligned_words(segment: dict[str, Any], src_start: float, src_end: float,
                   output_start: float, output_end: float) -> tuple[list[dict[str, Any]], str | None]:
    diagnostics = segment.get("cut_diagnostics")
    if not isinstance(diagnostics, dict) or diagnostics.get("quality") != "word_aligned":
        return [], "short captions require word_aligned cut diagnostics"
    raw_words = segment.get("cut_words")
    if not isinstance(raw_words, list) or not raw_words:
        return [], "short captions require source-aligned cut_words"
    words = []
    term_locks = [str(t).strip() for t in (segment.get("term_locks") or []) if str(t).strip()]
    for raw in raw_words:
        if not isinstance(raw, dict) or raw.get("estimated") is True:
            return [], "short captions reject estimated word alignment"
        word = _safe_text(raw.get("text", raw.get("word", "")), 45)
        word = re.sub(r"(?<!\.)\.\.(?!\.)", ".", word)
        if term_locks:
            word = _apply_term_locks_to_word(word, term_locks)
        if words and words[-1]["text"].endswith(",") and word in {"Sort", "Wait", "Stop", "Look"}:
            word = word.lower()
        start = _num(raw.get("start", raw.get("start_s")))
        end = _num(raw.get("end", raw.get("end_s")))
        if not word or start is None or end is None or end <= start:
            return [], "short caption word has invalid text or source timestamps"
        if start < src_start - 0.03 or end > src_end + 0.03:
            return [], "short caption word falls outside the intact source clip"
        out_start = output_start + max(0.0, start - src_start)
        out_end = output_start + min(src_end - src_start, end - src_start)
        if out_end > output_end + 0.03 or out_end <= out_start:
            return [], "short caption word falls outside output clip timing"
        if (
            word.startswith("-")
            and not word.startswith("--")
            and len(word) > 1
            and words
            and (out_start - float(words[-1]["end"])) <= 0.25
        ):
            words[-1]["text"] = words[-1]["text"].rstrip() + word
            words[-1]["end"] = max(float(words[-1]["end"]), out_end)
            continue
        words.append({"text": word, "start": out_start, "end": out_end})
    words.sort(key=lambda word: (word["start"], word["end"]))
    for rule in segment.get("caption_aliases") or []:
        before = _safe_text(rule.get("asr"), 24).casefold().split()
        after = _safe_text(rule.get("display"), 24)
        following = _safe_text(rule.get("next"), 24)
        if not before or not after or not following:
            continue
        size = len(before)
        position = _num(rule.get("source_start"))
        for index in range(len(words) - size):
            phrase = words[index:index + size]
            absolute_start = src_start + phrase[0]["start"] - output_start
            if (position is not None and abs(absolute_start - position) > .05):
                continue
            if ([word["text"].casefold() for word in phrase] == before
                    and words[index + size]["text"].strip(".,!?").casefold() == following.casefold()):
                words[index:index + size] = [{"text": after, "start": phrase[0]["start"], "end": phrase[-1]["end"]}]
                break
    if any(words[i]["start"] < words[i - 1]["start"] for i in range(1, len(words))):
        return [], "short source words are not time ordered"
    return words, None


def _word_groups(words: list[dict[str, Any]], max_words: int = 5, max_chars: int = 34,
                 *, smart: bool = False) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    chars = 0
    if not smart:
        for word in words:
            gap = word["start"] - current[-1]["end"] if current else 0.0
            span = word["end"] - current[0]["start"] if current else 0.0
            if current and (len(current) >= max_words or chars + len(word["text"]) + 1 > max_chars or gap > 0.45 or span > 3.2):
                groups.append(current)
                current, chars = [], 0
            current.append(word)
            chars += len(word["text"]) + (1 if len(current) > 1 else 0)
        if current:
            groups.append(current)
        return groups

    effective_max_words = min(max_words, 4)
    for word in words:
        word_text = word["text"]
        if current:
            gap = word["start"] - current[-1]["end"]
            span = word["end"] - current[0]["start"]
            prev_text = current[-1]["text"].strip()
            hard_break = (
                gap > 0.45
                or span > 3.2
                or word.get("_span_idx") != current[-1].get("_span_idx")
                or bool(_TERMINAL_PUNCT_RE.search(prev_text))
                or (len(current) >= 2 and bool(_CLAUSE_PUNCT_RE.search(prev_text)))
            )
            if hard_break:
                groups.append(current)
                current, chars = [], 0
            elif len(current) >= effective_max_words or chars + len(word_text) + 1 > max_chars:
                last_token = prev_text.strip(".,!?;:\"'”’").casefold()
                if len(current) >= 2 and last_token in _TRAILING_CONNECTORS:
                    carry = current.pop()
                    groups.append(current)
                    if len(carry["text"]) + 1 + len(word_text) <= max_chars:
                        current = [carry]
                        chars = len(carry["text"])
                    else:
                        groups.append([carry])
                        current, chars = [], 0
                else:
                    groups.append(current)
                    current, chars = [], 0
        current.append(word)
        chars += len(word_text) + (1 if len(current) > 1 else 0)
    if current:
        groups.append(current)
    merged: list[list[dict[str, Any]]] = []
    for group in groups:
        if (
            len(group) == 1
            and merged
            and group[0].get("_span_idx") == merged[-1][-1].get("_span_idx")
            and not _TERMINAL_PUNCT_RE.search(merged[-1][-1]["text"].strip())
        ):
            word = group[0]
            prev = merged[-1]
            gap = word["start"] - prev[-1]["end"]
            text = word["text"].strip()
            combined_chars = sum(len(w["text"]) for w in prev) + len(prev) + len(text)
            if (
                gap <= 0.35
                and len(text) <= 7
                and len(prev) <= effective_max_words
                and combined_chars <= max_chars + 6
            ):
                prev.append(word)
                continue
        merged.append(group)
    filtered = [
        g for g in merged
        if not (len(g) == 1 and _PURE_LAUGH_RE.fullmatch(g[0]["text"].strip()))
    ]
    if not filtered:
        filtered = merged

    def _group_chars(grp: list[dict[str, Any]]) -> int:
        return sum(len(w["text"]) for w in grp) + max(0, len(grp) - 1)

    smoothed: list[list[dict[str, Any]]] = []
    idx = 0
    while idx < len(filtered):
        grp = filtered[idx]
        if len(grp) <= 2:
            dur = float(grp[-1]["end"]) - float(grp[0]["start"])
            grp_chars = _group_chars(grp)
            short_enough = (len(grp) == 1 and len(grp[0]["text"].strip()) <= 8 and dur <= 0.50) or (
                len(grp) == 2 and dur <= 0.85 and grp_chars <= 16
            )
            if short_enough:
                if smoothed:
                    prev = smoothed[-1]
                    prev_gap = float(grp[0]["start"]) - float(prev[-1]["end"])
                    if (
                        len(prev) <= 3
                        and grp[0].get("_span_idx") == prev[-1].get("_span_idx")
                        and (not _TERMINAL_PUNCT_RE.search(prev[-1]["text"].strip()) or bool(_TERMINAL_PUNCT_RE.search(grp[-1]["text"].strip())))
                        and prev_gap <= 0.32
                        and len(prev) + len(grp) <= 5
                        and _group_chars(prev) + 1 + grp_chars <= max_chars + 4
                    ):
                        prev.extend(grp)
                        idx += 1
                        continue
                if idx + 1 < len(filtered):
                    nxt = filtered[idx + 1]
                    nxt_gap = float(nxt[0]["start"]) - float(grp[-1]["end"])
                    if (
                        len(nxt) <= 3
                        and nxt[0].get("_span_idx") == grp[-1].get("_span_idx")
                        and nxt_gap <= 0.32
                        and len(nxt) + len(grp) <= 5
                        and grp_chars + 1 + _group_chars(nxt) <= max_chars + 4
                    ):
                        smoothed.append([*grp, *nxt])
                        idx += 2
                        continue
        smoothed.append(grp)
        idx += 1
    return smoothed


_LOWER_I_RE = re.compile(r"(?<![A-Za-z0-9'])i(?=(?:'(?:m|ve|d|ll))?(?![A-Za-z0-9']))")
_WORD_PUNCT_RE = re.compile(r"^([^A-Za-z0-9']*)([A-Za-z0-9']+)([^A-Za-z0-9']*)$")
_AIRFRYER_RE = re.compile(r"\b([Aa])irfryer(s?)\b", re.I)


def _normalize_caption_pronoun(text: Any) -> str:
    return _LOWER_I_RE.sub("I", str(text))


def _normalize_caption_compounds(text: Any) -> str:
    return _AIRFRYER_RE.sub(lambda m: f"{'A' if m.group(1).isupper() else 'a'}ir fryer{m.group(2)}", str(text))


def _remap_jump_cut_time(t: float, keep_spans: list[tuple[float, float]] | list[list[float]]) -> float:
    """Map a segment-relative timestamp through kept spans into the tightened timeline."""
    cursor = 0.0
    for span in keep_spans:
        s, e = float(span[0]), float(span[1])
        if t <= s:
            return round(cursor, 4)
        if t <= e:
            return round(cursor + (t - s), 4)
        cursor += e - s
    return round(cursor, 4)


_EXTRA_EXPLICIT_PROFANITY_STEMS = (
    "fuck", "shit", "bitch", "bullshit", "motherfuck", "asshole", "dickhead", "fokken", "poes", "naai", "kak",
)


def _mask_caption_profanity(text: str, extra_terms: tuple[str, ...] = ()) -> str:
    """Mask profanity words in caption lines when profanity audio dips are active."""
    from klippingsa_audio_dips import DEFAULT_TERMS

    terms = DEFAULT_TERMS | set(_EXTRA_EXPLICIT_PROFANITY_STEMS) | {str(term).casefold() for term in extra_terms}
    match = _WORD_PUNCT_RE.match(str(text))
    if not match:
        return str(text)
    lead, core, trail = match.groups()
    low = core.casefold()
    alpha = re.sub(r"[^a-z]", "", low)
    matched = low in terms or alpha in terms
    if not matched:
        suffixes = {"s", "es", "ed", "ing", "er", "ers", "y", "z", "in", "a", "as", "az"}
        for cand in (low, alpha):
            if not cand:
                continue
            for term in terms:
                if len(term) >= 4 and (cand.startswith(term) and (cand[len(term):] in suffixes or term in _EXTRA_EXPLICIT_PROFANITY_STEMS)):
                    matched = True
                    break
            if matched:
                break
    if not matched:
        return str(text)
    return f"{lead}{core[0]}{'*' * max(3, len(core) - 1)}{trail}"


def _mask_caption_slurs(text: str) -> str:
    """Mask hate/racial slurs consistently across the entire caption timeline."""
    from klippingsa_audio_dips import ALWAYS_DIP_SLURS

    match = _WORD_PUNCT_RE.match(str(text))
    if not match:
        return str(text)
    lead, core, trail = match.groups()
    low = core.casefold()
    alpha = re.sub(r"[^a-z]", "", low)
    if low in ALWAYS_DIP_SLURS or alpha in ALWAYS_DIP_SLURS:
        return f"{lead}{core[0]}{'*' * max(3, len(core) - 1)}{trail}"
    return str(text)


def _caption_group_text(group: list[dict[str, Any]], active: int | None = None,
                        accent: str = DEFAULT_ACCENT, *,
                        mask_profanity: bool = False,
                        mask_slurs: bool = False,
                        extra_dip_terms: tuple[str, ...] = (),
                        viral_style: bool = False) -> str:
    """Render readable group text, accenting only the currently spoken word."""
    words = []
    plain_words = []
    for index, word in enumerate(group):
        text = _normalize_caption_compounds(_normalize_caption_pronoun(word["text"]))
        if mask_profanity:
            text = _mask_caption_profanity(text, extra_dip_terms)
        elif mask_slurs:
            text = _mask_caption_slurs(text)
        if viral_style:
            text = text.upper()
        plain_words.append(text)
        if index == active:
            if viral_style:
                text = f"{{\\1c{accent}\\fscx108\\fscy108}}{text}{{\\1c&H00FFFFFF&\\fscx100\\fscy100}}"
            else:
                text = f"{{\\1c{accent}}}{text}{{\\1c&H00FFFFFF&}}"
        words.append(text)
    if viral_style and len(words) >= 2 and len(" ".join(plain_words)) > 16:
        best_split = None
        best_diff = 10**9
        for idx in range(1, len(plain_words)):
            left_len = len(" ".join(plain_words[:idx]))
            right_len = len(" ".join(plain_words[idx:]))
            if left_len <= 16 and right_len <= 16:
                diff = abs(left_len - right_len)
                if diff < best_diff:
                    best_diff = diff
                    best_split = idx
        if best_split is None:
            best_split = max(1, len(words) // 2)
        joined = f"{' '.join(words[:best_split])}\\N{' '.join(words[best_split:])}"
        return re.sub(r"\s+-([A-Za-z0-9])", r"-\1", joined)
    return re.sub(r"\s+-([A-Za-z0-9])", r"-\1", " ".join(words))


def _caption_events(group: list[dict[str, Any]], *, width: int, height: int,
                    accent: str, anchor: tuple[int, int] | None = None,
                    mask_profanity: bool = False,
                    mask_slurs: bool = False,
                    extra_dip_terms: tuple[str, ...] = (),
                    viral_style: bool = False) -> list[tuple[float, float, str]]:
    """Emit exact word intervals and unaccented events for source pauses."""
    if not group:
        return []
    x,y=anchor or (width//2,int(height*.70))
    prefix = f"{{\\an2\\pos({x},{y})}}"
    result: list[tuple[float, float, str]] = []
    for index, word in enumerate(group):
        w_start = float(word["start"])
        w_alpha_len = len(re.sub(r"[^A-Za-z0-9]", "", str(word.get("text") or "")))
        max_w_dur = 0.72 if w_alpha_len <= 5 else 1.05
        if index == len(group) - 1:
            max_w_dur = min(max_w_dur, 0.68 if w_alpha_len <= 5 else 0.95)
        w_end = min(float(word["end"]), w_start + max_w_dur)
        if index + 1 < len(group):
            w_end = min(w_end, float(group[index + 1]["start"]))
        w_end = max(w_start + 0.04, w_end)
        if index:
            prev_start = float(group[index - 1]["start"])
            prev_alpha_len = len(re.sub(r"[^A-Za-z0-9]", "", str(group[index - 1].get("text") or "")))
            prev_max_dur = 0.72 if prev_alpha_len <= 5 else 1.05
            prev_end = min(float(group[index - 1]["end"]), prev_start + prev_max_dur, w_start)
            if w_start > prev_end + 0.005 and (w_start - prev_end) <= 0.45:
                result.append((prev_end, w_start, prefix + _caption_group_text(
                    group, mask_profanity=mask_profanity, mask_slurs=mask_slurs, extra_dip_terms=extra_dip_terms, viral_style=viral_style)))
        result.append((w_start, w_end, prefix + _caption_group_text(
            group, index, accent, mask_profanity=mask_profanity, mask_slurs=mask_slurs, extra_dip_terms=extra_dip_terms, viral_style=viral_style)))
    return result


def _wrap_headline(text: Any, max_line: int = 26, max_total: int = 56) -> str:
    """Wrap a short context hook banner cleanly onto at most two balanced whole-word lines."""
    cleaned = _safe_text(text, 110)
    if len(cleaned) > max_total:
        words_raw = cleaned.split()
        trimmed: list[str] = []
        for word in words_raw:
            candidate = " ".join([*trimmed, word])
            if trimmed and len(candidate) > max_total:
                break
            trimmed.append(word)
        cleaned = " ".join(trimmed) if len(" ".join(trimmed)) <= max_total else cleaned[:max_total].rstrip()
    if not cleaned or len(cleaned) <= max_line:
        return cleaned
    words = cleaned.split()
    best_split = None
    best_diff = 10**9
    for idx in range(1, len(words)):
        left = " ".join(words[:idx])
        right = " ".join(words[idx:])
        if len(left) <= max_line and len(right) <= max_line:
            diff = abs(len(left) - len(right))
            if diff < best_diff:
                best_diff = diff
                best_split = f"{left}\\N{right}"
    if best_split:
        return best_split
    line1: list[str] = []
    for word in words:
        if line1 and len(" ".join([*line1, word])) > max_line:
            break
        line1.append(word)
    rest = words[len(line1):]
    return f"{' '.join(line1)}\\N{' '.join(rest)}" if rest else " ".join(line1)


def _ass_header(width: int, height: int, accent: str, profile: dict | None = None,
                *, smart: bool = False, long_subs: bool = False) -> str:
    viral_style = smart and os.environ.get("SA_BOT_KLIPPINGSA_VIRAL_CAPTION_STYLE") == "1"
    margin_x = (
        max(64, int(width * 0.10))
        if long_subs
        else (max(54, int(width * 0.09)) if viral_style else max(24, int(width * 0.07)))
    )
    top_margin = max(28, int(height * 0.09))
    bottom_margin = max(44, int(height * 0.075)) if long_subs else max(44, int(height * 0.29))
    caption_size = max(24, int(height * 0.032))
    if long_subs:
        try:
            prof_sz = int((profile or {}).get("font_size") or 0)
        except (TypeError, ValueError):
            prof_sz = 0
        caption_size = max(72, min(int(height * 0.085), prof_sz or int(height * 0.068)))
    elif profile:
        if viral_style:
            caption_size = max(76, int(height * 0.048))
        else:
            caption_size = (
                min(int(profile['font_size']), max(44, int(height * 0.033)))
                if smart else int(profile['font_size'])
            )
    bold = -1 if (profile or long_subs) else 0
    if long_subs:
        border_style = 1
        outline = '&H00000000&'
        back_colour = '&H90000000&'
        border = 8
        shadow = 4
    elif profile and smart and not viral_style:
        border_style = 3
        outline = '&H70000000&'
        back_colour = '&H70000000&'
        border = 10
        shadow = 0
    elif profile and viral_style:
        border_style = 1
        outline = '&H00000000&'
        back_colour = '&H90000000&'
        border = 8
        shadow = 4
    else:
        border_style = 1
        outline = '&H00000000&' if profile else '&HCC000000&'
        back_colour = '&H80000000&'
        border = 6 if profile and profile.get("high_contrast") else 4 if profile else 3
        shadow = 1
    label_size = max(30, int(height * 0.035))
    hook_outline = '&H48000000&' if viral_style else '&H90000000&'
    hook_primary = '&H00FFFFFF&' if viral_style else '&H0047D0FF&'
    hook_size = max(44, int(height * 0.024)) if viral_style else max(42, int(height * 0.025))
    hook_border = 11 if viral_style else 14
    font_name = "Arial" if os.name == "nt" else "Liberation Sans"
    # ASS v4+ style format, with custom style rows serialized below.
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
        "ScaledBorderAndShadow: yes", "WrapStyle: 2", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,{font_name},{caption_size},&H00FFFFFF&,{accent},{outline},{back_colour},{bold},0,0,0,100,100,0,0,{border_style},{border},{shadow},2,{margin_x},{margin_x},{bottom_margin},1",
        f"Style: Label,{font_name},{label_size},&H00FFFFFF&,&H00FFFFFF&,&HCC000000&,&H80000000&,0,0,0,0,100,100,0,0,1,2,1,7,{margin_x},{margin_x},{top_margin},1",
        *(
            [f"Style: Teaser,{font_name},38,&H0047D0FF&,&H00FFFFFF&,&H00121622&,&H00121622&,-1,0,0,0,100,100,1,0,3,10,0,9,48,48,38,1"]
            if long_subs else []
        ),
        *(
            [f"Style: Hook,{font_name},{hook_size},{hook_primary},&H00FFFFFF&,{hook_outline},{hook_outline},-1,0,0,0,100,100,0,0,3,{hook_border},0,8,{margin_x},{margin_x},{max(40, int(height * 0.125))},1"]
            if smart else []
        ),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]) + "\n"


def _dedupe_caption_stutters(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge consecutive 1-word and 2-word verbal stutters (e.g. 'with with', 'We still We still') in smart captions."""
    if not words:
        return []
    merged: list[dict[str, Any]] = [dict(words[0])]
    for raw in words[1:]:
        cur = dict(raw)
        prev = merged[-1]
        prev_core = re.sub(r"[^a-z0-9]", "", str(prev.get("text", "")).casefold())
        cur_core = re.sub(r"[^a-z0-9]", "", str(cur.get("text", "")).casefold())
        gap = float(cur.get("start", 0.0)) - float(prev.get("end", 0.0))
        if len(prev_core) >= 2 and prev_core == cur_core and gap <= 0.35:
            prev["end"] = max(float(prev["end"]), float(cur["end"]))
            cur_text = str(cur.get("text", ""))
            if _TERMINAL_PUNCT_RE.search(cur_text) or _CLAUSE_PUNCT_RE.search(cur_text):
                prev["text"] = cur_text
        else:
            merged.append(cur)

    # Second pass: collapse repeated consecutive 2-word phrases (A B A B -> A B)
    deduped: list[dict[str, Any]] = []
    for raw in merged:
        deduped.append(dict(raw))
        if len(deduped) >= 4:
            a1, b1, a2, b2 = deduped[-4], deduped[-3], deduped[-2], deduped[-1]
            c_a1 = re.sub(r"[^a-z0-9]", "", str(a1.get("text", "")).casefold())
            c_b1 = re.sub(r"[^a-z0-9]", "", str(b1.get("text", "")).casefold())
            c_a2 = re.sub(r"[^a-z0-9]", "", str(a2.get("text", "")).casefold())
            c_b2 = re.sub(r"[^a-z0-9]", "", str(b2.get("text", "")).casefold())
            pair_gap = float(a2.get("start", 0.0)) - float(b1.get("end", 0.0))
            if (
                len(c_a1) >= 2
                and len(c_b1) >= 2
                and (c_a1, c_b1) == (c_a2, c_b2)
                and pair_gap <= 0.45
            ):
                b1["end"] = max(float(b1["end"]), float(b2["end"]))
                b2_txt = str(b2.get("text", ""))
                if _TERMINAL_PUNCT_RE.search(b2_txt) or _CLAUSE_PUNCT_RE.search(b2_txt):
                    b1["text"] = b2_txt
                deduped.pop()
                deduped.pop()

    # Third pass: collapse repeated consecutive 3-word phrases (A B C A B C -> A B C)
    deduped3: list[dict[str, Any]] = []
    for raw in deduped:
        deduped3.append(dict(raw))
        if len(deduped3) >= 6:
            p1 = deduped3[-6:-3]
            p2 = deduped3[-3:]
            t1 = tuple(re.sub(r"[^a-z0-9]", "", str(x.get("text", "")).casefold()) for x in p1)
            t2 = tuple(re.sub(r"[^a-z0-9]", "", str(x.get("text", "")).casefold()) for x in p2)
            gap3 = float(p2[0].get("start", 0.0)) - float(p1[-1].get("end", 0.0))
            if sum(1 for tok in t1 if len(tok) >= 2) >= 2 and t1 == t2 and gap3 <= 0.55:
                p1[-1]["end"] = max(float(p1[-1]["end"]), float(p2[-1]["end"]))
                end_txt = str(p2[-1].get("text", ""))
                if _TERMINAL_PUNCT_RE.search(end_txt) or _CLAUSE_PUNCT_RE.search(end_txt):
                    p1[-1]["text"] = end_txt
                del deduped3[-3:]
    return deduped3


def write_story_ass(project: dict[str, Any], output_path: str | Path, *,
                    width: int | None = None, height: int | None = None,
                    accent: str = DEFAULT_ACCENT,
                    root: str | Path | None = None,
                    data_root: str | Path | None = None) -> dict[str, Any]:
    """Write an ASS overlay sidecar from one EDL project.

    Long-form projects receive concise story-role attribution labels. Short
    projects receive individually timed coloured word groups only when the intact
    source cut has word-aligned, non-estimated timestamps.
    """
    if not isinstance(project, dict):
        return {"status": "HOLD", "path": None, "events": 0, "issues": ["project must be an object"]}
    kind = str(project.get("kind") or "long").casefold()
    try:
        w, h = int(width or project.get("width") or project.get("render_width") or (720 if kind == "short" else 1280)), \
               int(height or project.get("height") or project.get("render_height") or (1280 if kind == "short" else 720))
    except (TypeError, ValueError, OverflowError):
        return {"status": "HOLD", "path": None, "events": 0, "issues": ["render dimensions are invalid"]}
    if w < 2 or h < 2:
        return {"status": "HOLD", "path": None, "events": 0, "issues": ["render dimensions must be positive"]}
    if not re.fullmatch(r"&H[0-9A-Fa-f]{8}&", str(accent)):
        return {"status": "HOLD", "path": None, "events": 0, "issues": ["accent must be an ASS AABBGGRR colour"]}

    timed, issues = _project_segments(project)
    profile=project.get("caption_profile")
    if profile is not None:
        size=_num(profile.get("font_size")) if isinstance(profile,dict) else None
        max_font_ratio = 0.065 if kind == "short" else 0.085
        if not isinstance(profile,dict) or profile.get("channel")!="klippingsa" or size is None or not .02*h<=size<=max_font_ratio*h:
            return {"status":"HOLD","path":None,"events":0,"issues":["caption profile must identify KlippingSA and a safe phone-readable font size"]}
    events: list[tuple[float, int, str]] = []
    if kind == "short":
        if len(timed) != 1:
            issues.append("short word captions require one intact contiguous segment")
        elif len(timed) == 1:
            segment, output_start, output_end = timed[0]
            src_start, src_end = _num(segment.get("source_start")), _num(segment.get("source_end"))
            if src_start is None or src_end is None or src_end <= src_start:
                issues.append("short word captions require finite source cut bounds")
            else:
                words, problem = _aligned_words(segment, src_start, src_end, output_start, output_end)
                if problem:
                    issues.append(problem)
                else:
                    raw_keep_spans = project.get("jump_cut_keep_spans")
                    if isinstance(raw_keep_spans, list) and raw_keep_spans:
                        keep_spans = [
                            (float(span[0]), float(span[1]))
                            for span in raw_keep_spans
                            if isinstance(span, (list, tuple)) and len(span) >= 2
                            and isinstance(span[0], (int, float)) and isinstance(span[1], (int, float))
                            and float(span[1]) > float(span[0])
                        ]
                        if keep_spans:
                            output_end = round(output_start + sum(b - a for a, b in keep_spans), 4)
                            for word in words:
                                new_s = output_start + _remap_jump_cut_time(float(word["start"]) - output_start, keep_spans)
                                new_e = output_start + _remap_jump_cut_time(float(word["end"]) - output_start, keep_spans)
                                if new_e <= new_s:
                                    new_e = min(output_end, round(new_s + 0.04, 4))
                                word["start"] = new_s
                                word["end"] = new_e
                    mask_profanity = bool(
                        project.get("audio_dips_enabled") is True
                        or project.get("mask_profanity") is True
                        or os.environ.get("SA_BOT_KLIPPINGSA_AUDIO_DIPS") == "1"
                    )
                    extra_dip_terms = tuple(project.get("audio_dip_extra_terms") or ())
                    smart_captions = os.environ.get("SA_BOT_KLIPPINGSA_SMART_CAPTIONS") == "1"
                    suppress_body_captions = bool(project.get("suppress_body_captions") is True)
                    if smart_captions:
                        words = _dedupe_caption_stutters(words)
                    viral_style = smart_captions and os.environ.get("SA_BOT_KLIPPINGSA_VIRAL_CAPTION_STYLE") == "1"
                    if not suppress_body_captions:
                        chars_limit = 16 if viral_style else ((24 if smart_captions else 22) if profile else 34)
                        anchor_y_ratio = 0.61 if smart_captions else 0.76
                        if smart_captions and isinstance(project.get("reviewed_camera_plan"), dict):
                            plan_y = _num(project["reviewed_camera_plan"].get("caption_safe_y_ratio"))
                            if plan_y is not None and 0.58 <= plan_y <= 0.74:
                                anchor_y_ratio = float(plan_y)
                        groups = _word_groups(words, max_chars=chars_limit, smart=smart_captions)
                        for g_idx, group in enumerate(groups):
                            # Fixed bottom safe zone: above the lower app/UI area.
                            anchor = (w // 2, int(h * anchor_y_ratio)) if profile and profile.get("high_contrast") else None
                            cap_events = _caption_events(
                                group, width=w, height=h, accent=accent, anchor=anchor,
                                mask_profanity=mask_profanity, extra_dip_terms=extra_dip_terms,
                                viral_style=viral_style,
                            )
                            if smart_captions and cap_events and (cap_events[-1][1] - cap_events[0][0]) < 0.55:
                                next_limit = (float(groups[g_idx + 1][0]["start"]) - 0.04) if g_idx + 1 < len(groups) else output_end
                                target_end = min(output_end, next_limit, float(group[0]["start"]) + 0.55)
                                if target_end > cap_events[-1][1]:
                                    cap_events[-1] = (cap_events[-1][0], round(target_end, 3), cap_events[-1][2])
                            for start, end, text in cap_events:
                                events.append((start, 0, f"Dialogue: 0,{_time(start)},{_time(end)},Caption,,0,0,0,,{text}"))
                    thesis_raw = _safe_text(project.get("short_editorial_thesis"), 46) if smart_captions else ""
                    label = _safe_text(project.get("source_context_label"), 65)
                    if label:
                        if smart_captions:
                            clean_label = re.sub(r"\s*\|\s*\d{4}-\d{2}-\d{2}\s*$", "", label).strip() or label
                            label_end = min(output_end, output_start + 4.5)
                            if thesis_raw:
                                lbl_y = max(124, int(h * .068))
                                text = (
                                    f"{{\\an7\\fs{max(26, int(h * .015))}\\1c&H00FFFFFF&\\3c&HC4090D18&\\4c&HC4090D18&"
                                    f"\\bord10\\shad0\\pos({max(54, int(w * .055))},{lbl_y})}}{clean_label}"
                                )
                            else:
                                lbl_y = max(160, int(h * .105))
                                text = f"{{\\an7\\fs{max(26, int(h * .015))}\\bord3\\pos({max(54, int(w * .055))},{lbl_y})}}{clean_label}"
                            events.append((output_start, 1, f"Dialogue: 1,{_time(output_start)},{_time(label_end)},Label,,0,0,0,,{text}"))
                        else:
                            label_end = min(output_end, output_start + 4)
                            text = f"{{\\an8\\fs{int(h * .025)}\\bord4\\pos({w // 2},{int(h * .09)})}}{label}"
                            events.append((output_start, 1, f"Dialogue: 1,{_time(output_start)},{_time(label_end)},Label,,0,0,0,,{text}"))
                    if smart_captions:
                        thesis_wrapped = ""
                        if thesis_raw:
                            thesis_end = min(output_end, output_start + 3.6)
                            thesis_y = max(210, int(h * 0.118))
                            thesis_sz = max(30, int(h * 0.017))
                            thesis_wrapped = _wrap_headline(thesis_raw.upper(), max_line=40, max_total=52)
                            thesis_txt = f"{{\\an8\\fs{thesis_sz}\\1c&H0047D0FF&\\pos({w // 2},{thesis_y})\\fad(100,220)}}{thesis_wrapped}"
                            events.append((output_start, 1, f"Dialogue: 1,{_time(output_start)},{_time(thesis_end)},Hook,,0,0,0,,{thesis_txt}"))
                        raw_headline = str(project.get("clip_headline") or "")
                        headline = _wrap_headline(
                            raw_headline.upper() if viral_style else raw_headline,
                            max_line=24 if viral_style else 24,
                            max_total=46 if viral_style else 54,
                        )
                        if headline and (not thesis_raw or headline.replace("\n", " ").casefold() not in thesis_raw.casefold()):
                            head_end = min(output_end, output_start + (2.4 if viral_style else 3.5))
                            head_y = (
                                (max(304, int(h * .182)) if "\\N" in thesis_wrapped else max(276, int(h * .165)))
                                if thesis_raw
                                else int(h * (.132 if viral_style else .125))
                            )
                            fade_tag = "\\fad(100,220)" if viral_style else ""
                            head_text = f"{{\\an8\\pos({w // 2},{head_y}){fade_tag}}}{headline}"
                            events.append((output_start, 1, f"Dialogue: 1,{_time(output_start)},{_time(head_end)},Hook,,0,0,0,,{head_text}"))
                        mid_callout_raw = _safe_text(project.get("short_mid_callout"), 44)
                        if mid_callout_raw and output_end - output_start >= 8.0:
                            mc_dur = min(2.0, max(1.5, (output_end - output_start) * 0.07))
                            mc_start = round(output_start + (output_end - output_start) * 0.46, 3)
                            mc_end = min(round(output_end - 3.3, 3), round(mc_start + mc_dur, 3))
                            if mc_end >= mc_start + 1.4:
                                mc_wrap = _wrap_headline(mid_callout_raw.upper(), max_line=24, max_total=44)
                                mc_y = int(h * 0.215)
                                mc_sz = max(30, int(h * 0.017))
                                mc_txt = (
                                    f"{{\\an8\\fs{mc_sz}\\1c&H0047D0FF&\\3c&H00090D18&\\4c&HD8090D18&\\bord11\\shad0"
                                    f"\\pos({w // 2},{mc_y})\\fad(120,160)}}{mc_wrap}"
                                )
                                events.append((mc_start, 1, f"Dialogue: 1,{_time(mc_start)},{_time(mc_end)},Hook,,0,0,0,,{mc_txt}"))
                        debate_raw = _safe_text(project.get("short_debate_prompt"), 52)
                        if debate_raw and output_end - output_start >= 6.0:
                            deb_start = max(output_start + 3.8, round(output_end - 3.2, 3))
                            deb_end = output_end
                            if deb_end > deb_start + 0.8:
                                deb_y = int(h * 0.74)
                                deb_wrap = _wrap_headline(debate_raw.upper(), max_line=24, max_total=52)
                                deb_sz = max(34, int(h * 0.020))
                                deb_txt = (
                                    f"{{\\an5\\fs{deb_sz}\\1c&H0047D0FF&\\3c&H00141A29&\\4c&HD0141A29&\\bord10"
                                    f"\\pos({w // 2},{deb_y})\\fad(140,180)}}{deb_wrap}"
                                )
                                events.append((deb_start, 1, f"Dialogue: 1,{_time(deb_start)},{_time(deb_end)},Hook,,0,0,0,,{deb_txt}"))
    else:
        long_subtitles = os.environ.get("SA_BOT_KLIPPINGSA_LONG_SUBTITLES") == "1"
        for segment, start, end in timed:
            if long_subtitles and not segment.get("narration_path"):
                ls_start, ls_end = _num(segment.get("source_start")), _num(segment.get("source_end"))
                if ls_start is not None and ls_end is not None and ls_end > ls_start:
                    seg_keep_raw = segment.get("jump_cut_keep_spans")
                    keep_spans_ls = (
                        [
                            (float(sp[0]), float(sp[1]))
                            for sp in seg_keep_raw
                            if isinstance(sp, (list, tuple)) and len(sp) >= 2 and float(sp[1]) > float(sp[0])
                        ]
                        if isinstance(seg_keep_raw, list) and seg_keep_raw
                        else []
                    )
                    align_out_end = round(start + (ls_end - ls_start), 4) if keep_spans_ls else end
                    ls_words, ls_problem = _aligned_words(segment, ls_start, ls_end, start, align_out_end)
                    if not ls_problem and ls_words and keep_spans_ls:
                        kept_words = []
                        for w_item in ls_words:
                            mid_rel = ((float(w_item["start"]) + float(w_item["end"])) * 0.5) - start
                            matched_sp = next(
                                (sp_i for sp_i, (ks, ke) in enumerate(keep_spans_ls) if ks - 0.05 <= mid_rel <= ke + 0.05),
                                None,
                            )
                            if matched_sp is not None:
                                new_s = start + _remap_jump_cut_time(float(w_item["start"]) - start, keep_spans_ls)
                                new_e = start + _remap_jump_cut_time(float(w_item["end"]) - start, keep_spans_ls)
                                new_e = max(min(end, round(new_s + 0.04, 4)), min(end, new_e))
                                kept_words.append({**w_item, "start": new_s, "end": new_e, "_span_idx": matched_sp})
                        ls_words = kept_words
                    if not ls_problem and ls_words:
                        ls_words = _dedupe_caption_stutters(ls_words)
                        cap_profile = project.get("caption_profile") or {}
                        try:
                            long_y_ratio = float(cap_profile.get("long_y_ratio", 0.85))
                        except (TypeError, ValueError):
                            long_y_ratio = 0.85
                        max_y_ratio = 0.83 if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" else 0.89
                        baked_subs_lift = long_y_ratio <= 0.76
                        if baked_subs_lift:
                            long_y_ratio = 0.66
                        else:
                            long_y_ratio = max(0.72, min(max_y_ratio, long_y_ratio))
                        ls_anchor = (w // 2, int(h * long_y_ratio))
                        dodge_spans = [
                            (float(sp[0]), float(sp[1]))
                            for sp in (cap_profile.get("lower_third_dodge_spans") or [])
                            if isinstance(sp, (list, tuple)) and len(sp) >= 2
                        ]
                        suppress_spans: list[tuple[float, float]] = [
                            (float(sp[0]), float(sp[1]))
                            for sp in (project.get("suppress_caption_ranges") or [])
                            if isinstance(sp, (list, tuple)) and len(sp) >= 2 and float(sp[1]) > float(sp[0])
                        ]
                        for c_seg, c_s, c_e in timed:
                            c_lay = c_seg.get("visual_layout") if isinstance(c_seg.get("visual_layout"), dict) else {}
                            if c_seg.get("narration_path") or c_lay.get("mode") == "commentary_card":
                                if c_e > c_s:
                                    suppress_spans.append((c_s - 0.05, c_e + 0.05))
                        for vr in (project.get("video_receipts") or []):
                            if isinstance(vr, dict) and vr.get("start") is not None and vr.get("end") is not None:
                                vs, ve = float(vr["start"]), float(vr["end"])
                                if ve > vs:
                                    suppress_spans.append((vs - 0.15, ve + 0.15))
                        for ins in (project.get("viral_inserts") or []):
                            if isinstance(ins, dict) and ins.get("start") is not None and ins.get("end") is not None:
                                if ins.get("card_kind") in {"flashback", "graphic_card", "full_card"} or int(ins.get("y", 0) or 0) >= int(h * 0.50):
                                    is_t, ie_t = float(ins["start"]), float(ins["end"])
                                    if ie_t > is_t:
                                        suppress_spans.append((is_t - 0.10, ie_t + 0.10))
                        ls_mask = bool(
                            project.get("audio_dips_enabled") is True
                            or os.environ.get("SA_BOT_KLIPPINGSA_AUDIO_DIPS") == "1"
                        )
                        full_profanity = bool(
                            project.get("full_profanity_dips") is True
                            or os.environ.get("SA_BOT_KLIPPINGSA_FULL_PROFANITY_DIPS") == "1"
                        )
                        ls_extra = tuple(project.get("audio_dip_extra_terms") or ())
                        ls_groups = _word_groups(ls_words, max_chars=34, smart=True)
                        for g_i, group in enumerate(ls_groups):
                            g_start_abs = float(group[0]["start"])
                            g_end_abs = float(group[-1]["end"])
                            g_mid_abs = (g_start_abs + g_end_abs) * 0.5
                            if any((ss_r <= g_mid_abs <= se_r) or (ss_r < g_end_abs and se_r > g_start_abs) for ss_r, se_r in suppress_spans):
                                continue
                            g_mid = g_mid_abs - start
                            in_dodge = any((sp_s - 0.35) <= g_mid <= (sp_e + 0.35) for sp_s, sp_e in dodge_spans)
                            grp_anchor = (w // 2, int(h * 0.66)) if in_dodge else ls_anchor
                            cap_evs = _caption_events(
                                group, width=w, height=h, accent=accent, anchor=grp_anchor,
                                mask_profanity=(ls_mask and (full_profanity or float(group[0]["start"]) < 30.0)),
                                mask_slurs=ls_mask,
                                extra_dip_terms=ls_extra, viral_style=False,
                            )
                            if cap_evs and (in_dodge or baked_subs_lift):
                                cap_evs = [
                                    (a, b, re.sub(r"^(\{[^}]*\})", r"\1{\\4c&HD4000000&\\3c&H00000000&\\bord6}", cap_txt, count=1))
                                    for a, b, cap_txt in cap_evs
                                ]
                            if cap_evs:
                                next_lim = (float(ls_groups[g_i + 1][0]["start"]) - 0.04) if (g_i + 1 < len(ls_groups)) else (end - 0.04)
                                last_s, last_e, last_t = cap_evs[-1]
                                hold_e = min(next_lim, round(end - 0.04, 3), round(last_e + 0.30, 3))
                                if hold_e > last_e:
                                    cap_evs[-1] = (last_s, hold_e, last_t)
                            for a, b, cap_txt in cap_evs:
                                events.append((a, 0, f"Dialogue: 0,{_time(a)},{_time(b)},Caption,,0,0,0,,{cap_txt}"))
            quotes=segment.get("emphasis_quotes") or []
            if quotes and not long_subtitles:
                if not isinstance(quotes,list) or len(quotes)>4 or segment.get("narration_path"):
                    issues.append("source-word emphasis requires at most four quotes and original source audio")
                    continue
                source_start,source_end=_num(segment.get("source_start")),_num(segment.get("source_end"))
                if source_start is None or source_end is None or source_end<=source_start:
                    issues.append("source-word emphasis requires finite source cut bounds")
                    continue
                words,problem=_aligned_words(segment,source_start,source_end,start,end)
                if problem:
                    issues.append(problem)
                    continue
                norm=lambda value:re.sub(r"[\W_]+","",str(value).casefold())
                tokens=[norm(word["text"]) for word in words]
                anchor=segment.get("caption_anchor") or [w//2,int(h*.88)]
                if not isinstance(anchor,list) or len(anchor)!=2 or not all(isinstance(v,int) for v in anchor) or not 0<anchor[0]<w or not 0<anchor[1]<h:
                    issues.append("long caption anchor must be inside the output canvas")
                    continue
                for quote in quotes:
                    target=[norm(word) for word in str(quote).split()]
                    index=next((i for i in range(len(tokens)-len(target)+1) if target and tokens[i:i+len(target)]==target),None)
                    if index is None:
                        issues.append("emphasis quote does not match the source-aligned words")
                        continue
                    for group in _word_groups(words[index:index+len(target)],max_chars=28):
                        for a,b,text in _caption_events(group,width=w,height=h,accent=accent,anchor=tuple(anchor)):
                            events.append((a,0,f"Dialogue: 0,{_time(a)},{_time(b)},Caption,,0,0,0,,{text}"))
            if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" and segment.get("cold_open_rms"):
                label = ""
                if end > start:
                    teaser_txt = f"{{\\an9\\pos({max(120, w - 48)},38)}}COMING UP..."
                    events.append((start, 1, f"Dialogue: 1,{_time(start)},{_time(end)},Teaser,,0,0,0,,{teaser_txt}"))
            else:
                label = _role_label(segment)
                if not label:
                    continue
                if project.get("has_source_reference_card") is True:
                    label = ""
                if label:
                    # Top-left safe zone stays clear of the portrait hook band and bottom UI.
                    text = f"{{\\an7\\pos({max(24, int(w * 0.07))},{max(28, int(h * 0.09))})}}{label}"
                    label_end = end if project.get("source_dialogue_profile") is True else min(end, start + 5.0)
                    if label_end > start:
                        events.append((start, 1, f"Dialogue: 1,{_time(start)},{_time(label_end)},Label,,0,0,0,,{text}"))
            if segment.get("source_id") == (project.get("segments") or [{}])[-1].get("source_id") and not segment.get("cold_open_rms"):
                source_start = _num(segment.get("source_start"))
                source_end = _num(segment.get("source_end"))
                for missing in project.get("unavailable_receipts", []):
                    cue = _num(missing.get("source_seconds"))
                    if source_start is not None and source_end is not None and cue is not None and source_start <= cue < source_end:
                        a = start + cue - source_start
                        b = min(end, a + 3)
                        if b > a:
                            text = f"{{\\an1\\pos({int(w * .07)},{int(h * .9)})}}Referenced clip unavailable"
                            events.append((a, 1, f"Dialogue: 1,{_time(a)},{_time(b)},Label,,0,0,0,,{text}"))

    events.sort(key=lambda row: (row[0], row[1]))
    if kind == "short" and not events:
        return {"status": "HOLD", "path": None, "events": 0, "issues": issues or ["short produced no verified caption groups"]}
    if kind != "short" and not events:
        return {"status": "HOLD", "path": None, "events": 0, "issues": issues or ["project produced no attribution labels"]}

    try:
        storage = Storage(root or Path.cwd(), data_root=data_root)
        path = storage.output(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        content = _ass_header(
            w, h, accent, profile,
            smart=(kind == "short" and os.environ.get("SA_BOT_KLIPPINGSA_SMART_CAPTIONS") == "1"),
            long_subs=(kind != "short" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_SUBTITLES") == "1"),
        ) + "\n".join(row[2] for row in events) + "\n"
        path.write_text(content, encoding="utf-8")
    except (OSError, ValueError, PermissionError) as exc:
        return {"status": "HOLD", "path": None, "events": 0,
                "issues": issues + [f"ASS sidecar path rejected by channel storage policy: {type(exc).__name__}: {exc}"]}
    return {"status": "PASS" if not issues else "HOLD", "path": str(path),
            "events": len(events), "issues": issues,
            "captions": sum(1 for _, layer, _ in events if layer == 0),
            "labels": sum(1 for _, layer, _ in events if layer == 1)}
