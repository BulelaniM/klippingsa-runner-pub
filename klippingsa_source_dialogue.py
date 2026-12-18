"""Editorial validation for the opt-in KlippingSA source-dialogue profile."""
from pathlib import Path
import os
import re
import subprocess
from urllib.parse import parse_qs, urlsplit
from wave import open as wave_open
import math
from array import array
from itertools import combinations
from typing import Any

BUMP_SECONDS = 2
OUTRO_SECONDS = 8
OUTRO_SHORT_LONG_SECONDS = 5
MONTAGE_BUMP_SECONDS = 1.8
MONTAGE_BUMP_V3_SECONDS = 1.15
OUTRO_V3_SHORT_SECONDS = 5.5
OUTRO_V3_MID_SECONDS = 6.0

_SA_TTS_PRONUNCIATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bKlipping\s*SA\b", re.I), "Klipping S A"),
    (re.compile(r"\bDlala\s+Thukzin\b", re.I), "Dlala Took-zeen"),
    (re.compile(r"\bThukzin\b", re.I), "Took-zeen"),
    (re.compile(r"\bL[\s-]+Tido\b", re.I), "El Tee-doh"),
    (re.compile(r"\bMacG\b", re.I), "Mac G"),
    (re.compile(r"\biPlan\b", re.I), "Ee-Plan"),
    (re.compile(r"\bZaba\b", re.I), "Zah-bah"),
    (re.compile(r"\bAmapiano\b", re.I), "Ah-mah-pee-ah-no"),
    (re.compile(r"\bMaphorisa\b", re.I), "Mah-po-ree-sah"),
    (re.compile(r"\bNota\b", re.I), "Noh-tah"),
    (re.compile(r"\bPenuel\b", re.I), "Peh-nyoo-el"),
    (re.compile(r"\bEuphonik\b", re.I), "Yoo-fon-ik"),
    (re.compile(r"\bSonwabile\b", re.I), "Sohn-wah-bee-leh"),
    (re.compile(r"\bBonita\b", re.I), "Boh-nee-tah"),
    (re.compile(r"\bNota\s+Baloyi\b", re.I), "Noh-tah Bah-loh-yee"),
    (re.compile(r"\bSol\s+Phenduka\b", re.I), "Sohl Pen-doo-kah"),
    (re.compile(r"\bSomizi\b", re.I), "Soh-mee-zee"),
    (re.compile(r"\bTakkie\b", re.I), "Tah-kee"),
    (re.compile(r"\bKasi\b", re.I), "Kah-see"),
    (re.compile(r"\bShabba\b", re.I), "Shah-bah"),
    (re.compile(r"\bKabza\b", re.I), "Kahb-zah"),
    (re.compile(r"\bMzansi\b", re.I), "Em-zahn-zee"),
    (re.compile(r"\bUmlazi\b", re.I), "Oom-lah-zee"),
    (re.compile(r"\bUmbilo\b", re.I), "Oom-bee-loh"),
)


def apply_sa_tts_pronunciation(text: str) -> str:
    """Apply SA phonetic respellings strictly for TTS audio synthesis (never on-screen text)."""
    spoken = str(text or "")
    for pat, repl in _SA_TTS_PRONUNCIATION_RULES:
        spoken = pat.sub(repl, spoken)
    return spoken


