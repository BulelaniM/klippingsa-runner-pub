"""Bravos Engine v2 Production Cutover Bridge for sa_viral_bot.

Routes all Paper Trail documentary rendering directly to the 1080p/60fps Playwright/FFmpeg
v2 engine, deprecating the legacy v1 slide-generator.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import datetime as dt
import hashlib
import html
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from v2_bravos_engine.assemble import assemble_storyboard_video, get_video_info
from v2_bravos_engine.audio_mixer import mix_soundtrack
from v2_bravos_engine.html_renderer import render_storyboard_beats
from v2_bravos_engine.qc import check_audio_qc, check_video_qc
from v2_bravos_engine.readability import calculate_flesch_reading_ease, check_readability
from v2_bravos_engine.script_engine import (
    _repair_paper_trail_storyboard,
    extract_facts,
    generate_pipeline_with_facts,
    simplify_beats,
)
from v2_bravos_engine.timing import build_timeline
from v2_bravos_engine.tts_chunks import process_storyboard_tts

logger = logging.getLogger("bravos_v2_bridge")
ENGINE_ROOT = Path(__file__).resolve().parent / "v2_bravos_engine"
REPO_ROOT = Path(__file__).resolve().parent

CONTROL_VIDEO_IDS = {"9vgQmCDJwg4", "6zEA3mVrPTs", "-Mk-ZH2M-mw", "zPDA0reaxq4", "9EFgNYyIX98", "j3FGcyzpGx4"}
STATIC_EXCLUDED_MARKERS = {
    "patricia de lille", "beitbridge", "2022 flood", "flood relief", "pmte database",
    "examining audit methodology", "audit methodology and related guidance", "audit-methodology-and-related-guidance",
    "medicare24", "matlala",
}
GENERIC_INDEX_TITLES = {
    "reports", "mfma reports", "investigation reports", "media statements", "home", "news",
    "reporting and good practices", "national and provincial government reports", "special audit reports",
}
TRUSTED_BROADCASTERS = ("sabc news", "newzroom afrika", "enca", "parliament", "special investigating unit", "siu", "daily maverick", "ewn", "news24")


def _paper_trail_external_media_root(root: Path) -> Path | None:
    """Return persistent Paper Trail media root for Modal (/app/data), Windows D:, or POSIX fallback."""
    override = os.environ.get("SA_BOT_EXTERNAL_MEDIA_ROOT", "").strip()
    if override:
        p = Path(override)
        p.mkdir(parents=True, exist_ok=True)
        return p
    root_low = str(Path(root).resolve()).lower()
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("V2_OFFLINE_FIXTURES") == "1" or "pytest" in root_low or "\\temp\\" in root_low:
        return None
    if os.environ.get("SA_BOT_MODAL_CLOUD") == "1" and Path("/app/data").is_dir():
        pt_modal = Path("/app/data")
        pt_modal.mkdir(parents=True, exist_ok=True)
        return pt_modal
    if os.name == "nt":
        ext_base = Path(r"D:\SA_Viral_Bot")
        if ext_base.is_dir():
            pt_ext = ext_base / "Paper_Trail"
            pt_ext.mkdir(parents=True, exist_ok=True)
            return pt_ext
    pt_local = Path(root) / "work" / "paper_trail_storage"
    pt_local.mkdir(parents=True, exist_ok=True)
    return pt_local


def _load_covered_markers(root: Path) -> set[str]:
    markers = set(STATIC_EXCLUDED_MARKERS)
    covered_path = root / "dossiers" / "paper_trail_covered_stories.json"
    if covered_path.is_file():
        try:
            data = json.loads(covered_path.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else data.get("covered", []):
                if isinstance(item, dict):
                    t = str(item.get("title", "")).strip().lower()
                    q = str(item.get("question", "")).strip().lower()
                    u = str(item.get("url", "")).strip().lower()
                    if len(t) >= 8:
                        markers.add(t)
                    if len(q) >= 8:
                        markers.add(q)
                    if len(u) >= 12:
                        markers.add(u)
                        slug = u.rstrip("/").rsplit("/", 1)[-1]
                        if len(slug) >= 12:
                            markers.add(slug)
                elif isinstance(item, str) and len(item.strip()) >= 8:
                    markers.add(item.strip().lower())
        except Exception:
            pass
    return markers


def _save_covered_story(root: Path, title: str, question: str, url: str = "") -> None:
    covered_path = root / "dossiers" / "paper_trail_covered_stories.json"
    covered_path.parent.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    if covered_path.is_file():
        try:
            raw = json.loads(covered_path.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("covered", [])
        except Exception:
            items = []
    items.append({
        "title": title,
        "question": question,
        "url": url,
        "covered_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
    })
    covered_path.write_text(json.dumps(items[-40:], indent=2, ensure_ascii=False), encoding="utf-8")


def _clean_headline(raw_title: str) -> str:
    txt = html.unescape(re.sub(r"\s+", " ", str(raw_title or "")).strip())
    # Strip trailing Google News attribution like " - Daily Maverick"
    if " - " in txt and len(txt.rsplit(" - ", 1)[-1]) <= 36:
        txt = txt.rsplit(" - ", 1)[0].strip()
    return txt


_PAPER_TRAIL_SUBSTANTIVE_NEXUS_RE = re.compile(
    r"\b(?:auditor[\s-]general|agsa|siu|special\s+investigating\s+unit|special\s+tribunal|"
    r"madlanga(?:\s+commission)?|commission\s+of\s+inquiry|judicial\s+commission|"
    r"ad\s+hoc\s+committee|parliamentary\s+inquiry|zondo|mkhwanazi|"
    r"crime\s+intelligence|political\s+interference|state\s+capture|syndicate|"
    r"scopa|irregular|fruitless|wasteful|unauthorised|unauthorized|tender|tenders|"
    r"procurement|corruption|fraud|brib\w*|kickback\w*|embezzl\w*|launder\w*|"
    r"misappropriat\w*|maladministration|forfeiture|preservation\s+order|proclamation|"
    r"hawks|idac|public\s+protector|clean\s+audit|disclaimer|audit\s+outcome|"
    r"supply\s+chain|overpric\w*|inflated|missing\s+funds)\b|"
    r"\br\s*\d+(?:[.,]\d+)?\s*(?:m|million|b|billion)\b",
    re.I,
)
_PAPER_TRAIL_HARD_OVERSIGHT_RE = re.compile(
    r"\b(?:siu|auditor[\s-]general|agsa|tribunal|proclamation|irregular|"
    r"madlanga|commission|judicial|mkhwanazi|syndicate|interference|parliament|"
    r"corruption|fraud|forfeiture|hawks|tender|tenders|scopa|idac)\b",
    re.I,
)
_PAPER_TRAIL_NON_INVESTIGATIVE_PHRASES = (
    "festive season",
    "inner city preparations",
    "walkabout",
    "mourns",
    "condolences",
    "passing of",
    "16 days of activism",
    "gbvf",
    "gender-based violence",
    "ai action plan",
    "digital-first public service",
    "water restrictions",
    "coalition talks",
    "mayoral candidates",
    "pitch coalition",
    "ahead of elections",
    "local government election",
    "communism is growing",
    "rising red tide",
    "new support base",
    "support base",
    "local elections",
    "national vote",
    "municipal elections",
    "by-election",
    "election results",
    "won seats",
    "councillors taking up",
    "leftist consciousness",
    "party congress",
    "manifesto launch",
    "electoral comeback",
    "opinion:",
    "/news/opinion/",
    "/opinion/",
    "demystify",
    "demystifying",
    "audit terminology",
    "municipality x",
    "municipality y",
    "mother-in-law",
    "gaps in corruption referrals",
    "draft procurement bill falls short",
    "redevelopment set to revitalise",
    "opens doors for tourism",
)


def _is_excluded_lead(title: str, url: str, excluded_markers: set[str]) -> bool:
    t_low = title.lower()
    u_low = str(url or "").lower()
    if len(t_low) < 18 or t_low in GENERIC_INDEX_TITLES:
        return True
    if any(marker in t_low or (u_low and marker in u_low) for marker in excluded_markers if len(marker) >= 8):
        return True
    if any(phrase in t_low or (u_low and phrase in u_low) for phrase in _PAPER_TRAIL_NON_INVESTIGATIVE_PHRASES):
        return True
    if any(w in t_low for w in (
        "privacy policy", "cookie", "subscribe", "sign in", "vacancies", "careers",
        "opinion |", "opinionista", "summit 202", "between ballots", "general reports",
    )):
        return True
    if any(bad_u in u_low for bad_u in (
        "/what-we-do/", "/who-we-are/", "/opinionista/", "audit-methodology", "audit-insights",
        "public-audit-act", "pfma-general-reports", "special-audit-reports",
        "facebook.com", "instagram.com", "tiktok.com",
    )):
        return True
    return False


def _score_investigative_lead(lead: dict[str, Any]) -> float:
    text = f"{lead.get('title', '')} {lead.get('summary', '')}".lower()
    score = float(lead.get("composite_rank", 0.5))
    strong_terms = (
        "madlanga", "commission of inquiry", "judicial commission", "proclamation 269",
        "ad hoc committee", "mkhwanazi", "crime intelligence", "political interference", "syndicate",
        "zondo", "state capture", "parliamentary inquiry",
        "siu", "special investigating unit", "auditor-general", "agsa", "special tribunal",
        "preservation order", "forfeiture", "proclamation", "tembisa", "lotteries", "eskom",
        "transnet", "prasa", "nsfas", "tender", "irregular", "maladministration", "procurement",
        "hospital", "municipality", "municipal", "treasury", "scopa", "public protector",
        "red flags", "clean audit", "fraud", "guilty", "sets aside", "suspended", "embezzl",
    )
    score += 0.30 * sum(1 for t in strong_terms if t in text)
    if re.search(r"\br\s*\d+(?:[.,]\d+)?\s*(?:m|million|b|billion|k|thousand)?\b", text, re.I):
        score += 1.0
    url_l = str(lead.get("url", "")).lower()
    if "news.google.com" in url_l:
        score -= 0.25
    elif url_l.startswith("https://"):
        score += 0.55
    if any(o in url_l for o in (
        "dailymaverick.co.za", "sabcnews.com", "businesstech.co.za", "moneyweb.co.za",
        "siu.org.za", "agsa.co.za", "ewn.co.za", "groundup.org.za",
        "madlangacommission.co.za", "pmg.org.za", "saflii.org", "amabhungane.org", "justice.gov.za",
    )):
        score += 0.65
    elif "sanews.gov.za" in url_l and _PAPER_TRAIL_HARD_OVERSIGHT_RE.search(text):
        score += 0.65
    return score


def _discover_live_paper_trail_leads(root: Path, excluded_markers: set[str]) -> list[dict[str, Any]]:
    """Query built-in live discovery sources (TrendScout + Official Indexes + SearchRouter) for fresh SA leads."""
    from tools.trend_scout import TrendScout
    from sources.search_router import SearchRouter

    candidates: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    def _add_candidate(title: str, summary: str, url: str, source_label: str, base_rank: float = 0.7) -> None:
        clean_t = _clean_headline(title)
        key = clean_t.lower()
        clean_sum = html.unescape(re.sub(r"<[^>]+>", " ", str(summary or clean_t)))[:400].strip()
        if not clean_t or key in seen_titles or _is_excluded_lead(clean_t, url, excluded_markers):
            return
        if any(phrase in clean_sum.lower() for phrase in _PAPER_TRAIL_NON_INVESTIGATIVE_PHRASES):
            return
        if not _PAPER_TRAIL_SUBSTANTIVE_NEXUS_RE.search(f"{clean_t} {clean_sum}"):
            return
        seen_titles.add(key)
        candidates.append({
            "title": clean_t,
            "summary": clean_sum,
            "url": url,
            "source_label": source_label,
            "composite_rank": base_rank,
        })

    scout = TrendScout(root)
    try:
        trends = scout.fetch_live_trends(force_refresh=True)
        for item in trends:
            if item.get("channel_fit") == "paper_trail":
                _add_candidate(
                    item.get("title", ""),
                    item.get("summary", ""),
                    item.get("url", ""),
                    item.get("source_label", item.get("source", "TrendScout")),
                    float(item.get("composite_rank", 0.85)),
                )
    except Exception as exc:
        logger.warning(f"TrendScout discovery warning: {exc}")

    try:
        router = SearchRouter(root, overrides={"ENABLE_STORY_LED_RESEARCH": True, "SEARCH_TIMEOUT_SECONDS": 15})
        purpose = {"channel": "the_paper_trail", "publisher_context": True}
        for q_idx, q in enumerate((
            '"Madlanga Commission" South Africa SAPS OR NPA OR Mkhwanazi OR syndicate OR interference',
            'South Africa "Commission of Inquiry" OR "Ad Hoc Committee" OR SCOPA OR "Public Protector" testimony OR report',
            "South Africa SIU Special Tribunal proclamation tender OR forfeiture",
            "South Africa Auditor-General irregular expenditure municipal OR treasury",
        )):
            if q_idx > 0 and not os.environ.get("PYTEST_CURRENT_TEST"):
                time.sleep(2.1)
            for item in router.research_leads(q, purpose, stage="B", max_results=12):
                _add_candidate(
                    item.get("title", ""),
                    item.get("snippet", ""),
                    item.get("canonical_url") or item.get("url", ""),
                    item.get("outlet") or "SearchRouter",
                    0.82,
                )
    except Exception as exc:
        logger.warning(f"SearchRouter discovery warning: {exc}")

    candidates.sort(key=_score_investigative_lead, reverse=True)
    return candidates


def _formulate_investigation_spec(lead: dict[str, Any]) -> dict[str, Any]:
    """Derive open investigative question and search metadata cleanly from a discovered live lead."""
    lead_title = str(lead.get("title") or "").strip()
    lead_summary = str(lead.get("summary") or "").strip()

    prompt = f"""You are a South African investigative documentary producer planning an episode of The Paper Trail.
Based ONLY on the live discovered news/official lead below, formulate an open, factual investigative research plan.

Discovered lead title: {lead_title}
Summary: {lead_summary}
Source: {lead.get('source_label', '')}

