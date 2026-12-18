"""Autonomous 16:9 Long-Form Cloud Runner for KlippingSA (GitHub Actions, zero card)."""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import klippingsa_external_watchdog  # noqa: E402
import klippingsa_gemini_pool  # noqa: E402
from tools import klippingsa_gha_runner as base  # noqa: E402

CHANNEL_ID = base.CHANNEL_ID
CONTROL_IDS = base.CONTROL_IDS
LONG_HOLD_TTL_SECONDS = 72 * 3600
LONG_FORM_EXCLUDED_PUBLISHERS = frozenset({
    "sip & relax",
    "eish trends tv",
    "daily scoop",
    "sa streams",
    "sa's top ghost",
    "sa’s top ghost",
})
_PUBLISHER_SHOW_ALIASES: dict[str, frozenset[str]] = {
    "macg": frozenset({
        "macg", "podcast and chill", "podcast and chill with macg", "podcast and chill network",
        "spreading humours", "chillers", "chillers punch", "music pulse",
        "read the room", "read the room with somizi",
    }),
    "podcast and chill network": frozenset({
        "podcast and chill network", "podcast and chill", "macg",
        "spreading humours", "chillers punch", "music pulse", "read the room",
    }),
    "l-tido": frozenset({"l-tido", "l-tido podcast", "l tido podcast", "ltido"}),
    "open chats podcast": frozenset({"open chats podcast", "open chats"}),
    "the penuel show": frozenset({"the penuel show", "konvo", "the konvo"}),
}


def _resolve_display_publisher(
    src_publisher: str,
    on_screen_show_name: str | None,
    *,
    context_text: str = "",
) -> str:
    """Lock display show name to the real source publisher or a verified sub-show alias."""
    pub = re.sub(r"\s+", " ", str(src_publisher or "")).strip() or "KlippingSA"
    pub_cf = pub.casefold()
    cand = re.sub(r"\s+", " ", str(on_screen_show_name or "")).strip()[:48]
    if cand:
        cand_cf = cand.casefold()
        if cand_cf in _PUBLISHER_SHOW_ALIASES.get(pub_cf, frozenset()):
            return cand
        if len(cand) <= 45 and pub_cf in cand_cf:
            return cand
    if pub_cf in _PUBLISHER_SHOW_ALIASES and context_text:
        ctx_cf = str(context_text or "").casefold()
        for sub_name, marker_re in (
            ("Spreading Humours", r"\b(?:spreading\s+humours|seemo|yanda|mohau|kelvin\s+shayi)\b"),
            ("Read The Room", r"\b(?:read\s+the\s+room|somizi)\b"),
            ("Music Pulse", r"\b(?:music\s+pulse|zaba)\b"),
            ("Chillers Punch", r"\b(?:chillers\s+punch)\b"),
        ):
            if re.search(marker_re, ctx_cf):
                return sub_name
    return pub

_NON_CONTENT_CHAP_RE = re.compile(
    r"\b(?:intro|opening|outro|credits|sponsor|promo|ad read|merch|subscribe|trailer|teaser)\b",
    re.IGNORECASE,
)
_LIVESTREAM_HUD_RE = re.compile(
    r"\b(?:24\s*h(?:ou)?rs?\b|24/7\b|live\s*stream\b|livestream\b)",
    re.IGNORECASE,
)
_CTA_RE = re.compile(
    r"\b(?:subscribe to the channel|hit the bell|like and subscribe|follow us on|sponsored by)\b",
    re.IGNORECASE,
)
_PROMO_OR_CHANNEL_INTRO_RE = re.compile(
    r"(?:\b(?:welcome\s+back\s+to\s+(?:my|our|the)\s+channel|hey\s+guys\s+welcome\s+back|"
    r"if\s+you(?:'re|\s+are)\s+new\s+to\s+(?:my|our|the)\s+channel|"
    r"don'?t\s+forget\s+to\s+like,?\s*(?:comment,?\s*)?(?:and\s+)?subscribe|"
    r"before\s+we\s+(?:get\s+into|start|jump\s+into)\s+(?:the|today'?s)\s+video|"
    r"(?:today'?s|this)\s+video\s+is\s+(?:sponsored|brought\s+to\s+you)\s+by|"
    r"thank\s+you\s+to\s+\w+\s+for\s+sponsoring|"
    r"use\s+my\s+(?:discount\s+|promo\s+)?code|(?:discount|promo)\s+code|"
    r"link\s+in\s+(?:my\s+)?(?:bio|description(?:\s+box)?)|"
    r"shop\s+my\s+(?:brand|products?|collection|website|store)|"
    r"place\s+your\s+order|whatsapp\s+(?:me|us|the\s+number)|"
    r"order\s+yours\s+(?:now|today)|"
    r"my\s+(?:skincare|haircare|hair\s+line|wig\s+line|lip\s+gloss|merch|product\s+line))\b)",
    re.IGNORECASE,
)


_SEGMENT_PIVOT_RE = re.compile(
    r"\b(?:two\s+truths\s+and\s+a\s+lie|truth\s+or\s+drink|truth\s+or\s+dare|two\s+lies|"
    r"let'?s\s+play(?:\s+(?:a\s+)?game)?|next\s+segment|next\s+topic|moving\s+on\s+to|"
    r"let'?s\s+move\s+on|take\s+a\s+shot|pour\s+(?:a\s+|your\s+)?shot|shot\s+glass|"
    r"drink(?:ing)?\s+game|rules\s+of\s+the\s+game|time\s+for\s+(?:a\s+)?game|"
    r"ok(?:ay)?,?\s+cool\.\s*(?:um|uh)\b|calling\s+your\s+close\s+friends|"
    r"let'?s\s+talk\s+about\b|next\s+question\b|another\s+question\b|let'?s\s+jump\s+into\b)\b",
    re.IGNORECASE,
)


def _trim_promo_and_intro_bounds(sents: list[dict[str, Any]], si: int, ei: int) -> tuple[int, int]:
    """Slice off opening channel greetings/product promos and closing promo/CTA/game-pivot reads."""
    if not sents or si < 0 or ei >= len(sents) or ei <= si + 1:
        return si, ei
    start_t0 = float(sents[si]["start"])
    scan_end = min(ei - 2, si + 24)
    new_si = si
    for k in range(si, scan_end + 1):
        if (float(sents[k]["start"]) - start_t0) > 105.0:
            break
        if _PROMO_OR_CHANNEL_INTRO_RE.search(str(sents[k].get("text") or "")):
            new_si = k + 1
    si = min(new_si, ei - 2)
    while si + 2 < ei:
        ft = re.sub(r"[\W_]+", "", (str(sents[si].get("text") or "").split() or [""])[0]).casefold()
        if ft not in {"anyway", "anyways", "so", "alright", "okay", "ok", "now", "um", "uh", "yeah"}:
            break
        si += 1
    end_t0 = float(sents[ei]["end"])
    scan_lo = max(si + 2, ei - 18)
    new_ei = ei
    for k in range(ei, scan_lo - 1, -1):
        if (end_t0 - float(sents[k]["end"])) > 80.0:
            break
        if _PROMO_OR_CHANNEL_INTRO_RE.search(str(sents[k].get("text") or "")):
            new_ei = min(new_ei, k - 1)
    start_ref = float(sents[si]["start"])
    for k in range(si + 2, new_ei + 1):
        if (float(sents[k]["start"]) - start_ref) >= 75.0 and _SEGMENT_PIVOT_RE.search(str(sents[k].get("text") or "")):
            new_ei = min(new_ei, k - 1)
            break
    return si, max(si + 2, new_ei)
_FIRE_CHAPTER_RE = re.compile(
    r"\b(?:beef|expose[sd]?|arrest(?:ed)?|scandal|break\s*up|scam(?:med)?|truth|fight|drama|money|"
    r"cheat(?:ing|ed)?|response|viral|feud|controversy|baby\s*mama|leaked?|court|jail|fired|"
    r"clap\s*back|diss(?:ed)?|broke|lied|caught|confront(?:ed|ation)?|allegations?|fall\s*out)\b",
    re.IGNORECASE,
)
_CLIP_HUB_SEARCH_RE = re.compile(
    r"\b(?:sip\s*&\s*relax|eish\s*trends|daily\s*scoop|sa\s*streams|sa'?s\s*top\s*ghost|tiktok\s*compilation|"
    r"moments\s*before\s*disaster|full\s*tiktok|clipped\s*sa|mr\s*clipper|maclippa|clippa\w*|"
    r"sa\s*clips|mzansi\s*clips|pod\s*clips|klippingsa|clip\s*plug|yl\s*talks|tebza\s*wear)\b",
    re.IGNORECASE,
)
_FOREIGN_NON_SA_RE = re.compile(
    r"\b(?:kenya|kenyan|nigeria|nigerian|ghana|ghanaian|uganda|tanzania|bbc\s+radio|the\s+view|"
    r"mythical\s+kitchen|jimmy\s+fallon|jimmy\s+kimmel|fox\s+news|cnn|msnbc|sky\s+news|abc\s+news)\b",
    re.IGNORECASE,
)
_SA_CONTENT_MARKER_RE = re.compile(
    r"\b(?:south\s+africa|mzansi|bbmzansi|bazozwa|soweto|joburg|johannesburg|pretoria|durban|cape\s+town|"
    r"amapiano|ukhozi|sabc|dstv|macg|l-?tido|lasizwe|bonang|cassper|sjava|zinhle|kaybee|shebe\w*|"
    r"cyan\s+boujee|penuel|sol\s+phenduka|spreading\s+humours|ghost\s+hlubi|naqueeda|thatohatsi|"
    r"sonwabile|sa|rsa|za)\b",
    re.IGNORECASE,
)


def has_discovered_creator_traction(view_count: int, vph: float, *, is_watchlist: bool = False) -> bool:
    """Require genuine creator/topic traction so tiny random micro-channels cannot slip into long-form."""
    vc = int(view_count or 0)
    vel = float(vph or 0.0)
    if is_watchlist:
        return vc >= 1500 or vel >= 80.0
    return vc >= 15000 or (vc >= 6000 and vel >= 250.0)


def _load_recent_long_holds(persist: Path, *, now_ts: float | None = None) -> dict[str, dict[str, Any]]:
    now = time.time() if now_ts is None else float(now_ts)
    holds_path = persist / "state/recent_long_holds.json"
    holds: dict[str, dict[str, Any]] = {}
    if holds_path.is_file():
        try:
            raw = json.loads(holds_path.read_text("utf-8"))
            if isinstance(raw, dict):
                for vid, row in raw.items():
                    if isinstance(row, dict) and (now - float(row.get("ts") or 0)) <= LONG_HOLD_TTL_SECONDS:
                        holds[str(vid)] = row
        except Exception:
            pass
    return holds


def _record_recent_long_hold(
    persist: Path,
    holds: dict[str, dict[str, Any]],
    *,
    vid: str,
    reason: Any,
    av_score: Any = None,
    now_ts: float | None = None,
) -> None:
    now = time.time() if now_ts is None else float(now_ts)
    holds[vid] = {"ts": now, "reason": str(reason or "HOLD"), "av_score": av_score}
    holds_path = persist / "state/recent_long_holds.json"
    holds_path.parent.mkdir(parents=True, exist_ok=True)
    holds_path.write_text(json.dumps(holds, ensure_ascii=False, indent=2), encoding="utf-8")


def _hours_since_last_public_long(yt, ch_item: dict[str, Any]) -> float | None:
    import isodate

    try:
        uploads_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="contentDetails,snippet,status", playlistId=uploads_id, maxResults=15).execute()
        pub_items = [
            it for it in (pl.get("items") or [])
            if (it.get("status") or {}).get("privacyStatus") == "public"
            and (it.get("contentDetails") or {}).get("videoId")
        ]
        if not pub_items:
            return None
        vids = [it["contentDetails"]["videoId"] for it in pub_items]
        vrows = yt.videos().list(part="contentDetails,snippet", id=",".join(vids)).execute().get("items") or []
        durs = {
            vr["id"]: float(isodate.parse_duration((vr.get("contentDetails") or {}).get("duration") or "PT0S").total_seconds())
            for vr in vrows
        }
        for item in pub_items:
            vid = item["contentDetails"]["videoId"]
            if durs.get(vid, 0.0) <= 180.0:
                continue
            pub_raw = str((item.get("snippet") or {}).get("publishedAt") or "").strip()
            if not pub_raw:
                continue
            pub_dt = dt.datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            return (dt.datetime.now(dt.timezone.utc) - pub_dt).total_seconds() / 3600.0
    except Exception:
        return None
    return None


def _discover_queued_long_candidates(
    persist: Path,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
) -> list[dict[str, Any]]:
    queue_root = persist / "long_queue"
    if not queue_root.is_dir():
        return []
    queued: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)
    watchlist_cids_q = {cfg["channel_id"] for cfg in base._load_watchlist().values() if cfg.get("channel_id")}
    for meta_path in sorted(queue_root.glob("*/meta.json")):
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except Exception:
            continue
        vid = str(meta.get("source_id") or meta_path.parent.name).strip()
        mp4_1080 = meta_path.parent / f"{vid}_1080p.mp4"
        mp4_std = meta_path.parent / f"{vid}.mp4"
        if not (mp4_1080.is_file() or mp4_std.is_file()):
            continue
        url = str(meta.get("url") or f"https://www.youtube.com/watch?v={vid}").strip()
        title = str(meta.get("public_title") or meta.get("title") or "").strip()
        pub_cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        pub_name = str(meta.get("publisher") or meta.get("channel") or "").strip()
        vc_q = int(meta.get("view_count") or 0)
        vph_q = float(meta.get("views_per_hour") or 0.0)
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or vid in seen_vids
            or url in seen_urls
            or pub_cid in base.BLOCKED_CHANNEL_IDS
            or pub_name.casefold() in base.BLOCKED_PUBLISHERS
            or pub_name.casefold() in LONG_FORM_EXCLUDED_PUBLISHERS
            or base.is_corporate_copyright_source(pub_name, title, pub_cid)
            or base.is_clipper_hub_source(pub_name, title, pub_cid)
            or (title and base.is_ypp_unsafe_topic(title))
            or (vc_q > 0 and not has_discovered_creator_traction(vc_q, vph_q, is_watchlist=(pub_cid in watchlist_cids_q)))
            or (title and base._is_off_niche_title(title))
            or (title and base._NON_CLIP_TRENDING_RE.search(title))
            or (title and title.casefold() in seen_titles)
        ):
            continue
        pub_at_q = str(meta.get("published_at") or "").strip()
        if pub_at_q and _parse_age_hours(pub_at_q) > 10.0 * 24.0:
            continue
        seen_vids.add(vid)
        queued.append({
            "vid": vid,
            "search_anchor": str(meta.get("search_anchor") or title or vid),
            "publisher_hint": pub_name or "MacG",
            "channel_id": pub_cid,
            "title": title,
            "published_at": str(meta.get("published_at") or ""),
            "primary": True,
            "duration_s": float(meta.get("duration_s") or 0.0),
            "drama_score": int(meta.get("drama_score") or 75),
            "views_per_hour": float(meta.get("views_per_hour") or 0.0),
            "viral_heat": float(meta.get("views_per_hour") or 0.0),
            "allow_discovered_sa": bool(meta.get("allow_discovered_sa")),
            "source": "long_queue",
        })
    queued.sort(
        key=lambda c: (
            0 if (seed_video_id and c["vid"] == seed_video_id) else 1,
            -int(c.get("drama_score") or 75),
            -(dt.datetime.fromisoformat(c["published_at"].replace("Z", "+00:00")).timestamp() if c.get("published_at") else 0.0),
        )
    )
    return queued


MAX_LONG_AGE_DAYS = 7.0


def _parse_age_hours(published_at: str, *, now_ts: float | None = None) -> float:
    raw = str(published_at or "").strip()
    if not raw:
        return 72.0
    try:
        pub_dt = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        now = float(now_ts) if now_ts is not None else dt.datetime.now(dt.timezone.utc).timestamp()
        return max(2.0, (now - pub_dt.timestamp()) / 3600.0)
    except Exception:
        return 72.0


def _compute_viral_heat(view_count: int, comment_count: int, age_hours: float) -> tuple[float, float]:
    vph = float(max(0, view_count)) / max(2.0, float(age_hours))
    comment_rate = (float(max(0, comment_count)) * 1000.0) / max(1000.0, float(view_count))
    heat = vph * (1.0 + min(2.0, comment_rate / 5.0))
    return round(vph, 2), round(heat, 2)


def _fetch_sa_fire_topics_live(state_dir: Path | None = None) -> dict[str, Any]:
    """Combine live SA Trend Radar (Google Trends/News ZA + X + TikTok/IG + DDG) + Gemini synthesis."""
    cache_p = (Path(state_dir) / "sa_fire_topics_cache.json") if state_dir is not None else None
    now = time.time()
    if cache_p is not None and cache_p.is_file():
        try:
            cached = json.loads(cache_p.read_text("utf-8"))
            if isinstance(cached, dict) and (now - float(cached.get("fetched_at") or 0.0)) < 10800.0 and cached.get("hot_topics"):
                return cached
        except Exception:
            pass

    radar_data: dict[str, Any] = {}
    try:
        from tools.klippingsa_trend_radar import fetch_live_sa_trends

        radar_data = fetch_live_sa_trends(
            max_topics=12,
            state_dir=state_dir,
            use_gemini=False,
        ) or {}
    except Exception as rad_exc:
        print(f"[cloud-long] trend_radar_warn err={type(rad_exc).__name__}: {str(rad_exc)[:120]}", flush=True)

    pool_keys = klippingsa_gemini_pool.get_api_keys()
    api_key = pool_keys[0] if pool_keys else ""
    if not api_key:
        return radar_data if radar_data.get("hot_topics") else {}

    tw_trends: list[str] = list(radar_data.get("twitter_trends_entertainment") or [])
    headlines: list[str] = []
    seen_hl: set[str] = set()

    def _add_hl(raw_hl: str) -> None:
        hl = re.sub(r"\s+", " ", str(raw_hl or "")).strip()
        if hl and hl.casefold() not in seen_hl:
            seen_hl.add(hl.casefold())
            headlines.append(hl)

    for rt in (radar_data.get("hot_topics") or []):
        _add_hl(f"[TrendRadar] {rt}")

    try:
        from klippingsa_web_receipts import (
            fetch_bing_news_za_rss,
            fetch_google_news_za_rss,
            fetch_sa_entertainment_rss,
            fetch_sa_twitter_trends,
        )

        for tw_t in fetch_sa_twitter_trends(limit=35):
            if tw_t and tw_t not in tw_trends:
                tw_trends.append(tw_t)
        for item in fetch_sa_entertainment_rss(limit_per_feed=10):
            _add_hl(f"[{item.get('source', 'SA')}] {item.get('title', '')}")
        for b_q in (
            "Mzansi celebrity influencer drama",
            "South Africa YouTuber streamer podcast beef",
        ):
            for item in fetch_bing_news_za_rss(b_q, limit=6):
                _add_hl(f"[Bing] {item.get('title', '')}")
        for rss_q in (
            "South Africa Twitter TikTok Instagram drama when:7d",
            "MacG OR Cyan Boujee OR Lasizwe OR Ghost Hlubi OR Nota OR Shebeshxt when:7d",
        ):
            for item in fetch_google_news_za_rss(rss_q, limit=8):
                _add_hl(f"[GNews] {item.get('title', '')}")
    except Exception as feed_exc:
        print(f"[cloud-long] fire_radar_feeds_warn err={type(feed_exc).__name__}: {str(feed_exc)[:140]}", flush=True)

    headlines = headlines[:30]
    today_str = dt.date.today().isoformat()
    prompt = (
        f"Today is {today_str}. Analyze the LIVE South African X/Twitter trends and multi-platform SA headlines below "
        "(from X/Twitter, TikTok, Instagram, Facebook, Briefly, The South African, Bing & Google News ZA) "
        "to surface the top 8-10 HOTTEST real-life stories TRENDING IN SOUTH AFRICAN ENTERTAINMENT RIGHT NOW: "
        "YouTuber drama, celebrity drama, streamers, influencers, unscripted reality TV (BBMzansi / Love Is Blind SA), "
        "Amapiano/hip-hop beefs, viral X/TikTok/IG/FB moments, AND podcasters.\n"
        "STRICTLY FILTER OUT AND EXCLUDE: all football/soccer/rugby/sports matches/players (e.g., Arsenal, Mbappe, Carling), "
        "all politics, parliament, commissions of inquiry (e.g., Madlanga Commission, Batohi), immigration/government news, "
        "AND fictional scripted TV soapies/dramas (Uzalo, Skeem Saam, Generations, Umkhokha) — ONLY real-life SA entertainment people, creators, celebs, streamers & podcasters!\n"
        "Respond with ONLY a valid JSON object (no markdown fences) containing THREE flat string arrays:\n"
        '- "hot_topics": ["Name vs Name / Topic: concise drama summary", ...] (8-10 concise plain strings)\n'
        '- "search_queries": ["short YouTube search query", ...] (6 diverse plain queries spanning YouTubers/streamers, influencers, celebs, reality TV, and podcasts — 3-6 words each)\n'
        '- "twitter_trends_entertainment": ["clean entertainment X trend or hashtag", ...] (up to 6 entertainment-relevant trends filtered from the SA X trends list, or [])\n\n'
        + "LIVE SOUTH AFRICA X/TWITTER TRENDS RIGHT NOW:\n"
        + (", ".join(tw_trends[:35]) if tw_trends else "(none fetched)")
        + "\n\nLIVE SOUTH AFRICAN ENTERTAINMENT HEADLINES (X/TIKTOK/IG/FB/NEWS):\n"
        + ("\n".join(f"- {h}" for h in headlines) if headlines else "(none fetched)")
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    txt = ""
    try:
        raw, _used_model, _ = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=api_key,
            timeout=35.0,
        )
        txt = klippingsa_gemini_pool.extract_text(raw)
    except Exception as exc:
        print(f"[cloud-long] fire_radar_llm_err err={type(exc).__name__}: {str(exc)[:140]}", flush=True)

    if not txt:
        return radar_data if radar_data.get("hot_topics") else {}

    try:
        m_json = re.search(r"\{.*\}", txt, re.S)
        parsed = json.loads(m_json.group(0)) if m_json else {}
        hot: list[str] = []
        for x in (parsed.get("hot_topics") or []):
            s_x = f"{x.get('title', '')}: {x.get('description', '')}".strip(": ") if isinstance(x, dict) else str(x)
            if s_x.strip():
                hot.append(s_x.strip()[:120])
        hot = hot[:10]
        queries = [str(x).strip()[:64] for x in (parsed.get("search_queries") or []) if str(x).strip()][:6]
        tw_ent = [str(x).strip()[:64] for x in (parsed.get("twitter_trends_entertainment") or []) if str(x).strip()][:6]
        if not hot and not queries:
            return radar_data if radar_data.get("hot_topics") else {}
        out = {
            "fetched_at": now,
            "date": today_str,
            "hot_topics": hot,
            "search_queries": queries,
            "twitter_trends_entertainment": tw_ent,
        }
        if cache_p is not None:
            try:
                cache_p.parent.mkdir(parents=True, exist_ok=True)
                cache_p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError:
                pass
        print(
            f"[cloud-long] fire_radar_live twitter_raw={len(tw_trends)} headlines={len(headlines)} "
            f"hot={len(hot)} queries={queries} tw_ent={tw_ent}",
            flush=True,
        )
        return out
    except Exception as exc:
        print(f"[cloud-long] fire_radar_warn err={type(exc).__name__}: {str(exc)[:140]}", flush=True)
        return {}


def _discover_za_trending_long_candidates(
    yt,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seen_vids: set[str],
    max_results: int = 14,
) -> list[dict[str, Any]]:
    """Query YouTube ZA MostPopular across spoken Entertainment & People/Creator categories (Cat 24, 22)."""
    import isodate

    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
    out: list[dict[str, Any]] = []
    seen_trend: set[str] = set(seen_vids)

    for cat in ("24", "22"):
        try:
            resp = yt.videos().list(
                part="contentDetails,snippet,statistics",
                chart="mostPopular",
                regionCode="ZA",
                videoCategoryId=cat,
                maxResults=15,
            ).execute()
        except Exception:
            continue
        for vr in resp.get("items") or []:
            vid = str(vr.get("id") or "").strip()
            snip = vr.get("snippet") or {}
            stats = vr.get("statistics") or {}
            cid = str(snip.get("channelId") or "").strip()
            pub_title = str(snip.get("channelTitle") or "").strip()
            cat_id = str(snip.get("categoryId") or cat).strip()
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or vid in seen_trend
                or not cid
                or cid in base.BLOCKED_CHANNEL_IDS
                or pub_title.casefold() in base.BLOCKED_PUBLISHERS
                or pub_title.casefold() in LONG_FORM_EXCLUDED_PUBLISHERS
                or base.is_corporate_copyright_source(pub_title, str(snip.get("title") or ""), cid)
                or base.is_clipper_hub_source(pub_title, str(snip.get("title") or ""), cid)
                or base.is_ypp_unsafe_topic(str(snip.get("title") or ""))
                or cat_id in {"10", "17", "20", "25"}
                or str(snip.get("liveBroadcastContent") or "none") != "none"
            ):
                continue
            try:
                dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
                dur = float(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                continue
            title = str(snip.get("title") or "").strip()
            url = f"https://www.youtube.com/watch?v={vid}"
            if (
                not (240.0 <= dur <= 7200.0)
                or url in seen_urls
                or not title
                or title.casefold() in seen_titles
                or bool(_LIVESTREAM_HUD_RE.search(title))
                or bool(_CLIP_HUB_SEARCH_RE.search(title))
                or bool(_CLIP_HUB_SEARCH_RE.search(pub_title))
                or bool(base._NON_CLIP_TRENDING_RE.search(title))
                or bool(base._NON_CLIP_TRENDING_RE.search(pub_title))
                or not bool(base._SA_CONTEXT_RE.search(f"{title} {pub_title}"))
                or base._is_off_niche_title(title, require_sa_for_international=False)
            ):
                continue
            view_count = int(stats.get("viewCount") or 0)
            comment_count = int(stats.get("commentCount") or 0)
            pub_at = str(snip.get("publishedAt") or "").strip()
            age_hours = _parse_age_hours(pub_at, now_ts=now_ts)
            if pub_at and age_hours > MAX_LONG_AGE_DAYS * 24.0:
                continue
            vph, heat = _compute_viral_heat(view_count, comment_count, age_hours)
            if not has_discovered_creator_traction(view_count, vph, is_watchlist=False):
                continue
            seen_trend.add(vid)
            seen_vids.add(vid)
            out.append({
                "vid": vid,
                "search_anchor": title,
                "publisher_hint": pub_title or "SA Trending",
                "channel_id": cid,
                "title": title,
                "published_at": pub_at,
                "primary": True,
                "category_id": cat_id,
                "duration_s": dur,
                "view_count": view_count,
                "comment_count": comment_count,
                "age_hours": round(age_hours, 1),
                "views_per_hour": vph,
                "viral_heat": heat,
                "allow_discovered_sa": True,
                "source": "za_trending",
            })
    out.sort(key=lambda r: float(r.get("viral_heat") or 0.0), reverse=True)
    return out[:max_results]


def _discover_sa_viral_search_candidates(
    yt,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seen_vids: set[str],
    fire_topics: dict[str, Any] | None = None,
    max_results: int = 16,
) -> list[dict[str, Any]]:
    """Discover high-velocity SA viral videos across wider SA YouTube via targeted ZA searches."""
    import isodate

    search_fn = getattr(yt, "search", None)
    if not callable(search_fn):
        return []

    raw_queries = [str(q).strip() for q in ((fire_topics or {}).get("search_queries") or []) if str(q).strip()]
    queries: list[str] = list(raw_queries[:5])
    for fallback_q in (
        "South Africa celebrity influencer drama responds",
        "Mzansi YouTuber streamer beef exposed",
    ):
        if len(queries) >= 5:
            break
        if fallback_q not in queries:
            queries.append(fallback_q)

    cutoff_iso = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=int(MAX_LONG_AGE_DAYS))).strftime("%Y-%m-%dT%H:%M:%SZ")
    cand_vids: list[str] = []
    seen_search: set[str] = set(seen_vids)
    use_ytdlp_search = False
    for q_idx, q in enumerate(queries[:5]):
        if not use_ytdlp_search:
            for vd_mode in ("medium", "long"):
                if vd_mode == "long" and q_idx >= 2:
                    continue
                try:
                    s_resp = search_fn().list(
                        part="id",
                        q=q,
                        type="video",
                        regionCode="ZA",
                        relevanceLanguage="en",
                        order="viewCount",
                        videoDuration=vd_mode,
                        publishedAfter=cutoff_iso,
                        maxResults=8,
                    ).execute()
                    for it in s_resp.get("items") or []:
                        v_id = str((it.get("id") or {}).get("videoId") or "").strip()
                        if re.fullmatch(r"[A-Za-z0-9_-]{11}", v_id) and v_id not in seen_search:
                            seen_search.add(v_id)
                            cand_vids.append(v_id)
                except Exception as search_exc:
                    use_ytdlp_search = True
                    print(f"[cloud-long] viral_search_fallback_ytdlp err={type(search_exc).__name__}", flush=True)
                    break
        if use_ytdlp_search:
            for v_id in _ytdlp_search_video_ids(q, max_results=8):
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", v_id) and v_id not in seen_search:
                    seen_search.add(v_id)
                    cand_vids.append(v_id)

    if not cand_vids:
        return []

    out: list[dict[str, Any]] = []
    try:
        vid_resp = yt.videos().list(
            part="contentDetails,snippet,statistics",
            id=",".join(cand_vids[:28]),
        ).execute()
    except Exception:
        return []

    search_ch_countries: dict[str, str] = {}
    vid_rows_raw = list(vid_resp.get("items") or [])
    s_cids = sorted({
        str((vr.get("snippet") or {}).get("channelId") or "").strip()
        for vr in vid_rows_raw
        if str((vr.get("snippet") or {}).get("channelId") or "").strip()
    })
    if s_cids and callable(getattr(yt, "channels", None)):
        try:
            ch_r = yt.channels().list(part="snippet", id=",".join(s_cids[:50])).execute()
            for ch_it in ch_r.get("items") or []:
                ch_id = str(ch_it.get("id") or "").strip()
                if ch_id:
                    search_ch_countries[ch_id] = str((ch_it.get("snippet") or {}).get("country") or "").strip().upper()
        except Exception:
            pass

    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
    search_wl_cids = {cfg["channel_id"] for cfg in base._load_watchlist().values() if cfg.get("channel_id")}
    for vr in vid_rows_raw:
        vid = str(vr.get("id") or "").strip()
        snip = vr.get("snippet") or {}
        stats = vr.get("statistics") or {}
        cid = str(snip.get("channelId") or "").strip()
        pub_title = str(snip.get("channelTitle") or "").strip()
        cat_id = str(snip.get("categoryId") or "").strip()
        ch_ctry = search_ch_countries.get(cid, "")
        if not cid or cid in base.BLOCKED_CHANNEL_IDS or pub_title.casefold() in base.BLOCKED_PUBLISHERS or base.is_corporate_copyright_source(pub_title, str(snip.get("title") or ""), cid):
            continue
        if ch_ctry and ch_ctry != "ZA":
            continue
        if pub_title.casefold() in LONG_FORM_EXCLUDED_PUBLISHERS or cat_id in {"10", "17", "20", "25"}:
            continue
        if str(snip.get("liveBroadcastContent") or "none") != "none":
            continue
        try:
            dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
            dur = float(isodate.parse_duration(dur_iso).total_seconds())
        except Exception:
            continue
        title = str(snip.get("title") or "").strip()
        url = f"https://www.youtube.com/watch?v={vid}"
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or vid in seen_vids
            or url in seen_urls
            or not (180.0 <= dur <= 7200.0)
            or not title
            or title.casefold() in seen_titles
            or bool(_LIVESTREAM_HUD_RE.search(title))
            or bool(_CLIP_HUB_SEARCH_RE.search(title))
            or bool(_CLIP_HUB_SEARCH_RE.search(pub_title))
            or (bool(_FOREIGN_NON_SA_RE.search(f"{title} {pub_title}")) and not re.search(r"\b(?:south\s+africa|mzansi)\b", title, re.I))
            or base._is_off_niche_title(title, require_sa_for_international=(ch_ctry != "ZA"))
            or bool(base._NON_CLIP_TRENDING_RE.search(title))
            or bool(base._NON_CLIP_TRENDING_RE.search(pub_title))
        ):
            continue
        view_count = int(stats.get("viewCount") or 0)
        comment_count = int(stats.get("commentCount") or 0)
        pub_at = str(snip.get("publishedAt") or "").strip()
        age_hours = _parse_age_hours(pub_at, now_ts=now_ts)
        if pub_at and age_hours > MAX_LONG_AGE_DAYS * 24.0:
            continue
        vph, heat = _compute_viral_heat(view_count, comment_count, age_hours)
        if not has_discovered_creator_traction(view_count, vph, is_watchlist=(cid in search_wl_cids)):
            continue
        seen_vids.add(vid)
        out.append({
            "vid": vid,
            "search_anchor": title,
            "publisher_hint": pub_title or "SA Creator",
            "channel_id": cid,
            "title": title,
            "published_at": pub_at,
            "primary": True,
            "duration_s": dur,
            "view_count": view_count,
            "comment_count": comment_count,
            "age_hours": round(age_hours, 1),
            "views_per_hour": vph,
            "viral_heat": heat,
            "allow_discovered_sa": True,
            "source": "sa_viral_search",
        })
    out.sort(key=lambda r: float(r.get("viral_heat") or 0.0), reverse=True)
    return out[:max_results]


def _ytdlp_search_video_ids(query: str, *, max_results: int = 12) -> list[str]:
    """Zero-quota cookieless YouTube search returning 11-char video IDs via yt-dlp."""
    q = str(query or "").strip()
    if not q:
        return []
    try:
        proc = subprocess.run(
            [
                "yt-dlp",
                "--flat-playlist",
                "--dump-single-json",
                "--no-warnings",
                f"ytsearch{max(1, int(max_results))}:{q}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        payload = json.loads(proc.stdout)
        out: list[str] = []
        seen: set[str] = set()
        for ent in payload.get("entries") or []:
            if not isinstance(ent, dict):
                continue
            vid = str(ent.get("id") or "").strip()
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and vid not in seen:
                seen.add(vid)
                out.append(vid)
        return out
    except Exception:
        return []


def _discover_trending_story_bundles(
    yt,
    *,
    fire_topics: dict[str, Any] | None = None,
    seen_urls: set[str] | None = None,
    seen_titles: set[str] | None = None,
    seed_candidates: list[dict[str, Any]] | None = None,
    max_bundles: int = 3,
) -> list[dict[str, Any]]:
    """Group multiple distinct SA entertainment creators discussing today's same trending story into story bundles."""
    import isodate

    raw_queries = [str(q).strip() for q in ((fire_topics or {}).get("search_queries") or []) if str(q).strip()]
    hot_topics = [str(t).strip() for t in ((fire_topics or {}).get("hot_topics") or []) if str(t).strip()]
    seeds = [c for c in (seed_candidates or []) if isinstance(c, dict)]
    if not raw_queries and not hot_topics and not seeds:
        return []
    search_fn = getattr(yt, "search", None)
    if not callable(search_fn):
        return []

    _QUERY_FILLER_RE = re.compile(
        r"\b(?:controversy|application|news|debate|drama|reaction|situation|top\s+artists|"
        r"premiere|social\s+media|beef|court|bail|sweep|exposed|episode|updates?|podcast|vs)\b",
        re.IGNORECASE,
    )
    _BUNDLE_STOPWORDS = frozenset({
        "south", "africa", "african", "2024", "2025", "2026", "news", "drama", "video",
        "podcast", "reaction", "reunion", "controversy", "artists", "cast", "beef",
        "viral", "latest", "update", "live", "show", "official", "full", "music",
        "song", "year", "court", "bail", "premiere", "media", "social", "world",
        "special", "season", "trailer", "episodes", "episode", "week", "this",
        "tiktok", "influencer", "awards", "award", "industry", "guests", "chillfloor",
        "online", "critics", "luxury", "purchase", "responds", "speaks", "speaking",
        "explain", "explained", "ban", "banned", "series", "new", "hot",
    })
    _SEED_GENERIC_UPPER = frozenset({
        "EPISODE", "PODCAST", "WATCH", "OFFICIAL", "REUNION", "NETFLIX", "SEASON",
        "FULL", "SHOW", "LIVE", "DRAMA", "BEEF", "REACTS", "REACTING", "PART", "VS",
        "FT", "THE", "AND", "FOR", "WITH", "ON", "IN", "TO", "IS", "ARE", "THIS",
        "THAT", "WHOLE", "WORLD", "ARMS", "THANKS", "MZANSI", "SOUTH", "AFRICA",
        "EXPOSED", "EXPLODES", "SHADES", "CLASHES", "SHOCKING", "SCARE", "GETS", "UGLY",
        "BREAKING", "THROWS", "SHADE", "WALKS", "OUT", "LOOK", "INTO", "DAY", "BACK",
    })

    def _shorten_topic_query(raw_s: str) -> str:
        head = re.split(r"\s+/\s+|:", raw_s, maxsplit=1)[0]
        head = re.sub(r"\bSA\b", "South Africa", head)
        head = _QUERY_FILLER_RE.sub(" ", head)
        head = re.sub(r"[\"'/&|]+", " ", head)
        toks = [t for t in head.split() if t]
        return " ".join(toks[:5]).strip()

    def _match_hot_topic(q_s: str) -> str:
        q_toks = {t for t in re.findall(r"[a-z0-9]{4,}", q_s.casefold()) if t not in _BUNDLE_STOPWORDS}
        if not q_toks or not hot_topics:
            return q_s
        best_ht = q_s
        best_hits = 0
        for ht in hot_topics:
            ht_l = ht.casefold()
            hits = sum(1 for t in q_toks if t in ht_l)
            if hits > best_hits:
                best_hits = hits
                best_ht = ht
        return best_ht

    def _extract_seed_entity_query(title_s: str) -> str:
        vs_m = re.search(
            r"\b([A-Za-z][A-Za-z0-9']{2,}(?:\s+[A-Za-z][A-Za-z0-9']{2,})?)\s+(?:vs\.?|&)\s+([A-Za-z][A-Za-z0-9']{2,}(?:\s+[A-Za-z][A-Za-z0-9']{2,})?)\b",
            title_s,
            re.I,
        )
        if vs_m:
            raw_pair = f"{vs_m.group(1)} {vs_m.group(2)}"
            pair_toks = [t for t in re.findall(r"[A-Za-z0-9']{3,}", raw_pair) if t.upper() not in _SEED_GENERIC_UPPER]
            if 2 <= len(pair_toks) <= 4:
                return " ".join(pair_toks[:4])
        caps = [
            t for t in re.findall(r"\b[A-Za-z][A-Za-z0-9']{2,}\b", title_s)
            if t.upper() not in _SEED_GENERIC_UPPER and (t[0].isupper() or t.isupper())
        ]
        if len(caps) >= 2:
            return " ".join(caps[:3])
        return ""

    query_pairs: list[tuple[str, str]] = []
    seen_q_low: set[str] = set()
    rem_hot_pairs: list[tuple[str, str]] = []
    for ht in hot_topics:
        q_s = _shorten_topic_query(ht)
        if q_s and q_s.casefold() not in seen_q_low:
            seen_q_low.add(q_s.casefold())
            if len(query_pairs) < 5:
                query_pairs.append((q_s, ht))
            else:
                rem_hot_pairs.append((q_s, ht))
    if seeds:
        sorted_seeds = sorted(
            seeds,
            key=lambda c: (-int(c.get("drama_score", 60) or 60), -float(c.get("viral_heat") or 0.0)),
        )
        seen_seed_cids: set[str] = set()
        added_seeds = 0
        for sc in sorted_seeds:
            sc_cid = str(sc.get("channel_id") or "").strip()
            sc_title = str(sc.get("title") or "").strip()
            if not sc_title or (sc_cid and sc_cid in seen_seed_cids):
                continue
            if not (_SA_CONTENT_MARKER_RE.search(sc_title) or re.search(r"\bvs\b", sc_title, re.I)):
                continue
            seed_q = _extract_seed_entity_query(sc_title)
            if not seed_q or seed_q.casefold() in seen_q_low:
                continue
            seen_q_low.add(seed_q.casefold())
            query_pairs.append((seed_q, sc_title))
            if sc_cid:
                seen_seed_cids.add(sc_cid)
            added_seeds += 1
            if added_seeds >= 3:
                break
    query_pairs.extend(rem_hot_pairs)
    for sq in raw_queries:
        q_s = _shorten_topic_query(sq)
        if q_s and q_s.casefold() not in seen_q_low:
            seen_q_low.add(q_s.casefold())
            query_pairs.append((q_s, _match_hot_topic(q_s)))

    seen_urls_l = seen_urls or set()
    seen_titles_l = seen_titles or set()
    watchlist_cids = {cfg["channel_id"] for cfg in base._load_watchlist().values() if cfg.get("channel_id")}
    cutoff_iso = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=int(MAX_LONG_AGE_DAYS))).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()

    bundles: list[dict[str, Any]] = []
    seen_vid_sigs: set[frozenset[str]] = set()
    channel_country_cache: dict[str, str] = {}
    use_ytdlp_search = False
    for q_idx, (q, topic_label) in enumerate(query_pairs[:9]):
        entity_tokens = [
            tok for tok in re.findall(r"[a-z0-9]{2,}", q.casefold())
            if len(tok) >= 4 and tok not in _BUNDLE_STOPWORDS
        ]
        raw_vids: list[str] = []
        seen_q: set[str] = set()
        if not use_ytdlp_search:
            try:
                s_resp = search_fn().list(
                    part="id",
                    q=q,
                    type="video",
                    regionCode="ZA",
                    relevanceLanguage="en",
                    order="relevance",
                    publishedAfter=cutoff_iso,
                    maxResults=15,
                ).execute()
                for it in s_resp.get("items") or []:
                    vid = str((it.get("id") or {}).get("videoId") or "").strip()
                    if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and vid not in seen_q:
                        seen_q.add(vid)
                        raw_vids.append(vid)
            except Exception as search_exc:
                use_ytdlp_search = True
                print(f"[cloud-long] yt_api_search_fallback_ytdlp err={type(search_exc).__name__}", flush=True)
        if use_ytdlp_search:
            for vid in _ytdlp_search_video_ids(q, max_results=12):
                if vid not in seen_q:
                    seen_q.add(vid)
                    raw_vids.append(vid)

        vid_items: list[dict[str, Any]] = []
        if raw_vids:
            try:
                vid_resp = yt.videos().list(
                    part="contentDetails,snippet,statistics",
                    id=",".join(raw_vids[:15]),
                ).execute()
                vid_items = list(vid_resp.get("items") or [])
            except Exception:
                vid_items = []

        missing_cids = sorted({
            str((vr.get("snippet") or {}).get("channelId") or "").strip()
            for vr in vid_items
            if str((vr.get("snippet") or {}).get("channelId") or "").strip()
        } - watchlist_cids - set(channel_country_cache.keys()))
        if missing_cids and callable(getattr(yt, "channels", None)):
            try:
                ch_resp = yt.channels().list(
                    part="snippet",
                    id=",".join(missing_cids[:50]),
                ).execute()
                for ch_item in (ch_resp.get("items") or []):
                    ch_id = str(ch_item.get("id") or "").strip()
                    if ch_id:
                        ctry = str((ch_item.get("snippet") or {}).get("country") or "").strip().upper()
                        channel_country_cache[ch_id] = ctry
            except Exception:
                pass
            for ch_id in missing_cids[:50]:
                channel_country_cache.setdefault(ch_id, "")

        eligible: list[dict[str, Any]] = []
        seen_el_vids: set[str] = set()
        for vr in vid_items:
            vid = str(vr.get("id") or "").strip()
            snip = vr.get("snippet") or {}
            stats = vr.get("statistics") or {}
            cid = str(snip.get("channelId") or "").strip()
            pub_title = str(snip.get("channelTitle") or "").strip()
            cat_id = str(snip.get("categoryId") or "").strip()
            ch_country = channel_country_cache.get(cid, "")
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or not cid
                or cid in base.BLOCKED_CHANNEL_IDS
                or (cid not in watchlist_cids and bool(ch_country) and ch_country != "ZA")
                or pub_title.casefold() in base.BLOCKED_PUBLISHERS
                or pub_title.casefold() in LONG_FORM_EXCLUDED_PUBLISHERS
                or base.is_corporate_copyright_source(pub_title, str(snip.get("title") or ""), cid)
                or base.is_clipper_hub_source(pub_title, str(snip.get("title") or ""), cid)
                or base.is_ypp_unsafe_topic(str(snip.get("title") or ""))
                or cat_id in {"10", "17", "20", "25"}
                or str(snip.get("liveBroadcastContent") or "none") != "none"
            ):
                continue
            try:
                dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
                dur = float(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                continue
            title = str(snip.get("title") or "").strip()
            desc = str(snip.get("description") or "")[:350]
            url = f"https://www.youtube.com/watch?v={vid}"
            if (
                not (90.0 <= dur <= 7200.0)
                or url in seen_urls_l
                or not title
                or title.casefold() in seen_titles_l
                or bool(_LIVESTREAM_HUD_RE.search(title))
                or bool(_CLIP_HUB_SEARCH_RE.search(title))
                or bool(_CLIP_HUB_SEARCH_RE.search(pub_title))
                or (bool(_FOREIGN_NON_SA_RE.search(f"{title} {pub_title}")) and not re.search(r"\b(?:south\s+africa|mzansi)\b", title, re.I))
                or bool(base._NON_CLIP_TRENDING_RE.search(title))
                or bool(base._NON_CLIP_TRENDING_RE.search(pub_title))
                or base._is_off_niche_title(title, require_sa_for_international=False)
            ):
                continue
            sa_ok = (cid in watchlist_cids) or (ch_country == "ZA") or bool(_SA_CONTENT_MARKER_RE.search(f"{title} {pub_title} {desc}"))
            if not sa_ok:
                continue
            blob = f"{title} {desc}".casefold()
            if "bbmzansi" in blob:
                blob = f"{blob} brother mzansi"
            if entity_tokens:
                hits = sum(1 for tok in entity_tokens if tok in blob)
                strong_tokens = [tok for tok in entity_tokens if len(tok) >= 5]
                strong_hit = any(tok in blob for tok in strong_tokens)
                if hits < min(2, len(entity_tokens)) and not (hits >= 1 and strong_hit):
                    continue
            pub_at = str(snip.get("publishedAt") or "").strip()
            age_hours = _parse_age_hours(pub_at, now_ts=now_ts)
            if pub_at and age_hours > MAX_LONG_AGE_DAYS * 24.0:
                continue
            view_count = int(stats.get("viewCount") or 0)
            comment_count = int(stats.get("commentCount") or 0)
            vph, heat = _compute_viral_heat(view_count, comment_count, age_hours)
            if not has_discovered_creator_traction(view_count, vph, is_watchlist=(cid in watchlist_cids)):
                continue
            seen_el_vids.add(vid)
            eligible.append({
                "vid": vid,
                "url": url,
                "channel_id": cid,
                "publisher_hint": pub_title or "SA Creator",
                "title": title,
                "published_at": pub_at,
                "duration_s": dur,
                "view_count": view_count,
                "comment_count": comment_count,
                "age_hours": round(age_hours, 1),
                "views_per_hour": vph,
                "viral_heat": heat,
                "allow_discovered_sa": True,
                "source": "trending_bundle_clip",
            })

        for sc in seeds:
            sc_vid = str(sc.get("vid") or "").strip()
            sc_cid = str(sc.get("channel_id") or "").strip()
            sc_title = str(sc.get("title") or "").strip()
            sc_pub = str(sc.get("publisher_hint") or "").strip()
            sc_url = str(sc.get("url") or f"https://www.youtube.com/watch?v={sc_vid}").strip()
            sc_dur = float(sc.get("duration_s") or 0.0)
            sc_pub_at = str(sc.get("published_at") or "").strip()
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", sc_vid)
                or sc_vid in seen_el_vids
                or not sc_cid
                or sc_cid in base.BLOCKED_CHANNEL_IDS
                or sc_pub.casefold() in base.BLOCKED_PUBLISHERS
                or sc_pub.casefold() in LONG_FORM_EXCLUDED_PUBLISHERS
                or base.is_corporate_copyright_source(sc_pub, sc_title, sc_cid)
                or sc_url in seen_urls_l
                or not sc_title
                or sc_title.casefold() in seen_titles_l
                or (sc_dur > 0.0 and not (90.0 <= sc_dur <= 7200.0))
                or (sc_pub_at and _parse_age_hours(sc_pub_at, now_ts=now_ts) > MAX_LONG_AGE_DAYS * 24.0)
                or (bool(_FOREIGN_NON_SA_RE.search(f"{sc_title} {sc_pub}")) and not re.search(r"\b(?:south\s+africa|mzansi)\b", sc_title, re.I))
                or bool(base._NON_CLIP_TRENDING_RE.search(sc_title))
                or base._is_off_niche_title(sc_title, require_sa_for_international=False)
            ):
                continue
            if not ((sc_cid in watchlist_cids) or (channel_country_cache.get(sc_cid) == "ZA") or bool(_SA_CONTENT_MARKER_RE.search(f"{sc_title} {sc_pub}"))):
                continue
            sc_vc = int(sc.get("view_count") or 0)
            sc_vph = float(sc.get("views_per_hour") or 0.0)
            if (sc_vc > 0 or sc_vph > 0.0) and not has_discovered_creator_traction(sc_vc, sc_vph, is_watchlist=(sc_cid in watchlist_cids)):
                continue
            sc_blob = f"{sc_title} {sc.get('search_anchor') or ''}".casefold()
            if "bbmzansi" in sc_blob:
                sc_blob = f"{sc_blob} brother mzansi"
            if entity_tokens:
                sc_hits = sum(1 for tok in entity_tokens if tok in sc_blob)
                sc_strong = any(tok in sc_blob for tok in entity_tokens if len(tok) >= 5)
                if sc_hits < min(2, len(entity_tokens)) and not (sc_hits >= 1 and sc_strong):
                    continue
            seen_el_vids.add(sc_vid)
            eligible.append({
                "vid": sc_vid,
                "url": sc_url,
                "channel_id": sc_cid,
                "publisher_hint": sc_pub or "SA Creator",
                "title": sc_title,
                "published_at": sc_pub_at,
                "duration_s": sc_dur,
                "view_count": int(sc.get("view_count") or 0),
                "comment_count": int(sc.get("comment_count") or 0),
                "age_hours": float(sc.get("age_hours") or 0.0),
                "views_per_hour": float(sc.get("views_per_hour") or 0.0),
                "viral_heat": float(sc.get("viral_heat") or 0.0),
                "allow_discovered_sa": True,
                "source": "trending_bundle_seed",
            })

        eligible.sort(
            key=lambda r: (
                -float(r.get("viral_heat") or 0.0),
                0 if r.get("channel_id") in watchlist_cids else 1,
            )
        )
        distinct_clips: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for cl in eligible:
            if cl["channel_id"] in seen_cids:
                continue
            seen_cids.add(cl["channel_id"])
            distinct_clips.append(cl)
            if len(distinct_clips) >= 6:
                break
        if len(distinct_clips) < 2:
            continue
        vid_sig = frozenset(c["vid"] for c in distinct_clips)
        if vid_sig in seen_vid_sigs:
            continue
        seen_vid_sigs.add(vid_sig)
        slug = re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")[:28] or f"story_{q_idx}"
        bid = f"{slug}_{hashlib.sha256(q.encode('utf-8')).hexdigest()[:8]}"
        bundles.append({
            "bundle_id": bid,
            "topic": topic_label,
            "query": q,
            "clips": distinct_clips,
            "distinct_channels": len(distinct_clips),
            "combined_heat": round(sum(float(c.get("viral_heat") or 0.0) for c in distinct_clips), 2),
        })

    bundles.sort(key=lambda b: (int(b.get("distinct_channels") or 0), float(b.get("combined_heat") or 0.0)), reverse=True)
    return bundles[:max_bundles]


def _discover_queued_story_bundles(
    persist: Path,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
) -> list[dict[str, Any]]:
    """Load pre-staged trending multi-clip story bundles synced from the Kaggle queue."""
    b_root = persist / "story_bundles"
    if not b_root.is_dir():
        return []
    bun_wl_cids = {cfg["channel_id"] for cfg in base._load_watchlist().values() if cfg.get("channel_id")}
    bundles: list[dict[str, Any]] = []
    for bjson in sorted(b_root.glob("*/bundle.json")):
        try:
            meta = json.loads(bjson.read_text("utf-8"))
        except Exception:
            continue
        bdir = bjson.parent
        valid_clips: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for cl in meta.get("clips") or []:
            if not isinstance(cl, dict):
                continue
            vid = str(cl.get("source_id") or "").strip()
            clip_sub = bdir / "clips" / vid
            mp4_p = clip_sub / f"{vid}_1080p.mp4"
            if not mp4_p.is_file():
                mp4_p = bdir / f"{vid}_1080p.mp4"
            if not mp4_p.is_file():
                mp4_p = bdir / f"{vid}.mp4"
            url = str(cl.get("url") or f"https://www.youtube.com/watch?v={vid}").strip()
            title = str(cl.get("public_title") or cl.get("title") or "").strip()
            cl_pub = str(cl.get("publisher") or cl.get("channel") or cl.get("publisher_hint") or "").strip()
            cid = str(cl.get("channel_id") or cl.get("publisher_id") or "").strip()
            pub_at_c = str(cl.get("published_at") or "").strip()
            cl_vc = int(cl.get("view_count") or 0)
            cl_vph = float(cl.get("views_per_hour") or 0.0)
            cl_dur = float(cl.get("duration_s") or 0.0)
            combined_heat_b = float(meta.get("combined_heat") or 0.0)
            bundle_traction_ok = (
                cl_vc <= 0
                or has_discovered_creator_traction(cl_vc, cl_vph, is_watchlist=(cid in bun_wl_cids))
                or (combined_heat_b >= 200.0 and (cl_vc >= 50 or cl_vph >= 5.0))
            )
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or not mp4_p.is_file()
                or (cl_dur > 0.0 and cl_dur < 35.0)
                or url in seen_urls
                or (title and title.casefold() in seen_titles)
                or (cid and cid in seen_cids)
                or base.is_corporate_copyright_source(cl_pub, title, cid)
                or base.is_clipper_hub_source(cl_pub, title, cid)
                or (title and base.is_ypp_unsafe_topic(title))
                or not bundle_traction_ok
                or (title and base._is_off_niche_title(title))
                or (title and base._NON_CLIP_TRENDING_RE.search(title))
                or (pub_at_c and _parse_age_hours(pub_at_c) > 10.0 * 24.0)
            ):
                continue
            if cid:
                seen_cids.add(cid)
            th_cand = clip_sub / "source_thumb.jpg"
            if not th_cand.is_file():
                th_cand = bdir / f"{vid}_thumb.jpg"
            tr_cand = clip_sub / "transcript.json"
            if not tr_cand.is_file():
                tr_cand = bdir / f"{vid}_transcript.json"
            has_clean_tr = tr_cand.is_file() or (bool(cl.get("has_en_subs")) and not bool(cl.get("is_heavy_non_english")))
            valid_clips.append({
                **cl,
                "clip_dir": mp4_p.parent,
                "mp4_path": mp4_p,
                "thumb_path": th_cand if th_cand.is_file() else None,
                "has_clean_transcript": has_clean_tr,
            })
        if len(valid_clips) >= 2:
            clean_tr_cnt = sum(1 for vc in valid_clips if vc.get("has_clean_transcript"))
            est_total_dur = sum(float(vc.get("duration_s") or 120.0) for vc in valid_clips)
            bundles.append({
                "bundle_id": str(meta.get("bundle_id") or bdir.name),
                "topic": str(meta.get("topic") or meta.get("query") or bdir.name),
                "query": str(meta.get("query") or ""),
                "bundle_dir": bdir,
                "clips": valid_clips,
                "clean_transcript_count": clean_tr_cnt,
                "total_dur_est": round(est_total_dur, 1),
                "combined_heat": float(meta.get("combined_heat") or 0.0),
            })
    bundles.sort(
        key=lambda b: (
            1 if (int(b.get("clean_transcript_count") or 0) >= 2 and float(b.get("total_dur_est") or 0.0) >= 145.0) else 0,
            1 if float(b.get("total_dur_est") or 0.0) >= 145.0 else 0,
            int(b.get("clean_transcript_count") or 0),
            len(b.get("clips") or []),
            float(b.get("combined_heat") or 0.0),
        ),
        reverse=True,
    )
    return bundles


def _discover_long_candidates(
    yt,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
    max_candidates: int = 16,
    fire_topics: dict[str, Any] | None = None,
    use_viral_search: bool = True,
) -> list[dict[str, Any]]:
    import isodate

    watchlist = base._load_watchlist()
    candidates: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)
    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()

    if seed_video_id and seed_video_id not in seen_vids:
        seen_vids.add(seed_video_id)
        candidates.append({
            "vid": seed_video_id,
            "search_anchor": seed_video_id,
            "publisher_hint": "MacG",
            "channel_id": watchlist.get("MacG", {}).get("channel_id", "UC7BXdXFxVgMPKmBeDgx2QrQ"),
            "title": "",
            "published_at": "",
            "primary": True,
            "duration_s": 0.0,
            "view_count": 0,
            "comment_count": 0,
            "age_hours": 12.0,
            "views_per_hour": 0.0,
            "viral_heat": 0.0,
            "source": "seed",
        })

    ordered_watchlist = sorted(
        watchlist.items(),
        key=lambda kv: (0 if kv[1].get("primary") else 1, kv[0]),
    )
    all_wl_picks: list[dict[str, Any]] = []

    for publisher_name, cfg in ordered_watchlist:
        if (
            cfg.get("long_form_eligible") is False
            or publisher_name.strip().lower() in LONG_FORM_EXCLUDED_PUBLISHERS
            or base.is_clipper_hub_source(publisher_name, "", str(cfg.get("channel_id") or ""))
        ):
            continue
        cid = str(cfg.get("channel_id") or "").strip()
        if not cid.startswith("UC") or len(cid) != 24 or cid in base.BLOCKED_CHANNEL_IDS:
            continue
        is_primary = bool(cfg.get("primary"))
        req_sa_intl = bool(cfg.get("require_sa_for_international_titles"))
        uploads_pl = "UU" + cid[2:]
        try:
            pl_resp = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=25).execute()
            pl_vids = [
                str(it.get("contentDetails", {}).get("videoId") or "").strip()
                for it in (pl_resp.get("items") or [])
                if it.get("contentDetails", {}).get("videoId")
            ]
            if not pl_vids:
                continue
            vid_resp = yt.videos().list(part="contentDetails,snippet,statistics", id=",".join(pl_vids[:25])).execute()
        except Exception as exc:
            print(f"[cloud-long] watchlist_skip publisher={publisher_name} err={type(exc).__name__}", flush=True)
            continue

        channel_fresh: list[dict[str, Any]] = []
        for vr in vid_resp.get("items") or []:
            vid = str(vr.get("id") or "").strip()
            snip = vr.get("snippet") or {}
            stats = vr.get("statistics") or {}
            if str(snip.get("channelId") or "").strip() != cid:
                continue
            if str(snip.get("liveBroadcastContent") or "none") != "none":
                continue
            try:
                dur_iso = str((vr.get("contentDetails") or {}).get("duration") or "")
                dur = float(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                continue
            title = str(snip.get("title") or "").strip()
            url = f"https://www.youtube.com/watch?v={vid}"
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or vid in seen_vids
                or url in seen_urls
                or not (240.0 <= dur <= 7200.0)
                or bool(_LIVESTREAM_HUD_RE.search(title))
                or not title
                or title.casefold() in seen_titles
                or base._is_off_niche_title(title, require_sa_for_international=req_sa_intl)
            ):
                continue
            pub_at = str(snip.get("publishedAt") or "").strip()
            age_hours = _parse_age_hours(pub_at, now_ts=now_ts)
            if pub_at and age_hours > MAX_LONG_AGE_DAYS * 24.0:
                continue
            seen_vids.add(vid)
            view_count = int(stats.get("viewCount") or 0)
            comment_count = int(stats.get("commentCount") or 0)
            vph, heat = _compute_viral_heat(view_count, comment_count, age_hours)
            channel_fresh.append({
                "vid": vid,
                "search_anchor": title,
                "publisher_hint": publisher_name,
                "channel_id": cid,
                "title": title,
                "published_at": pub_at,
                "primary": is_primary,
                "duration_s": dur,
                "view_count": view_count,
                "comment_count": comment_count,
                "age_hours": round(age_hours, 1),
                "views_per_hour": vph,
                "viral_heat": heat,
                "source": "watchlist_long_live",
            })

        channel_fresh.sort(key=lambda r: (float(r.get("viral_heat") or 0.0), r.get("published_at") or ""), reverse=True)
        all_wl_picks.extend(channel_fresh[:2])

    all_wl_picks.sort(key=lambda r: float(r.get("viral_heat") or 0.0), reverse=True)
    all_wl_picks = all_wl_picks[:14]

    trending_picks: list[dict[str, Any]] = []
    search_picks: list[dict[str, Any]] = []
    if use_viral_search:
        trending_picks = _discover_za_trending_long_candidates(
            yt,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            seen_vids=seen_vids,
            max_results=14,
        )
        search_picks = _discover_sa_viral_search_candidates(
            yt,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            seen_vids=seen_vids,
            fire_topics=fire_topics,
            max_results=14,
        )

    merged = trending_picks + search_picks + all_wl_picks
    merged.sort(
        key=lambda c: (
            float(c.get("viral_heat") or 0.0),
            c.get("published_at") or "",
        ),
        reverse=True,
    )
    candidates.extend(merged)
    return candidates[:max_candidates]


def _pick_download_window(meta: dict[str, Any], *, req_sa_intl: bool = False) -> tuple[float, float]:
    dur = float(meta.get("duration") or 0.0)
    if dur <= 780.0:
        return 0.0, dur

    heatmap = meta.get("heatmap") or []

    def _heatmap_peak_in(s0: float, e0: float) -> float:
        best_v = 0.0
        for hrow in heatmap:
            if not isinstance(hrow, dict):
                continue
            try:
                hs = float(hrow["start_time"])
                he = float(hrow["end_time"])
                hv = float(hrow["value"])
            except (KeyError, TypeError, ValueError):
                continue
            if he >= s0 and hs <= e0 and hv > best_v:
                best_v = hv
        return best_v

    ep_tokens = {
        tok.lower()
        for tok in re.findall(r"[A-Za-z]{4,}", str(meta.get("title") or ""))
        if tok.lower() not in {"episode", "podcast", "part", "south", "africa", "with", "this", "that", "what"}
    }
    chapters = meta.get("chapters") or []
    valid_chaps: list[tuple[float, float, str]] = []
    for ch in chapters:
        if not isinstance(ch, dict):
            continue
        try:
            s = float(ch["start_time"])
            e = float(ch["end_time"])
        except (KeyError, TypeError, ValueError):
            continue
        title = str(ch.get("title") or "").strip()
        if e <= s or _NON_CONTENT_CHAP_RE.search(title) or base._is_off_niche_title(title, require_sa_for_international=req_sa_intl):
            continue
        valid_chaps.append((s, e, title))

    scored_chaps: list[tuple[float, float, float]] = []
    for idx_c, (s, e, title) in enumerate(valid_chaps):
        span = e - s
        if span < 120.0:
            continue
        end_bounded = min(e, s + 780.0)
        # Expand consecutive valid chapters up to ~13m when the hot chapter itself is concise
        if (end_bounded - s) < 360.0:
            for ns, ne, _nt in valid_chaps[idx_c + 1:]:
                if ns - end_bounded <= 30.0 and (ne - s) <= 780.0:
                    end_bounded = ne
                else:
                    if ns - end_bounded <= 30.0:
                        end_bounded = min(ne, s + 780.0)
                    break
        if (end_bounded - s) < 210.0:
            continue
        chap_words = {tok.lower() for tok in re.findall(r"[A-Za-z]{4,}", title)}
        kw_hits = len(_FIRE_CHAPTER_RE.findall(title)) + len(ep_tokens & chap_words)
        heat_val = _heatmap_peak_in(s, end_bounded)
        dur_bonus = 6.0 if (end_bounded - s) >= 300.0 else 0.0
        score = heat_val * 50.0 + kw_hits * 8.0 + dur_bonus - abs((end_bounded - s) - 620.0) * 0.01
        scored_chaps.append((score, s, end_bounded))
    if scored_chaps:
        _, s, e = max(scored_chaps, key=lambda row: row[0])
        return round(max(0.0, s), 2), round(min(dur, e), 2)

    best_point: tuple[float, float] | None = None
    for row in heatmap:
        if not isinstance(row, dict):
            continue
        try:
            st = float(row["start_time"])
            en = float(row["end_time"])
            val = float(row["value"])
        except (KeyError, TypeError, ValueError):
            continue
        mid = (st + en) / 2.0
        if 120.0 <= mid <= max(180.0, dur - 180.0):
            if best_point is None or val > best_point[0]:
                best_point = (val, mid)
    if best_point is not None:
        peak = best_point[1]
        s = max(60.0, peak - 240.0)
        e = min(dur, s + 780.0)
        if e - s < 480.0:
            s = max(0.0, e - 780.0)
        return round(s, 2), round(e, 2)

    s = min(300.0, max(0.0, dur * 0.18))
    e = min(dur, s + 780.0)
    if e - s < 360.0:
        s = max(0.0, dur - 780.0)
        e = dur
    return round(s, 2), round(e, 2)


_HOMICIDE_CONTEXT_RE = re.compile(
    r"\b(?:kill(?:ed|ing)?|shot|shoot(?:ing)?|gun(?:shot)?|dead|died|passed\s+away|rip\b|"
    r"buried|arrested|police|court|case|trial|assassinated|homicide)\b",
    re.IGNORECASE,
)
_SLUR_VARIANT_RE = re.compile(r"^(?:n[\W_*]{1,4}g+a+[hz]?|niggah?s?|nikka[sz]?)$", re.IGNORECASE)


def _sanitize_sa_transcript_words_and_text(
    words: list[dict[str, Any]],
    *,
    title_ctx: str = "",
) -> int:
    """Fix dangerous defamatory homophones ('moer him'->'murder him'), SA names, and slur variants in-place."""
    if not words:
        return 0
    ctx_low = str(title_ctx or "").casefold()
    protect_ltido = bool(re.search(r"\b(?:l[\s-]*tido|tido|nota|hip[\s-]*hop|don\s*design|read\s+the\s+room)\b", ctx_low))
    protect_ko = bool(re.search(r"\b(?:k\.?o\b|cashtime|skhanda|nota|l[\s-]*tido|don\s*design)\b", ctx_low))
    fixes = 0

    for idx, w_row in enumerate(words):
        if not isinstance(w_row, dict):
            continue
        raw_tok = str(w_row.get("word") or w_row.get("text") or "").strip()
        if not raw_tok:
            continue
        lead_p = re.match(r"^[^\w*]*", raw_tok).group(0)
        trail_p = re.search(r"[^\w*]*$", raw_tok).group(0)
        core = raw_tok[len(lead_p):len(raw_tok) - len(trail_p) if trail_p else len(raw_tok)]
        core_low = core.casefold()
        new_core = core

        if _SLUR_VARIANT_RE.match(core):
            new_core = "niggas" if core_low.endswith(("s", "z")) else "nigga"
        elif core_low in {"nagas", "naga"}:
            new_core = "ntwana"
        elif core_low in {"shabba", "mohau", "zille", "yanda", "naqueeda"}:
            new_core = core.title() if core.islower() else core
        elif re.fullmatch(r"notatzia(?:'?s)?", core_low):
            new_core = "Nota's" if core_low.endswith("s") else "Nota"
        elif re.fullmatch(r"swisso(?:'?s)?", core_low):
            new_core = "Sbusiso's" if core_low.endswith("s") else "Sbusiso"
        elif re.fullmatch(r"el[\s-]*tido", core_low):
            new_core = "L-Tido"
        elif protect_ltido and re.fullmatch(r"ntando(?:'?s)?", core_low):
            new_core = "L-Tido's" if core_low.endswith("s") else "L-Tido"
        elif protect_ko and re.fullmatch(r"kea(?:'?s)?", core_low):
            new_core = "K.O's" if core_low.endswith("s") else "K.O"
        elif re.fullmatch(r"skorp[ia]on|scorpion", core_low) and ("skorpioen" in ctx_low or "siya" in ctx_low or "nota" in ctx_low):
            new_core = "Skorpioen"
        elif core_low == "murder" and idx + 1 < len(words):
            nxt_low = re.sub(r"[^a-z]+", "", str(words[idx + 1].get("word") or words[idx + 1].get("text") or "").casefold())
            if nxt_low in {"him", "them", "you", "her"}:
                win_txt = " ".join(
                    str(words[k].get("word") or words[k].get("text") or "")
                    for k in range(max(0, idx - 12), min(len(words), idx + 13))
                )
                if not _HOMICIDE_CONTEXT_RE.search(win_txt):
                    new_core = "moer"

        if new_core != core:
            updated = f"{lead_p}{new_core}{trail_p}"
            w_row["word"] = updated
            w_row["text"] = updated
            fixes += 1
    return fixes


def _sync_and_write_transcript_json(
    src_path: Path,
    out_path: Path,
    updated_words: list[dict[str, Any]],
) -> str:
    """Persist updated words with deterministically rebuilt segments so story_first and flow_check stay 100% synced."""
    clean_words: list[dict[str, Any]] = []
    for row in updated_words:
        if not isinstance(row, dict):
            continue
        tok = str(row.get("word") or row.get("text") or "").strip()
        if not tok:
            continue
        if not re.search(r"[^\W_]", tok):
            if clean_words and tok in {".", ",", "!", "?", ";", ":"}:
                prev_tok = str(clean_words[-1].get("word") or "").strip()
                if prev_tok and not prev_tok.endswith(tok):
                    clean_words[-1]["word"] = f"{prev_tok}{tok}"
                    clean_words[-1]["text"] = clean_words[-1]["word"]
            continue
        w_copy = dict(row)
        w_copy["word"] = tok
        w_copy["text"] = tok
        clean_words.append(w_copy)

    segs_rebuilt: list[dict[str, Any]] = []
    cur_buf: list[dict[str, Any]] = []
    for idx_w, w_item in enumerate(clean_words):
        cur_buf.append(w_item)
        tok = w_item["word"]
        gap_next = 0.0
        if idx_w + 1 < len(clean_words):
            gap_next = float(clean_words[idx_w + 1].get("start", 0.0)) - float(w_item.get("end", 0.0))
        if (
            (len(cur_buf) >= 6 and tok.rstrip("\"'”’").endswith((".", "!", "?")))
            or len(cur_buf) >= 20
            or gap_next >= 1.5
            or idx_w == len(clean_words) - 1
        ):
            segs_rebuilt.append({
                "start": float(cur_buf[0].get("start", 0.0)),
                "end": float(cur_buf[-1].get("end", 0.0)),
                "text": " ".join(x["word"] for x in cur_buf),
                "words": list(cur_buf),
            })
            cur_buf = []

    raw_payload: Any = {}
    if src_path.is_file():
        try:
            raw_payload = json.loads(src_path.read_text("utf-8"))
        except Exception:
            raw_payload = {}
    if isinstance(raw_payload, dict):
        out_payload: dict[str, Any] = {
            **raw_payload,
            "words": clean_words,
            "segments": segs_rebuilt,
        }
    else:
        out_payload = {"words": clean_words, "segments": segs_rebuilt}
    out_path.write_text(json.dumps(out_payload, ensure_ascii=False), encoding="utf-8")
    return base._file_sha(out_path)


def _apply_sa_slang_proofread_and_sync(
    src_entry: dict[str, Any],
    passage: dict[str, Any],
    raw_words_all: list[dict[str, Any]],
    *,
    vid: str,
    api_key: str = "",
    gemini_fn=None,
    extra_asr_corrections: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Run SA slang proofreading on the selected passage slice and sync transcript JSON + passage fields."""
    import inspect
    from klippingsa_source_dialogue import proofread_sa_transcript_words

    p_s_pr = float(passage["start"])
    p_e_pr = float(passage["end"])
    pr_idxs = [
        idx_w for idx_w, w_obj in enumerate(raw_words_all)
        if isinstance(w_obj, dict)
        and float(w_obj.get("end", 0.0)) >= p_s_pr - 0.1
        and float(w_obj.get("start", 0.0)) <= p_e_pr + 0.1
    ]
    pr_slice = [dict(raw_words_all[idx_w]) for idx_w in pr_idxs]
    pr_title_parts = list(dict.fromkeys(
        p for p in (
            str(passage.get("video_title") or "").strip(),
            str(src_entry.get("public_title") or "").strip(),
        )
        if p
    ))
    pr_title = " | ".join(pr_title_parts)
    pr_topic = str(passage.get("topic_anchor") or passage.get("video_title") or src_entry.get("public_title") or "").strip()
    pr_kw: dict[str, Any] = {
        "title": pr_title,
        "topic": pr_topic,
        "api_key": api_key,
        "gemini_fn": gemini_fn,
    }
    if extra_asr_corrections and "extra_asr_corrections" in inspect.signature(proofread_sa_transcript_words).parameters:
        pr_kw["extra_asr_corrections"] = dict(extra_asr_corrections)
    pr_fixes = proofread_sa_transcript_words(pr_slice, **pr_kw)
    if pr_fixes > 0:
        for idx_w, fixed_w in zip(pr_idxs, pr_slice):
            tok_fixed = str(fixed_w.get("word") or fixed_w.get("text") or "").strip()
            raw_words_all[idx_w]["word"] = tok_fixed
            raw_words_all[idx_w]["text"] = tok_fixed
        src_tr = Path(src_entry["transcript_path"])
        sl_tr_path = src_tr.with_name(f"{vid}.slang_proof.json")
        sl_sha = _sync_and_write_transcript_json(src_tr, sl_tr_path, raw_words_all)
        src_entry["transcript_path"] = str(sl_tr_path)
        src_entry["transcript_sha256"] = sl_sha
        p_span_w = [
            w for w in raw_words_all
            if float(w.get("end", 0.0)) >= p_s_pr - 0.05 and float(w.get("start", 0.0)) <= p_e_pr + 0.05
        ]
        if p_span_w:
            passage["text"] = " ".join(str(x.get("word") or x.get("text") or "").strip() for x in p_span_w)
            passage["evidence_quote"] = _pick_evidence_quote(p_span_w)
    return raw_words_all, pr_fixes


_LWAZI_REF_SHA256 = "8470080705e6967d1849cb68fab295e153fce4656ef7d6cc3e7cb367331cba28"
_LWAZI_VC_MODEL: Any = None


def _locate_lwazi_conditioning_wav(storage: base._CloudStorage) -> Path | None:
    """Locate Lwazi's SHA-verified conditioning WAV across persist/data/local voice paths."""
    cands = [
        base.PERSIST_ROOT / "models" / "lwazi_desk_20261201_conditioning.wav",
        Path(storage.data_root) / "models" / "lwazi_desk_20261201_conditioning.wav",
        Path(storage.data_root) / "inputs" / "models" / "lwazi_desk_20261201_conditioning.wav",
        Path(r"D:\SA_Viral_Bot\Lwazis_Desk\voices\lwazi_desk_20261201_conditioning.wav"),
    ]
    for p in cands:
        if p.is_file() and base._file_sha(p).lower() == _LWAZI_REF_SHA256:
            return p
    return None


_SA_TTS_LEXICON: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bKlipping\s*SA\b", re.I), "Klipping S A"),
    (re.compile(r"\bSol\s+Phenduka\b", re.I), "Sol Pen-doo-kah"),
    (re.compile(r"\bNota\s+Baloyi\b", re.I), "Noh-tah Bah-loh-yee"),
    (re.compile(r"\bDlala\s+Thukzin\b", re.I), "Dlala Took-zeen"),
    (re.compile(r"\bThukzin\b", re.I), "Took-zeen"),
    (re.compile(r"\bL[\s-]+Tido\b", re.I), "El Tee-doh"),
    (re.compile(r"\bShabba\b", re.I), "Shah-bah"),
    (re.compile(r"\bTyla\b", re.I), "Tie-lah"),
    (re.compile(r"\bSy['’]Rai\b", re.I), "Sigh-Rye"),
    (re.compile(r"\bMacG\b", re.I), "Mac G"),
    (re.compile(r"\bSonwabile\b", re.I), "Son-wah-bee-leh"),
    (re.compile(r"\bMaphorisa\b", re.I), "Mah-poh-ree-sah"),
    (re.compile(r"\bPhori\b", re.I), "Poh-ree"),
    (re.compile(r"\bMzansi\b", re.I), "Em-zahn-zee"),
    (re.compile(r"\bAyanda\b", re.I), "Ah-yahn-dah"),
    (re.compile(r"\bBonita\b", re.I), "Boh-nee-tah"),
    (re.compile(r"\biPlan\b", re.I), "Ee-Plan"),
    (re.compile(r"\bZaba\b", re.I), "Zah-bah"),
    (re.compile(r"\bAmapiano\b", re.I), "Ah-mah-pee-ah-no"),
    (re.compile(r"\bNota\b", re.I), "Noh-tah"),
    (re.compile(r"\bPenuel\b", re.I), "Peh-nyoo-el"),
    (re.compile(r"\bEuphonik\b", re.I), "Yoo-fon-ik"),
    (re.compile(r"\bSomizi\b", re.I), "Soh-mee-zee"),
    (re.compile(r"\bKabza\b", re.I), "Kahb-zah"),
    (re.compile(r"\bUmlazi\b", re.I), "Oom-lah-zee"),
    (re.compile(r"\bUmbilo\b", re.I), "Oom-bee-loh"),
    (re.compile(r"\bTakkie\b", re.I), "Tah-kee"),
    (re.compile(r"\bKasi\b", re.I), "Kah-see"),
    (re.compile(r"\bSeemo\b", re.I), "See-moh"),
    (re.compile(r"\bYanda\b", re.I), "Yahn-dah"),
    (re.compile(r"\bMohau\b", re.I), "Moh-how"),
)


def _apply_sa_pronunciation_lexicon(
    text: str,
    extra_pronunciations: dict[str, str] | None = None,
) -> str:
    """Apply SA phonetic respellings (static + learned) and punctuation cleanup strictly for Lwazi TTS input."""
    spoken = str(text or "")
    if not spoken.strip():
        return ""
    spoken = spoken.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    spoken = spoken.replace("—", ", ").replace("–", ", ").replace("…", ", ")
    spoken = re.sub(r"\.{3,}", ", ", spoken)
    spoken = re.sub(r"\s+'(s|t|m|re|ve|ll|d)\b", r"'\1", spoken, flags=re.I)
    spoken = re.sub(
        r"\b(don|didn|doesn|isn|aren|wasn|weren|won|can|couldn|wouldn|shouldn|haven|hasn|hadn)\s+t\b",
        r"\1't",
        spoken,
        flags=re.I,
    )
    spoken = re.sub(r"\bA\.?I\.?\b", "A I", spoken)
    spoken = re.sub(r"\s+", " ", spoken).strip()
    if isinstance(extra_pronunciations, dict):
        for raw_term, raw_phon in sorted(
            extra_pronunciations.items(),
            key=lambda kv: len(str(kv[0] or "")),
            reverse=True,
        ):
            term_s = re.sub(r"\s+", " ", str(raw_term or "")).strip()
            phon_s = re.sub(r"\s+", " ", str(raw_phon or "")).strip()
            if not term_s or not phon_s:
                continue
            spoken = re.sub(rf"\b{re.escape(term_s)}\b", phon_s, spoken, flags=re.I)
    for pat, repl in _SA_TTS_LEXICON:
        spoken = pat.sub(repl, spoken)
    return re.sub(r"\s{2,}", " ", spoken).strip()


def _synthesize_lwazi_voice_wav(
    text_line: str,
    *,
    vid: str,
    role_tag: str,
    call_idx: int,
    nar_dir: Path,
    tmp_dir: Path,
    storage: base._CloudStorage,
    ffmpeg_bin: str = "ffmpeg",
    api_key: str = "",
    total_chars_before: int = 0,
    vc_generate_fn=None,
    extra_pronunciations: dict[str, str] | None = None,
    force_resynthesize: bool = False,
) -> tuple[Path, str, Path, str, dict[str, Any], float] | None:
    """Synthesize Lwazi's host narration via $0 Gemini/Edge guide + cached ChatterboxVC + tight pacing."""
    import asyncio
    import base64
    import uuid
    import wave

    nar_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    txt_sha = hashlib.sha256(text_line.encode("utf-8")).hexdigest()
    spoken_tts = _apply_sa_pronunciation_lexicon(text_line, extra_pronunciations=extra_pronunciations)
    spoken_sha = hashlib.sha256(spoken_tts.encode("utf-8")).hexdigest()[:8]
    wav_tag = f"{vid}_{role_tag}_{txt_sha[:10]}" if not extra_pronunciations else f"{vid}_{role_tag}_{txt_sha[:8]}_{spoken_sha[:6]}"
    wav_path = nar_dir / f"{wav_tag}.lwazi.wav"
    rec_path = wav_path.with_suffix(".receipt.json")
    if not force_resynthesize and wav_path.is_file() and rec_path.is_file():
        try:
            rec_ex = json.loads(rec_path.read_text("utf-8"))
            if (
                rec_ex.get("status") == "PASS"
                and rec_ex.get("text_sha256") == txt_sha
                and rec_ex.get("spoken_tts", spoken_tts) == spoken_tts
            ):
                dur_ex = float(rec_ex.get("duration_seconds") or 6.0)
                return wav_path, base._file_sha(wav_path), rec_path, base._file_sha(rec_path), rec_ex, dur_ex
        except Exception:
            pass

    guide_wav = tmp_dir / f"{wav_tag}.guide.wav"
    stage1_engine = ""

    # Stage 1 Tier-1: $0 Gemini 2.5 Flash Preview TTS (Orus) -> conversational Joburg cadence
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            keys = klippingsa_gemini_pool.get_api_keys(api_key)
            if keys:
                tts_prompt = (
                    "Read aloud in a warm, natural Johannesburg South African male YouTuber voice "
                    "(crisp conversational pacing, sharp investigative wit, zero robotic stiffness):\n"
                    f"{spoken_tts}"
                )
                payload = {
                    "contents": [{"parts": [{"text": tts_prompt}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Orus"}}
                        },
                    },
                }
                raw_tts, _m_tts, _k_tts = klippingsa_gemini_pool.generate_content(
                    payload,
                    models=("gemini-2.5-flash-preview-tts",),
                    primary_key=keys[0],
                    timeout=45.0,
                )
                cands_tts = (raw_tts or {}).get("candidates") or []
                for c_item in cands_tts:
                    for part in ((c_item.get("content") or {}).get("parts") or []):
                        idata = part.get("inlineData") if isinstance(part, dict) else None
                        if isinstance(idata, dict) and idata.get("data"):
                            raw_audio = base64.b64decode(idata["data"])
                            raw_guide = tmp_dir / f"{vid}_{role_tag}_{txt_sha[:10]}.gem.raw"
                            mime = str(idata.get("mimeType") or "").lower()
                            if raw_audio[:4] == b"RIFF":
                                raw_guide = raw_guide.with_suffix(".wav")
                                raw_guide.write_bytes(raw_audio)
                                cmd_g = [ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1", "-i", str(raw_guide), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(guide_wav)]
                            else:
                                sr_g = 24000
                                m_sr = re.search(r"rate=(\d+)", mime)
                                if m_sr:
                                    sr_g = int(m_sr.group(1))
                                raw_guide.write_bytes(raw_audio)
                                cmd_g = [ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1", "-f", "s16le", "-ar", str(sr_g), "-ac", "1", "-i", str(raw_guide), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(guide_wav)]
                            pg = subprocess.run(cmd_g, capture_output=True, text=True, timeout=30)
                            if pg.returncode == 0 and guide_wav.is_file() and guide_wav.stat().st_size > 1000:
                                stage1_engine = "gemini_sa_tts"
                                break
                    if stage1_engine:
                        break
        except Exception as gem_tts_exc:
            print(f"[cloud-long] gemini_sa_tts_fallback role={role_tag} err={type(gem_tts_exc).__name__}", flush=True)

    # Stage 1 Tier-2: $0 EdgeTTS fallback
    lwazi_ref = _locate_lwazi_conditioning_wav(storage) if os.environ.get("SA_BOT_KLIPPINGSA_LWAZI_VOICE", "1") == "1" else None
    if not stage1_engine:
        import edge_tts

        mp3_path = tmp_dir / f"{vid}_{role_tag}_{txt_sha[:10]}.edge.mp3"
        use_voice = "en-ZA-LeahNeural" if (lwazi_ref or vc_generate_fn is not None) else "en-ZA-LukeNeural"
        comm_kw = {"voice": use_voice, "rate": "-4%"} if use_voice == "en-ZA-LeahNeural" else {"voice": use_voice, "rate": "+10%", "pitch": "+3Hz"}

        async def _speak() -> None:
            await asyncio.wait_for(
                edge_tts.Communicate(spoken_tts, **comm_kw).save(str(mp3_path)),
                timeout=45.0,
            )

        asyncio.run(_speak())
        p_e = subprocess.run(
            [ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1", "-i", str(mp3_path), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(guide_wav)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if p_e.returncode != 0 or not guide_wav.is_file():
            return None
        stage1_engine = "EdgeTTS"

    # Stage 2: $0 Lwazi Voice Conversion via singleton ChatterboxVC (if ref WAV present)
    pre_trim_wav = guide_wav
    final_engine = stage1_engine
    ref_sha_used = ""
    if (lwazi_ref is not None or vc_generate_fn is not None) and (vc_generate_fn is not None or not os.environ.get("PYTEST_CURRENT_TEST")):
        vc_wav = tmp_dir / f"{vid}_{role_tag}_{txt_sha[:10]}.vc.wav"
        try:
            if vc_generate_fn is not None:
                ok_vc = bool(vc_generate_fn(guide_wav, lwazi_ref, vc_wav))
            else:
                global _LWAZI_VC_MODEL
                from chatterbox.vc import ChatterboxVC
                import torchaudio as _ta

                if _LWAZI_VC_MODEL is None:
                    _LWAZI_VC_MODEL = ChatterboxVC.from_pretrained(device="cpu")
                wav_tensor = _LWAZI_VC_MODEL.generate(audio=str(guide_wav), target_voice_path=str(lwazi_ref))
                _ta.save(str(vc_wav), wav_tensor.detach().cpu(), int(getattr(_LWAZI_VC_MODEL, "sr", 24000)))
                ok_vc = vc_wav.is_file() and vc_wav.stat().st_size > 1000
            if ok_vc and vc_wav.is_file():
                pre_trim_wav = vc_wav
                final_engine = "lwazi_vc"
                ref_sha_used = _LWAZI_REF_SHA256
        except Exception as vc_exc:
            print(f"[cloud-long] lwazi_vc_fallback role={role_tag} err={type(vc_exc).__name__}", flush=True)

    # Stage 3: Lwazi Pacing & Glue (tight silence trim + 60ms lead + 0.20s tail + -14 LUFS 24kHz mono WAV)
    af_glue = (
        "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-42dB:"
        "stop_periods=-1:stop_duration=0.14:stop_threshold=-42dB,"
        "adelay=60|60,apad=pad_dur=0.20,loudnorm=I=-14:TP=-1.5:LRA=11"
    )
    p_fin = subprocess.run(
        [
            ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1",
            "-i", str(pre_trim_wav), "-af", af_glue,
            "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(wav_path),
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    if p_fin.returncode != 0 or not wav_path.is_file():
        return None
    with wave.open(str(wav_path), "rb") as wf:
        sr = int(wf.getframerate())
        ch = int(wf.getnchannels())
        dur_s = float(wf.getnframes()) / max(1.0, float(sr))
    if sr != 24000 or ch != 1 or dur_s <= 0.4:
        return None
    wav_sha = base._file_sha(wav_path)
    total_chars_now = total_chars_before + len(text_line)
    if final_engine == "EdgeTTS":
        receipt: dict[str, Any] = {
            "schema": "klippingsa.narration.v1",
            "status": "PASS",
            "engine": "EdgeTTS",
            "provider": "edge_tts",
            "region": "global",
            "voice": "en-ZA-LeahNeural" if (lwazi_ref or vc_generate_fn is not None) else "en-ZA-LukeNeural",
            "text_sha256": txt_sha,
            "source_text_sha256": txt_sha,
            "spoken_tts": spoken_tts,
            "wav_sha256": wav_sha,
            "output_sha256": wav_sha,
            "output_path": str(wav_path),
            "network_call_performed": True,
            "paid_api_calls": False,
            "free_tier_authorization_source": "legacy_free_edge_service",
            "edge_request_id": uuid.uuid4().hex,
            "sample_rate": 24000,
            "channels": 1,
            "duration_seconds": round(dur_s, 4),
            "quota": {"max_chars_per_run": 5000, "chars_used": total_chars_now, "calls_used": call_idx},
        }
    else:
        receipt = {
            "schema": "klippingsa.narration.v1",
            "status": "PASS",
            "engine": final_engine,
            "provider": final_engine,
            "voice": "lwazi" if final_engine == "lwazi_vc" else "Orus",
            "text_sha256": txt_sha,
            "source_text_sha256": txt_sha,
            "spoken_tts": spoken_tts,
            "wav_sha256": wav_sha,
            "output_sha256": wav_sha,
            "output_path": str(wav_path),
            **({"reference_sha256": ref_sha_used} if ref_sha_used else {}),
            "paid_api_calls": False,
            "sample_rate": 24000,
            "channels": 1,
            "duration_seconds": round(dur_s, 4),
        }
    rec_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(f"[cloud-long] lwazi_tts_ok role={role_tag} stage1={stage1_engine} final={final_engine} dur={dur_s:.2f}s", flush=True)
    return wav_path, wav_sha, rec_path, base._file_sha(rec_path), receipt, dur_s


def _synthesize_edge_commentary_bridge_pair(
    *,
    vid: str,
    publisher: str,
    topic_anchor: str,
    passage_start: float,
    passage_end: float,
    raw_words_all: list[dict[str, Any]],
    storage: base._CloudStorage,
    ffmpeg_bin: str = "ffmpeg",
) -> list[dict[str, Any]]:
    """Synthesize $0 EdgeTTS en-ZA-LukeNeural intro + closing verdict commentary bridges for single_clip."""
    if os.environ.get("SA_BOT_KLIPPINGSA_SINGLE_CLIP_BRIDGE", "1") != "1":
        return []
    import asyncio
    import uuid
    import wave

    try:
        import edge_tts
    except Exception:
        return []

    clean_topic = re.sub(r"\s+", " ", str(topic_anchor or "this debate")).strip(" .!?:;\"'")[:64]
    clean_pub = re.sub(r"\s+", " ", str(publisher or "South African podcast")).strip()[:36]
    specs = [
        (
            "intro",
            "context",
            f"On {clean_pub}, things heat up around {clean_topic}. Watch how the claims unfold.",
        ),
        (
            "verdict",
            "resolution",
            f"That wraps the {clean_topic} clash on {clean_pub}. Drop your verdict in the comments.",
        ),
    ]

    from klippingsa_source_dialogue import apply_sa_tts_pronunciation

    nar_dir = storage.output("audio/narration")
    nar_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = storage.temp_dir
    tmp_dir.mkdir(parents=True, exist_ok=True)

    built_segments: list[dict[str, Any]] = []
    total_chars = 0
    for call_idx, (role_tag, beat_t, text_line) in enumerate(specs, start=1):
        txt_sha = hashlib.sha256(text_line.encode("utf-8")).hexdigest()
        wav_path = nar_dir / f"{vid}_{role_tag}_{txt_sha[:10]}.edge.wav"
        rec_path = wav_path.with_suffix(".receipt.json")
        mp3_path = tmp_dir / f"{vid}_{role_tag}_{txt_sha[:10]}.edge.mp3"
        spoken_tts = apply_sa_tts_pronunciation(text_line)
        try:
            if not wav_path.is_file() or not rec_path.is_file():
                async def _speak() -> None:
                    await asyncio.wait_for(
                        edge_tts.Communicate(spoken_tts, voice="en-ZA-LukeNeural", rate="+10%", pitch="+3Hz").save(str(mp3_path)),
                        timeout=45.0,
                    )

                asyncio.run(_speak())
                proc = subprocess.run(
                    [
                        ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-threads", "1",
                        "-i", str(mp3_path), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le",
                        str(wav_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if proc.returncode != 0 or not wav_path.is_file():
                    return []
                with wave.open(str(wav_path), "rb") as wf:
                    sr = int(wf.getframerate())
                    ch = int(wf.getnchannels())
                    dur_s = float(wf.getnframes()) / max(1.0, float(sr))
                if sr != 24000 or ch != 1 or dur_s <= 0.4:
                    return []
                wav_sha = base._file_sha(wav_path)
                total_chars += len(text_line)
                receipt = {
                    "schema": "klippingsa.narration.v1",
                    "status": "PASS",
                    "engine": "EdgeTTS",
                    "provider": "edge_tts",
                    "region": "global",
                    "voice": "en-ZA-LukeNeural",
                    "text_sha256": txt_sha,
                    "source_text_sha256": txt_sha,
                    "wav_sha256": wav_sha,
                    "output_sha256": wav_sha,
                    "output_path": str(wav_path),
                    "network_call_performed": True,
                    "paid_api_calls": False,
                    "free_tier_authorization_source": "legacy_free_edge_service",
                    "edge_request_id": uuid.uuid4().hex,
                    "sample_rate": 24000,
                    "channels": 1,
                    "duration_seconds": round(dur_s, 4),
                    "quota": {
                        "max_chars_per_run": 5000,
                        "chars_used": total_chars,
                        "calls_used": call_idx,
                    },
                }
                rec_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
            else:
                receipt = json.loads(rec_path.read_text("utf-8"))
                dur_s = float(receipt.get("duration_seconds") or 4.5)
                wav_sha = base._file_sha(wav_path)
                total_chars += len(text_line)
        except Exception as exc:
            print(f"[cloud-long] edge_bridge_skip role={role_tag} err={type(exc).__name__}", flush=True)
            return []

        span_need = max(6.5, dur_s + 1.2)
        if role_tag == "intro":
            # Prefer unused establishing B-roll right before passage_start so zero body speech repeats
            cand_s = max(0.0, float(passage_start) - span_need)
            cand_e = float(passage_start)
            if cand_e - cand_s < dur_s + 0.35:
                cand_s = float(passage_start)
                cand_e = min(float(passage_end) - 20.0, cand_s + span_need)
        else:
            cand_s = max(float(passage_start) + 20.0, float(passage_end) - span_need)
            cand_e = float(passage_end)

        from cut_scorer import is_inside_word

        win_words = [
            w for w in raw_words_all
            if float(w.get("start", 0.0)) >= cand_s and float(w.get("end", 0.0)) <= cand_e
            and str(w.get("word") or "").strip()
        ]
        if len(win_words) < 4:
            cand_s = float(passage_start) if role_tag == "intro" else max(float(passage_start), float(passage_end) - 12.0)
            cand_e = min(float(passage_end), cand_s + 12.0) if role_tag == "intro" else float(passage_end)
            win_words = [
                w for w in raw_words_all
                if float(w.get("start", 0.0)) >= cand_s and float(w.get("end", 0.0)) <= cand_e
                and str(w.get("word") or "").strip()
            ]
        if len(win_words) < 4:
            win_words = [
                w for w in raw_words_all
                if float(w.get("end", 0.0)) > cand_s + 0.05 and float(w.get("start", 0.0)) < cand_e - 0.05
                and str(w.get("word") or "").strip()
            ]
        if len(win_words) < 4:
            return []
        cand_s = round(min(cand_s, float(win_words[0]["start"])), 3)
        cand_e = round(max(cand_e, float(win_words[-1]["end"])), 3)
        # Snap away any word straddling [cand_s, cand_e] so story_first/flow_check never hit CUT_INSIDE_WORD or GROUNDING_WINDOW_EXCLUDES_WORD
        for _ in range(3):
            straddlers_s = [w for w in raw_words_all if float(w.get("start", 0.0)) < cand_s < float(w.get("end", 0.0))]
            straddlers_e = [w for w in raw_words_all if float(w.get("start", 0.0)) < cand_e < float(w.get("end", 0.0))]
            if not straddlers_s and not straddlers_e and not is_inside_word(cand_s, raw_words_all) and not is_inside_word(cand_e, raw_words_all):
                break
            if straddlers_s:
                cand_s = round(min(cand_s, min(float(w["start"]) for w in straddlers_s)), 3)
            if straddlers_e:
                cand_e = round(max(cand_e, max(float(w["end"]) for w in straddlers_e)), 3)
        win_words = [
            w for w in raw_words_all
            if float(w.get("end", 0.0)) > float(w.get("start", 0.0))
            and float(w.get("end", 0.0)) > cand_s and float(w.get("start", 0.0)) < cand_e
            and str(w.get("word") or "").strip()
        ]
        if (
            len(win_words) < 4
            or cand_s > float(win_words[0]["start"]) + 0.001
            or cand_e < float(win_words[-1]["end"]) - 0.001
        ):
            return []
        ev_quote = _pick_evidence_quote(win_words)
        if not ev_quote or (cand_e - cand_s) < dur_s + 0.2:
            return []

        ev_id = f"{vid}-bridge-{role_tag}"
        built_segments.append({
            "id": ev_id,
            "source_id": vid,
            "beat_type": beat_t,
            "source_start": round(cand_s, 3),
            "source_end": round(cand_e, 3),
            "sentence_start": round(cand_s, 3),
            "sentence_end": round(cand_e, 3),
            "evidence_ids": [ev_id],
            "text": text_line,
            "evidence_quote": ev_quote,
            "quote_verified": True,
            "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
            "quote_audio_verified": False,
            "evidence_attribution": clean_pub,
            "published": "",
            "narration_path": str(wav_path),
            "narration_sha256": wav_sha,
            "narration_text": text_line,
            "narration_text_sha256": txt_sha,
            "narration_engine": "EdgeTTS",
            "narration_voice": "en-ZA-LukeNeural",
            "narration_receipt_path": str(rec_path),
            "narration_receipt_sha256": base._file_sha(rec_path),
        })
    return built_segments if len(built_segments) == 2 else []


def _split_passage_into_three_acts(
    raw_words_all: list[dict[str, Any]],
    passage_start: float,
    passage_end: float,
    *,
    total_min_s: float = 165.0,
    total_max_s: float = 240.0,
    act_min_s: float = 45.0,
    act_max_s: float = 80.0,
) -> list[dict[str, Any]]:
    """Split a long passage into 3 complete-sentence acts (45-80s each, 165-240s total, >=0.25s breath)."""
    from cut_scorer import is_inside_word

    pass_words = [
        w for w in raw_words_all
        if float(w.get("end", 0.0)) > float(w.get("start", 0.0))
        and float(w.get("start", 0.0)) >= passage_start - 0.05
        and float(w.get("end", 0.0)) <= passage_end + 0.05
        and str(w.get("word") or w.get("text") or "").strip()
    ]
    if not pass_words:
        return []
    sents = _sentence_spans(pass_words)
    if len(sents) < 6:
        return []

    def _next_word_gap(sent_row: dict[str, Any]) -> float:
        we = float(sent_row["end"])
        nxt = [float(w["start"]) for w in raw_words_all if float(w.get("start", 0.0)) >= we - 0.001]
        return (min(nxt) - we) if nxt else 0.50

    def _is_terminal_sent(sent_row: dict[str, Any]) -> bool:
        stxt = str(sent_row.get("text") or "").strip().rstrip("\"'”’")
        return stxt.endswith((".", "!", "?"))

    def _ends_dangling_tok(sent_row: dict[str, Any]) -> bool:
        toks = re.findall(r"[a-z0-9']+", str(sent_row.get("text") or "").lower())
        return bool(toks) and toks[-1] in _DANGLING_CARD_ENDINGS

    def _pick_end_idx(start_idx: int, target_dur: float, min_d: float, max_d: float, max_allowed_idx: int) -> int | None:
        s0 = float(sents[start_idx]["start"])
        cands: list[tuple[tuple[int, int, float], int]] = []
        for idx_j in range(start_idx + 1, min(len(sents), max_allowed_idx + 1)):
            e0 = float(sents[idx_j]["end"])
            dur = e0 - s0
            if not (min_d <= dur <= max_d):
                continue
            if is_inside_word(s0, raw_words_all) or is_inside_word(e0, raw_words_all):
                continue
            # Require strict terminal sentence punctuation (. ! ?) so hosts are never cut mid-sentence
            if not _is_terminal_sent(sents[idx_j]):
                continue
            gap = _next_word_gap(sents[idx_j])
            if gap < 0.08:
                continue
            breath_rank = 2 if gap >= 0.25 else (1 if gap >= 0.15 else 0)
            cands.append(((breath_rank, 1 if not _ends_dangling_tok(sents[idx_j]) else 0, -abs(dur - target_dur)), idx_j))
        if not cands:
            return None
        return max(cands, key=lambda item: item[0])[1]

    def _snap_outside_word(t_val: float, *, forward: bool) -> float:
        cur = round(float(t_val), 3)
        if not is_inside_word(cur, raw_words_all):
            return cur
        overlaps = [
            w for w in raw_words_all
            if float(w.get("start", 0.0)) < cur < float(w.get("end", 0.0))
        ]
        if not overlaps:
            return cur
        return round(
            max(float(w["end"]) for w in overlaps) + 0.015 if forward else min(float(w["start"]) for w in overlaps) - 0.015,
            3,
        )

    def _build_act(act_num: int, si: int, ei: int) -> dict[str, Any]:
        act_w = [w for s in sents[si : ei + 1] for w in (s.get("words") or [])]
        a_s = _snap_outside_word(float(act_w[0]["start"]) if act_w else float(sents[si]["start"]), forward=True)
        a_e = _snap_outside_word(float(act_w[-1]["end"]) if act_w else float(sents[ei]["end"]), forward=False)
        # Preserve natural trailing silence (>=0.15s preferred, up to 0.25s) cleanly before next word
        gap_after = _next_word_gap(sents[ei])
        if gap_after >= 0.15:
            want_pad = min(0.25, max(0.15 if gap_after >= 0.19 else 0.08, gap_after - 0.04))
            pad_e = round(a_e + want_pad, 3)
            if not is_inside_word(pad_e, raw_words_all):
                a_e = pad_e
        act_text = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in act_w)
        return {
            "act_idx": act_num,
            "start": a_s,
            "end": a_e,
            "duration": round(max(0.5, a_e - a_s), 3),
            "text": act_text,
            "words": act_w,
            "evidence_quote": _pick_evidence_quote(act_w),
        }

    total_span = float(sents[-1]["end"]) - float(sents[0]["start"])
    if total_span >= total_min_s:
        target_total = min(total_max_s, max(total_min_s, min(215.0, total_span * 0.78)))
        per_act_t = max(act_min_s + 5.0, min(act_max_s - 5.0, target_total / 3.0))
        i1 = 0
        while i1 < len(sents) - 6 and is_inside_word(float(sents[i1]["start"]), raw_words_all):
            i1 += 1
        j1 = _pick_end_idx(i1, per_act_t, act_min_s, act_max_s, len(sents) - 5)
        if j1 is not None:
            i2 = j1 + 1
            while i2 < len(sents) - 4 and is_inside_word(float(sents[i2]["start"]), raw_words_all):
                i2 += 1
            j2 = _pick_end_idx(i2, per_act_t, act_min_s, act_max_s, len(sents) - 3)
            if j2 is not None:
                i3 = j2 + 1
                while i3 < len(sents) - 2 and is_inside_word(float(sents[i3]["start"]), raw_words_all):
                    i3 += 1
                rem_budget = max(act_min_s, min(act_max_s, total_max_s - (float(sents[j1]["end"]) - float(sents[i1]["start"])) - (float(sents[j2]["end"]) - float(sents[i2]["start"]))))
                min_a3 = max(act_min_s, total_min_s - (float(sents[j1]["end"]) - float(sents[i1]["start"])) - (float(sents[j2]["end"]) - float(sents[i2]["start"])))
                if min_a3 <= rem_budget:
                    j3 = _pick_end_idx(i3, min(rem_budget, per_act_t), min_a3, rem_budget, len(sents) - 1)
                    if j3 is not None:
                        acts = [_build_act(1, i1, j1), _build_act(2, i2, j2), _build_act(3, i3, j3)]
                        tot_d = sum(a["duration"] for a in acts)
                        if (total_min_s - 2.0) <= tot_d <= (total_max_s + 3.0):
                            return acts

    # Shorter-clip clean single-act fallback ending on terminal punctuation + breath
    j_single = _pick_end_idx(0, min(140.0, total_span), min(45.0, total_span * 0.65), min(195.0, total_span + 1.0), len(sents) - 1)
    if j_single is not None:
        return [_build_act(1, 0, j_single)]
    return []


def _generate_four_bridge_scripts_and_tone(
    acts: list[dict[str, Any]],
    *,
    publisher: str,
    source_title: str,
    topic_anchor: str,
    video_title: str,
    api_key: str = "",
    gemini_fn=None,
    investigative_dossier: dict[str, Any] | None = None,
    learned_rules: list[str] | None = None,
) -> dict[str, Any]:
    """Generate 4 tone-accurate investigative Lwazi commentary bridges + accurate title + chapter labels in 1 Gemini JSON call."""
    clean_pub = re.sub(r"\s+", " ", str(publisher or "this podcast")).strip()[:40]
    clean_topic = re.sub(r"\s+", " ", str(topic_anchor or video_title or "this story")).strip(" .!?:;\"'")[:68]
    acts_text_all = " ".join(str(a.get("text") or "") for a in acts).casefold()
    conflict_hits = sum(
        1 for kw in ("exposed", "lied", "liar", "clash", "beef", "accuse", "attack", "fraud", "scam", "lawsuit", "fight")
        if kw in acts_text_all
    )
    music_hits = sum(
        1 for kw in ("song", "track", "album", "beat", "producer", "studio", "amapiano", "record", "feat", "verse", "vocal")
        if kw in acts_text_all or kw in str(source_title or "").casefold()
    )
    default_tone = "clash" if conflict_hits >= 2 else ("music_breakdown" if music_hits >= 2 else "inside_story")

    if len(acts) >= 3:
        act_snips = "\n\n".join(
            f"ACT {a['act_idx']} ({a['duration']:.0f}s):\n{str(a['text'])[:1500]}"
            for a in acts[:3]
        )
        dossier_lines: list[str] = []
        if isinstance(investigative_dossier, dict):
            for ang in (investigative_dossier.get("angles") or [])[:4]:
                if isinstance(ang, dict):
                    dossier_lines.append(
                        f"- ANGLE ({ang.get('angle_type', 'backstory').upper()}): target={ang.get('target_person')} | "
                        f"claim={ang.get('claim_in_clip')} | Q={ang.get('question')} | lore={ang.get('lore_caption') or ''}"
                    )
            for vc in (investigative_dossier.get("verified_clips") or [])[:4]:
                if isinstance(vc, dict):
                    dossier_lines.append(
                        f"- VERIFIED FLASHBACK CLIP ({vc.get('platform')} / {vc.get('angle_type') or 'receipt'}): "
                        f"{vc.get('label')} — \"{vc.get('source_title')}\" ({vc.get('reason')})"
                    )
            for tw in (investigative_dossier.get("verified_tweets") or [])[:4]:
                if isinstance(tw, dict):
                    dossier_lines.append(f"- VERIFIED X/SOCIAL POST ({tw.get('author')}): \"{tw.get('text')}\"")
            for ns in (investigative_dossier.get("news_snippets") or [])[:4]:
                if isinstance(ns, dict):
                    dossier_lines.append(f"- SA PRESS ({ns.get('source')}): {ns.get('title')} — {ns.get('snippet')}")
        dossier_block = (
            "\n\nINVESTIGATIVE DOSSIER (verified receipts, lore origin clips & press findings — CONNECT THE DOTS in Lwazi's scripts!):\n"
            + "\n".join(dossier_lines)
            + "\n"
            if dossier_lines
            else "\n"
        )
        learned_block = (
            "\n\nLEARNED EDITORIAL RULES (from prior watchdog & viewer critiques — MUST FOLLOW):\n"
            + "\n".join(f"- {str(r).strip()}" for r in (learned_rules or [])[:8] if str(r or "").strip())
            + "\n"
            if learned_rules
            else ""
        )
        prompt = (
            "You are Lwazi, the sharp, conversational Johannesburg South African entertainment journalist & investigative host of KlippingSA.\n"
            f"Source Show: {clean_pub}\nSource Title: {str(source_title or '')[:120]}\n"
            f"Current Working Title: {str(video_title or '')[:100]}\nTopic Anchor: {clean_topic}\n\n"
            "Write a cohesive 3-act investigative breakdown package in ONE JSON response grounded strictly in the 3 acts and Investigative Dossier below:\n"
            "1) tone_profile: choose EXACTLY one of 'inside_story', 'music_breakdown', 'debate', or 'clash'.\n"
            "   STRICT TONE ACCURACY: NEVER label a respectful studio story or music breakdown as 'clash' or 'EXPOSES' when the speaker is complimentary!\n"
            "2) tone_accurate_title: sharp third-person KlippingSA title (<= 74 chars, NO #Shorts, NO '| ShowName' suffix). "
            "Match actual tone (e.g. if complimentary music story: `Zaba Opens Up On Dlala Thukzin's Hit 'iPlan'`, NEVER fake 'EXPOSES'!).\n"
            "3) chapter_titles: array of 3 sharp, investigative chapter titles (3-6 words each) tied to specific people, contradictions, or lore moments in Act 1, Act 2, and Act 3 (NEVER generic 'Inside The Story' or 'The Closing Takeaway').\n"
            "4) bridges: array of EXACTLY 4 Lwazi commentary bridge objects in order: role='intro', role='mid1', role='mid2', role='verdict'.\n"
            "   - Each bridge MUST have card_heading (2-5 uppercase words, <= 30 chars) AND script (20-30 spoken words = ~8-12s read time).\n"
            "   - INVESTIGATIVE JOURNALISM MANDATE: Do NOT write passive clip summaries! Expose contradictions, investigate WHY the breakup/drama happened, "
            "and explicitly tie verified lore callbacks/receipts/tweets from the Investigative Dossier straight into Lwazi's narration (e.g., calling back a past 'Rizz Master' clip or X post).\n"
            "   - STRICTLY BANNED robotic phrasing: NEVER write 'Notice how the key claims around...', 'Analysts break down the danger of...', "
            "'The guy makes it clear...', 'LOVE RELATIONSHIPS ARE TOUGH', 'That wraps the...', or 'weigh both sides'. Sound like Lwazi talking straight to SA YouTube viewers!\n\n"
            + act_snips
            + dossier_block
            + learned_block
        )
        schema = {
            "type": "object",
            "properties": {
                "tone_profile": {"type": "string"},
                "tone_accurate_title": {"type": "string"},
                "chapter_titles": {"type": "array", "items": {"type": "string"}},
                "bridges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "role": {"type": "string"},
                            "card_heading": {"type": "string"},
                            "script": {"type": "string"},
                        },
                        "required": ["role", "card_heading", "script"],
                    },
                },
            },
            "required": ["tone_profile", "tone_accurate_title", "chapter_titles", "bridges"],
        }
        parsed: dict[str, Any] = {}
        try:
            if gemini_fn is not None:
                parsed = gemini_fn(prompt, schema) or {}
            elif not os.environ.get("PYTEST_CURRENT_TEST"):
                keys = klippingsa_gemini_pool.get_api_keys(api_key)
                if keys:
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "temperature": 0.2,
                            "maxOutputTokens": 2048,
                            "responseMimeType": "application/json",
                            "responseJsonSchema": schema,
                            "thinkingConfig": {"thinkingLevel": "LOW"},
                        },
                    }
                    raw, _m, _k = klippingsa_gemini_pool.generate_content(payload, primary_key=keys[0], timeout=45.0)
                    txt = klippingsa_gemini_pool.extract_text(raw)
                    parsed = json.loads(txt) if txt else {}
        except Exception:
            parsed = {}

        if isinstance(parsed, dict):
            raw_tone = str(parsed.get("tone_profile") or "").strip().lower()
            tone = raw_tone if raw_tone in {"inside_story", "music_breakdown", "debate", "clash"} else default_tone
            raw_bridges = parsed.get("bridges") or []
            by_role = {
                str(b.get("role") or "").strip().lower(): b
                for b in raw_bridges
                if isinstance(b, dict) and str(b.get("script") or "").strip()
            }
            if all(r in by_role for r in ("intro", "mid1", "mid2", "verdict")):
                ttl_cand = _sanitize_long_title(
                    str(parsed.get("tone_accurate_title") or video_title),
                    publisher=clean_pub,
                    topic_anchor=clean_topic,
                )
                ch_raw = [re.sub(r"\s+", " ", str(c or "")).strip()[:44] for c in (parsed.get("chapter_titles") or [])]
                ch_titles = [
                    ch_raw[i] if i < len(ch_raw) and ch_raw[i] else f"Act {i + 1}: {clean_topic[:28]}"
                    for i in range(3)
                ]
                _banned_bridge_re = re.compile(
                    r"\b(?:"
                    r"the\s+guy\s+makes\s+it\s+clear|"
                    r"true\s+feelings|"
                    r"do\s+not\s+just\s+vanish\s+overnight|"
                    r"vanish\s+overnight|"
                    r"love\s+relationships?\s+are\s+tough|"
                    r"notice\s+how\s+the\s+key\s+claims|"
                    r"analysts\s+break\s+down|"
                    r"weigh\s+both\s+sides|"
                    r"that\s+wraps\s+the"
                    r")\b",
                    re.I,
                )
                bridges_clean = []
                for role_k, beat_t in (("intro", "context"), ("mid1", "escalation"), ("mid2", "escalation"), ("verdict", "resolution")):
                    row_b = by_role[role_k]
                    sc = re.sub(r"\s+", " ", str(row_b.get("script") or "")).strip()
                    hd = re.sub(r"\s+", " ", str(row_b.get("card_heading") or role_k.upper())).strip().upper()[:30]
                    if 8 <= len(sc.split()) <= 40 and not _banned_bridge_re.search(sc):
                        bridges_clean.append({"role": role_k, "beat_type": beat_t, "card_heading": hd, "script": sc})
                if len(bridges_clean) == 4:
                    return {
                        "tone_profile": tone,
                        "tone_accurate_title": ttl_cand or video_title,
                        "chapter_titles": ch_titles,
                        "bridges": bridges_clean,
                    }

    # Deterministic tone-accurate fallback (never invents fake 'clash' when story is complimentary)
    safe_title = str(video_title or "").strip()
    if default_tone in {"inside_story", "music_breakdown"} and re.search(r"\b(?:exposes?|clash(?:es)?|destroys?|attacks?)\b", safe_title, re.I):
        safe_title = re.sub(r"\b(?:EXPOSES|exposes)\b", "Opens Up On", safe_title)
        safe_title = re.sub(r"\b(?:CLASHES\s+WITH|CLASH)\b", "Speaks On", safe_title, flags=re.I)
    inv_ang0 = (investigative_dossier.get("angles") or [{}])[0] if isinstance(investigative_dossier, dict) else {}
    inv_q0 = str(inv_ang0.get("question") or "").strip() if isinstance(inv_ang0, dict) else ""
    inv_lore0 = str(inv_ang0.get("lore_caption") or "").strip() if isinstance(inv_ang0, dict) else ""
    if default_tone == "music_breakdown":
        fb_bridges = [
            {"role": "intro", "beat_type": "context", "card_heading": "STUDIO BREAKDOWN", "script": f"Here is the real studio backstory behind {clean_topic} on {clean_pub} — listen closely to how this moment actually started."},
            {"role": "mid1", "beat_type": "escalation", "card_heading": "BEHIND THE RECORD", "script": f"That opening detail changes how you hear the record — up next, hear how the beat and vocals actually locked in."},
            {"role": "mid2", "beat_type": "escalation", "card_heading": "KEY PRODUCTION DETAIL", "script": f"Right here is the turning point where a rough studio idea turns into a proper South African anthem on {clean_pub}."},
            {"role": "verdict", "beat_type": "resolution", "card_heading": "FINAL VERDICT", "script": f"Hearing the full creative process behind {clean_topic} puts everything in perspective — what moment stood out most to you?"},
        ]
    elif default_tone == "inside_story":
        mid1_script = (
            f"Wait until you hear what comes next — {inv_q0}"
            if inv_q0
            else f"Wait until you hear what comes next — chapter two brings out the real context everyone missed around {clean_topic}."
        )
        mid2_script = (
            f"Hold that thought against {inv_lore0} — listen to how the timeline shifts in these closing remarks on {clean_pub}."
            if inv_lore0
            else f"Catch the shift in tone right here — these closing remarks tie the entire conversation on {clean_pub} together."
        )
        fb_bridges = [
            {"role": "intro", "beat_type": "context", "card_heading": "THE REAL TIMELINE", "script": f"Everyone has an opinion on {clean_topic}, so let's play back the exact timeline straight from {clean_pub}."},
            {"role": "mid1", "beat_type": "escalation", "card_heading": "UNANSWERED QUESTION", "script": mid1_script},
            {"role": "mid2", "beat_type": "escalation", "card_heading": "RECEIPTS CHECK", "script": mid2_script},
            {"role": "verdict", "beat_type": "resolution", "card_heading": "THE VERDICT", "script": f"Once you hear all three parts of {clean_topic}, it hits differently — do you back how this played out?"},
        ]
    else:
        fb_bridges = [
            {"role": "intro", "beat_type": "context", "card_heading": "SETTING THE STAGE", "script": f"Tension is already building on {clean_pub} over {clean_topic} — listen carefully to this opening claim before judging."},
            {"role": "mid1", "beat_type": "escalation", "card_heading": "THE COUNTERCLAIM", "script": inv_q0 or "Hold on to that opening claim, because chapter two brings sharp pushback and new details that complicate the story."},
            {"role": "mid2", "beat_type": "escalation", "card_heading": "THE RECEIPTS TEST", "script": f"Now watch this decisive exchange on {clean_pub} and test whether the timeline and receipts actually add up."},
            {"role": "verdict", "beat_type": "resolution", "card_heading": "YOUR VERDICT", "script": f"You just heard both sides on {clean_topic} — who actually made the stronger case here? Tell us in the comments."},
        ]
    return {
        "tone_profile": default_tone,
        "tone_accurate_title": safe_title or video_title,
        "chapter_titles": [
            f"1. {clean_topic[:28]}: The Claim",
            f"2. {(inv_lore0 or clean_topic)[:28]} Check",
            f"3. The Unanswered Question",
        ],
        "bridges": fb_bridges,
    }


def _assign_split_act_thumbnail_frames(
    act_rows: list[dict[str, Any]],
    *,
    primary_t: float | None,
    alt_t: float | None = None,
) -> list[dict[str, Any]]:
    """Attach primary/alt thumbnail timestamps ONLY to the act cut containing them."""
    if not act_rows:
        return act_rows
    bounds = [
        (float(r.get("source_start", 0.0)), float(r.get("source_end", 0.0)))
        for r in act_rows
    ]

    def _place(t_val: float | None, field: str) -> None:
        if t_val is None:
            return
        try:
            tf = float(t_val)
        except (TypeError, ValueError):
            return
        for row, (s_t, e_t) in zip(act_rows, bounds):
            if s_t <= tf < e_t:
                row[field] = round(tf, 3)
                return
        best_idx = min(
            range(len(bounds)),
            key=lambda idx: min(abs(tf - bounds[idx][0]), abs(tf - bounds[idx][1])),
        )
        bs, be = bounds[best_idx]
        if be > bs + 0.2:
            margin = min(0.5, max(0.05, (be - bs) * 0.15))
            clamped = min(be - margin, max(bs + margin, tf))
            if bs <= clamped < be:
                act_rows[best_idx][field] = round(clamped, 3)

    _place(primary_t, "thumbnail_frame_seconds")
    _place(alt_t, "thumbnail_alt_frame_seconds")
    return act_rows


_DANGLING_CARD_ENDINGS = frozenset({
    "and", "or", "but", "nor", "so", "yet", "to", "for", "of", "the", "a", "an",
    "with", "in", "on", "at", "by", "from", "as", "into", "about", "over", "under",
    "after", "before", "during", "while", "when", "where", "why", "how", "that",
    "which", "who", "whom", "whose", "this", "these", "those", "my", "your", "his",
    "her", "their", "our", "its", "is", "are", "was", "were", "be", "been", "being",
    "has", "have", "had", "do", "does", "did", "can", "could", "will", "would",
    "should", "may", "might", "must", "not", "just", "very", "more", "most",
    "even", "still", "also",
})


def _trim_clean_clause(raw_text: str, max_chars: int, *, ensure_terminal: bool = False) -> str:
    """Trim text within max_chars at a complete sentence or non-dangling clause boundary."""
    clean = re.sub(r"\s+", " ", str(raw_text or "")).strip()
    if not clean:
        return ""

    def _strip_dangling(txt: str) -> str:
        toks = txt.rstrip(" ,;:-—–").split()
        while len(toks) > 2 and toks[-1].casefold().rstrip(".,;:?!\"'”’") in _DANGLING_CARD_ENDINGS:
            toks.pop()
        out = " ".join(toks).rstrip(" ,;:-—–")
        if ensure_terminal and out and not out.endswith((".", "!", "?")):
            out = f"{out}."
        return out

    if len(clean) <= max_chars:
        if ensure_terminal and not clean.endswith((".", "!", "?")):
            return _strip_dangling(clean)
        last_tok = clean.split()[-1].casefold().rstrip(".,;:?!\"'”’") if clean.split() else ""
        if last_tok in _DANGLING_CARD_ENDINGS and not clean.endswith((".", "!", "?")):
            return _strip_dangling(clean)
        return clean

    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    acc = ""
    for sent in sents:
        cand = f"{acc} {sent}".strip() if acc else sent
        if len(cand) <= max_chars:
            acc = cand
        else:
            break
    if acc and len(acc) >= max(16, int(max_chars * 0.25)):
        return acc

    prefix = clean[:max_chars]
    if len(clean) > max_chars and not clean[max_chars].isspace():
        prefix = prefix.rsplit(" ", 1)[0] if " " in prefix else prefix
    for sep in ("; ", ": ", " — ", " – ", ", "):
        if sep in prefix:
            cand_c = prefix.rsplit(sep, 1)[0].strip()
            if len(cand_c) >= max(16, int(max_chars * 0.35)):
                last_c = cand_c.split()[-1].casefold().rstrip(".,;:?!\"'”’") if cand_c.split() else ""
                if last_c not in _DANGLING_CARD_ENDINGS:
                    return f"{cand_c.rstrip(' ,;:-—–')}." if (ensure_terminal and not cand_c.endswith((".", "!", "?"))) else cand_c.rstrip(" ,;:-—–")
    return _strip_dangling(prefix)


def _card_punchy_summary(script_text: str, *, max_words: int = 16) -> str:
    """Distill a commentary bridge script into a complete sentence or non-dangling clause within max_words."""
    clean = re.sub(r"\s+", " ", str(script_text or "")).strip()
    if not clean:
        return ""

    def _finalize_words(toks_in: list[str]) -> str:
        clipped = list(toks_in)
        while len(clipped) > 4 and clipped[-1].casefold().rstrip(".,;:?!\"'”’") in _DANGLING_CARD_ENDINGS:
            clipped.pop()
        res = " ".join(clipped).rstrip(",;:-—–")
        if not res:
            res = " ".join(toks_in).rstrip(",;:-—–")
        return res if res.endswith((".", "!", "?")) else f"{res}."

    toks = clean.split()
    if len(toks) <= max_words:
        if clean.endswith((".", "!", "?")):
            return clean
        return _finalize_words(toks)

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    acc_sents: list[str] = []
    acc_words = 0
    for s in sentences:
        sw = len(s.split())
        if sw == 0:
            continue
        if acc_words + sw <= max_words:
            acc_sents.append(s)
            acc_words += sw
        else:
            break
    if acc_sents and acc_words >= min(5, max_words):
        return " ".join(acc_sents)

    first_sent = sentences[0] if sentences else clean
    for sep in ("; ", ": ", " — ", " – ", ", "):
        parts = [p.strip() for p in first_sent.split(sep) if p.strip()]
        if len(parts) >= 2:
            cand_clause = parts[0]
            for extra_p in parts[1:]:
                trial = f"{cand_clause}{sep}{extra_p}"
                if len(trial.split()) <= max_words:
                    cand_clause = trial
                else:
                    break
            c_toks = cand_clause.split()
            if min(5, max_words) <= len(c_toks) <= max_words:
                last_tok = c_toks[-1].casefold().rstrip(".,;:?!\"'”’")
                if last_tok not in _DANGLING_CARD_ENDINGS:
                    return cand_clause if cand_clause.endswith((".", "!", "?")) else f"{cand_clause.rstrip(',;:-—–')}."

    return _finalize_words(toks[:max_words])


def _render_host_commentary_card_png(
    out_png: Path,
    *,
    role_tag: str,
    card_heading: str,
    script_text: str,
    publisher: str,
    topic_anchor: str,
    source_sha256: str,
    width: int = 1920,
    height: int = 1080,
) -> dict[str, Any]:
    """Render a 16:9 obsidian-gold KlippingSA host commentary card PNG with >= 80px safe margins on all edges."""
    from PIL import Image, ImageDraw, ImageFont

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGB", (width, height), "#090D18")
    draw = ImageDraw.Draw(canvas)
    for y_band in range(0, height, 8):
        tone = int(9 + 11 * (y_band / max(1, height)))
        draw.rectangle([0, y_band, width, min(height, y_band + 8)], fill=(tone, tone + 4, tone + 16))
    pad_x = max(80, int(round(width * 0.045)))
    pad_y = max(80, int(round(height * 0.080)))
    gap_mid = max(24, int(round(width * 0.022)))
    avail_w = width - (2 * pad_x) - gap_mid
    sw = int(round(avail_w * 0.56))
    sh = int(round(sw * 9.0 / 16.0))
    hdr_h = max(56, int(height * 0.082))
    foot_h = max(36, int(height * 0.046))
    max_body_h = height - (2 * pad_y) - hdr_h - foot_h - 36
    if sh > max_body_h:
        sh = max(180, max_body_h)
        sw = int(round(sh * 16.0 / 9.0))
    sx = pad_x - (pad_x % 2)
    sw -= sw % 2
    sh -= sh % 2
    sy = pad_y + hdr_h + max(16, int(round(height * 0.02)))
    sy -= sy % 2
    cx = sx + sw + gap_mid
    cx += cx % 2
    cy = sy
    cw = max(240, (width - pad_x) - cx)
    cw -= cw % 2
    ch = sh

    def _fnt(sz: int, bold: bool = True):
        for cand in (
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            if Path(cand).is_file():
                return ImageFont.truetype(cand, sz)
        return ImageFont.load_default(size=sz)

    draw.rectangle([0, 0, width, max(8, int(height * 0.008))], fill="#FFD047")
    badge_w = int(round(width * 0.22))
    draw.rounded_rectangle([sx, pad_y, sx + badge_w, pad_y + hdr_h], radius=12, fill="#FFD047")
    draw.text((sx + int(badge_w * 0.08), pad_y + int(hdr_h * 0.22)), "KLIPPING SA", font=_fnt(max(22, int(height * 0.036)), True), fill="#090D18")
    role_badge = {
        "intro": "HOST INTRO",
        "mid1": "CHAPTER 2 BREAK",
        "mid2": "CHAPTER 3 BREAK",
        "verdict": "FINAL VERDICT",
    }.get(role_tag, "HOST ANALYSIS")
    hdr_tx = sx + badge_w + max(22, int(width * 0.02))
    draw.text((hdr_tx, pad_y + int(hdr_h * 0.14)), f"{role_badge}  •  {str(publisher or 'Mzansi')[:34]}", font=_fnt(max(18, int(height * 0.028)), True), fill="#FFFFFF")
    draw.text((hdr_tx, pad_y + int(hdr_h * 0.58)), str(topic_anchor or "")[:64], font=_fnt(max(14, int(height * 0.020)), False), fill="#A7B5CE")

    draw.rounded_rectangle([cx, cy, cx + cw, cy + ch], radius=22, fill="#111829", outline="#FFD047", width=4)
    draw.rounded_rectangle([sx - 3, sy - 3, sx + sw + 3, sy + sh + 3], radius=12, fill="#0D1422", outline="#32415E", width=3)

    in_x = cx + int(cw * 0.07)
    in_w = int(cw * 0.86)
    y_cur = cy + int(ch * 0.10)
    pill_start_sz = max(16, int(height * 0.021))
    pill_min_sz = max(10, int(height * 0.012))
    pill_sz = pill_start_sz
    pill_pad_x = 16
    f_pill = _fnt(pill_sz, True)
    for try_psz in range(pill_start_sz, pill_min_sz - 1, -1):
        cand_f = _fnt(try_psz, True)
        cand_pad = 16 if try_psz >= 14 else 11
        if (draw.textlength(card_heading, font=cand_f) + (2 * cand_pad)) <= in_w:
            pill_sz = try_psz
            pill_pad_x = cand_pad
            f_pill = cand_f
            break
        pill_sz = try_psz
        pill_pad_x = cand_pad
        f_pill = cand_f
    pill_text_w = draw.textlength(card_heading, font=f_pill)
    pill_w = min(in_w, int(pill_text_w + (2 * pill_pad_x)))
    pill_h = max(34, int(height * 0.042))
    draw.rounded_rectangle([in_x, y_cur, in_x + pill_w, y_cur + pill_h], radius=10, fill="#FFD047")
    pill_ty = y_cur + max(4, (pill_h - pill_sz) // 2 - 1)
    draw.text((in_x + pill_pad_x, pill_ty), card_heading, font=f_pill, fill="#090D18")
    y_cur += pill_h + int(ch * 0.07)

    y_box_max = cy + ch - int(ch * 0.08)
    avail_body_h = max(48, y_box_max - y_cur)

    def _wrap_card_lines(txt: str, font_obj) -> list[str]:
        lines_out: list[str] = []
        buf = ""
        for tok in txt.split():
            trial = f"{buf} {tok}".strip()
            if buf and draw.textlength(trial, font=font_obj) > in_w:
                lines_out.append(buf)
                buf = tok
            else:
                buf = trial
        if buf:
            lines_out.append(buf)
        return lines_out

    start_sz = max(22, int(height * 0.032))
    min_sz = max(14, int(height * 0.017))
    card_copy = _card_punchy_summary(script_text, max_words=16)
    chosen_sz = start_sz
    f_body = _fnt(chosen_sz, False)
    line_h = max(20, int(round(chosen_sz * 1.42)))
    wrapped_lines = _wrap_card_lines(card_copy, f_body)

    fitted = False
    for cap_words in (16, 13, 10, 8):
        cand_copy = _card_punchy_summary(script_text, max_words=cap_words)
        for sz_try in range(start_sz, min_sz - 1, -2):
            f_try = _fnt(sz_try, False)
            lh_try = max(18, int(round(sz_try * 1.42)))
            lines_try = _wrap_card_lines(cand_copy, f_try)
            max_line_w = max((draw.textlength(ln, font=f_try) for ln in lines_try), default=0.0)
            if (len(lines_try) * lh_try) <= avail_body_h and max_line_w <= (in_w + 2):
                card_copy = cand_copy
                chosen_sz = sz_try
                f_body = f_try
                line_h = lh_try
                wrapped_lines = lines_try
                fitted = True
                break
        if fitted:
            break

    if not fitted:
        chosen_sz = min_sz
        f_body = _fnt(chosen_sz, False)
        line_h = max(18, int(round(chosen_sz * 1.38)))
        max_rows = max(1, avail_body_h // line_h)
        wrapped_lines = _wrap_card_lines(card_copy, f_body)[:max_rows]

    for ln in wrapped_lines:
        draw.text((in_x, y_cur), ln, font=f_body, fill="#F3F6FC")
        y_cur += line_h

    foot_y = min(height - pad_y - foot_h, sy + sh + max(18, int(height * 0.025)))
    draw.text((sx, foot_y), "KLIPPING SA ANALYST DESK", font=_fnt(max(18, int(height * 0.025)), True), fill="#FFD047")
    draw.text((cx, foot_y), "YOUR VERDICT? COMMENT BELOW", font=_fnt(max(16, int(height * 0.022)), True), fill="#47D0FF")
    canvas.save(out_png, "PNG")
    return {
        "enabled": True,
        "mode": "commentary_card",
        "background_path": str(out_png),
        "background_sha256": base._file_sha(out_png),
        "source_sha256": source_sha256,
        "reviewer": "KlippingSA obsidian-gold host commentary layout",
        "visual_evidence": "Framing places source inset and obsidian-gold analytical card in disjoint canvas regions.",
        "layout_rects": {"source_rect": [sx, sy, sw, sh], "content_rect": [cx, cy, cw, ch]},
        "card_copy": card_copy,
        "body_font_size": chosen_sz,
        "wrapped_lines": len(wrapped_lines),
        "body_overflow": bool(y_cur > y_box_max + 2),
        "pill_font_size": pill_sz,
        "pill_overflow": bool(pill_text_w + (2 * pill_pad_x) > in_w + 2),
    }


def _synthesize_four_bridge_segments(
    *,
    vid: str,
    publisher: str,
    topic_anchor: str,
    source_sha256: str,
    acts: list[dict[str, Any]],
    bridges_spec: list[dict[str, str]],
    raw_words_all: list[dict[str, Any]],
    storage: base._CloudStorage,
    ffmpeg_bin: str = "ffmpeg",
    api_key: str = "",
    vc_generate_fn=None,
    extra_pronunciations: dict[str, str] | None = None,
    force_resynthesize: bool = False,
    multi_act_segments: list[dict[str, Any]] | None = None,
    source_meta_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Synthesize $0 Lwazi (Gemini/Edge + ChatterboxVC + tight pacing) commentary bridges + 16:9 cards."""
    if os.environ.get("SA_BOT_KLIPPINGSA_SINGLE_CLIP_BRIDGE", "1") != "1" or not acts:
        return []
    from cut_scorer import is_inside_word

    clean_pub = re.sub(r"\s+", " ", str(publisher or "South African podcast")).strip()[:36]
    nar_dir = storage.output("audio/narration")
    nar_dir.mkdir(parents=True, exist_ok=True)
    card_dir = storage.output("profiles/commentary_cards")
    card_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = storage.temp_dir
    tmp_dir.mkdir(parents=True, exist_ok=True)
    use_1080p = os.environ.get("SA_BOT_KLIPPINGSA_LONG_1080P") == "1"
    card_w, card_h = (1920, 1080) if use_1080p else (1280, 720)
    is_multi = bool(multi_act_segments)

    built: list[dict[str, Any]] = []
    total_chars = 0
    for idx_b, bspec in enumerate(bridges_spec, start=1):
        role_tag = str(bspec.get("role") or f"b{idx_b}")
        beat_t = str(bspec.get("beat_type") or "escalation")
        text_line = re.sub(r"\s+", " ", str(bspec.get("script") or "")).strip()
        if text_line and not text_line.endswith((".", "!", "?")):
            text_line = f"{text_line.rstrip(',;:-—–')}."
        card_heading = str(bspec.get("card_heading") or "HOST ANALYSIS").strip().upper()[:30]
        if not text_line:
            return []
        txt_sha = hashlib.sha256(text_line.encode("utf-8")).hexdigest()
        try:
            synth = _synthesize_lwazi_voice_wav(
                text_line,
                vid=vid,
                role_tag=role_tag,
                call_idx=idx_b,
                nar_dir=nar_dir,
                tmp_dir=tmp_dir,
                storage=storage,
                ffmpeg_bin=ffmpeg_bin,
                api_key=api_key,
                total_chars_before=total_chars,
                vc_generate_fn=vc_generate_fn,
                extra_pronunciations=extra_pronunciations,
                force_resynthesize=force_resynthesize,
            )
            if synth is None:
                return []
            wav_path, wav_sha, rec_path, rec_sha, receipt, dur_s = synth
            total_chars += len(text_line)
        except Exception as exc:
            print(f"[cloud-long] lwazi_4bridge_skip role={role_tag} err={type(exc).__name__}", flush=True)
            return []

        span_need = max(7.0, dur_s + 1.4)
        if is_multi:
            assert multi_act_segments is not None
            if role_tag in {"intro", "mid1"}:
                ref_seg = multi_act_segments[0]
            elif role_tag == "mid2":
                ref_seg = multi_act_segments[1] if len(multi_act_segments) >= 2 else multi_act_segments[0]
            else:
                ref_seg = multi_act_segments[-1]
            seg_vid = str(ref_seg.get("source_id") or vid)
            meta_b = (source_meta_by_id or {}).get(seg_vid) or {}
            seg_sha = str(meta_b.get("media_sha256") or ref_seg.get("source_sha256") or source_sha256)
            words_pool = list(meta_b.get("words") or ref_seg.get("words") or raw_words_all)
            seg_pub = re.sub(
                r"\s+",
                " ",
                str(ref_seg.get("evidence_attribution") or meta_b.get("publisher") or clean_pub),
            ).strip()[:36]
            seg_published = str(ref_seg.get("published") or meta_b.get("published") or "")
            ref_s = float(ref_seg.get("source_start", ref_seg.get("start", 0.0)))
            ref_e = float(ref_seg.get("source_end", ref_seg.get("end", 0.0)))
            first_s = ref_s
            last_e = ref_e
            if role_tag == "intro":
                cand_s = ref_s
                cand_e = min(ref_e, ref_s + span_need)
                if cand_e - cand_s < dur_s + 0.35:
                    cand_e = ref_e
            else:
                cand_e = ref_e
                cand_s = max(ref_s, ref_e - span_need)
                if cand_e - cand_s < dur_s + 0.35:
                    cand_s = ref_s
        else:
            seg_vid = vid
            seg_sha = source_sha256
            words_pool = raw_words_all
            seg_pub = clean_pub
            seg_published = ""
            first_s = float(acts[0]["start"])
            last_e = float(acts[-1]["end"])
            if role_tag == "intro":
                cand_s = max(0.0, first_s - span_need)
                cand_e = first_s
                if cand_e - cand_s < dur_s + 0.35:
                    cand_s = first_s
                    cand_e = min(last_e, cand_s + span_need)
            elif role_tag == "mid1":
                cand_s = float(acts[0]["end"])
                cand_e = float(acts[1]["start"]) if len(acts) >= 2 else float(acts[0]["end"])
                if cand_e - cand_s < dur_s + 0.35:
                    cand_s = max(first_s, float(acts[0]["end"]) - span_need)
                    cand_e = float(acts[0]["end"])
            elif role_tag == "mid2":
                cand_s = float(acts[1]["end"]) if len(acts) >= 2 else float(acts[0]["start"])
                cand_e = float(acts[2]["start"]) if len(acts) >= 3 else float(acts[-1]["end"])
                if cand_e - cand_s < dur_s + 0.35:
                    ref_act = acts[1] if len(acts) >= 2 else acts[0]
                    cand_s = max(float(ref_act["start"]), float(ref_act["end"]) - span_need)
                    cand_e = float(ref_act["end"])
            else:
                cand_s = max(float(acts[-1]["start"]), last_e - span_need)
                cand_e = last_e

        win_words = [
            w for w in words_pool
            if float(w.get("start", 0.0)) >= cand_s and float(w.get("end", 0.0)) <= cand_e
            and str(w.get("word") or w.get("text") or "").strip()
        ]
        if len(win_words) < 4:
            cand_s = max(0.0, first_s) if role_tag == "intro" else max(first_s, cand_e - max(12.0, span_need))
            cand_e = min(last_e, cand_s + max(12.0, span_need)) if role_tag == "intro" else cand_e
            win_words = [
                w for w in words_pool
                if float(w.get("end", 0.0)) > cand_s + 0.05 and float(w.get("start", 0.0)) < cand_e - 0.05
                and str(w.get("word") or w.get("text") or "").strip()
            ]
        if len(win_words) < 4:
            return []
        cand_s = round(min(cand_s, float(win_words[0]["start"])), 3)
        cand_e = round(max(cand_e, float(win_words[-1]["end"])), 3)
        for _ in range(3):
            straddlers_s = [w for w in words_pool if float(w.get("start", 0.0)) < cand_s < float(w.get("end", 0.0))]
            straddlers_e = [w for w in words_pool if float(w.get("start", 0.0)) < cand_e < float(w.get("end", 0.0))]
            if not straddlers_s and not straddlers_e and not is_inside_word(cand_s, words_pool) and not is_inside_word(cand_e, words_pool):
                break
            if straddlers_s:
                cand_s = round(min(cand_s, min(float(w["start"]) for w in straddlers_s)), 3)
            if straddlers_e:
                cand_e = round(max(cand_e, max(float(w["end"]) for w in straddlers_e)), 3)
        win_words = [
            w for w in words_pool
            if float(w.get("end", 0.0)) > float(w.get("start", 0.0))
            and float(w.get("end", 0.0)) > cand_s and float(w.get("start", 0.0)) < cand_e
            and str(w.get("word") or w.get("text") or "").strip()
        ]
        if (
            len(win_words) < 4
            or cand_s > float(win_words[0]["start"]) + 0.001
            or cand_e < float(win_words[-1]["end"]) - 0.001
            or (cand_e - cand_s) < dur_s + 0.2
        ):
            return []
        ev_quote = _pick_evidence_quote(win_words)
        if not ev_quote:
            return []

        card_png = card_dir / (
            f"{vid}_{seg_vid}_{role_tag}_{txt_sha[:8]}.png"
            if is_multi
            else f"{vid}_{role_tag}_{txt_sha[:8]}.png"
        )
        vis_layout = _render_host_commentary_card_png(
            card_png,
            role_tag=role_tag,
            card_heading=card_heading,
            script_text=text_line,
            publisher=seg_pub,
            topic_anchor=topic_anchor,
            source_sha256=seg_sha,
            width=card_w,
            height=card_h,
        )
        ev_id = f"{seg_vid}-bridge-{role_tag}"
        built.append({
            "id": ev_id,
            "source_id": seg_vid,
            "beat_type": beat_t,
            "source_start": round(cand_s, 3),
            "source_end": round(cand_e, 3),
            "sentence_start": round(cand_s, 3),
            "sentence_end": round(cand_e, 3),
            "evidence_ids": [ev_id],
            "text": text_line,
            "evidence_quote": ev_quote,
            "quote_verified": True,
            "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
            "quote_audio_verified": False,
            "evidence_attribution": seg_pub,
            "published": seg_published,
            "is_commentary_bridge": True,
            "narration_path": str(wav_path),
            "narration_sha256": wav_sha,
            "narration_text": text_line,
            "narration_text_sha256": txt_sha,
            "narration_engine": str(receipt.get("engine") or "EdgeTTS"),
            "narration_voice": str(receipt.get("voice") or "en-ZA-LukeNeural"),
            "narration_receipt_path": str(rec_path),
            "narration_receipt_sha256": rec_sha,
            "visual_layout": vis_layout,
        })
    return built if len(built) == len(bridges_spec) else []


def _attach_multi_clip_lwazi_bridges(
    *,
    project_cfg: dict[str, Any],
    manifest: dict[str, Any],
    passage: dict[str, Any],
    vid: str,
    display_publisher: str,
    src_entry: dict[str, Any],
    source_meta_by_id: dict[str, dict[str, Any]],
    storage: base._CloudStorage,
    api_key: str = "",
    investigative_dossier: dict[str, Any] | None = None,
    learned_rules: list[str] | None = None,
    sl_mem: dict[str, Any] | None = None,
    ffmpeg_bin: str = "ffmpeg",
    gemini_fn=None,
    vc_generate_fn=None,
    force_resynthesize: bool = False,
) -> tuple[dict[str, Any], int]:
    """Attach Lwazi's spoken Analyst Desk bridges cleanly around 2-3 multi-clip trending_story acts."""
    orig_acts = [
        seg for seg in (project_cfg.get("segments") or [])
        if isinstance(seg, dict) and not (seg.get("narration_path") or seg.get("narration_text"))
    ]
    if not (2 <= len(orig_acts) <= 3):
        return {}, 0

    acts_multi = [
        {
            "act_idx": idx_a,
            "start": float(seg_a["source_start"]),
            "end": float(seg_a["source_end"]),
            "duration": round(max(0.5, float(seg_a["source_end"]) - float(seg_a["source_start"])), 3),
            "text": str(seg_a.get("text") or ""),
            "source_id": str(seg_a.get("source_id") or vid),
            "publisher": str(seg_a.get("evidence_attribution") or display_publisher),
            "act_label": str(seg_a.get("act_label") or f"Act {idx_a}"),
        }
        for idx_a, seg_a in enumerate(orig_acts, start=1)
    ]
    tone_pkg = _generate_four_bridge_scripts_and_tone(
        acts_multi,
        publisher=display_publisher,
        source_title=str(src_entry.get("public_title") or manifest.get("source_title") or ""),
        topic_anchor=str(passage.get("topic_anchor") or passage["video_title"]),
        video_title=str(passage["video_title"]),
        api_key=api_key,
        gemini_fn=gemini_fn,
        investigative_dossier=investigative_dossier or None,
        learned_rules=learned_rules,
    )
    if tone_pkg.get("tone_accurate_title"):
        passage["video_title"] = tone_pkg["tone_accurate_title"]
        project_cfg["clip_headline"] = tone_pkg["tone_accurate_title"]
    tone_profile_val = str(tone_pkg.get("tone_profile") or "inside_story")
    raw_bridges = list(tone_pkg.get("bridges") or [])
    by_role = {str(b.get("role") or ""): b for b in raw_bridges if isinstance(b, dict)}
    want_roles = ("intro", "mid1", "mid2", "verdict") if len(orig_acts) == 3 else ("intro", "mid1", "verdict")
    if not all(r in by_role for r in want_roles):
        return tone_pkg, 0
    chosen_specs = [by_role[r] for r in want_roles]
    fallback_words = list((source_meta_by_id.get(vid) or {}).get("words") or [])
    built_bridges = _synthesize_four_bridge_segments(
        vid=vid,
        publisher=display_publisher,
        topic_anchor=str(passage.get("topic_anchor") or passage["video_title"]),
        source_sha256=str(src_entry.get("media_sha256") or ""),
        acts=acts_multi,
        bridges_spec=chosen_specs,
        raw_words_all=fallback_words,
        storage=storage,
        ffmpeg_bin=ffmpeg_bin,
        api_key=api_key,
        vc_generate_fn=vc_generate_fn,
        extra_pronunciations=(sl_mem.get("tts_pronunciations") if isinstance(sl_mem, dict) else None),
        force_resynthesize=force_resynthesize,
        multi_act_segments=orig_acts,
        source_meta_by_id=source_meta_by_id,
    )
    if len(built_bridges) != len(want_roles):
        return tone_pkg, 0

    if len(orig_acts) == 3:
        interleaved = [
            built_bridges[0],
            orig_acts[0],
            built_bridges[1],
            orig_acts[1],
            built_bridges[2],
            orig_acts[2],
            built_bridges[3],
        ]
    else:
        interleaved = [
            built_bridges[0],
            orig_acts[0],
            built_bridges[1],
            orig_acts[1],
            built_bridges[2],
        ]
    project_cfg["allow_hybrid_commentary"] = True
    project_cfg["segments"] = interleaved
    manifest["tone_profile"] = tone_profile_val
    acts_dur = sum(float(a["duration"]) for a in acts_multi)
    print(
        f"[cloud-long] trending_story_lwazi_bridges vid={vid} acts={len(orig_acts)} "
        f"bridges={len(built_bridges)} tone={tone_profile_val} acts_dur={acts_dur:.1f}s "
        f"dossier_angles={len((investigative_dossier or {}).get('angles') or [])}",
        flush=True,
    )
    return tone_pkg, len(built_bridges)


def _enforce_title_and_thumbnail_grounding(
    video_title: str,
    *,
    passage_text: str,
    publisher: str = "",
    verified_subjects: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Ensure title and thumbnail subjects are genuinely grounded in the rendered clip speakers/text."""
    title_out = str(video_title or "").strip()
    pass_low = str(passage_text or "").casefold()
    pub_low = str(publisher or "").casefold()

    # Never keep '| MacG' or attribute MacG unless MacG is actually the clip speaker/publisher
    if "macg" in title_out.casefold() and "macg" not in pub_low and "macg" not in pass_low:
        title_out = re.sub(r"\s*\|\s*MacG\b.*$", "", title_out, flags=re.I).strip()
        title_out = re.sub(r"\b(?:with|ft\.?|feat\.?)\s+MacG\b", "", title_out, flags=re.I).strip()
        title_out = re.sub(r"\s{2,}", " ", title_out).strip(" |—–-:,")

    kept_subs: list[dict[str, Any]] = []
    for sub in (verified_subjects or ()):
        if not isinstance(sub, dict):
            continue
        subj_name = str(sub.get("subject") or "").strip()
        subj_toks = [t for t in re.findall(r"[a-z0-9]{3,}", subj_name.casefold()) if t not in {"podcast", "tv", "sa", "show", "live"}]
        mentions = sum(len(re.findall(rf"\b{re.escape(tok)}\b", pass_low)) for tok in subj_toks)
        in_title = any(re.search(rf"\b{re.escape(tok)}\b", title_out.casefold()) for tok in subj_toks)
        in_pub = any(tok in pub_low for tok in subj_toks)
        if in_pub or (in_title and mentions >= 1) or mentions >= 2:
            kept_subs.append(sub)
    return title_out, kept_subs


def _prepare_long_source_evidence(
    vid: str,
    *,
    search_anchor: str,
    publisher_hint: str,
    storage: base._CloudStorage,
    allowed_channel_ids: set[str],
    intl_restricted_channel_ids: set[str],
    allow_unlisted_seed: bool = False,
    allow_discovered_sa: bool = False,
    cleanliness_gate_fn=None,
    persist: Path | None = None,
    queue_clip_dir: Path | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    from klippingsa_drama_research import require_hd_video
    from sources import klippingsa_asr_polish, klippingsa_groq_asr

    ev_dir = storage.output(f"research/long_creator_evidence/cloud_{vid}")
    ev_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={vid}"
    use_1080p = os.environ.get("SA_BOT_KLIPPINGSA_LONG_1080P") == "1"
    mp4_path = ev_dir / (f"{vid}_1080p.mp4" if use_1080p else f"{vid}.mp4")

    win_start, win_end = 0.0, 0.0
    q_dir = queue_clip_dir if queue_clip_dir is not None else ((persist / "long_queue" / vid) if persist is not None else None)
    q_meta_path = (q_dir / "meta.json") if q_dir is not None else None
    q_mp4_cand = None
    if q_dir is not None:
        for cand_name in (f"{vid}_1080p.mp4", f"{vid}.mp4"):
            if (q_dir / cand_name).is_file():
                q_mp4_cand = q_dir / cand_name
                break

    if q_mp4_cand is not None and q_meta_path is not None and q_meta_path.is_file():
        meta = json.loads(q_meta_path.read_text("utf-8"))
        win_start = float(meta.get("source_time_offset") or 0.0)
        if not mp4_path.is_file():
            shutil.copy2(q_mp4_cand, mp4_path)
        q_thumb = q_dir / "source_thumb.jpg"
        dst_thumb = ev_dir / f"{vid}_source_thumb.jpg"
        if q_thumb.is_file() and not dst_thumb.is_file():
            shutil.copy2(q_thumb, dst_thumb)
        meta_cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        meta_pub = str(meta.get("publisher") or meta.get("channel") or "").strip()
        m_title_q = str(meta.get("public_title") or meta.get("title") or "").strip()
        allow_sa = bool(allow_unlisted_seed or allow_discovered_sa or meta.get("allow_discovered_sa") is True)
        if base.is_corporate_copyright_source(meta_pub, m_title_q, meta_cid):
            return None, f"blocked_copyright_network:{meta_cid}:{meta_pub}"
        if base.is_clipper_hub_source(meta_pub, m_title_q, meta_cid):
            return None, f"blocked_clipper_hub:{meta_cid}:{meta_pub}"
        if not allow_unlisted_seed and base.is_ypp_unsafe_topic(m_title_q):
            return None, f"blocked_ypp_unsafe_topic:{m_title_q[:80]}"
        if allowed_channel_ids and not allow_sa and meta_cid and meta_cid not in allowed_channel_ids:
            return None, f"off_niche_channel:{meta_cid}:{meta_pub}"
        if allow_discovered_sa and not allow_unlisted_seed:
            m_title = str(meta.get("public_title") or meta.get("title") or "").strip()
            if base._is_off_niche_title(m_title, require_sa_for_international=False) or base._NON_CLIP_TRENDING_RE.search(m_title):
                return None, f"off_niche_title:{m_title}"
    else:
        cookies_txt = os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip()
        allow_cookieless = os.environ.get("KLIPPINGSA_ALLOW_COOKIELESS") == "1"
        if not cookies_txt and not allow_cookieless:
            return None, "NEEDS_YT_COOKIES"

        cookie_file = storage.temp_dir / f"yt_long_cookies_{os.getpid()}.txt"
        try:
            common = [
                "yt-dlp",
                "--ignore-config",
                "--no-cache-dir",
                "--no-playlist",
                "--force-ipv4",
                "--socket-timeout",
                "15",
                "--retries",
                "3",
                "--js-runtimes",
                "node",
                "--remote-components",
                "ejs:github",
            ]
            if cookies_txt:
                cookie_file.write_text(cookies_txt + "\n", encoding="utf-8")
                try:
                    os.chmod(cookie_file, 0o600)
                except OSError:
                    pass
                common.extend(["--cookies", str(cookie_file)])
            meta_proc = subprocess.run(
                [*common, "--skip-download", "--dump-single-json", url],
                capture_output=True,
                text=True,
                timeout=50,
            )
            if meta_proc.returncode != 0 or not meta_proc.stdout.strip():
                err = (meta_proc.stderr or meta_proc.stdout or f"rc={meta_proc.returncode}").strip()[-220:]
                return None, f"meta_failed:{err}"
            meta = json.loads(meta_proc.stdout)
            meta_cid = str(meta.get("channel_id") or "").strip()
            meta_pub = str(meta.get("channel") or meta.get("uploader") or "").strip()
            m_title_live = str(meta.get("title") or "").strip()
            allow_sa = bool(allow_unlisted_seed or allow_discovered_sa)
            if base.is_corporate_copyright_source(meta_pub, m_title_live, meta_cid):
                return None, f"blocked_copyright_network:{meta_cid}:{meta_pub}"
            if base.is_clipper_hub_source(meta_pub, m_title_live, meta_cid):
                return None, f"blocked_clipper_hub:{meta_cid}:{meta_pub}"
            if not allow_unlisted_seed and base.is_ypp_unsafe_topic(m_title_live):
                return None, f"blocked_ypp_unsafe_topic:{m_title_live[:80]}"
            if allowed_channel_ids and not allow_sa and meta_cid not in allowed_channel_ids:
                return None, f"off_niche_channel:{meta_cid}:{meta_pub}"
            req_sa_intl = (meta_cid in intl_restricted_channel_ids) or (bool(allowed_channel_ids) and meta_cid not in allowed_channel_ids)
            if not allow_unlisted_seed and base._is_off_niche_title(
                str(meta.get("title") or ""), require_sa_for_international=req_sa_intl
            ):
                return None, f"off_niche_title:{meta.get('title')}"
            dur = float(meta.get("duration") or 0.0)
            if dur < 220.0:
                return None, f"duration_too_short:{dur}"

            win_start, win_end = _pick_download_window(meta, req_sa_intl=req_sa_intl)
            if not mp4_path.is_file():
                raw_mp4 = ev_dir / f"{vid}_raw.mp4"
                dl_cmd = [
                    *common,
                    "--concurrent-fragments",
                    "4",
                    "--max-filesize",
                    "1400M" if use_1080p else "900M",
                    "-S",
                    "res:1080,vcodec:h264" if use_1080p else "res:720,vcodec:h264",
                    "-f",
                    (
                        "bv*[height>=1080][height<=1080]+ba/bv*[height>=720][height<=1080]+ba/b[height>=720]"
                        if use_1080p
                        else "bv*[height>=720][height<=720]+ba/bv*[height>=720][height<=1080]+ba/b[height>=720]"
                    ),
                    "--merge-output-format",
                    "mp4",
                    "-o",
                    str(raw_mp4),
                    url,
                ]
                try:
                    dl_proc = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=240)
                except subprocess.TimeoutExpired as exc:
                    raw_mp4.unlink(missing_ok=True)
                    raw_err = exc.stderr or exc.stdout or b""
                    if isinstance(raw_err, bytes):
                        raw_err = raw_err.decode("utf-8", errors="ignore")
                    return None, f"download_timeout:{str(raw_err).strip()[-180:]}"
                if dl_proc.returncode != 0 or not raw_mp4.is_file():
                    raw_mp4.unlink(missing_ok=True)
                    err = (dl_proc.stderr or dl_proc.stdout or f"rc={dl_proc.returncode}").strip()[-220:]
                    return None, f"download_failed:{err}"
                if win_start > 1.0 or win_end < dur - 2.0:
                    slice_proc = subprocess.run(
                        [
                            "ffmpeg",
                            "-nostdin",
                            "-y",
                            "-v",
                            "error",
                            "-ss",
                            f"{win_start:.2f}",
                            "-t",
                            f"{win_end - win_start:.2f}",
                            "-i",
                            str(raw_mp4),
                            "-c",
                            "copy",
                            "-movflags",
                            "+faststart",
                            str(mp4_path),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    raw_mp4.unlink(missing_ok=True)
                    if slice_proc.returncode != 0 or not mp4_path.is_file():
                        err = (slice_proc.stderr or slice_proc.stdout or f"rc={slice_proc.returncode}").strip()[-220:]
                        return None, f"slice_failed:{err}"
                else:
                    raw_mp4.replace(mp4_path)
        finally:
            try:
                cookie_file.unlink(missing_ok=True)
            except OSError:
                pass

    try:
        require_hd_video(mp4_path)
    except Exception as exc:
        return None, f"hd_check_failed:{exc}"

    pre_eval = None
    if cleanliness_gate_fn is not None:
        pre_eval = cleanliness_gate_fn(mp4_path, meta)
        if pre_eval and pre_eval.get("rejected"):
            return None, f"neural_source_reject:{pre_eval.get('reason') or 'DIRTY_SOURCE'}"

    media_sha = base._file_sha(mp4_path)
    tr_path = ev_dir / f"{media_sha[:16]}.transcript.json"
    if not tr_path.is_file():
        q_pre_cands = [ev_dir / "transcript.json", ev_dir / f"{vid}.transcript.json"]
        if q_dir is not None:
            q_pre_cands = [
                q_dir / "transcript.json",
                q_dir / f"{vid}.transcript.json",
                q_dir / f"{vid}.polished.json",
                *q_pre_cands,
            ]
        q_pre_long = base._load_prestaged_transcript(q_pre_cands, media_sha)
        if q_pre_long is not None:
            tr_path.write_text(json.dumps(q_pre_long, ensure_ascii=False), encoding="utf-8")
            print(f"[cloud-long] prestaged_transcript_ok vid={vid} segs={len(q_pre_long.get('segments') or [])}", flush=True)
    if not tr_path.is_file():
        win_cap = round(win_end - win_start, 3) if win_end > win_start else None
        transcript = klippingsa_groq_asr.transcribe_with_fallback(
            mp4_path,
            storage,
            local_fallback=lambda: base._faster_whisper_transcribe(
                mp4_path,
                media_sha,
                storage,
                vid=vid,
                time_offset_s=win_start,
                max_duration_s=win_cap,
                queue_dir=q_dir,
            ),
        )
        if isinstance(transcript, dict) and not transcript.get("source_sha256"):
            transcript["source_sha256"] = media_sha
        tr_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

    # Self-improving ASR polish + SA celebrity proper-noun fixes
    try:
        raw_obj = json.loads(tr_path.read_text("utf-8"))
        if isinstance(raw_obj, dict) and raw_obj.get("segments"):
            if not raw_obj.get("source_sha256"):
                raw_obj["source_sha256"] = media_sha
                tr_path.write_text(json.dumps(raw_obj, ensure_ascii=False), encoding="utf-8")
            tmp_src = {
                "media_sha256": media_sha,
                "transcript_sha256": base._file_sha(tr_path),
                "path": str(mp4_path),
                "transcript_path": str(tr_path),
                "title": str(meta.get("title") or search_anchor or ""),
                "publisher": str(meta.get("channel") or meta.get("uploader") or publisher_hint or ""),
            }
            upd_src, polished_payload = klippingsa_asr_polish.polish_asr_with_audio(tmp_src, raw_obj, storage)
            corr_cnt = int((upd_src.get("asr_audio_audit") or {}).get("correction_count") or 0)
            if isinstance(polished_payload, dict) and upd_src.get("transcript_path") and Path(upd_src["transcript_path"]).is_file():
                tr_path = Path(upd_src["transcript_path"])
                print(f"[cloud-long] asr_polish vid={vid} corrections={corr_cnt}", flush=True)
            else:
                segs_fixed, dict_fixes = klippingsa_asr_polish.apply_sa_proper_noun_fixes(raw_obj["segments"])
                if dict_fixes:
                    raw_obj["segments"] = segs_fixed
                    if isinstance(raw_obj.get("words"), list):
                        raw_obj["words"] = [w for s in segs_fixed for w in (s.get("words") or [])]
                    tr_path.write_text(json.dumps(raw_obj, ensure_ascii=False), encoding="utf-8")
                    print(f"[cloud-long] sa_dict_polish vid={vid} fixes={len(dict_fixes)}", flush=True)
            # Always run deterministic defamation/SA-name/slur-variant sanitization on final transcript words
            final_obj = json.loads(tr_path.read_text("utf-8"))
            if isinstance(final_obj, dict) and isinstance(final_obj.get("segments"), list):
                safe_fixes = 0
                title_hint = str(meta.get("title") or search_anchor or "")
                for s_row in final_obj["segments"]:
                    if isinstance(s_row, dict) and isinstance(s_row.get("words"), list):
                        n_f = _sanitize_sa_transcript_words_and_text(s_row["words"], title_ctx=title_hint)
                        if n_f > 0:
                            safe_fixes += n_f
                            s_row["text"] = " ".join(str(x.get("word") or x.get("text") or "").strip() for x in s_row["words"])
                if isinstance(final_obj.get("words"), list):
                    safe_fixes += _sanitize_sa_transcript_words_and_text(final_obj["words"], title_ctx=title_hint)
                if safe_fixes > 0:
                    tr_path.write_text(json.dumps(final_obj, ensure_ascii=False), encoding="utf-8")
                    print(f"[cloud-long] sa_safe_asr vid={vid} fixes={safe_fixes}", flush=True)
    except Exception as asr_exc:
        print(f"[cloud-long] asr_polish_warn vid={vid} err={type(asr_exc).__name__}", flush=True)

    tr_sha = base._file_sha(tr_path)
    upload_date = str(meta.get("upload_date") or dt.date.today().strftime("%Y%m%d"))
    default_iso = (
        f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
        if len(upload_date) == 8 and upload_date.isdigit()
        else dt.date.today().isoformat()
    )
    pub_iso = str(meta.get("published") or default_iso).strip() or default_iso
    pub_at = str(meta.get("published_at") or "").strip()
    if not pub_at:
        pub_at = f"{pub_iso}T00:00:00+00:00"
        if isinstance(meta.get("timestamp"), (int, float)):
            pub_at = dt.datetime.fromtimestamp(float(meta["timestamp"]), dt.timezone.utc).isoformat()

    source_thumb_path = ev_dir / f"{vid}_source_thumb.jpg"
    if not source_thumb_path.is_file():
        thumb_candidates = [
            f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg",
            str(meta.get("thumbnail") or "").strip(),
            f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        ]
        for turl in thumb_candidates:
            if not turl:
                continue
            try:
                req = urllib.request.Request(turl, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15.0) as resp:
                    raw_t = resp.read()
                if len(raw_t) > 4096:
                    source_thumb_path.write_bytes(raw_t)
                    break
            except Exception:
                continue

    publisher = str(meta.get("publisher") or meta.get("channel") or meta.get("uploader") or publisher_hint or "MacG")
    publisher_id = meta.get("publisher_id") or meta.get("channel_id")
    source_entry = {
        "source_id": vid,
        "url": url,
        "publisher": publisher,
        "publisher_id": publisher_id,
        "public_title": str(meta.get("public_title") or meta.get("title") or search_anchor),
        "published": pub_iso,
        "published_at": pub_at,
        "source_time_offset": round(win_start, 3),
        "path": str(mp4_path),
        "media_sha256": media_sha,
        "transcript_path": str(tr_path),
        "transcript_sha256": tr_sha,
        "source_thumb_path": str(source_thumb_path) if source_thumb_path.is_file() else "",
        **({"neural_source_eval": pre_eval.get("eval")} if isinstance(pre_eval, dict) and pre_eval.get("eval") else {}),
    }
    return source_entry, None


def _extract_word_list(tr_path: Path) -> list[dict[str, Any]]:
    data = json.loads(tr_path.read_text("utf-8"))
    words: list[dict[str, Any]] = []
    if isinstance(data, list):
        raw_iter = [
            w for item in data
            for w in (item.get("words") if isinstance(item, dict) and isinstance(item.get("words"), list) else [item])
        ]
    elif isinstance(data, dict) and isinstance(data.get("words"), list):
        raw_iter = data["words"]
    elif isinstance(data, dict):
        raw_iter = [w for seg in (data.get("segments") or []) if isinstance(seg, dict) for w in (seg.get("words") or [])]
    else:
        raw_iter = []
    for w in raw_iter:
        if isinstance(w, dict) and float(w.get("end", 0)) > float(w.get("start", 0)):
            txt = str(w.get("word") or w.get("text") or "").strip()
            if txt:
                words.append({"word": txt, "text": txt, "start": float(w["start"]), "end": float(w["end"])})
    words.sort(key=lambda r: (r["start"], r["end"]))
    return words


def _sentence_spans(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from cut_scorer import has_terminal_sentence_punctuation

    sentences: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []

    def _flush_or_append(chunk: list[dict[str, Any]], *, force_merge: bool = False) -> None:
        if not chunk:
            return
        if sentences and (force_merge or len(chunk) <= 2) and (chunk[0]["start"] - sentences[-1]["end"]) <= 0.65:
            prev = sentences[-1]
            prev["words"].extend(chunk)
            prev["end"] = chunk[-1]["end"]
            prev["text"] = " ".join(x["word"] for x in prev["words"])
            return
        sentences.append({
            "idx": len(sentences),
            "start": chunk[0]["start"],
            "end": chunk[-1]["end"],
            "text": " ".join(x["word"] for x in chunk),
            "words": list(chunk),
        })

    for w in words:
        buf.append(w)
        if has_terminal_sentence_punctuation(w["word"]):
            _flush_or_append(buf)
            buf.clear()
    if buf:
        txt = " ".join(x["word"] for x in buf)
        if has_terminal_sentence_punctuation(txt) and len(buf) >= 3:
            _flush_or_append(buf)
        elif len(buf) <= 2 and sentences:
            _flush_or_append(buf, force_merge=True)
    for idx, sent in enumerate(sentences):
        sent["idx"] = idx
    return sentences


def _pick_evidence_quote(words_in_cut: list[dict[str, Any]]) -> str:
    """Pick a verified 6-14 word verbatim sentence/clause containing trigger/punctuation for manifest + thumbnail compatibility."""
    from cut_scorer import has_terminal_sentence_punctuation
    from klippingsa_thumbnail import TRIGGERS, words as norm_words

    sents = _sentence_spans(words_in_cut)
    best: tuple[float, str] | None = None
    for s in sents:
        toks = norm_words(s["text"])
        if 4 <= len(toks) <= 20 and has_terminal_sentence_punctuation(s["text"]):
            score = 3.0 * len(TRIGGERS & set(toks)) + (2.0 if s["text"].endswith(("?", "!")) else 0.5)
            cand = (score, s["text"])
            if best is None or cand[0] > best[0]:
                best = cand
    if best is not None:
        return best[1]
    return " ".join(w["word"] for w in words_in_cut[:12])


def _rank_long_candidates_with_gemini(
    candidates: list[dict[str, Any]],
    *,
    dna: dict[str, Any] | None = None,
    learned_rules: list[str] | None = None,
    fire_topics: dict[str, Any] | None = None,
    min_score: int = 75,
    min_keep: int = 0,
) -> list[dict[str, Any]]:
    """Score and filter candidate episodes for today's hottest South African fire topics & retention appeal."""
    pool_keys = klippingsa_gemini_pool.get_api_keys()
    api_key = pool_keys[0] if pool_keys else ""
    if not api_key or not candidates:
        return candidates
    if fire_topics is None:
        fire_topics = _fetch_sa_fire_topics_live()
    listing = [
        {
            "vid": c["vid"],
            "channel": c["publisher_hint"],
            "title": c["title"],
            "duration_s": round(float(c.get("duration_s") or 0.0)),
            "view_count": int(c.get("view_count") or 0),
            "views_per_hour": round(float(c.get("views_per_hour") or 0.0), 1),
            "comment_count": int(c.get("comment_count") or 0),
            "age_hours": round(float(c.get("age_hours") or 72.0), 1),
            "source": str(c.get("source") or ""),
        }
        for c in candidates
    ]
    hot_topics = [str(t) for t in ((fire_topics or {}).get("hot_topics") or []) if str(t).strip()]
    fire_block = ("\nTODAY'S LIVE SA TRENDING FIRE TOPICS:\n- " + "\n- ".join(hot_topics)) if hot_topics else ""
    dna_entities = ", ".join((dna or {}).get("top_entities") or [])[:240]
    rules_txt = ("\nLearned rules from prior reviews:\n- " + "\n- ".join(learned_rules[:5])) if learned_rules else ""
    prompt = (
        "You are the ruthless Chief Programmer of KlippingSA — South Africa's #1 viral entertainment-culture klipping channel "
        "covering YouTuber drama, celebrity drama, streamers, influencers, entertainment business / reality TV / music beefs, AND podcasters! "
        "Your ONLY job is to pick the hottest, highest-retention SPOKEN SA entertainment/creator/celeb/streamer/podcast drama stories audiences are talking about RIGHT NOW. "
        "Podcasts receive ZERO bonus over hotter YouTuber, streamer, influencer, or celebrity drama videos!\n"
        f"{('Historical Clipped SA top entities: ' + dna_entities) if dna_entities else ''}"
        f"{fire_block}\n"
        "SCORING RUBRIC (0-100):\n"
        "- 85-100 (MUST FEATURE — VIRAL SA ENTERTAINMENT DRAMA RIGHT NOW): Explosive trending SA entertainment/YouTuber/celebrity/streamer/influencer/podcaster drama, callouts, beefs, tell-alls, or exposés backed by strong views_per_hour / comments or matching TODAY'S LIVE SA TRENDING FIRE TOPICS.\n"
        "- 75-84 (SOLID 1ST-PARTY SA ENTERTAINMENT CLIP SOURCE): Engaging, clear spoken SA entertainment/creator/streamer/celebrity interview, response, or studio confrontation with clear narrative tension and zero watermarked reposts.\n"
        "- 15-55 (HARD REJECT — SOLO DIARIES / VLOGS / POLITICS / LECTURES / GENERIC BANTER / TTS REPOST SPAM): NEVER score above 55 for solo personal diaries ('The chapter i kept to myself', 'Weekly VLOG', 'Shein haul', 'Life Lately', '#VLOGMAS', 'unboxing'), voting/ballot/election/parliamentary politics debates, commissions/immigration/hard government news, medical/cosmetic surgery or financial lectures ('Pay for Procedures', 'Spoiling Votes'), generic relationship/dating banter with zero named SA celebrity drama ('Shoots His Shot', 'Dating Your Friend\\'s Ex', 'Calling Friends Baby'), sports/rugby/football/highlights, faceless robotic text-to-speech (TTS) gossip recap dumps, third-party watermarked TikTok-repost channels ('YL TALKS', 'Tebza Wear', 'Sip & Relax', 'Eish Trends TV', 'Daily Scoop'), pure music uploads/audio/mixes, gaming walkthroughs ('GTA 6', 'Minecraft', 'Roblox', 'eFootball'), movie trailers, scripted dating fluff ('Awkward Dates'), or soap scenes ('Inimba').\n"
        "- 0-25 (AUTO-REJECT): Non-SA foreign content, hard news/politics/commissions, sports, science/motivational clips, or Nigerian/UK/US-only stories with no SA entertainment angle.\n"
        f"{rules_txt}\n"
        f"Candidates:\n{json.dumps(listing, ensure_ascii=False)}"
    )
    schema = {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "vid": {"type": "string"},
                        "drama_score": {"type": "integer"},
                        "reason": {"type": "string"},
                    },
                    "required": ["vid", "drama_score"],
                },
            }
        },
        "required": ["scores"],
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    try:
        raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=api_key,
            timeout=45.0,
        )
        txt = klippingsa_gemini_pool.extract_text(raw)
        parsed = json.loads(txt) if txt else {}
        score_map = {
            str(r.get("vid") or ""): int(r.get("drama_score", 60))
            for r in (parsed.get("scores") or [])
            if isinstance(r, dict) and r.get("vid")
        }
        if not score_map:
            return candidates
        ranked = [
            {**c, "drama_score": score_map.get(c["vid"], 60)}
            for c in candidates
        ]
        filtered = [c for c in ranked if c["drama_score"] >= int(min_score)]
        if int(min_keep) > 0 and len(filtered) < int(min_keep):
            seen_ids = {c["vid"] for c in filtered}
            floor = min(60, int(min_score))
            extras = [
                c for c in ranked
                if c["vid"] not in seen_ids and c["drama_score"] >= floor
            ]
            extras.sort(key=lambda c: (-int(c["drama_score"]), -float(c.get("viral_heat") or 0.0), 0 if c.get("primary") else 1))
            filtered.extend(extras[: max(0, int(min_keep) - len(filtered))])
        kept = filtered if filtered else [c for c in ranked if c["drama_score"] >= min(60, int(min_score))] or ranked
        kept.sort(key=lambda c: (-int(c["drama_score"]), -float(c.get("viral_heat") or 0.0), 0 if c.get("primary") else 1))
        print(
            "[cloud-long] drama_rank " + str([(c["vid"], c["drama_score"], c["publisher_hint"], c.get("views_per_hour")) for c in kept[:8]]),
            flush=True,
        )
        return kept
    except Exception:
        return candidates


def _extract_keyframe_jpegs(
    mp4_path: Path | None,
    sample_times: tuple[float, ...] = (12.0, 90.0),
) -> list[bytes]:
    """Extract lightweight 640x360 JPEG keyframes for Gemini multimodal attribution grounding."""
    if mp4_path is None or not Path(mp4_path).is_file():
        return []
    frames: list[bytes] = []
    try:
        import cv2

        cap = cv2.VideoCapture(str(mp4_path))
        if not cap.isOpened():
            return []
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            total_s = (frame_count / fps) if (fps > 1.0 and frame_count > 1.0) else 0.0
            for t in sample_times[:2]:
                target_s = min(float(t), max(1.0, total_s * 0.85)) if total_s > 2.0 else float(t)
                cap.set(cv2.CAP_PROP_POS_MSEC, target_s * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                resized = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
                enc_ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if enc_ok and buf is not None:
                    frames.append(bytes(buf))
        finally:
            cap.release()
    except Exception:
        return []
    return frames


def _pick_thumbnail_frames_with_vision(
    mp4_path: Path | None,
    passage_start: float,
    passage_end: float,
    passage_words: list[dict[str, Any]],
    thumbnail_quote: str | None,
    title: str,
    *,
    api_key: str,
) -> dict[str, Any]:
    """Use Gemini 3 Flash Vision on a 3x3 labeled contact sheet to pick open-eye expressive thumbnail frame(s)."""
    pool_keys = klippingsa_gemini_pool.get_api_keys(api_key)
    eff_key = pool_keys[0] if pool_keys else ""
    if not eff_key or mp4_path is None or not Path(mp4_path).is_file() or float(passage_end) <= float(passage_start) + 4.0:
        return {}
    try:
        import cv2
        import io
        from PIL import Image, ImageDraw
        from klippingsa_thumbnail import _detect_all, words as norm_words
        from klippingsa_viral_inserts import _load_font as _th_font

        cand_ts: list[float] = []
        p_s = float(passage_start)
        p_e = float(passage_end)
        p_dur = p_e - p_s
        if thumbnail_quote and passage_words:
            q_toks = norm_words(str(thumbnail_quote))
            p_toks = [
                (w, norm_words(str(w.get("word") or w.get("text") or "")))
                for w in passage_words
            ]
            flat: list[tuple[dict[str, Any], str]] = [
                (w, t) for w, toks in p_toks for t in toks
            ]
            n_q = len(q_toks)
            if n_q and len(flat) >= n_q:
                for idx_f in range(len(flat) - n_q + 1):
                    if [t for _, t in flat[idx_f : idx_f + n_q]] == q_toks:
                        q_s = float(flat[idx_f][0]["start"])
                        q_e = float(flat[idx_f + n_q - 1][0]["end"])
                        for t_c in (q_s, (q_s + q_e) * 0.5, min(p_e - 0.5, q_e + 0.35)):
                            if p_s + 0.4 <= t_c <= p_e - 0.4:
                                cand_ts.append(round(t_c, 2))
                        break
        lo = p_s + min(6.0, p_dur * 0.08)
        hi = p_e - min(6.0, p_dur * 0.08)
        if hi > lo + 2.0:
            for k in range(12):
                t_sp = round(lo + (hi - lo) * (k / 11.0), 2)
                if not any(abs(t_sp - prev_t) < 2.0 for prev_t in cand_ts):
                    cand_ts.append(t_sp)

        cap = cv2.VideoCapture(str(mp4_path))
        if not cap.isOpened():
            return {}
        cand_scored: list[tuple[float, float, Image.Image]] = []
        safe_box = (0.12, 0.06, 0.83, 0.94)
        try:
            for t_c in cand_ts:
                cap.set(cv2.CAP_PROP_POS_MSEC, t_c * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                pil_f = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                dets = _detect_all(pil_f, safe_box) or []
                if dets:
                    best_sc = max(float(sc) for _, sc in dets)
                    cand_scored.append((best_sc, t_c, pil_f))
        finally:
            cap.release()
        if not cand_scored:
            return {}
        cand_scored.sort(key=lambda item: item[0], reverse=True)
        cand_items: list[tuple[float, Image.Image]] = [
            (t_c, pil_f)
            for _, t_c, pil_f in sorted(cand_scored[:9], key=lambda item: item[1])
        ]

        cols, rows = 3, 3
        cell_w, cell_h = 320, 180
        sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (12, 16, 24))
        draw = ImageDraw.Draw(sheet)
        try:
            badge_font = _th_font(22, bold=True) if callable(_th_font) else None
        except Exception:
            badge_font = None
        for idx_i, (_, pil_im) in enumerate(cand_items):
            r_i, c_i = divmod(idx_i, cols)
            x0, y0 = c_i * cell_w, r_i * cell_h
            sheet.paste(pil_im.resize((cell_w, cell_h), Image.Resampling.LANCZOS), (x0, y0))
            draw.rectangle((x0 + 6, y0 + 6, x0 + 54, y0 + 36), fill=(10, 12, 18))
            draw.text((x0 + 14, y0 + 9), f"[{idx_i}]", font=badge_font, fill=(255, 208, 71))

        buf = io.BytesIO()
        sheet.save(buf, "JPEG", quality=88)
        prompt = (
            "You are a YouTube thumbnail photo editor picking the strongest open-eye expression frame(s) from this 3x3 contact sheet.\n"
            f"Episode Title: {title}\n"
            f"Pull Quote: {thumbnail_quote or 'N/A'}\n"
            f"Available frame indices: 0..{len(cand_items) - 1} (indices 0..2, if present, are closest to the spoken pull-quote).\n\n"
            "STRICT RULES:\n"
            "1) primary_idx: pick ONE index showing a speaker WITHOUT sunglasses/shades, WITHOUT a cap/visor shadowing their eyes, and WITH BOTH EYES CLEARLY OPEN AND VISIBLE — strongly prefer laughing, shocked, animated gesturing, wide-eyed expressions! STRICTLY REJECT sunglasses/shades, closed eyes, downcast eyes looking at desk/notes, or deadpan faces. STRICTLY REJECT mid-blink, half-closed, or squinting eyes — BOTH eyes must be wide open and crystal clear!\n"
            "2) secondary_idx & prefer_solo: STRONGLY PREFER a 2-host reaction split (`prefer_solo=false`) whenever a DIFFERENT index shows a second co-host WITHOUT sunglasses/visor and WITH BOTH EYES clearly open & visible reacting (laughing/shock/disbelief/arguing). Only set `secondary_idx=-1, prefer_solo=true` if no second open-eye co-host expression exists."
        )
        schema = {
            "type": "OBJECT",
            "properties": {
                "primary_idx": {"type": "INTEGER"},
                "secondary_idx": {"type": "INTEGER"},
                "prefer_solo": {"type": "BOOLEAN"},
                "reason": {"type": "STRING"},
            },
            "required": ["primary_idx", "secondary_idx", "prefer_solo", "reason"],
        }
        payload = {
            "contents": [{
                "parts": [
                    {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode("ascii")}},
                    {"text": prompt},
                ]
            }],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=eff_key,
            timeout=45.0,
        )
        txt = klippingsa_gemini_pool.extract_text(raw)
        parsed = json.loads(txt or "{}")
        p_idx = int(parsed.get("primary_idx", -1))
        s_idx = int(parsed.get("secondary_idx", -1))
        solo = bool(parsed.get("prefer_solo", True))
        if not (0 <= p_idx < len(cand_items)):
            return {}
        out: dict[str, Any] = {
            "primary_t": round(cand_items[p_idx][0], 3),
            "prefer_solo": bool(solo or s_idx < 0 or s_idx == p_idx or s_idx >= len(cand_items)),
            "reason": str(parsed.get("reason") or "")[:120],
        }
        if not out["prefer_solo"]:
            out["secondary_t"] = round(cand_items[s_idx][0], 3)
        return out
    except Exception as exc:
        print(f"[cloud-long] thumb_vision_warn err={type(exc).__name__}: {str(exc)[:140]}", flush=True)
        return {}


def _has_flat_lower_third_banner(frame) -> bool:
    """Return True iff frame has a wide, horizontally uniform saturated broadcast banner in y=0.78..0.94."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    if h < 180 or w < 320:
        return False
    roi = frame[int(h * 0.78):int(h * 0.94), int(w * 0.14):int(w * 0.86)]
    if roi.size == 0 or roi.shape[1] <= 2:
        return False
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    sat_banner = (hsv[:, :, 1] > 140) & (hsv[:, :, 2] > 110)
    row_cov = np.mean(sat_banner, axis=1)
    row_idxs = np.where(row_cov > 0.45)[0]
    min_rows = max(6, int(round(roi.shape[0] * 0.25)))
    if len(row_idxs) < min_rows:
        return False
    sat_rows = roi[row_idxs].astype(np.float32)
    h_diff = float(np.mean(np.abs(np.diff(sat_rows, axis=1))))
    row_std = float(np.mean(np.std(sat_rows, axis=1)))
    return h_diff < 12.0 and row_std < 22.0


def _has_cta_lower_third_graphic(frame) -> bool:
    """Detect animated YouTube Subscribe pills or bright text-card lower-third CTAs in y=0.76..0.97."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    if h < 180 or w < 320:
        return False
    roi = frame[int(h * 0.76):int(h * 0.97), int(w * 0.12):int(w * 0.88)]
    if roi.size == 0 or roi.shape[1] <= 4:
        return False
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

    # Signal A: Classic red Subscribe CTA pill paired with crisp white lower-third card
    red_mask = ((hsv[:, :, 0] <= 11) | (hsv[:, :, 0] >= 169)) & (hsv[:, :, 1] >= 165) & (hsv[:, :, 2] >= 135)
    white_mask = (hsv[:, :, 1] <= 35) & (hsv[:, :, 2] >= 215)
    if float(np.mean(red_mask)) >= 0.005 and float(np.mean(white_mask)) >= 0.020:
        return True

    # Signal B: Crisp white/light rectangular lower-third graphic card carrying dark text strokes
    bright_mask = (hsv[:, :, 1] <= 30) & (hsv[:, :, 2] >= 220)
    bright_rows = np.where(np.mean(bright_mask, axis=1) >= 0.22)[0]
    if len(bright_rows) >= max(8, int(round(roi.shape[0] * 0.16))):
        sobel_x = cv2.Sobel(gray[bright_rows], cv2.CV_32F, 1, 0, ksize=3)
        if float(np.mean(np.abs(sobel_x) > 45.0)) >= 0.055:
            return True

    # Signal C: Burned-in white or yellow translation/caption lettering near y=0.76..0.96
    roi_sub = frame[int(h * 0.76):int(h * 0.96), int(w * 0.14):int(w * 0.86)]
    if roi_sub.size > 0 and roi_sub.shape[1] > 4:
        hsv_sub = cv2.cvtColor(roi_sub, cv2.COLOR_BGR2HSV)
        gray_sub = cv2.cvtColor(roi_sub, cv2.COLOR_BGR2GRAY)
        white_or_yellow_sub = (hsv_sub[:, :, 2] >= 198) & (
            (hsv_sub[:, :, 1] <= 48)
            | ((hsv_sub[:, :, 0] >= 16) & (hsv_sub[:, :, 0] <= 38) & (hsv_sub[:, :, 1] >= 80))
        )
        row_frac = np.mean(white_or_yellow_sub, axis=1)
        sub_rows = np.where((row_frac >= 0.015) & (row_frac <= 0.30))[0]
        if len(sub_rows) >= max(6, int(round(roi_sub.shape[0] * 0.06))):
            sobel_sub = np.abs(cv2.Sobel(gray_sub[sub_rows], cv2.CV_32F, 1, 0, ksize=3))
            text_px = white_or_yellow_sub[sub_rows]
            if np.any(text_px) and float(np.mean(sobel_sub[text_px] > 36.0)) >= 0.14:
                return True
    return False


def _detect_bottom_lower_third_y_ratio(mp4_path: Path | None) -> float:
    """Detect persistent source lower-third graphics or burned-in captions near bottom and lift subtitles above them."""
    if mp4_path is None or not Path(mp4_path).is_file():
        return 0.85
    try:
        import cv2

        cap = cv2.VideoCapture(str(mp4_path))
        if not cap.isOpened():
            return 0.85
        hits = 0
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            total_s = (frame_count / fps) if (fps > 0.5 and frame_count > 1.0) else 0.0
            probes = (
                (total_s * 0.12, total_s * 0.28, total_s * 0.44, total_s * 0.60, total_s * 0.76, total_s * 0.88)
                if total_s > 2.0
                else (8.0, 24.0, 48.0, 72.0, 105.0, 130.0)
            )
            for t in probes:
                if total_s > 2.0 and frame_count > 4.0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, min(int(frame_count) - 1, max(0, int(round(t * fps)))))
                else:
                    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                if _has_flat_lower_third_banner(frame) or _has_cta_lower_third_graphic(frame):
                    hits += 1
        finally:
            cap.release()
        return 0.74 if hits >= 2 else 0.87
    except Exception:
        return 0.85


def _detect_lower_third_dodge_spans(mp4_path: Path | None, start_s: float, end_s: float) -> list[list[float]]:
    """Detect segment-relative intervals where baked-in bottom banners/captions overlap normal subtitles."""
    if mp4_path is None or not Path(mp4_path).is_file() or float(end_s) <= float(start_s) + 1.0:
        return []
    try:
        import cv2

        cap = cv2.VideoCapture(str(mp4_path))
        if not cap.isOpened():
            return []
        raw_hits: list[float] = []
        try:
            dur = float(end_s) - float(start_s)
            t = 0.5
            while t < dur - 0.5:
                cap.set(cv2.CAP_PROP_POS_MSEC, (float(start_s) + t) * 1000.0)
                ok, frame = cap.read()
                cur_t = round(t, 2)
                t += 1.0
                if not ok or frame is None:
                    continue
                if _has_flat_lower_third_banner(frame) or _has_cta_lower_third_graphic(frame):
                    raw_hits.append(cur_t)
        finally:
            cap.release()
        raw_hits.sort()
        merged: list[list[float]] = []
        for ht in raw_hits:
            s_pad = max(0.0, round(ht - 1.0, 2))
            e_pad = round(ht + 1.4, 2)
            if merged and s_pad <= merged[-1][1] + 2.5:
                merged[-1][1] = max(merged[-1][1], e_pad)
            else:
                merged.append([s_pad, e_pad])
        return merged
    except Exception:
        return []


def _snap_context_cards_first_mention(
    raw_cards: list[dict[str, Any]],
    selected_words: list[dict[str, Any]],
    sents: list[dict[str, Any]],
    *,
    chosen_i: int,
    chosen_j: int,
    start_s: float,
    end_s: float,
) -> list[dict[str, Any]]:
    """Snap context/glossary callouts to the FIRST post-bumper spoken occurrence of their headline."""
    _META_WORDS = frozenset({
        "sa", "slang", "guide", "context", "key", "stat", "money", "drama",
        "news", "the", "and", "for", "with", "what", "who", "why", "how",
    })
    body_dur = max(12.0, float(end_s) - float(start_s))
    min_rel = 4.5
    max_rel = max(min_rel + 0.5, body_dur - 6.0)
    resolved: list[dict[str, Any]] = []
    for cc in (raw_cards or [])[:3]:
        if not isinstance(cc, dict):
            continue
        head_c = re.sub(r"\s+", " ", str(cc.get("headline") or "")).strip()[:32]
        body_c = re.sub(r"\s+", " ", str(cc.get("body") or "")).strip()[:170]
        badge_c = re.sub(r"\s+", " ", str(cc.get("badge_tag") or "SLANG GUIDE")).strip()[:22]
        if len(head_c) < 2 or len(body_c) < 8:
            continue

        raw_htoks = [re.sub(r"[^a-z0-9]+", "", tok.lower()) for tok in head_c.split()]
        dist_toks = [t for t in raw_htoks if len(t) >= 4 and t not in _META_WORDS]
        if not dist_toks:
            dist_toks = [t for t in raw_htoks if len(t) >= 3 and t not in _META_WORDS]
        if not dist_toks:
            dist_toks = [t for t in raw_htoks if len(t) >= 3]

        rel_t: float | None = None
        if dist_toks and "SLANG" in badge_c.upper():
            for s_idx_c in range(max(0, chosen_i), min(len(sents), chosen_j + 1)):
                stxt = str(sents[s_idx_c].get("text") or "")
                sclean = re.sub(r"[^a-z0-9\s]+", " ", stxt.lower())
                s_a = float(sents[s_idx_c]["start"])
                s_b = float(sents[s_idx_c]["end"])
                if any(dt in sclean.split() or (len(dt) >= 4 and dt in sclean) for dt in dist_toks) and re.search(
                    r"\b(?:what'?s\s+a|what\s+is\s+a|means?|meaning|definition|description|define)\b",
                    stxt,
                    re.I,
                ):
                    in_sent_w = [
                        w for w in selected_words
                        if s_a - 0.05 <= float(w.get("start", -1)) <= s_b + 0.05
                    ]
                    hit_rel: float | None = None
                    for w in in_sent_w:
                        wclean = re.sub(r"[^a-z0-9]+", "", str(w.get("word") or w.get("text") or "").lower())
                        if wclean and any(dt == wclean or (len(dt) >= 4 and dt in wclean) for dt in dist_toks):
                            hit_rel = float(w["start"]) - float(start_s)
                            break
                    if hit_rel is None:
                        hit_rel = s_a - float(start_s)
                    if min_rel <= hit_rel <= max_rel:
                        cand_t = round(min(max_rel, max(min_rel, hit_rel + 0.15)), 2)
                        if not any(abs(cand_t - float(prev["trigger_time_s"])) < 18.0 for prev in resolved):
                            rel_t = cand_t
                            break
        if rel_t is None and dist_toks:
            word_cleans = [
                (w, re.sub(r"[^a-z0-9]+", "", str(w.get("word") or w.get("text") or "").lower()))
                for w in selected_words
            ]
            if len(dist_toks) >= 2:
                for idx_w in range(len(word_cleans)):
                    w0_start = float(word_cleans[idx_w][0]["start"])
                    win_items = [
                        item for item in word_cleans[idx_w : idx_w + 5]
                        if (float(item[0]["start"]) - w0_start) <= 3.5
                    ]
                    if len(win_items) < 2:
                        continue
                    if all(
                        any(dt == wc or (len(dt) >= 4 and dt in wc) for _, wc in win_items if wc)
                        for dt in dist_toks
                    ):
                        w0 = win_items[0][0]
                        w_rel = float(w0["start"]) - float(start_s)
                        if min_rel <= w_rel <= max_rel:
                            cand_t = round(min(max_rel, max(min_rel, w_rel + 0.15)), 2)
                            if not any(abs(cand_t - float(prev["trigger_time_s"])) < 18.0 for prev in resolved):
                                rel_t = cand_t
                                break
            if rel_t is None:
                for w, wclean in word_cleans:
                    if not wclean:
                        continue
                    if any(tok == wclean or (len(tok) >= 4 and tok in wclean) for tok in dist_toks):
                        w_rel = float(w["start"]) - float(start_s)
                        if w_rel < min_rel or w_rel > max_rel:
                            continue
                        cand_t = round(min(max_rel, max(min_rel, w_rel + 0.15)), 2)
                        if any(abs(cand_t - float(prev["trigger_time_s"])) < 18.0 for prev in resolved):
                            continue
                        rel_t = cand_t
                        break

        if rel_t is None:
            try:
                t_idx = int(cc.get("trigger_sentence_idx", -1))
            except (TypeError, ValueError):
                continue
            if not (chosen_i <= t_idx <= chosen_j):
                continue
            cand_t = round(min(max_rel, max(min_rel, float(sents[t_idx]["start"]) - float(start_s))), 2)
            if any(abs(cand_t - float(prev["trigger_time_s"])) < 18.0 for prev in resolved):
                continue
            rel_t = cand_t

        resolved.append({
            "badge_tag": badge_c,
            "headline": head_c,
            "body": body_c,
            "trigger_time_s": rel_t,
        })
    return resolved


def _lock_context_card_terms(
    selected_words: list[dict[str, Any]],
    context_cards: list[dict[str, Any]],
) -> list[str]:
    """Lock canonical SA slang/context card headlines consistently into selected_words and subtitle term_locks."""
    from klippingsa_story_overlays import _apply_term_locks_to_word

    locks: list[str] = []
    seen_low: set[str] = set()
    for cc in context_cards or []:
        if not isinstance(cc, dict):
            continue
        badge = str(cc.get("badge_tag") or "").upper()
        if "SLANG" not in badge and "CONTEXT" not in badge:
            continue
        toks = [t for t in str(cc.get("headline") or "").split() if re.sub(r"[^a-z]", "", t.lower())]
        if len(toks) != 1:
            continue
        raw_t = toks[0].strip()
        clean_low = re.sub(r"[^a-z]", "", raw_t.lower())
        if len(clean_low) < 6 or clean_low in seen_low:
            continue
        canon = raw_t.title() if raw_t.isupper() else raw_t
        seen_low.add(clean_low)
        locks.append(canon)
    if locks:
        for w in selected_words:
            orig_w = str(w.get("word") or w.get("text") or "")
            locked_w = _apply_term_locks_to_word(orig_w, locks)
            if locked_w != orig_w:
                w["word"] = locked_w
                w["text"] = locked_w
    return locks


def _select_long_passage(
    words: list[dict[str, Any]],
    *,
    source_title: str,
    publisher: str,
    mp4_path: Path | None = None,
) -> dict[str, Any] | None:
    sents = _sentence_spans(words)
    if not sents:
        return None

    is_v3_sel = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    total_avail_dur = max(0.0, float(sents[-1]["end"]) - float(sents[0]["start"]))
    true_long_src = total_avail_dur >= 360.0
    if true_long_src:
        fb_min_d = 270.0
        fb_max_d = 400.0
        fb_target_d = 330.0
        fb_floor_min = 210.0
        fb_floor_max = 400.0
        fb_floor_target = 320.0
    else:
        fb_min_d = 115.0 if is_v3_sel else 110.0
        fb_max_d = 265.0 if is_v3_sel else 320.0
        fb_target_d = 175.0 if is_v3_sel else 210.0
        fb_floor_min = 95.0
        fb_floor_max = 275.0 if is_v3_sel else 340.0
        fb_floor_target = 165.0 if is_v3_sel else 180.0

    best_span: tuple[float, int, int] | None = None
    for i in range(len(sents)):
        s_start = sents[i]["start"]
        for j in range(i + 2, len(sents)):
            s_end = sents[j]["end"]
            dur = s_end - s_start
            if dur < fb_min_d:
                continue
            if dur > fb_max_d:
                break
            chunk_txt = " ".join(sents[k]["text"] for k in range(i, j + 1))
            if _CTA_RE.search(chunk_txt):
                continue
            score = -abs(dur - fb_target_d)
            if best_span is None or score > best_span[0]:
                best_span = (score, i, j)
    if best_span is None:
        # Relax floor for tight self-contained single-topic clips
        for i in range(len(sents)):
            for j in range(i + 2, len(sents)):
                dur = sents[j]["end"] - sents[i]["start"]
                if fb_floor_min <= dur <= fb_floor_max:
                    cand = (-abs(dur - fb_floor_target), i, j)
                    if best_span is None or cand[0] > best_span[0]:
                        best_span = cand
                    break
    if best_span is None:
        print(
            f"[cloud-long] passage_reject_no_best_span publisher={publisher!r} n_sents={len(sents)} avail={total_avail_dur:.1f}s",
            flush=True,
        )
        return None

    chosen_i, chosen_j = best_span[1], best_span[2]
    pre_words = [w for k in range(chosen_i, chosen_j + 1) for w in sents[k]["words"]]
    pre_dur = max(1.0, float(sents[chosen_j]["end"]) - float(sents[chosen_i]["start"]))
    pre_wpm = len(pre_words) * 60.0 / pre_dur
    if pre_wpm < 85.0 or len(pre_words) < 220:
        print(
            f"[cloud-long] passage_reject_low_speech publisher={publisher!r} wpm={pre_wpm:.1f} words={len(pre_words)}",
            flush=True,
        )
        return None

    video_title = re.sub(r"\s+", " ", f"{publisher}: {source_title}").strip()[:94]
    topic_anchor = ""
    desc_summary = f"{publisher} unpacks the full story and heated exchange in this KlippingSA highlight."
    on_screen_show_name = ""
    cold_open_cues: list[dict[str, float]] = []
    thumbnail_quote: str | None = None
    thumbnail_badge: str = ""
    emphasis_candidates: list[str] = []
    raw_context_cards: list[dict[str, Any]] = []
    raw_tangent_ranges: list[dict[str, Any]] = []
    resolved_context_cards: list[dict[str, Any]] = []

    pool_keys = klippingsa_gemini_pool.get_api_keys()
    api_key = pool_keys[0] if pool_keys else ""
    if api_key and len(sents) >= 6:
        numbered_rows: list[str] = []
        for s in sents:
            s_txt = str(s["text"] or "")
            tags: list[str] = []
            if _PROMO_OR_CHANNEL_INTRO_RE.search(s_txt):
                tags.append("[AD/INTRO - DO NOT SELECT]")
            if _SEGMENT_PIVOT_RE.search(s_txt):
                tags.append("[GAME/SEGMENT PIVOT - HARD STOP BEFORE THIS]")
            tag = (" " + " ".join(tags)) if tags else ""
            numbered_rows.append(f"[{s['idx']}] ({s['start']:.1f}-{s['end']:.1f}s){tag} {s_txt}")
        numbered = "\n".join(numbered_rows)
        kf_jpegs = _extract_keyframe_jpegs(mp4_path)
        span_prompt = (
            "270s to 450s (4.5 to 7.5 minutes — ideal 300s to 400s covering setup -> escalation -> confrontation/receipts -> decisive payoff; OR HARD STOP >= 165s right BEFORE any drinking game, 'two truths and a lie', or segment pivot — NEVER pad with game filler!)"
            if true_long_src
            else ("220s to 380s (3.7 to 6.3 minutes of focused high-retention drama — HARD STOP before any game/segment pivot rather than padding with filler!)" if total_avail_dur >= 260.0 else "135s to 240s (ideal 150s to 210s — strictly ONE cohesive viral debate/story with ZERO topic drift!)")
        )
        range_rule = (
            "spanning 270s to 450s (or stopping cleanly at >=165s right BEFORE any game/segment pivot!) covering setup -> escalation -> confrontation/receipts -> decisive payoff with ZERO drinking-game or off-topic filler"
            if true_long_src
            else ("spanning 220s to 380s (HARD STOP before any game/segment pivot!) covering the FULL story with ZERO filler" if total_avail_dur >= 260.0 else "spanning 135s to 240s with HARD STOP AT TOPIC PIVOT")
        )
        card_rule = (
            "cap to 2 to 4 well-spaced cards (>= 40s apart)"
            if true_long_src
            else "cap to 1 to 2 cards on clips < 180s (2 to 3 on >= 180s), well-spaced (>= 25s apart)"
        )
        prompt = (
            f"You are programming ONE gripping, high-retention 16:9 KlippingSA YouTube episode ({span_prompt}). "
            "Given numbered sentences with start/end timestamps from a South African streamer, celebrity, YouTuber, or podcast video "
            "(plus optional studio keyframes showing the actual hosts/set logo on screen), select:\n"
            "0) Quality filter FIRST: set is_boring_vlog=true and drama_viability < 50 if the transcript is casual errands, T-shirt/mall shopping, "
            "parking-garage walking, gaming filler, incoherent/unintelligible non-English ASR gibberish, voting/ballot/election/parliamentary-politics debates, medical/cosmetic surgery or financial lectures ('plastic surgeon', 'pay for procedures', 'spoiling votes'), OR generic evergreen relationship/dating/gender-war banter "
            "(e.g., 'shoots his shot', 'men avoiding marriage', 'dating your friend\\'s ex', 'calling friends baby', 'gossiping with your partner') with ZERO named SA celebrity, influencer, YouTuber, streamer, reality show, or active scandal.\n"
            f"1) topic_anchor (3-8 words naming the single core debate), [start_sentence_idx .. end_sentence_idx] {range_rule}, and topic_boundary_check (one sentence confirming end_sentence_idx is still on topic_anchor):\n"
            "   - SINGLE-TOPIC COHESION OVER FILLER: Keep related escalation, reactions, and receipts inside the same core story; HARD STOP BEFORE GAME/SEGMENT PIVOTS (e.g., sponsor reads, video games, 'two truths and a lie', drinking-game rules, 'OK, cool. Um...', 'calling your close friends', 'let\\'s talk about', 'next question', or next-segment transitions) — NEVER let a new segment or producer game bleed past end_sentence_idx!\n"
            "   - STRICTLY SKIP INTROS & PRODUCT PROMOS: NEVER start inside a YouTuber greeting ('welcome back to my channel'), skincare/hair/merch pitch, sponsorship read, 'use my code', or 'link in description' ([AD/INTRO - DO NOT SELECT]); set start_sentence_idx strictly AFTER the promo/intro ends once the drama begins!\n"
            "   - start_sentence_idx MUST open cleanly on a complete thought (NEVER 'And...', 'But...', 'So...', 'Anyways...', 'Okay', 'Yeah', or a mid-sentence fragment).\n"
            "   - end_sentence_idx MUST finish on a clean, decisive completed thought or punchline ending with '.', '!', or '?' (NEVER 'I mean, I have the—' or dangling unfinished sentences!).\n"
            "2) cold_open_sentence_indices: select 1 to 3 CONSECUTIVE sentences (4.8s to 7.4s) strictly from the CLIMAX REACTION zone (60%-88% of the clip, NEVER the very first 5s opening line or final 15s punchline) picking the SINGLE loudest, highest-stakes accusation, argument, or confrontational clash ending at a clean vocal pause (>=0.14s clean lead and tail breathing room so words never clip). STRICTLY FORBIDDEN: mild conversational meta-talk ('No, but I\\'m just saying...', 'you are framing the fact...'), stuttering false starts ('I- I\\'m...', 'The- the...'), mid-laugh cuts, filler openers ('Um...', 'Like...', 'Yeah...'), calm setup questions ('dating in our lobby', 'What\\'s the age of younger?', 'What\\'s a ...?', 'How do you spell ...?'), or spoiling the closing punchline.\n"
            "3) emphasis_quotes: 3 or 4 short VERBATIM 3 to 6 word peak-drama quotes copied word-for-word from inside [start_sentence_idx .. end_sentence_idx] for bold mid-episode emphasis subtitles.\n"
            "4) thumbnail_quote: ONE ultra-punchy 2 to 4 word VERBATIM or tight shock hook copied word-for-word from inside [start_sentence_idx .. end_sentence_idx] MATCHING THE ACTUAL SPEAKERS AND MAIN FEUD ON CAMERA WITH SPECIFIC STAKES, NUMBERS, OR SHOCK (prefer 3 words, preserve `?` or `!`; e.g., 'YOU\\'RE JUST 36?!', 'NO MYZTRO MONEY!') — NEVER generic relationship clichés or advice like 'SORT YOUR LIFE OUT', 'FIGURE IT OUT', 'LOVE RELATIONSHIPS ARE TOUGH', or 'THE GUY MAKES IT CLEAR'! Also provide thumbnail_badge: 2 uppercase words (optional metadata).\n"
            "5) video_title: PROVEN KLIPPINGSA / CLIPPED-SA FORMULA ONLY — ALWAYS structure as `<Named SA Star/Show A> <ALL-CAPS ACTION VERB: EXPOSES / CALLS OUT / RESPONDS TO / CLAPS BACK AT / GRILLS / VS> <Person B / Scandal> | \"SHORT QUOTE\"` (e.g., `Naqueeda EXPOSES Cyan Boujee | \"I Was Attacked\"`, `Domingos EXPOSES SASMA Awards | \"CAMPAIGN STRATEGY\"`, `L-Tido CALLS OUT Fake Blessers | \"36 & BROKE\"`). SPEAKER-ROLE DIRECTION CHECK: NEVER invert who is grilling whom — only write `<A> GRILLS <B>` if A is actively interrogating/accusing B (if B/hosts grill A, write `<B> GRILLS <A>` or `Hosts CONFRONT <A>`!). STRICTLY FORBIDDEN: first-person pronouns (`Why I Have...`, `My Story...`), essay/lecture headers (`Why You Pay...`, `Why Spoiling...`, `How To...`), and unknown clip-channel suffixes (`| Rewind Streams RSA`); ALSO FORBIDDEN: writing '(ft. <Celebrity>)' or 'with <Celebrity>' unless that celebrity is physically an in-studio guest on camera, and NEVER mention MacG unless MacG is on screen or speaking — credit sub-show (`Spreading Humours`, `Read The Room`) when visible!; ONLY mask genuine profanity like F*CK/B*TCH — NEVER put `*` inside SA slang like Gudzumela or popayi; max 74 chars, NEVER cut mid-word, NO #Shorts tag).\n"
            "6) on_screen_show_name: exact show/podcast name visibly shown on the set banner/logo in keyframes (e.g. 'New Gen Podcast'), or '' if same as publisher.\n"
            f"7) context_cards: {card_rule}, ONLY for genuine SA Vernacular / Township Slang (e.g., Gudzumela, Mkhaba, Popayi, NSFAS) using `badge_tag='SLANG GUIDE'`, `headline`, ONE crisp 10-18 word `body`, `trigger_sentence_idx`. STRICTLY FORBIDDEN: explaining self-explanatory English jokes or puns (NEVER emit cards for 'STARTUP GUDZUMELA', 'FAKE BLESSER', etc.)! Define slang STRICTLY from how the speakers explain/use it.\n"
            "8) description_summary: crisp 2-sentence episode summary grounded ONLY in what the visible hosts/speakers actually say and discuss.\n"
            "9) cut_tangent_ranges: identify 1 to 2 genuine 8s to 28s pacing drags strictly inside [start_sentence_idx+2 .. end_sentence_idx-2] — specifically repetitive letter-by-letter spelling loops (e.g., G-U-D-Z-U-M-E-L-A spelling confusion), stalling filler (\"wait, yo, wait\"), and episode-outline meta-chatter (e.g., \"let's end with GTA / we're still classifying\") — while NEVER cutting comedic roasts or named SA celebrity setup sentences (Cyan Boujee, DJ Myztro)!\n"
            f"Publisher: {publisher} | Original title: {source_title}\n"
            f"Sentences:\n{numbered[:45000]}"
        )
        schema = {
            "type": "object",
            "properties": {
                "drama_viability": {"type": "integer"},
                "is_boring_vlog": {"type": "boolean"},
                "topic_anchor": {"type": "string"},
                "start_sentence_idx": {"type": "integer"},
                "end_sentence_idx": {"type": "integer"},
                "topic_boundary_check": {"type": "string"},
                "cold_open_sentence_indices": {"type": "array", "items": {"type": "integer"}},
                "emphasis_quotes": {"type": "array", "items": {"type": "string"}},
                "thumbnail_quote": {"type": "string"},
                "thumbnail_badge": {"type": "string"},
                "video_title": {"type": "string"},
                "on_screen_show_name": {"type": "string"},
                "context_cards": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "badge_tag": {"type": "string"},
                            "headline": {"type": "string"},
                            "body": {"type": "string"},
                            "trigger_sentence_idx": {"type": "integer"},
                        },
                        "required": ["badge_tag", "headline", "body", "trigger_sentence_idx"],
                    },
                },
                "description_summary": {"type": "string"},
                "cut_tangent_ranges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "start_sentence_idx": {"type": "integer"},
                            "end_sentence_idx": {"type": "integer"},
                            "reason": {"type": "string"},
                        },
                        "required": ["start_sentence_idx", "end_sentence_idx", "reason"],
                    },
                },
            },
            "required": [
                "drama_viability",
                "is_boring_vlog",
                "topic_anchor",
                "start_sentence_idx",
                "end_sentence_idx",
                "topic_boundary_check",
                "cold_open_sentence_indices",
                "emphasis_quotes",
                "thumbnail_quote",
                "video_title",
                "on_screen_show_name",
                "context_cards",
                "description_summary",
            ],
        }
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for jpeg_bytes in kf_jpegs[:2]:
            parts.append({
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(jpeg_bytes).decode("ascii"),
                }
            })
        parsed: dict[str, Any] = {}
        used_sel_model = ""
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        try:
            raw, sel_model, _sel_key = klippingsa_gemini_pool.generate_content(
                payload,
                primary_key=api_key,
                timeout=60.0,
            )
            txt = klippingsa_gemini_pool.extract_text(raw)
            cand_parsed = json.loads(txt) if txt else {}
            if isinstance(cand_parsed, dict) and "start_sentence_idx" in cand_parsed:
                parsed = cand_parsed
                used_sel_model = sel_model
        except (OSError, ValueError, TypeError, urllib.error.URLError, TimeoutError, RuntimeError) as exc_sel:
            print(f"[cloud-long] passage_llm_warn err={type(exc_sel).__name__}: {str(exc_sel)[:160]}", flush=True)
            parsed = {}
        if not parsed:
            fb_gen_cfg = {k: v for k, v in payload["generationConfig"].items() if k not in ("responseJsonSchema", "thinkingConfig")}
            fb_payload = {**payload, "generationConfig": fb_gen_cfg}
            try:
                raw_fb, sel_model_fb, _ = klippingsa_gemini_pool.generate_content(
                    fb_payload,
                    primary_key=api_key,
                    timeout=60.0,
                )
                txt_fb = klippingsa_gemini_pool.extract_text(raw_fb)
                m_fb = re.search(r"\{.*\}", txt_fb, re.S) if txt_fb else None
                cand_fb = json.loads(m_fb.group(0)) if m_fb else {}
                if isinstance(cand_fb, dict) and "start_sentence_idx" in cand_fb:
                    parsed = cand_fb
                    used_sel_model = sel_model_fb
            except (OSError, ValueError, TypeError, urllib.error.URLError, TimeoutError, RuntimeError) as exc_fb:
                print(f"[cloud-long] passage_llm_fb_warn err={type(exc_fb).__name__}: {str(exc_fb)[:160]}", flush=True)
                parsed = {}
        if not parsed:
            print(f"[cloud-long] passage_reject_llm_empty publisher={publisher!r}", flush=True)
            return None
        if isinstance(parsed, dict) and parsed:
            try:
                viability = int(parsed.get("drama_viability", 80) or 80)
                if parsed.get("is_boring_vlog") is True or viability < 65:
                    print(
                        f"[cloud-long] passage_reject_low_drama publisher={publisher!r} "
                        f"viability={viability} boring_vlog={parsed.get('is_boring_vlog')}",
                        flush=True,
                    )
                    return None
                si = int(parsed.get("start_sentence_idx", -1))
                ei = int(parsed.get("end_sentence_idx", -1))
                if 0 <= si < len(sents) - 1 and ei >= len(sents):
                    raw_ei = ei
                    ei = len(sents) - 1
                    print(
                        f"[cloud-long] llm_span_clamped_ei publisher={publisher!r} si={si} raw_ei={raw_ei} ei={ei} n_sents={len(sents)}",
                        flush=True,
                    )
                topic_anchor = re.sub(r"\s+", " ", str(parsed.get("topic_anchor") or "")).strip()[:64]
                min_arc_dur = 225.0 if true_long_src else (185.0 if total_avail_dur >= 260.0 else 110.0)
                max_arc_dur = 465.0 if true_long_src else (390.0 if total_avail_dur >= 260.0 else (275.0 if is_v3_sel else 360.0))
                raw_dur = 0.0
                orig_ei = ei
                if 0 <= si < ei < len(sents):
                    si, ei = _trim_promo_and_intro_bounds(sents, si, ei)
                    orig_ei = ei
                    raw_dur = float(sents[ei]["end"]) - float(sents[si]["start"])
                    while ei > si + 2 and (float(sents[ei]["end"]) - float(sents[si]["start"])) > max_arc_dur:
                        ei -= 1
                    pivot_blocked = False
                    if 45.0 <= raw_dur < min_arc_dur:
                        while ei + 1 < len(sents) and (float(sents[ei]["end"]) - float(sents[si]["start"])) < min_arc_dur:
                            nxt_txt = str(sents[ei + 1].get("text") or "")
                            if _SEGMENT_PIVOT_RE.search(nxt_txt) or _PROMO_OR_CHANNEL_INTRO_RE.search(nxt_txt):
                                pivot_blocked = True
                                break
                            nxt_span = float(sents[ei + 1]["end"]) - float(sents[si]["start"])
                            if nxt_span > max_arc_dur:
                                break
                            ei += 1
                    span_dur = float(sents[ei]["end"]) - float(sents[si]["start"])
                    effective_min = 165.0 if pivot_blocked else min_arc_dur
                    if not (effective_min <= span_dur <= max_arc_dur):
                        print(
                            f"[cloud-long] passage_reject_span_bounds publisher={publisher!r} "
                            f"span={span_dur:.1f}s min={effective_min:.0f}s",
                            flush=True,
                        )
                        return None
                    chosen_i, chosen_j = si, ei
                else:
                    print(
                        f"[cloud-long] passage_reject_idx_bounds publisher={publisher!r} si={si} ei={ei} n_sents={len(sents)} model={used_sel_model or 'none'}",
                        flush=True,
                    )
                    return None
                raw_show = re.sub(r"\s+", " ", str(parsed.get("on_screen_show_name") or "")).strip()[:48]
                on_screen_show_name = _resolve_display_publisher(publisher, raw_show)
                gt = re.sub(r"#shorts\b", "", str(parsed.get("video_title") or ""), flags=re.I).strip()
                if raw_show:
                    gt = re.sub(
                        rf"\s*\|\s*{re.escape(raw_show)}\b.*$",
                        "",
                        gt,
                        flags=re.I,
                    ).strip()
                if len(gt) >= 12:
                    video_title = gt[:94]
                gs = re.sub(r"\s+", " ", str(parsed.get("description_summary") or "")).strip()
                if len(gs) >= 24:
                    desc_summary = _trim_clean_clause(gs, 420, ensure_terminal=True)
                tq_preview = re.sub(r"\s+", " ", str(parsed.get("thumbnail_quote") or "")).strip()
                video_title = _sanitize_long_title(
                    video_title,
                    publisher=publisher,
                    on_screen_show=on_screen_show_name,
                    topic_anchor=topic_anchor,
                    thumbnail_quote=tq_preview,
                )
                c_idxs = [
                    int(idx) for idx in (parsed.get("cold_open_sentence_indices") or [])
                    if isinstance(idx, int) and chosen_i <= idx <= chosen_j
                ]
                _TRAILING_CONNECTORS = frozenset({
                    "so", "and", "or", "but", "because", "if", "that", "to", "of", "for", "with", "like", "when", "then",
                })
                _SETUP_Q_RE = re.compile(
                    r"\b(?:what'?s\s+(?:a|the\s+age)|what\s+is\s+a|how\s+do\s+you\s+spell|how\s+old\s+is|wait,?\s+how\s+did\s+we|dating\s+in\s+our\s+lobby|i'?m\s+just\s+saying|you\s+are\s+framing|whatever\s+happens\s+on\s+the\s+show|two\s+truths\s+and\s+a\s+lie)\b",
                    re.I,
                )
                seen_ci: set[int] = set()
                ordered_c_idxs = [ci for ci in c_idxs if not (ci in seen_ci or seen_ci.add(ci))]
                if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" and ordered_c_idxs:
                    arc_s0 = float(sents[chosen_i]["start"])
                    arc_e0 = float(sents[chosen_j]["end"])
                    arc_dur_c = arc_e0 - arc_s0
                    min_open_floor = (arc_s0 + max(6.0, 0.04 * arc_dur_c)) if arc_dur_c >= 60.0 else arc_s0
                    max_open_ceil = min(arc_e0 - 15.0, arc_s0 + 0.84 * arc_dur_c) if arc_dur_c >= 60.0 else max(arc_s0 + 25.0, arc_e0 - 2.0)
                    valid_idx = sorted(
                        ci for ci in ordered_c_idxs
                        if float(sents[ci]["start"]) >= min_open_floor and float(sents[ci]["end"]) <= max_open_ceil
                    )
                    runs: list[list[int]] = []
                    for ci in valid_idx:
                        if not runs:
                            runs.append([ci])
                            continue
                        prev_end = float(sents[runs[-1][-1]]["end"])
                        cur_start = float(sents[ci]["start"])
                        cur_end = float(sents[ci]["end"])
                        if (ci - runs[-1][-1] <= 2 and (cur_start - prev_end) <= 1.25
                                and (cur_end - float(sents[runs[-1][0]]["start"])) <= 7.6):
                            runs[-1].append(ci)
                        else:
                            runs.append([ci])
                    merged_runs: list[tuple[float, float, str, float, float]] = []
                    for run in runs:
                        lo_i, hi_i = run[0], run[-1]
                        while (float(sents[hi_i]["end"]) - float(sents[lo_i]["start"])) < 4.5:
                            extended = False
                            if (hi_i + 1 <= chosen_j
                                    and float(sents[hi_i + 1]["end"]) <= max_open_ceil
                                    and (float(sents[hi_i + 1]["start"]) - float(sents[hi_i]["end"])) <= 1.25
                                    and (float(sents[hi_i + 1]["end"]) - float(sents[lo_i]["start"])) <= 7.6):
                                hi_i += 1
                                extended = True
                            elif (lo_i - 1 >= chosen_i
                                    and float(sents[lo_i - 1]["start"]) >= min_open_floor
                                    and (float(sents[lo_i]["start"]) - float(sents[lo_i - 1]["end"])) <= 1.25
                                    and (float(sents[hi_i]["end"]) - float(sents[lo_i - 1]["start"])) <= 7.6):
                                lo_i -= 1
                                extended = True
                            if not extended:
                                break
                        end_toks = re.findall(r"[a-z0-9']+", str(sents[hi_i]["text"] or "").lower())
                        if not end_toks or end_toks[-1] in _TRAILING_CONNECTORS:
                            continue
                        cs, ce = float(sents[lo_i]["start"]), float(sents[hi_i]["end"])
                        run_txt = " ".join(str(sents[k]["text"] or "") for k in range(lo_i, hi_i + 1)).strip()
                        if _SETUP_Q_RE.search(run_txt) or _PROMO_OR_CHANNEL_INTRO_RE.search(run_txt):
                            continue
                        prev_ends_c = [float(w["end"]) for w in words if float(w["end"]) <= cs + 0.001]
                        lead_gap = (cs - max(prev_ends_c)) if prev_ends_c else 0.50
                        nxt_starts = [float(w["start"]) for w in words if float(w["start"]) >= ce - 0.001]
                        trail_gap = (min(nxt_starts) - ce) if nxt_starts else 0.50
                        if 3.8 <= (ce - cs) <= 7.6:
                            merged_runs.append((cs, ce, run_txt, lead_gap, trail_gap))
                    if merged_runs:
                        title_toks = {
                            t for t in re.findall(r"[a-z0-9]{4,}", video_title.lower())
                        }
                        best_cs, best_ce, _, _, _ = max(
                            merged_runs,
                            key=lambda pair: (
                                pair[3] >= 0.12 and pair[4] >= 0.14,
                                pair[4] >= 0.14,
                                5.0 <= (pair[1] - pair[0]) <= 7.2,
                                bool(pair[2].rstrip("\"'”’").endswith(("!", "?")))
                                or bool(title_toks.intersection(re.findall(r"[a-z0-9]{4,}", pair[2].lower()))),
                                -(abs((pair[1] - pair[0]) - 6.0)),
                            ),
                        )
                        cold_open_cues.append({"start": best_cs, "end": best_ce})
                if not cold_open_cues:
                    for ci in ordered_c_idxs:
                        sent_txt = str(sents[ci]["text"] or "").strip()
                        sent_toks = re.findall(r"[a-z0-9']+", sent_txt.lower())
                        if not sent_toks or sent_toks[-1] in _TRAILING_CONNECTORS or _SETUP_Q_RE.search(sent_txt) or _PROMO_OR_CHANNEL_INTRO_RE.search(sent_txt):
                            continue
                        cs, ce = float(sents[ci]["start"]), float(sents[ci]["end"])
                        if 2.0 <= (ce - cs) <= 12.0:
                            cold_open_cues.append({"start": cs, "end": ce})
                print(
                    f"[cloud-long] llm_span model={used_sel_model or 'none'} si={si} orig_ei={orig_ei} ei={ei} "
                    f"raw_dur={raw_dur:.1f}s chosen={chosen_i}..{chosen_j} "
                    f"final_dur={float(sents[chosen_j]['end']) - float(sents[chosen_i]['start']):.1f}s "
                    f"topic={topic_anchor!r} cold_open_cues={cold_open_cues}",
                    flush=True,
                )
                raw_eq = parsed.get("emphasis_quotes") or []
                if isinstance(raw_eq, list):
                    emphasis_candidates = [str(item).strip() for item in raw_eq if str(item or "").strip()]
                raw_tq = str(parsed.get("thumbnail_quote") or "").strip()
                if raw_tq:
                    from klippingsa_thumbnail import FILLER, words as norm_words
                    tq_words = norm_words(raw_tq)
                    body_toks = norm_words(" ".join(sents[k]["text"] for k in range(chosen_i, chosen_j + 1)))
                    if 3 <= len(tq_words) <= 5 and not any(f in " ".join(tq_words) for f in FILLER):
                        n_tq = len(tq_words)
                        if any(body_toks[x:x + n_tq] == tq_words for x in range(max(0, len(body_toks) - n_tq + 1))):
                            thumbnail_quote = raw_tq
                raw_tb = re.sub(r"\s+", " ", str(parsed.get("thumbnail_badge") or "")).strip().upper()[:22]
                if raw_tb and 2 <= len(raw_tb.split()) <= 3:
                    thumbnail_badge = raw_tb
                raw_cc = parsed.get("context_cards") or []
                if isinstance(raw_cc, list):
                    raw_context_cards = [c for c in raw_cc if isinstance(c, dict)]
                raw_tr = parsed.get("cut_tangent_ranges") or []
                if isinstance(raw_tr, list):
                    raw_tangent_ranges = [t for t in raw_tr if isinstance(t, dict)]
            except (KeyError, ValueError, TypeError) as exc_parse:
                print(
                    f"[cloud-long] passage_parse_err publisher={publisher!r} model={used_sel_model or 'none'} err={type(exc_parse).__name__}: {str(exc_parse)[:160]}",
                    flush=True,
                )

    from cut_scorer import is_inside_word, sentence_completeness

    _BAD_OPEN_TOKENS = frozenset({
        "anyways", "anyway", "ways", "um", "uh", "erm", "okay", "ok", "yeah", "nah", "well",
        "and", "but", "so", "or", "because", "then", "also", "like",
    })
    _DANGLING_END_TOKENS = frozenset({
        "a", "an", "and", "are", "as", "at", "be", "because", "but", "by", "for",
        "from", "had", "has", "have", "if", "in", "into", "is", "like", "my", "of",
        "on", "or", "our", "so", "that", "the", "their", "this", "to", "was", "were",
        "when", "while", "although", "who", "whom", "whose", "which", "with", "your",
    })

    open_min_dur = 95.0
    while chosen_i + 3 < chosen_j:
        open_txt = str(sents[chosen_i]["text"] or "").strip()
        first_tok = re.sub(r"[\W_]+", "", (open_txt.split() or [""])[0]).casefold()
        if first_tok not in _BAD_OPEN_TOKENS and not open_txt.lower().startswith(("so yeah", "i mean,")):
            break
        nxt_dur = float(sents[chosen_j]["end"]) - float(sents[chosen_i + 1]["start"])
        if nxt_dur < open_min_dur:
            break
        chosen_i += 1

    def _sent_start_t(idx_i: int) -> float:
        sw = sents[idx_i].get("words") or []
        return float(sw[0]["start"]) if sw else float(sents[idx_i].get("start", 0.0))

    def _sent_end_t(idx_j: int) -> float:
        sw = sents[idx_j].get("words") or []
        return float(sw[-1]["end"]) if sw else float(sents[idx_j].get("end", 0.0))

    def _sent_end_gap(idx_j: int) -> float:
        w_end = _sent_end_t(idx_j)
        nxt = [float(w["start"]) for w in words if float(w["start"]) >= w_end - 0.001]
        return (min(nxt) - w_end) if nxt else 0.50

    def _is_clean_end_sent(idx_j: int) -> bool:
        stxt = str(sents[idx_j]["text"] or "").strip()
        if not stxt.rstrip("\"'”’").endswith((".", "!", "?")):
            return False
        toks = stxt.split()
        if len(toks) < 9 and stxt.lower().startswith(("i mean,", "wait,", "actually,", "like,", "so,")):
            return False
        last_tok = re.sub(r"[\W_]+", "", (toks or [""])[-1]).casefold()
        return bool(last_tok and last_tok not in _DANGLING_END_TOKENS)

    end_min_dur = 95.0
    end_max_dur = 410.0 if true_long_src else (340.0 if total_avail_dur >= 260.0 else (285.0 if is_v3_sel else 360.0))
    base_end = _sent_end_t(chosen_j)
    if _sent_end_gap(chosen_j) < 0.38 or is_inside_word(base_end, words) or not _is_clean_end_sent(chosen_j):
        base_start = _sent_start_t(chosen_i)
        picked_clean = False
        for req_gap in (0.38, 0.24, 0.14):
            for delta in (-1, -2, 1, -3, 2):
                cand_j = chosen_j + delta
                if chosen_i + 2 <= cand_j < len(sents):
                    cand_end = _sent_end_t(cand_j)
                    cand_dur = cand_end - base_start
                    if (
                        end_min_dur <= cand_dur <= end_max_dur
                        and _sent_end_gap(cand_j) >= req_gap
                        and _is_clean_end_sent(cand_j)
                        and not is_inside_word(cand_end, words)
                    ):
                        chosen_j = cand_j
                        picked_clean = True
                        break
            if picked_clean or _sent_end_gap(chosen_j) >= req_gap and _is_clean_end_sent(chosen_j) and not is_inside_word(_sent_end_t(chosen_j), words):
                break
    if not sentence_completeness(str(sents[chosen_j]["text"] or ""))[0]:
        base_start = _sent_start_t(chosen_i)
        best_sc_j: tuple[float, int] | None = None
        for delta in (-1, 1, -2, 2, -3, 3, -4, 4, -5, 5, -6, 6):
            cand_j = chosen_j + delta
            if chosen_i + 2 <= cand_j < len(sents):
                cand_end = _sent_end_t(cand_j)
                cand_dur = cand_end - base_start
                if (
                    end_min_dur <= cand_dur <= end_max_dur
                    and not is_inside_word(cand_end, words)
                    and sentence_completeness(str(sents[cand_j]["text"] or ""))[0]
                ):
                    gap_sc = _sent_end_gap(cand_j)
                    if best_sc_j is None or gap_sc > best_sc_j[0]:
                        best_sc_j = (gap_sc, cand_j)
        if best_sc_j is not None:
            chosen_j = best_sc_j[1]

    selected_words = [w for k in range(chosen_i, chosen_j + 1) for w in (sents[k].get("words") or [])]
    if not selected_words:
        return None
    raw_start_s = float(selected_words[0]["start"])
    prev_ends = [float(w["end"]) for w in words if float(w["end"]) <= raw_start_s + 0.001]
    if prev_ends:
        avail_lead = max(0.0, raw_start_s - max(prev_ends) - 0.03)
        start_s = max(0.0, raw_start_s - min(0.14, avail_lead * 0.55))
    else:
        start_s = max(0.0, raw_start_s - 0.14)
    if is_inside_word(start_s, words):
        start_s = raw_start_s
    raw_end_s = float(selected_words[-1]["end"])
    next_starts = [float(w["start"]) for w in words if float(w["start"]) >= raw_end_s - 0.001]
    if next_starts:
        avail_tail = max(0.0, min(next_starts) - raw_end_s - 0.03)
        tail_pad = min(1.45, avail_tail * 0.94)
    else:
        tail_pad = 0.85
    end_s = raw_end_s + tail_pad
    if is_inside_word(end_s, words):
        end_s = raw_end_s
    span_wpm = len(selected_words) * 60.0 / max(1.0, end_s - start_s)
    if span_wpm < 85.0 or len(selected_words) < 220:
        print(
            f"[cloud-long] passage_reject_low_speech_post publisher={publisher!r} wpm={span_wpm:.1f} words={len(selected_words)}",
            flush=True,
        )
        return None
    norm_tok = lambda value: re.sub(r"[\W_]+", "", str(value).casefold())
    span_tokens = [norm_tok(w.get("word") or "") for w in selected_words]
    verified_emphasis: list[str] = []
    for cand_q in emphasis_candidates:
        target_q = [norm_tok(tok) for tok in str(cand_q).split()]
        if not (3 <= len(target_q) <= 6) or not all(target_q):
            continue
        m_len = len(target_q)
        if any(span_tokens[idx:idx + m_len] == target_q for idx in range(len(span_tokens) - m_len + 1)):
            verified_emphasis.append(cand_q)
            if len(verified_emphasis) >= 4:
                break
    if thumbnail_quote is None and (verified_emphasis or video_title):
        from klippingsa_thumbnail import FILLER, words as norm_words

        _LEADING_CONJ = frozenset({"or", "and", "but", "so", "because", "that", "which", "with", "of", "to", "for"})
        body_toks = norm_words(" ".join(sents[k]["text"] for k in range(chosen_i, chosen_j + 1)))
        promo_cands: list[str] = list(verified_emphasis)
        promo_cands.extend(re.findall(r"[“\"‘]([^”\"’]{6,60})[”\"’]", video_title))
        for p_cand in promo_cands:
            pt = norm_words(p_cand)
            if not (3 <= len(pt) <= 5) or pt[0] in _LEADING_CONJ or any(f in " ".join(pt) for f in FILLER):
                continue
            n_pt = len(pt)
            if any(body_toks[x:x + n_pt] == pt for x in range(max(0, len(body_toks) - n_pt + 1))):
                thumbnail_quote = p_cand.strip()
                break
    full_text = " ".join(w["word"] for w in selected_words)
    if (end_s - start_s) >= 75.0:
        min_f = start_s + 20.0
        ceil_f = end_s - 25.0
        cold_open_cues = [
            cue for cue in cold_open_cues
            if float(cue.get("start", 0.0)) >= min_f and float(cue.get("end", 0.0)) <= ceil_f
        ]
    elif (end_s - start_s) >= 60.0:
        arc_d_f = end_s - start_s
        min_f = start_s + max(6.0, 0.04 * arc_d_f)
        ceil_f = min(end_s - 15.0, start_s + 0.84 * arc_d_f)
        cold_open_cues = [
            cue for cue in cold_open_cues
            if float(cue.get("start", 0.0)) >= min_f and float(cue.get("end", 0.0)) <= ceil_f
        ]
    if not thumbnail_badge:
        vt_low = video_title.lower()
        if "blesser" in vt_low or "gudzumela" in vt_low:
            thumbnail_badge = "FAKE BLESSER?"
        elif any(k in vt_low for k in ("expose", "receipt", "lie", "scam")):
            thumbnail_badge = "EXPOSED LIVE"
        elif any(k in vt_low for k in ("clap", "respond", "react")):
            thumbnail_badge = "CLAPBACK"
        elif any(k in vt_low for k in ("arrest", "court", "jail", "case")):
            thumbnail_badge = "CASE FILE"
        else:
            thumbnail_badge = "TWO SIDES"
    resolved_context_cards = _snap_context_cards_first_mention(
        raw_context_cards,
        selected_words,
        sents,
        chosen_i=chosen_i,
        chosen_j=chosen_j,
        start_s=start_s,
        end_s=end_s,
    )
    term_locks = _lock_context_card_terms(selected_words, resolved_context_cards)
    if term_locks:
        full_text = " ".join(w["word"] for w in selected_words)
    body_drop_ranges: list[list[float]] = []
    _META_TANGENT_RE = re.compile(
        r"(?:wait,?\s*how\s+did\s+we\s+get|how\s+did\s+we\s+get\s+(?:here|there)|what\s+were\s+we\s+(?:saying|talking)|let'?s\s+end)",
        re.I,
    )
    for tr in (raw_tangent_ranges or [])[:2]:
        try:
            ti = int(tr.get("start_sentence_idx", -1))
            te = int(tr.get("end_sentence_idx", -1))
        except (TypeError, ValueError):
            continue
        if not ((chosen_i + 2) <= ti <= te <= (chosen_j - 2) and 0 <= ti <= te < len(sents)):
            continue
        while ti - 1 >= chosen_i + 2 and _META_TANGENT_RE.search(str(sents[ti - 1].get("text") or "")):
            ti -= 1
        sent_a = float(sents[ti]["start"])
        sent_b = float(sents[te]["end"])
        prev_w_end = max((float(w["end"]) for w in selected_words if float(w["end"]) <= sent_a + 0.001), default=start_s)
        nxt_w_start = min((float(w["start"]) for w in selected_words if float(w["start"]) >= sent_b - 0.001), default=end_s)
        if (sent_a - prev_w_end) < 0.06 or (nxt_w_start - sent_b) < 0.06:
            continue
        ds = round(sent_a - start_s, 2)
        de = round(sent_b - start_s, 2)
        dropped_so_far = sum(r[1] - r[0] for r in body_drop_ranges)
        min_keep_floor = 145.0 if true_long_src else 95.0
        if 8.0 <= (de - ds) <= 32.0 and ((end_s - start_s) - dropped_so_far - (de - ds)) >= min_keep_floor:
            body_drop_ranges.append([ds, de])
    # Skip repeating exact cold-open slice verbatim inside the body when it sits cleanly past the opening
    min_keep_co = 145.0 if true_long_src else 95.0
    for co_c in (cold_open_cues or []):
        cs_co = float(co_c.get("start", 0.0) or 0.0)
        ce_co = float(co_c.get("end", 0.0) or 0.0)
        if cs_co >= start_s + 14.0 and ce_co <= end_s - 4.0 and 2.5 <= (ce_co - cs_co) <= 10.0:
            ds_co = round(cs_co - start_s, 2)
            de_co = round(ce_co - start_s, 2)
            dropped_so_far = sum(r[1] - r[0] for r in body_drop_ranges)
            if ((end_s - start_s) - dropped_so_far - (de_co - ds_co)) >= min_keep_co:
                if not any(min(de_co, float(r[1])) > max(ds_co, float(r[0])) for r in body_drop_ranges):
                    body_drop_ranges.append([ds_co, de_co])
    print(f"[long_tangent_drops] count={len(body_drop_ranges)} ranges={body_drop_ranges}", flush=True)
    return {
        "start": start_s,
        "end": end_s,
        "duration": round(end_s - start_s, 3),
        "text": full_text,
        "evidence_quote": _pick_evidence_quote(selected_words),
        "cold_open_cues": cold_open_cues,
        "emphasis_quotes": verified_emphasis,
        "thumbnail_quote": thumbnail_quote,
        "thumbnail_badge": thumbnail_badge,
        "body_drop_ranges": body_drop_ranges,
        "term_locks": term_locks,
        "video_title": video_title,
        "topic_anchor": topic_anchor,
        "on_screen_show_name": on_screen_show_name,
        "context_cards": resolved_context_cards,
        "description_summary": desc_summary,
    }


_WEAK_TITLE_START_RE = re.compile(
    r"^(?:why\s+(?:i|my|we|you\s+(?:pay|should|need|can'?t|are))\b|(?:i|my|we)\s+\w+|how\s+to\b)",
    re.I,
)
_OBSCURE_CLIPPER_SUFFIX_RE = re.compile(
    r"\s*\|\s*(?:Rewind\s+Streams(?:\s+RSA)?|SA\s+Clips|Mzansi\s+Clips|Sip\s*&\s*Relax|"
    r"Eish\s*Trends(?:\s*TV)?|Daily\s*Scoop|SA\s*Streams|SA['’]?s\s*Top\s*Ghost)\b.*$",
    re.I,
)
_TRAILING_SOURCE_SHOW_SUFFIX_RE = re.compile(
    r"\s*\|\s*(?:MacG|Podcast\s+and\s+Chill(?:\s+with\s+MacG|\s+Network)?|L-?Tido(?:\s+Podcast)?|"
    r"The\s+Penuel\s+Show|Open\s+Chats(?:\s+Podcast)?|New\s+Gen(?:\s+Podcast)?|"
    r"Spreading\s+Humours|Read\s+the\s+Room|Ghost\s+Hlubi|Sonwabile|Lasizwe(?:\s+Dambuza)?|"
    r"SLIK\s+TALK|Boujee\s+Space|Zillewizzy|Naledi\s+Mallela)\b.*$",
    re.I,
)


def _is_weak_long_title(title: str) -> bool:
    clean = re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(title or "")), flags=re.I).strip()
    return len(clean) < 16 or bool(_WEAK_TITLE_START_RE.search(clean))


def _sanitize_long_title(
    raw_title: str,
    *,
    publisher: str = "",
    on_screen_show: str = "",
    topic_anchor: str = "",
    thumbnail_quote: str = "",
) -> str:
    """Enforce KlippingSA third-person drama/conflict title structure and strip clipper/source-show suffixes."""
    clean = re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(raw_title or "")), flags=re.I).strip()
    clean = _OBSCURE_CLIPPER_SUFFIX_RE.sub("", clean).strip().rstrip(" |—–-:,")
    # Strip unquoted trailing '| <SourceShow>' suffixes so titles promote KlippingSA's story angle instead of the source channel
    if "|" in clean:
        head_p, tail_p = clean.rsplit("|", 1)
        tail_stripped = tail_p.strip()
        if not (tail_stripped.startswith(('"', "“", "'")) and tail_stripped.endswith(('"', "”", "'"))):
            if _TRAILING_SOURCE_SHOW_SUFFIX_RE.search(f"| {tail_stripped}") or (
                publisher and tail_stripped.casefold() == str(publisher).strip().casefold()
            ) or (
                on_screen_show and tail_stripped.casefold() == str(on_screen_show).strip().casefold()
            ):
                clean = head_p.strip().rstrip(" |—–-:,")
    if clean and not _is_weak_long_title(clean):
        return _trim_title_word_boundary(clean, 78)

    actor = re.sub(r"\s+", " ", str(on_screen_show or publisher or "Mzansi Creators")).strip()
    actor = _OBSCURE_CLIPPER_SUFFIX_RE.sub("", actor).strip() or "Mzansi Creators"
    anchor = re.sub(r"\s+", " ", str(topic_anchor or "")).strip().rstrip("?!.")
    anchor = re.sub(r"^(?:why\s+i|my|i)\s+", "", anchor, flags=re.I).strip()
    if len(anchor) < 6:
        anchor = "Viral SA Drama"
    anchor = anchor[:34].strip().title()
    quote = re.sub(r"\s+", " ", str(thumbnail_quote or "")).strip().strip('"\'')
    if len(quote) >= 6:
        rebuilt = f'{actor} SPEAKS ON {anchor} | "{quote.upper()}"'
    else:
        rebuilt = f"{actor} SPEAKS ON {anchor} | Full Breakdown"
    return _trim_title_word_boundary(rebuilt, 78)


def _snap_cold_open_cues_to_sentences(
    cues: list[dict[str, float]],
    sents: list[dict[str, Any]],
    raw_words_all: list[dict[str, Any]],
    *,
    min_s: float | None = None,
    max_e: float | None = None,
) -> list[dict[str, float]]:
    """Snap cold-open cues to complete sentence boundaries and clear word gaps so clips never start/end mid-word."""
    from cut_scorer import is_inside_word

    snapped: list[dict[str, float]] = []
    for cue in (cues or []):
        if not isinstance(cue, dict):
            continue
        cs0 = float(cue.get("start", 0.0))
        ce0 = float(cue.get("end", 0.0))
        if ce0 <= cs0:
            continue
        overlap_sents = [
            s for s in sents
            if float(s.get("end", 0.0)) > cs0 + 0.15 and float(s.get("start", 0.0)) < ce0 - 0.15
            and (min_s is None or float(s.get("start", 0.0)) >= min_s - 0.05)
            and (max_e is None or float(s.get("end", 0.0)) <= max_e + 0.05)
        ]
        if overlap_sents:
            lo_s = overlap_sents[0]
            hi_s = overlap_sents[-1]
            while len(overlap_sents) > 1:
                hi_toks = re.findall(r"[a-z0-9']+", str(hi_s.get("text") or "").lower())
                if hi_toks and hi_toks[-1] in _DANGLING_CARD_ENDINGS and not str(hi_s.get("text") or "").strip().rstrip("\"'”’").endswith((".", "!", "?")):
                    overlap_sents.pop()
                    hi_s = overlap_sents[-1]
                else:
                    break
            cs_snap = float((lo_s.get("words") or [{}])[0].get("start", lo_s["start"]))
            ce_snap = float((hi_s.get("words") or [{}])[-1].get("end", hi_s["end"]))
        else:
            m_w = [
                w_row for w_row in raw_words_all
                if float(w_row.get("start", 0.0)) >= cs0 - 0.05 and float(w_row.get("end", 0.0)) <= ce0 + 0.05
            ]
            if not m_w:
                snapped.append({"start": round(cs0, 3), "end": round(ce0, 3)})
                continue
            cs_snap = float(m_w[0]["start"])
            ce_snap = float(m_w[-1]["end"])
        if raw_words_all and is_inside_word(cs_snap, raw_words_all):
            ov_s = [float(w["end"]) for w in raw_words_all if float(w.get("start", 0.0)) < cs_snap < float(w.get("end", 0.0))]
            if ov_s:
                cs_snap = max(ov_s) + 0.015
        if raw_words_all:
            nxt_starts = [float(w["start"]) for w in raw_words_all if float(w.get("start", 0.0)) >= ce_snap - 0.001]
            gap_after = (min(nxt_starts) - ce_snap) if nxt_starts else 0.40
            if gap_after >= 0.22:
                ce_pad = ce_snap + min(0.18, max(0.0, gap_after - 0.04))
                if not is_inside_word(ce_pad, raw_words_all):
                    ce_snap = ce_pad
            if is_inside_word(ce_snap, raw_words_all):
                ov_e = [float(w["start"]) for w in raw_words_all if float(w.get("start", 0.0)) < ce_snap < float(w.get("end", 0.0))]
                if ov_e:
                    ce_snap = min(ov_e) - 0.015
        if ce_snap > cs_snap + 1.5:
            snapped.append({"start": round(cs_snap, 3), "end": round(ce_snap, 3)})
    return snapped


def _build_debate_cta(title: str, publisher: str) -> str:
    """Build a polarizing comment debate prompt + subscribe CTA for video descriptions without mid-phrase cuts."""
    clean_t = re.sub(r"\s+", " ", str(title or "")).strip()
    lead = clean_t.split("|", 1)[0].strip() if clean_t else (publisher or "this")
    if len(lead) > 68:
        pre_colon = lead.split(":", 1)[0].strip()
        if ":" in lead and 16 <= len(pre_colon) <= 68:
            lead = pre_colon
        else:
            lead = _trim_clean_clause(lead, 64, ensure_terminal=False)
    else:
        lead = _trim_clean_clause(lead, 68, ensure_terminal=False)
    lead = lead.rstrip(" :;,-—–")
    if len(lead.split()) < 2:
        lead = str(publisher or "this story").strip()
    return (
        f"Whose side are you on with {lead}? Drop your take in the comments!\n"
        "Subscribe to @klippingsa for daily Mzansi celebrity, streamer & podcast drama."
    )


def _trim_title_word_boundary(raw_title: str, max_chars: int = 78) -> str:
    clean = re.sub(r"#shorts\b", "", re.sub(r"\s+", " ", str(raw_title or "")), flags=re.I).strip()
    if len(clean) <= max_chars:
        return clean.rstrip(" |—–-:,")
    clipped = clean[:max_chars]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.strip().rstrip(" |—–-:,")


def _format_chapter_ts(seconds: float) -> str:
    sec = max(0, int(round(float(seconds or 0.0))))
    mins, rem = divmod(sec, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{rem:02d}"
    return f"{mins}:{rem:02d}"


def _build_long_chapters_from_edl(
    edl_proj: dict[str, Any],
    *,
    total_dur_s: float,
    topic_anchor: str = "",
) -> str:
    """Build valid YouTube 0:00 chapter timestamps from rendered EDL segments (>=3 chapters, >=10s apart)."""
    segs = [s for s in (edl_proj.get("segments") or []) if isinstance(s, dict)]
    raw_points: list[tuple[float, str]] = [(0.0, "Cold Open Hook")]
    act_idx = 0
    for seg in segs:
        if seg.get("cold_open_rms"):
            continue
        os_t = float(seg.get("output_start", 0.0) or 0.0)
        if seg.get("narration_path"):
            seg_id = str(seg.get("id") or "")
            if seg_id.endswith("-bridge-intro"):
                raw_points.append((max(8.0, os_t), "Host Intro & Context"))
            elif seg_id.endswith("-bridge-verdict"):
                raw_points.append((max(10.0, os_t), "Final Verdict & Debate"))
            continue
        act_idx += 1
        lbl = re.sub(r"\s+", " ", str(seg.get("act_label") or "")).strip()
        if not lbl:
            pub = str(seg.get("evidence_attribution") or "").strip()
            lbl = f"Act {act_idx}: {pub} Breakdown" if pub else f"Act {act_idx}: Story Breakdown"
        raw_points.append((max(10.0, os_t), lbl[:52]))

    dur = max(60.0, float(total_dur_s or 0.0))
    if len(raw_points) < 3:
        body_t = raw_points[1][0] if len(raw_points) > 1 else 10.0
        mid_t = max(body_t + 25.0, round(dur * 0.45, 0))
        late_t = max(mid_t + 25.0, round(dur * 0.78, 0))
        if mid_t < dur - 25.0:
            raw_points.append((mid_t, "Receipts & Escalation"))
        if late_t < dur - 12.0:
            raw_points.append((late_t, "The Verdict & Audience Debate"))
    else:
        last_t = raw_points[-1][0]
        verdict_t = max(last_t + 15.0, round(dur - 18.0, 0))
        if verdict_t < dur - 8.0:
            raw_points.append((verdict_t, "Final Verdict & Debate"))

    cleaned: list[tuple[float, str]] = []
    for t_val, lbl in sorted(raw_points, key=lambda r: r[0]):
        if not cleaned:
            cleaned.append((0.0, lbl))
            continue
        if t_val - cleaned[-1][0] >= 10.0 and t_val < dur - 4.0:
            cleaned.append((t_val, lbl))
    if len(cleaned) < 3:
        return ""
    return "Chapters:\n" + "\n".join(f"{_format_chapter_ts(t)} {lbl}" for t, lbl in cleaned)


def _upload_and_publish_long(
    *,
    yt,
    media_path: Path,
    thumb_path: Path | None,
    title: str,
    description_summary: str,
    source_url: str,
    publisher: str,
    media_sha: str,
    source_start: float,
    source_end: float,
    persist: Path,
    chapters_block: str = "",
    extra_source_urls: list[str] | None = None,
) -> dict[str, Any]:
    from googleapiclient.http import MediaFileUpload
    from klippingsa_published_history import PublishedHistory

    clean_title = _sanitize_long_title(title, publisher=publisher)
    if not clean_title:
        clean_title = f"{publisher}: Full Story & Debate"
    cta_block = _build_debate_cta(clean_title, publisher)
    chap_section = f"\n\n{chapters_block.strip()}" if chapters_block and chapters_block.strip() else ""
    clean_desc_summary = _trim_clean_clause(description_summary, 420, ensure_terminal=True)
    description = (
        f"{cta_block}\n\n"
        f"{clean_desc_summary}"
        f"{chap_section}\n\n"
        f"Referenced Creators & Commentary Sources: {publisher}\n"
        f"{source_url}\n\n"
        "#KlippingSA #MzansiDrama #SouthAfrica #SAYouTube #SACelebs"
    )
    body = {
        "snippet": {
            "title": clean_title,
            "description": description,
            "tags": ["KlippingSA", "SouthAfrica", "Mzansi", "SACelebs", "SAStreamers", "Podcast", publisher],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(media_path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    video_id = resp["id"]

    thumb_uploaded = False
    thumb_error = None
    if thumb_path and thumb_path.is_file():
        try:
            yt.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumb_path), mimetype="image/jpeg"),
            ).execute()
            thumb_uploaded = True
        except Exception as exc:
            thumb_error = f"{type(exc).__name__}: {str(exc)[:180]}"
            print(f"[cloud-long] thumbnail_upload_warn vid={video_id} err={thumb_error}", flush=True)

    status_obj = {}
    for _ in range(72):
        rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
        if len(rows) != 1 or rows[0].get("snippet", {}).get("channelId") != CHANNEL_ID:
            raise RuntimeError(f"Uploaded long video destination mismatch: {video_id}")
        status_obj = rows[0]["status"]
        up_state = status_obj.get("uploadStatus")
        if up_state == "processed":
            break
        if up_state in {"failed", "rejected", "deleted"}:
            raise RuntimeError(f"YouTube long processing failed: {up_state}")
        time.sleep(5)
    else:
        raise RuntimeError("Timed out waiting for YouTube long video processing")

    clean_status = {
        k: v
        for k, v in status_obj.items()
        if k in {"license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"}
    }
    yt.videos().update(
        part="status",
        body={"id": video_id, "status": {**clean_status, "privacyStatus": "public"}},
    ).execute()

    verify_rows: list[dict[str, Any]] = []
    for _ in range(6):
        verify_rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
        if len(verify_rows) == 1 and verify_rows[0]["status"].get("privacyStatus") == "public":
            break
        time.sleep(3)
    if len(verify_rows) != 1 or verify_rows[0]["status"].get("privacyStatus") != "public":
        raise RuntimeError(f"Public promotion readback failed for {video_id}")

    public_at = dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat()
    receipt = {
        "status": "VERIFIED_PUBLIC",
        "kind": "long",
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "channel_id": CHANNEL_ID,
        "title": clean_title,
        "media_sha256": media_sha,
        "source_url": source_url,
        "source_window": [source_start, source_end],
        "thumbnail_uploaded": thumb_uploaded,
        "thumbnail_warning": thumb_error,
        "public_at": public_at,
    }
    persist_state = persist / "state"
    persist_state.mkdir(parents=True, exist_ok=True)
    history = PublishedHistory(persist_state / "published_history.sqlite3")
    history.record_public(receipt, source_id=source_url, start=source_start, end=source_end)
    for idx_ex, ex_url in enumerate(extra_source_urls or ()):
        ex_u = str(ex_url or "").strip()
        if ex_u and ex_u != source_url:
            ex_receipt = {
                **receipt,
                "media_sha256": f"{media_sha}_act_{idx_ex + 2}",
                "video_id": f"{video_id}#act{idx_ex + 2}",
            }
            try:
                history.record_public(ex_receipt, source_id=ex_u, start=0.0, end=max(1.0, source_end - source_start))
            except Exception:
                pass
    return receipt


def _flush_long_report(
    *,
    persist: Path,
    stamp: str,
    dry_run: bool,
    published_receipt: dict[str, Any] | None,
    attempts: list[dict[str, Any]],
    creds=None,
    vol_token: Path | None = None,
    neural_summary: dict[str, Any] | None = None,
    final: bool = False,
) -> dict[str, Any]:
    bot_alert = (
        final
        and published_receipt is None
        and any(base._is_yt_bot_check_error((a or {}).get("reason")) for a in (attempts or []))
    )
    run_report = {
        "timestamp_utc": stamp,
        "kind": "long",
        "channel_id": CHANNEL_ID,
        "dry_run": dry_run,
        "published": published_receipt,
        "attempts": attempts,
        **({"alert_code": "YT_BOT_CHECK_OR_QUEUE_EMPTY"} if bot_alert else {}),
        **({"neural_director": neural_summary} if neural_summary else {}),
    }
    if bot_alert:
        print(
            "::error title=KlippingSA Long-Form Queue Empty / YouTube Bot Check::"
            "Kaggle long_queue had no publishable clip and live YouTube fetch hit bot check. "
            "Check local PC feeder (KlippingSA_External_Feeder).",
            flush=True,
        )
    report_dir = persist / "runs_long" / stamp
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "live_long_receipt.json").write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path = persist / "state/latest_long_run.json"
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    if creds and vol_token is not None and creds.to_json():
        vol_token.parent.mkdir(parents=True, exist_ok=True)
        vol_token.write_text(creds.to_json(), encoding="utf-8")
    return run_report


def _quota_day_key_utc(now: dt.datetime | None = None) -> str:
    now_u = now.astimezone(dt.timezone.utc) if now is not None else dt.datetime.now(dt.timezone.utc)
    day_anchor = now_u if now_u.hour >= 8 else (now_u - dt.timedelta(days=1))
    return day_anchor.strftime("%Y-%m-%d")


def _load_long_mode_history(persist: Path) -> dict[str, Any]:
    hp = persist / "state/long_mode_history.json"
    if not hp.is_file():
        return {}
    try:
        raw = json.loads(hp.read_text("utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _count_mode_today(mode_hist: dict[str, Any], today_key: str, mode_name: str = "trending_story") -> int:
    today_modes = (mode_hist or {}).get(today_key)
    if not today_modes:
        return 0
    if isinstance(today_modes, dict):
        return int(today_modes.get(mode_name) or 0)
    if isinstance(today_modes, (list, tuple, set)):
        return sum(1 for m in today_modes if str(m) == mode_name)
    return 1 if str(today_modes) == mode_name else 0


def _record_long_mode_history(persist: Path, mode_used: str) -> None:
    hp = persist / "state/long_mode_history.json"
    hist = _load_long_mode_history(persist)
    dkey = _quota_day_key_utc()
    modes = [str(m) for m in (hist.get(dkey) or [])]
    modes.append(mode_used)
    trimmed = {k: v for k, v in sorted(hist.items())[-14:]}
    trimmed[dkey] = modes
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")


def _select_multi_clip_story_acts(
    clip_entries: list[dict[str, Any]],
    *,
    topic: str,
    api_key: str,
) -> dict[str, Any] | None:
    """Use Gemini LLM selection to stitch 2-3 distinct creator clips into one trending story (zero blind fallback)."""
    if len(clip_entries) < 2:
        return None
    numbered_blocks: list[str] = []
    for idx_c, ce in enumerate(clip_entries):
        sents = ce["sents"]
        pub = ce["src_entry"].get("publisher") or "SA Creator"
        ttl = ce["src_entry"].get("public_title") or ""
        lines: list[str] = []
        for s in sents:
            s_txt = str(s.get("text") or "")
            tag = " [AD/INTRO - DO NOT SELECT]" if _PROMO_OR_CHANNEL_INTRO_RE.search(s_txt) else ""
            lines.append(f"[{s['idx']}] ({s['start']:.1f}-{s['end']:.1f}s){tag} {s_txt}")
        block = f"=== CLIP {idx_c} ({pub}: {ttl}) ===\n" + "\n".join(lines)
        numbered_blocks.append(block[:12500])

    acts_out: list[dict[str, Any]] = []
    cold_open_clip_idx = 0
    cold_open_cues: list[dict[str, float]] = []
    video_title = _trim_title_word_boundary(topic, 68) or "Mzansi Trending Story Breakdown"
    thumbnail_quote = ""
    thumbnail_badge = "VIRAL DRAMA"
    desc_summary = f"Multiple South African creators weigh in on {topic}."

    pool_keys_multi = klippingsa_gemini_pool.get_api_keys(api_key)
    if not pool_keys_multi:
        print(f"[cloud-long] multi_act_reject_no_keys topic={topic[:48]!r}", flush=True)
        return None

    prompt = (
        "You are assembling ONE gripping 16:9 KlippingSA Trending Story Breakdown (total 255s to 420s = ~4.3 to 7 min) "
        "using 100% REAL CREATOR AUDIO (zero narrator voiceover) stitched from multiple SA creators covering today's hot story!\n"
        f"Trending Topic: {topic}\n\n"
        "RULES:\n"
        "0) drama_viability: integer from 0 to 100 (70-100 = strong cohesive SA entertainment story across clips; <65 = weak/unrelated clips, corporate trailers, or self-promo fluff).\n"
        "1) acts: pick 2 or 3 acts from DISTINCT clip_idx values in narrative story order "
        "(Act 1: 'THE SPARK' -> Act 2: 'THE CLAPBACK' -> Act 3: 'THE FALLOUT'). "
        "Each act MUST span 90s to 175s of crisp, non-filler speech starting and ending on complete sentences. "
        "STRICTLY EXCLUDE YouTuber channel intros ('welcome back to my channel'), skincare/hair/merch product promos, sponsor reads, 'use my code', or 'link in description' ([AD/INTRO - DO NOT SELECT]) — set start_sentence_idx strictly AFTER any promo/intro!\n"
        "2) cold_open: pick clip_idx and 1-3 CONSECUTIVE sentence_indices (4.8s-7.4s) from the sharpest, most explosive accusation/clapback (zero stuttering 'I- I'm', zero filler, ZERO product promo or channel intro!).\n"
        "3) video_title: PROVEN KLIPPINGSA FORMULA ONLY — `<Named SA Star/Creator A> <EXPOSES / CALLS OUT / RESPONDS TO / VS> <Person B / Drama> | \"SHORT QUOTE\"` (<= 74 chars, NEVER first-person 'Why I/My', NEVER essay 'Why You...', NEVER cut mid-word, NO #Shorts).\n"
        "4) thumbnail_quote: 3-4 shocking CONSECUTIVE VERBATIM words copied word-for-word from inside one of the chosen acts (no filler, single '?' or '!').\n"
        "5) thumbnail_badge: 2 uppercase words (e.g. 'CREATOR WAR', 'CAUGHT LIVE').\n"
        "6) description_summary: crisp 2-sentence summary crediting every featured creator.\n\n"
        + "\n\n".join(numbered_blocks)
    )
    schema = {
        "type": "object",
        "properties": {
            "drama_viability": {"type": "integer"},
            "acts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "clip_idx": {"type": "integer"},
                        "start_sentence_idx": {"type": "integer"},
                        "end_sentence_idx": {"type": "integer"},
                        "act_label": {"type": "string"},
                    },
                    "required": ["clip_idx", "start_sentence_idx", "end_sentence_idx", "act_label"],
                },
            },
            "cold_open_clip_idx": {"type": "integer"},
            "cold_open_sentence_indices": {"type": "array", "items": {"type": "integer"}},
            "video_title": {"type": "string"},
            "thumbnail_quote": {"type": "string"},
            "thumbnail_badge": {"type": "string"},
            "description_summary": {"type": "string"},
        },
        "required": [
            "drama_viability", "acts", "cold_open_clip_idx", "cold_open_sentence_indices",
            "video_title", "thumbnail_quote", "thumbnail_badge", "description_summary",
        ],
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.15,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    parsed: dict[str, Any] = {}
    try:
        raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=pool_keys_multi[0],
            timeout=75.0,
        )
        txt = klippingsa_gemini_pool.extract_text(raw)
        cand_p = json.loads(txt) if txt else {}
        if isinstance(cand_p, dict) and cand_p:
            parsed = cand_p
    except Exception as exc:
        print(f"[cloud-long] multi_act_llm_warn err={type(exc).__name__}: {str(exc)[:180]}", flush=True)

    if not parsed:
        fb_cfg = {k: v for k, v in payload["generationConfig"].items() if k not in ("responseJsonSchema", "thinkingConfig")}
        fb_payload = {**payload, "generationConfig": fb_cfg}
        try:
            raw_fb, _used_m_fb, _used_k_fb = klippingsa_gemini_pool.generate_content(
                fb_payload,
                primary_key=pool_keys_multi[0],
                timeout=75.0,
            )
            txt_fb = klippingsa_gemini_pool.extract_text(raw_fb)
            m_fb = re.search(r"\{.*\}", txt_fb, re.S) if txt_fb else None
            cand_fb = json.loads(m_fb.group(0)) if m_fb else {}
            if isinstance(cand_fb, dict) and cand_fb:
                parsed = cand_fb
        except Exception as exc_fb:
            print(f"[cloud-long] multi_act_llm_fb_warn err={type(exc_fb).__name__}: {str(exc_fb)[:180]}", flush=True)

    if not parsed:
        return None

    try:
        viability = int(parsed.get("drama_viability", 0) or 0)
        if 1 <= viability <= 10:
            viability *= 10
        raw_acts_list = parsed.get("acts") or []
        seen_c: set[int] = set()
        per_act_target_s = 95.0 if len(raw_acts_list) <= 2 else 70.0
        if viability >= 55:
            for raw_act in raw_acts_list:
                c_i = int(raw_act.get("clip_idx", -1))
                if c_i < 0 or c_i >= len(clip_entries) or c_i in seen_c:
                    continue
                sents = clip_entries[c_i]["sents"]
                if len(sents) < 3:
                    continue
                si = max(0, min(len(sents) - 2, int(raw_act.get("start_sentence_idx", 0))))
                ei = max(si + 1, min(len(sents) - 1, int(raw_act.get("end_sentence_idx", len(sents) - 1))))
                si, ei = _trim_promo_and_intro_bounds(sents, si, ei)
                while ei < len(sents) - 1 and (sents[ei]["end"] - sents[si]["start"]) < per_act_target_s:
                    nxt_txt = str(sents[ei + 1].get("text") or "")
                    if _PROMO_OR_CHANNEL_INTRO_RE.search(nxt_txt) or _SEGMENT_PIVOT_RE.search(nxt_txt):
                        break
                    if (sents[ei + 1]["end"] - sents[si]["start"]) > 190.0:
                        break
                    ei += 1
                while ei > si + 1 and (sents[ei]["end"] - sents[si]["start"]) > 190.0:
                    ei -= 1
                si, ei = _trim_promo_and_intro_bounds(sents, si, ei)
                dur_a = float(sents[ei]["end"]) - float(sents[si]["start"])
                if dur_a < 35.0:
                    continue
                seen_c.add(c_i)
                acts_out.append({
                    "clip_idx": c_i,
                    "_si": si,
                    "_ei": ei,
                    "start": float(sents[si]["start"]),
                    "end": float(sents[ei]["end"]),
                    "act_label": re.sub(r"\s+", " ", str(raw_act.get("act_label") or f"ACT {len(acts_out)+1}")).strip()[:36],
                    "text": " ".join(s["text"] for s in sents[si:ei + 1]),
                    "words": [w for s in sents[si:ei + 1] for w in s["words"]],
                })
        if len(acts_out) >= 2 and sum(a["end"] - a["start"] for a in acts_out) < 165.0:
            for act_row in acts_out:
                sents = clip_entries[act_row["clip_idx"]]["sents"]
                si = act_row["_si"]
                ei = act_row["_ei"]
                expanded = False
                while ei < len(sents) - 1 and (sents[ei]["end"] - sents[si]["start"]) < 190.0:
                    nxt_txt = str(sents[ei + 1].get("text") or "")
                    if _PROMO_OR_CHANNEL_INTRO_RE.search(nxt_txt) or _SEGMENT_PIVOT_RE.search(nxt_txt):
                        break
                    if (sents[ei + 1]["end"] - sents[si]["start"]) > 190.0:
                        break
                    ei += 1
                    expanded = True
                if expanded:
                    si, ei = _trim_promo_and_intro_bounds(sents, si, ei)
                    act_row["_si"] = si
                    act_row["_ei"] = ei
                    act_row["start"] = float(sents[si]["start"])
                    act_row["end"] = float(sents[ei]["end"])
                    act_row["text"] = " ".join(s["text"] for s in sents[si:ei + 1])
                    act_row["words"] = [w for s in sents[si:ei + 1] for w in s["words"]]
                if sum(a["end"] - a["start"] for a in acts_out) >= 165.0:
                    break
        for act_row in acts_out:
            act_row.pop("_si", None)
            act_row.pop("_ei", None)
        eval_total_dur = sum(a["end"] - a["start"] for a in acts_out)
        print(
            f"[cloud-long] multi_act_llm_eval topic={topic[:48]!r} viability={viability} "
            f"raw_acts={len(raw_acts_list)} kept_acts={len(acts_out)} total_dur={eval_total_dur:.1f}s",
            flush=True,
        )
        if viability < 55 or len(acts_out) < 2:
            return None
        co_ci = int(parsed.get("cold_open_clip_idx", acts_out[0]["clip_idx"]))
        if co_ci not in seen_c:
            co_ci = acts_out[0]["clip_idx"]
        cold_open_clip_idx = co_ci
        co_sents = clip_entries[co_ci]["sents"]
        act_match = next(a for a in acts_out if a["clip_idx"] == co_ci)
        co_idxs = [int(x) for x in (parsed.get("cold_open_sentence_indices") or []) if 0 <= int(x) < len(co_sents)]
        co_idxs = [
            x for x in co_idxs
            if act_match["start"] <= co_sents[x]["start"]
            and co_sents[x]["end"] <= act_match["end"]
            and not _PROMO_OR_CHANNEL_INTRO_RE.search(str(co_sents[x].get("text") or ""))
        ]
        if co_idxs:
            cs = float(co_sents[co_idxs[0]]["start"])
            ce = float(co_sents[co_idxs[-1]]["end"])
            if 4.0 <= (ce - cs) <= 7.8:
                cold_open_cues = _snap_cold_open_cues_to_sentences(
                    [{"start": round(cs, 3), "end": round(ce, 3)}],
                    co_sents,
                    clip_entries[co_ci]["words"],
                    min_s=act_match["start"],
                    max_e=act_match["end"],
                )
        if str(parsed.get("video_title") or "").strip():
            video_title = _sanitize_long_title(
                str(parsed["video_title"]),
                topic_anchor=topic,
                thumbnail_quote=str(parsed.get("thumbnail_quote") or ""),
            ) or video_title
        if str(parsed.get("thumbnail_quote") or "").strip():
            thumbnail_quote = str(parsed["thumbnail_quote"]).strip()
        if str(parsed.get("thumbnail_badge") or "").strip():
            thumbnail_badge = str(parsed["thumbnail_badge"]).strip()[:24]
        if str(parsed.get("description_summary") or "").strip():
            desc_summary = _trim_clean_clause(str(parsed["description_summary"]).strip(), 360, ensure_terminal=True)
    except Exception as exc_p:
        print(f"[cloud-long] multi_act_parse_warn err={type(exc_p).__name__}: {str(exc_p)[:180]}", flush=True)
        return None

    total_dur = sum(a["end"] - a["start"] for a in acts_out)
    if total_dur < 145.0:
        return None
    from klippingsa_thumbnail import FILLER as _TH_FILLER, words as _th_words

    def _is_valid_act_quote(cand_q: str) -> bool:
        tq_toks = _th_words(cand_q)
        if not (3 <= len(tq_toks) <= 6):
            return False
        tq_joined = " ".join(tq_toks)
        if any(phrase in tq_joined for phrase in _TH_FILLER):
            return False
        n_q = len(tq_toks)
        for act_row in acts_out:
            act_toks = _th_words(" ".join(str(w.get("word") or w.get("text") or "") for w in (act_row.get("words") or [])))
            if len(act_toks) >= n_q and any(act_toks[i : i + n_q] == tq_toks for i in range(len(act_toks) - n_q + 1)):
                return True
        return False

    if not thumbnail_quote or not _is_valid_act_quote(thumbnail_quote):
        thumbnail_quote = ""
    return {
        "acts": acts_out,
        "cold_open_clip_idx": cold_open_clip_idx,
        "cold_open_cues": cold_open_cues,
        "video_title": video_title,
        "thumbnail_quote": thumbnail_quote,
        "thumbnail_badge": thumbnail_badge,
        "description_summary": desc_summary,
        "total_dur": round(total_dur, 2),
    }


def _prepare_and_hash_story_clip_transcript(
    src_entry: dict[str, Any],
    raw_words: list[dict[str, Any]],
    *,
    vid: str,
    title: str = "",
    topic: str = "",
    api_key: str = "",
    extra_asr_corrections: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Strip empty punctuation-only tokens and run SA proofreading, syncing src_entry transcript path/sha256."""
    import inspect
    from klippingsa_source_dialogue import proofread_sa_transcript_words

    has_bad_tok = any(
        not isinstance(w, dict)
        or not str(w.get("word") or w.get("text") or "").strip()
        or not re.search(r"[^\W_]", str(w.get("word") or w.get("text") or ""))
        or "text" not in w
        for w in raw_words
    )
    work_words = [dict(w) for w in raw_words if isinstance(w, dict)]
    pr_title_parts = list(dict.fromkeys(
        p for p in (
            str(title or "").strip(),
            str(src_entry.get("public_title") or "").strip(),
        )
        if p
    ))
    pr_title = " | ".join(pr_title_parts)
    pr_topic = str(topic or title or src_entry.get("public_title") or "").strip()
    pr_kw: dict[str, Any] = {"title": pr_title, "topic": pr_topic, "api_key": api_key}
    if extra_asr_corrections and "extra_asr_corrections" in inspect.signature(proofread_sa_transcript_words).parameters:
        pr_kw["extra_asr_corrections"] = dict(extra_asr_corrections)
    pr_fixes = 0
    try:
        pr_fixes = proofread_sa_transcript_words(work_words, **pr_kw)
    except Exception:
        pr_fixes = 0
    if has_bad_tok or pr_fixes > 0:
        src_tr = Path(src_entry["transcript_path"])
        sync_tr = src_tr.with_name(f"{vid}.story_sync.json")
        sync_sha = _sync_and_write_transcript_json(src_tr, sync_tr, work_words)
        src_entry["transcript_path"] = str(sync_tr)
        src_entry["transcript_sha256"] = sync_sha
        return _extract_word_list(sync_tr)
    return raw_words


def _bind_story_act_to_source_transcript(
    act: dict[str, Any],
    *,
    clip_words: list[dict[str, Any]],
) -> tuple[float, float, list[dict[str, Any]], str, str]:
    """Verify & snap one trending_multi_clip act cleanly to its own source transcript words and sentence bounds."""
    from cut_scorer import is_inside_word, sentence_completeness

    a_s = float(act["start"])
    a_e = float(act["end"])
    act_w = [
        w for w in clip_words
        if float(w.get("end", 0.0)) > float(w.get("start", 0.0))
        and float(w.get("end", 0.0)) > a_s
        and float(w.get("start", 0.0)) < a_e
        and re.search(r"[^\W_]", str(w.get("word") or w.get("text") or ""))
    ]
    if not act_w:
        return a_s, a_e, [], str(act.get("text") or ""), str(act.get("evidence_quote") or "")
    while len(act_w) > 6:
        cand_txt = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in act_w)
        if sentence_completeness(cand_txt)[0]:
            break
        act_w.pop()
    a_s = min(a_s, float(act_w[0]["start"]))
    a_e = float(act_w[-1]["end"])
    if is_inside_word(a_s, clip_words):
        ov_s = [float(w["end"]) for w in clip_words if float(w.get("start", 0.0)) < a_s < float(w.get("end", 0.0))]
        if ov_s:
            a_s = max(ov_s) + 0.015
            act_w = [w for w in act_w if float(w.get("start", 0.0)) >= a_s - 0.002]
    nxt_starts = [float(w["start"]) for w in clip_words if float(w.get("start", 0.0)) >= a_e - 0.001]
    gap_after = (min(nxt_starts) - a_e) if nxt_starts else 0.40
    if gap_after >= 0.16:
        pad_e = round(a_e + min(0.20, max(0.08, gap_after - 0.04)), 3)
        if not is_inside_word(pad_e, clip_words):
            a_e = pad_e
    if is_inside_word(a_e, clip_words):
        ov_e = [float(w["start"]) for w in clip_words if float(w.get("start", 0.0)) < a_e < float(w.get("end", 0.0))]
        if ov_e:
            a_e = round(min(ov_e) - 0.015, 3)
    bound_txt = " ".join(str(w.get("word") or w.get("text") or "").strip() for w in act_w)
    return round(a_s, 3), round(a_e, 3), act_w, bound_txt, _pick_evidence_quote(act_w)


def _deduplicate_social_cards(social_cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate tweet/fan/callout cards by (sha256, card_path) and normalized text signature."""
    deduped: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    seen_sigs: set[tuple[str, str, str, str]] = set()
    for sc in (social_cards or []):
        if not isinstance(sc, dict):
            continue
        c_sha = str(sc.get("sha256") or "").strip().lower()
        c_path = str(sc.get("card_path") or "").strip().lower()
        if (c_sha and c_sha in seen_paths) or (c_path and c_path in seen_paths):
            continue
        c_kind = re.sub(r"\s+", " ", str(sc.get("card_kind") or "")).strip().casefold()
        c_auth = re.sub(r"\s+", " ", str(sc.get("author") or sc.get("headline") or "")).strip().casefold()
        c_badge = re.sub(r"\s+", " ", str(sc.get("badge_tag") or "")).strip().casefold()
        c_txt = re.sub(r"[^a-z0-9]+", " ", str(sc.get("text") or sc.get("body") or "").casefold()).strip()
        sig = (c_kind, c_auth, c_badge, c_txt)
        if sig in seen_sigs and any(sig):
            continue
        if c_sha:
            seen_paths.add(c_sha)
        if c_path:
            seen_paths.add(c_path)
        seen_sigs.add(sig)
        deduped.append(sc)
    return deduped


def _build_trending_story_job(
    cand: dict[str, Any],
    *,
    storage,
    director,
    allowed_channel_ids: set[str],
    intl_restricted_channel_ids: set[str],
    persist: Path,
    gem_key_boot: str,
    v2_receipts: bool,
    v3_masterclass: bool,
    extra_asr_corrections: dict[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Acquire 2-3 distinct-creator clips for a trending topic and assemble a trending_multi_clip job."""
    from sources.klippingsa_trace_short import SPINE

    raw_clips = list(cand.get("clips") or [])
    acquired_clips: list[dict[str, Any]] = []
    seen_cids: set[str] = set()
    for cl in raw_clips[:4]:
        cl_vid = str(cl.get("source_id") or cl.get("vid") or "").strip()
        if not cl_vid:
            continue
        cl_pub_hint = str(cl.get("publisher_hint") or cl.get("publisher") or "SA Creator").strip()
        cl_title_hint = str(cl.get("search_anchor") or cl.get("public_title") or cand.get("topic") or cl_vid).strip()

        def _cl_clean_gate(
            cand_mp4: Path,
            cand_meta: dict[str, Any],
            _cl=cl,
            _vid=cl_vid,
            _pub=cl_pub_hint,
            _ttl=cl_title_hint,
        ) -> dict[str, Any]:
            ev = director.score_candidate_source(
                cand_mp4,
                meta={
                    "publisher": cand_meta.get("channel") or cand_meta.get("uploader") or _pub,
                    "title": cand_meta.get("title") or _ttl,
                    "drama_score": _cl.get("drama_score", 75),
                    "duration_s": _cl.get("duration_s") or 180.0,
                },
            )
            is_bad = bool(ev["hard_reject_reason"] or ev["source_score"] < 0.45)
            if is_bad:
                rej = ev["hard_reject_reason"] or f"NEURAL_SOURCE_SCORE_LOW:{ev['source_score']:.2f}"
                return {"rejected": True, "reason": rej, "eval": ev}
            return {"rejected": False, "eval": ev}

        src_entry, _acq_err = _prepare_long_source_evidence(
            cl_vid,
            search_anchor=cl_title_hint,
            publisher_hint=cl_pub_hint,
            storage=storage,
            allowed_channel_ids=allowed_channel_ids,
            intl_restricted_channel_ids=intl_restricted_channel_ids,
            allow_unlisted_seed=False,
            allow_discovered_sa=True,
            cleanliness_gate_fn=_cl_clean_gate,
            persist=persist,
            queue_clip_dir=cl.get("clip_dir"),
        )
        if src_entry is None:
            continue
        cid = str(src_entry.get("publisher_id") or cl.get("channel_id") or "").strip()
        if cid and cid in seen_cids:
            continue
        cl_eval = src_entry.get("neural_source_eval") or director.score_candidate_source(
            Path(src_entry["path"]),
            meta={
                "publisher": src_entry.get("publisher"),
                "title": src_entry.get("public_title"),
                "drama_score": cl.get("drama_score", 75),
                "duration_s": cl.get("duration_s") or 180.0,
            },
        )
        if cl_eval["hard_reject_reason"] or cl_eval["source_score"] < 0.45:
            continue
        cl_words = _extract_word_list(Path(src_entry["transcript_path"]))
        cl_title_ctx = " | ".join(
            p for p in dict.fromkeys([
                str(src_entry.get("public_title") or "").strip(),
                str(cl_title_hint or "").strip(),
                str(cand.get("topic") or "").strip(),
            ])
            if p
        )
        cl_words = _prepare_and_hash_story_clip_transcript(
            src_entry,
            cl_words,
            vid=cl_vid,
            title=cl_title_ctx,
            topic=str(cand.get("topic") or src_entry.get("public_title") or cl_title_hint or ""),
            api_key=gem_key_boot,
            extra_asr_corrections=extra_asr_corrections,
        )
        cl_sents = _sentence_spans(cl_words)
        if len(cl_sents) < 3:
            continue
        if cid:
            seen_cids.add(cid)
        acquired_clips.append({
            "vid": cl_vid,
            "src_entry": src_entry,
            "eval": cl_eval,
            "words": cl_words,
            "sents": cl_sents,
        })
        if len(acquired_clips) >= 3:
            break

    if len(acquired_clips) < 2:
        return None, "INSUFFICIENT_STORY_CLIPS"

    story_plan = _select_multi_clip_story_acts(
        acquired_clips,
        topic=str(cand.get("topic") or "SA Trending Drama"),
        api_key=gem_key_boot,
    )
    if story_plan is None:
        return None, "NO_MULTI_CLIP_STORY_ACTS"

    acts = story_plan["acts"]
    beat_cycle = ("context", "receipt", "escalation", "resolution")
    records_by_id: dict[str, dict[str, Any]] = {}
    segments: list[dict[str, Any]] = []
    act_spans: list[tuple[float, float, Path, float]] = []
    passage_words: list[dict[str, Any]] = []
    act_publishers: list[str] = []
    act_urls: list[str] = []
    source_meta_by_id: dict[str, dict[str, Any]] = {}
    cum_t = 0.0

    for act_idx, act in enumerate(acts):
        clip = acquired_clips[act["clip_idx"]]
        a_src = clip["src_entry"]
        a_vid = clip["vid"]
        a_pub = str(a_src.get("publisher") or "SA Creator").strip()
        if a_pub and a_pub not in act_publishers:
            act_publishers.append(a_pub)
        a_url = str(a_src.get("url") or f"https://www.youtube.com/watch?v={a_vid}").strip()
        if a_url and a_url not in act_urls:
            act_urls.append(a_url)
        if a_vid not in records_by_id:
            records_by_id[a_vid] = {
                "source_id": a_vid,
                "path": a_src["path"],
                "sha256": a_src["media_sha256"],
                "original_url": a_url,
                "published_at": a_src["published_at"],
                "source_time_offset": a_src["source_time_offset"],
                "transcript": {
                    "path": a_src["transcript_path"],
                    "sha256": a_src["transcript_sha256"],
                    "source_sha256": a_src["media_sha256"],
                },
            }
        if a_vid not in source_meta_by_id:
            source_meta_by_id[a_vid] = {
                "source_id": a_vid,
                "media_sha256": a_src["media_sha256"],
                "published": a_src.get("published") or "",
                "publisher": a_pub,
                "words": list(clip["words"]),
            }
        a_s, a_e, bound_act_words, bound_act_text, bound_ev_quote = _bind_story_act_to_source_transcript(
            act,
            clip_words=clip["words"],
        )
        a_dur = max(0.5, a_e - a_s)
        act_spans.append((cum_t, cum_t + a_dur, Path(a_src["path"]), a_s))
        for w in bound_act_words:
            w_s = max(0.0, round(cum_t + (float(w["start"]) - a_s), 3))
            w_e = max(w_s + 0.04, round(cum_t + (float(w["end"]) - a_s), 3))
            passage_words.append({**w, "start": w_s, "end": w_e})
        ev_id = f"{a_vid}-story-act-{act_idx + 1}"
        seg: dict[str, Any] = {
            "id": ev_id,
            "source_id": a_vid,
            "beat_type": beat_cycle[min(act_idx, len(beat_cycle) - 1)],
            "source_start": a_s,
            "source_end": a_e,
            "sentence_start": a_s,
            "sentence_end": a_e,
            "evidence_ids": [ev_id],
            "text": bound_act_text,
            "evidence_quote": bound_ev_quote,
            "quote_verified": True,
            "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
            "quote_audio_verified": False,
            "evidence_attribution": a_pub,
            "act_label": act.get("act_label") or f"ACT {act_idx + 1} • {a_pub}",
            "source_title": a_src.get("public_title") or cand.get("topic") or a_pub,
            "source_thumb_path": a_src.get("source_thumb_path") or "",
            "published": a_src.get("published") or "",
            "caption_anchor": [960, 960] if v2_receipts else [640, 620],
        }
        if story_plan.get("cold_open_cues") and act["clip_idx"] == story_plan.get("cold_open_clip_idx", 0):
            seg["cold_open_cues"] = story_plan["cold_open_cues"]
        segments.append(seg)
        cum_t += a_dur

    primary_act = acts[0]
    primary_clip = acquired_clips[primary_act["clip_idx"]]
    primary_src = primary_clip["src_entry"]
    primary_vid = primary_clip["vid"]
    src_eval = primary_clip["eval"]
    total_dur = max(60.0, round(cum_t, 2))
    display_publisher = " / ".join(act_publishers[:3]) or (primary_src.get("publisher") or "KlippingSA")
    extra_credits = " | ".join(f"{pub}: {url}" for pub, url in zip(act_publishers, act_urls))
    full_desc = f"{story_plan['description_summary']}\n\nFeatured Creators: {extra_credits}".strip()

    passage: dict[str, Any] = {
        "start": 0.0,
        "end": total_dur,
        "video_title": story_plan["video_title"],
        "thumbnail_quote": story_plan.get("thumbnail_quote"),
        "thumbnail_badge": story_plan.get("thumbnail_badge"),
        "description_summary": full_desc,
        "topic_anchor": cand.get("topic") or story_plan["video_title"],
        "text": " ".join(a["text"] for a in acts),
        "evidence_quote": segments[0]["evidence_quote"],
        "context_cards": [],
    }
    body_dur_est = total_dur
    neural_params, neural_u, ep_state = director.decide_episode_params(
        src_eval["metrics"],
        passage_stats={"duration_s": body_dur_est, "words_per_min": len(passage_words) * 60.0 / body_dur_est},
        editorial_stats={"receipt_candidates": 2, "cutout_candidates": 3},
        is_short=False,
        explore=True,
    )
    print(f"[neural-director] episode_plan_story vid={primary_vid} acts={len(acts)} params={neural_params}", flush=True)

    long_y_ratio = _detect_bottom_lower_third_y_ratio(Path(primary_src["path"]))
    dodge_spans = _detect_lower_third_dodge_spans(
        Path(primary_src["path"]), float(primary_act["start"]), float(primary_act["end"])
    )
    font_sz_cfg = (
        max(80, min(86, int(neural_params.get("subtitle_font_size", 66)) + 16))
        if v3_masterclass
        else (int(neural_params.get("subtitle_font_size", 66)) if v2_receipts else 46)
    )
    thumb_ctx_tag = ""
    if v3_masterclass and passage.get("thumbnail_badge"):
        tq_low = str(passage.get("thumbnail_quote") or "").lower()
        badge_toks = [t for t in re.findall(r"[a-z0-9]+", str(passage["thumbnail_badge"]).lower()) if len(t) >= 4]
        if not tq_low or not any(bt in tq_low for bt in badge_toks):
            thumb_ctx_tag = str(passage["thumbnail_badge"]).strip()[:24]

    project_cfg: dict[str, Any] = {
        "channel": "klippingsa",
        "kind": "long",
        "clip_headline": passage["video_title"],
        "source_dialogue_mode": "trending_multi_clip",
        "story_spine": list(SPINE),
        "audio_dips_enabled": True,
        "caption_profile": {
            "channel": "klippingsa",
            "font_size": font_sz_cfg,
            "high_contrast": True,
            "long_y_ratio": long_y_ratio,
            "lower_third_dodge_spans": dodge_spans,
        },
        "segments": segments,
        **({"thumbnail_quote": passage["thumbnail_quote"]} if passage.get("thumbnail_quote") else {}),
        **({"thumbnail_badge": passage["thumbnail_badge"]} if passage.get("thumbnail_badge") else {}),
        **({"thumbnail_context_tag": thumb_ctx_tag} if thumb_ctx_tag else {}),
    }

    if len(acts) >= 2:
        try:
            from PIL import Image as _PILImg
            from klippingsa_thumbnail import _detect_all as _th_detect_all
            from klippingsa_story_paths import DATA_ROOT as _TH_DATA_ROOT

            act2_clip = acquired_clips[acts[1]["clip_idx"]]
            act2_src = act2_clip["src_entry"]
            act2_pub = str(act2_src.get("publisher") or "Act 2 Creator").strip()
            act2_mid = round(0.5 * (float(acts[1]["start"]) + float(acts[1]["end"])), 2)
            b_slug = re.sub(r"[^a-z0-9_-]+", "_", str(cand.get("bundle_id") or primary_vid).lower()).strip("_") or primary_vid
            dest_sub = storage.output(f"research/story_thumb_{b_slug}/act2_face.jpg").resolve()
            dest_sub.parent.mkdir(parents=True, exist_ok=True)
            cap_res = subprocess.run(
                ["ffmpeg", "-y", "-ss", str(act2_mid), "-i", str(act2_src["path"]), "-frames:v", "1", "-q:v", "2", str(dest_sub)],
                capture_output=True, text=True, check=False,
            )
            if cap_res.returncode == 0 and dest_sub.is_file() and dest_sub.is_relative_to(_TH_DATA_ROOT.resolve()):
                with _PILImg.open(dest_sub) as pim:
                    det_faces = _th_detect_all(pim.convert("RGB"), (0.0, 0.0, 1.0, 1.0)) or []
                good_faces = [
                    (fb, sc) for fb, sc in det_faces
                    if float(fb[3]) >= 0.14
                    and 0.0 <= float(fb[0]) < float(fb[0]) + float(fb[2]) <= 1.0
                    and 0.0 <= float(fb[1]) < float(fb[1]) + float(fb[3]) <= 1.0
                ]
                if good_faces:
                    best_fb, _ = max(good_faces, key=lambda item: float(item[1]))
                    segments[0]["thumbnail_subject"] = act_publishers[0] if act_publishers else display_publisher
                    project_cfg["thumbnail_target"] = act2_pub
                    project_cfg["thumbnail_verified_subjects"] = [{
                        "subject": act2_pub,
                        "identity_verified": True,
                        "source_url": str(act2_src.get("url") or f"https://www.youtube.com/watch?v={act2_clip['vid']}"),
                        "path": str(dest_sub),
                        "sha256": base._file_sha(dest_sub),
                        "face_box": [round(float(v), 4) for v in best_fb],
                        "safe_crop": [0.0, 0.0, 1.0, 1.0],
                    }]
                    print(
                        f"[cloud-long] story_split_face act1={act_publishers[0]!r} act2={act2_pub!r} box={[round(float(v), 3) for v in best_fb]}",
                        flush=True,
                    )
        except Exception as sf_exc:
            print(f"[cloud-long] story_split_face_warn err={type(sf_exc).__name__}", flush=True)

    bundle_id = str(cand.get("bundle_id") or primary_vid)
    manifest: dict[str, Any] = {
        "channel": "klippingsa",
        "topic_id": f"cloud_story_{bundle_id}",
        "primary_source_id": primary_vid,
        "sources": list(records_by_id.values()),
        "story_spine": list(SPINE),
        "projects": [project_cfg],
        "source_thumb_path": primary_src.get("source_thumb_path") or "",
        "source_title": cand.get("topic") or primary_src.get("public_title") or passage["video_title"],
        "source_channel": display_publisher,
        "neural_director_params": neural_params,
        "neural_thumbnail_style": neural_params.get("thumbnail_style_arm"),
        **({"thumbnail_badge": passage["thumbnail_badge"]} if passage.get("thumbnail_badge") else {}),
    }

    return {
        "vid": primary_vid,
        "bundle_id": bundle_id,
        "manifest": manifest,
        "project_cfg": project_cfg,
        "segment": segments[0],
        "passage": passage,
        "src_entry": primary_src,
        "display_publisher": display_publisher,
        "passage_words": passage_words,
        "src_eval": src_eval,
        "ep_state": ep_state,
        "neural_u": neural_u,
        "neural_params": neural_params,
        "body_dur_est": body_dur_est,
        "act_spans": act_spans,
        "act_urls": act_urls,
        "distinct_source_ids": list(records_by_id.keys()),
        "source_meta_by_id": source_meta_by_id,
    }, None


def _resolve_long_story_mode(*, seed_video_id: str | None, story_mode: str) -> str:
    """Route daily auto mode strictly to trending_story (no silent single_clip switch on 2nd daily run)."""
    if seed_video_id or story_mode == "single_clip":
        return "single_clip"
    return "trending_story"


def _select_auto_story_candidates(
    *,
    effective_mode: str,
    story_mode: str,
    dry_run: bool,
    bundle_cands: list[dict[str, Any]],
    single_cands: list[dict[str, Any]],
    allow_single_fallback: bool,
) -> list[dict[str, Any]]:
    """Strongly prefer clean multi-clip story_bundles in auto/trending_story mode before single-clip fallback."""
    if effective_mode != "trending_story":
        return list(single_cands)
    ranked_bundles = sorted(
        bundle_cands,
        key=lambda b: (
            1 if (int(b.get("clean_transcript_count") or 0) >= 2 and len(b.get("clips") or []) >= 2) else 0,
            1 if len(b.get("clips") or []) >= 2 else 0,
            int(b.get("clean_transcript_count") or 0),
            int(b.get("drama_score") or 90),
            float(b.get("viral_heat") or 0.0),
        ),
        reverse=True,
    )
    if (story_mode == "trending_story" and dry_run) or not allow_single_fallback:
        return ranked_bundles
    return ranked_bundles + list(single_cands)


_LONG_REPAIRABLE_CODES = frozenset({
    "WATCHDOG_WRONG_ENTITY_OR_RECEIPT",
    "WATCHDOG_TTS_MISPRONUNCIATION_OR_BAD_CROP",
    "WATCHDOG_UI_TRUNCATION_OR_COLLISION",
})
_LONG_REPAIR_HINTS = frozenset({
    "drop_bad_receipts_and_rerender",
    "resynthesize_tts_and_rerender",
    "strip_inserts_and_rerender",
})


def _merge_learned_rules(*rule_lists: list[str] | None) -> list[str]:
    """Deduplicate and merge editorial rule strings preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    for lst in rule_lists:
        for item in (lst or []):
            clean = re.sub(r"\s+", " ", str(item or "")).strip()
            if not clean:
                continue
            key = clean.casefold()
            if key not in seen:
                seen.add(key)
                out.append(clean)
    return out


def _is_long_wd_repairable(wd_res: dict[str, Any]) -> bool:
    """Return True when a failing watchdog result can be autonomously repaired in 1 retry."""
    if not isinstance(wd_res, dict) or wd_res.get("passed"):
        return False
    hint = str(wd_res.get("repair_hint") or "none").strip()
    if hint == "reject_clip":
        return False
    codes = {str(c or "").strip() for c in (wd_res.get("failure_codes") or []) if str(c or "").strip()}
    return bool(codes & _LONG_REPAIRABLE_CODES) or hint in _LONG_REPAIR_HINTS


def _filter_manifest_by_self_learning(
    manifest: dict[str, Any],
    *,
    sl_mem: dict[str, Any],
    wd_res: dict[str, Any],
) -> dict[str, Any]:
    """Return a deep-copied manifest stripped of learned entity mismatches and flagged overlays."""
    import copy

    repaired = copy.deepcopy(manifest)
    codes = {str(c or "").strip() for c in (wd_res.get("failure_codes") or []) if str(c or "").strip()}
    hint = str(wd_res.get("repair_hint") or "none").strip()
    entity_mismatches = sl_mem.get("entity_mismatches") if isinstance(sl_mem, dict) else {}
    if not isinstance(entity_mismatches, dict):
        entity_mismatches = {}

    def _matches_learned_mismatch(item: dict[str, Any]) -> bool:
        if not isinstance(item, dict) or not entity_mismatches:
            return False
        lbl_blob = " ".join(
            str(item.get(k) or "")
            for k in ("display_label", "label", "subject", "author", "entity", "query")
        ).casefold()
        full_blob = " ".join(
            str(item.get(k) or "")
            for k in (
                "display_label", "label", "subject", "author", "entity", "query",
                "source_title", "reason", "extract", "text", "snippet", "title", "url",
            )
        ).casefold()
        for ent_key, banned_terms in entity_mismatches.items():
            ent_l = str(ent_key or "").strip().casefold()
            if not ent_l:
                continue
            if ent_l in lbl_blob or ent_l in full_blob:
                for bt in (banned_terms or []):
                    bt_l = str(bt or "").strip().casefold()
                    if bt_l and bt_l in full_blob:
                        return True
        return False

    drop_receipts = "WATCHDOG_WRONG_ENTITY_OR_RECEIPT" in codes or hint == "drop_bad_receipts_and_rerender"
    strip_ui = "WATCHDOG_UI_TRUNCATION_OR_COLLISION" in codes or hint == "strip_inserts_and_rerender"

    orig_vr = list(repaired.get("video_receipts") or [])
    orig_co = list(repaired.get("verified_person_cutouts") or [])
    orig_sc = list(repaired.get("verified_social_cards") or [])

    kept_vr = [r for r in orig_vr if not _matches_learned_mismatch(r)]
    kept_co = [c for c in orig_co if not _matches_learned_mismatch(c)]
    kept_sc = [s for s in orig_sc if not _matches_learned_mismatch(s)]

    removed_by_mem = (len(kept_vr) < len(orig_vr)) or (len(kept_co) < len(orig_co)) or (len(kept_sc) < len(orig_sc))
    if drop_receipts and not removed_by_mem:
        kept_vr = []
        kept_co = []
    if strip_ui:
        kept_sc = []

    repaired["video_receipts"] = kept_vr
    repaired["verified_person_cutouts"] = kept_co
    repaired["verified_social_cards"] = kept_sc

    projs = repaired.get("projects") or []
    if projs and isinstance(projs[0], dict):
        proj0 = projs[0]
        if isinstance(proj0.get("thumbnail_verified_subjects"), list):
            kept_subs = [sub for sub in proj0["thumbnail_verified_subjects"] if not _matches_learned_mismatch(sub)]
            if drop_receipts and len(kept_subs) == len(proj0["thumbnail_verified_subjects"]) and not removed_by_mem:
                kept_subs = []
            if kept_subs:
                proj0["thumbnail_verified_subjects"] = kept_subs
            else:
                proj0.pop("thumbnail_verified_subjects", None)
                proj0.pop("thumbnail_target", None)

    if isinstance(repaired.get("editorial_brief"), dict):
        eb = repaired["editorial_brief"]
        eb["receipts"] = kept_vr
        eb["cutouts"] = kept_co
        eb["social_cards"] = kept_sc
    return repaired


def _build_full_ep_transcript_and_act_summaries(
    *,
    cand_story_mode: str,
    project_cfg: dict[str, Any],
    split_acts: list[dict[str, Any]],
    passage: dict[str, Any],
    src_entry: dict[str, Any],
    display_publisher: str,
    vid: str,
    receipts_engine: Any = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Build combined multi-act transcript and topic-sanitized act_summaries for pacing & watchdog QA."""
    ep_topic = str(passage.get("topic_anchor") or passage.get("video_title") or "").strip()
    act_summaries: list[dict[str, Any]] = []
    if cand_story_mode == "trending_story":
        cur_a_t = 0.0
        for a_i, a_seg in enumerate(project_cfg.get("segments") or [], start=1):
            if not isinstance(a_seg, dict) or a_seg.get("narration_path"):
                continue
            a_d = max(0.5, float(a_seg.get("source_end", 0.0)) - float(a_seg.get("source_start", 0.0)))
            act_summaries.append({
                "act_idx": a_i,
                "act_label": str(a_seg.get("act_label") or f"Act {a_i}"),
                "publisher": str(a_seg.get("evidence_attribution") or display_publisher),
                "source_id": str(a_seg.get("source_id") or vid),
                "start": round(cur_a_t, 2),
                "end": round(cur_a_t + a_d, 2),
                "duration": round(a_d, 2),
                "text": str(a_seg.get("text") or ""),
                "evidence_quote": str(a_seg.get("evidence_quote") or ""),
                "source_title": str(a_seg.get("source_title") or ""),
                "topic_anchor": ep_topic,
            })
            cur_a_t += a_d
    elif split_acts:
        cur_a_t = 0.0
        for a_i, a_row in enumerate(split_acts, start=1):
            a_d = float(a_row.get("duration") or max(0.5, float(a_row.get("end", 0.0)) - float(a_row.get("start", 0.0))))
            act_summaries.append({
                "act_idx": a_i,
                "act_label": f"Act {a_i}",
                "publisher": display_publisher,
                "source_id": vid,
                "start": round(cur_a_t, 2),
                "end": round(cur_a_t + a_d, 2),
                "duration": round(a_d, 2),
                "text": str(a_row.get("text") or ""),
                "evidence_quote": str(a_row.get("evidence_quote") or ""),
                "source_title": str(src_entry.get("public_title") or ""),
                "topic_anchor": ep_topic,
            })
            cur_a_t += a_d

    text_chunks: list[str] = []
    seen_chunks: set[str] = set()
    for raw_chunk in (
        str(passage.get("text") or "").strip(),
        *(str(a.get("text") or "").strip() for a in act_summaries),
    ):
        if raw_chunk and raw_chunk not in seen_chunks:
            seen_chunks.add(raw_chunk)
            text_chunks.append(raw_chunk)
    full_ep_transcript = " ".join(text_chunks).strip()

    extract_fn = getattr(receipts_engine, "_extract_relevant_title_segment", None) if receipts_engine is not None else None
    topic_tokens = {
        tok for tok in re.findall(r"[a-z0-9]+", ep_topic.casefold())
        if len(tok) >= 4 and tok not in {"south", "africa", "podcast", "video", "interview", "episode", "trending", "story"}
    }
    for a in act_summaries:
        raw_st = str(a.get("source_title") or "").strip()
        if not raw_st:
            continue
        if callable(extract_fn):
            a["source_title"] = str(
                extract_fn(raw_st, topic_anchor=ep_topic, transcript_text=full_ep_transcript) or ""
            ).strip()
        elif topic_tokens:
            parts = [p.strip() for p in re.split(r"\s*(?:\||•|//|—| - )\s*", raw_st) if p.strip()]
            if len(parts) > 1:
                matched = next((p for p in parts if any(tok in p.casefold() for tok in topic_tokens)), "")
                a["source_title"] = matched
            elif not any(tok in raw_st.casefold() for tok in topic_tokens):
                a["source_title"] = ""
    return full_ep_transcript, act_summaries


def _filter_offtopic_social_cards(
    social_cards: list[dict[str, Any]],
    *,
    topic_anchor: str,
    transcript_text: str,
    receipts_engine: Any,
) -> list[dict[str, Any]]:
    """Final entity-leak guard dropping off-topic editorial/context/tweet cards before story_first.run()."""
    if not (topic_anchor.strip() or transcript_text.strip()):
        return list(social_cards or [])
    rel_fn = getattr(receipts_engine, "_is_callout_topic_relevant", None) if receipts_engine is not None else None
    if not callable(rel_fn):
        return list(social_cards or [])
    kept: list[dict[str, Any]] = []
    for sc in (social_cards or []):
        if not isinstance(sc, dict):
            continue
        c_kind = str(sc.get("card_kind") or "").strip().casefold()
        if c_kind in {"editorial_callout", "context_callout", "tweet_receipt"}:
            probe_txt = " ".join(
                str(sc.get(k) or "").strip()
                for k in ("badge_tag", "author", "headline", "text", "body")
                if str(sc.get(k) or "").strip()
            )
            if probe_txt and not rel_fn(probe_txt, topic_anchor=topic_anchor, transcript_text=transcript_text):
                continue
        kept.append(sc)
    return kept


def _invoke_long_watchdog_audit(
    audit_fn: Any,
    media_path: Path,
    *,
    title: str,
    publisher: str,
    source_titles: list[str],
    story_mode: str,
    distinct_source_count: int,
    temp_dir: Path,
    cards_meta: list[dict[str, Any]] | None = None,
    topic_anchor: str = "",
    transcript_text: str = "",
) -> dict[str, Any]:
    """Invoke long-form watchdog audit_fn passing Wave 11 card/topic/transcript QA kwargs when supported."""
    import inspect as _wd_inspect

    kw: dict[str, Any] = {
        "title": title,
        "publisher": publisher,
        "source_titles": source_titles,
        "story_mode": story_mode,
        "distinct_source_count": distinct_source_count,
        "temp_dir": temp_dir,
    }
    try:
        sig = _wd_inspect.signature(audit_fn)
        params = sig.parameters
        has_varkw = any(p.kind == _wd_inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        params = {}
        has_varkw = False
    if has_varkw or "cards_meta" in params:
        kw["cards_meta"] = list(cards_meta or [])
    if has_varkw or "topic_anchor" in params:
        kw["topic_anchor"] = str(topic_anchor or "")
    if has_varkw or "transcript_text" in params:
        kw["transcript_text"] = str(transcript_text or "")
    return audit_fn(media_path, **kw)


def _attempt_long_self_repair(
    *,
    vid: str,
    wd_res: dict[str, Any],
    manifest: dict[str, Any],
    run_cfg: dict[str, Any],
    state_dir: Path,
    nd_mod,
    render_fn,
    audit_fn,
    title: str,
    publisher: str,
    source_titles: list[str],
    story_mode_val: str,
    distinct_source_count: int,
    temp_dir: Path,
    min_av_score: float = 70.0,
    tts_resynth_ctx: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    """Run max-1 autonomous self-repair render + watchdog re-audit when repairable defects fire."""
    sl_mem = (
        nd_mod.load_self_learning_memory(state_dir)
        if hasattr(nd_mod, "load_self_learning_memory")
        else {}
    )
    if not _is_long_wd_repairable(wd_res):
        return wd_res, sl_mem, None

    repaired_manifest = _filter_manifest_by_self_learning(manifest, sl_mem=sl_mem, wd_res=wd_res)
    codes = {str(c or "").strip() for c in (wd_res.get("failure_codes") or []) if str(c or "").strip()}
    hint = str(wd_res.get("repair_hint") or "none").strip()

    if (
        ("WATCHDOG_TTS_MISPRONUNCIATION_OR_BAD_CROP" in codes or hint == "resynthesize_tts_and_rerender")
        and isinstance(tts_resynth_ctx, dict)
        and tts_resynth_ctx.get("story_mode") == "single_clip"
        and len(tts_resynth_ctx.get("split_acts") or []) == 3
        and len((tts_resynth_ctx.get("tone_pkg") or {}).get("bridges") or []) == 4
    ):
        new_pron = sl_mem.get("tts_pronunciations") if isinstance(sl_mem, dict) else None
        new_bridges = _synthesize_four_bridge_segments(
            vid=vid,
            publisher=publisher,
            topic_anchor=str(tts_resynth_ctx.get("topic_anchor") or title),
            source_sha256=str(tts_resynth_ctx.get("source_sha256") or ""),
            acts=tts_resynth_ctx["split_acts"],
            bridges_spec=tts_resynth_ctx["tone_pkg"]["bridges"],
            raw_words_all=tts_resynth_ctx["raw_words_all"],
            storage=tts_resynth_ctx["storage"],
            api_key=str(tts_resynth_ctx.get("api_key") or ""),
            extra_pronunciations=new_pron if isinstance(new_pron, dict) else None,
            force_resynthesize=True,
        )
        if len(new_bridges) == 4:
            pub_date = tts_resynth_ctx.get("published") or ""
            for br in new_bridges:
                br["published"] = pub_date
            projs = repaired_manifest.get("projects") or []
            if projs and isinstance(projs[0], dict):
                act_rows = [
                    s for s in (projs[0].get("segments") or [])
                    if isinstance(s, dict) and not s.get("narration_path")
                ]
                if len(act_rows) == 3:
                    projs[0]["segments"] = [
                        new_bridges[0],
                        act_rows[0],
                        new_bridges[1],
                        act_rows[1],
                        new_bridges[2],
                        act_rows[2],
                        new_bridges[3],
                    ]

    rep_res = render_fn(APP_ROOT, manifest=repaired_manifest, config=run_cfg) or {}
    rep_rendered = rep_res.get("rendered") or []
    rep_thumb = rep_res.get("thumbnail") or {}
    rep_qr = rep_res.get("quality_review") or {}
    rep_qr0 = (rep_qr.get("media") or [{}])[0] if isinstance(rep_qr.get("media"), list) and rep_qr.get("media") else {}
    rep_mm = rep_qr0.get("multimodal_review") or {}
    rep_av_score = rep_mm.get("total")
    if (
        not rep_rendered
        or rep_res.get("production_ready") is not True
        or rep_thumb.get("status") == "HOLD"
        or not rep_thumb.get("path")
        or float(rep_av_score or 0) < min_av_score
    ):
        fail_wd = {
            **wd_res,
            "passed": False,
            "failure_codes": list(wd_res.get("failure_codes") or []) + ["SELF_REPAIR_RENDER_FAILED"],
        }
        if hasattr(nd_mod, "ingest_watchdog_learning"):
            sl_mem = nd_mod.ingest_watchdog_learning(state_dir, fail_wd, kind="long", vid=vid, auto_repaired=True)
        print(
            f"[long-self-repair] vid={vid} passed=False score={rep_av_score} stage=render_or_av",
            flush=True,
        )
        return fail_wd, sl_mem, None

    rep_media_path = Path(rep_rendered[0]["path"])
    rep_proj0 = (repaired_manifest.get("projects") or [{}])[0] if isinstance(repaired_manifest, dict) else {}
    rep_topic_anchor = str(
        (tts_resynth_ctx or {}).get("topic_anchor")
        or repaired_manifest.get("topic_anchor")
        or title
    )
    rep_transcript_text = " ".join(
        str(s.get("text") or "").strip()
        for s in (rep_proj0.get("segments") or [])
        if isinstance(s, dict) and not s.get("narration_path") and str(s.get("text") or "").strip()
    )
    rep_wd = _invoke_long_watchdog_audit(
        audit_fn,
        rep_media_path,
        title=title,
        publisher=publisher,
        source_titles=source_titles,
        story_mode=story_mode_val,
        distinct_source_count=distinct_source_count,
        temp_dir=temp_dir,
        cards_meta=list(repaired_manifest.get("verified_social_cards") or []),
        topic_anchor=rep_topic_anchor,
        transcript_text=rep_transcript_text,
    )
    print(
        f"[long-self-repair] vid={vid} passed={rep_wd.get('passed')} score={rep_wd.get('watchability_score')} "
        f"codes={rep_wd.get('failure_codes')}",
        flush=True,
    )
    if hasattr(nd_mod, "ingest_watchdog_learning"):
        sl_mem = nd_mod.ingest_watchdog_learning(state_dir, rep_wd, kind="long", vid=vid, auto_repaired=True)
    return rep_wd, sl_mem, {
        "res": rep_res,
        "rendered": rep_rendered,
        "media_path": rep_media_path,
        "media_sha": str(rep_rendered[0].get("sha256") or ""),
        "thumb_path": Path(rep_thumb["path"]) if isinstance(rep_thumb.get("path"), str) else None,
        "av_score": rep_av_score,
        "mm": rep_mm,
        "manifest": repaired_manifest,
    }


def execute_long_cloud_cycle(
    *,
    seed_video_id: str | None = None,
    dry_run: bool = False,
    v2_receipts: bool = False,
    v3_masterclass: bool = False,
    story_mode: str = "auto",
) -> dict[str, Any]:
    os.environ["SA_BOT_KLIPPINGSA_LONG_VISUAL_RHYTHM"] = "1"
    os.environ["SA_BOT_KLIPPINGSA_LONG_INSERTS"] = "1"
    os.environ["SA_BOT_KLIPPINGSA_AUDIO_DIPS"] = "1"
    os.environ["SA_BOT_KLIPPINGSA_FULL_PROFANITY_DIPS"] = "1"
    os.environ["SA_BOT_KLIPPINGSA_CLEAN_OUTRO"] = "1"
    if v3_masterclass:
        v2_receipts = True
        os.environ["SA_BOT_KLIPPINGSA_LONG_V3"] = "1"
    if v2_receipts:
        os.environ["SA_BOT_KLIPPINGSA_LONG_1080P"] = "1"
        os.environ["SA_BOT_KLIPPINGSA_LONG_SUBTITLES"] = "1"
        os.environ["SA_BOT_KLIPPINGSA_LONG_RECEIPTS"] = "1"
        os.environ["SA_BOT_KLIPPINGSA_LONG_REAL_CUTOUTS"] = "1"
        os.environ["SA_BOT_KLIPPINGSA_LONG_BASS_DROPS"] = "1"
    storage = base._patch_cloud_runtime()
    os.environ["SA_BOT_KLIPPINGSA_AV_REVIEW_MODEL"] = "gemini-3-flash-preview"
    os.environ["SA_BOT_KLIPPINGSA_ASR_AUDIT_MODEL"] = "gemini-3-flash-preview"
    os.environ["GEMINI_MODEL"] = "gemini-3-flash-preview"
    persist = base.PERSIST_ROOT
    state_dir = persist / "state"
    for _stale_img in (state_dir / "latest_long_preview.jpg", state_dir / "latest_long_thumbnail.jpg"):
        try:
            _stale_img.unlink(missing_ok=True)
        except OSError:
            pass
    import klippingsa_neural_director as nd
    import klippingsa_story_first as story_first
    from sources.klippingsa_trace_short import SPINE

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    t0 = time.monotonic()
    print(f"[cloud-long] cycle_start stamp={stamp} work_root={storage.data_root}", flush=True)

    yt, creds, vol_token, ch_item = base._youtube_client(persist)
    boot_keys = klippingsa_gemini_pool.get_api_keys()
    gem_key_boot = boot_keys[0] if boot_keys else ""
    clipped_dna = nd.study_clipped_sa_channel(yt, state_dir, api_key=gem_key_boot)
    yt_sync_res = nd.sync_youtube_performance_rewards(yt, CHANNEL_ID, state_dir, dna=clipped_dna)
    director = nd.KlippingSANeuralDirector(state_dir, dna=clipped_dna)
    sl_mem: dict[str, Any] = (
        nd.load_self_learning_memory(state_dir)
        if hasattr(nd, "load_self_learning_memory")
        else {}
    )
    comment_sync_res: dict[str, Any] = (
        nd.sync_live_comment_critiques(yt, CHANNEL_ID, state_dir, api_key=gem_key_boot)
        if hasattr(nd, "sync_live_comment_critiques")
        else {"checked_videos": 0, "critique_comments": 0, "rules_added": 0}
    )
    if int((comment_sync_res or {}).get("rules_added") or 0) > 0 and hasattr(nd, "load_self_learning_memory"):
        sl_mem = nd.load_self_learning_memory(state_dir)
    learned_rules = _merge_learned_rules(
        nd.get_learned_editorial_rules(state_dir),
        sl_mem.get("editorial_rules") if isinstance(sl_mem, dict) else [],
    )
    learned_lessons: list[str] = list(learned_rules)
    neural_summary: dict[str, Any] = {
        "clipped_sa_dna_samples": int(clipped_dna.get("sample_count") or 0),
        "clipped_sa_median_dur_s": clipped_dna.get("median_duration_s"),
        "clipped_sa_median_vel": clipped_dna.get("median_views_per_hour"),
        "yt_rewards_synced": yt_sync_res,
        "comment_critiques_synced": comment_sync_res,
        "director_episodes": director.editorial_mlp.episodes,
        "learned_rules_count": len(learned_rules),
    }
    print(
        f"[neural-director] init episodes={director.editorial_mlp.episodes} dna_samples={clipped_dna.get('sample_count')} "
        f"med_dur={clipped_dna.get('median_duration_s')}s yt_synced={yt_sync_res.get('updated', 0)} "
        f"comments_rules={comment_sync_res.get('rules_added', 0)} rules={len(learned_rules)}",
        flush=True,
    )

    ignore_cooldown = os.environ.get("KLIPPINGSA_IGNORE_COOLDOWN") == "1"
    if not dry_run and not seed_video_id and not ignore_cooldown:
        hours_since = _hours_since_last_public_long(yt, ch_item)
        if hours_since is not None and hours_since < 6.0:
            print(f"[cloud-long] cooldown_skip hours_since_last_public_long={hours_since:.2f} (< 6.0h)", flush=True)
            return _flush_long_report(
                persist=persist,
                stamp=stamp,
                dry_run=dry_run,
                published_receipt={"status": "SKIPPED_LONG_COOLDOWN", "hours_since_last_public_long": round(hours_since, 2)},
                attempts=[],
                creds=creds,
                vol_token=vol_token,
                neural_summary=neural_summary,
            )

    seen_urls, seen_titles = base._already_published_sources(yt, ch_item, persist)
    recent_holds = _load_recent_long_holds(persist)
    watchlist = base._load_watchlist()
    allowed_channel_ids = {cfg["channel_id"] for cfg in watchlist.values()}
    intl_restricted_channel_ids = {
        cfg["channel_id"] for cfg in watchlist.values() if cfg.get("require_sa_for_international_titles")
    }

    fire_topics = _fetch_sa_fire_topics_live(persist / "state")
    queued_cands = _discover_queued_long_candidates(
        persist,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seed_video_id=seed_video_id,
    )
    live_cands = _discover_long_candidates(
        yt,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seed_video_id=seed_video_id,
        max_candidates=24,
        fire_topics=fire_topics,
    )
    mode_hist = _load_long_mode_history(persist)
    today_key = _quota_day_key_utc()
    today_trending = _count_mode_today(mode_hist, today_key, "trending_story")
    effective_mode = _resolve_long_story_mode(seed_video_id=seed_video_id, story_mode=story_mode)
    bundle_cands: list[dict[str, Any]] = []
    if effective_mode == "trending_story":
        raw_bundles = _discover_queued_story_bundles(persist, seen_urls=seen_urls, seen_titles=seen_titles)
        has_clean_queued = any(int(b.get("clean_transcript_count") or 0) >= 2 for b in raw_bundles)
        if not raw_bundles or not has_clean_queued:
            live_bundles = _discover_trending_story_bundles(
                yt,
                fire_topics=fire_topics,
                seen_urls=seen_urls,
                seen_titles=seen_titles,
                max_bundles=3,
            )
            if not live_bundles and fire_topics:
                try:
                    from tools.klippingsa_trend_radar import discover_trending_youtube_clips

                    rad_res = discover_trending_youtube_clips(
                        fire_topics,
                        seen_urls=seen_urls,
                        seen_titles=seen_titles,
                        yt=yt,
                        max_age_hours=96.0,
                    ) or {}
                    live_bundles = list(rad_res.get("story_bundles") or [])[:3]
                except Exception as rad_b_exc:
                    print(f"[cloud-long] trend_radar_bundles_warn err={type(rad_b_exc).__name__}", flush=True)
            seen_bids = {str(b.get("bundle_id") or "") for b in raw_bundles}
            for lb in live_bundles:
                bid = str(lb.get("bundle_id") or "")
                if bid and bid not in seen_bids:
                    seen_bids.add(bid)
                    raw_bundles.append(lb)
        for bun in raw_bundles:
            clean_bun_clips = [
                cl for cl in (bun.get("clips") or [])
                if not base.is_corporate_copyright_source(
                    str(cl.get("publisher") or cl.get("publisher_hint") or cl.get("channel") or ""),
                    str(cl.get("public_title") or cl.get("title") or cl.get("search_anchor") or ""),
                    str(cl.get("channel_id") or cl.get("publisher_id") or ""),
                )
                and not base.is_clipper_hub_source(
                    str(cl.get("publisher") or cl.get("publisher_hint") or cl.get("channel") or ""),
                    str(cl.get("public_title") or cl.get("title") or cl.get("search_anchor") or ""),
                    str(cl.get("channel_id") or cl.get("publisher_id") or ""),
                )
            ]
            if len(clean_bun_clips) < 2:
                continue
            clean_tr_n = int(
                bun.get("clean_transcript_count")
                or sum(
                    1 for cl in clean_bun_clips
                    if cl.get("has_clean_transcript") or (bool(cl.get("has_en_subs")) and not bool(cl.get("is_heavy_non_english")))
                )
            )
            bundle_cands.append({
                "kind": "trending_story_bundle",
                "vid": bun["bundle_id"],
                "bundle_id": bun["bundle_id"],
                "topic": bun["topic"],
                "query": bun.get("query") or bun["topic"],
                "clips": clean_bun_clips,
                "clean_transcript_count": clean_tr_n,
                "publisher_hint": "Multi-Clip",
                "search_anchor": bun["topic"],
                "source": "story_bundles",
                "duration_s": sum(float(cl.get("duration_s") or 120.0) for cl in clean_bun_clips),
                "viral_heat": float(bun.get("combined_heat") or 0.0),
                "drama_score": 92,
            })

    if seed_video_id:
        combined = queued_cands + [c for c in live_cands if c["vid"] not in {q["vid"] for q in queued_cands}]
        seeded = [c for c in combined if c["vid"] == seed_video_id]
        candidates = seeded[:1] if seeded else combined[:4]
    else:
        queued_vids = {c["vid"] for c in queued_cands}
        ranked_live = _rank_long_candidates_with_gemini(
            [c for c in live_cands if c["vid"] not in queued_vids],
            dna=clipped_dna,
            learned_rules=learned_rules,
            fire_topics=fire_topics,
        )
        candidates = list(queued_cands) + list(ranked_live)
        candidates.sort(
            key=lambda c: (
                0 if c.get("source") == "long_queue" else 1,
                1 if c["vid"] in recent_holds else 0,
                -int(c.get("drama_score", 60)),
                -float(c.get("viral_heat") or 0.0),
            )
        )
        first_per_ch: list[dict[str, Any]] = []
        overflow_ch: list[dict[str, Any]] = []
        seen_ch_keys: set[str] = set()
        for c in candidates:
            ch_key = str(c.get("channel_id") or c.get("publisher_hint") or c["vid"]).strip().casefold()
            if ch_key not in seen_ch_keys:
                seen_ch_keys.add(ch_key)
                first_per_ch.append(c)
            else:
                overflow_ch.append(c)
        candidates = first_per_ch + overflow_ch
        candidates = _select_auto_story_candidates(
            effective_mode=effective_mode,
            story_mode=story_mode,
            dry_run=dry_run,
            bundle_cands=bundle_cands,
            single_cands=candidates,
            allow_single_fallback=(os.environ.get("KLIPPINGSA_ALLOW_SINGLE_CLIP_FALLBACK") == "1"),
        )

    pool_summary = [f"{c['vid']}({c['publisher_hint']}:{c.get('source', '')}:{int(c['duration_s'])}s)" for c in candidates]
    print(
        f"[cloud-long] story_mode={story_mode} effective_mode={effective_mode} today_trending={today_trending} "
        f"bundles={len(bundle_cands)} candidates={len(candidates)} queued={len(queued_cands)} "
        f"recent_holds={len(recent_holds)} pool={pool_summary}",
        flush=True,
    )

    base_cfg = json.loads((APP_ROOT / "config/klippingsa_story_first.json").read_text(encoding="utf-8-sig"))
    attempts: list[dict[str, Any]] = []
    published_receipt: dict[str, Any] | None = None
    render_attempts = 0
    acquire_attempts = 0

    for cand in candidates:
        if render_attempts >= 3 or acquire_attempts >= 24 or (time.monotonic() - t0) >= 2700.0:
            break
        cand_story_mode = "trending_story" if cand.get("kind") == "trending_story_bundle" else "single_clip"
        bundle_id: str | None = str(cand.get("bundle_id") or "") or None if cand_story_mode == "trending_story" else None
        act_spans: list[tuple[float, float, Path, float]] = []
        act_urls: list[str] = []
        distinct_source_ids: list[str] = []
        source_meta_by_id: dict[str, dict[str, Any]] = {}
        vid = cand["vid"]
        c_t0 = time.monotonic()
        acquire_attempts += 1
        print(f"[cloud-long] acquire_start vid={vid} mode={cand_story_mode}", flush=True)
        try:
            if cand_story_mode == "trending_story":
                story_job, story_err = _build_trending_story_job(
                    cand,
                    storage=storage,
                    director=director,
                    allowed_channel_ids=allowed_channel_ids,
                    intl_restricted_channel_ids=intl_restricted_channel_ids,
                    persist=persist,
                    gem_key_boot=gem_key_boot,
                    v2_receipts=v2_receipts,
                    v3_masterclass=v3_masterclass,
                    extra_asr_corrections=(sl_mem.get("asr_corrections") if isinstance(sl_mem, dict) else None),
                )
                print(
                    f"[cloud-long] story_acquire_done bundle={bundle_id} ok={story_job is not None} "
                    f"reason={story_err} elapsed={time.monotonic()-c_t0:.1f}s",
                    flush=True,
                )
                if story_job is None:
                    attempts.append({"vid": vid, "bundle_id": bundle_id, "stage": "story_acquire", "status": "SKIP", "reason": story_err})
                    _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                    continue
                vid = story_job["vid"]
                bundle_id = story_job["bundle_id"]
                manifest = story_job["manifest"]
                project_cfg = story_job["project_cfg"]
                segment = story_job["segment"]
                passage = story_job["passage"]
                src_entry = story_job["src_entry"]
                display_publisher = story_job["display_publisher"]
                passage_words = story_job["passage_words"]
                src_eval = story_job["src_eval"]
                ep_state = story_job["ep_state"]
                neural_u = story_job["neural_u"]
                neural_params = story_job["neural_params"]
                body_dur_est = story_job["body_dur_est"]
                act_spans = story_job["act_spans"]
                act_urls = list(story_job.get("act_urls") or [])
                distinct_source_ids = list(story_job.get("distinct_source_ids") or [])
                source_meta_by_id = dict(story_job.get("source_meta_by_id") or {})
            else:
                def _pre_whisper_cleanliness_gate(cand_mp4: Path, cand_meta: dict[str, Any]) -> dict[str, Any]:
                    ev = director.score_candidate_source(
                        cand_mp4,
                        meta={
                            "publisher": cand_meta.get("channel") or cand_meta.get("uploader") or cand["publisher_hint"],
                            "title": cand_meta.get("title") or cand["search_anchor"],
                            "drama_score": cand.get("drama_score", 70),
                            "duration_s": cand.get("duration_s") or 360.0,
                        },
                    )
                    print(
                        f"[neural-director] pre_whisper_eval vid={vid} score={ev['source_score']:.3f} "
                        f"reject={ev['hard_reject_reason']} pb={ev['metrics'].get('pillarbox_blur_score')} "
                        f"wm={ev['metrics'].get('static_watermark_score')}",
                        flush=True,
                    )
                    bypass = bool(seed_video_id and vid == seed_video_id)
                    is_clean_visual = (
                        not ev["hard_reject_reason"]
                        and float(ev["metrics"].get("pillarbox_blur_score") or 0.0) < 0.05
                        and float(ev["metrics"].get("static_watermark_score") or 0.0) < 0.10
                    )
                    soft_floor = 0.30 if is_clean_visual else 0.45
                    is_bad = (not bypass) and bool(ev["hard_reject_reason"] or ev["source_score"] < soft_floor)
                    if is_bad:
                        rej = ev["hard_reject_reason"] or f"NEURAL_SOURCE_SCORE_LOW:{ev['source_score']:.2f}"
                        if ev["hard_reject_reason"]:
                            director.record_render_feedback(
                                source_vid=vid,
                                source_features=ev["features"],
                                av_score=15.0,
                                production_ready=False,
                                hard_gate_failures=[rej],
                            )
                        return {"rejected": True, "reason": rej, "eval": ev}
                    return {"rejected": False, "eval": ev}

                src_entry, acq_err = _prepare_long_source_evidence(
                    vid,
                    search_anchor=cand["search_anchor"],
                    publisher_hint=cand["publisher_hint"],
                    storage=storage,
                    allowed_channel_ids=allowed_channel_ids,
                    intl_restricted_channel_ids=intl_restricted_channel_ids,
                    allow_unlisted_seed=bool(seed_video_id and vid == seed_video_id),
                    allow_discovered_sa=bool(cand.get("source") == "sa_viral_search" and int(cand.get("drama_score") or 0) >= 75),
                    cleanliness_gate_fn=_pre_whisper_cleanliness_gate,
                    persist=persist,
                )
                print(f"[cloud-long] acquire_done vid={vid} ok={src_entry is not None} reason={acq_err} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
                if src_entry is None:
                    attempts.append({"vid": vid, "stage": "acquire", "status": "SKIP", "reason": acq_err})
                    if acq_err and (acq_err.startswith("hd_check_failed:") or acq_err.startswith("neural_source_reject:")):
                        _record_recent_long_hold(persist, recent_holds, vid=vid, reason=acq_err)
                    _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                    continue

                src_eval = src_entry.get("neural_source_eval") or director.score_candidate_source(
                    Path(src_entry["path"]),
                    meta={
                        "publisher": src_entry.get("publisher"),
                        "title": src_entry.get("public_title"),
                        "drama_score": cand.get("drama_score", 70),
                        "duration_s": cand.get("duration_s") or 360.0,
                    },
                )
                print(
                    f"[neural-director] source_eval vid={vid} score={src_eval['source_score']:.3f} "
                    f"reject={src_eval['hard_reject_reason']} pb={src_eval['metrics'].get('pillarbox_blur_score')} "
                    f"wm={src_eval['metrics'].get('static_watermark_score')}",
                    flush=True,
                )
                is_clean_visual = (
                    not src_eval["hard_reject_reason"]
                    and float(src_eval["metrics"].get("pillarbox_blur_score") or 0.0) < 0.05
                    and float(src_eval["metrics"].get("static_watermark_score") or 0.0) < 0.10
                )
                soft_floor_post = 0.30 if is_clean_visual else 0.45
                if (not seed_video_id or vid != seed_video_id) and (src_eval["hard_reject_reason"] or src_eval["source_score"] < soft_floor_post):
                    rej_reason = src_eval["hard_reject_reason"] or f"NEURAL_SOURCE_SCORE_LOW:{src_eval['source_score']:.2f}"
                    if src_eval["hard_reject_reason"]:
                        director.record_render_feedback(
                            source_vid=vid,
                            source_features=src_eval["features"],
                            av_score=15.0,
                            production_ready=False,
                            hard_gate_failures=[rej_reason],
                        )
                    attempts.append({"vid": vid, "stage": "neural_source_gate", "status": "SKIP", "reason": rej_reason, "source_score": src_eval["source_score"]})
                    _record_recent_long_hold(persist, recent_holds, vid=vid, reason=rej_reason)
                    _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                    continue

                words = _extract_word_list(Path(src_entry["transcript_path"]))
                passage = _select_long_passage(
                    words,
                    source_title=src_entry["public_title"],
                    publisher=src_entry["publisher"],
                    mp4_path=Path(src_entry["path"]),
                )
                if passage is None:
                    attempts.append({"vid": vid, "stage": "select", "status": "HOLD", "reason": "NO_COMPLETE_LONG_PASSAGE"})
                    _record_recent_long_hold(persist, recent_holds, vid=vid, reason="NO_COMPLETE_LONG_PASSAGE")
                    _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                    continue

                raw_words_all = _extract_word_list(Path(src_entry["transcript_path"]))
                display_publisher = _resolve_display_publisher(
                    src_entry["publisher"],
                    passage.get("on_screen_show_name"),
                    context_text=f"{src_entry.get('public_title', '')} {passage.get('text', '')[:900]}",
                )
                if v3_masterclass:
                    try:
                        from sources import klippingsa_asr_polish
                        audited_words, audit_fixes = klippingsa_asr_polish.audit_selected_passage_with_pro(
                            Path(src_entry["path"]),
                            raw_words_all,
                            float(passage["start"]),
                            float(passage["end"]),
                            storage,
                            api_key=gem_key_boot,
                            title=passage["video_title"],
                            publisher=display_publisher,
                        )
                        if audit_fixes > 0 and audited_words:
                            p_s = float(passage["start"])
                            p_e = float(passage["end"])
                            span_w = [
                                w for w in audited_words
                                if float(w.get("end", 0.0)) >= p_s - 0.05 and float(w.get("start", 0.0)) <= p_e + 0.05
                            ]
                            _sanitize_sa_transcript_words_and_text(
                                audited_words,
                                title_ctx=f"{passage['video_title']} {src_entry.get('public_title', '')}",
                            )
                            if span_w:
                                _sanitize_sa_transcript_words_and_text(
                                    span_w,
                                    title_ctx=f"{passage['video_title']} {src_entry.get('public_title', '')}",
                                )
                                _lock_context_card_terms(span_w, passage.get("context_cards") or [])
                                span_text = " ".join(str(x.get("word") or x.get("text") or "").strip() for x in span_w)
                                passage["text"] = span_text
                                passage["evidence_quote"] = _pick_evidence_quote(span_w)
                                from klippingsa_thumbnail import words as norm_words
                                span_toks = norm_words(span_text)

                                def _has_subseq(quote_str: str) -> bool:
                                    toks = norm_words(quote_str)
                                    return bool(toks) and len(toks) <= len(span_toks) and any(
                                        span_toks[i:i + len(toks)] == toks
                                        for i in range(len(span_toks) - len(toks) + 1)
                                    )

                                tq = passage.get("thumbnail_quote")
                                if tq and not _has_subseq(str(tq)):
                                    passage["thumbnail_quote"] = None
                                if passage.get("emphasis_quotes"):
                                    passage["emphasis_quotes"] = [
                                        eq for eq in (passage.get("emphasis_quotes") or [])
                                        if _has_subseq(str(eq))
                                    ]
                                if passage.get("cold_open_cues"):
                                    span_sents = _sentence_spans(span_w) if span_w else []
                                    passage["cold_open_cues"] = _snap_cold_open_cues_to_sentences(
                                        passage["cold_open_cues"],
                                        span_sents,
                                        audited_words,
                                        min_s=float(passage.get("start", 0.0)),
                                        max_e=float(passage.get("end", 0.0)),
                                    )
                            if span_w:
                                from cut_scorer import is_inside_word as _is_inside_word_upd, sentence_completeness as _sc_upd

                                ok_sc, _ = _sc_upd(passage["text"])
                                if not ok_sc and len(span_w) > 20:
                                    for k in range(len(span_w) - 1, max(10, len(span_w) - 26), -1):
                                        cand_txt = " ".join(str(x.get("word") or x.get("text") or "").strip() for x in span_w[: k + 1]).strip()
                                        if not _sc_upd(cand_txt)[0]:
                                            continue
                                        cand_end_t = float(span_w[k]["end"])
                                        if _is_inside_word_upd(cand_end_t, audited_words):
                                            continue
                                        span_w = span_w[: k + 1]
                                        passage["text"] = cand_txt
                                        passage["evidence_quote"] = _pick_evidence_quote(span_w)
                                        nxt_aud = [float(x["start"]) for x in audited_words if float(x["start"]) >= cand_end_t - 0.001]
                                        pad_end_t = min(0.85, max(0.0, (min(nxt_aud) - cand_end_t - 0.03) * 0.90)) if nxt_aud else 0.50
                                        passage["end"] = round(cand_end_t + pad_end_t, 3)
                                        break
                                if _is_inside_word_upd(float(passage["start"]), audited_words):
                                    p_s_new = round(float(span_w[0]["start"]), 3)
                                    if _is_inside_word_upd(p_s_new, audited_words):
                                        ov_ends = [
                                            float(w["end"]) for w in audited_words
                                            if float(w.get("start", 0.0)) < p_s_new < float(w.get("end", 0.0))
                                        ]
                                        if ov_ends:
                                            p_s_new = round(max(ov_ends) + 0.01, 3)
                                    passage["start"] = p_s_new
                                if _is_inside_word_upd(float(passage["end"]), audited_words):
                                    p_e_new = round(float(span_w[-1]["end"]), 3)
                                    if _is_inside_word_upd(p_e_new, audited_words):
                                        ov_starts = [
                                            float(w["start"]) for w in audited_words
                                            if float(w.get("start", 0.0)) < p_e_new < float(w.get("end", 0.0))
                                        ]
                                        if ov_starts:
                                            p_e_new = round(min(ov_starts) - 0.01, 3)
                                    passage["end"] = p_e_new
                                passage["duration"] = round(max(1.0, float(passage["end"]) - float(passage["start"])), 3)
                            pro_tr_path = Path(src_entry["transcript_path"]).with_name(f"{vid}.pro_audit.json")
                            src_entry["transcript_sha256"] = _sync_and_write_transcript_json(
                                Path(src_entry["transcript_path"]),
                                pro_tr_path,
                                audited_words,
                            )
                            src_entry["transcript_path"] = str(pro_tr_path)
                            raw_words_all = _extract_word_list(pro_tr_path)
                            print(f"[cloud-long] pro_subtitle_audit fixes={audit_fixes}", flush=True)
                    except Exception as pro_exc:
                        print(f"[cloud-long] pro_subtitle_audit_warn err={type(pro_exc).__name__}", flush=True)
                passage_words = [
                    w
                    for w in raw_words_all
                    if float(w["end"]) >= float(passage["start"]) - 1.0
                    and float(w["start"]) <= float(passage["end"]) + 1.0
                ]
                try:
                    raw_words_all, pr_fixes = _apply_sa_slang_proofread_and_sync(
                        src_entry,
                        passage,
                        raw_words_all,
                        vid=vid,
                        api_key=gem_key_boot,
                        extra_asr_corrections=(sl_mem.get("asr_corrections") if isinstance(sl_mem, dict) else None),
                    )
                    if pr_fixes > 0:
                        raw_words_all = _extract_word_list(Path(src_entry["transcript_path"]))
                        p_s_pr = float(passage["start"])
                        p_e_pr = float(passage["end"])
                        passage_words = [
                            w for w in raw_words_all
                            if float(w["end"]) >= p_s_pr - 1.0 and float(w["start"]) <= p_e_pr + 1.0
                        ]
                        print(f"[cloud-long] sa_slang_proofread vid={vid} fixes={pr_fixes}", flush=True)
                except Exception as sl_exc:
                    print(f"[cloud-long] sa_slang_proofread_warn err={type(sl_exc).__name__}", flush=True)

                split_acts = _split_passage_into_three_acts(
                    raw_words_all,
                    float(passage["start"]),
                    float(passage["end"]),
                )
                if len(split_acts) == 3:
                    passage_words = [w for a in split_acts for w in (a.get("words") or [])] or passage_words
                    body_dur_est = max(60.0, sum(float(a["duration"]) for a in split_acts))
                else:
                    body_dur_est = max(60.0, float(passage["end"]) - float(passage["start"]))
                neural_params, neural_u, ep_state = director.decide_episode_params(
                    src_eval["metrics"],
                    passage_stats={"duration_s": body_dur_est, "words_per_min": len(passage_words) * 60.0 / body_dur_est},
                    editorial_stats={"receipt_candidates": 2, "cutout_candidates": 3},
                    is_short=False,
                    explore=True,
                )
                print(f"[neural-director] episode_plan vid={vid} params={neural_params}", flush=True)

                topic_id = f"cloud_long_{vid}"
                evidence_id = f"{vid}-long-body"
                record = {
                    "source_id": vid,
                    "path": src_entry["path"],
                    "sha256": src_entry["media_sha256"],
                    "original_url": src_entry["url"],
                    "published_at": src_entry["published_at"],
                    "source_time_offset": src_entry["source_time_offset"],
                    "transcript": {
                        "path": src_entry["transcript_path"],
                        "sha256": src_entry["transcript_sha256"],
                        "source_sha256": src_entry["media_sha256"],
                    },
                }
                segment = {
                    "id": evidence_id,
                    "source_id": vid,
                    "beat_type": "receipt",
                    "source_start": passage["start"],
                    "source_end": passage["end"],
                    "sentence_start": passage["start"],
                    "sentence_end": passage["end"],
                    "evidence_ids": [evidence_id],
                    "text": passage["text"],
                    "evidence_quote": passage["evidence_quote"],
                    "quote_verified": True,
                    "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
                    "quote_audio_verified": False,
                    "evidence_attribution": display_publisher,
                    "published": src_entry["published"],
                    "caption_anchor": [960, 960] if v2_receipts else [640, 620],
                    **({"cold_open_cues": passage["cold_open_cues"]} if passage.get("cold_open_cues") else {}),
                    **({"emphasis_quotes": passage["emphasis_quotes"]} if passage.get("emphasis_quotes") else {}),
                    **({"term_locks": passage["term_locks"]} if passage.get("term_locks") else {}),
                }
                long_y_ratio = _detect_bottom_lower_third_y_ratio(Path(src_entry["path"]))
                dodge_spans = _detect_lower_third_dodge_spans(
                    Path(src_entry["path"]), float(passage["start"]), float(passage["end"])
                )
                print(f"[cloud-long] subtitle_y_ratio={long_y_ratio:.2f} dodge_spans={len(dodge_spans)} vid={vid}", flush=True)
                font_sz_cfg = (
                    max(80, min(86, int(neural_params.get("subtitle_font_size", 66)) + 16))
                    if v3_masterclass
                    else (int(neural_params.get("subtitle_font_size", 66)) if v2_receipts else 46)
                )
                thumb_ctx_tag = ""
                if v3_masterclass and passage.get("thumbnail_badge") and passage.get("thumbnail_quote"):
                    tq_low = str(passage["thumbnail_quote"]).lower()
                    badge_toks = [t for t in re.findall(r"[a-z0-9]+", str(passage["thumbnail_badge"]).lower()) if len(t) >= 4]
                    if not any(bt in tq_low for bt in badge_toks):
                        thumb_ctx_tag = str(passage["thumbnail_badge"]).strip()[:24]
                project_cfg = {
                    "channel": "klippingsa",
                    "kind": "long",
                    "clip_headline": passage["video_title"],
                    "source_dialogue_mode": "single_source",
                    "story_spine": list(SPINE),
                    "audio_dips_enabled": True,
                    "caption_profile": {
                        "channel": "klippingsa",
                        "font_size": font_sz_cfg,
                        "high_contrast": True,
                        "long_y_ratio": long_y_ratio,
                        "lower_third_dodge_spans": dodge_spans,
                    },
                    "segments": [segment],
                    **({"thumbnail_quote": passage["thumbnail_quote"]} if passage.get("thumbnail_quote") else {}),
                    **({"thumbnail_badge": passage["thumbnail_badge"]} if passage.get("thumbnail_badge") else {}),
                    **({"thumbnail_context_tag": thumb_ctx_tag} if thumb_ctx_tag else {}),
                }
                if v3_masterclass and gem_key_boot:
                    thumb_pick = _pick_thumbnail_frames_with_vision(
                        Path(src_entry["path"]),
                        float(passage["start"]),
                        float(passage["end"]),
                        passage_words,
                        passage.get("thumbnail_quote"),
                        passage["video_title"],
                        api_key=gem_key_boot,
                    )
                    if thumb_pick.get("primary_t") is not None:
                        segment["thumbnail_frame_seconds"] = float(thumb_pick["primary_t"])
                    if thumb_pick.get("prefer_solo"):
                        project_cfg["thumbnail_disable_dual_split"] = True
                    elif thumb_pick.get("secondary_t") is not None:
                        segment["thumbnail_alt_frame_seconds"] = float(thumb_pick["secondary_t"])
                    print(
                        f"[cloud-long] thumb_vision_pick primary={thumb_pick.get('primary_t')} "
                        f"secondary={thumb_pick.get('secondary_t')} solo={thumb_pick.get('prefer_solo')} "
                        f"reason={thumb_pick.get('reason')!r}",
                        flush=True,
                    )
                manifest = {
                    "channel": "klippingsa",
                    "topic_id": topic_id,
                    "primary_source_id": vid,
                    "sources": [record],
                    "story_spine": list(SPINE),
                    "projects": [project_cfg],
                    "source_thumb_path": src_entry.get("source_thumb_path") or "",
                    "source_title": src_entry.get("public_title") or passage["video_title"],
                    "source_channel": display_publisher,
                    "neural_director_params": neural_params,
                    "neural_thumbnail_style": neural_params.get("thumbnail_style_arm"),
                    **({"thumbnail_badge": passage["thumbnail_badge"]} if passage.get("thumbnail_badge") else {}),
                    **({"body_drop_ranges": passage["body_drop_ranges"]} if passage.get("body_drop_ranges") else {}),
                }
                distinct_source_ids = [vid]
                act_urls = [str(src_entry.get("url") or f"https://www.youtube.com/watch?v={vid}")]
                act_spans = []
                if len(split_acts) == 3:
                    cum_pre = 0.0
                    for a_row in split_acts:
                        a_dur_p = float(a_row["duration"])
                        act_spans.append((cum_pre, cum_pre + a_dur_p, Path(src_entry["path"]), float(a_row["start"])))
                        cum_pre += a_dur_p
            investigative_dossier: dict[str, Any] = {}
            full_ep_transcript = str(passage.get("text") or "").strip()
            if v2_receipts:
                try:
                    import klippingsa_receipts_engine as receipts_engine

                    gem_key = gem_key_boot
                    drop_r = passage.get("body_drop_ranges") or []
                    ed_passage_words = [
                        pw for pw in passage_words
                        if not any(float(ds) <= (float(pw["start"]) - float(passage["start"])) <= float(de) for ds, de in drop_r)
                    ] or passage_words
                    ed_plan = receipts_engine.plan_long_editorial_enhancements(
                        ed_passage_words,
                        source_start=float(passage["start"]),
                        duration=float(passage["end"]) - float(passage["start"]),
                        source_meta={
                            "title": src_entry.get("public_title"),
                            "topic_anchor": passage.get("topic_anchor") or passage["video_title"],
                            "channel_title": src_entry.get("publisher"),
                            "video_id": vid,
                        },
                        api_key=gem_key,
                        v3_mode=v3_masterclass,
                        strict_mention_gate=True,
                        max_receipts_override=5 if v3_masterclass else max(2, min(3, int(neural_params.get("pip_receipt_max_count", 3) or 3))),
                        max_cutouts_override=int(neural_params.get("cutout_max_count", 3)),
                        learned_rules=learned_rules,
                    )
                    rc_dir = storage.output(f"research/v2_receipts_{vid}")
                    cutout_lib = (persist / "state/sa_figure_cutouts_v5_stickers") if v2_receipts else None
                    rc_cookie = storage.temp_dir / f"yt_rc_cookies_{os.getpid()}.txt"
                    rc_ck_txt = os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip()
                    if rc_ck_txt:
                        rc_cookie.write_text(rc_ck_txt + "\n", encoding="utf-8")
                        os.chmod(rc_cookie, 0o600)
                    try:
                        import klippingsa_web_receipts as web_receipts

                        tweet_receipt_cards: list[dict[str, Any]] = []
                        web_tweets_pool: list[dict[str, Any]] = []
                        main_vid_paths = (
                            [sp[2] for sp in act_spans if len(sp) >= 3 and sp[2]]
                            if act_spans
                            else [Path(src_entry["path"])]
                        )
                        req_list = [
                            {**r, "show_context": r.get("show_context") or display_publisher}
                            for r in (ed_plan.get("receipt_requests") or [])
                            if isinstance(r, dict)
                        ]
                        verified_receipts = receipts_engine.discover_and_verify_video_receipts(
                            req_list,
                            work_dir=rc_dir,
                            source_video_id=vid,
                            excluded_source_ids=distinct_source_ids,
                            main_video_paths=main_vid_paths,
                            api_key=gem_key,
                            max_verified=4 if v3_masterclass else 3,
                            min_confidence=0.88 if v3_masterclass else 0.85,
                            cookies_file=str(rc_cookie) if rc_ck_txt else None,
                            enable_web_bridge=v3_masterclass,
                            social_cards_out=tweet_receipt_cards,
                            collected_tweets_out=web_tweets_pool,
                            investigative_dossier_out=investigative_dossier,
                            investigative_angles=ed_plan.get("investigative_angles"),
                        )
                        def _resolve_act_probe(timeline_t: float) -> tuple[Path, float]:
                            if act_spans:
                                for cs_a, ce_a, mp4_a, src_sa in act_spans:
                                    if cs_a <= timeline_t <= ce_a:
                                        return mp4_a, src_sa + max(0.0, min(ce_a - cs_a - 0.5, timeline_t - cs_a))
                                cs_a, ce_a, mp4_a, src_sa = act_spans[-1]
                                return mp4_a, src_sa + max(0.0, ce_a - cs_a - 1.0)
                            return Path(src_entry["path"]), max(0.0, float(passage["start"]) + timeline_t)

                        for vr in verified_receipts:
                            if not isinstance(vr, dict):
                                continue
                            r_trig = float(vr.get("trigger_time_s", vr.get("start", 0.0)) or 0.0)
                            r_dur = max(1.0, float(vr.get("duration_s", 4.5) or 4.5))
                            slot_mp4, slot_t = _resolve_act_probe(r_trig)
                            if act_spans and cand_story_mode == "single_clip":
                                vr["source_trigger_s"] = round(slot_t, 3)
                            slot = web_receipts.pick_face_safe_card_slot(
                                slot_mp4,
                                slot_t,
                                r_dur,
                                720,
                                440,
                                canvas_w=1920,
                                canvas_h=1080,
                                allow_center=True,
                                prefer_order=("left", "center"),
                                fallback_min_overlap=True,
                            )
                            vr["side"] = slot["side"] if (slot and slot.get("side") in ("left", "right", "center")) else "center"
                            print(
                                f"[receipt_slot] label={vr.get('display_label')!r} side={vr['side']} "
                                f"overlap={slot.get('overlap_px') if slot else 'none'}",
                                flush=True,
                            )
                        if v3_masterclass and verified_receipts and not project_cfg.get("thumbnail_verified_subjects"):
                            try:
                                from PIL import Image as _PILImg
                                from klippingsa_thumbnail import _detect_all as _th_detect_all
                                from klippingsa_story_paths import DATA_ROOT as _TH_DATA_ROOT

                                _NON_PERSON_TH_RE = re.compile(
                                    r"\b(?:gta|grand\s+theft|playstation|ps5|xbox|netflix|trailer|gameplay|video\s+game|logo|artwork|box\s+art|cartoon|anime|naruto|nsfas|apple|spotify)\b",
                                    re.I,
                                )
                                _title_badge_blob = f"{passage.get('video_title', '')} {passage.get('thumbnail_badge', '')}".casefold()
                                sorted_split_cands = sorted(
                                    verified_receipts,
                                    key=lambda rc: (
                                        0 if str(rc.get("display_label") or "").strip().casefold() in _title_badge_blob else 1
                                    ),
                                )
                                for vr_cand in sorted_split_cands:
                                    raw_ph = str(vr_cand.get("raw_photo_path") or "").strip()
                                    src_u = str(vr_cand.get("source_url") or "").strip()
                                    vr_lbl = str(vr_cand.get("display_label") or "").strip()
                                    if not raw_ph or not src_u.startswith("https://") or not vr_lbl:
                                        continue
                                    vr_lbl_low = vr_lbl.casefold()
                                    pass_low_all = str(passage.get("text") or "").casefold()
                                    lbl_match_title = vr_lbl_low in _title_badge_blob or any(
                                        re.search(rf"\b{re.escape(tok)}\b", _title_badge_blob)
                                        for tok in re.findall(r"[a-z0-9]+", vr_lbl_low)
                                        if len(tok) >= 4
                                    )
                                    lbl_mentions_clip = sum(
                                        len(re.findall(rf"\b{re.escape(tok)}\b", pass_low_all))
                                        for tok in re.findall(r"[a-z0-9]+", vr_lbl_low)
                                        if len(tok) >= 4
                                    )
                                    if not lbl_match_title or lbl_mentions_clip < 2:
                                        continue
                                    if vr_cand.get("is_person") is False:
                                        continue
                                    meta_blob = f"{vr_lbl} {vr_cand.get('reason', '')} {vr_cand.get('source_title', '')}"
                                    if _NON_PERSON_TH_RE.search(meta_blob):
                                        continue
                                    rp = Path(raw_ph)
                                    if not rp.is_file():
                                        continue
                                    with _PILImg.open(rp) as pim:
                                        det_faces = _th_detect_all(pim.convert("RGB"), (0.0, 0.0, 1.0, 1.0)) or []
                                    if len(det_faces) > 2:
                                        continue
                                    good_faces = [
                                        (fb, sc) for fb, sc in det_faces
                                        if float(fb[3]) >= 0.14
                                        and 0.0 <= float(fb[0]) < float(fb[0]) + float(fb[2]) <= 1.0
                                        and 0.0 <= float(fb[1]) < float(fb[1]) + float(fb[3]) <= 1.0
                                    ]
                                    if not good_faces:
                                        continue
                                    best_fb, _ = max(good_faces, key=lambda item: float(item[1]))
                                    dest_sub = (rc_dir / "thumb_verified_subject.jpg").resolve()
                                    dest_sub.parent.mkdir(parents=True, exist_ok=True)
                                    with _PILImg.open(rp) as pim_save:
                                        pim_save.convert("RGB").save(dest_sub, "JPEG", quality=93)
                                    if dest_sub.is_relative_to(_TH_DATA_ROOT.resolve()) and dest_sub.is_file():
                                        segment["thumbnail_subject"] = display_publisher
                                        project_cfg["thumbnail_target"] = vr_lbl
                                        project_cfg["thumbnail_verified_subjects"] = [{
                                            "subject": vr_lbl,
                                            "identity_verified": True,
                                            "source_url": src_u,
                                            "path": str(dest_sub),
                                            "sha256": base._file_sha(dest_sub),
                                            "face_box": [round(float(v), 4) for v in best_fb],
                                            "safe_crop": [0.0, 0.0, 1.0, 1.0],
                                        }]
                                        print(
                                            f"[cloud-long] thumb_celeb_split subject={vr_lbl!r} face_box={[round(float(v), 3) for v in best_fb]}",
                                            flush=True,
                                        )
                                        break
                            except Exception as th_sp_exc:
                                print(f"[cloud-long] thumb_celeb_split_warn err={type(th_sp_exc).__name__}", flush=True)
                        person_reqs = [
                            {**pr, "show_context": pr.get("show_context") or display_publisher}
                            for pr in (ed_plan.get("person_requests") or [])
                            if isinstance(pr, dict)
                        ]
                        verified_cutouts = receipts_engine.build_verified_person_cutouts(
                            person_reqs,
                            work_dir=rc_dir,
                            source_video_id=vid,
                            api_key=gem_key,
                            max_cutouts=int(neural_params.get("cutout_max_count", 4)) if v3_masterclass else 3,
                            min_confidence=0.85,
                            strict_identity=True,
                            cookies_file=str(rc_cookie) if rc_ck_txt else None,
                            library_dir=cutout_lib,
                            tilt_degrees=0.0,
                            v3_card=True,
                            fallback_photo_receipts=verified_receipts,
                        )
                        social_cards: list[dict[str, Any]] = list(tweet_receipt_cards)
                        if v3_masterclass:
                            yt_comments = web_receipts.fetch_youtube_top_comments(yt, vid, max_results=40)
                            all_comments = yt_comments + web_tweets_pool
                            fan_cards = web_receipts.plan_and_verify_fan_contradictions(
                                passage_words,
                                source_start=float(passage["start"]),
                                duration=float(passage["end"]) - float(passage["start"]),
                                comments=all_comments,
                                work_dir=rc_dir,
                                source_meta={
                                    "title": src_entry.get("public_title"),
                                    "channel_title": src_entry.get("publisher"),
                                    "video_id": vid,
                                },
                                api_key=gem_key,
                                min_strength=min(0.82, float(neural_params.get("fan_card_min_strength", 0.84))),
                                card_scale=float(neural_params.get("fan_card_scale", 1.06)),
                            )
                            social_cards.extend(fan_cards)
                            for c_idx, cc in enumerate((passage.get("context_cards") or [])[:(3 if body_dur_est >= 180.0 else 2)]):
                                cc_png = rc_dir / f"context_cards/callout_{c_idx}.png"
                                web_receipts.render_context_callout_card_png(cc, out_path=cc_png, scale_factor=1.0)
                                if cc_png.is_file():
                                    social_cards.append({
                                        "card_kind": "context_callout",
                                        "badge_tag": cc.get("badge_tag") or "SLANG GUIDE",
                                        "author": cc.get("headline") or "CONTEXT",
                                        "text": cc.get("body") or "",
                                        "trigger_time_s": float(cc.get("trigger_time_s", 18.0)),
                                        "duration_s": 5.4,
                                        "card_path": str(cc_png),
                                        "sha256": web_receipts._sha256_file(cc_png),
                                    })
                            if not v3_masterclass:
                                ed_callouts = list(ed_plan.get("editorial_callouts") or [])
                                for e_idx, ec in enumerate(ed_callouts[:4]):
                                    ec_png = rc_dir / f"editorial_cards/ed_callout_{e_idx}.png"
                                    web_receipts.render_context_callout_card_png(ec, out_path=ec_png, scale_factor=1.0)
                                    if ec_png.is_file():
                                        social_cards.append({
                                            "card_kind": "editorial_callout",
                                            "badge_tag": ec.get("badge_tag") or "STORY THESIS",
                                            "author": ec.get("headline") or "ANALYSIS",
                                            "text": ec.get("body") or "",
                                            "trigger_time_s": float(ec.get("trigger_time_s", 16.0)),
                                            "duration_s": float(ec.get("duration_s", 5.2) or 5.2),
                                            "card_path": str(ec_png),
                                            "sha256": web_receipts._sha256_file(ec_png),
                                        })
                            verified_receipts, social_cards, verified_cutouts = receipts_engine.resolve_overlay_collisions(
                                verified_receipts,
                                social_cards,
                                verified_cutouts,
                                duration=body_dur_est,
                            )
                    finally:
                        rc_cookie.unlink(missing_ok=True)
                    shocks = ed_plan.get("shock_moments") or []
                    zoom_cadence = float(neural_params.get("zoom_cadence_per_min", 1.6) or 1.6)
                    if v3_masterclass:
                        raw_zoom_windows = receipts_engine.plan_emphasis_zoom_windows(
                            passage_words,
                            source_start=float(passage["start"]),
                            duration=body_dur_est,
                            min_gap_s=4.5,
                            max_windows=36,
                            window_dur_s=3.8,
                            backfill_gap_s=5.5,
                        )
                        if act_spans:
                            zoom_windows = []
                            for zw in raw_zoom_windows:
                                z0 = float(zw.get("start", 0.0))
                                z1 = float(zw.get("end", 0.0))
                                hit = next((sp for sp in act_spans if sp[0] <= z0 < sp[1]), None)
                                if not hit:
                                    continue
                                cs_a, _ce_a, mp4_a, src_sa = hit
                                rel_zw = {**zw, "start": round(z0 - cs_a, 3), "end": round(z1 - cs_a, 3)}
                                ann = receipts_engine.annotate_face_aware_zoom_windows(
                                    mp4_a,
                                    src_sa,
                                    [rel_zw],
                                    allow_wide_pulse=True,
                                )
                                for az in ann:
                                    zoom_windows.append({
                                        **az,
                                        "start": round(float(az["start"]) + cs_a, 3),
                                        "end": round(float(az["end"]) + cs_a, 3),
                                    })
                        else:
                            zoom_windows = receipts_engine.annotate_face_aware_zoom_windows(
                                Path(src_entry["path"]),
                                float(passage["start"]),
                                raw_zoom_windows,
                                allow_wide_pulse=True,
                            )
                    else:
                        zoom_windows = []
                    import inspect as _pacing_inspect

                    ep_topic_anchor = str(passage.get("topic_anchor") or passage.get("video_title") or "").strip()
                    full_ep_transcript, act_summaries = _build_full_ep_transcript_and_act_summaries(
                        cand_story_mode=cand_story_mode,
                        project_cfg=project_cfg,
                        split_acts=split_acts if cand_story_mode == "single_clip" else [],
                        passage=passage,
                        src_entry=src_entry,
                        display_publisher=display_publisher,
                        vid=vid,
                        receipts_engine=receipts_engine,
                    )
                    pacing_kw: dict[str, Any] = {
                        "duration": body_dur_est,
                        "video_receipts": verified_receipts,
                        "social_cards": social_cards,
                        "person_cutouts": verified_cutouts,
                        "zoom_windows": zoom_windows,
                        "topic_anchor": ep_topic_anchor,
                        "publishers": list(dict.fromkeys([display_publisher, *(a["publisher"] for a in act_summaries if a.get("publisher"))])),
                        "work_dir": rc_dir,
                        "max_gap_s": 26.0,
                        "investigative_dossier": investigative_dossier,
                        "allow_generic_callouts": not v3_masterclass,
                    }
                    pacing_sig = _pacing_inspect.signature(receipts_engine.ensure_transformative_pacing_coverage).parameters
                    if "act_summaries" in pacing_sig and act_summaries:
                        pacing_kw["act_summaries"] = act_summaries
                    if "transcript_text" in pacing_sig and full_ep_transcript:
                        pacing_kw["transcript_text"] = full_ep_transcript
                    social_cards, zoom_windows = receipts_engine.ensure_transformative_pacing_coverage(**pacing_kw)
                    if v3_masterclass:
                        social_cards = [
                            sc for sc in social_cards
                            if isinstance(sc, dict)
                            and (sc.get("card_kind") != "editorial_callout" or sc.get("is_investigative") is True)
                        ]
                    social_cards = _deduplicate_social_cards(social_cards)
                    social_cards = _filter_offtopic_social_cards(
                        social_cards,
                        topic_anchor=ep_topic_anchor,
                        transcript_text=full_ep_transcript,
                        receipts_engine=receipts_engine,
                    )
                    if act_spans and cand_story_mode == "single_clip":
                        for sc_row in social_cards:
                            if isinstance(sc_row, dict) and sc_row.get("source_trigger_s") is None:
                                _mp, _st = _resolve_act_probe(float(sc_row.get("trigger_time_s", 0.0) or 0.0))
                                sc_row["source_trigger_s"] = round(_st, 3)
                    from collections import Counter as _Counter
                    photo_cnt = sum(1 for r in verified_receipts if r.get("media_type") == "photo_ken_burns")
                    ext_vid_cnt = sum(1 for r in verified_receipts if r.get("media_type") in ("web_video", "youtube_video"))
                    plat_counts = dict(_Counter(str(r.get("platform") or r.get("media_type") or "unknown") for r in verified_receipts))
                    tweet_cnt = sum(1 for s in social_cards if s.get("card_kind") == "tweet_receipt")
                    fan_cnt = sum(1 for s in social_cards if s.get("card_kind") == "fan_comment")
                    v3_feat_dict = (
                        {
                            "native_fps_sync": True,
                            "emphasis_zoom_windows": len(zoom_windows),
                            "ambient_tension_bed": True,
                            "bass_drop_micro_shake": True,
                            "face_pop_thumbnail": True,
                            "cutout_library_persistent": True,
                            "web_receipt_bridge": True,
                            "external_video_receipts": ext_vid_cnt,
                            "receipt_platforms": plat_counts,
                            "photo_ken_burns_receipts": photo_cnt,
                            "tweet_receipt_cards": tweet_cnt,
                            "fan_contradiction_cards": fan_cnt,
                        }
                        if v3_masterclass
                        else None
                    )
                    editorial_brief = receipts_engine.build_editorial_brief(
                        receipts=verified_receipts,
                        cutouts=verified_cutouts,
                        shock_moments=shocks,
                        social_cards=social_cards,
                        source_title=src_entry.get("public_title") or passage["video_title"],
                        source_channel=src_entry.get("publisher") or "",
                        v3_features=v3_feat_dict,
                    )
                    manifest["video_receipts"] = verified_receipts
                    manifest["verified_person_cutouts"] = verified_cutouts
                    manifest["verified_social_cards"] = social_cards
                    manifest["shock_moments"] = shocks
                    if v3_masterclass or zoom_windows:
                        manifest["emphasis_zoom_windows"] = zoom_windows
                    manifest["editorial_brief"] = editorial_brief
                    tag_log = "[v3_masterclass]" if v3_masterclass else "[v2_receipts]"
                    print(
                        f"{tag_log} vid={vid} receipts={len(verified_receipts)}/{len(ed_plan.get('receipt_requests') or [])} "
                        f"ext_videos={ext_vid_cnt} platforms={plat_counts} photos={photo_cnt} tweets={tweet_cnt} fan_checks={fan_cnt} "
                        f"cutouts={len(verified_cutouts)}/{len(ed_plan.get('person_requests') or [])} "
                        f"bass_drops={len(shocks)} zooms={len(zoom_windows)}",
                        flush=True,
                    )
                except Exception as v2_exc:
                    print(f"[v2_receipts] warn vid={vid} err={type(v2_exc).__name__}: {str(v2_exc)[:180]}", flush=True)
            tone_pkg: dict[str, Any] = {}
            if cand_story_mode == "single_clip":
                tone_pkg = _generate_four_bridge_scripts_and_tone(
                    split_acts if split_acts else [{"act_idx": 1, "start": passage["start"], "end": passage["end"], "duration": float(passage["end"]) - float(passage["start"]), "text": passage["text"]}],
                    publisher=display_publisher,
                    source_title=str(src_entry.get("public_title") or ""),
                    topic_anchor=str(passage.get("topic_anchor") or passage["video_title"]),
                    video_title=passage["video_title"],
                    api_key=gem_key_boot,
                    investigative_dossier=investigative_dossier or None,
                    learned_rules=learned_rules,
                )
                if tone_pkg.get("tone_accurate_title"):
                    passage["video_title"] = tone_pkg["tone_accurate_title"]
                    project_cfg["clip_headline"] = tone_pkg["tone_accurate_title"]
                tone_profile_val = str(tone_pkg.get("tone_profile") or "inside_story")
                if len(split_acts) == 3 and len(tone_pkg.get("bridges") or []) == 4:
                    four_bridges = _synthesize_four_bridge_segments(
                        vid=vid,
                        publisher=display_publisher,
                        topic_anchor=passage.get("topic_anchor") or passage["video_title"],
                        source_sha256=src_entry["media_sha256"],
                        acts=split_acts,
                        bridges_spec=tone_pkg["bridges"],
                        raw_words_all=raw_words_all,
                        storage=storage,
                        api_key=gem_key_boot,
                        extra_pronunciations=(sl_mem.get("tts_pronunciations") if isinstance(sl_mem, dict) else None),
                    )
                    if len(four_bridges) == 4:
                        for br in four_bridges:
                            br["published"] = src_entry["published"]
                        ch_titles = tone_pkg.get("chapter_titles") or []
                        co_list = passage.get("cold_open_cues") or []
                        co_cue0 = co_list[0] if (co_list and isinstance(co_list[0], dict)) else None
                        act_seg_rows: list[dict[str, Any]] = []
                        cum_cursor = 0.0
                        for a_idx, a_row in enumerate(split_acts):
                            a_id = f"{vid}-act-{a_row['act_idx']}"
                            a_co = (
                                [co_cue0]
                                if (co_cue0 and float(a_row["start"]) <= float(co_cue0.get("start", -1.0)) and float(co_cue0.get("end", 999999.0)) <= float(a_row["end"]))
                                else []
                            )
                            act_seg_rows.append({
                                "id": a_id,
                                "source_id": vid,
                                "beat_type": "receipt" if a_idx == 0 else "hook",
                                "act_label": (ch_titles[a_idx] if a_idx < len(ch_titles) else f"Act {a_row['act_idx']}"),
                                "source_start": a_row["start"],
                                "source_end": a_row["end"],
                                "sentence_start": a_row["start"],
                                "sentence_end": a_row["end"],
                                "evidence_ids": [a_id],
                                "text": a_row["text"],
                                "evidence_quote": a_row["evidence_quote"],
                                "quote_verified": True,
                                "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
                                "quote_audio_verified": False,
                                "evidence_attribution": display_publisher,
                                "published": src_entry["published"],
                                "caption_anchor": [960, 960] if v2_receipts else [640, 620],
                                **({"cold_open_cues": a_co} if a_co else {}),
                                **({"term_locks": passage["term_locks"]} if passage.get("term_locks") else {}),
                                **({"thumbnail_subject": segment["thumbnail_subject"]} if segment.get("thumbnail_subject") else {}),
                            })
                            cum_cursor += float(a_row["duration"])
                        _assign_split_act_thumbnail_frames(
                            act_seg_rows,
                            primary_t=segment.get("thumbnail_frame_seconds"),
                            alt_t=segment.get("thumbnail_alt_frame_seconds"),
                        )
                        project_cfg["allow_hybrid_commentary"] = True
                        project_cfg["segments"] = [
                            four_bridges[0],
                            act_seg_rows[0],
                            four_bridges[1],
                            act_seg_rows[1],
                            four_bridges[2],
                            act_seg_rows[2],
                            four_bridges[3],
                        ]
                        manifest["tone_profile"] = tone_profile_val
                        print(
                            f"[cloud-long] single_clip_3act_4bridge vid={vid} tone={tone_profile_val} "
                            f"acts_dur={cum_cursor:.1f}s bridges=4 dossier_angles={len(investigative_dossier.get('angles') or [])}",
                            flush=True,
                        )
                if len(project_cfg["segments"]) == 1:
                    bridge_segs = _synthesize_edge_commentary_bridge_pair(
                        vid=vid,
                        publisher=display_publisher,
                        topic_anchor=passage.get("topic_anchor") or passage["video_title"],
                        passage_start=float(passage["start"]),
                        passage_end=float(passage["end"]),
                        raw_words_all=raw_words_all,
                        storage=storage,
                    )
                    if len(bridge_segs) == 2:
                        bridge_segs[0]["published"] = src_entry["published"]
                        bridge_segs[1]["published"] = src_entry["published"]
                        project_cfg["allow_hybrid_commentary"] = True
                        project_cfg["segments"] = [bridge_segs[0], segment, bridge_segs[1]]
                        print(
                            f"[cloud-long] single_clip_edge_bridge vid={vid} intro={bridge_segs[0]['narration_path']} verdict={bridge_segs[1]['narration_path']}",
                            flush=True,
                        )
            elif cand_story_mode == "trending_story":
                tone_pkg, _multi_br_n = _attach_multi_clip_lwazi_bridges(
                    project_cfg=project_cfg,
                    manifest=manifest,
                    passage=passage,
                    vid=vid,
                    display_publisher=display_publisher,
                    src_entry=src_entry,
                    source_meta_by_id=source_meta_by_id,
                    storage=storage,
                    api_key=gem_key_boot,
                    investigative_dossier=investigative_dossier or None,
                    learned_rules=learned_rules,
                    sl_mem=sl_mem if isinstance(sl_mem, dict) else None,
                )
            if isinstance(manifest.get("editorial_brief"), dict):
                card_spans: list[dict[str, Any]] = []
                cur_out_t = 0.0
                for seg_item in project_cfg.get("segments") or []:
                    if not isinstance(seg_item, dict):
                        continue
                    try:
                        seg_d = (
                            float(seg_item.get("audio_duration_seconds"))
                            if seg_item.get("audio_duration_seconds") is not None
                            else max(0.0, float(seg_item.get("source_end", 0.0)) - float(seg_item.get("source_start", 0.0)))
                        )
                    except (TypeError, ValueError):
                        seg_d = 0.0
                    vis_m = ((seg_item.get("visual_layout") or {}).get("mode") if isinstance(seg_item.get("visual_layout"), dict) else None)
                    if vis_m == "commentary_card" or seg_item.get("narration_path"):
                        card_spans.append({
                            "id": seg_item.get("id"),
                            "start": round(cur_out_t, 2),
                            "end": round(cur_out_t + seg_d, 2),
                        })
                    cur_out_t += seg_d
                if card_spans:
                    manifest["editorial_brief"]["commentary_card_spans"] = card_spans
            has_spoken_commentary = any(
                isinstance(s, dict) and bool(s.get("narration_path") or s.get("narration_text"))
                for s in (project_cfg.get("segments") or [])
            )
            if os.environ.get("KLIPPINGSA_ALLOW_SINGLE_CLIP_RAW") != "1":
                ypp_check = klippingsa_external_watchdog.evaluate_ypp_structural_compliance(
                    total_duration_s=body_dur_est,
                    distinct_source_ids=distinct_source_ids or [vid],
                    video_receipts=manifest.get("video_receipts") or [],
                    social_cards=manifest.get("verified_social_cards") or [],
                    person_cutouts=manifest.get("verified_person_cutouts") or [],
                    emphasis_zoom_windows=manifest.get("emphasis_zoom_windows") or [],
                    segments=project_cfg.get("segments") or [],
                    has_spoken_commentary=has_spoken_commentary,
                    max_uninterrupted_s=30.0 if v3_masterclass else 38.0,
                    min_transformative_overlays=2,
                )
                print(
                    f"[ypp-gate] vid={vid} mode={cand_story_mode} passed={ypp_check['passed']} "
                    f"primary={ypp_check['distinct_primary_sources']} ext={ypp_check['distinct_external_sources']} "
                    f"spoken={ypp_check['has_spoken_commentary']} ops={ypp_check['transformative_ops']} "
                    f"max_gap={ypp_check['max_uninterrupted_gap_s']}s reasons={ypp_check['reasons']}",
                    flush=True,
                )
                if not ypp_check["passed"]:
                    ypp_reason = "YPP_TRANSFORMATIVE_GATE_FAILED:" + ",".join(ypp_check["reasons"])
                    attempts.append({"vid": vid, "title": passage["video_title"], "stage": "ypp_transformative_gate", "status": "HOLD", "reason": ypp_reason})
                    _record_recent_long_hold(persist, recent_holds, vid=vid, reason=ypp_reason)
                    _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                    continue

            clean_title, grounded_subs = _enforce_title_and_thumbnail_grounding(
                passage["video_title"],
                passage_text=passage.get("text") or "",
                publisher=display_publisher,
                verified_subjects=project_cfg.get("thumbnail_verified_subjects"),
            )
            passage["video_title"] = clean_title
            project_cfg["clip_headline"] = clean_title
            if project_cfg.get("thumbnail_verified_subjects") is not None:
                if grounded_subs:
                    project_cfg["thumbnail_verified_subjects"] = grounded_subs
                else:
                    project_cfg.pop("thumbnail_verified_subjects", None)
                    project_cfg.pop("thumbnail_target", None)
            if manifest.get("source_thumb_path") and not project_cfg.get("thumbnail_verified_subjects"):
                src_ttl_l = str(src_entry.get("public_title") or "").casefold()
                pass_txt_l = str(passage.get("text") or "").casefold()
                if any(celeb in src_ttl_l and celeb not in pass_txt_l for celeb in ("somizi", "bonang", "black coffee", "cassper", "aka", "macg")):
                    manifest["source_thumb_path"] = ""
            project_cfg["audio_dips_enabled"] = True

            run_cfg = {
                **base_cfg,
                "enabled": True,
                "independent_short": False,
                "shorts_per_topic": 0,
                "minimum_long_seconds": None,
                "source_dialogue_profile": True,
                "allow_hybrid_commentary": has_spoken_commentary,
                **({"voice": {**(base_cfg.get("voice") or {}), "long_fallbacks": ["edge"]}} if has_spoken_commentary else {}),
                "source_dialogue_cold_open": True,
                "source_dialogue_audio_dips": True,
                "upload_enabled": False,
                "publish_enabled": False,
                "output_root": "renders",
                "quality_review": {"allow_free_multimodal": True},
                "render": {
                    **(base_cfg.get("render") or {}),
                    "long_width": 1920 if v2_receipts else 1280,
                    "long_height": 1080 if v2_receipts else 720,
                    "encoder_threads": 4,
                    "preset": "superfast",
                },
            }

            print(
                f"[cloud-long] render_start vid={vid} span={passage['start']:.1f}-{passage['end']:.1f}s "
                f"title={passage['video_title']!r}",
                flush=True,
            )
            res = story_first.run(APP_ROOT, manifest=manifest, config=run_cfg)
            rendered = res.get("rendered") or []
            if rendered:
                render_attempts += 1
            qr = res.get("quality_review") or {}
            qr_media0 = (qr.get("media") or [{}])[0] if isinstance(qr.get("media"), list) and qr.get("media") else {}
            mm = qr_media0.get("multimodal_review") or {}
            av_score = mm.get("total")
            thumb_info = res.get("thumbnail") or {}
            flow_info = res.get("flow") or {}
            post_checks = res.get("post_render_flow_and_style") or []
            rendered0_audio = (rendered[0].get("audio_master") or {}) if rendered and isinstance(rendered[0], dict) else {}
            qr_findings = qr.get("findings") or []
            qr_finding_str = ", ".join(
                str(f.get("code") or f.get("message") or "")
                for f in qr_findings
                if isinstance(f, dict)
            ) or None
            mm_reason = mm.get("reason")
            if mm_reason == "DETERMINISTIC_MEDIA_GATE_FAILED" and qr_finding_str:
                mm_reason = f"DETERMINISTIC_MEDIA_GATE_FAILED:{qr_finding_str}"
            hold_reason = (
                res.get("reason")
                or res.get("issues")
                or mm_reason
                or (thumb_info.get("reason") if thumb_info.get("status") == "HOLD" else None)
                or qr_finding_str
                or (rendered0_audio.get("reason") if rendered0_audio.get("status") in {"hold", "HOLD"} else None)
                or (flow_info.get("reason") or flow_info.get("issues") if flow_info.get("status") not in {None, "PASS"} else None)
                or ([c.get("issues") or c.get("reason") for c in post_checks if isinstance(c, dict) and c.get("status") != "PASS"] or None)
            )

            mm_resp = mm.get("response") or {}
            bench_used = bool(mm_resp.get("benchmark_used") or mm.get("benchmark_used"))
            av_model_used = mm_resp.get("model_used") or mm_resp.get("model") or mm.get("model_used") or mm.get("model")
            av_failures = list(mm_resp.get("hard_gate_failures") or mm.get("hard_gate_failures") or [])
            mm_summary = str(mm_resp.get("video_summary") or "")[:160]
            rubric_scores = {k: (v or {}).get("score") for k, v in (mm.get("rubric") or {}).items()}
            top_obs = [
                (o.get("severity"), o.get("start"), str(o.get("text") or "")[:95])
                for o in (mm.get("observations") or [])[:3]
                if isinstance(o, dict)
            ]
            print(
                f"[cloud-long] render_done vid={vid} status={res.get('status')} ready={res.get('production_ready')} "
                f"av_score={av_score} av_model={av_model_used} bench={bench_used} thumb={thumb_info.get('status') or bool(thumb_info.get('path'))} "
                f"findings={qr_finding_str} rubric={rubric_scores} obs={top_obs} "
                f"summary={mm_summary!r} reason={hold_reason} elapsed={time.monotonic()-c_t0:.1f}s",
                flush=True,
            )
            learned_lessons = nd.record_critique_lessons(
                state_dir,
                observations=mm.get("observations") or [],
                hard_gate_failures=av_failures,
            )
            if not rendered or res.get("production_ready") is not True or thumb_info.get("status") == "HOLD" or not thumb_info.get("path"):
                fb_hold = director.record_render_feedback(
                    source_vid=vid,
                    source_features=src_eval["features"] if av_score is not None else None,
                    episode_state=ep_state,
                    unit_activations=neural_u,
                    av_score=av_score,
                    production_ready=False,
                    hard_gate_failures=av_failures or ([str(hold_reason)] if hold_reason else []),
                )
                neural_summary["last_episode"] = {**fb_hold, "av_model": av_model_used, "benchmark_used": bench_used, "learned_rules_count": len(learned_lessons)}
                attempts.append({
                    "vid": vid,
                    "title": passage["video_title"],
                    "stage": "render_or_av",
                    "status": res.get("status"),
                    "reason": hold_reason,
                    "av_score": av_score,
                    "av_model": av_model_used,
                    "benchmark_used": bench_used,
                    "thumbnail": thumb_info,
                })
                if not (av_score is None and isinstance(hold_reason, str) and hold_reason in {"INVALID_OBSERVATION_TIMESTAMP", "MULTIMODAL_RUBRIC_NOT_PASS", "TIMESTAMPED_OBSERVATIONS_REQUIRED"}):
                    _record_recent_long_hold(persist, recent_holds, vid=vid, reason=hold_reason, av_score=av_score)
                if dry_run:
                    try:
                        hold_thumb = Path(thumb_info["path"]) if isinstance(thumb_info.get("path"), str) else None
                        if hold_thumb and hold_thumb.is_file():
                            t_out = persist / "state/latest_long_thumbnail.jpg"
                            t_out.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(hold_thumb, t_out)
                        hold_media = Path(rendered[0]["path"]) if rendered and isinstance(rendered[0].get("path"), str) else None
                        if hold_media and hold_media.is_file():
                            rev_out = persist / "preview/latest_long_review_720p.mp4"
                            rev_out.parent.mkdir(parents=True, exist_ok=True)
                            subprocess.run(
                                [
                                    "ffmpeg", "-nostdin", "-y", "-v", "error",
                                    "-i", str(hold_media),
                                    "-vf", "scale=1280:720",
                                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                                    "-maxrate", "1600k", "-bufsize", "3200k",
                                    "-c:a", "aac", "-b:a", "128k",
                                    "-movflags", "+faststart",
                                    str(rev_out),
                                ],
                                capture_output=True,
                                timeout=180,
                            )
                    except Exception:
                        pass
                _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                continue

            media_path = Path(rendered[0]["path"])
            media_sha = str(rendered[0]["sha256"])
            thumb_path = Path(thumb_info["path"]) if isinstance(thumb_info.get("path"), str) else None
            try:
                if thumb_path and thumb_path.is_file():
                    thumb_out = persist / "state/latest_long_thumbnail.jpg"
                    thumb_out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(thumb_path, thumb_out)
                if dry_run and media_path.is_file():
                    review_out = persist / "preview/latest_long_review_720p.mp4"
                    review_out.parent.mkdir(parents=True, exist_ok=True)
                    subprocess.run(
                        [
                            "ffmpeg", "-nostdin", "-y", "-v", "error",
                            "-i", str(media_path),
                            "-vf", "scale=1280:720",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                            "-maxrate", "1600k", "-bufsize", "3200k",
                            "-c:a", "aac", "-b:a", "128k",
                            "-movflags", "+faststart",
                            str(review_out),
                        ],
                        capture_output=True,
                        timeout=180,
                    )
                preview_out = persist / "state/latest_long_preview.jpg"
                preview_out.parent.mkdir(parents=True, exist_ok=True)
                run_dir = Path(res["run_dir"])
                edl_data = json.loads((run_dir / "edl.json").read_text("utf-8"))
                edl_proj = (edl_data.get("projects") or [{}])[0]
                edl_segs = edl_proj.get("segments") or []
                body_seg = max(
                    edl_segs,
                    key=lambda s: float(s.get("source_end", 0)) - float(s.get("source_start", 0)),
                    default={},
                )
                body_offset = float(body_seg.get("output_start", 16.0))
                dur_s = max(30.0, float(rendered[0].get("duration_seconds") or (body_offset + float(passage.get("duration") or 180.0))))
                bumper_t = max(2.5, body_offset - 1.1)
                ins_list = [ins for ins in (edl_proj.get("viral_inserts") or []) if isinstance(ins, dict) and ins.get("card_kind") != "context_banner"]
                ins_t = (float(ins_list[0].get("start", 0.0)) + 1.0) if ins_list and ins_list[0].get("start") is not None else min(dur_s - 5.0, dur_s * 0.45)
                vr_list = [vr for vr in (edl_proj.get("video_receipts") or []) if isinstance(vr, dict) and vr.get("start") is not None]
                vr_t = min(dur_s - 2.0, float(vr_list[0]["start"]) + 1.2) if vr_list else min(dur_s - 3.0, body_offset + 22.0)
                if v2_receipts:
                    times = (
                        min(2.0, max(0.5, bumper_t - 0.5)),
                        bumper_t,
                        min(dur_s - 2.0, body_offset + 2.5),
                        vr_t,
                        min(dur_s - 2.0, max(body_offset + 8.0, ins_t)),
                        min(dur_s - 3.0, dur_s * 0.82),
                    )
                else:
                    times = (
                        min(2.0, max(0.5, bumper_t - 0.5)),
                        bumper_t,
                        min(dur_s - 2.0, body_offset + 2.0),
                        min(dur_s - 1.5, max(body_offset + 6.0, ins_t)),
                    )
                tile_tmp = storage.temp_dir / f"long_preview_{vid}_{stamp}"
                tile_tmp.mkdir(parents=True, exist_ok=True)
                panels: list[Path] = []
                for p_idx, ts_val in enumerate(times):
                    panel = tile_tmp / f"p{p_idx}.png"
                    p_proc = subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-ss", f"{ts_val:.2f}", "-i", str(media_path), "-frames:v", "1", "-vf", "scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2:black", str(panel)],
                        capture_output=True,
                        timeout=30,
                    )
                    if p_proc.returncode == 0 and panel.is_file():
                        panels.append(panel)
                if len(panels) >= 6:
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-v", "error",
                            "-i", str(panels[0]), "-i", str(panels[1]), "-i", str(panels[2]),
                            "-i", str(panels[3]), "-i", str(panels[4]), "-i", str(panels[5]),
                            "-filter_complex", "[0:v][1:v][2:v]hstack=inputs=3[top];[3:v][4:v][5:v]hstack=inputs=3[bot];[top][bot]vstack=inputs=2[out]",
                            "-map", "[out]", "-q:v", "3", str(preview_out),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
                elif len(panels) >= 4:
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-v", "error",
                            "-i", str(panels[0]), "-i", str(panels[1]), "-i", str(panels[2]), "-i", str(panels[3]),
                            "-filter_complex", "[0:v][1:v]hstack=inputs=2[top];[2:v][3:v]hstack=inputs=2[bot];[top][bot]vstack=inputs=2[out]",
                            "-map", "[out]", "-q:v", "3", str(preview_out),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
            except Exception as exc:
                print(f"[cloud-long] preview_warn vid={vid} err={type(exc).__name__}: {str(exc)[:180]}", flush=True)

            min_av_score = float(os.environ.get("SA_BOT_KLIPPINGSA_HARSH_AV_MIN_SCORE") or 70)
            if float(av_score or 0) < min_av_score:
                fail_tag = f"harsh_av_below_{int(min_av_score)}"
                fb_low = director.record_render_feedback(
                    source_vid=vid,
                    source_features=src_eval["features"],
                    episode_state=ep_state,
                    unit_activations=neural_u,
                    av_score=av_score,
                    production_ready=False,
                    hard_gate_failures=av_failures or [fail_tag],
                )
                neural_summary["last_episode"] = {**fb_low, "av_model": av_model_used, "benchmark_used": bench_used, "learned_rules_count": len(learned_lessons)}
                attempts.append({"vid": vid, "title": passage["video_title"], "stage": "harsh_av_score", "status": "HOLD", "av_score": av_score, "av_model": av_model_used, "benchmark_used": bench_used})
                _record_recent_long_hold(persist, recent_holds, vid=vid, reason=fail_tag, av_score=av_score)
                _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                continue

            wd_src_titles = [
                str(s.get("source_title") or s.get("public_title") or "").strip()
                for s in ((manifest.get("projects") or [{}])[0].get("segments") or [])
                if isinstance(s, dict) and str(s.get("source_title") or s.get("public_title") or "").strip()
            ]
            if src_entry.get("public_title") and src_entry["public_title"] not in wd_src_titles:
                wd_src_titles.insert(0, str(src_entry["public_title"]))
            wd_topic_anchor = str(passage.get("topic_anchor") or passage.get("video_title") or "").strip()
            if not full_ep_transcript:
                full_ep_transcript = " ".join(
                    str(s.get("text") or "").strip()
                    for s in ((manifest.get("projects") or [{}])[0].get("segments") or [])
                    if isinstance(s, dict) and not s.get("narration_path") and str(s.get("text") or "").strip()
                ) or str(passage.get("text") or "")
            wd_cards_meta = list(manifest.get("verified_social_cards") or [])
            wd_res = _invoke_long_watchdog_audit(
                klippingsa_external_watchdog.audit_rendered_long_video,
                media_path,
                title=passage["video_title"],
                publisher=display_publisher,
                source_titles=wd_src_titles,
                story_mode=cand_story_mode,
                distinct_source_count=max(1, len(distinct_source_ids)),
                temp_dir=storage.temp_dir,
                cards_meta=wd_cards_meta,
                topic_anchor=wd_topic_anchor,
                transcript_text=full_ep_transcript,
            )
            print(
                f"[external-watchdog] vid={vid} passed={wd_res.get('passed')} "
                f"score={wd_res.get('watchability_score')} receipts={wd_res.get('receipts_quality_score')} "
                f"repair_hint={wd_res.get('repair_hint')} model={wd_res.get('model_used')} "
                f"codes={wd_res.get('failure_codes')} summary={str(wd_res.get('summary') or '')!r}",
                flush=True,
            )
            if hasattr(nd, "ingest_watchdog_learning"):
                sl_mem = nd.ingest_watchdog_learning(state_dir, wd_res, kind="long", vid=vid, auto_repaired=False)
                learned_rules = _merge_learned_rules(
                    learned_rules,
                    sl_mem.get("editorial_rules") if isinstance(sl_mem, dict) else [],
                )
                learned_lessons = list(learned_rules)
            if not wd_res.get("passed") and _is_long_wd_repairable(wd_res):
                tts_ctx = (
                    {
                        "story_mode": cand_story_mode,
                        "split_acts": split_acts,
                        "tone_pkg": tone_pkg,
                        "topic_anchor": passage.get("topic_anchor") or passage["video_title"],
                        "source_sha256": src_entry.get("media_sha256") or "",
                        "raw_words_all": raw_words_all,
                        "storage": storage,
                        "api_key": gem_key_boot,
                        "published": src_entry.get("published") or "",
                    }
                    if cand_story_mode == "single_clip"
                    else None
                )
                def _wd_repair_audit(mp: Path, **wd_kw: Any) -> dict[str, Any]:
                    return _invoke_long_watchdog_audit(
                        klippingsa_external_watchdog.audit_rendered_long_video,
                        mp,
                        title=str(wd_kw.get("title") or passage["video_title"]),
                        publisher=str(wd_kw.get("publisher") or display_publisher),
                        source_titles=list(wd_kw.get("source_titles") or wd_src_titles),
                        story_mode=str(wd_kw.get("story_mode") or cand_story_mode),
                        distinct_source_count=int(wd_kw.get("distinct_source_count") or max(1, len(distinct_source_ids))),
                        temp_dir=Path(wd_kw.get("temp_dir") or storage.temp_dir),
                        cards_meta=list(wd_kw.get("cards_meta") if wd_kw.get("cards_meta") is not None else wd_cards_meta),
                        topic_anchor=str(wd_kw.get("topic_anchor") or wd_topic_anchor),
                        transcript_text=str(wd_kw.get("transcript_text") or full_ep_transcript),
                    )

                wd_res, sl_mem, rep_out = _attempt_long_self_repair(
                    vid=vid,
                    wd_res=wd_res,
                    manifest=manifest,
                    run_cfg=run_cfg,
                    state_dir=state_dir,
                    nd_mod=nd,
                    render_fn=story_first.run,
                    audit_fn=_wd_repair_audit,
                    title=passage["video_title"],
                    publisher=display_publisher,
                    source_titles=wd_src_titles,
                    story_mode_val=cand_story_mode,
                    distinct_source_count=max(1, len(distinct_source_ids)),
                    temp_dir=storage.temp_dir,
                    min_av_score=min_av_score,
                    tts_resynth_ctx=tts_ctx,
                )
                learned_rules = _merge_learned_rules(
                    learned_rules,
                    sl_mem.get("editorial_rules") if isinstance(sl_mem, dict) else [],
                )
                learned_lessons = list(learned_rules)
                if rep_out is not None:
                    res = rep_out["res"]
                    rendered = rep_out["rendered"]
                    media_path = rep_out["media_path"]
                    media_sha = rep_out["media_sha"]
                    thumb_path = rep_out["thumb_path"]
                    av_score = rep_out["av_score"]
                    manifest = rep_out["manifest"]
                    if thumb_path and thumb_path.is_file():
                        shutil.copy2(thumb_path, persist / "state/latest_long_thumbnail.jpg")
            if not wd_res.get("passed"):
                wd_codes = list(wd_res.get("failure_codes") or ["WATCHDOG_HOLD"])
                wd_reason = ",".join(str(c) for c in wd_codes)
                fb_wd = director.record_render_feedback(
                    source_vid=vid,
                    source_features=src_eval["features"],
                    episode_state=ep_state,
                    unit_activations=neural_u,
                    av_score=wd_res.get("watchability_score") or av_score,
                    production_ready=False,
                    hard_gate_failures=wd_codes,
                )
                neural_summary["last_episode"] = {
                    **fb_wd,
                    "av_model": av_model_used,
                    "watchdog_model": wd_res.get("model_used"),
                    "watchdog_score": wd_res.get("watchability_score"),
                    "learned_rules_count": len(learned_lessons),
                }
                attempts.append({
                    "vid": vid,
                    "title": passage["video_title"],
                    "stage": "external_watchdog",
                    "status": "HOLD",
                    "reason": wd_reason,
                    "av_score": av_score,
                    "watchdog_score": wd_res.get("watchability_score"),
                    "watchdog_model": wd_res.get("model_used"),
                    "watchdog_summary": wd_res.get("summary"),
                })
                _record_recent_long_hold(persist, recent_holds, vid=vid, reason=wd_reason, av_score=wd_res.get("watchability_score"))
                _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
                continue

            if dry_run:
                fb_pass = director.record_render_feedback(
                    source_vid=vid,
                    source_features=src_eval["features"],
                    episode_state=ep_state,
                    unit_activations=neural_u,
                    av_score=av_score,
                    production_ready=True,
                    hard_gate_failures=av_failures,
                )
                neural_summary["last_episode"] = {**fb_pass, "av_model": av_model_used, "benchmark_used": bench_used, "learned_rules_count": len(learned_lessons)}
                print(
                    f"[neural-director] updated dry_run vid={vid} reward={fb_pass.get('reward')} "
                    f"rolling5={fb_pass.get('rolling_5_reward')} rolled_back={fb_pass.get('rolled_back')}",
                    flush=True,
                )
                published_receipt = {
                    "status": "DRY_RUN_READY",
                    "kind": "long",
                    "story_mode": cand_story_mode,
                    **({"bundle_id": bundle_id} if bundle_id else {}),
                    "vid": vid,
                    "av_score": av_score,
                    "av_model": av_model_used,
                    "benchmark_used": bench_used,
                    "watchdog_score": wd_res.get("watchability_score"),
                    "watchdog_model": wd_res.get("model_used"),
                    "watchdog_summary": wd_res.get("summary"),
                    "title": passage["video_title"],
                    "publisher": display_publisher,
                    "channel_id": src_entry["publisher_id"],
                    "source_title": src_entry["public_title"],
                    "duration_seconds": rendered[0].get("duration_seconds"),
                    "thumbnail_ready": bool(thumb_path and thumb_path.is_file()),
                    "media_path": str(media_path),
                    "neural_params": neural_params,
                }
                break

            chapters_block = ""
            try:
                edl_loaded = json.loads((Path(res["run_dir"]) / "edl.json").read_text("utf-8"))
                edl_p0 = (edl_loaded.get("projects") or [{}])[0]
                dur_chap = float(rendered[0].get("duration_seconds") or body_dur_est)
                chapters_block = _build_long_chapters_from_edl(
                    edl_p0,
                    total_dur_s=dur_chap,
                    topic_anchor=str(passage.get("topic_anchor") or ""),
                )
            except Exception:
                chapters_block = ""
            print(f"[cloud-long] upload_start vid={vid} av_score={av_score} title={passage['video_title']!r}", flush=True)
            published_receipt = _upload_and_publish_long(
                yt=yt,
                media_path=media_path,
                thumb_path=thumb_path,
                title=passage["video_title"],
                description_summary=passage["description_summary"],
                source_url=src_entry["url"],
                publisher=display_publisher,
                media_sha=media_sha,
                source_start=float(passage["start"]),
                source_end=float(passage["end"]),
                persist=persist,
                chapters_block=chapters_block,
                extra_source_urls=act_urls,
            )
            published_receipt["av_score"] = av_score
            published_receipt["av_model"] = av_model_used
            published_receipt["benchmark_used"] = bench_used
            published_receipt["watchdog_score"] = wd_res.get("watchability_score")
            published_receipt["watchdog_model"] = wd_res.get("model_used")
            published_receipt["watchdog_summary"] = wd_res.get("summary")
            published_receipt["story_mode"] = cand_story_mode
            if bundle_id:
                published_receipt["bundle_id"] = bundle_id
            published_receipt["source_vid"] = vid
            published_receipt["publisher"] = display_publisher
            published_receipt["channel_id"] = src_entry["publisher_id"]
            published_receipt["source_title"] = src_entry["public_title"]
            fb_pub = director.record_render_feedback(
                source_vid=vid,
                published_video_id=published_receipt.get("video_id"),
                source_features=src_eval["features"],
                episode_state=ep_state,
                unit_activations=neural_u,
                av_score=av_score,
                production_ready=True,
                hard_gate_failures=av_failures,
            )
            neural_summary["last_episode"] = {**fb_pub, "av_model": av_model_used, "benchmark_used": bench_used, "learned_rules_count": len(learned_lessons)}
            _record_long_mode_history(persist, cand_story_mode)
            print(f"[cloud-long] upload_done vid={vid} mode={cand_story_mode} url={published_receipt.get('url')} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
            break
        except Exception as exc:
            print(f"[cloud-long] exception vid={vid} err={type(exc).__name__}: {str(exc)[:220]}", flush=True)
            attempts.append({"vid": vid, "stage": "exception", "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
            _flush_long_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token, neural_summary=neural_summary)
            continue

    return _flush_long_report(
        persist=persist,
        stamp=stamp,
        dry_run=dry_run,
        published_receipt=published_receipt,
        attempts=attempts,
        creds=creds,
        vol_token=vol_token,
        neural_summary=neural_summary,
        final=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run one KlippingSA 16:9 long-form cloud cycle on GitHub Actions.")
    parser.add_argument("--seed-video-id", default="", help="Optional specific source video ID to prioritize")
    parser.add_argument("--dry-run", action="store_true", help="Render, build thumbnail, and Harsh AV review without uploading")
    parser.add_argument("--v2-receipts", action="store_true", help="Enable opt-in v2 receipts, cutouts, 1080p, 16:9 subtitles, and bass drops")
    parser.add_argument("--v3-masterclass", action="store_true", help="Enable opt-in v3 Masterclass upgrades (native fps, emphasis zooms, audio glue, cutout library, smart receipts, face-pop)")
    parser.add_argument("--story-mode", default="auto", choices=["auto", "trending_story", "single_clip"], help="Hybrid daily Long-Form routing mode")
    args = parser.parse_args()
    seed = args.seed_video_id.strip() or None
    report = execute_long_cloud_cycle(
        seed_video_id=seed,
        dry_run=args.dry_run,
        v2_receipts=args.v2_receipts,
        v3_masterclass=args.v3_masterclass,
        story_mode=args.story_mode,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("alert_code") == "YT_BOT_CHECK_OR_QUEUE_EMPTY":
        raise SystemExit(2)