def cold_open(segments, *, ffmpeg, measure=None):
    """Build a short montage of complete source sentences measured for audio intensity."""
    from cut_scorer import complete_sentence_spans, is_inside_word, snap_cut
    from klippingsa_thumbnail import TRIGGERS, _rms, words

    measure = measure or _rms
    is_v3 = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    max_hook_s = 7.8 if is_v3 else 6.8
    min_punct_s = 2.0 if is_v3 else 3.2
    punct_set = (".", "!", "?") if is_v3 else (",", ";", ".", "!", "?")
    def _trim_hook_cut(raw_cut):
        if len(raw_cut) < 4:
            return raw_cut
        t0 = float(raw_cut[0]["start"])
        if float(raw_cut[-1]["end"]) - t0 <= max_hook_s:
            return raw_cut
        capped = [w for w in raw_cut if float(w["end"]) - t0 <= max_hook_s]
        if len(capped) < 4:
            return raw_cut if is_v3 else list(raw_cut[:4])
        punct_idx = next(
            (
                i for i in range(len(capped) - 1, 2, -1)
                if (float(capped[i]["end"]) - t0 >= min_punct_s
                    and str(capped[i].get("word") or capped[i].get("text") or "").strip().endswith(punct_set))
            ),
            None,
        )
        if punct_idx is not None:
            return capped[: punct_idx + 1]
        return raw_cut if is_v3 else capped

    _ROAST_CONFLICT_WORDS = TRIGGERS | {
        "broke", "money", "scamming", "fake", "roast", "blesser", "blessers", "sort", "life",
        "embarrassing", "dating", "young", "younger", "36", "thirty", "rich", "poor", "cap",
        "shame", "delusional", "clown", "brother", "bro", "startup", "mkhaba",
    }
    _SETUP_QUESTION_RE = re.compile(
        r"^(?:what'?s\s+(?:a|the\s+age)\b|what\s+is\s+a\b|how\s+do\s+you\s+spell\b|how\s+old\b|wait,?\s+how\s+did\s+we\b|so\s+what\s+is\b|like,?\s*21\b|i\s+mean\b)|dating\s+in\s+our\s+lobby\b",
        re.I,
    )

    def _score_hook_text(txt: str) -> float:
        clean_end = txt.rstrip("\"'”’")
        punct_pts = 1.0 if clean_end.endswith("!") else (0.5 if clean_end.endswith("?") else 0.0)
        setup_pen = 5.0 if _SETUP_QUESTION_RE.search(txt.strip()) else 0.0
        return float(len(_ROAST_CONFLICT_WORDS.intersection(words(txt)))) + punct_pts - setup_pen

    _HOOK_LEADING_BAD = frozenset({"anyways", "anyway", "ways", "um", "uh", "erm", "so", "and", "but"})
    _HOOK_TRAILING_BAD = frozenset({
        "a", "an", "and", "are", "as", "at", "be", "because", "but", "by",
        "for", "from", "if", "in", "into", "is", "like", "of", "on", "or",
        "so", "that", "the", "to", "uh", "um", "was", "were", "which", "with",
    })
    _DIP_WORD_RE = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|fokken|poes|naai|kak)\b", re.I)

    def _build_hook_row(cut_words, segment_ref, idx_num):
        while len(cut_words) > 4:
            first_c = re.sub(
                r"[\W_]+", "", str(cut_words[0].get("word") or cut_words[0].get("text") or "")
            ).casefold()
            if first_c and first_c not in _HOOK_LEADING_BAD:
                break
            cut_words = cut_words[1:]
        if len(cut_words) < 4:
            return None
        max_pause_s = 2.2 if is_v3 else 1.45
        for idx_w in range(1, len(cut_words)):
            if float(cut_words[idx_w]["start"]) - float(cut_words[idx_w - 1]["end"]) > max_pause_s:
                return None
        first_clean = re.sub(
            r"[\W_]+", "", str(cut_words[0].get("word") or cut_words[0].get("text") or "")
        ).casefold()
        if not first_clean or first_clean in _HOOK_LEADING_BAD:
            return None
        last_raw = str(cut_words[-1].get("word") or cut_words[-1].get("text") or "").strip()
        if not last_raw.rstrip("\"'”’").endswith(punct_set):
            return None
        last_clean = re.sub(r"[\W_]+", "", last_raw).casefold()
        if not last_clean or last_clean in _HOOK_TRAILING_BAD or _DIP_WORD_RE.search(last_clean):
            return None
        raw_a, raw_b = float(cut_words[0]["start"]), float(cut_words[-1]["end"])
        s_bound = float(segment_ref.get("source_start", 0.0))
        e_bound = float(segment_ref.get("source_end", float("inf")))
        all_w = segment_ref.get("cut_words") or []
        if is_inside_word(raw_a, all_w) or is_inside_word(raw_b, all_w):
            return None
        prev_ends = [float(w.get("end", s_bound)) for w in all_w if float(w.get("end", s_bound)) <= raw_a + 0.001]
        next_starts = [float(w.get("start", e_bound)) for w in all_w if float(w.get("start", e_bound)) >= raw_b - 0.001]
        prev_end = max(prev_ends) if prev_ends else s_bound
        next_start = min(next_starts) if next_starts else e_bound
        avail_lead = max(0.0, raw_a - prev_end - 0.03)
        avail_tail = max(0.0, next_start - raw_b - 0.03)
        lead_pad = min(0.16, avail_lead * 0.85) if is_v3 else min(0.06, avail_lead * 0.5)
        tail_pad = min(0.32 if is_v3 else 0.18, max(0.0, avail_tail * (0.85 if is_v3 else 0.5)))
        if is_v3 and (raw_b - raw_a) <= 7.85:
            tail_pad = min(tail_pad, max(0.0, 7.85 - (raw_b - raw_a) - lead_pad))
        a = max(s_bound, raw_a - lead_pad)
        b = min(e_bound, raw_b + tail_pad)
        if is_inside_word(a, all_w):
            a = raw_a
        if is_inside_word(b, all_w):
            b = raw_b
        if b <= a:
            a, b = raw_a, raw_b
        energy = measure(segment_ref, a, b, ffmpeg)
        if energy < .02:
            return None
        txt = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in cut_words).strip()
        return {
            **{key: segment_ref[key] for key in ("source_path", "source_id", "source_sha256", "source_time_offset",
               "transcript", "evidence_ids", "evidence_attribution", "display_label") if key in segment_ref},
            "id": f"cold_open_{idx_num}", "beat_type": "hook", "source_start": a, "source_end": b,
            "sentence_start": a, "sentence_end": b, "duration": b - a, "text": txt, "evidence_quote": txt,
            "cold_open_rms": energy,
            "lead_gap": round(max(0.0, raw_a - prev_end), 3),
            "trail_gap": round(max(0.0, next_start - raw_b), 3),
            "cut_words": cut_words,
            "cut_diagnostics": snap_cut(cut_words, [], a, b, start_preroll=0, end_postroll=0),
        }

    primary = next((s for s in segments if not s.get("narration_path") and s.get("cold_open_cues")), None)
    if primary and isinstance(primary.get("cold_open_cues"), list):
        cued = []
        wlist = primary.get("cut_words", [])
        s0, e0 = float(primary["source_start"]), float(primary["source_end"])
        seg_dur0 = e0 - s0
        spoiler_ceiling = min(e0 - 15.0, s0 + 0.84 * seg_dur0) if (is_v3 and seg_dur0 >= 60.0) else max(s0 + 25.0, e0 - 2.0)
        valid_cues = []
        for cue in primary["cold_open_cues"][:6]:
            if not isinstance(cue, dict):
                continue
            try:
                cs, ce = float(cue["start"]), float(cue["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if is_v3 and seg_dur0 >= 60.0 and spoiler_ceiling > s0 + 20.0 and ce > spoiler_ceiling:
                continue
            if s0 <= cs < ce <= e0 and 2.0 <= (ce - cs) <= 12.0:
                valid_cues.append((cs, ce))
        if is_v3 and valid_cues:
            valid_cues.sort(key=lambda pair: pair[0])
            merged_cues: list[list[float]] = []
            for cs, ce in valid_cues:
                if merged_cues and (cs - merged_cues[-1][1]) <= 1.25 and (ce - merged_cues[-1][0]) <= 7.6:
                    merged_cues[-1][1] = max(merged_cues[-1][1], ce)
                else:
                    merged_cues.append([cs, ce])
            scored_rows = []
            for cs, ce in merged_cues:
                raw_cut = [w for w in wlist if cs - 0.02 <= float(w.get("start", -1)) and float(w.get("end", -1)) <= ce + 0.02]
                cut = _trim_hook_cut(raw_cut)
                if len(cut) < 4:
                    continue
                row = _build_hook_row(cut, primary, 1)
                if row is not None:
                    conflict = _score_hook_text(row["text"])
                    l_gap = float(row.get("lead_gap", 0.5) or 0.0)
                    t_gap = float(row.get("trail_gap", 0.5) or 0.0)
                    gap_adj = (
                        (2.5 if t_gap >= 0.14 else (-6.0 if t_gap < 0.10 else 0.0))
                        + (2.5 if l_gap >= 0.12 else (-8.0 if l_gap < 0.10 else 0.0))
                    )
                    scored_rows.append((conflict + gap_adj + 12.0 * float(row["cold_open_rms"]), row))
            long_single = [item for item in scored_rows if item[1]["duration"] >= 3.8]
            if long_single:
                best_row = max(long_single, key=lambda item: item[0])[1]
                best_row["id"] = "cold_open_1"
                print(f"[cold_open] v3_single_moment=1 total={best_row['duration']:.1f}s", flush=True)
                return [best_row]
            if scored_rows:
                picked_rows = [r for _, r in sorted(scored_rows, key=lambda item: item[0], reverse=True)[:2]]
                for r_i, r_obj in enumerate(picked_rows, start=1):
                    r_obj["id"] = f"cold_open_{r_i}"
                tot_v3 = sum(r["duration"] for r in picked_rows)
                if 3.5 <= tot_v3 <= 16.0:
                    print(f"[cold_open] v3_clips={len(picked_rows)} total={tot_v3:.1f}s", flush=True)
                    return picked_rows
        else:
            for cs, ce in valid_cues[:5]:
                raw_cut = [w for w in wlist if cs - 0.02 <= float(w.get("start", -1)) and float(w.get("end", -1)) <= ce + 0.02]
                cut = _trim_hook_cut(raw_cut)
                if len(cut) < 4:
                    continue
                row = _build_hook_row(cut, primary, len(cued) + 1)
                if row is not None:
                    cued.append(row)
            if len(cued) < 3:
                extra_cands = []
                max_extra_s = 11.0
                min_extra_s = 2.5
                for sp in complete_sentence_spans(wlist, s0, e0, min_seconds=min_extra_s, max_seconds=max_extra_s, preroll=0, postroll=0):
                    if (e0 - s0) >= 60.0 and float(sp["start"]) < s0 + 15.0:
                        continue
                    sp_cut = _trim_hook_cut([w for w in wlist if sp["start"] - 0.02 <= float(w.get("start", -1)) and float(w.get("end", -1)) <= sp["end"] + 0.02])
                    if len(sp_cut) < 4:
                        continue
                    ca, cb = float(sp_cut[0]["start"]), float(sp_cut[-1]["end"])
                    if any(not (cb <= r["source_start"] or ca >= r["source_end"]) for r in cued):
                        continue
                    sp_txt = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in sp_cut)
                    conflict = len(TRIGGERS.intersection(words(sp_txt))) + sp_txt.endswith(("!", "?"))
                    en = measure(primary, ca, cb, ffmpeg)
                    if en >= .02:
                        extra_cands.append((conflict + 8 * en, sp_cut))
                for _, sp_cut in sorted(extra_cands, key=lambda x: x[0], reverse=True):
                    if len(cued) >= 3:
                        break
                    row = _build_hook_row(sp_cut, primary, len(cued) + 1)
                    if row is not None:
                        cued.append(row)
            while len(cued) > 3 and sum(r["duration"] for r in cued) > 20.5:
                cued.pop()
            total_cued = sum(r["duration"] for r in cued)
            if 1 <= len(cued) <= 4 and 3.5 <= total_cued <= 21.0:
                print(f"[cold_open] clips={len(cued)} total={total_cued:.1f}s", flush=True)
                return cued

    candidates = []
    seen = set()
    min_fb_s = 2.0 if is_v3 else 4
    max_fb_s = 9.0 if is_v3 else 12
    ordered_spans = []
    for segment in segments:
        if segment.get("narration_path"):
            continue
        start, end = segment["source_start"], segment["source_end"]
        words_in_segment = segment.get("cut_words", [])
        seg_spans = []
        for span in complete_sentence_spans(words_in_segment, start, end,
                                            min_seconds=min_fb_s, max_seconds=max_fb_s, preroll=0, postroll=0):
            key = (segment["source_id"], span["start"], span["end"])
            if span["estimated"] or span["start"] < start or span["end"] > end or key in seen:
                continue
            if (end - start) >= 60.0 and float(span["start"]) < start + 15.0:
                continue
            if any(word["start"] < edge - .002 and word["end"] > edge + .002
                   for word in words_in_segment for edge in (span["start"], span["end"])):
                continue
            span_toks = [re.sub(r"[\W_]+", "", w).casefold() for w in str(span.get("text") or "").split()]
            if not span_toks or span_toks[0] in _HOOK_LEADING_BAD or span_toks[-1] in _HOOK_TRAILING_BAD:
                continue
            seen.add(key)
            conflict = _score_hook_text(span["text"])
            candidates.append((conflict, segment, span))
            seg_spans.append((conflict, segment, span))
        if is_v3 and seg_spans:
            seg_spans.sort(key=lambda row: row[2]["start"])
            for idx_s in range(len(seg_spans)):
                merged_end = seg_spans[idx_s][2]["end"]
                merged_start = seg_spans[idx_s][2]["start"]
                merged_txt = seg_spans[idx_s][2]["text"]
                for span_cnt in range(1, 4):
                    if span_cnt > 1:
                        nxt_idx = idx_s + span_cnt - 1
                        if nxt_idx >= len(seg_spans):
                            break
                        nxt_sp = seg_spans[nxt_idx][2]
                        if float(nxt_sp["start"]) - float(merged_end) > 1.15:
                            break
                        if float(nxt_sp["end"]) - float(merged_start) > 7.6:
                            break
                        merged_end = nxt_sp["end"]
                        merged_txt = f"{merged_txt} {nxt_sp['text']}".strip()
                    dur_m = float(merged_end) - float(merged_start)
                    if 3.8 <= dur_m <= 7.6:
                        conflict_m = _score_hook_text(merged_txt)
                        ordered_spans.append((conflict_m, segment, {
                            "start": merged_start,
                            "end": merged_end,
                            "duration": dur_m,
                            "text": merged_txt,
                            "sentence_start": seg_spans[idx_s][2]["sentence_start"],
                            "sentence_end": seg_spans[idx_s + span_cnt - 1][2]["sentence_end"],
                            "estimated": False,
                        }))
    if is_v3 and ordered_spans:
        ranked_single: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for conflict_m, seg_m, sp_m in sorted(ordered_spans, key=lambda r: (r[0], r[2]["duration"]), reverse=True):
            s_m0 = float(seg_m["source_start"])
            e_m0 = float(seg_m["source_end"])
            seg_dur_m = max(1.0, e_m0 - s_m0)
            spoiler_ceil_m = min(e_m0 - 15.0, s_m0 + 0.84 * seg_dur_m) if seg_dur_m >= 60.0 else max(s_m0 + 25.0, e_m0 - 2.0)
            if seg_dur_m >= 60.0 and spoiler_ceil_m > s_m0 + 20.0 and float(sp_m["end"]) > spoiler_ceil_m:
                continue
            en_m = measure(seg_m, sp_m["start"], sp_m["end"], ffmpeg)
            if en_m >= .02:
                rel_start_frac = (float(sp_m["start"]) - s_m0) / seg_dur_m
                if seg_dur_m >= 60.0:
                    mid_zone_bonus = 2.5 if 0.20 <= rel_start_frac <= 0.82 else 0.0
                    spoiler_pen = 4.0 if float(sp_m["end"]) > s_m0 + 0.84 * seg_dur_m else 0.0
                else:
                    mid_zone_bonus = 2.5 if float(sp_m["start"]) >= s_m0 + 0.40 * seg_dur_m else 0.0
                    spoiler_pen = 0.0
                dur_pref_bonus = 2.0 if 4.5 <= float(sp_m["duration"]) <= 7.6 else 0.0
                sc_m = conflict_m + mid_zone_bonus - spoiler_pen + dur_pref_bonus + 12 * en_m
                ranked_single.append((sc_m, seg_m, sp_m))
                if len(ranked_single) >= 16:
                    break
        built_fb: list[dict[str, Any]] = []
        for _, seg_m, sp_m in sorted(ranked_single, key=lambda item: item[0], reverse=True):
            a, b = sp_m["start"], sp_m["end"]
            cut = [w for w in seg_m["cut_words"] if a - 0.02 <= float(w.get("start", -1)) and float(w.get("end", -1)) <= b + 0.02]
            row = _build_hook_row(cut, seg_m, 1)
            if row is not None:
                row["cold_open_fallback"] = True
                built_fb.append(row)
        if built_fb:
            chosen_fb = max(
                built_fb,
                key=lambda r: (
                    _score_hook_text(r["text"])
                    + (3.0 if (r.get("lead_gap", 0.0) >= 0.08 and r.get("trail_gap", 0.0) >= 0.10) else (-1.5 if r.get("trail_gap", 0.0) < 0.05 else 0.0))
                    + 12.0 * float(r["cold_open_rms"])
                ),
            )
            print(f"[cold_open] v3_fallback_single=1 total={chosen_fb['duration']:.1f}s", flush=True)
            return [chosen_fb]
    scored = []
    for conflict, segment, span in sorted(candidates, key=lambda row: (row[0], row[2]["duration"]), reverse=True)[:12]:
        energy = measure(segment, span["start"], span["end"], ffmpeg)
        if energy >= .025:
            scored.append((conflict + 8 * energy, energy, segment, span))
    fb_counts = (2, 3, 4) if is_v3 else (3, 4, 5)
    fb_min_tot, fb_max_tot = (5.5, 16.0) if is_v3 else (18, 45)
    montages = (group for count in fb_counts for group in combinations(scored, count)
                if fb_min_tot <= sum(row[3]["duration"] for row in group) <= fb_max_tot)
    chosen = max(montages, key=lambda group: sum(row[0] for row in group) / len(group), default=())
    if not chosen and is_v3 and scored:
        picked = []
        tot_s = 0.0
        for row in sorted(scored, key=lambda r: r[0], reverse=True):
            dur_r = float(row[3]["duration"])
            if not picked or tot_s + dur_r <= 18.0:
                picked.append(row)
                tot_s += dur_r
            if len(picked) >= 3:
                break
        chosen = tuple(picked)
    ordered = []
    if chosen:
        strongest = max(chosen, key=lambda row: row[0])
        rest = sorted((row for row in chosen if row is not strongest), key=lambda row: row[3]["start"])
        ordered = [strongest, *rest]
    result = []
    for index, (_, energy, segment, span) in enumerate(ordered):
        a, b = span["start"], span["end"]
        cut = [word for word in segment["cut_words"] if a <= word["start"] < b]
        result.append({**{key: segment[key] for key in ("source_path", "source_id", "source_sha256", "source_time_offset",
                       "transcript", "evidence_ids", "evidence_attribution", "display_label") if key in segment},
                       "id": f"cold_open_{index + 1}", "beat_type": "hook", "source_start": a, "source_end": b,
                       "sentence_start": span["sentence_start"], "sentence_end": span["sentence_end"],
                       "duration": b - a, "text": span["text"], "evidence_quote": span["text"], "cold_open_rms": energy,
                       "cold_open_fallback": True,
                       "cut_words": cut, "cut_diagnostics": snap_cut(cut, [], a, b, start_preroll=0, end_postroll=0)})
    if result:
        print(f"[cold_open] fallback_clips={len(result)} total={sum(r['duration'] for r in result):.1f}s", flush=True)
    return result


def validate_long(project):
    segments = project.get("segments") or []
    mode = project.get("source_dialogue_mode")
    if not segments or mode not in {"single_source", "conversation_with_receipts", "trending_multi_clip"}:
        return ["Choose single_source, conversation_with_receipts, or trending_multi_clip and provide source dialogue."]
    if any(not isinstance(row, dict) or row.get("narration_path") or row.get("narration_text")
           for row in segments):
        return ["Every segment in the source-dialogue profile must retain original speech."]
    count = project.get("cold_open_count", 0)
    if count:
        min_hooks = 1 if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" else 3
        if (type(count) is not int or not min_hooks <= count <= 5 or count >= len(segments)
                or project.get("brand_bumper_after") != count
                or any(not row.get("cold_open_rms") or row.get("beat_type") != "hook" for row in segments[:count])):
            return ["Cold-open clips must precede the brand bumper and intact source body."]
        segments = segments[count:]
    if mode == "single_source":
        if project.get("allow_hybrid_commentary") is True:
            return [] if 1 <= len(segments) <= 4 else ["Hybrid single-source commentary requires 1 to 4 acts."]
        return [] if len(segments) == 1 else ["Single-source long form requires one intact passage."]
    if mode == "trending_multi_clip":
        src_ids = {str(r.get("source_id") or "").strip() for r in segments if str(r.get("source_id") or "").strip()}
        if not (2 <= len(segments) <= 4) or len(src_ids) < 2:
            return ["trending_multi_clip requires 2 to 4 acts spanning at least 2 distinct source videos."]
        return []
    receipts = [i for i, row in enumerate(segments) if row.get("beat_type") == "receipt"]
    if not receipts:
        return ["The conversation format needs a cue-linked receipt."]
    for index in receipts:
        receipt = segments[index]
        cue = " ".join(str(receipt.get("receipt_cue_quote") or "").casefold().split())
        if (not 0 < index < len(segments) - 1
                or receipt.get("receipt_cue_segment_id") != segments[index - 1].get("id")
                or not cue or cue not in " ".join(str(segments[index - 1].get("text") or "").casefold().split())
                or receipt.get("source_id") == segments[index - 1].get("source_id")
                or segments[index + 1].get("source_id") != segments[index - 1].get("source_id")
                or not str(receipt.get("receipt_purpose") or "").strip()):
            return ["Each receipt needs a different source, a quote from the preceding cue, an editorial purpose and a return to the conversation."]
    return []


def control_source(source):
    from klippingsa_drama_research import CONTROL_IDS

    url = urlsplit(source.get("original_url") or "")
    identity = parse_qs(url.query).get("v", [""])[0] or url.path.rstrip("/").rsplit("/", 1)[-1]
    return source.get("source_id") in CONTROL_IDS or identity in CONTROL_IDS


def receipt_filter(input_label, output_label, width, height, portrait, *, background=None):
    """Fit a source insert to an original ink matte without covering the source."""
    if portrait:
        box_height = round(height * .94 / 2) * 2
        box_width = round(box_height * 9 / 16 / 2) * 2
    else:
        box_width = round(width * .84 / 2) * 2
        box_height = round(height * .84 / 2) * 2
    fit = (f"[{input_label}]scale={box_width}:{box_height}:force_original_aspect_ratio=decrease:"
           "force_divisible_by=2:flags=lanczos")
    if background:
        graph = (f"{fit},setsar=1[insert];[{background}]scale={width}:{height}:"
                 f"force_original_aspect_ratio=decrease:force_divisible_by=2,"
                 f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:0x142344,setsar=1,"
                 f"eq=brightness=-0.18:saturation=0.65[spine];"
                 f"[spine][insert]overlay=(W-w)/2:(H-h)/2:shortest=1[{output_label}]")
    else:
        graph = f"{fit},pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:0x142344,setsar=1[{output_label}]"
    return graph, {"layout": "source_receipt", "fit_box": [box_width, box_height], "canvas": [width, height],
                   "background": "preceding_verified_spine_frame" if background else "ink_matte"}


def _font(size):
    from PIL import ImageFont

    for candidate in ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default(size=size)


def brand_intermediate(output, *, width, height, fps, outro, ffmpeg, montage=False, body_duration_s=None):
    """Generate original brand art and music using bundled obsidian-gold KlippingSA assets."""
    from PIL import Image, ImageDraw

    is_v3_brand = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    clean_outro = os.environ.get("SA_BOT_KLIPPINGSA_CLEAN_OUTRO") == "1"
    if outro:
        if clean_outro:
            seconds = 2.0
        elif is_v3_brand and body_duration_s is not None:
            bd = float(body_duration_s)
            if bd < 180.0:
                seconds = OUTRO_V3_SHORT_SECONDS
            elif bd < 300.0:
                seconds = OUTRO_V3_MID_SECONDS
            else:
                seconds = OUTRO_SECONDS
        elif body_duration_s is not None and float(body_duration_s) < 75.0:
            seconds = OUTRO_SHORT_LONG_SECONDS
        else:
            seconds = OUTRO_SECONDS
    elif montage:
        seconds = MONTAGE_BUMP_V3_SECONDS if is_v3_brand else MONTAGE_BUMP_SECONDS
    else:
        seconds = BUMP_SECONDS
    brand_dir = Path(__file__).resolve().parent / "assets/klippingsa_brand"
    outro_clip = brand_dir / "klippingsa_outro_long.mp4"
    wordmark_png = brand_dir / "klippingsa_wordmark.png"
    music_bed = brand_dir / "klippingsa_music_bed.m4a"

    if outro and outro_clip.is_file() and not clean_outro:
        pad_s = float(seconds) + 1.0
        v_fade_d = 0.85 if float(seconds) >= 8 else 1.05
        a_fade_d = 1.00 if float(seconds) >= 8 else 1.15
        v_fade_st = max(0.0, float(seconds) - v_fade_d)
        fade_st = max(0.0, float(seconds) - (1.15 if float(seconds) >= 8 else 1.20))
        vf_outro = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:0x0B0F17,"
            f"tpad=stop_mode=clone:stop_duration={pad_s:.2f},fps={fps},"
            f"fade=t=in:st=0:d=0.35,fade=t=out:st={v_fade_st:.2f}:d={v_fade_d:.2f},format=yuv420p,setsar=1"
        )
        cmd_outro = [ffmpeg, "-nostdin", "-v", "error", "-n", "-i", str(outro_clip)]
        outro_bed = music_bed
        outro_vol = 0.22
        try:
            from klippingsa_viral_inserts import ensure_studio_bed_wav
            outro_bed = ensure_studio_bed_wav(output.parent)
            outro_vol = 0.30 if is_v3_brand else 0.45
        except Exception:
            pass
        if outro_bed.is_file():
            out_a_in = 0.85 if is_v3_brand else 0.18
            out_a_fade_d = 1.60 if is_v3_brand else a_fade_d
            out_a_fade_st = max(0.0, float(seconds) - out_a_fade_d)
            out_lp = 3600 if is_v3_brand else 8500
            cmd_outro += [
                "-stream_loop", "-1", "-i", str(outro_bed),
                "-map", "0:v:0", "-map", "1:a:0",
                "-t", str(seconds),
                "-vf", vf_outro,
                "-af", f"highpass=f=45,lowpass=f={out_lp},volume={outro_vol:.2f},afade=t=in:st=0:d={out_a_in:.2f},afade=t=out:st={out_a_fade_st:.2f}:d={out_a_fade_d:.2f}",
            ]
        else:
            cmd_outro += [
                "-t", str(seconds),
                "-vf", vf_outro,
                "-af", f"apad=pad_dur={pad_s:.2f},afade=t=in:st=0:d=0.18,afade=t=out:st={fade_st:.2f}:d={a_fade_d:.2f}",
            ]
        cmd_outro += [
            "-c:v", "libx264", "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p",
            "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", str(output),
        ]
        subprocess.run(cmd_outro, capture_output=True, check=True, timeout=100)
        return seconds

    image_path = output.with_suffix(".png")
    if wordmark_png.is_file():
        frame = Image.new("RGBA", (width, height), "#0B0F17")
        draw = ImageDraw.Draw(frame)
        draw.ellipse((width * .18, height * .10, width * .82, height * .90), fill="#131B2B")
        draw.rectangle((0, 0, width, max(3, round(height * .006))), fill="#FFD047")
        draw.rectangle((0, height - max(3, round(height * .006)), width, height), fill="#FFD047")
        with Image.open(wordmark_png) as wm:
            wm_rgba = wm.convert("RGBA")
            target_w = round(width * .54)
            target_h = max(1, round(wm_rgba.height * (target_w / max(1, wm_rgba.width))))
            wm_scaled = wm_rgba.resize((target_w, target_h), Image.Resampling.LANCZOS)
        wm_x = (width - target_w) // 2
        wm_y = round(height * (.38 if outro else .44)) - target_h // 2
        frame.alpha_composite(wm_scaled, (wm_x, wm_y))
        tag = "SUBSCRIBE FOR THE NEXT STORY" if outro else "THE STORY, STRAIGHT FROM THE KLIPS"
        tag_y = wm_y + target_h + round(height * .085)
        draw.text((width // 2, tag_y), tag, font=_font(max(18, int(height * .034))), fill="#FFD047", anchor="mm")
        frame.convert("RGB").save(image_path)
    else:
        frame = Image.new("RGB", (width, height), "#0B0F17")
        draw = ImageDraw.Draw(frame)
        draw.polygon([(width * .83, 0), (width, 0), (width, height), (width * .66, height)], fill="#141C2E")
        draw.rectangle((width * .10, height * .33, width * .105, height * .65), fill="#FFD047")
        draw.text((width * .13, height * .44), "KlippingSA", font=_font(int(height * .13)),
                  fill="#FFF6DC", anchor="lm")
        if outro:
            draw.text((width * .135, height * .61), "Subscribe for the next story", font=_font(int(height * .038)),
                      fill="#FFD047", anchor="lm")
        frame.save(image_path)

    sting_wav = None
    try:
        from klippingsa_viral_inserts import ensure_bumper_sting_wav
        if not outro:
            sting_wav = ensure_bumper_sting_wav(output.parent)
    except Exception:
        sting_wav = None

    if sting_wav is not None and sting_wav.is_file():
        audio_input = str(sting_wav)
        if is_v3_brand and not outro and montage:
            af = (
                f"highpass=f=35,lowpass=f=4500,volume=0.38,"
                f"afade=t=in:st=0:d=0.02,afade=t=out:st={max(0.0, float(seconds) - 0.18):.2f}:d=0.18"
            )
        else:
            af = f"highpass=f=35,lowpass=f=4500,volume=0.52,afade=t=in:st=0:d=0.05,afade=t=out:st={max(0.0, seconds - 0.30):.2f}:d=0.30"
        audio_opts = ["-stream_loop", "-1", "-i", audio_input]
    elif music_bed.is_file():
        audio_input = str(music_bed)
        af = f"highpass=f=45,lowpass=f=9000,volume=0.24,afade=t=in:st=0:d=0.08,afade=t=out:st={max(0.0, seconds - 0.35):.2f}:d=0.35"
        audio_opts = ["-stream_loop", "-1", "-ss", "1.5", "-i", audio_input]
    else:
        audio_path = output.with_suffix(".wav")
        rate = 48000
        hits = (.10, .54, 1.31) if not outro else (.12, .43, .87, 1.73, 2.61, 3.05, 3.90, 4.33)
        notes = (52, 49, 59, 55)
        samples = array("h")
        for index in range(int(round(rate * float(seconds)))):
            t = index / rate
            value = 0.0
            for i, hit in enumerate(hits):
                age = t - hit
                if 0 <= age < .4:
                    phase = math.tau * (notes[i % len(notes)] * age + 2.5 * (1 - math.exp(-35 * age)))
                    value += .13 * min(1, age / .009) * math.exp(-9 * age) * (math.sin(phase) + .2 * math.sin(2 * phase))
            samples.append(int(32767 * value * min(1, (seconds - t) / .35)))
        with wave_open(str(audio_path), "wb") as wave:
            wave.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            wave.writeframes(samples.tobytes())
        audio_input = str(audio_path)
        af = "anull"
        audio_opts = ["-i", audio_input]

    bump_fade = (
        f"fade=t=in:st=0:d=0.14,fade=t=out:st={max(0.0, float(seconds) - 0.30):.2f}:d=0.30"
        if outro
        else (
            f"fade=t=out:st={max(0.0, float(seconds) - 0.14):.2f}:d=0.14"
            if (is_v3_brand and montage)
            else f"fade=t=in:st=0:d=0.14,fade=t=out:st={max(0.0, float(seconds) - 0.24):.2f}:d=0.24"
        )
    )
    z_expr = "1.28-0.26*min(1,on/8)" if (is_v3_brand and not outro and montage) else "1.22-0.20*min(1,on/12)"
    vf = (
        f"scale={width * 2}:{height * 2},zoompan=z='{z_expr}':d=1:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps},"
        f"{bump_fade},format=yuv420p"
    )
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-n", "-loop", "1", "-framerate", str(fps),
                    "-i", str(image_path), *audio_opts, "-t", str(seconds),
                    "-vf", vf, "-af", af,
                    "-c:v", "libx264", "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", str(output)],
                   capture_output=True, check=True, timeout=100)
    return seconds