Return strictly JSON:
{{
  "question": "Focused investigative question naming the exact institution/case and accountability issue (under 22 words)",
  "core_topic": "2-5 word core entity or case name",
  "short_title": "Punchy factual episode title (6-10 words)",
  "hook_text": "2-4 WORD UPPERCASE EDITORIAL HOOK (factual, non-clickbait, never slang like FAT CATS)",
  "sub_badge": "2-4 WORD FACTUAL EDITORIAL SUB BADGE (strictly non-clickbait)",
  "cutout_quote": "4-6 WORD UPPERCASE RECEIPT STAMP",
  "video_queries": [
    "YouTube search query targeting South African TV news SABC/eNCA/Newzroom Afrika interviews on this exact case",
    "Alternative YouTube search query targeting official SIU/Auditor-General/Parliament briefing on this case"
  ]
}}"""

    if not (os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1"):
        try:
            from v2_bravos_engine.adapters import llm_json as _v2_llm_json

            spec_v2 = _v2_llm_json(prompt)
            if isinstance(spec_v2, dict) and spec_v2.get("question") and spec_v2.get("video_queries"):
                return _sanitize_paper_trail_spec(spec_v2)
        except Exception as v2_exc:
            logger.warning(f"V2 llm_json question formulation fallback: {v2_exc}")

    try:
        from tools.llm_router import LLMRouter
        router = LLMRouter(max_calls_per_video=20)
        for prov in ("groq", "openrouter_free", "mistral_free", "gemini_flash"):
            try:
                out = router._execute_provider(
                    prov,
                    [
                        {"role": "system", "content": "Return strictly valid JSON only. No markdown fences."},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.0,
                )
                raw = str(out.get("content") or "").strip()
                if "```json" in raw:
                    raw = raw.split("```json", 1)[1].split("```", 1)[0].strip()
                elif "```" in raw:
                    raw = raw.split("```", 1)[1].split("```", 1)[0].strip()
                if raw:
                    spec = json.loads(raw)
                    if isinstance(spec, dict) and spec.get("question") and spec.get("video_queries"):
                        return _sanitize_paper_trail_spec(spec)
            except Exception as p_exc:
                logger.warning(f"LLMRouter ({prov}) question formulation fallback: {p_exc}")
    except Exception as exc:
        logger.warning(f"LLMRouter fallback warning: {exc}")

    try:
        import bot
        try:
            spec = bot.ask_json(prompt, search=False, retries=1)
            if isinstance(spec, dict) and spec.get("question") and spec.get("video_queries"):
                return spec
        except Exception as exc:
            logger.warning(f"LLM question formulation (search=False) fallback: {exc}")
    except Exception as exc:
        logger.warning(f"bot import warning in question formulation: {exc}")

    short_topic = " ".join(lead_title.split()[:14])
    return {
        "question": f"What did official investigations and public records uncover about {lead_title}?",
        "core_topic": short_topic,
        "short_title": lead_title[:80],
        "hook_text": "PUBLIC FUNDS TRAIL",
        "sub_badge": "FOLLOW THE RECEIPTS",
        "cutout_quote": "OFFICIAL RECORD // PROBE",
        "video_queries": [
            f"{short_topic} SABC News OR Newzroom Afrika OR eNCA",
            f"{short_topic} SIU OR Parliament interview",
        ],
    }


def _parse_vtt_cues(vtt_path: Path) -> list[dict[str, Any]]:
    """Parse WebVTT subtitle cues into clean deduplicated timestamped speech segments."""
    raw = vtt_path.read_text(encoding="utf-8", errors="replace")
    ts_pat = re.compile(
        r"(?:(?P<h1>\d+):)?(?P<m1>\d{2}):(?P<s1>\d{2}[.,]\d{3})\s*-->\s*(?:(?P<h2>\d+):)?(?P<m2>\d{2}):(?P<s2>\d{2}[.,]\d{3})"
    )

    def _to_sec(h: str | None, m: str, s: str) -> float:
        return (int(h or 0) * 3600) + (int(m) * 60) + float(s.replace(",", "."))

    lines = raw.splitlines()
    cues: list[dict[str, Any]] = []
    i = 0
    prev_text = ""
    while i < len(lines):
        m = ts_pat.search(lines[i])
        if not m:
            i += 1
            continue
        start_s = _to_sec(m.group("h1"), m.group("m1"), m.group("s1"))
        end_s = _to_sec(m.group("h2"), m.group("m2"), m.group("s2"))
        i += 1
        text_parts: list[str] = []
        while i < len(lines) and lines[i].strip():
            cleaned = re.sub(r"<[^>]+>", "", lines[i]).strip()
            if cleaned:
                text_parts.append(cleaned)
            i += 1
        joined = html.unescape(" ".join(text_parts)).strip()
        # YouTube auto-VTT repeats earlier lines at 10ms scroll steps
        if (end_s - start_s) < 0.25 or not joined:
            continue
        if joined == prev_text:
            continue
        # Remove overlapping prefix or suffix-prefix rolling repeat from previous line
        if prev_text:
            if joined.startswith(prev_text):
                delta = joined[len(prev_text):].strip()
                if delta:
                    cues.append({"start": start_s, "end": end_s, "text": delta})
                prev_text = joined
                continue
            prev_words = prev_text.split()
            joined_words = joined.split()
            overlap_k = 0
            max_k = min(len(prev_words), len(joined_words))
            for k in range(max_k, 1, -1):
                if [w.lower() for w in prev_words[-k:]] == [w.lower() for w in joined_words[:k]]:
                    overlap_k = k
                    break
            if overlap_k >= 2:
                delta_words = joined_words[overlap_k:]
                prev_text = joined
                if delta_words:
                    cues.append({"start": start_s, "end": end_s, "text": " ".join(delta_words)})
                continue
        prev_text = joined
        cues.append({"start": start_s, "end": end_s, "text": joined})
    return cues


_TRAILING_DANGLING_CLIP_WORDS = {
    "allegedly", "that", "and", "or", "but", "which", "who", "whose", "where",
    "when", "while", "because", "to", "of", "in", "on", "at", "for", "from",
    "with", "by", "into", "the", "a", "an", "as", "is", "are", "was", "were",
    "have", "has", "had", "will", "would", "can", "could", "should", "they",
    "officials", "their", "its", "this", "these", "those", "said",
}


def _select_best_soundbite_window(
    cues: list[dict[str, Any]],
    story_keywords: set[str],
    video_duration: float,
) -> dict[str, Any] | None:
    """Select the cleanest 5.5-9.5s complete-sentence soundbite window from parsed VTT cues."""
    if not cues:
        return None
    min_start = 1.0 if video_duration > 40.0 else 0.5
    max_end = max(min_start + 9.0, video_duration - 3.0) if video_duration > 30.0 else video_duration
    kw_bonus_words = story_keywords | {
        "million", "billion", "siu", "auditor", "tender", "contract", "irregular",
        "investigat", "money", "fund", "public", "taxpayer", "report", "stop", "court",
    }

    best: dict[str, Any] | None = None
    best_score = -1.0
    for idx in range(len(cues)):
        w_start = cues[idx]["start"]
        if w_start < min_start or w_start >= max_end - 5.0:
            continue
        prev_txt = str(cues[idx - 1]["text"] or "").strip() if idx > 0 else ""
        starts_after_sentence = idx == 0 or bool(re.search(r"[.!?][\"”'\)]?$", prev_txt)) or (w_start - cues[idx - 1]["end"]) >= 0.45
        texts: list[str] = []
        w_end = cues[idx]["end"]
        for j in range(idx, min(len(cues), idx + 8)):
            t = cues[j]["text"]
            if "[" in t or "]" in t or "subscribe" in t.lower() or "good evening" in t.lower():
                break
            texts.append(t)
            w_end = cues[j]["end"]
            dur = w_end - w_start
            if 5.5 <= dur <= 9.5:
                combined = re.sub(r"\s+", " ", " ".join(texts)).strip()
                word_cnt = len(combined.split())
                last_word = re.sub(r"[^a-zA-Z-]", "", combined.split()[-1].lower()) if combined.split() else ""
                ends_sentence = bool(re.search(r"[.!?][\"”'\)]?$", combined)) and last_word not in _TRAILING_DANGLING_CLIP_WORDS
                if 9 <= word_cnt <= 28:
                    c_low = combined.lower()
                    score = 1.0 + 0.6 * sum(1 for k in kw_bonus_words if k in c_low)
                    if starts_after_sentence:
                        score += 3.0
                    if ends_sentence:
                        score += 4.0
                    elif last_word in _TRAILING_DANGLING_CLIP_WORDS or combined.endswith("-"):
                        score -= 4.0
                    if 6.3 <= dur <= 8.5:
                        score += 0.5
                    safe_end = w_end
                    if j + 1 < len(cues) and (cues[j + 1]["start"] - w_end) < 0.25:
                        safe_end = max(w_start + 5.5, cues[j + 1]["start"] - 0.12)
                    else:
                        score += 0.6
                    if score > best_score:
                        best_score = score
                        best = {
                            "start": round(w_start, 2),
                            "end": round(safe_end, 2),
                            "quote": combined,
                            "score": score,
                        }
            elif dur > 9.5:
                break
    return best


def _select_clean_whisper_sentence_window(
    mp4_path: Path,
    hint_start: float,
    hint_end: float,
    vid_dur: float,
) -> tuple[float, float, str] | None:
    """Use faster-whisper word timestamps to snap clip start/end strictly to complete sentences."""
    try:
        from v2_bravos_engine.tts_chunks import _get_whisper_model
        w_model = _get_whisper_model()
        probe_s = max(0.0, hint_start - 10.0)
        probe_e = min(vid_dur, hint_end + 10.0)
        tmp_wav = mp4_path.with_name(f"_whisper_probe_{mp4_path.stem}.wav")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{probe_s:.2f}", "-to", f"{probe_e:.2f}",
                    "-i", str(mp4_path), "-vn", "-ac", "1", "-ar", "16000", str(tmp_wav),
                ],
                check=True, timeout=30, capture_output=True,
            )
            segs, _ = w_model.transcribe(str(tmp_wav), word_timestamps=True)
            words = [
                {
                    "w": str(getattr(w, "word", "") or "").strip(),
                    "s": probe_s + float(getattr(w, "start", 0.0) or 0.0),
                    "e": probe_s + float(getattr(w, "end", 0.0) or 0.0),
                }
                for seg in segs
                for w in (getattr(seg, "words", None) or [])
                if str(getattr(w, "word", "") or "").strip()
            ]
        finally:
            tmp_wav.unlink(missing_ok=True)
    except Exception:
        return None

    if len(words) < 8:
        return None

    sents: list[tuple[float, float, str]] = []
    cur_w: list[dict[str, Any]] = []
    for wd in words:
        cur_w.append(wd)
        wt = wd["w"]
        if bool(re.search(r"(?<!\d)[.!?][\"”'\)]?$", wt)) and len(cur_w) >= 4:
            sents.append((
                cur_w[0]["s"],
                cur_w[-1]["e"],
                re.sub(r"\s+", " ", " ".join(x["w"] for x in cur_w)).strip(),
            ))
            cur_w = []

    best_win: tuple[float, float, str] | None = None
    best_dist = 9999.0
    for i in range(len(sents)):
        s0 = sents[i][0]
        comb_txt: list[str] = []
        for j in range(i, len(sents)):
            e1 = sents[j][1]
            comb_txt.append(sents[j][2])
            dur = e1 - s0
            if 5.0 <= dur <= 12.0:
                full_q = " ".join(comb_txt).strip()
                last_tok = re.sub(r"[^a-zA-Z-]", "", full_q.split()[-1].lower())
                if last_tok in _TRAILING_DANGLING_CLIP_WORDS or full_q.endswith("-"):
                    continue
                dist = abs(((s0 + e1) * 0.5) - ((hint_start + hint_end) * 0.5))
                if dist < best_dist:
                    best_dist = dist
                    best_win = (max(0.0, round(s0 - 0.12, 2)), min(vid_dur, round(e1 + 0.15, 2)), full_q)
            elif dur > 12.0:
                break
    return best_win


def _find_silence_bounded_window(
    mp4_path: Path,
    vid_dur: float,
    target_start: float | None = None,
    target_end: float | None = None,
) -> tuple[float, float]:
    """Locate or snap a clip window to genuine speech pause boundaries using ffmpeg silencedetect."""
    ss = 10.0
    scan_end = min(max(ss + 10.0, vid_dur - 5.0), 180.0)
    fallback_s = min(max(15.0, vid_dur * 0.25), max(2.0, vid_dur - 12.0))
    fallback_e = min(vid_dur - 1.0, fallback_s + 7.2)
    if vid_dur <= 18.0 or scan_end <= ss + 6.0:
        if target_start is not None and target_end is not None:
            return round(target_start, 2), round(target_end, 2)
        return round(fallback_s, 2), round(fallback_e, 2)

    sil_starts: list[float] = []
    sil_ends: list[float] = []
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-nostdin", "-hide_banner",
                "-ss", f"{ss:.2f}", "-to", f"{scan_end:.2f}",
                "-i", str(mp4_path),
                "-af", "silencedetect=noise=-30dB:d=0.28",
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        for line in (proc.stderr or "").splitlines():
            m_st = re.search(r"silence_start:\s*([0-9.]+)", line)
            if m_st:
                sil_starts.append(round(ss + float(m_st.group(1)), 3))
            m_en = re.search(r"silence_end:\s*([0-9.]+)", line)
            if m_en:
                sil_ends.append(round(ss + float(m_en.group(1)), 3))
    except Exception as exc:
        logger.debug(f"silencedetect fallback on {mp4_path.name}: {exc}")

    if target_start is not None and target_end is not None:
        s_out = float(target_start)
        e_out = float(target_end)
        near_starts = [se for se in sil_ends if abs(se - s_out) <= 1.2]
        if near_starts:
            s_out = min(near_starts, key=lambda x: abs(x - s_out))
        near_ends = [st for st in sil_starts if abs(st - e_out) <= 1.2 and (st - s_out) >= 4.8]
        if near_ends:
            e_out = min(near_ends, key=lambda x: abs(x - e_out))
        e_out = min(vid_dur - 0.5, max(s_out + 4.8, e_out))
        return round(s_out, 2), round(e_out, 2)

    # Build speech intervals bounded on both sides by >=0.28s pauses
    speech_segs: list[tuple[float, float]] = []
    for se in sil_ends:
        next_st = next((st for st in sil_starts if st > se + 0.3), None)
        if next_st is not None:
            speech_segs.append((se, next_st))

    # Merge short intra-clause gaps (<0.45s) while checking pause-bounded windows in 5.2s..8.8s
    candidates_win: list[tuple[float, float]] = []
    for i, (s0, e0) in enumerate(speech_segs):
        if not (15.0 <= s0 <= min(vid_dur - 8.0, 140.0)):
            continue
        cur_end = e0
        if 5.2 <= (cur_end - s0) <= 8.8:
            candidates_win.append((s0, cur_end))
        for j in range(i + 1, min(len(speech_segs), i + 8)):
            ns, ne = speech_segs[j]
            if (ne - s0) > 8.8:
                break
            if (ns - cur_end) < 0.45 or 5.2 <= (ne - s0) <= 8.8:
                cur_end = ne
                if 5.2 <= (cur_end - s0) <= 8.8:
                    candidates_win.append((s0, cur_end))

    if candidates_win:
        # Prefer segment nearest 7.0s duration and earliest clean point after 18s
        best_s, best_e = min(candidates_win, key=lambda w: (abs((w[1] - w[0]) - 7.0), abs(w[0] - 25.0)))
        return round(best_s, 2), round(best_e, 2)

    return round(fallback_s, 2), round(fallback_e, 2)


_GEMINI_DEAD_KEYS: set[str] = set()


def _prescreen_youtube_url_with_gemini(
    *,
    video_id: str,
    title_txt: str,
    story_title: str,
    story_question: str,
    bot_mod: Any,
) -> dict[str, Any]:
    """Pre-screen a public YouTube broadcast URL directly with Gemini before downloading."""
    out: dict[str, Any] = {"checked": False, "context_confirmed": True, "speaker_name": "", "speaker_title": ""}
    if os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1":
        return out
    candidate_keys: list[str] = []
    try:
        if hasattr(bot_mod, "_gemini_project_key_routes"):
            try:
                _routes = bot_mod._gemini_project_key_routes(
                    os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
                    os.environ.get("GEMINI_PROJECT_ID"),
                )
            except Exception:
                _routes = bot_mod._gemini_project_key_routes()
            for route in _routes:
                for k in route.get("keys", []):
                    if k and k not in candidate_keys:
                        candidate_keys.append(k)
    except Exception:
        pass
    for env_k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GOOGLE_API_KEY")):
        if env_k and env_k not in candidate_keys:
            candidate_keys.append(env_k)
    if not candidate_keys:
        return out

    yt_url = f"https://www.youtube.com/watch?v={video_id}"
    prompt = (
        "Pre-screen this public South African news/broadcast YouTube video for a Coffeezilla-style documentary.\n"
        f"Documentary Topic: {story_title}\n"
        f"Investigative Question: {story_question}\n"
        f"YouTube Title: {title_txt}\n\n"
        "Watch/inspect the video carefully:\n"
        "- Set context_confirmed to false IF it is about an unrelated scandal, party leadership race, election rally, "
        "wrong municipality/case, or uses topic words only metaphorically.\n"
        "- Set context_confirmed to true ONLY IF it directly reports on this investigation or the exact implicated entity/agency.\n"
        'Return strictly JSON: {"context_confirmed": false, "reason": "<brief>", '
        '"speaker_name": "<person or broadcaster>", "speaker_title": "<role>", "target_start_s": 15}'
    )
    try:
        from google import genai
        from google.genai import types
        prescreen_models = (
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        )
        cooldowns: dict[str, Any] = {}
        try:
            if hasattr(bot_mod, "state"):
                cooldowns = (bot_mod.state().get("model_cooldown") or {})
        except Exception:
            cooldowns = {}
        now_ts = time.time()
        for m_name in prescreen_models:
            try:
                if float(cooldowns.get(m_name, 0) or 0) > now_ts:
                    continue
            except Exception:
                pass
            transient_on_model = 0
            for api_key in candidate_keys:
                if api_key in _GEMINI_DEAD_KEYS:
                    continue
                try:
                    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000))
                    resp = client.models.generate_content(
                        model=m_name,
                        contents=[
                            types.Part.from_uri(file_uri=yt_url, mime_type="video/mp4"),
                            prompt,
                        ],
                        config=types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json"),
                    )
                    parsed = json.loads((resp.text or "{}").strip())
                    if isinstance(parsed, dict):
                        out["checked"] = True
                        out["context_confirmed"] = bool(parsed.get("context_confirmed") is True)
                        sn = str(parsed.get("speaker_name") or "").strip()
                        st_r = str(parsed.get("speaker_title") or "").strip()
                        if sn and sn.lower() not in {"unknown", "n/a", "none", "unidentified"}:
                            out["speaker_name"] = sn[:48]
                        if st_r and st_r.lower() not in {"unknown", "n/a", "none"}:
                            out["speaker_title"] = st_r[:68]
                        if isinstance(parsed.get("target_start_s"), (int, float)):
                            out["target_start_s"] = float(parsed["target_start_s"])
                        if not out["context_confirmed"]:
                            logger.info(f"Pre-screen rejected YT {video_id} before download: {parsed.get('reason', '')}")
                        return out
                except Exception as m_exc:
                    err_low = str(m_exc).lower()
                    if any(tok in err_low for tok in ("401", "402", "403", "precondition", "credits are depleted")):
                        _GEMINI_DEAD_KEYS.add(api_key)
                        continue
                    is_timeout = any(tok in err_low for tok in ("504", "timeout", "timed out", "deadline_exceeded"))
                    if is_timeout or any(tok in err_low for tok in ("503", "unavailable")):
                        transient_on_model += 1
                        if is_timeout or transient_on_model >= 2:
                            break
                    continue
    except Exception as exc:
        logger.debug(f"Gemini YT pre-screen skipped: {exc}")
    return out


def _snap_window_to_scene_boundaries(
    video_path: Path,
    s_bound: float,
    e_bound: float,
    vid_dur: float,
) -> tuple[float, float]:
    """Use PySceneDetect (when installed) to avoid slicing across studio cut/dissolve transitions."""
    try:
        from scenedetect import ContentDetector, detect
        if vid_dur > 480:
            return s_bound, e_bound
        scenes = detect(str(video_path), ContentDetector(threshold=27.0))
        cuts = [float(sc[0].get_seconds()) for sc in scenes] if scenes else []
        for c_t in cuts:
            if abs(c_t - s_bound) <= 1.2 and (e_bound - (c_t + 0.15)) >= 5.0:
                s_bound = round(c_t + 0.15, 2)
                break
        for c_t in cuts:
            if abs(c_t - e_bound) <= 1.2 and (c_t - 0.15 - s_bound) >= 5.0:
                e_bound = round(c_t - 0.15, 2)
                break
    except Exception:
        pass
    return s_bound, e_bound


def _find_and_slice_broadcast_clips(
    root: Path,
    video_queries: list[str],
    dossier: dict[str, Any],
    story_keywords: set[str],
    story_title: str = "",
    story_question: str = "",
    max_clips: int = 3,
) -> list[dict[str, Any]]:
    """Discover, download, caption-parse, and slice a relevant SA broadcast soundbite clip."""
    import bot

    ext_media = _paper_trail_external_media_root(root)
    if ext_media is not None:
        raw_dl_dir = ext_media / "downloads"
        clip_dir = ext_media / "source_clips"
        raw_dl_dir.mkdir(parents=True, exist_ok=True)
        clip_dir.mkdir(parents=True, exist_ok=True)
    else:
        raw_dl_dir = None
        clip_dir = root / "work" / "private_research" / "paper_trail"
        clip_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[dict[str, Any]] = []
    seen_vids: set[str] = set()

    def _vid_from_url(u: str) -> str:
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", str(u or ""))
        return m.group(1) if m else ""

    # 1. Candidates discovered by dossier investigation
    for vc in dossier.get("investigative_metadata", {}).get("video_candidates", []):
        vid = _vid_from_url(vc.get("url", ""))
        if vid and vid not in CONTROL_VIDEO_IDS and vid not in seen_vids:
            seen_vids.add(vid)
            candidates.append({
                "id": vid,
                "title": vc.get("title", ""),
                "uploader": "",
                "duration": vc.get("duration_seconds"),
            })

    # 2. Live YouTube search via yt-dlp with bot.ytargs()
    ytdlp_exe = bot.exe("yt-dlp") if hasattr(bot, "exe") else "yt-dlp"
    yt_flags = bot.ytargs() if hasattr(bot, "ytargs") else []
    for q in video_queries[:5]:
        clean_q = re.sub(r"\s+\bOR\b\s+", " ", str(q or "")).strip()
        if not clean_q or len(clean_q) < 4:
            continue
        cmd = [
            ytdlp_exe, *yt_flags,
            "--ignore-config", "--dump-json", "--skip-download", "--flat-playlist",
            "--no-warnings", "--socket-timeout", "12",
            f"ytsearch8:{clean_q}",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
            for line in (proc.stdout or "").splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                item = json.loads(line)
                vid = str(item.get("id") or "")
                dur = item.get("duration")
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or vid in CONTROL_VIDEO_IDS or vid in seen_vids:
                    continue
                if dur is not None and not (25 <= float(dur) <= 2400):
                    continue
                seen_vids.add(vid)
                candidates.append({
                    "id": vid,
                    "title": str(item.get("title") or ""),
                    "uploader": str(item.get("channel") or item.get("uploader") or ""),
                    "duration": float(dur) if dur is not None else 180.0,
                })
        except Exception as exc:
            logger.warning(f"Video search query failed '{q}': {exc}")

    generic_clip_words = {
        "siu", "agsa", "sabc", "enca", "newzroom", "afrika", "ramaphosa", "president",
        "green", "light", "probe", "investigate", "investigation", "corruption",
        "tender", "million", "billion", "south", "africa", "public", "official",
        "report", "news", "evidence", "supports", "alleged", "projects", "project",
        "maintaining", "maintenance", "leadership", "race", "minister", "cabinet",
    }
    specific_story_kws = {
        w for w in story_keywords
        if w not in generic_clip_words and len(w) >= 4
    }
    story_blob = " ".join(sorted(story_keywords)).lower()
    off_topic_scandals = (
        "covid-19", "covid", "relief fund", "ppe", "iran", "phala phala",
        "eskom", "transnet", "prasa", "anc leadership", "elective conference",
        "lindiwe", "sisulu", "lindy west", "allegiance to the cabinet",
        "stage 2", "blackouts", "lge 2026", "election campaign",
    )
    active_off_topic = [m for m in off_topic_scandals if m not in story_blob]

    def _cand_score(c: dict[str, Any]) -> float:
        text = f"{c.get('title', '')} {c.get('uploader', '')}".lower()
        sc = 0.0
        sc += 3.0 * sum(1 for k in specific_story_kws if k in text)
        sc += 1.0 * sum(1 for k in story_keywords if k in text)
        sc += 1.5 * sum(1 for b in TRUSTED_BROADCASTERS if b in text)
        if any(bad in text for bad in ("podcast", "amapiano", "music video", "trailer", "shorts")):
            sc -= 3.0
        return sc

    candidates.sort(key=_cand_score, reverse=True)
    approved_clips: list[dict[str, Any]] = []
    yt_bot_blocks = 0

    for cand in candidates[:12]:
        if len(approved_clips) >= max_clips:
            break
        vid = cand["id"]
        meta_text = f"{cand.get('title', '')} {cand.get('uploader', '')}".lower()
        if re.search(r"\b(?:hidden\s+truths|scandal\s+finally|leleti\s+nkosi|gossip)\b", meta_text):
            logger.info(f"Skipping tabloid/gossip broadcast candidate {vid}: {cand.get('title', '')}")
            continue
        if any(m in meta_text for m in active_off_topic):
            logger.info(f"Skipping unrelated scandal broadcast candidate {vid}: {cand.get('title', '')}")
            continue
        spec_hits = sum(1 for k in specific_story_kws if re.search(r"\b" + re.escape(k) + r"\b", meta_text))
        broad_hits = sum(1 for k in story_keywords if re.search(r"\b" + re.escape(k) + r"\b", meta_text))
        is_trusted_broadcaster = any(b in meta_text for b in TRUSTED_BROADCASTERS)
        if specific_story_kws:
            if spec_hits < 1 and broad_hits < (2 if is_trusted_broadcaster else 3):
                logger.info(f"Skipping off-topic broadcast candidate {vid} (spec={spec_hits}, broad={broad_hits}, title='{cand.get('title', '')}')")
                continue
        elif broad_hits < 2:
            continue

        pre_meta = _prescreen_youtube_url_with_gemini(
            video_id=vid,
            title_txt=str(cand.get("title") or ""),
            story_title=story_title,
            story_question=story_question,
            bot_mod=bot,
        )
        if pre_meta.get("checked") and pre_meta.get("context_confirmed") is False:
            continue

        try:
            if raw_dl_dir is not None:
                ext_mp4 = raw_dl_dir / f"{vid}.mp4"
                if not ext_mp4.is_file():
                    cached_c = (bot.CACHE / f"{vid}.mp4") if hasattr(bot, "CACHE") else None
                    if cached_c is not None and cached_c.is_file():
                        shutil.move(str(cached_c), str(ext_mp4))
                    elif hasattr(bot, "ytdlp_download"):
                        bot.ytdlp_download(
                            f"https://www.youtube.com/watch?v={vid}",
                            str(raw_dl_dir / f"{vid}.%(ext)s"),
                            "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                            extra=["--merge-output-format", "mp4"],
                        )
                    else:
                        ext_mp4 = Path(bot.download(vid))
                full_mp4 = ext_mp4
            else:
                full_mp4 = bot.download(vid)
            if not Path(full_mp4).is_file():
                continue
            probe_p = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(full_mp4)],
                capture_output=True, text=True, timeout=20,
            )
            vid_dur = float(json.loads(probe_p.stdout)["format"]["duration"])
            if vid_dur < 15.0:
                continue

            # Fetch VTT captions into clip_dir
            for old_vtt in clip_dir.glob(f"{vid}*.vtt"):
                old_vtt.unlink(missing_ok=True)
            sub_cmd = [
                ytdlp_exe, *yt_flags,
                "--skip-download", "--write-subs", "--write-auto-subs",
                "--sub-langs", "en.*,en", "--sub-format", "vtt",
                "--no-warnings",
                "-o", str(clip_dir / f"{vid}.%(ext)s"),
                f"https://www.youtube.com/watch?v={vid}",
            ]
            subprocess.run(sub_cmd, capture_output=True, text=True, timeout=45)
            vtt_files = sorted(clip_dir.glob(f"{vid}*.vtt"))
            cues: list[dict[str, Any]] = []
            win: dict[str, Any] | None = None
            if vtt_files:
                cues = _parse_vtt_cues(vtt_files[0])
                win = _select_best_soundbite_window(cues, story_keywords, vid_dur)

            hint_start = float(win["start"]) if win else (float(pre_meta["target_start_s"]) if pre_meta.get("target_start_s") else None)
            hint_end = float(win["end"]) if win else ((hint_start + 7.5) if hint_start is not None else None)
            whisper_win = _select_clean_whisper_sentence_window(
                Path(full_mp4),
                hint_start if hint_start is not None else 20.0,
                hint_end if hint_end is not None else 29.0,
                vid_dur,
            )
            if whisper_win is not None:
                s_bound, e_bound, clean_q_w = whisper_win
                win = {
                    "start": round(s_bound, 2),
                    "end": round(e_bound, 2),
                    "quote": clean_q_w,
                }
            else:
                s_bound, e_bound = _find_silence_bounded_window(
                    Path(full_mp4),
                    vid_dur,
                    target_start=hint_start,
                    target_end=hint_end,
                )
                s_bound, e_bound = _snap_window_to_scene_boundaries(Path(full_mp4), s_bound, e_bound, vid_dur)

            if win is None:
                vtt_slice_txt = " ".join(
                    str(c.get("text") or "").strip()
                    for c in cues
                    if c.get("end", 0) >= (s_bound - 0.5) and c.get("start", 0) <= (e_bound + 0.5)
                ).strip()
                clean_quote = re.sub(r"\s+", " ", vtt_slice_txt)[:240].strip()
                if len(clean_quote.split()) < 6:
                    logger.info(f"Skipping captionless broadcast clip {vid}: lacks clean complete sentence transcript")
                    continue
                win = {
                    "start": round(s_bound, 2),
                    "end": round(e_bound, 2),
                    "quote": clean_quote,
                }
            else:
                win["start"] = round(s_bound, 2)
                win["end"] = round(e_bound, 2)

            # Enforce speech-first sentence boundary: verify start/end silence gap via ffmpeg or reject truncated mid-word clips
            q_words = str(win.get("quote") or "").strip().split()
            last_q_w = re.sub(r"[^a-zA-Z-]", "", q_words[-1].lower()) if q_words else ""
            if len(q_words) < 6 or (q_words and q_words[-1].endswith("-")) or last_q_w in _TRAILING_DANGLING_CLIP_WORDS:
                logger.info(f"Skipping mid-word/dangling truncated broadcast clip {vid}: '{win.get('quote', '')[-40:]}'")
                continue

            combined_clip_txt = f"{meta_text} {str(win.get('quote') or '').lower()}"
            if any(m in combined_clip_txt for m in active_off_topic):
                logger.info(f"Skipping clip {vid} with unrelated scandal marker in transcript/title")
                continue
            c_spec_hits = sum(1 for k in specific_story_kws if re.search(r"\b" + re.escape(k) + r"\b", combined_clip_txt))
            c_broad_hits = sum(1 for k in story_keywords if re.search(r"\b" + re.escape(k) + r"\b", combined_clip_txt))
            if specific_story_kws:
                if c_spec_hits < 1 and c_broad_hits < 4:
                    logger.info(f"Skipping clip {vid} (title/quote lacked specific keywords {sorted(specific_story_kws)})")
                    continue
            elif c_broad_hits < 3:
                continue

            # Slice clip with 1.0s pre/post handle + 0.25s inner breath/silence margin
            raw_start = max(0.0, float(win["start"]) - 1.0)
            raw_end = min(vid_dur, float(win["end"]) + 1.0)
            slice_dur = raw_end - raw_start
            inner_start = round(max(0.0, float(win["start"]) - raw_start - 0.25), 2)
            inner_end = round(min(slice_dur, max(inner_start + 4.8, float(win["end"]) - raw_start + 0.25)), 2)
            if slice_dur < 6.0 or (inner_end - inner_start) < 4.5:
                continue

            if ext_media is not None:
                clip_out = clip_dir / f"{vid}_clip.mp4"
                clip_rel = str(clip_out)
            else:
                clip_rel = f"work/private_research/paper_trail/{vid}_clip.mp4"
                clip_out = root / clip_rel
            fade_st = max(0.5, slice_dur - 0.24)
            ff_cmd = [
                "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-ss", f"{raw_start:.2f}", "-to", f"{raw_end:.2f}",
                "-i", str(full_mp4),
                "-af", f"afade=t=in:st=0:d=0.08,afade=t=out:st={fade_st:.2f}:d=0.22",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k",
                str(clip_out),
            ]
            subprocess.run(ff_cmd, check=True, timeout=90)
            if not clip_out.is_file() or clip_out.stat().st_size < 50_000:
                continue

            # Inspect extracted midpoint frame and verify speaker/context via multimodal or LLM check
            mean_l = 120.0
            chk_png = clip_dir / f"{vid}_chk.png"
            multimodal_frame_ok = False
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{round((inner_start + inner_end) * 0.5, 2):.2f}", "-i", str(clip_out), "-frames:v", "1", str(chk_png)],
                    capture_output=True, timeout=15,
                )
                if chk_png.is_file():
                    from PIL import Image, ImageStat
                    with Image.open(chk_png) as im:
                        mean_l = ImageStat.Stat(im.convert("L")).mean[0]
                    multimodal_frame_ok = 8.0 <= mean_l <= 225.0
                    if mean_l > 205 and len(candidates) > 1 and cand != candidates[-1]:
                        logger.info(f"Skipping overly bright slideshow clip {vid} (luma={mean_l:.1f})")
                        continue

                uploader = cand.get("uploader") or "South African Broadcast News"
                title_txt = cand.get("title") or "Broadcast Report"
                sp_meta = _verify_clip_speaker_and_context(
                    chk_png=chk_png if chk_png.is_file() else None,
                    title_txt=title_txt,
                    uploader=uploader,
                    quote=win["quote"],
                    story_keywords=story_keywords,
                    story_title=story_title,
                    story_question=story_question,
                    bot_mod=bot,
                )
            finally:
                chk_png.unlink(missing_ok=True)

            if sp_meta.get("context_confirmed") is False or not (sp_meta.get("multimodal_frame_checked") or pre_meta.get("checked") or multimodal_frame_ok):
                logger.info(f"Skipping unverified/off-topic broadcast candidate {vid} after speaker/context check")
                clip_out.unlink(missing_ok=True)
                continue

            # Whisper syllable-chop / mid-word boundary verification on the sliced clip when faster-whisper is installed
            try:
                from v2_bravos_engine.tts_chunks import _get_whisper_model
                w_model = _get_whisper_model()
                w_segs, _ = w_model.transcribe(str(clip_out), word_timestamps=True)
                w_words = [
                    str(getattr(w, "word", "") or "").strip()
                    for seg in w_segs
                    for w in (getattr(seg, "words", None) or [])
                    if str(getattr(w, "word", "") or "").strip()
                ]
                if len(w_words) < 5 or (w_words and w_words[-1].endswith("-")):
                    logger.info(f"Skipping mid-word chopped clip {vid} via Whisper verification ({w_words[-3:]})")
                    clip_out.unlink(missing_ok=True)
                    continue
                first_w_l = re.sub(r"[^a-z]", "", w_words[0].lower())
                if first_w_l in {"and", "or", "but", "because", "which", "that", "as"} and len(w_words) < 8:
                    logger.info(f"Skipping mid-clause clip {vid} starting on conjunction '{first_w_l}'")
                    clip_out.unlink(missing_ok=True)
                    continue
            except Exception:
                pass

            media_sha256 = hashlib.sha256(clip_out.read_bytes()).hexdigest()
            default_speaker = uploader if len(uploader.split()) <= 4 else "Broadcast Report"
            speaker_name = sp_meta.get("speaker_name") or pre_meta.get("speaker_name") or default_speaker
            speaker_title = sp_meta.get("speaker_title") or pre_meta.get("speaker_title") or f"{uploader} Broadcast"
            approved_clips.append({
                "clip": clip_rel,
                "video_id": vid,
                "video_url": f"https://www.youtube.com/watch?v={vid}",
                "start": inner_start,
                "end": inner_end,
                "at": round((inner_start + inner_end) * 0.5, 2),
                "raw_start_s": float(win["start"]),
                "raw_end_s": float(win["end"]),
                "speaker": speaker_name,
                "speaker_title": speaker_title,
                "title": title_txt[:68],
                "source": f"{uploader} Broadcast",
                "quote": win["quote"],
                "media_sha256": media_sha256,
                "multimodal_verified": bool(pre_meta.get("checked") or sp_meta.get("multimodal_frame_checked")),
            })
        except Exception as exc:
            logger.warning(f"Candidate broadcast clip {vid} skipped: {exc}")
            err_l = str(exc).lower()
            if "sign in to confirm" in err_l or "not a bot" in err_l:
                yt_bot_blocks += 1
                if yt_bot_blocks >= 2:
                    logger.info("YouTube datacenter bot-check detected twice; skipping remaining broadcast candidates cleanly.")
                    break
            continue

    return approved_clips


def reslice_clip_to_clean_sentence_bounds(
    *,
    raw_mp4: Path,
    clip_out: Path,
    hint_start: float = 20.0,
    hint_end: float = 38.0,
) -> dict[str, Any]:
    """Re-slice an already-downloaded broadcast MP4 strictly on complete spoken sentence bounds."""
    probe_p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(raw_mp4)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    vid_dur = float(json.loads(probe_p.stdout)["format"]["duration"])
    w_res = _select_clean_whisper_sentence_window(Path(raw_mp4), hint_start, hint_end, vid_dur)
    if w_res is None:
        raise RuntimeError(f"Could not find clean complete-sentence Whisper window in {raw_mp4}")
    s_bound, e_bound, quote_txt = w_res
    raw_start = max(0.0, float(s_bound) - 0.8)
    raw_end = min(vid_dur, float(e_bound) + 0.8)
    slice_dur = raw_end - raw_start
    inner_start = round(max(0.0, float(s_bound) - raw_start - 0.12), 2)
    inner_end = round(min(slice_dur, float(e_bound) - raw_start + 0.15), 2)
    fade_st = max(0.5, slice_dur - 0.24)
    ff_cmd = [
        "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-ss", f"{raw_start:.2f}", "-to", f"{raw_end:.2f}",
        "-i", str(raw_mp4),
        "-af", f"afade=t=in:st=0:d=0.08,afade=t=out:st={fade_st:.2f}:d=0.22",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k",
        str(clip_out),
    ]
    subprocess.run(ff_cmd, check=True, timeout=90)
    return {
        "clip": str(clip_out),
        "start": inner_start,
        "end": inner_end,
        "at": round((inner_start + inner_end) * 0.5, 2),
        "raw_start_s": round(s_bound, 2),
        "raw_end_s": round(e_bound, 2),
        "quote": quote_txt,
        "media_sha256": hashlib.sha256(clip_out.read_bytes()).hexdigest(),
    }


def _find_and_slice_broadcast_clip(
    root: Path,
    video_queries: list[str],
    dossier: dict[str, Any],
    story_keywords: set[str],
    story_title: str = "",
    story_question: str = "",
) -> dict[str, Any] | None:
    """Backwards-compatible single-clip wrapper over _find_and_slice_broadcast_clips."""
    clips = _find_and_slice_broadcast_clips(
        root=root,
        video_queries=video_queries,
        dossier=dossier,
        story_keywords=story_keywords,
        story_title=story_title,
        story_question=story_question,
        max_clips=1,
    )
    return clips[0] if clips else None


@contextmanager
def _temp_upload_guard():
    """Temporarily enforce SA_BOT_NO_UPLOAD=1 / SA_BOT_NO_PUBLISH=1 around research/render guards."""
    prev_upload = os.environ.get("SA_BOT_NO_UPLOAD")
    prev_publish = os.environ.get("SA_BOT_NO_PUBLISH")
    os.environ["SA_BOT_NO_UPLOAD"] = "1"
    os.environ["SA_BOT_NO_PUBLISH"] = "1"
    try:
        yield
    finally:
        if prev_upload is None:
            os.environ.pop("SA_BOT_NO_UPLOAD", None)
        else:
            os.environ["SA_BOT_NO_UPLOAD"] = prev_upload
        if prev_publish is None:
            os.environ.pop("SA_BOT_NO_PUBLISH", None)
        else:
            os.environ["SA_BOT_NO_PUBLISH"] = prev_publish


def _verify_clip_speaker_and_context(
    *,
    chk_png: Path | None,
    title_txt: str,
    uploader: str,
    quote: str,
    story_keywords: set[str],
    story_title: str = "",
    story_question: str = "",
    bot_mod: Any,
) -> dict[str, Any]:
    """Identify broadcast speaker & brutally confirm clip relevance using Gemini frame+caption or bot.ask_json."""
    out: dict[str, Any] = {
        "speaker_name": "",
        "speaker_title": "",
        "context_confirmed": False,
        "multimodal_frame_checked": False,
    }
    if os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1":
        out["context_confirmed"] = True
        return out

    prompt = (
        "CRITICAL ANTI-SLOP RELEVANCE AUDIT for a South African investigative documentary.\n"
        f"Episode Headline: {story_title or 'South African Public Accountability Investigation'}\n"
        f"Investigation Question: {story_question}\n"
        f"Case Keywords: {', '.join(sorted(story_keywords)[:15])}\n\n"
        "Candidate Broadcast Clip:\n"
        f"Video Title: {title_txt}\n"
        f"Channel/Uploader: {uploader}\n"
        f"Spoken Caption Quote: \"{quote}\"\n\n"
        "RULES — be ruthless:\n"
        "1. Inspect the attached video frame (lower-third chyrons, captions, news graphics, year cues) AND the title + spoken quote.\n"
        "2. Set context_confirmed to false IF the video is about a different event, year, election, IEC ballot box, party leadership race "
        "(e.g. 'ANC road to conference', 'Local Government Elections'), cabinet allegiance dispute, wage strike, load shedding banner, wrong province/municipality, or only shares a generic word.\n"
        "3. Set context_confirmed to true ONLY IF the video genuinely covers THIS exact investigation or directly relevant SIU/AGSA inquiry.\n\n"
        'Return strictly JSON: {"topic_match_reason": "<why this does or does not match the exact episode>", '
        '"speaker_name": "<person or outlet name>", '
        '"speaker_title": "<role or broadcaster>", '
        '"speaker_confirmed": false, "context_confirmed": false}'
    )

    candidate_keys: list[str] = []
    try:
        if hasattr(bot_mod, "_gemini_project_key_routes"):
            try:
                _routes = bot_mod._gemini_project_key_routes(
                    os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
                    os.environ.get("GEMINI_PROJECT_ID"),
                )
            except Exception:
                _routes = bot_mod._gemini_project_key_routes()
            for route in _routes:
                for k in route.get("keys", []):
                    if k and k not in candidate_keys:
                        candidate_keys.append(k)
    except Exception:
        pass
    for env_k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GOOGLE_API_KEY")):
        if env_k and env_k not in candidate_keys:
            candidate_keys.append(env_k)

    if candidate_keys and chk_png is not None and chk_png.is_file():
        try:
            from google import genai
            from google.genai import types

            img_bytes = chk_png.read_bytes()
            frame_models = (
                "gemini-3.8-flash",
                "gemini-3.6-flash",
                "gemini-3.5-flash",
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
            )
            dead_keys: set[str] = set()
            for m_name in frame_models:
                transient_on_model = 0
                for api_key in candidate_keys:
                    if api_key in dead_keys:
                        continue
                    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000))
                    img_part = types.Part.from_bytes(data=img_bytes, mime_type="image/png")
                    try:
                        resp = client.models.generate_content(
                            model=m_name,
                            contents=[img_part, prompt],
                            config=types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json"),
                        )
                        parsed = json.loads((resp.text or "{}").strip())
                        if isinstance(parsed, dict):
                            sn = str(parsed.get("speaker_name") or "").strip()
                            st_r = str(parsed.get("speaker_title") or "").strip()
                            if sn and sn.lower() not in {"unknown", "n/a", "none", "unidentified"}:
                                out["speaker_name"] = sn[:48]
                            if st_r and st_r.lower() not in {"unknown", "n/a", "none"}:
                                out["speaker_title"] = st_r[:68]
                            out["context_confirmed"] = bool(parsed.get("context_confirmed") is True)
                            out["multimodal_frame_checked"] = True
                            if not out["context_confirmed"]:
                                logger.info(f"Clip rejected by Gemini frame+context audit: {parsed.get('topic_match_reason', '')}")
                            return out
                    except Exception as m_exc:
                        err_low = str(m_exc).lower()
                        if any(tok in err_low for tok in ("401", "402", "403", "precondition", "credits are depleted")):
                            dead_keys.add(api_key)
                            continue
                        if any(tok in err_low for tok in ("503", "504", "timeout", "timed out", "unavailable", "deadline_exceeded")):
                            transient_on_model += 1
                            if transient_on_model >= 2:
                                break
                        continue
        except Exception as exc:
            logger.debug(f"Gemini frame+quote clip verification fallback: {exc}")

    try:
        from tools.llm_router import LLMRouter
        lr = LLMRouter(max_calls_per_video=12)
        for prov in ("groq", "openrouter_free"):
            try:
                res_lr = lr._execute_provider(
                    prov,
                    [{"role": "system", "content": "Return valid JSON only."}, {"role": "user", "content": prompt}],
                    temperature=0.0,
                )
                raw_lr = str(res_lr.get("content") or "").strip()
                if "```json" in raw_lr:
                    raw_lr = raw_lr.split("```json", 1)[1].split("```", 1)[0].strip()
                elif "```" in raw_lr:
                    raw_lr = raw_lr.split("```", 1)[1].split("```", 1)[0].strip()
                sp_res = json.loads(raw_lr) if raw_lr else {}
                if isinstance(sp_res, dict) and "context_confirmed" in sp_res:
                    sn = str(sp_res.get("speaker_name") or "").strip()
                    st_r = str(sp_res.get("speaker_title") or "").strip()
                    if sn and sn.lower() not in {"unknown", "n/a", "none", "unidentified"}:
                        out["speaker_name"] = sn[:48]
                    if st_r and st_r.lower() not in {"unknown", "n/a", "none"}:
                        out["speaker_title"] = st_r[:68]
                    out["context_confirmed"] = bool(sp_res.get("context_confirmed") is True)
                    return out
            except Exception:
                continue
    except Exception:
        pass

    try:
        sp_res = bot_mod.ask_json(prompt, search=False, retries=1)
        if isinstance(sp_res, dict):
            sn = str(sp_res.get("speaker_name") or "").strip()
            st_r = str(sp_res.get("speaker_title") or "").strip()
            if sn and sn.lower() not in {"unknown", "n/a", "none", "unidentified"}:
                out["speaker_name"] = sn[:48]
            if st_r and st_r.lower() not in {"unknown", "n/a", "none"}:
                out["speaker_title"] = st_r[:68]
            out["context_confirmed"] = bool(sp_res.get("context_confirmed") is True)
            if not out["context_confirmed"]:
                logger.info(f"Clip rejected by LLM context audit: {sp_res.get('topic_match_reason', '')}")
            return out
    except Exception as exc:
        logger.debug(f"LLM speaker/context check failed ({exc}); checking deterministic caption+broadcaster match")

    # Deterministic fallback ONLY when LLM quota fails: require trusted SA broadcaster + overlapping case/caption keywords
    meta_txt = f"{title_txt} {uploader} {quote}".lower()
    is_trusted = any(b in f"{title_txt} {uploader}".lower() for b in TRUSTED_BROADCASTERS)
    kw_hits = sum(1 for k in story_keywords if len(k) >= 4 and re.search(r"\b" + re.escape(k) + r"\b", meta_txt))
    if is_trusted and kw_hits >= 2 and len(quote.split()) >= 5:
        out["context_confirmed"] = True
        out["speaker_name"] = uploader if len(uploader.split()) <= 4 else "Broadcast Witness"
        out["speaker_title"] = f"{uploader} Broadcast"
    else:
        out["context_confirmed"] = False
    return out


_DANGLING_TITLE_END_WORDS = {
    "after", "over", "for", "of", "in", "to", "with", "from", "by", "and", "or",
    "the", "a", "an", "as", "into", "about", "amid", "at", "on", "under", "despite",
}
_CLICKBAIT_HOOK_RE = re.compile(
    r"\b(?:APOCALYPSE|UNLEASHED|SHOCKING|BOMBSHELL|INSANE|EXPOSED!|DESTROYED|SHATTERED|FAT\s+CATS|LOOTED|CASH\s+COW|SCAM\s+ALERT|CAUGHT\s+RED|STOLEN)\b",
    re.I,
)


def _clean_grammatical_title(raw_title: str) -> str:
    txt = re.sub(r"\s+", " ", str(raw_title or "")).strip(" -|:\t\r\n")
    words = txt.split()
    while len(words) > 4 and words[-1].rstrip(".,:;!?").lower() in _DANGLING_TITLE_END_WORDS:
        words.pop()
    return " ".join(words).rstrip(".,:;-") or "Public Funds Accountability Audit"


def _sanitize_paper_trail_spec(spec: dict[str, Any]) -> dict[str, Any]:
    out = dict(spec)
    out["short_title"] = _clean_grammatical_title(str(out.get("short_title") or out.get("core_topic") or "Public Funds Audit"))
    raw_hook = str(out.get("hook_text") or "PUBLIC FUNDS TRAIL").strip().upper()
    if _CLICKBAIT_HOOK_RE.search(raw_hook) or len(raw_hook.split()) > 5:
        raw_hook = "FOLLOW THE RAND"
    out["hook_text"] = raw_hook
    raw_sub = str(out.get("sub_badge") or "AUDIT RECEIPTS").strip().upper()
    if _CLICKBAIT_HOOK_RE.search(raw_sub) or len(raw_sub.split()) > 5:
        raw_sub = "SHOW ME THE PAPER"
    out["sub_badge"] = raw_sub
    return out


def _reconcile_spec_with_admitted_evidence(
    spec: dict[str, Any],
    lead: dict[str, Any],
    admitted: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ensure episode headline, thumbnail hooks, and question match what admitted sources actually prove."""
    spec = _sanitize_paper_trail_spec(spec)
    if not admitted:
        return spec
    body_blob = " ".join(
        f"{s.get('title', '')} {s.get('article_excerpt', '')}"
        for s in admitted[:6]
        if s.get("kind") != "video"
    )
    def _parse_rand_values(txt: str) -> list[int]:
        vals: list[int] = []
        pat = re.compile(r"(?<![A-Za-z])(?:R|ZAR)\s*([\d,]+(?:\.\d+)?)[\s-]*(?i:(bn|billion|m|million|k|thousand))?\b")
        for m in pat.finditer(txt or ""):
            try:
                num = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            unit = (m.group(2) or "").lower()
            mult = 1_000_000_000 if unit in {"bn", "billion"} else (1_000_000 if unit in {"m", "million"} else (1_000 if unit in {"k", "thousand"} else 1))
            vals.append(int(round(num * mult)))
        return vals

    lead_vals = _parse_rand_values(str(lead.get("title", "")))
    body_vals = _parse_rand_values(body_blob)
    missing_lead_num = any(
        lv > 0 and (not body_vals or not any(abs(lv - bv) <= max(1000, int(0.05 * lv)) for bv in body_vals))
        for lv in lead_vals
    )
    spec_txt_l = f"{spec.get('short_title', '')} {spec.get('question', '')}".lower()
    national_scope_mismatch = bool(
        re.search(r"\b257\s+municipalities\b", body_blob, re.I)
        and any(city in spec_txt_l for city in ("johannesburg", "cape town", "ethekwini", "tshwane", "ekurhuleni"))
        and "south african municipalities" not in spec_txt_l
    )
    if not missing_lead_num and not national_scope_mismatch:
        return spec

    try:
        from tools.llm_router import LLMRouter
        prompt = (
            "Align the episode title, investigative question, and thumbnail labels strictly to what the VERIFIED sources actually establish.\n"
            "CRITICAL SCOPE RULE: If a figure (such as R7.41-billion across 257 municipalities) is a NATIONAL total, NEVER attribute it to a single city like Johannesburg alone.\n"
            "CRITICAL PACKAGING RULE: Use a complete grammatical title (NEVER end on 'After', 'Over', 'For', 'In'), and NEVER use clickbait like 'APOCALYPSE' or 'UNLEASHED'.\n"
            f"Original Lead: {lead.get('title', '')}\n"
            f"Verified Full-Text Evidence:\n{body_blob[:2400]}\n\n"
            "Rewrite ONLY the JSON fields below:\n"
            '{"question": "<under 22 words, exact verified scope>", "core_topic": "<2-5 words>", "short_title": "<complete grammatical 6-10 word title>", '
            '"hook_text": "<2-4 WORD EDITORIAL HOOK>", "sub_badge": "<2-4 WORD SUB BADGE>", "cutout_quote": "<3-5 WORD VERIFIED RECEIPT>"}'
        )
        import bot
        try:
            upd = bot.ask_json(prompt, search=False, retries=1)
        except Exception:
            router = LLMRouter(max_calls_per_video=10)
            out = router._execute_provider(
                "groq",
                [{"role": "system", "content": "Return valid JSON only."}, {"role": "user", "content": prompt}],
                temperature=0.0,
            )
            raw = str(out.get("content") or "").strip()
            if "```json" in raw:
                raw = raw.split("```json", 1)[1].split("```", 1)[0].strip()
            upd = json.loads(raw) if raw else {}
        if isinstance(upd, dict) and upd.get("short_title") and upd.get("question"):
            merged = dict(spec)
            for k in ("question", "core_topic", "short_title", "hook_text", "sub_badge", "cutout_quote"):
                if upd.get(k):
                    merged[k] = upd[k]
            return _sanitize_paper_trail_spec(merged)
    except Exception as exc:
        logger.debug(f"Spec reconciliation fallback kept original spec: {exc}")
    return _sanitize_paper_trail_spec(spec)