def thumbnail(project, destination, *, ffmpeg):
    from klippingsa_thumbnail import render_thumbnail

    return render_thumbnail(project, destination, ffmpeg=ffmpeg)


_PROOFREAD_SLANG_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^iplan$", re.I), "iPlan"),
    (re.compile(r"^umbil[uo]$", re.I), "Umbilo"),
    (re.compile(r"^lamontvill[ea]?$", re.I), "Lamontville"),
    (re.compile(r"^usykes?$", re.I), "uSykes"),
    (re.compile(r"^as['’]?phuze$", re.I), "As'phuze"),
    (re.compile(r"^ukut[iy]$", re.I), "ukuthi"),
    (re.compile(r"^thuk[sz]in$", re.I), "Thukzin"),
    (re.compile(r"^shaba$", re.I), "Shabba"),
    (re.compile(r"^shaba['’]s$", re.I), "Shabba's"),
    (re.compile(r"^moet$", re.I), "Moët"),
)


_SHORT_SENTENCE_CLOSERS = "\"'”’)]}"
_WE_ARISE_CLAUSE_NEXT = frozenset({
    "that", "what", "how", "why", "when", "who", "where", "he", "she", "they", "it", "there", "you", "we",
})
_SEXUAL_CONFUSION_NOUNS = frozenset({"abuse", "assault", "harassment", "misconduct", "violence", "exploitation"})
_MOET_CTX_WORDS = frozenset({
    "bottle", "bottles", "champagne", "pop", "popped", "popping", "club", "table", "vip",
    "drink", "drinks", "drinking", "alcohol", "wine", "bar", "hennessy", "azul", "belaire",
    "ordered", "buying", "bought", "pouring", "sipped", "sipping", "rand", "rands", "section",
})
_NON_POLITICAL_SA_CREATOR_CUES = frozenset({
    "shabba", "macg", "podcast", "chillers", "sol", "phenduka", "roast", "spreading",
    "humours", "sonwabile", "cyan", "boujee", "l-tido", "ltido", "seemo", "yanda",
    "flight", "missed", "club", "tallassmo", "zaba", "maphorisa", "kabza",
})


def snap_short_sentence_window(
    words: list[dict[str, Any]],
    start: float,
    end: float,
    *,
    min_duration: float = 18.0,
    max_duration: float = 58.0,
    pause_s: float = 0.30,
) -> tuple[float, float, dict[str, Any]]:
    """Snap a Short [start, end] window strictly to sentence boundaries (.!? or >=0.30s pause)."""
    from cut_scorer import is_inside_word

    s_req, e_req = max(0.0, float(start or 0.0)), max(0.0, float(end or 0.0))
    ws = sorted(
        [
            w for w in (words or [])
            if isinstance(w, dict) and float(w.get("end", 0.0) or 0.0) > float(w.get("start", 0.0) or 0.0)
        ],
        key=lambda item: (float(item["start"]), float(item["end"])),
    )
    if not ws or e_req <= s_req:
        return round(s_req, 3), round(e_req, 3), {"snapped": False, "reason": "no_words"}

    def _tok(w: dict[str, Any]) -> str:
        return str(w.get("word") or w.get("text") or "").strip()

    def _ends_sentence(idx: int) -> bool:
        if idx >= len(ws) - 1:
            return True
        t_clean = _tok(ws[idx]).rstrip(_SHORT_SENTENCE_CLOSERS)
        if t_clean.endswith((".", "!", "?")):
            return True
        gap = float(ws[idx + 1]["start"]) - float(ws[idx]["end"])
        return gap >= float(pause_s)

    def _starts_sentence(idx: int) -> bool:
        return idx == 0 or _ends_sentence(idx - 1)

    sent_starts = [i for i in range(len(ws)) if _starts_sentence(i)]
    sent_ends = [i for i in range(len(ws)) if _ends_sentence(i)]
    if not sent_starts or not sent_ends:
        return round(s_req, 3), round(e_req, 3), {"snapped": False, "reason": "no_boundaries"}

    def _clean_start_time(idx: int) -> float:
        w0 = float(ws[idx]["start"])
        if idx == 0:
            return max(0.0, w0 - min(0.08, w0 * 0.5))
        prev_end = float(ws[idx - 1]["end"])
        gap = max(0.0, w0 - prev_end)
        pad = min(0.08, max(0.0, gap * 0.40)) if gap >= 0.04 else 0.0
        t_cand = max(prev_end + 0.015 if gap >= 0.03 else w0, w0 - pad)
        if is_inside_word(t_cand, ws):
            t_cand = w0
        return round(max(0.0, t_cand), 3)

    def _clean_end_time(idx: int) -> float:
        w1 = float(ws[idx]["end"])
        if idx >= len(ws) - 1:
            return round(w1 + 0.14, 3)
        next_start = float(ws[idx + 1]["start"])
        gap = max(0.0, next_start - w1)
        pad = min(0.16, max(0.0, gap * 0.50)) if gap >= 0.04 else 0.0
        t_cand = min(next_start - 0.015 if gap >= 0.03 else w1, w1 + pad)
        if is_inside_word(t_cand, ws):
            t_cand = w1
        return round(max(w1, t_cand), 3)

    req_dur = max(1.0, e_req - s_req)
    eff_min = min(float(min_duration), max(6.0, req_dur * 0.72))
    eff_max = max(float(max_duration), eff_min + 4.0)

    # Check if s_req is already aligned on a sentence start without sitting mid-word
    first_ov = next((i for i, w in enumerate(ws) if float(w["end"]) > s_req + 0.02), None)
    last_ov = next((i for i in range(len(ws) - 1, -1, -1) if float(ws[i]["start"]) < e_req - 0.02), None)

    best_start_idx = None
    if (
        first_ov is not None
        and not is_inside_word(s_req, ws)
        and _starts_sentence(first_ov)
        and abs(float(ws[first_ov]["start"]) - s_req) <= 0.45
    ):
        best_start_idx = first_ov
    else:
        near_starts = [
            i for i in sent_starts
            if s_req - 9.0 <= float(ws[i]["start"]) <= s_req + 9.0
        ] or [min(sent_starts, key=lambda i: abs(float(ws[i]["start"]) - s_req))]
        _glue_openers = frozenset({"so", "and", "but", "or", "um", "uh", "well", "anyway", "anyways"})
        best_start_idx = min(
            near_starts,
            key=lambda i: (
                abs(float(ws[i]["start"]) - s_req)
                + (0.35 if re.sub(r"[\W_]+", "", _tok(ws[i])).casefold() in _glue_openers else 0.0)
            ),
        )

    new_s0 = _clean_start_time(best_start_idx)

    if (
        last_ov is not None
        and last_ov >= best_start_idx
        and not is_inside_word(e_req, ws)
        and _ends_sentence(last_ov)
        and abs(float(ws[last_ov]["end"]) - e_req) <= 0.45
        and eff_min <= (_clean_end_time(last_ov) - new_s0) <= eff_max
    ):
        best_end_idx = last_ov
    else:
        valid_ends = [
            i for i in sent_ends
            if i >= best_start_idx and eff_min <= (_clean_end_time(i) - new_s0) <= eff_max
        ]
        if not valid_ends:
            valid_ends = [
                i for i in sent_ends
                if i >= best_start_idx and (_clean_end_time(i) - new_s0) <= eff_max
            ]
        if not valid_ends:
            valid_ends = [i for i in sent_ends if i >= best_start_idx]
        if not valid_ends:
            return round(s_req, 3), round(e_req, 3), {"snapped": False, "reason": "no_end_boundary"}
        best_end_idx = min(
            valid_ends,
            key=lambda i: (
                abs(float(ws[i]["end"]) - e_req)
                + (0.4 if float(ws[i]["end"]) < e_req - 0.35 else 0.0)
            ),
        )

    new_e0 = _clean_end_time(best_end_idx)
    if new_e0 <= new_s0 + 4.0:
        return round(s_req, 3), round(e_req, 3), {"snapped": False, "reason": "window_too_short"}
    return new_s0, new_e0, {
        "snapped": True,
        "start_word": _tok(ws[best_start_idx]),
        "end_word": _tok(ws[best_end_idx]),
        "orig_start": round(s_req, 3),
        "orig_end": round(e_req, 3),
    }