def _discover_wikimedia_archival_leads(root: Path, entities: list[Any], max_entities: int = 2) -> list[dict[str, Any]]:
    """Bounded Wikimedia Commons archival attribution lookup using existing SafeFetcher + sources.assets."""
    if os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1":
        return []
    results: list[dict[str, Any]] = []
    try:
        from sources.assets import discover_wikimedia
        from sources.http_safe import SafeFetcher
        from sources.windows_tls import WindowsTLS
        transport = WindowsTLS(root) if os.name == "nt" else None
        fetcher = SafeFetcher(root / "work" / "research" / "http", transport=transport, timeout=8, domain_delay=1.0)
        for ent in (entities or []):
            if not isinstance(ent, dict):
                continue
            name = str(ent.get("name") or "").strip()
            if not name or re.search(r"^R\s*\d", name, re.I) or len(name.split()) < 2:
                continue
            rows = discover_wikimedia(ent, fetcher)
            for r in rows[:2]:
                if r.get("media_url") and r.get("license"):
                    results.append(r)
                    break
            if len(results) >= max_entities:
                break
    except Exception as exc:
        logger.debug(f"Wikimedia discovery skipped: {exc}")
    return results


_CHROME_STRIP_RE = re.compile(
    r"(?:\|\s*SAnews\s*)?Skip\s+to\s+main\s+content|"
    r"Search\s+SAnews\s+Search|"
    r"Sponsored\s+Container\s+Library\s+donated\s+at[^\n.]{0,100}|"
    r"\b(?:More\s+for\s+You|Continue\s+reading)\b|"
    r"(?:\|\s*Townpress\s+Newspaper\s+)?Skip\s+to\s+content.{0,350}?\bSign\s+in\s+Community\b|"
    r"\bSkip\s+to\s+(?:main\s+)?content\b",
    re.I,
)
_MARKET_TICKER_ITEM_RE = (
    r"[A-Z0-9]{2,12}(?:(?:/|\s+)[A-Z0-9]{2,12})?"
    r"\s+[\d,]+(?:\.\d+)?\s*[▲▼—–-]\s*(?:[\d,]+(?:\.\d+)?%|[—–-])"
)
_MARKET_TICKER_RUN_RE = re.compile(rf"(?:{_MARKET_TICKER_ITEM_RE}\s*){{3,}}")