def enforce_window_word_alignment(
    words: list[dict[str, Any]],
    start_s: float,
    end_s: float,
    *,
    min_overlap_frac: float = 0.55,
) -> tuple[list[dict[str, Any]], int]:
    """Enforce monotonic, strictly in-[start_s, end_s] aligned word timestamps (zero boundary bleed)."""
    s0, e0 = float(start_s), float(end_s)
    if not words or e0 <= s0:
        return [], 0

    fixes = 0
    aligned: list[dict[str, Any]] = []
    last_end = s0
    for w in sorted(
        (dict(item) for item in words if isinstance(item, dict)),
        key=lambda item: (float(item.get("start", 0.0) or 0.0), float(item.get("end", 0.0) or 0.0)),
    ):
        tok = str(w.get("word") or w.get("text") or "").strip()
        if not tok:
            continue
        ws = float(w.get("start", 0.0) or 0.0)
        we = float(w.get("end", 0.0) or 0.0)
        if we <= ws or we <= s0 or ws >= e0:
            continue
        dur = max(0.01, we - ws)
        ov = max(0.0, min(we, e0) - max(ws, s0))
        if (ov / dur) < float(min_overlap_frac):
            fixes += 1
            continue
        new_ws = max(s0, last_end, ws)
        new_we = min(e0, we)
        if new_we <= new_ws:
            if new_ws + 0.02 <= e0:
                new_we = new_ws + 0.02
            else:
                fixes += 1
                continue
        new_ws_r = round(new_ws, 3)
        new_we_r = round(new_we, 3)
        if abs(new_ws_r - ws) > 0.002 or abs(new_we_r - we) > 0.002:
            fixes += 1
        w["start"] = new_ws_r
        w["end"] = new_we_r
        w["word"] = tok
        w["text"] = tok
        aligned.append(w)
        last_end = max(last_end, new_we_r)
    return aligned, fixes