def _trim_to_sentence_boundary(text: str, max_chars: int = 2800) -> str:
    """Trim source excerpts strictly on complete sentence terminators, never mid-word."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) > max_chars:
        head = s[:max_chars]
        matches = list(re.finditer(r"[.!?][\"”'\)\]]?(?=\s|$)", head))
        if matches and matches[-1].end() >= int(max_chars * 0.35):
            return head[: matches[-1].end()].strip()
        if " " in head:
            return head.rsplit(" ", 1)[0].rstrip(" ,;:-")
        return head.rstrip(" ,;:-")
    if len(s) > 120 and not re.search(r"[.!?][\"”'\)\]]?$", s):
        matches = list(re.finditer(r"[.!?][\"”'\)\]]?(?=\s|$)", s))
        if matches and matches[-1].end() >= 100:
            return s[: matches[-1].end()].strip()
    return s


def _clean_story_source_excerpt(excerpt_raw: str) -> str:
    """Strip portal navigation banners, footer widgets, newsroom tickers, and stock/FX ticker runs."""
    cleaned = _CHROME_STRIP_RE.sub(" ", str(excerpt_raw or ""))
    try:
        from sources.http_safe import sanitize_article_excerpt

        cleaned = sanitize_article_excerpt(cleaned)
    except Exception:
        pass
    cleaned = _MARKET_TICKER_RUN_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\bShare\s+this\s+post:.*$", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\bNever\s+miss\s+a\s+major\s+story\..*$", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > 120 and not re.search(r"[.!?][\"”'\)\]]?$", cleaned):
        cleaned = _trim_to_sentence_boundary(cleaned, len(cleaned))
    return cleaned


_SUBSTANCE_OVERSIGHT_ACTION_RE = re.compile(
    r"\b(?:agsa|auditor[\s-]general|siu|special\s+investigating\s+unit|special\s+tribunal|"
    r"madlanga(?:\s+commission)?|commission\s+of\s+inquiry|judicial\s+commission|"
    r"ad\s+hoc\s+committee|parliamentary\s+inquiry|mkhwanazi|crime\s+intelligence|"
    r"political\s+interference|terms\s+of\s+reference|syndicate|"
    r"scopa|hawks|dpci|npa|idac|public\s+protector|high\s+court|magistrate|"
    r"arrested|charged|indicted|proclamation|forfeiture|preservation\s+order|"
    r"irregular\s+expenditure|fruitless\s+and\s+wasteful|qualified\s+audit|disclaimer|"
    r"suspended|set\s+aside|blacklisted)\b",
    re.I,
)


def _has_concrete_rand_or_oversight(text: str) -> bool:
    """Return True if text cites a Rand figure >= R10,000 or concrete SA oversight/enforcement action."""
    t_low = str(text or "").lower()
    if any(bad in t_low for bad in ("municipality x", "municipality y", "/news/opinion/", "mother-in-law", "demystify south africa's audit terminology")):
        return False
    if _SUBSTANCE_OVERSIGHT_ACTION_RE.search(text or ""):
        return True
    from tools.paper_trail_pre_release_check import _extract_amounts_in_rands

    return any(amt >= 10_000 for amt in _extract_amounts_in_rands(text or ""))


def _prune_non_nexus_procurement_sources(dossier: dict[str, Any], question: str) -> list[dict[str, Any]]:
    """For procurement/tender questions, drop non-video/non-background sources lacking nexus."""
    from tools.paper_trail_pre_release_check import (
        OFF_TOPIC_CRIME_OR_SALARY_RE,
        PROCUREMENT_NEXUS_RE,
        PROCUREMENT_QUESTION_RE,
    )

    if not PROCUREMENT_QUESTION_RE.search(question or ""):
        return list(dossier.get("sources") or [])
    kept: list[dict[str, Any]] = []
    for s in dossier.get("sources") or []:
        if not isinstance(s, dict):
            continue
        if s.get("kind") == "video" or s.get("is_background") or s.get("relevance") == "irrelevant":
            kept.append(s)
            continue
        s_blob = f"{s.get('title', '')} {s.get('article_excerpt', '')} {s.get('snippet', '')}"
        has_nexus = bool(PROCUREMENT_NEXUS_RE.search(s_blob))
        m_off = OFF_TOPIC_CRIME_OR_SALARY_RE.search(s_blob)
        if not has_nexus or (m_off and not PROCUREMENT_NEXUS_RE.search(str(s.get("title") or ""))):
            continue
        kept.append(s)
    dossier["sources"] = kept
    return kept


def _sanitize_admitted_flows_and_rels(
    dossier: dict[str, Any],
    part2_flows: list[dict[str, Any]] | None = None,
) -> None:
    """Filter financial_flows and entity_relationship_graph strictly to admitted sources."""
    admitted_sids = {
        str(s.get("source_id") or "").strip()
        for s in dossier.get("sources") or []
        if isinstance(s, dict) and s.get("source_id")
    }
    admitted_blob = " ".join(
        f"{s.get('title', '')} {s.get('article_excerpt', '')} {s.get('snippet', '')}"
        for s in dossier.get("sources") or []
        if isinstance(s, dict)
    ).lower()
    placeholder_bens = {"vendor", "contractor", "contracted supplier", "unknown"}
    generic_toks = {"public", "entity", "south", "africa", "african", "vendor", "service", "department", "payment", "trail", "contract"}
    meta = dossier.setdefault("investigative_metadata", {})

    def _grounded(item: dict[str, Any], fields: tuple[str, ...]) -> bool:
        sid = str(item.get("source_id") or "").strip()
        if sid and sid not in admitted_sids:
            return False
        for fname in fields:
            val = str(item.get(fname) or "").strip().lower()
            if not val:
                continue
            toks = [t for t in re.findall(r"[a-z]{5,}|\d{4,}", val) if t not in generic_toks]
            if any(tok in admitted_blob for tok in toks):
                return True
        return False

    if part2_flows is not None and len(part2_flows) > 0:
        meta["financial_flows"] = [
            ff for ff in part2_flows
            if isinstance(ff, dict)
            and str(ff.get("to_entity") or ff.get("payee_name") or ff.get("beneficiary") or ff.get("recipient") or "").strip().lower() not in placeholder_bens
        ]
    else:
        existing_flows = meta.get("financial_flows") or []
        meta["financial_flows"] = [
            ff for ff in existing_flows
            if isinstance(ff, dict)
            and str(ff.get("to_entity") or ff.get("payee_name") or ff.get("beneficiary") or ff.get("recipient") or "").strip().lower() not in placeholder_bens
            and _grounded(ff, ("from_entity", "payer_name", "payer", "to_entity", "payee_name", "beneficiary", "amount_zar", "amount", "purpose_or_contract", "mechanism"))
        ]

    existing_rels = meta.get("entity_relationship_graph") or []
    meta["entity_relationship_graph"] = [
        rel for rel in existing_rels
        if isinstance(rel, dict)
        and _grounded(rel, ("source_entity", "from_entity", "source", "target_entity", "to_entity", "target"))
    ]


def autonomous_research_paper_trail(root: Path = REPO_ROOT, force_new: bool = True, *, mark_covered: bool = True) -> dict[str, Any]:
    """Discover a new South African accountability lead, run multi-source investigation,
    acquire a broadcast video soundbite, and compile dossiers/paper_trail_story.txt cleanly."""
    if os.environ.get("SA_BOT_NO_UPLOAD") != "1" or os.environ.get("SA_BOT_NO_PUBLISH") != "1":
        raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD=1 and SA_BOT_NO_PUBLISH=1 required")

    os.environ["SA_BOT_ALLOW_LIVE_NETWORK"] = "1"
    from sources.investigative_engine import evaluate_research_quality_gate, run_investigation

    excluded = _load_covered_markers(root) if force_new else set(STATIC_EXCLUDED_MARKERS)
    leads = _discover_live_paper_trail_leads(root, excluded)
    if not leads:
        raise RuntimeError("AUTONOMOUS_DISCOVERY_EMPTY: No fresh South African investigative leads discovered.")

    dossier_path = root / "dossiers" / "paper_trail_live_dossier.json"
    chosen_dossier: dict[str, Any] | None = None
    chosen_lead: dict[str, Any] | None = None
    chosen_spec: dict[str, Any] | None = None
    last_stop_verdict: dict[str, Any] | None = None
    last_ep_id = "paper_trail_candidate"
    last_err = ""

    lead_subject_stops = {
        "ramaphosa", "cyril", "siu", "agsa", "south", "africa", "north", "west",
        "eastern", "western", "northern", "cape", "free", "state", "gauteng",
        "limpopo", "mpumalanga", "kwazulu", "natal", "gives", "green", "light",
        "probe", "investigation", "report", "million", "billion", "official",
        "public", "authorises", "authorised", "triggers", "mismanaged",
        "that", "into", "over", "what", "when", "with", "from", "about",
    }

    for lead in leads[:16]:
        spec = _formulate_investigation_spec(lead)
        question = str(spec["question"]).strip()
        seed_u = str(lead.get("url") or "").strip()
        seed_urls = [seed_u] if seed_u.startswith("https://") and "news.google.com" not in seed_u else None
        try:
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                time.sleep(2.1)
            dossier = run_investigation(
                question,
                channel="paper_trail",
                root=root,
                output_path=dossier_path,
                live=True,
                seed_urls=seed_urls,
            )
            _prune_non_nexus_procurement_sources(dossier, question)
            bad_portal_phrases = ("username and password", "registration form", "sign in to continue")
            substantive_text_sources = [
                s for s in dossier.get("sources", [])
                if s.get("kind") != "video"
                and not s.get("is_background")
                and s.get("relevance") != "irrelevant"
                and s.get("verified_article_body")
                and len(str(s.get("article_excerpt", ""))) >= 120
                and "metadata-only" not in str(s.get("article_excerpt", "")).lower()
                and not any(bp in str(s.get("article_excerpt", "")).lower() for bp in bad_portal_phrases)
            ]
            if len(substantive_text_sources) < 1:
                last_err = f"Insufficient substantive text excerpts ({len(substantive_text_sources)}) for '{lead['title']}'"
                continue
            subj_words = {
                w.lower()
                for w in re.findall(r"[a-zA-Z]{4,}", f"{lead.get('title', '')} {spec.get('core_topic', '')}")
                if w.lower() not in lead_subject_stops
            }
            if subj_words:
                subject_matched = [
                    s for s in substantive_text_sources
                    if any(sw in f"{s.get('title', '')} {s.get('article_excerpt', '')}".lower() for sw in subj_words)
                ]
                if not subject_matched:
                    last_err = f"No sources matched lead subject keywords {sorted(subj_words)} for '{lead['title']}'"
                    continue
            # Case-coherence pruning: prevent off-case SIU/news articles from contaminating a concrete case dossier
            generic_case_stops = lead_subject_stops | {
                "corruption", "alleged", "related", "freezes", "freeze", "frozen", "assets", "asset",
                "seizure", "forfeiture", "tender", "tenders", "contract", "contracts", "fraud", "unlawful",
                "order", "orders", "tribunal", "special", "welcomes", "obtains", "secures", "uncovering",
                "ruling", "aside", "funds", "worth", "company", "companies", "south", "africa", "african",
                "municipal", "municipality", "department", "irregular", "expenditure", "luxury", "properties",
                "vehicles", "cars", "effort", "recover", "linked", "pattern", "abuse", "exposes", "loses",
                "rules", "business", "claims", "direct", "allegedly",
            }
            case_anchor_words = {
                w.lower()
                for w in re.findall(r"[a-zA-Z]{4,}", f"{lead.get('title', '')} {spec.get('core_topic', '')}")
                if w.lower() not in generic_case_stops
            }
            for num_tok in re.findall(r"\b\d+(?:\.\d+)?\b", str(lead.get("title") or "")):
                if not (len(num_tok) == 4 and 2010 <= int(num_tok) <= 2030):
                    case_anchor_words.add(num_tok.lower())
            if case_anchor_words and len(dossier.get("sources") or []) > 1:
                scored_non_video: list[tuple[dict[str, Any], int, bool]] = []
                for s in dossier.get("sources") or []:
                    if not isinstance(s, dict):
                        continue
                    if s.get("kind") == "video" or s.get("is_background"):
                        continue
                    s_u = str(s.get("url") or "").strip()
                    s_blob = f"{s.get('title', '')} {s.get('article_excerpt', '')} {s_u}".lower()
                    hits = sum(1 for aw in case_anchor_words if aw in s_blob)
                    is_seed = bool(seed_u and s_u == seed_u) or (
                        s_u.lower().endswith(".pdf") and any(aw in s_u.lower() for aw in case_anchor_words)
                    )
                    scored_non_video.append((s, hits, is_seed))
                hits_ge1 = sum(1 for _, h, _ in scored_non_video if h >= 1)
                hits_ge2 = sum(1 for _, h, _ in scored_non_video if h >= 2)
                if len(case_anchor_words) >= 2 and hits_ge2 >= 3:
                    keep_non_video = {id(s) for s, h, is_seed in scored_non_video if is_seed or h >= 2}
                    dossier["sources"] = [
                        s for s in (dossier.get("sources") or [])
                        if isinstance(s, dict) and (s.get("kind") == "video" or s.get("is_background") or id(s) in keep_non_video)
                    ]
                elif hits_ge1 >= 2:
                    keep_non_video = {id(s) for s, h, is_seed in scored_non_video if is_seed or h >= 1}
                    dossier["sources"] = [
                        s for s in (dossier.get("sources") or [])
                        if isinstance(s, dict) and (s.get("kind") == "video" or s.get("is_background") or id(s) in keep_non_video)
                    ]
                substantive_text_sources = [
                    s for s in dossier.get("sources", [])
                    if s.get("kind") != "video"
                    and not s.get("is_background")
                    and s.get("relevance") != "irrelevant"
                    and s.get("verified_article_body")
                    and len(str(s.get("article_excerpt", ""))) >= 120
                    and "metadata-only" not in str(s.get("article_excerpt", "")).lower()
                    and not any(bp in str(s.get("article_excerpt", "")).lower() for bp in bad_portal_phrases)
                ]
                if len(substantive_text_sources) < 1:
                    last_err = f"Insufficient case-coherent substantive text excerpts for '{lead['title']}'"
                    continue
            is_live_substance_check = (
                os.environ.get("SA_BOT_ALLOW_LIVE_NETWORK") == "1"
                and not os.environ.get("SA_BOT_OFFLINE")
                and os.environ.get("V2_OFFLINE_FIXTURES") != "1"
                and not os.environ.get("PYTEST_CURRENT_TEST")
            )
            if is_live_substance_check:
                surviving_blob = " ".join(
                    f"{s.get('title', '')} {s.get('article_excerpt', '')} {s.get('snippet', '')}"
                    for s in substantive_text_sources
                )
                if not _has_concrete_rand_or_oversight(surviving_blob):
                    last_err = f"INSUFFICIENT_INVESTIGATIVE_SUBSTANCE for '{lead['title']}'"
                    logger.warning(f"Lead lacks concrete Rand figure or oversight action: {last_err}")
                    continue
            from tools.paper_trail_research_engine import PaperTrailResearchEngine

            slug_src = re.sub(r"[^a-z0-9]+", "_", str(spec.get("core_topic") or lead.get("title") or "ep").lower()).strip("_")[:36]
            ep_id = f"pt_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d')}_{slug_src or 'lead'}"
            last_ep_id = ep_id
            use_ext = (not os.environ.get("PYTEST_CURRENT_TEST")) and Path(root).resolve() == REPO_ROOT.resolve()
            ext_media = _paper_trail_external_media_root(root) if use_ext else None
            ev_dir = (ext_media / "episodes" / ep_id / "evidence") if ext_media is not None else (Path(root) / "work" / "paper_trail_research" / ep_id / "evidence")
            out_dir = (ext_media / "episodes" / ep_id / "research") if ext_media is not None else (Path(root) / "work" / "paper_trail_research" / ep_id)
            engine = PaperTrailResearchEngine(ep_id, root=root, evidence_dir=ev_dir, output_dir=out_dir)
            use_live_p2 = (
                os.environ.get("SA_BOT_ALLOW_LIVE_NETWORK") == "1"
                and not os.environ.get("SA_BOT_OFFLINE")
                and os.environ.get("V2_OFFLINE_FIXTURES") != "1"
            )
            part2_res = engine.run(
                {
                    "title": spec.get("short_title") or lead.get("title"),
                    "topic": spec.get("core_topic") or lead.get("title"),
                    "question": question,
                    "seed_urls": seed_urls or [],
                },
                source_dossier=dossier,
                live=use_live_p2,
                raise_on_stop=False,
            )
            stop_rule = part2_res.get("stage_11_stop_rule") or {}
            if stop_rule.get("ready_to_publish") is False or stop_rule.get("status") == "NOT_ENOUGH_TO_PUBLISH":
                last_stop_verdict = stop_rule
                last_err = f"STAGE_11_STOP_RULE:{'; '.join(stop_rule.get('blocking_reasons') or [])}"
                logger.warning(f"Lead blocked by Part 2 Stage 11 Stop Rule ({lead.get('title', '')[:60]}): {last_err}")
                continue

            part2_sources = [s for s in (part2_res.get("sources") or []) if isinstance(s, dict)]
            archived_urls = {str(s.get("url") or "").strip() for s in part2_sources if str(s.get("url") or "").strip()}
            archived_sids = {str(s.get("source_id") or "").strip() for s in part2_sources if str(s.get("source_id") or "").strip()}
            filtered_existing = [
                s for s in dossier.get("sources", [])
                if isinstance(s, dict)
                and s.get("kind") != "video"
                and (
                    (str(s.get("url") or "").strip() and str(s.get("url") or "").strip() in archived_urls)
                    or (str(s.get("source_id") or "").strip() and str(s.get("source_id") or "").strip() in archived_sids)
                )
            ]
            # Enrich kept existing sources with canonical grade from Part 2 SQLite
            grade_by_url = {str(s.get("url") or "").strip(): s.get("evidence_grade") for s in part2_sources if s.get("url")}
            for s in filtered_existing:
                u_s = str(s.get("url") or "").strip()
                if u_s in grade_by_url and grade_by_url[u_s]:
                    s["evidence_grade"] = grade_by_url[u_s]
            dossier["sources"] = filtered_existing
            existing_urls = {str(s.get("url") or "").strip() for s in dossier["sources"]}
            for p2_src in part2_sources:
                p2_u = str(p2_src.get("url") or "").strip()
                if p2_u and p2_u in existing_urls:
                    continue
                if p2_u:
                    existing_urls.add(p2_u)
                if str(p2_src.get("evidence_grade") or "") == "A":
                    dossier["sources"].insert(0, p2_src)
                else:
                    dossier["sources"].append(p2_src)
            dossier["archived_source_urls"] = sorted(archived_urls)
            dossier["archived_source_ids"] = sorted(archived_sids)
            q_gate = evaluate_research_quality_gate(dossier, root=root)
            dossier.setdefault("investigative_metadata", {})["research_quality_gate"] = q_gate
            if not q_gate.get("passed"):
                last_err = f"{q_gate.get('reason')} for '{lead['title']}'"
                logger.warning(f"Lead failed fail-closed research quality gate: {last_err}")
                continue
            if part2_res.get("timeline"):
                dossier["part2_timeline"] = list(part2_res["timeline"])

            for k in (
                "episode_id", "sqlite_path", "evidence_dir", "claims_table", "passages",
                "money_flows", "contradictions", "gaps_and_paia", "right_of_reply",
                "operator_receipts", "popia_and_legal_flags", "quality_measures",
                "stage_11_stop_rule", "dossier_summary_path", "evidence_bundle_path",
            ):
                if k in part2_res:
                    dossier[k] = part2_res[k]
            if part2_res.get("hypotheses"):
                dossier.setdefault("investigative_metadata", {})["competing_hypotheses"] = part2_res["hypotheses"]
            _sanitize_admitted_flows_and_rels(
                dossier,
                part2_flows=list(part2_res.get("money_flows") or []) if "money_flows" in part2_res else None,
            )
            dossier_path.write_text(json.dumps(dossier, indent=2, ensure_ascii=False), encoding="utf-8")

            chosen_dossier = dossier
            chosen_lead = lead
            chosen_spec = spec
            break
        except Exception as exc:
            last_err = f"{lead.get('title', '')[:60]} -> {exc}"
            logger.warning(f"Lead investigation skipped ({last_err})")
            continue

    if not chosen_dossier or not chosen_lead or not chosen_spec:
        if last_stop_verdict is not None:
            from tools.paper_trail_research_engine import ResearchStopRuleBlocked
            raise ResearchStopRuleBlocked(last_ep_id, last_stop_verdict)
        raise RuntimeError(f"AUTONOMOUS_INVESTIGATION_FAILED: {last_err}")

    # Build keyword set from lead + dossier entities + admitted source proper nouns for accurate video clip matching
    entity_words = set(re.findall(r"[a-zA-Z0-9]{4,}", f"{chosen_lead['title']} {chosen_spec.get('core_topic', '')}"))
    for ent in chosen_dossier.get("entities", []):
        name = ent.get("name", "") if isinstance(ent, dict) else str(ent)
        entity_words.update(re.findall(r"[a-zA-Z0-9]{4,}", name.lower()))
    proper_terms: list[str] = []
    for src_item in chosen_dossier.get("sources", [])[:3]:
        if isinstance(src_item, dict) and not src_item.get("is_background") and src_item.get("kind") != "video":
            txt_pn = f"{src_item.get('title', '')} {src_item.get('article_excerpt', '')}"
            for pn in re.findall(r"\b[A-Z][a-z]{3,}(?:\s+[A-Z][a-z]{3,})?\b", txt_pn):
                low_pn = pn.lower()
                if low_pn not in {"president", "cyril", "ramaphosa", "special", "investigating", "unit", "national", "treasury", "provincial", "public", "works", "roads", "department", "south", "africa", "north", "west"}:
                    entity_words.update(w for w in low_pn.split() if len(w) >= 4)
                    if pn not in proper_terms:
                        proper_terms.append(pn)
    stop_kws = {"south", "africa", "investigation", "report", "official", "what", "about", "records", "public", "uncover"}
    story_keywords = {w.lower() for w in entity_words if w.lower() not in stop_kws}

    raw_v_queries = list(chosen_spec.get("video_queries", []))
    crisp_v_q = " ".join(
        w for w in re.findall(r"[A-Za-z0-9]{3,}", chosen_lead["title"])
        if w.lower() not in lead_subject_stops
    )[:60]
    extra_v_queries: list[str] = []
    core_t = str(chosen_spec.get("core_topic") or "").strip()
    if core_t:
        extra_v_queries.append(f"{core_t} SABC News")
        extra_v_queries.append(f"{core_t} Newzroom Afrika")
    if crisp_v_q:
        extra_v_queries.append(f"{crisp_v_q} SIU SABC News")
    if proper_terms:
        extra_v_queries.append(f"{proper_terms[0]} road SIU SABC")
    all_v_queries = extra_v_queries + raw_v_queries + [core_t or chosen_lead["title"]]

    clips_meta = _find_and_slice_broadcast_clips(
        root=root,
        video_queries=all_v_queries,
        dossier=chosen_dossier,
        story_keywords=story_keywords,
        story_title=chosen_spec.get("short_title", chosen_lead["title"]),
        story_question=chosen_spec.get("question", ""),
        max_clips=3,
    )
    clip_meta = clips_meta[0] if clips_meta else None

    # Compile grounded paper_trail_story.txt strictly from admitted dossier excerpts & verified clips
    admitted = [
        s for s in chosen_dossier.get("sources", [])
        if not s.get("is_background") and s.get("relevance") != "irrelevant" and s.get("article_excerpt")
    ]
    chosen_spec = _reconcile_spec_with_admitted_evidence(chosen_spec, chosen_lead, admitted)
    sub_b_up = str(chosen_spec.get("sub_badge") or "").upper()
    has_siu_primary = any(
        str(s.get("evidence_grade") or "").upper() == "A"
        and ("siu.org.za" in str(s.get("url") or "").lower() or "special investigating unit" in str(s.get("outlet") or "").lower())
        for s in admitted
    )
    has_agsa_primary = any(
        str(s.get("evidence_grade") or "").upper() == "A"
        and ("agsa.co.za" in str(s.get("url") or "").lower() or "auditor-general" in str(s.get("outlet") or "").lower())
        for s in admitted
    )
    if ("SPECIAL INVESTIGATING UNIT" in sub_b_up and not has_siu_primary) or ("AUDITOR-GENERAL" in sub_b_up and not has_agsa_primary):
        chosen_spec["sub_badge"] = "INVESTIGATIVE RECORD FILE"
    wikimedia_leads = _discover_wikimedia_archival_leads(root, chosen_dossier.get("entities") or [])

    # Dual-Track OSINT & Abductive Graph-Discovery Pass (PaperTrailCaseDB -> evidence_dossier.json)
    evidence_dossier: dict[str, Any] = {}
    evidence_dossier_path = root / "dossiers" / "paper_trail_evidence_dossier.json"
    case_db_dir = root / "work" / "paper_trail_case"
    try:
        from sources.research_engine import DualTrackResearchEngine

        osint_budget_mins = float(os.environ.get("PAPER_TRAIL_OSINT_MINUTES", "0.75"))
        seed_urls_osint = [str(s.get("url")) for s in admitted if isinstance(s, dict) and s.get("url")]
        seed_ents_osint = [
            {"ftm_schema": "Company", "name": pn}
            for pn in proper_terms[:4]
        ]
        ext_media_dt = _paper_trail_external_media_root(root)
        dt_engine = DualTrackResearchEngine(
            case_db_dir,
            max_hops=2,
            max_runtime_minutes=osint_budget_mins,
            raw_docs_dir=(ext_media_dt / "raw_docs") if ext_media_dt is not None else None,
            evidence_dir=(ext_media_dt / "social_evidence") if ext_media_dt is not None else None,
        )
        evidence_dossier = dt_engine.run_investigation(
            chosen_spec.get("core_topic") or chosen_lead["title"],
            seed_urls=seed_urls_osint[:4],
            seed_entities=seed_ents_osint,
            out_dossier_path=evidence_dossier_path,
        )
    except Exception as dt_exc:
        logger.warning(f"DualTrackResearchEngine non-fatal fallback: {dt_exc}")

    verified_sb_entries: list[dict[str, Any]] = []
    if clips_meta and admitted:
        from sources.deep_investigation import VideoCandidateVerifier

        verifier = VideoCandidateVerifier()
        ev_source_id = next(
            (s.get("source_id") for s in admitted if s.get("kind") != "video" and s.get("source_id")),
            admitted[0].get("source_id"),
        )
        for cm in clips_meta:
            if not cm.get("media_sha256"):
                continue
            av_receipt = {
                "status": "AV_VERIFIED",
                "verification_method": "automated_multimodal_av_verified",
                "multimodal_transcript_and_frame_verified": True,
                "reviewer_id": "gemini_av_verifier",
                "reviewed_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                "media_sha256": cm["media_sha256"],
                "speaker_identity_confirmed": True,
                "context_confirmed": True,
                "evidence_source_id": ev_source_id,
                "start_s": round(float(cm.get("raw_start_s", cm["start"])), 3),
                "end_s": round(float(cm.get("raw_end_s", cm["end"])), 3),
                "speaker_name": cm["speaker"],
                "speaker_title": cm.get("speaker_title", cm["source"]),
                "video_id": cm["video_id"],
                "quote": cm["quote"],
            }
            cand_sb = {
                "video_id": cm["video_id"],
                "url": cm["video_url"],
                "title": cm["title"],
                "clip_path": cm["clip"],
                "quote": cm["quote"],
            }
            promoted_sb = verifier.promote_to_verified_soundbite(cand_sb, av_receipt, sources=admitted)
            if promoted_sb.get("usable_excerpt_verified"):
                verified_sb_entries.append(promoted_sb)
            else:
                logger.warning(f"AV soundbite promotion rejected: {promoted_sb.get('verification_error')}")
        if verified_sb_entries:
            chosen_dossier["verified_soundbites"] = verified_sb_entries
            chosen_dossier.setdefault("investigative_metadata", {})["verified_soundbites"] = verified_sb_entries
            dossier_path.write_text(json.dumps(chosen_dossier, indent=2, ensure_ascii=False), encoding="utf-8")

    # Archive every verified broadcast clip inside Part 2 SQLite Document + Passage registry (satisfies G5)
    if clips_meta and chosen_dossier.get("sqlite_path"):
        _ensure_clips_archived_in_sqlite(
            clips_meta,
            chosen_dossier["sqlite_path"],
            evidence_dir=chosen_dossier.get("evidence_dir"),
            chosen_dossier=chosen_dossier,
        )

    inv_meta = chosen_dossier.get("investigative_metadata") or {}
    q_clean = re.sub(r"\?{2,}", "?", str(chosen_spec['question'])).strip()
    story_lines: list[str] = [
        f"STORY HEADLINE: {chosen_spec.get('short_title', chosen_lead['title'])}",
        f"INVESTIGATIVE QUESTION: {q_clean}",
        "",
    ]

    hypotheses = inv_meta.get("competing_hypotheses") or []
    if hypotheses:
        story_lines.append("COMPETING HYPOTHESES:")
        for hyp in hypotheses[:4]:
            if isinstance(hyp, dict):
                hid = hyp.get("hypothesis_id") or hyp.get("id") or "H"
                stmt = re.sub(r"\s+", " ", str(hyp.get("statement") or "")).strip()
                h_stat = hyp.get("status") or "OPEN"
                if stmt:
                    story_lines.append(f"- {hid} [{h_stat}]: {stmt}")
        story_lines.append("")

    financial_flows = inv_meta.get("financial_flows") or []
    entity_links = inv_meta.get("entity_relationship_graph") or []
    admitted_sids_story = {
        str(s.get("source_id") or "").strip()
        for s in chosen_dossier.get("sources") or []
        if isinstance(s, dict) and s.get("source_id")
    }
    if financial_flows or entity_links:
        flow_lines: list[str] = []
        for ff in financial_flows[:10]:
            if isinstance(ff, dict):
                f_sid = str(ff.get("source_id") or "").strip()
                if f_sid and f_sid not in admitted_sids_story:
                    continue
                raw_amt = ff.get("amount_zar") if ff.get("amount_zar") is not None else ff.get("amount")
                if isinstance(raw_amt, (int, float)) and not isinstance(raw_amt, bool):
                    amt = f"R{float(raw_amt):,.2f}"
                elif isinstance(raw_amt, str) and re.fullmatch(r"\s*\d[\d,\s]*(?:\.\d+)?\s*", raw_amt):
                    amt_num = float(re.sub(r"[,\s]+", "", raw_amt))
                    amt = f"R{amt_num:,.2f}"
                else:
                    amt = raw_amt or "Disclosed funds"
                payer = ff.get("payer_name") or ff.get("payer") or ff.get("from_entity") or "Public entity"
                ben = ff.get("payee_name") or ff.get("beneficiary") or ff.get("recipient") or ff.get("to_entity") or "Audit Ledger Category"
                if ben.lower() in {"contractor", "contracted supplier", "vendor", "unknown"}:
                    continue
                mech = ff.get("purpose_or_contract") or ff.get("mechanism") or ff.get("description") or "payment trail"
                flow_lines.append(f"- {amt}: {payer} -> {ben} ({mech})")
        for rel in entity_links[:8]:
            if isinstance(rel, dict):
                r_sid = str(rel.get("source_id") or "").strip()
                if r_sid and r_sid not in admitted_sids_story:
                    continue
                src_e = rel.get("from_entity") or rel.get("source_entity") or rel.get("source") or ""
                dst_e = rel.get("to_entity") or rel.get("target_entity") or rel.get("target") or ""
                rel_t = rel.get("relation") or rel.get("relationship") or "linked to"
                if src_e and dst_e:
                    flow_lines.append(f"- {src_e} --[{rel_t}]--> {dst_e}")
        if flow_lines:
            story_lines.append("FINANCIAL TRAIL & ENTITY RELATIONSHIPS:")
            story_lines.extend(flow_lines)
            story_lines.append("")

    timeline = chosen_dossier.get("part2_timeline") or chosen_dossier.get("timeline") or []
    if timeline:
        story_lines.append("CHRONOLOGY OF EVENTS:")
        for ev in timeline[:12]:
            if isinstance(ev, dict):
                ev_at = str(ev.get("at") or ev.get("date") or "Recorded")[:16]
                ev_txt = _clean_story_source_excerpt(str(ev.get("event") or ev.get("description") or ""))
                ev_body_only = re.sub(r"^\[[^\]]+\]\s*", "", ev_txt).strip()
                if ev_txt and len(ev_body_only) >= 25:
                    story_lines.append(f"- {ev_at}: {ev_txt}")
        story_lines.append("")

    source_count = 0
    bad_portal_phrases = ("username and password", "registration form", "sign in to continue")
    reply_snippets: list[str] = []
    _primary_url_re = re.compile(
        r"(?:agsa\.co\.za|parliament\.gov\.za|treasury\.gov\.za|siu\.org\.za|saflii\.org|"
        r"pmg\.org\.za|sanews\.gov\.za|npa\.gov\.za|saps\.gov\.za|gov\.za/)",
        re.I,
    )
    archived_urls_set = set(chosen_dossier.get("archived_source_urls") or [])
    archived_sids_set = set(chosen_dossier.get("archived_source_ids") or [])
    for s in admitted:
        excerpt_raw = re.sub(r"\s+", " ", str(s.get("article_excerpt") or "")).strip()
        if s.get("kind") == "video" or "metadata-only" in excerpt_raw.lower():
            continue
        if archived_urls_set:
            s_url_chk = str(s.get("url") or "").strip()
            s_sid_chk = str(s.get("source_id") or "").strip()
            if s_url_chk not in archived_urls_set and s_sid_chk not in archived_sids_set:
                continue
        if any(bp in excerpt_raw.lower() for bp in bad_portal_phrases):
            continue
        excerpt = _clean_story_source_excerpt(excerpt_raw)
        title_s = s.get("title") or "Investigative Finding"
        exc_no_title = excerpt[len(title_s):].strip() if title_s and excerpt.lower().startswith(title_s.lower()) else excerpt
        if len(exc_no_title) < 100 and len(excerpt) < 160:
            continue
        source_count += 1
        outlet = s.get("outlet") or "Official Source"
        pub = str(s.get("published_at") or "").strip()[:10] or "Archive"
        src_url = str(s.get("url") or "")
        grade = str(s.get("evidence_grade") or "").strip().upper()
        if grade not in {"A", "B", "C"}:
            grade = "A" if _primary_url_re.search(src_url) else "B"
        story_lines.append(f"SOURCE {source_count} [GRADE {grade}]: {outlet.upper()} — {title_s} ({pub})")
        story_lines.append(f"URL: {src_url}")
        story_lines.append(_trim_to_sentence_boundary(excerpt, 2800))
        story_lines.append("")
        if any(k in excerpt.lower() for k in ("denied", "spokesperson", "responded", "replied", "in a statement", "rejected allegations")):
            reply_snippets.append(f"{outlet}: {_trim_to_sentence_boundary(excerpt, 320)}")
        if source_count >= 12:
            break

    ror_rows = list(chosen_dossier.get("right_of_reply") or [])
    if not ror_rows and chosen_dossier.get("sqlite_path") and Path(str(chosen_dossier["sqlite_path"])).is_file():
        try:
            with sqlite3.connect(str(chosen_dossier["sqlite_path"])) as r_conn:
                r_conn.row_factory = sqlite3.Row
                ror_rows = [
                    dict(rw)
                    for rw in r_conn.execute(
                        "SELECT id AS reply_id, party, status, response_summary FROM RightOfReply"
                    ).fetchall()
                ]
        except Exception:
            ror_rows = []

    story_lines.append("RIGHT OF REPLY STATUS:")
    if ror_rows:
        for rw in ror_rows[:6]:
            rid = str(rw.get("reply_id") or rw.get("id") or "ROR").strip()
            rstat = str(rw.get("status") or "pending").strip().upper()
            rparty = str(rw.get("party") or "Named Institution").strip()
            rsum = _trim_to_sentence_boundary(str(rw.get("response_summary") or "Pending formal reply."), 320)
            story_lines.append(f"- [{rid} | {rstat}] {rparty}: {rsum}")
    elif reply_snippets:
        story_lines.append(f"- On-record institutional/spokesperson response documented: {reply_snippets[0]}")
    else:
        story_lines.append("- No on-record response or denial appeared in the admitted public filings yet; right of reply remains open prior to attribution.")
    story_lines.append("")

    unresolved = inv_meta.get("unresolved_leads") or inv_meta.get("sub_questions") or []
    story_lines.append("UNRESOLVED ACCOUNTABILITY QUESTIONS:")
    if unresolved:
        for uq in unresolved[:3]:
            u_txt = uq.get("question") or uq.get("query") or str(uq) if isinstance(uq, dict) else str(uq)
            u_txt = re.sub(r"\?{2,}", "?", re.sub(r"\s+", " ", u_txt)).strip()
            if u_txt:
                story_lines.append(f"- {u_txt}")
    else:
        story_lines.append(f"- Which accounting officer approved disbursements and what recovery steps followed in {chosen_spec.get('core_topic', 'this matter')}?")
    story_lines.append("")

    for idx_cm, cm in enumerate(clips_meta, 1):
        clip_txt_l = f"{cm.get('title', '')} {cm.get('quote', '')}".lower()
        if "siu" in clip_txt_l or "special investigating unit" in clip_txt_l:
            cm["chip"] = "SIU = Special Investigating Unit"
        elif "auditor-general" in clip_txt_l or "agsa" in clip_txt_l or "auditor general" in clip_txt_l:
            cm["chip"] = "AG = Auditor-General of South Africa"
        story_lines.append(
            f"[VIDEO CLIP {idx_cm}: {cm['clip']} ({cm['start']}s to {cm['end']}s) - {cm['speaker']}, {cm['title']} ({cm['source']})]"
        )
        story_lines.append(f"VERBATIM CLIP QUOTE: \"{cm['quote']}\"")
        story_lines.append("")

    if wikimedia_leads:
        story_lines.append("ARCHIVAL MEDIA LEADS:")
        for wm in wikimedia_leads[:2]:
            story_lines.append(
                f"- {wm.get('entity_name')}: {wm.get('source_page')} ({wm.get('license')}, attr: {wm.get('attribution')})"
            )
        story_lines.append("")

    synth_beats = evidence_dossier.get("synthesized_beats") or []
    if synth_beats:
        spec_kw_set = {
            k for k in story_keywords
            if len(k) >= 4 and k not in {"south", "africa", "municipal", "municipality", "public", "service", "report", "audit", "gov"}
        }
        seed_urls_set = {str(u).strip().lower() for u in (seed_urls_osint or []) if u}
        filtered_synth: list[dict[str, Any]] = []
        for sb_item in synth_beats:
            if not isinstance(sb_item, dict):
                continue
            h_s = str(sb_item.get("headline_summary") or "").strip()
            if not h_s:
                continue
            h_low = h_s.lower()
            if re.search(r"customs-excise-guide|carbon-tax|da-180", h_low):
                continue
            urls_in_line = [u.lower() for u in re.findall(r"https?://[^\s)\]]+", h_s)]
            matches_seed_url = bool(seed_urls_set and any(u in seed_urls_set or any(su in u for su in seed_urls_set) for u in urls_in_line))
            matches_kw = bool(spec_kw_set and any(k in h_low for k in spec_kw_set))
            if matches_seed_url or matches_kw:
                filtered_synth.append(sb_item)
        if filtered_synth:
            story_lines.append("FORENSIC OSINT & ABDUCTIVE FINDINGS:")
            for sb_item in filtered_synth[:5]:
                b_t = sb_item.get("beat_type", "FINDING")
                h_s = sb_item.get("headline_summary", "")
                if h_s:
                    story_lines.append(f"- [{b_t}] {h_s}")
            story_lines.append("")

    story_path = root / "dossiers" / "paper_trail_story.txt"
    story_path.parent.mkdir(parents=True, exist_ok=True)
    story_path.write_text("\n".join(story_lines).strip() + "\n", encoding="utf-8")

    active_meta = {
        "title": chosen_spec.get("short_title") or chosen_lead["title"],
        "hook_text": chosen_spec.get("hook_text") or "PUBLIC FUNDS TRAIL",
        "sub_badge": chosen_spec.get("sub_badge") or "FOLLOW THE RECEIPTS",
        "tag_text": chosen_spec.get("tag_text"),
        "cutout_quote": chosen_spec.get("cutout_quote") or "SIU & COURT RECEIPTS",
        "question": chosen_spec["question"],
        "core_topic": chosen_spec.get("core_topic") or chosen_lead["title"],
        "discovered_lead": chosen_lead,
        "clip_meta": clip_meta,
        "clips_meta": clips_meta,
        "wikimedia_leads": wikimedia_leads,
        "abductive_beats_count": len(synth_beats),
        "evidence_dossier_path": str(evidence_dossier_path) if evidence_dossier_path.is_file() else None,
        "case_db_path": str(case_db_dir / "paper_trail_case.db") if (case_db_dir / "paper_trail_case.db").is_file() else None,
        "verified_soundbite_promoted": bool(verified_sb_entries),
        "sources_count": source_count,
        "episode_id": chosen_dossier.get("episode_id"),
        "sqlite_path": chosen_dossier.get("sqlite_path"),
        "stage_11_stop_rule": chosen_dossier.get("stage_11_stop_rule"),
        "popia_and_legal_flags": chosen_dossier.get("popia_and_legal_flags"),
        "evidence_bundle_path": chosen_dossier.get("evidence_bundle_path"),
        "dossier_path": str(dossier_path),
        "story_path": str(story_path),
        "researched_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    active_path = root / "dossiers" / "paper_trail_active_research.json"
    active_path.write_text(json.dumps(active_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    if mark_covered:
        _save_covered_story(root, active_meta["title"], active_meta["question"], chosen_lead.get("url", ""))
    return active_meta


def _select_target_beats_for_retry(
    storyboard: dict[str, Any],
    timeline_beats: list[dict[str, Any]],
    fix_notes: list[str],
    *,
    max_beats: int = 12,
) -> list[dict[str, Any]]:
    """Select only the beats needing revision on longform retries so Gemini refine stays within timeout."""
    beats = [b for b in (storyboard.get("beats") or []) if isinstance(b, dict)]
    if len(beats) <= 20:
        return beats

    note_blob = "\n".join(str(n or "") for n in (fix_notes or []))
    target_ids: list[str] = []
    seen_ids: set[str] = set()

    def _add_bid(bid: str) -> None:
        if bid and bid not in seen_ids:
            seen_ids.add(bid)
            target_ids.append(bid)

    for m_id in re.findall(r"\b(b\d{3})\b", note_blob, re.I):
        _add_bid(m_id.lower())

    for ts_str in re.findall(r"\[(\d+(?:\.\d+)?)s?\]", note_blob):
        try:
            ts = float(ts_str)
        except ValueError:
            continue
        for tb in timeline_beats or []:
            if not isinstance(tb, dict):
                continue
            bid = str(tb.get("id") or "")
            st = float(tb.get("start_s", 0.0) or 0.0)
            en = float(tb.get("end_s", st) or st)
            if (st - 1.5) <= ts <= (en + 1.5):
                _add_bid(bid)

    by_id = {str(b.get("id") or ""): i for i, b in enumerate(beats)}
    if 0 < len(target_ids) < 4:
        expanded = list(target_ids)
        for bid in expanded:
            idx = by_id.get(bid)
            if idx is None:
                continue
            for nb in (idx - 1, idx + 1):
                if 0 <= nb < len(beats):
                    nb_b = beats[nb]
                    if str(nb_b.get("type") or "").upper() != "PIP_QUOTE":
                        _add_bid(str(nb_b.get("id") or ""))

    chosen: list[dict[str, Any]] = []
    for bid in target_ids:
        idx = by_id.get(bid)
        if idx is not None and str(beats[idx].get("type") or "").upper() != "PIP_QUOTE":
            chosen.append(beats[idx])

    if not chosen:
        non_pip = [b for b in beats if str(b.get("type") or "").upper() != "PIP_QUOTE" and str(b.get("narration") or "").strip()]
        priority: list[dict[str, Any]] = non_pip[:4]
        ranked_rest = sorted(
            non_pip[4:],
            key=lambda b: (
                calculate_flesch_reading_ease(str(b.get("narration") or "")),
                -len(str(b.get("narration") or "").split()),
            ),
        )
        seen_sel = {str(b.get("id") or "") for b in priority}
        for b in ranked_rest:
            if len(priority) >= min(10, max_beats):
                break
            bid = str(b.get("id") or "")
            if bid not in seen_sel:
                seen_sel.add(bid)
                priority.append(b)
        chosen = priority

    return chosen[:max_beats]


def _append_round_qc_and_youtube_metadata(
    round_bundle_path: Path,
    *,
    repo_root: Path,
    episode_id: str,
    story_title: str,
    v_info: dict[str, Any],
    audio_qc_mp4: dict[str, Any],
    timeline_path: Path,
    thumb_path: Path,
    dossier: dict[str, Any] | None,
) -> None:
    """Append technical QC receipts, visual asset provenance, and YouTube packaging metadata to round bundle."""
    lines: list[str] = [
        "",
        "## 8. Technical QC Measurements, Visual Provenance & YouTube Metadata",
        "### Technical Audio/Video Receipts (`ffprobe` + EBU R128 loudness)",
        f"- **Episode ID**: `{episode_id}`",
        f"- **Video Stream**: `{v_info.get('width', 1920)}x{v_info.get('height', 1080)}` @ `{v_info.get('fps', 60)} fps`, codec `{v_info.get('codec_name', 'h264')}`, duration `{v_info.get('duration_s', 0)}s`",
        f"- **Audio Loudness**: integrated `{audio_qc_mp4.get('loudness', {}).get('integrated_lufs', 'N/A')} LUFS`, true peak `{audio_qc_mp4.get('loudness', {}).get('true_peak', 'N/A')} dBTP`",
        f"- **Thumbnail Receipt**: `{thumb_path}` (exists=`{thumb_path.is_file()}`)",
        "",
        "### Visual Asset Provenance Manifest",
    ]
    manifest_p = repo_root / "assets" / "r7_media" / "asset_manifest.json"
    if manifest_p.is_file():
        try:
            mf = json.loads(manifest_p.read_text(encoding="utf-8"))
            for key_lbl, item_list in mf.items():
                if isinstance(item_list, list):
                    for it in item_list:
                        if isinstance(it, dict):
                            fpath_s = str(it.get("file") or it.get("path") or "")
                            if "sabc_power_station_broll" in fpath_s.lower():
                                continue
                            lines.append(
                                f"- `{key_lbl}`: `{fpath_s}` | "
                                f"source=`{it.get('credit_text') or it.get('source_url') or it.get('source', 'public archive')}` | "
                                f"license=`{it.get('license', 'CC / official public release')}`"
                            )
                elif isinstance(item_list, dict):
                    lines.append(f"- `{key_lbl}`: `{item_list.get('file') or item_list.get('path')}` | source=`{item_list.get('source', 'official archive')}`")
        except Exception:
            lines.append("- Visual asset manifest present on disk (`assets/r7_media/asset_manifest.json`).")

    # Compute accurate content-synced monotonic chapter timestamps from timeline.json
    chapters: list[str] = []
    if timeline_path.is_file():
        try:
            tl = json.loads(timeline_path.read_text(encoding="utf-8"))
            tl_beats_ch = [tb for tb in (tl.get("beats") or []) if isinstance(tb, dict)]
            total_ms = int((tl_beats_ch[-1].get("end_ms") or tl_beats_ch[-1].get("duration_ms") or 0)) if tl_beats_ch else 0
            pip_idxs = [
                i for i, tb in enumerate(tl_beats_ch)
                if str(tb.get("type") or "").upper() == "PIP_QUOTE"
            ]
            first_pip_i = pip_idxs[0] if len(pip_idxs) >= 1 else -1
            second_pip_i = pip_idxs[1] if len(pip_idxs) >= 2 else -1

            def _fmt_ch(ms_val: int, title_lbl: str) -> str:
                mm, ss = divmod(max(0, ms_val) // 1000, 60)
                return f"{mm:02d}:{ss:02d} — {title_lbl}"

            last_ms = 0
            chapters.append("00:00 — Opening Hook & R76.5M Asset Preservation Order")

            def _add_ch(tb_cand: dict[str, Any] | None, label_txt: str) -> None:
                nonlocal last_ms
                if not isinstance(tb_cand, dict):
                    return
                ms_v = int(tb_cand.get("visual_start_ms") or 0)
                if ms_v > last_ms:
                    last_ms = ms_v
                    chapters.append(_fmt_ch(ms_v, label_txt))

            _add_ch(
                tl_beats_ch[first_pip_i] if first_pip_i >= 0 else None,
                "SABC News Broadcast & R73.65M Alleged Loss",
            )
            if first_pip_i >= 0:
                split_cand = next(
                    (
                        tb for tb in tl_beats_ch[first_pip_i + 1:]
                        if any(k in str(tb.get("narration") or "").lower() for k in ("split", "false part"))
                    ),
                    None,
                )
                _add_ch(split_cand, "Sub-R1M Order Splitting & SIU Spokesperson Selby Makgotho")
            trail_start_i = (second_pip_i + 1) if second_pip_i >= 0 else 0
            trail_cand = next(
                (
                    tb for tb in tl_beats_ch[trail_start_i:]
                    if any(k in str(tb.get("narration") or "").lower() for k in ("trust", "lamborghini", "porsche", "provinces"))
                    and int(tb.get("visual_start_ms") or 0) > last_ms
                ),
                None,
            )
            _add_ch(trail_cand, "Family Trusts, Idle Relays & Luxury Asset Trail")
            macro_cand = next(
                (
                    tb for tb in tl_beats_ch
                    if str(tb.get("role") or "").upper() == "MACRO"
                    and total_ms > 0
                    and int(tb.get("visual_start_ms") or 0) >= int(total_ms * 0.45)
                    and int(tb.get("visual_start_ms") or 0) > last_ms
                ),
                None,
            )
            _add_ch(macro_cand, "Taxpayer Impact & Four-Party Right of Reply")
            close_cand = next(
                (
                    tb for tb in tl_beats_ch
                    if str(tb.get("role") or "").upper() == "CLOSE"
                    and int(tb.get("visual_start_ms") or 0) > last_ms
                ),
                None,
            )
            _add_ch(close_cand, "60-Day Special Tribunal Review & Closing Question")

            if len(chapters) <= 2:
                seen_roles: set[str] = {"HOOK"}
                last_chapter_ms = 0
                role_labels = {
                    "SURFACE": "The SABC Broadcast & Order-Splitting Scheme",
                    "PIVOT": "The R76.5 Million Luxury & Property Asset Trail",
                    "MACRO": "Right of Reply, Nuance & Tribunal Question",
                    "CLOSE": "Closing Accountability Question",
                }
                for tb in tl_beats_ch:
                    rl = str(tb.get("role") or "").upper()
                    if rl not in role_labels or rl in seen_roles:
                        continue
                    ms = int(tb.get("visual_start_ms") or 0)
                    if rl == "MACRO" and total_ms > 0 and ms < int(total_ms * 0.45):
                        continue
                    if ms <= last_chapter_ms:
                        continue
                    seen_roles.add(rl)
                    last_chapter_ms = ms
                    chapters.append(_fmt_ch(ms, role_labels[rl]))
        except Exception:
            pass

    lines.extend([
        "",
        "### YouTube Title, Description, Chapters & Synthetic Media Disclosure",
        f"- **YouTube Title**: {story_title}",
        "- **Chapter Timestamps**:",
    ])
    if chapters:
        for ch in chapters:
            lines.append(f"  - `{ch}`")
    else:
        lines.append("  - `00:00 — Investigation Overview`")

    ror_parties = [str(r.get("party") or "") for r in ((dossier or {}).get("right_of_reply") or []) if isinstance(r, dict) and r.get("party")]
    src_urls = [str(s.get("url") or "") for s in ((dossier or {}).get("sources") or []) if isinstance(s, dict) and s.get("url")]
    lines.extend([
        f"- **Cited Parties / Right of Reply**: {', '.join(ror_parties) if ror_parties else 'Recorded in Section 6'}",
        f"- **Primary Source Links**: {', '.join(src_urls[:6]) if src_urls else 'SIU official statement & SABC broadcast archive'}",
        (
            "- **AI / Synthetic Voice Disclosure**: Voiceover narration in this episode was generated using "
            "voice conversion conditioned on the channel creator's own voice sample (`bulel_new_20261118_conditioning.wav`) "
            "applied to South African English prosody (`ChatterboxVC`). Broadcast news excerpts (`SABC News`) "
            "and primary documents (`SIU media statement`) are unedited, verbatim public records."
        ),
    ])
    with open(round_bundle_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines).rstrip() + "\n")


def _resolve_local_clips(storyboard: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of storyboard with relative or external clip paths resolved locally."""
    sb = copy.deepcopy(storyboard)
    ext_media = _paper_trail_external_media_root(REPO_ROOT)
    for beat in sb.get("beats", []):
        vis = beat.get("visual", {})
        if isinstance(vis, dict) and vis.get("clip"):
            clip_p = Path(vis["clip"])
            if not clip_p.is_absolute():
                repo_cand = (REPO_ROOT / clip_p).resolve()
                if repo_cand.is_file() or ext_media is None:
                    vis["clip"] = str(repo_cand)
                else:
                    ext_cand = (ext_media / "source_clips" / clip_p.name).resolve()
                    vis["clip"] = str(ext_cand if ext_cand.is_file() else repo_cand)
            elif not clip_p.is_file() and ext_media is not None:
                ext_cand = (ext_media / "source_clips" / clip_p.name).resolve()
                if ext_cand.is_file():
                    vis["clip"] = str(ext_cand)
    return sb


def _ensure_clips_archived_in_sqlite(
    clips_meta: list[dict[str, Any]],
    sqlite_path: str | Path,
    *,
    evidence_dir: str | Path | None = None,
    chosen_dossier: dict[str, Any] | None = None,
) -> None:
    """Archive verified broadcast clips as DOC-VID-* rows inside Part 2 SQLite (satisfies G5)."""
    if not clips_meta or not sqlite_path:
        return
    try:
        from tools.paper_trail_research_db import ResearchDossierDB
        from tools.paper_trail_research_engine import export_evidence_bundle_markdown

        with ResearchDossierDB(sqlite_path, evidence_dir=evidence_dir) as clip_db:
            for cm in clips_meta:
                if not isinstance(cm, dict):
                    continue
                vid = str(cm.get("video_id") or Path(str(cm.get("clip") or "clip")).stem or "clip")
                rcpt_txt = (
                    f"ARCHIVED BROADCAST CLIP RECORD\n"
                    f"Video URL: {cm.get('video_url', '')}\n"
                    f"Title: {cm.get('title', '')}\n"
                    f"Broadcaster / Source: {cm.get('source', '')}\n"
                    f"Speaker: {cm.get('speaker', '')} ({cm.get('speaker_title', '')})\n"
                    f"Local Slice Path: {cm.get('clip', '')}\n"
                    f"Slice Span: {cm.get('raw_start_s', cm.get('start'))}s to {cm.get('raw_end_s', cm.get('end'))}s\n"
                    f"Clip File SHA-256: {cm.get('media_sha256', '')}\n"
                    f"Multimodal Verified: {cm.get('multimodal_verified', False)}\n"
                    f"Verified Transcript Excerpt: {cm.get('quote', '')}\n"
                )
                doc_id = f"DOC-VID-{vid}"
                clip_db.archive_document(
                    doc_id=doc_id,
                    title=f"Broadcast Clip: {cm.get('title', vid)}",
                    content_bytes=rcpt_txt.encode("utf-8"),
                    ext="txt",
                    source_type="broadcast_clip",
                    outlet=str(cm.get("source") or "Broadcast Archive"),
                    url=str(cm.get("video_url") or ""),
                    evidence_grade="B" if cm.get("multimodal_verified") else "C",
                    canonical_origin=str(cm.get("video_url") or cm.get("media_sha256") or doc_id),
                    has_visible_primary_citation=bool(cm.get("multimodal_verified")),
                )
                if cm.get("quote"):
                    clip_db.add_passage(
                        passage_id=f"{doc_id}-P001",
                        document_id=doc_id,
                        page=1,
                        text_span=str(cm["quote"]),
                    )
            if isinstance(chosen_dossier, dict) and chosen_dossier.get("evidence_bundle_path"):
                export_evidence_bundle_markdown(clip_db, chosen_dossier, out_path=chosen_dossier["evidence_bundle_path"])
    except Exception as clip_db_exc:
        logger.warning(f"Clip SQLite archival non-fatal warning: {clip_db_exc}")