def proofread_sa_transcript_words(
    words: list[dict[str, Any]],
    *,
    title: str = "",
    topic: str = "",
    api_key: str = "",
    gemini_fn=None,
    extra_asr_corrections: dict[str, str] | None = None,
) -> int:
    """Single-call $0 Gemini SA slang/isiZulu/proper-noun subtitle proofread pass (in-place, preserves timestamps)."""
    import json

    if not words:
        return 0
    fixes = 0
    sa_ctx_words = {"ke", "ya", "ne", "bro", "ntwana", "mfethu", "outie", "hola", "ukuthi", "wena", "daar"}
    raw_lows = [re.sub(r"[^a-z0-9'’-]+", "", str(w.get("word") or w.get("text") or "").casefold()) for w in words]
    has_sa_ctx = sum(1 for tok in raw_lows if tok in sa_ctx_words) >= 2

    def _apply_tok(idx: int, replacement: str) -> bool:
        nonlocal fixes
        rep = re.sub(r"\s+", " ", str(replacement or "")).strip()
        if (
            not rep
            or len(rep.split()) > 3
            or len(rep) > 36
            or "[" in rep
            or "]" in rep
            or "speaking vernac" in rep.casefold()
            or not re.search(r"[\w']", rep)
        ):
            return False
        row = words[idx]
        old = str(row.get("word") or row.get("text") or "").strip()
        if not old or rep == old:
            return False
        lead_p = re.match(r"^[^\w*]*", old).group(0)
        trail_p = re.search(r"[^\w*]*$", old).group(0)
        # Preserve original trailing punctuation if LLM didn't carry it over
        if trail_p and not rep.endswith(tuple(".!?,;:")) and not rep.endswith("]"):
            rep_final = f"{lead_p}{rep}{trail_p}"
        else:
            rep_final = rep
        if rep_final != old:
            row["word"] = rep_final
            row["text"] = rep_final
            raw_lows[idx] = re.sub(r"[^a-z0-9'’-]+", "", rep_final.casefold())
            fixes += 1
            return True
        return False

    # Deterministic learned whole-word ASR corrections (applied before built-in & Gemini rules)
    extra_map: dict[str, str] = {}
    if isinstance(extra_asr_corrections, dict):
        for raw_k, raw_v in extra_asr_corrections.items():
            k_cf = re.sub(r"^[^\w*]+|[^\w*]+$", "", str(raw_k or "").strip()).casefold()
            v_cln = re.sub(r"\s+", " ", str(raw_v or "").strip())
            if k_cf and v_cln and k_cf != v_cln.casefold():
                extra_map[k_cf] = v_cln
    if extra_map:
        for i, row in enumerate(words):
            old = str(row.get("word") or row.get("text") or "").strip()
            if not old:
                continue
            core = re.sub(r"^[^\w*]+|[^\w*]+$", "", old)
            core_low = core.casefold()
            if core_low in extra_map:
                _apply_tok(i, extra_map[core_low])
            elif core_low.endswith(("'s", "’s")) and core_low[:-2] in extra_map:
                poss_sfx = core[-2:]
                _apply_tok(i, f"{extra_map[core_low[:-2]]}{poss_sfx}")

    # Deterministic baseline SA spelling & homophone guardrails
    from difflib import SequenceMatcher

    title_low = f"{title} {topic}".casefold()
    protect_ltido = bool(re.search(r"\b(?:l[\s-]*tido|tido|nota|hip[\s-]*hop)\b", title_low))
    protect_juju = bool(re.search(r"\b(?:juju|julius|malema|eff|parliament|state\s+capture)\b", title_low)) or (
        "juju" in title_low or "malema" in raw_lows or "julius" in raw_lows or "eff" in raw_lows
    )
    protect_melissa = "melissa" in title_low
    has_creator_ctx = has_sa_ctx or any(
        cue in title_low or cue in raw_lows for cue in _NON_POLITICAL_SA_CREATOR_CUES
    )
    _MALE_SA_ARTISTS = frozenset({"maphorisa", "phori", "porry", "kabza", "zaba", "macg", "sonwabile", "phenduka", "thukzin"})
    _COMMON_ENGLISH_GUARD = frozenset({
        "brand", "party", "story", "video", "music", "money", "world", "people", "sound",
        "stage", "crowd", "night", "south", "black", "white", "right", "light", "first",
        "after", "about", "their", "there", "where", "could", "would", "should", "every",
        "never", "under", "again", "being", "doing", "going", "thank", "thanks", "great",
        "happy", "sorry", "funny", "crazy", "today", "month", "years", "times", "place",
        "start", "point", "group", "check", "watch", "speak", "spoke", "heard", "voice",
        "album", "shows", "songs", "broke", "claim", "claims", "phone", "water", "power",
        "peace", "fight", "heart", "truth", "house", "court", "judge", "woman", "women",
        "young", "thing", "things", "these", "those", "which", "while", "other", "still",
        "before", "during", "between", "through", "another", "someone", "nothing", "everyone",
        "africa", "shorts", "podcast", "concert", "facing", "massive", "backlash", "breaks",
        "silence", "emotional", "interview",
    })
    _anchor_map: list[tuple[str, str, str]] = []
    _seen_anchors: set[str] = set()
    for raw_anc in re.findall(r"\b[A-Z][A-Za-z'’-]{4,}\b", f"{title} {topic}"):
        anc_clean = re.sub(r"['’]s$", "", raw_anc).strip()
        anc_low = anc_clean.casefold()
        if len(anc_clean) < 5 or anc_low in _seen_anchors or anc_low in _COMMON_ENGLISH_GUARD:
            continue
        _seen_anchors.add(anc_low)
        anc_skel = re.sub(r"[aeiou]", "", anc_low)
        _anchor_map.append((anc_clean, anc_low, anc_skel))

    for i, row in enumerate(words):
        old = str(row.get("word") or row.get("text") or "").strip()
        if not old:
            continue
        core = re.sub(r"^[^\w*]+|[^\w*]+$", "", old)
        for pat, canon in _PROOFREAD_SLANG_RULES:
            if pat.fullmatch(core):
                _apply_tok(i, canon)
                break
        old = str(row.get("word") or row.get("text") or "").strip()
        core = re.sub(r"^[^\w*]+|[^\w*]+$", "", old)
        core_low = core.casefold()
        has_poss = core_low.endswith(("'s", "’s"))
        base_core = core[:-2] if has_poss else core
        poss_sfx = core[-2:] if has_poss else ""
        base_low = base_core.casefold()
        prev_t = raw_lows[i - 1] if i > 0 else ""
        nxt_t = raw_lows[i + 1] if i + 1 < len(raw_lows) else ""
        win = set(raw_lows[max(0, i - 8) : min(len(raw_lows), i + 9)])
        if base_low == "patoria":
            _apply_tok(i, f"Pretoria{poss_sfx}")
        elif base_low in {"bantubico", "bantubiko"}:
            _apply_tok(i, f"Bantu Biko{poss_sfx}")
        elif base_low == "banelinda":
            _apply_tok(i, f"Banele Ndaba{poss_sfx}")
        elif base_low == "brindi" and "brandy" in title_low:
            _apply_tok(i, f"Brandy{poss_sfx}")
        elif core_low == "gay" and has_sa_ctx:
            if prev_t in {"ne", "mo", "ya", "hola", "bro", "ntwana", "le", "so"} or nxt_t in {"le", "mo", "wena", "bro", "ntwana", "manje"}:
                _apply_tok(i, "ke")
        elif not protect_ltido and re.fullmatch(r"l[\s-]*tido", core_low):
            if has_sa_ctx or win.intersection({"le", "hola", "ke", "ntwana", "outie", "mfethu", "daar"}):
                _apply_tok(i, "le outie")
        elif core_low in {"chai", "chayi"} and prev_t not in {"iced", "green", "drink", "cup"} and nxt_t not in {"tea", "latte", "spiced"}:
            if has_sa_ctx or prev_t in {"its", "it's", "no", "ah", "ey", "eish", "bro", "ya", "ne"} or nxt_t in {"boys", "manje", "bro", "mfethu", "wena", "no"}:
                _apply_tok(i, "hayi")
        elif core_low == "ibed" and (old.isupper() or has_sa_ctx):
            _apply_tok(i, "I bet")
        elif core_low == "she" and prev_t in _MALE_SA_ARTISTS:
            _apply_tok(i, "he")
        elif core_low in {"juju", "juju's", "juju’s"} and not protect_juju:
            if (
                prev_t not in {"black", "evil", "bad", "dark", "using", "use", "doing"}
                and not win.intersection({"witchcraft", "muthi", "voodoo", "spell"})
                and (has_creator_ctx or "dudu" in win or (core[:1].isupper() and ("shabba" in title_low or "shabba" in win)))
            ):
                _apply_tok(i, "Dudu's" if has_poss else "Dudu")
        elif core_low == "melissa" and not protect_melissa:
            if win.intersection(_MOET_CTX_WORDS) or any(w_k in title_low for w_k in ("bottle", "champagne", "club", "moët", "moet")):
                _apply_tok(i, "Moët")
        elif core_low == "actual" and nxt_t in _SEXUAL_CONFUSION_NOUNS:
            # Whisper frequently mishears "sexual abuse/assault/harassment" as "actual abuse"
            if prev_t not in {"alleged", "proven", "verified"} and (
                prev_t in {"and", "or", "physical", "emotional", "verbal", "domestic", "any", "the", "of"}
                or "abuse" in title_low
                or "assault" in title_low
                or win.intersection({"physical", "emotional", "verbal", "domestic", "rape", "traumatized"})
            ):
                _apply_tok(i, "sexual")
        elif core_low == "arise" and prev_t == "we" and nxt_t in _WE_ARISE_CLAUSE_NEXT:
            _apply_tok(i, "realize")
        elif (
            _anchor_map
            and len(base_core) >= 5
            and base_core.isalpha()
            and not (base_core.islower() and base_low in _COMMON_ENGLISH_GUARD)
            and base_low not in _COMMON_ENGLISH_GUARD
        ):
            base_skel = re.sub(r"[aeiou]", "", base_low)
            for anc_clean, anc_low, anc_skel in _anchor_map:
                if base_low == anc_low or base_low[0] != anc_low[0]:
                    continue
                ratio = SequenceMatcher(None, base_low, anc_low).ratio()
                if (base_skel == anc_skel and ratio >= 0.66) or ratio >= 0.80:
                    _apply_tok(i, f"{anc_clean}{poss_sfx}")
                    break

    # Deterministic joined-token glitch splits + stray mid-clause comma cleanup (runs before LLM step too)
    _MERGED_TOKEN_SPLITS = {
        "himfat": "him at",
        "herfat": "her at",
        "themall": "them all",
        "dropit": "drop it",
        "inthe": "in the",
        "onthe": "on the",
        "tothe": "to the",
        "atthe": "at the",
        "ofthe": "of the",
    }
    _TIGHT_NEXT_OBJ = frozenset({
        "him", "her", "them", "me", "us", "you", "it", "this", "that", "at", "to", "in", "on", "for", "with",
    })

    def _cleanup_tokens() -> None:
        nonlocal fixes
        for i_c, r_c in enumerate(words):
            raw_c = str(r_c.get("word") or r_c.get("text") or "").strip()
            if not raw_c:
                continue
            lead_c = re.match(r"^[^\w*]*", raw_c).group(0)
            trail_c = re.search(r"[^\w*]*$", raw_c).group(0)
            core_c = raw_c[len(lead_c):len(raw_c) - len(trail_c) if trail_c else len(raw_c)]
            if core_c.casefold() in _MERGED_TOKEN_SPLITS:
                sp = _MERGED_TOKEN_SPLITS[core_c.casefold()]
                if core_c.isupper():
                    sp_out = sp.upper()
                elif core_c[:1].isupper():
                    parts_sp = sp.split()
                    sp_out = " ".join([parts_sp[0].capitalize(), *parts_sp[1:]])
                else:
                    sp_out = sp
                cand_c = f"{lead_c}{sp_out}{trail_c}"
                if cand_c != raw_c:
                    r_c["word"] = cand_c
                    r_c["text"] = cand_c
                    fixes += 1
                    raw_c = cand_c
            # Strip stray mid-clause comma right before a tight object/preposition (<0.14s gap)
            if raw_c.endswith(",") and i_c + 1 < len(words):
                nxt_r = words[i_c + 1]
                nxt_core = re.sub(r"[^a-z0-9]+", "", str(nxt_r.get("word") or nxt_r.get("text") or "").casefold())
                gap_s = float(nxt_r.get("start", 0.0)) - float(r_c.get("end", 0.0))
                if gap_s < 0.14 and any(nxt_core == o or nxt_core.startswith(o) for o in _TIGHT_NEXT_OBJ if len(o) >= 2):
                    stripped = raw_c.rstrip(",").strip()
                    if stripped and stripped != raw_c:
                        r_c["word"] = stripped
                        r_c["text"] = stripped
                        fixes += 1

    _cleanup_tokens()

    if len(words) < 4:
        return fixes

    if gemini_fn is None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return fixes
        try:
            import klippingsa_gemini_pool
            keys = klippingsa_gemini_pool.get_api_keys(api_key)
            if not keys:
                return fixes
        except Exception:
            return fixes

    indexed_slice = words[:750]
    numbered = " ".join(
        f"[{idx}]{str(w.get('word') or w.get('text') or '').strip()}"
        for idx, w in enumerate(indexed_slice)
        if str(w.get("word") or w.get("text") or "").strip()
    )
    prompt = (
        "You are a South African multilingual subtitle proofreader (English, isiZulu, Sesotho/Setswana, Tsotsitaal/Kasi slang, SA music & pop-culture names).\n"
        f"Title: {title[:120]}\nTopic: {topic[:90]}\n\n"
        "Inspect the indexed Whisper tokens below and return ONLY genuine ASR mishearings to fix:\n"
        "1) Fix SA slang/isiZulu/proper nouns & brands when misheard in English ASR: e.g. 'ke' (NEVER 'gay'!), "
        "'le outie' (NEVER 'L-Tido' unless actually discussing rapper L-Tido!), 'hayi'/'sharp' (NEVER 'chai'!), "
        "'I bet'/'ebheda' (NEVER 'IBED'!), 'Shabba' (NEVER 'Shaba'!), 'Dudu' (NEVER 'Juju' unless discussing Julius Malema!), "
        "'Moët' (NEVER 'Melissa' in club/bottle contexts!), 'hola', 'ukuthi', \"As'phuze\", "
        "'Umbilo', 'Lamontville', 'uSykes', 'LVMH', 'iPlan', 'Dlala Thukzin', 'DJ Maphorisa' ('Phori'/'Porry').\n"
        "2) Watch for phonetically misheard English words in context: e.g. 'actual' -> 'sexual' in 'physical and sexual abuse/assault', "
        "'scrape' when misheard for 'rape'/'escape'/'script', and 'we arise' when misheard for 'we realize'/'where I'/'we are his'.\n"
        "3) Male artist pronoun guard: DJ Maphorisa / Phori, Kabza, Zaba, MacG, Sol Phenduka, Shabba, and Sonwabile are male — fix ASR 'she'/'her' errors back to 'he'/'him'/'his' when directly referring to them.\n"
        "4) Keep non-English South African phrases as natural transliterated words or skip them cleanly — NEVER insert '[speaking Vernac]' or bracketed placeholder tags.\n"
        "5) Do NOT rewrite normal spoken English grammar or invent new words — only fix genuine ASR mishearings.\n\n"
        f"TOKENS:\n{numbered[:18000]}"
    )
    schema = {
        "type": "object",
        "properties": {
            "replacements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "idx": {"type": "integer"},
                        "word": {"type": "string"},
                    },
                    "required": ["idx", "word"],
                },
            }
        },
        "required": ["replacements"],
    }
    try:
        if gemini_fn is not None:
            parsed = gemini_fn(prompt, schema)
        else:
            import klippingsa_gemini_pool
            keys = klippingsa_gemini_pool.get_api_keys(api_key)
            if not keys:
                return fixes
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.0,
                    "maxOutputTokens": 4096,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                    "thinkingConfig": {"thinkingLevel": "LOW"},
                },
            }
            raw, _m, _k = klippingsa_gemini_pool.generate_content(payload, primary_key=keys[0], timeout=45.0)
            txt = klippingsa_gemini_pool.extract_text(raw)
            parsed = json.loads(txt) if txt else {}
        if isinstance(parsed, dict):
            reps = parsed.get("replacements") or []
            max_edits = max(3, int(len(indexed_slice) * 0.15))
            for item in reps[:max_edits]:
                if not isinstance(item, dict):
                    continue
                try:
                    idx = int(item.get("idx", -1))
                except (TypeError, ValueError):
                    continue
                if 0 <= idx < len(indexed_slice):
                    _apply_tok(idx, str(item.get("word") or ""))
    except Exception:
        pass
    _cleanup_tokens()
    return fixes