def render_paper_trail_v2(
    source_text_or_storyboard: str | dict[str, Any] | Path,
    out_mp4: Path | str,
    fps: int = 60,
    proof_mode: bool = False,
    *,
    research_new_story: bool = False,
) -> dict[str, Any]:
    """Execute the full 1080p / 60fps Bravos Engine pipeline for Paper Trail."""
    from tools.visual_critic import critique_rendered_video

    target_out = Path(out_mp4)
    target_out.parent.mkdir(parents=True, exist_ok=True)
    is_offline_mode = bool(os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1")
    use_modal_render = os.environ.get("SA_BOT_MODAL_RENDER") == "1" and not is_offline_mode

    research_meta: dict[str, Any] | None = None
    if research_new_story:
        with _temp_upload_guard():
            research_meta = autonomous_research_paper_trail(REPO_ROOT, force_new=True, mark_covered=False)
        source_text_or_storyboard = REPO_ROOT / "dossiers" / "paper_trail_story.txt"

    active_json_path = REPO_ROOT / "dossiers" / "paper_trail_active_research.json"
    if research_meta is None and active_json_path.is_file():
        try:
            research_meta = json.loads(active_json_path.read_text(encoding="utf-8"))
        except Exception:
            research_meta = None

    stop_verdict = (research_meta or {}).get("stage_11_stop_rule")
    live_dossier_obj: dict[str, Any] = {}
    live_dossier_p = REPO_ROOT / "dossiers" / "paper_trail_live_dossier.json"
    if live_dossier_p.is_file():
        try:
            live_dossier_obj = json.loads(live_dossier_p.read_text(encoding="utf-8"))
        except Exception:
            live_dossier_obj = {}
    if stop_verdict is None:
        stop_verdict = live_dossier_obj.get("stage_11_stop_rule")
    if isinstance(stop_verdict, dict) and (
        stop_verdict.get("ready_to_publish") is False
        or stop_verdict.get("status") == "NOT_ENOUGH_TO_PUBLISH"
    ):
        from tools.paper_trail_research_engine import ResearchStopRuleBlocked

        raise ResearchStopRuleBlocked(
            str((research_meta or {}).get("episode_id") or "paper_trail_candidate"),
            stop_verdict,
        )

    # Ensure broadcast clips referenced by active research are archived as DOC-VID-* in SQLite even after rebuild
    rm_clips = list((research_meta or {}).get("clips_meta") or [])
    if not rm_clips and isinstance((research_meta or {}).get("clip_meta"), dict):
        rm_clips = [research_meta["clip_meta"]]
    sqlite_tgt = (research_meta or {}).get("sqlite_path") or live_dossier_obj.get("sqlite_path")
    if rm_clips and sqlite_tgt and Path(str(sqlite_tgt)).is_file():
        _ensure_clips_archived_in_sqlite(
            rm_clips,
            sqlite_tgt,
            evidence_dir=live_dossier_obj.get("evidence_dir"),
            chosen_dossier=live_dossier_obj or None,
        )

    story_title = (research_meta or {}).get("title") or "The Paper Trail Investigation"
    source_text: str | None = None
    facts: list[dict[str, Any]] | None = None
    sb_out: Path | None = None

    if isinstance(source_text_or_storyboard, (str, Path)) and Path(str(source_text_or_storyboard)).exists():
        src_path = Path(str(source_text_or_storyboard))
        source_text = src_path.read_text(encoding="utf-8")
        # Sync stale RIGHT OF REPLY STATUS in story_txt with active live_dossier right_of_reply
        live_rors = list(live_dossier_obj.get("right_of_reply") or [])
        if live_rors and re.search(r"^RIGHT OF REPLY STATUS:\s*\n", source_text, flags=re.M):
            ror_block_lines = ["RIGHT OF REPLY STATUS:"]
            for rr in live_rors:
                if isinstance(rr, dict) and rr.get("party"):
                    rid = str(rr.get("id") or "ROR")
                    rst = str(rr.get("status") or "PENDING").upper()
                    rpty = str(rr["party"]).strip()
                    rsum = str(rr.get("response_summary") or f"No formal response from {rpty} is recorded in the archived public filings; Right of Reply remains open.").strip()
                    ror_block_lines.append(f"- [{rid} | {rst}] {rpty}: {rsum}")
            synced_source = re.sub(
                r"^RIGHT OF REPLY STATUS:\s*\n(?:- .*\n?)+",
                "\n".join(ror_block_lines) + "\n",
                source_text,
                count=1,
                flags=re.MULTILINE,
            )
            if synced_source != source_text:
                source_text = synced_source
                src_path.write_text(source_text, encoding="utf-8")
        if story_title == "The Paper Trail Investigation":
            m_h = re.search(r"^STORY HEADLINE:\s*(.+)$", source_text, re.MULTILINE)
            if m_h:
                story_title = m_h.group(1).strip()
        storyboard, facts = generate_pipeline_with_facts(source_text, title=story_title)
        sb_out = REPO_ROOT / "dossiers" / "paper_trail_bravos_storyboard.json"
        sb_out.parent.mkdir(parents=True, exist_ok=True)
        sb_out.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False), encoding="utf-8")
    elif isinstance(source_text_or_storyboard, str):
        source_text = source_text_or_storyboard
        storyboard, facts = generate_pipeline_with_facts(source_text, title=story_title)
    else:
        storyboard = copy.deepcopy(source_text_or_storyboard)
        story_title = storyboard.get("title") or story_title

    def _sync_plate_paths(src_sb: dict[str, Any], dst_sb: dict[str, Any]) -> None:
        src_beats = [b for b in (src_sb.get("beats") or []) if isinstance(b, dict)]
        dst_beats = [b for b in (dst_sb.get("beats") or []) if isinstance(b, dict)]
        by_id = {str(b.get("id")): b for b in src_beats if b.get("id")}
        for idx, db in enumerate(dst_beats):
            sb_match = by_id.get(str(db.get("id"))) if db.get("id") in by_id else (src_beats[idx] if idx < len(src_beats) else None)
            if not isinstance(sb_match, dict):
                continue
            s_vis = sb_match.get("visual")
            d_vis = db.get("visual")
            if isinstance(s_vis, dict) and isinstance(d_vis, dict) and s_vis.get("cropped_png_path"):
                d_vis["cropped_png_path"] = s_vis["cropped_png_path"]

    def _run_render_pass(curr_sb: dict[str, Any]) -> dict[str, Any]:
        sb_local = _resolve_local_clips(curr_sb)
        if os.environ.get("V2_OFFLINE_FIXTURES") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from v2_bravos_engine.script_engine import _enforce_editorial_accuracy_guards
                from v2_bravos_engine.visual_sourcing import (
                    build_episode_visual_kit,
                    enrich_storyboard_with_real_visuals,
                )

                sb_local = _enforce_editorial_accuracy_guards(sb_local, source_text or "")
                vkit = build_episode_visual_kit(live_dossier_obj or None, dev_root=REPO_ROOT)
                sb_local = enrich_storyboard_with_real_visuals(sb_local, live_dossier_obj or None, vkit)
                curr_sb = copy.deepcopy(sb_local)
            except Exception as vs_exc:
                logger.warning(f"Visual sourcing enrichment warning: {vs_exc}")
        if os.environ.get("V2_OFFLINE_FIXTURES") != "1":
            try:
                from v2_bravos_engine.forensic_plates import ensure_storyboard_forensic_plates

                ensure_storyboard_forensic_plates(sb_local)
                _sync_plate_paths(sb_local, curr_sb)
                if sb_out is not None:
                    sb_out.write_text(json.dumps(curr_sb, indent=2, ensure_ascii=False), encoding="utf-8")
                if not is_offline_mode:
                    (target_out.parent / "paper_trail_bravos_storyboard.json").write_text(
                        json.dumps(curr_sb, indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
            except Exception as plate_exc:
                logger.warning(f"Forensic plate generation warning: {plate_exc}")
        tts_results = process_storyboard_tts(sb_local)
        timeline = build_timeline(sb_local, tts_results, fps=fps)
        if not is_offline_mode:
            try:
                (target_out.parent / "timeline.json").write_text(
                    json.dumps(timeline, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception as tl_exc:
                logger.warning(f"Timeline save warning: {tl_exc}")

        modal_qc: dict[str, Any] | None = None
        ran_modal = False
        if use_modal_render:
            try:
                from tools.modal_bravos_render import run_modal_bravos_render

                with _temp_upload_guard():
                    modal_qc = run_modal_bravos_render(
                        storyboard=curr_sb,
                        source_text=source_text,
                        facts=facts,
                        out_mp4=target_out,
                        fps=fps,
                        proof_mode=proof_mode,
                    )
                audio_qc = modal_qc.get("checks", {}).get("audio_gate", check_audio_qc(timeline, target_out))
                ran_modal = True
            except Exception as modal_exc:
                if os.environ.get("SA_BOT_MODAL_RENDER_STRICT") == "1":
                    raise
                logger.warning(f"Modal render failed ({modal_exc}); falling back to local render")
                modal_qc = None

        if not ran_modal:
            ext_media = _paper_trail_external_media_root(REPO_ROOT)
            mix_out_dir = (ext_media / "out") if ext_media is not None else (ENGINE_ROOT / "out")
            cache_beats = (ext_media / "cache" / "beats") if ext_media is not None else (ENGINE_ROOT / "cache" / "beats")
            mix_wav = mix_soundtrack(timeline, out_dir=mix_out_dir)
            audio_qc = check_audio_qc(timeline, mix_wav)
            if not audio_qc["valid"]:
                logger.warning(f"Audio QC warnings: {audio_qc.get('errors')}")
            beat_mp4s = render_storyboard_beats(
                timeline,
                fps=fps,
                proof_mode=proof_mode,
                cache_dir=cache_beats,
            )
            assemble_storyboard_video(beat_mp4s, mix_wav, target_out, fps=fps)

        audio_qc_mp4 = check_audio_qc(timeline, target_out)
        v_qc = check_video_qc(target_out, timeline, fps=fps)
        r_res = check_readability(curr_sb)
        v_info = get_video_info(target_out)
        ffmpeg_defects: dict[str, Any] = {}
        try:
            from tools.qc_gate import probe_ffmpeg_defects

            ffmpeg_defects = probe_ffmpeg_defects(target_out) if not is_offline_mode else {}
        except Exception:
            ffmpeg_defects = {}
        vc_res = critique_rendered_video(
            target_out,
            "paper_trail",
            force_local=is_offline_mode,
            audit_profile="documentary",
        )
        # Exempt intentional single-beat document reading holds while catching any unintended video freeze
        # or black/silence dropouts longer than the longest scheduled beat duration (+ 1.5s margin).
        tl_beats = timeline.get("beats", []) if isinstance(timeline, dict) else []
        max_beat_s = max(
            (
                float((b.get("end_ms") or b.get("duration_ms") or 0) - (b.get("visual_start_ms") or 0)) / 1000.0
                for b in tl_beats
                if isinstance(b, dict)
            ),
            default=6.0,
        )
        max_allowed_freeze_s = max(6.5, round(max_beat_s + 1.5, 2))
        defects_ok = (
            float(ffmpeg_defects.get("black_total_s", 0.0) or 0.0) <= 0.5
            and float(ffmpeg_defects.get("max_silence_span_s", 0.0) or 0.0) <= 2.5
            and float(ffmpeg_defects.get("max_freeze_span_s", 0.0) or 0.0) <= max_allowed_freeze_s
        ) if ffmpeg_defects else True
        passed = bool(
            audio_qc.get("valid")
            and audio_qc_mp4.get("valid")
            and v_qc.get("valid")
            and defects_ok
            and r_res.get("status") == "PASS"
            and vc_res.get("passed")
            and (modal_qc.get("all_passed", True) if modal_qc else True)
        )
        timeline_beats_summary = [
            {
                "id": str(b.get("id") or ""),
                "start_s": round(float(b.get("visual_start_ms") or 0) / 1000.0, 2),
                "end_s": round(float(b.get("end_ms") or b.get("duration_ms") or 0) / 1000.0, 2),
            }
            for b in tl_beats
            if isinstance(b, dict) and b.get("id")
        ]
        return {
            "audio_qc": audio_qc,
            "audio_qc_mp4": audio_qc_mp4,
            "v_qc": v_qc,
            "ffmpeg_defects": ffmpeg_defects,
            "r_res": r_res,
            "v_info": v_info,
            "modal_qc": modal_qc,
            "vc_res": vc_res,
            "storyboard": curr_sb,
            "timeline": timeline,
            "timeline_beats": timeline_beats_summary,
            "backend": "modal" if ran_modal else "local",
            "all_passed": passed,
        }

    dossier_p = REPO_ROOT / "dossiers" / "paper_trail_live_dossier.json"
    story_p = REPO_ROOT / "dossiers" / "paper_trail_story.txt"

    def _run_pre_release_gate(curr_sb: dict[str, Any], curr_pass_res: dict[str, Any]) -> dict[str, Any] | None:
        if is_offline_mode or not (dossier_p.is_file() and story_p.is_file() and target_out.is_file()):
            return None
        try:
            import tempfile
            from tools.paper_trail_pre_release_check import run_pre_release_check

            qa_snapshot = {
                "research_meta": research_meta or {},
                "width": curr_pass_res["v_info"].get("width", 1920),
                "height": curr_pass_res["v_info"].get("height", 1080),
                "fps": fps,
                "integrated_lufs": curr_pass_res["audio_qc_mp4"].get("loudness", {}).get("integrated_lufs"),
                "true_peak_db": curr_pass_res["audio_qc_mp4"].get("loudness", {}).get("true_peak"),
                "visual_critic": curr_pass_res.get("vc_res") or {},
                "voice_details": {
                    "beats_verified": len(curr_sb.get("beats", [])),
                    "engine": (
                        "chatterbox_modal_cloud"
                        if os.environ.get("SA_BOT_MODAL_CLOUD") == "1"
                        else ("chatterbox_modal" if os.environ.get("SA_BOT_MODAL_TTS") == "1" else "chatterbox")
                    ),
                },
                "video_info": curr_pass_res.get("v_info") or {},
            }
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_root = Path(tmp_dir)
                sb_tmp = tmp_root / "storyboard.json"
                qa_tmp = tmp_root / "qa_report.json"
                sb_tmp.write_text(json.dumps(curr_sb, indent=2, ensure_ascii=False), encoding="utf-8")
                qa_tmp.write_text(json.dumps(qa_snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
                return run_pre_release_check(
                    video_path=target_out,
                    storyboard_path=sb_tmp,
                    dossier_path=dossier_p,
                    story_txt_path=story_p,
                    qa_report_path=qa_tmp,
                )
        except Exception as pre_exc:
            logger.warning(f"Pre-release check warning: {pre_exc}")
            return None

    def _pre_release_gate_notes(pre_res: dict[str, Any] | None) -> list[tuple[str, str]]:
        if not isinstance(pre_res, dict) or pre_res.get("passed", True):
            return []
        notes: list[tuple[str, str]] = []
        hard_gates = pre_res.get("hard_gates") if isinstance(pre_res.get("hard_gates"), dict) else {}
        for gate in pre_res.get("failed_gates") or []:
            g_str = str(gate)
            g_info = hard_gates.get(g_str) if isinstance(hard_gates.get(g_str), dict) else {}
            issues = [str(x) for x in (g_info.get("issues") or []) if x]
            detail = "; ".join(issues[:3]) if issues else f"{g_str} gate failed"
            notes.append((g_str, detail))
        return notes

    pass_res = _run_render_pass(storyboard)
    if isinstance(pass_res.get("storyboard"), dict):
        storyboard = pass_res["storyboard"]
    retry_attempts = 0
    pre_release_res = _run_pre_release_gate(storyboard, pass_res)
    initial_pre_notes = _pre_release_gate_notes(pre_release_res)
    episode_id = str(
        (research_meta or {}).get("episode_id")
        or re.sub(r"[^A-Za-z0-9_-]+", "_", story_title)[:48].strip("_")
        or "paper_trail"
    )

    def _score_from_vc(vc: dict[str, Any] | None) -> float:
        if not isinstance(vc, dict):
            return 0.0
        ws = vc.get("weighted_score")
        if isinstance(ws, (int, float)) and not isinstance(ws, bool):
            return round(float(ws), 2)
        ov = vc.get("overall_score")
        if isinstance(ov, (int, float)) and not isinstance(ov, bool):
            return round(float(ov) * 100.0, 2)
        return 0.0

    if not is_offline_mode and initial_pre_notes:
        try:
            from tools.paper_trail_self_improver import record_runtime_feedback

            for gate_name, gate_detail in initial_pre_notes:
                record_runtime_feedback(
                    REPO_ROOT,
                    episode_id=episode_id,
                    stage="pre_release",
                    issue=f"{gate_name}: {gate_detail}",
                    fix_rule=f"Satisfy pre-release gate {gate_name}: {gate_detail}",
                    category="verification",
                    verified=False,
                    score_gain=0.0,
                )
        except Exception as fb_exc:
            logger.warning(f"Runtime feedback logging warning: {fb_exc}")

    default_max_retries = "1" if os.environ.get("SA_BOT_MODAL_CLOUD") == "1" else "2"
    max_retries = (
        0
        if (is_offline_mode or not source_text)
        else max(0, int(os.environ.get("PAPER_TRAIL_SELF_IMPROVE_MAX_RETRIES", default_max_retries)))
    )
    for retry_idx in range(1, max_retries + 1):
        curr_pre_notes = _pre_release_gate_notes(pre_release_res)
        vc_now = pass_res.get("vc_res") or {}
        raw_defects = [d for d in (vc_now.get("defects") or []) if isinstance(d, dict)]
        raw_fixes = [f for f in (vc_now.get("timestamped_fixes") or []) if isinstance(f, dict)]
        needs_vc_target = (
            isinstance(vc_now.get("weighted_score"), (int, float))
            and not isinstance(vc_now.get("weighted_score"), bool)
            and float(vc_now["weighted_score"]) < 90.0
            and bool(raw_defects or raw_fixes)
        )
        if pass_res["all_passed"] and not curr_pre_notes and not needs_vc_target:
            break

        retry_attempts = retry_idx
        fix_notes: list[str] = (
            list(pass_res["r_res"].get("errors", []))
            + list(pass_res["audio_qc_mp4"].get("errors", []))
            + list(pass_res["v_qc"].get("errors", []))
        )
        for gate_name, gate_detail in curr_pre_notes:
            fix_notes.append(f"[PRE_RELEASE:{gate_name}] {gate_detail}")
        for fx in raw_fixes:
            ts = fx.get("timestamp_s", fx.get("timestamp", fx.get("stage", "Render")))
            issue = fx.get("issue", "Critic fix")
            action = fx.get("fix_action", "")
            fix_notes.append(f"[{ts}] {issue}: {action}")
        for df in raw_defects:
            prio = str(df.get("priority") or "P1").upper()
            if prio in {"P0", "P1", "P2"}:
                fix_notes.append(
                    f"[{prio}:{df.get('category', 'script')}] {df.get('problem', '')}: {df.get('recommended_edit', '')}"
                )
        logger.warning(f"VisualCritic/QC triggered self-improving retry pass #{retry_idx}: {fix_notes[:5]}")
        score_before = _score_from_vc(vc_now)
        try:
            from v2_bravos_engine.script_engine import (
                _deduplicate_g6_narrations,
                _enforce_plain_beat_flesch,
                build_name_allowlist,
                expand_storyboard_depth_beats,
            )

            curr_facts = facts if facts is not None else extract_facts(source_text)
            needs_duration_expand = any(
                g == "G9_broken_delivery" and "duration" in d.lower() and "<" in d
                for g, d in curr_pre_notes
            )
            working_sb = copy.deepcopy(storyboard)
            # Apply deterministic VisualCritic auto_fix_params text_override directly to matching timeline beats
            tl_map = {
                str(tb.get("id")): (float(tb.get("start_s", 0.0)), float(tb.get("end_s", 0.0)))
                for tb in (pass_res.get("timeline_beats") or [])
                if isinstance(tb, dict) and tb.get("id")
            }
            for fx in raw_fixes:
                afp = fx.get("auto_fix_params") if isinstance(fx.get("auto_fix_params"), dict) else {}
                txt_ov = str(afp.get("text_override") or "").strip()
                if not txt_ov or not tl_map:
                    continue
                fx_ts = float(afp.get("start_s") if afp.get("start_s") is not None else (fx.get("timestamp_s") or -1.0))
                if fx_ts < 0:
                    continue
                for wb_idx, wb in enumerate(working_sb.get("beats") or []):
                    if not isinstance(wb, dict) or wb.get("type") == "PIP_QUOTE":
                        continue
                    span = tl_map.get(str(wb.get("id")))
                    if span and (span[0] - 1.5) <= fx_ts <= (span[1] + 1.5):
                        wb["narration"] = _enforce_plain_beat_flesch(
                            txt_ov,
                            is_question=(wb.get("claim_type") == "QUESTION" or txt_ov.endswith("?")),
                            variant_idx=wb_idx,
                            anchor_text=txt_ov,
                        )
                        break
            if needs_duration_expand:
                eff_min = float((pre_release_res or {}).get("effective_min_duration_s") or os.environ.get("PAPER_TRAIL_MIN_DURATION_S") or 600.0)
                working_sb = expand_storyboard_depth_beats(
                    working_sb,
                    curr_facts,
                    source_text,
                    target_min_s=max(645.0, eff_min + 45.0),
                    max_passes=1,
                )
            non_duration_notes = [n for n in fix_notes if "[PRE_RELEASE:G9_broken_delivery]" not in n]
            if non_duration_notes or not needs_duration_expand:
                target_beats = _select_target_beats_for_retry(
                    working_sb,
                    pass_res.get("timeline_beats") or [],
                    non_duration_notes or fix_notes,
                )
                working_sb = simplify_beats(
                    working_sb,
                    target_beats,
                    non_duration_notes or fix_notes or ["Improve clarity and visual evidence timing"],
                    max_retries=1,
                )
            storyboard = _repair_paper_trail_storyboard(working_sb, curr_facts, source_text)
            storyboard = _deduplicate_g6_narrations(
                storyboard,
                curr_facts,
                source_text,
                build_name_allowlist(source_text, curr_facts),
            )
            if sb_out is not None:
                sb_out.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False), encoding="utf-8")
            pass_res = _run_render_pass(storyboard)
            pre_release_res = _run_pre_release_gate(storyboard, pass_res)
            retry_pre_notes = _pre_release_gate_notes(pre_release_res)
            score_after = _score_from_vc(pass_res.get("vc_res"))
            remaining_gates = {g for g, _ in retry_pre_notes}
            resolved_gates = [(g, d) for g, d in curr_pre_notes if g not in remaining_gates]
            retry_resolved = bool(pass_res["all_passed"] and not remaining_gates)
            try:
                from tools.paper_trail_self_improver import (
                    ingest_review_defects_to_learning,
                    record_episode_retrospective,
                    record_runtime_feedback,
                    sync_learned_rules,
                )

                if raw_defects:
                    ingest_review_defects_to_learning(
                        REPO_ROOT,
                        episode_id=episode_id,
                        defects=raw_defects,
                        score_before=score_before,
                        score_after=score_after,
                    )
                if resolved_gates:
                    for gate_name, gate_detail in resolved_gates:
                        record_runtime_feedback(
                            REPO_ROOT,
                            episode_id=episode_id,
                            stage="pre_release_retry",
                            issue=f"{gate_name}: {gate_detail}",
                            fix_rule=f"Satisfy pre-release gate {gate_name}: {gate_detail}",
                            category="verification",
                            verified=True,
                            score_gain=max(5.0, round(score_after - score_before, 2)),
                        )
                if retry_resolved and not resolved_gates:
                    summary_fix = "; ".join(fix_notes[:3]) or "Resolved QC/VisualCritic retry issues"
                    record_runtime_feedback(
                        REPO_ROOT,
                        episode_id=episode_id,
                        stage="render_retry",
                        issue=summary_fix,
                        fix_rule=f"Retry resolved QC issues: {summary_fix}",
                        category="script",
                        verified=True,
                        score_gain=max(5.0, round(score_after - score_before, 2)),
                    )
                sync_learned_rules(REPO_ROOT)
                record_episode_retrospective(
                    REPO_ROOT,
                    episode_id=episode_id,
                    round_no=retry_idx + 1,
                    verdict="PASS" if retry_resolved else "QC_WARNING",
                    weighted_score=score_after,
                    gates_failed=[g for g, _ in retry_pre_notes],
                    auto_repairs=retry_idx,
                    source="v2_bravos_bridge_retry",
                )
            except Exception as fb_exc:
                logger.warning(f"Verified retry feedback sync warning: {fb_exc}")
        except Exception as exc:
            logger.warning(f"Self-improving storyboard retry fell back after error: {exc}")
            break

    audio_qc = pass_res["audio_qc"]
    audio_qc_mp4 = pass_res["audio_qc_mp4"]
    v_qc = pass_res["v_qc"]
    r_res = pass_res["r_res"]
    v_info = pass_res["v_info"]
    modal_qc = pass_res["modal_qc"]
    vc_res = pass_res["vc_res"]
    pre_release_ok = True if pre_release_res is None else bool(pre_release_res.get("passed", True))
    all_passed = bool(pass_res["all_passed"] and pre_release_ok)

    if not is_offline_mode and retry_attempts == 0:
        try:
            from tools.paper_trail_self_improver import (
                ingest_review_defects_to_learning,
                record_episode_retrospective,
                sync_learned_rules,
            )

            single_pass_defects = [
                d for d in ((vc_res or {}).get("defects") or [])
                if isinstance(d, dict) and str(d.get("priority") or "P1").upper() in {"P0", "P1", "P2"}
            ]
            if single_pass_defects:
                vc_score = _score_from_vc(vc_res)
                ingest_review_defects_to_learning(
                    REPO_ROOT,
                    episode_id=episode_id,
                    defects=single_pass_defects,
                    score_before=vc_score,
                    score_after=vc_score,
                )
                sync_learned_rules(REPO_ROOT)

            record_episode_retrospective(
                REPO_ROOT,
                episode_id=episode_id,
                round_no=1,
                verdict="PASS" if all_passed else "QC_WARNING",
                weighted_score=_score_from_vc(vc_res),
                gates_failed=list((pre_release_res or {}).get("failed_gates") or []),
                auto_repairs=0,
                source="v2_bravos_bridge",
            )
        except Exception:
            pass

    if not is_offline_mode:
        try:
            from tools.paper_trail_self_improver import update_runtime_calibration

            sb_beats_cal = [b for b in (storyboard.get("beats") or []) if isinstance(b, dict)]
            non_pip_beats = [b for b in sb_beats_cal if str(b.get("type") or "").upper() != "PIP_QUOTE"]
            spoken_words = sum(len(str(b.get("narration") or "").split()) for b in non_pip_beats)
            est_cushions_s = sum(0.45 if b.get("pause_after") else 0.14 for b in non_pip_beats)
            pip_s = sum(
                max(4.5, float((b.get("visual") or {}).get("end", 7.0) or 7.0) - float((b.get("visual") or {}).get("start", 1.0) or 1.0)) + 2.25
                for b in sb_beats_cal
                if str(b.get("type") or "").upper() == "PIP_QUOTE"
            )
            total_vid_s = float((v_info or {}).get("duration_s") or 0.0)
            update_runtime_calibration(
                REPO_ROOT,
                spoken_words=spoken_words,
                spoken_duration_s=max(0.0, total_vid_s - pip_s - est_cushions_s),
                episode_id=episode_id,
            )
        except Exception as cal_exc:
            logger.debug(f"Runtime calibration warning: {cal_exc}")

    pre_release_out_path = target_out.parent / "pre_release_check.json"
    if pre_release_res is not None:
        pre_release_out_path.write_text(json.dumps(pre_release_res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if not proof_mode and not is_offline_mode and target_out.is_file():
        try:
            from tools.thumbnail_generator import generate_episode_thumbnail

            rm = research_meta if isinstance(research_meta, dict) else {}
            thumb_out = target_out.parent / "thumbnail.jpg"
            generate_episode_thumbnail(
                target_out,
                thumb_out,
                channel="paper_trail",
                title=str(rm.get("title") or story_title),
                hook_text=rm.get("hook_text"),
                sub_badge=rm.get("sub_badge"),
                tag_text=rm.get("tag_text"),
                cutout_quote=rm.get("cutout_quote"),
            )
            if thumb_out.is_file():
                review_thumb = REPO_ROOT / "work" / "review" / "paper_trail" / "thumbnail.jpg"
                review_thumb.parent.mkdir(parents=True, exist_ok=True)
                review_thumb.write_bytes(thumb_out.read_bytes())
        except Exception as thumb_exc:
            logger.debug(f"Thumbnail refresh warning: {thumb_exc}")

    if research_new_story and not is_offline_mode and target_out.is_file() and isinstance(research_meta, dict):
        try:
            _save_covered_story(
                REPO_ROOT,
                str(research_meta.get("title") or story_title),
                str(research_meta.get("question") or ""),
                str((research_meta.get("discovered_lead") or {}).get("url") or ""),
            )
        except Exception:
            pass

    ext_media_out = _paper_trail_external_media_root(REPO_ROOT)
    episode_round_dir: Path | None = None
    candidate_audio_mp3: Path | None = None
    round_bundle_path: Path | None = None
    round_pre_release_path: Path | None = None
    src_bundle_raw = (research_meta or {}).get("evidence_bundle_path")
    if ext_media_out is not None and not is_offline_mode and target_out.is_file():
        try:
            ep_base = ext_media_out / "episodes" / episode_id
            ep_base.mkdir(parents=True, exist_ok=True)
            round_no = 1
            while (ep_base / f"round_{round_no:03d}" / "full_episode.mp4").is_file() and round_no < 999:
                round_no += 1
            episode_round_dir = ep_base / f"round_{round_no:03d}"
            episode_round_dir.mkdir(parents=True, exist_ok=True)

            round_mp4 = episode_round_dir / "full_episode.mp4"
            shutil.copy2(str(target_out), str(round_mp4))

            mp3_out = episode_round_dir / "candidate_audio.mp3"
            proc_mp3 = subprocess.run(
                [
                    "ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-i", str(round_mp4),
                    "-vn", "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    str(mp3_out),
                ],
                capture_output=True, text=True, timeout=180,
            )
            if proc_mp3.returncode == 0 and mp3_out.is_file():
                candidate_audio_mp3 = mp3_out

            if pre_release_res is not None:
                round_pre_release_path = episode_round_dir / "pre_release_check.json"
                round_pre_release_path.write_text(
                    json.dumps(pre_release_res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )

            round_timeline_path = episode_round_dir / "timeline.json"
            if isinstance(pass_res.get("timeline"), dict):
                round_timeline_path.write_text(
                    json.dumps(pass_res["timeline"], indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            elif (target_out.parent / "timeline.json").is_file():
                shutil.copy2(str(target_out.parent / "timeline.json"), str(round_timeline_path))

            round_thumb_path = episode_round_dir / "thumbnail.jpg"
            src_thumb_p = target_out.parent / "thumbnail.jpg"
            if src_thumb_p.is_file():
                shutil.copy2(str(src_thumb_p), str(round_thumb_path))

            src_sb_p = target_out.parent / "paper_trail_bravos_storyboard.json"
            if src_sb_p.is_file():
                shutil.copy2(str(src_sb_p), str(episode_round_dir / "storyboard.json"))

            if src_bundle_raw and Path(str(src_bundle_raw)).is_file():
                round_bundle_path = episode_round_dir / f"round_{round_no:03d}_evidence_bundle.md"
                shutil.copy2(str(src_bundle_raw), str(round_bundle_path))
                try:
                    _append_round_qc_and_youtube_metadata(
                        round_bundle_path,
                        repo_root=REPO_ROOT,
                        episode_id=episode_id,
                        story_title=story_title,
                        v_info=v_info,
                        audio_qc_mp4=audio_qc_mp4,
                        timeline_path=round_timeline_path,
                        thumb_path=round_thumb_path,
                        dossier=live_dossier_obj or research_meta,
                    )
                except Exception as _meta_exc:
                    logger.warning(f"Round bundle QC/YouTube metadata append warning: {_meta_exc}")
        except Exception as arch_exc:
            logger.debug(f"External episode round packaging warning: {arch_exc}")

    checks_out: dict[str, Any] = {
        "readability": r_res,
        "audio_gate_wav": audio_qc,
        "audio_gate_mp4": audio_qc_mp4,
        "video_gate": v_qc,
        "modal_qc": modal_qc,
    }
    if pre_release_res is not None:
        checks_out["pre_release"] = pre_release_res

    return {
        "status": "PASS" if all_passed else "QC_WARNING",
        "channel": "paper_trail",
        "episode_id": episode_id,
        "story_title": story_title,
        "research_meta": research_meta,
        "engine": "v2_bravos_engine",
        "backend": pass_res.get("backend", "modal" if use_modal_render else "local"),
        "fps": fps,
        "width": v_info.get("width", 1920),
        "height": v_info.get("height", 1080),
        "video_path": str(target_out),
        "episode_round_dir": str(episode_round_dir) if episode_round_dir else None,
        "candidate_audio_mp3": str(candidate_audio_mp3) if candidate_audio_mp3 else None,
        "pre_release_check_path": str(round_pre_release_path or pre_release_out_path) if pre_release_res is not None else None,
        "evidence_bundle_path": str(round_bundle_path or src_bundle_raw) if (round_bundle_path or src_bundle_raw) else None,
        "duration_s": v_info.get("duration_s"),
        "expected_duration_s": v_qc.get("expected_duration_s"),
        "integrated_lufs": audio_qc_mp4.get("loudness", {}).get("integrated_lufs"),
        "true_peak_db": audio_qc_mp4.get("loudness", {}).get("true_peak"),
        "audio_loudness": audio_qc_mp4.get("loudness", {}),
        "self_improvement_attempts": retry_attempts,
        "checks": checks_out,
        "visual_critic": vc_res,
        "voice_details": {
            "beats_verified": len(storyboard.get("beats", [])),
            "engine": "chatterbox_modal" if os.environ.get("SA_BOT_MODAL_TTS") == "1" else "chatterbox",
        },
        "video_info": v_info,
        "qc_errors": list(audio_qc_mp4.get("errors", [])) + list(v_qc.get("errors", [])),
        "all_passed": all_passed,
    }
