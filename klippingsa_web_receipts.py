from __future__ import annotations

"""Zero-cost multi-platform receipt bridge (SA News -> X/TikTok/Kick/Photos/Tweets) & delicate fan contradiction engine."""

import base64
import email.utils
import html as html_lib
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from bs4 import BeautifulSoup
from PIL import Image, ImageDraw

import klippingsa_gemini_pool
from klippingsa_viral_inserts import (
    _clean_text,
    _draw_rounded_card_base,
    _load_font,
    _sha256_file,
    _strip_unsupported_emoji,
    _word_timeline,
)

GEMINI_MODEL = "gemini-3-flash-preview"
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_TWEET_URL_RE = re.compile(
    r"https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com)/([A-Za-z0-9_]{1,32})/status/(\d{10,22})",
    re.IGNORECASE,
)
_TIKTOK_URL_RE = re.compile(
    r"https?://(?:www\.|m\.|vm\.)?tiktok\.com/(?:@[A-Za-z0-9_.-]+/video/\d+|[A-Za-z0-9]+/?)",
    re.IGNORECASE,
)
_INSTAGRAM_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?instagram\.com/(?:reel|reels|p|tv)/([A-Za-z0-9_-]{5,32})/?",
    re.IGNORECASE,
)
_FACEBOOK_URL_RE = re.compile(
    r"https?://(?:(?:www\.|m\.|web\.)?facebook\.com/(?:watch/?\?v=\d+|reel/\d+|[A-Za-z0-9_.-]+/(?:videos|posts)/\d+|share/[rvp]/[A-Za-z0-9_-]+)|fb\.watch/[A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_KICK_CLIP_RE = re.compile(
    r"https?://(?:www\.)?kick\.com/[A-Za-z0-9_.-]+(?:/clips/[A-Za-z0-9_.-]+|\?clip=[A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
_YT_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=[A-Za-z0-9_-]{11}|shorts/[A-Za-z0-9_-]{11}|embed/[A-Za-z0-9_-]{11})|youtu\.be/[A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)
_BAD_IMG_RE = re.compile(
    r"(?:logo|avatar|icon|favicon|placeholder|sprite|badge|emoji|gravatar|/ads/|1x1|\.svg(?:$|\?)|\.gif(?:$|\?)|^data:)",
    re.IGNORECASE,
)
_UNSAFE_COMMENT_RE = re.compile(
    r"(?:\b(?:kaffir|k\*ffir|faggot|tranny|kill yourself|kys|address is|phone number)\b|https?://|t\.me/|wa\.me/)",
    re.IGNORECASE,
)
_ALLOWED_FAN_BADGES = frozenset({
    "FANS PUSH BACK",
    "VIEWERS CHECK THIS",
    "AUDIENCE FACT-CHECK",
    "X REACTS",
    "VIEWERS REACT",
    "TOP COMMENT",
})


def _gemini_call(
    parts: list[dict[str, Any]],
    *,
    schema: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    api_key: str = "",
    thinking_level: str = "LOW",
    timeout_s: float = 45.0,
    model_name: str = GEMINI_MODEL,
) -> dict[str, Any]:
    keys = klippingsa_gemini_pool.get_api_keys(api_key)
    if not keys:
        return {}
    gen_cfg: dict[str, Any] = {
        "temperature": 0.1,
        "thinkingConfig": {"thinkingLevel": thinking_level},
    }
    if schema is not None:
        gen_cfg["responseMimeType"] = "application/json"
        gen_cfg["responseSchema"] = schema
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen_cfg,
    }
    if tools:
        payload["tools"] = tools
    cascade = (
        list(klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE)
        if not model_name or model_name in klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE
        else [model_name] + [m for m in klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE if m != model_name]
    )
    try:
        raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=keys[0],
            models=cascade,
            timeout=timeout_s,
        )
        return raw
    except Exception:
        return {}


def _extract_gemini_json(body: dict[str, Any]) -> dict[str, Any]:
    try:
        parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        txt = "".join(str(p.get("text") or "") for p in parts if not p.get("thought")).strip()
        return json.loads(txt) if txt else {}
    except Exception:
        return {}


def _inline_image_part(image_path: Path) -> dict[str, Any]:
    ext = Path(image_path).suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    raw = Path(image_path).read_bytes()
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}}


def _wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int, *, max_lines: int = 5) -> list[str]:
    words = re.sub(r"\s+", " ", str(text or "")).strip().split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        bbox = draw.textbbox((0, 0), cand, font=font)
        if cur and (bbox[2] - bbox[0]) > max_w:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
        else:
            cur = cand
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and len(" ".join(lines)) < len(" ".join(words)):
        lines[-1] = _clean_text(lines[-1], max(8, len(lines[-1]) - 3)) + "..."
    return lines


def _format_likes(count: int) -> str:
    n = max(0, int(count or 0))
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def fetch_google_news_za_rss(query: str, *, limit: int = 5) -> list[dict[str, str]]:
    """Query free Google News South Africa RSS feed (zero API key required)."""
    clean_q = _clean_text(query, 96)
    if not clean_q:
        return []
    full_q = clean_q if "south africa" in clean_q.lower() else f"{clean_q} South Africa"
    url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote_plus(full_q)
        + "&hl=en-ZA&gl=ZA&ceid=ZA:en"
    )
    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            xml_bytes = resp.read(500_000)
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []

    out: list[dict[str, str]] = []
    for item in root.findall(".//item")[: max(1, int(limit))]:
        title = str(item.findtext("title") or "").strip()
        link = str(item.findtext("link") or "").strip()
        source_el = item.find("source")
        source = str(source_el.text if source_el is not None and source_el.text else "").strip()
        pub_date = str(item.findtext("pubDate") or "").strip()
        if link:
            out.append({"title": title, "link": link, "source": source, "pub_date": pub_date})
    return out


def fetch_sa_twitter_trends(*, limit: int = 35) -> list[str]:
    """Fetch live South Africa X/Twitter trends from public trend aggregators (zero API key)."""
    trends: list[str] = []
    seen: set[str] = set()
    sources = (
        ("https://trends24.in/south-africa/", ".trend-card__list li a, .trend-name a"),
        ("https://getdaytrends.com/south-africa/", "table.trends td.main a"),
    )
    for url, css_sel in sources:
        req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                html_txt = resp.read(250_000).decode("utf-8", errors="ignore")
            soup = BeautifulSoup(html_txt, "html.parser")
            for a_tag in soup.select(css_sel):
                tok = re.sub(r"\s+", " ", a_tag.get_text(" ", strip=True)).strip()
                if not tok or tok.casefold() in seen:
                    continue
                seen.add(tok.casefold())
                trends.append(tok)
                if len(trends) >= max(1, int(limit)):
                    return trends
        except Exception:
            continue
    return trends


def fetch_sa_entertainment_rss(*, limit_per_feed: int = 10) -> list[dict[str, str]]:
    """Fetch latest headlines from South African entertainment RSS feeds."""
    feeds = (
        ("Briefly", "https://briefly.co.za/rss/entertainment.rss"),
        ("The South African", "https://www.thesouthafrican.com/lifestyle/celeb-news/feed/"),
    )
    out: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    lim = max(1, int(limit_per_feed))
    for source_name, feed_url in feeds:
        req = urllib.request.Request(feed_url, headers={"User-Agent": _BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=12.0) as resp:
                raw_bytes = resp.read(1_200_000)
            xml_txt = raw_bytes.decode("utf-8", errors="ignore")
        except Exception:
            continue
        parsed_items: list[tuple[str, str]] = []
        try:
            root = ET.fromstring(xml_txt)
            for item in root.findall(".//item")[:lim]:
                t = re.sub(r"\s+", " ", str(item.findtext("title") or "")).strip()
                lk = str(item.findtext("link") or "").strip()
                if t and lk:
                    parsed_items.append((t, lk))
        except Exception:
            try:
                soup = BeautifulSoup(xml_txt, "html.parser")
                for item in soup.find_all("item")[:lim]:
                    t_el = item.find("title")
                    l_el = item.find("link")
                    t = re.sub(r"\s+", " ", t_el.get_text(" ", strip=True) if t_el else "").strip()
                    lk = (l_el.get_text(strip=True) if l_el else "").strip()
                    if not lk and l_el and l_el.next_sibling:
                        lk = str(l_el.next_sibling).strip()
                    if t and lk:
                        parsed_items.append((t, lk))
            except Exception:
                parsed_items = []
        for title, link in parsed_items:
            if title.casefold() in seen_titles:
                continue
            seen_titles.add(title.casefold())
            out.append({"title": title, "link": link, "source": source_name})
    return out


def fetch_bing_news_za_rss(query: str, *, limit: int = 6) -> list[dict[str, str]]:
    """Query free Bing News RSS and unwrap bing apiclick redirects to real publisher URLs."""
    clean_q = _clean_text(query, 96)
    if not clean_q:
        return []
    full_q = clean_q if "south africa" in clean_q.lower() else f"{clean_q} South Africa"
    url = (
        "https://www.bing.com/news/search?q="
        + urllib.parse.quote_plus(full_q)
        + "&format=rss"
    )
    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            xml_bytes = resp.read(500_000)
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []

    out: list[dict[str, str]] = []
    for item in root.findall(".//item")[: max(1, int(limit))]:
        title = re.sub(r"\s+", " ", str(item.findtext("title") or "")).strip()
        raw_link = str(item.findtext("link") or "").strip()
        if not raw_link:
            continue
        final_link = raw_link
        try:
            pr = urllib.parse.urlparse(raw_link)
            if "bing.com" in pr.netloc.lower() and "apiclick" in pr.path.lower():
                qs = urllib.parse.parse_qs(pr.query)
                unwrapped = str((qs.get("url") or [""])[0] or "").strip()
                if unwrapped.lower().startswith(("http://", "https://")):
                    final_link = unwrapped
        except Exception:
            final_link = raw_link
        src_el = item.find("source")
        src = str(src_el.text if src_el is not None and src_el.text else "").strip()
        if not src:
            src = urllib.parse.urlparse(final_link).netloc.lower().replace("www.", "")
        out.append({"title": title, "link": final_link, "source": src})
    return out


def _extract_ddg_links(html_txt: str, src_label: str, *, seen: set[str], limit: int) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_txt, "html.parser")
    out: list[dict[str, str]] = []
    skip_hosts = {"help.x.com", "support.twitter.com", "accounts.google.com", "duckduckgo.com"}
    for a_tag in soup.select("a.result__a, a.result-link"):
        href = str(a_tag.get("href") or "").strip()
        if not href:
            continue
        resolved = href
        m_uddg = re.search(r"[?&]uddg=([^&]+)", href)
        if m_uddg:
            resolved = urllib.parse.unquote(m_uddg.group(1))
        if not resolved.lower().startswith(("http://", "https://")):
            continue
        pr = urllib.parse.urlparse(resolved)
        host = pr.netloc.lower()
        if any(sh in host for sh in skip_hosts):
            continue
        path_low = pr.path.lower().strip("/")
        if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com") and path_low in (
            "", "home", "explore", "login", "i/flow/login", "search",
        ):
            continue
        if host in ("instagram.com", "www.instagram.com", "facebook.com", "www.facebook.com") and path_low in (
            "", "login", "login.php", "watch",
        ):
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        title = re.sub(r"\s+", " ", a_tag.get_text(" ", strip=True)).strip()
        out.append({"title": title or src_label, "link": resolved, "source": src_label})
        if len(out) >= limit:
            break
    return out


def search_ddg_social_urls(query: str, *, limit: int = 8) -> list[dict[str, str]]:
    """Search DuckDuckGo HTML + Lite politely for real X/Twitter, TikTok, Instagram, and Facebook URLs."""
    clean_q = _clean_text(query, 80)
    if not clean_q:
        return []
    ddg_queries = (
        ("X / Twitter", f"{clean_q} (site:x.com OR site:twitter.com)"),
        ("TikTok", f"{clean_q} site:tiktok.com"),
        ("IG / Facebook", f"{clean_q} (site:instagram.com OR site:facebook.com)"),
    )
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    cap = max(1, int(limit))
    for idx_q, (src_label, dq) in enumerate(ddg_queries):
        if idx_q > 0:
            time.sleep(0.5)
        for base_ep in ("https://html.duckduckgo.com/html/?q=", "https://lite.duckduckgo.com/lite/?q="):
            url = base_ep + urllib.parse.quote_plus(dq)
            req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
            try:
                with urllib.request.urlopen(req, timeout=10.0) as resp:
                    html_txt = resp.read(300_000).decode("utf-8", errors="ignore")
            except Exception:
                continue
            found = _extract_ddg_links(html_txt, src_label, seen=seen, limit=max(1, cap - len(out)))
            out.extend(found)
            if len(out) >= cap:
                return out
            if found:
                break
    return out


_SA_WP_SITES: tuple[tuple[str, str], ...] = (
    ("SA Hip Hop Mag", "https://sahiphopmag.co.za"),
    ("Youth Village", "https://youthvillage.co.za"),
    ("Kaya 959", "https://www.kaya959.co.za"),
    ("The Citizen", "https://www.citizen.co.za"),
    ("Zkhiphani", "https://zkhiphani.co.za"),
)


_GENERIC_NAME_PREFIXES = frozenset({
    "dj", "mc", "dr", "mr", "ms", "mrs", "big", "lil", "young", "king",
    "queen", "don", "miss", "master", "uncle", "aunt", "chief", "sir", "lady", "real", "the",
})
_COMMON_ENGLISH_NOUNS = frozenset({
    "design", "world", "love", "space", "talk", "music", "life", "king", "star", "man", "boy", "girl", "city", "time",
    "pulse", "podcast", "show", "room", "live", "news", "media", "tv", "radio", "network", "black", "white", "gold",
})
_DISTINCTIVE_FIRST_NAMES = frozenset({
    "nota", "cassper", "somizi", "bonang", "lasizwe", "penuel", "macg", "sjava",
    "blxckie", "kabza", "maphorisa", "mawhoo", "shebeshxt", "boity", "minnie",
    "connie", "cyan", "thakgi", "ltido",
})


def _wp_post_matches_entity(post_title: str, entity_q: str) -> bool:
    """Strict word-boundary title relevance filter so WP searches never pull unrelated articles."""
    title_str = str(post_title or "").strip()
    eq = str(entity_q or "").strip()
    if not title_str or not eq:
        return False
    if eq.casefold() == "aka":
        return bool(
            re.search(r"\bAKA\b", title_str)
            or re.search(r"\b(?:kiernan|forbes|supa\s+mega|megacy)\b", title_str, re.I)
        )
    if re.search(rf"\b{re.escape(eq)}\b", title_str, re.I):
        return True
    all_toks = [
        t
        for t in re.findall(r"[a-z0-9]+", eq.casefold())
        if len(t) >= 3 and t not in {"the", "and", "for", "with", "south", "africa"}
    ]
    if not all_toks:
        return False
    title_low = title_str.casefold()
    core_toks = [t for t in all_toks if t not in _GENERIC_NAME_PREFIXES] or all_toks
    has_prefix = any(t in _GENERIC_NAME_PREFIXES for t in all_toks)
    if len(all_toks) >= 2 and has_prefix:
        prefix_toks = [t for t in all_toks if t in _GENERIC_NAME_PREFIXES]
        if any(ct in _COMMON_ENGLISH_NOUNS for ct in core_toks):
            return any(re.search(rf"\b{re.escape(pt)}\b", title_low) for pt in prefix_toks) and all(
                re.search(rf"\b{re.escape(ct)}\b", title_low) for ct in core_toks
            )
    if len(core_toks) >= 2:
        if core_toks[0] in _DISTINCTIVE_FIRST_NAMES and re.search(rf"\b{re.escape(core_toks[0])}\b", title_low):
            return True
        return all(re.search(rf"\b{re.escape(ct)}\b", title_low) for ct in core_toks)
    long_core = [t for t in core_toks if len(t) >= 4]
    if long_core:
        return any(re.search(rf"\b{re.escape(t)}\b", title_low) for t in long_core)
    return all(re.search(rf"\b{re.escape(t)}\b", title_low) for t in core_toks)


def fetch_sa_wp_social_receipts(query: str, *, limit_per_site: int = 4) -> dict[str, list[dict[str, Any]]]:
    """Query public SA entertainment WordPress REST APIs for embedded X/IG/TikTok/FB/YT receipts."""
    entity_q = re.sub(r"\b(?:south\s+africa|mzansi|za|sa)\b", " ", str(query or ""), flags=re.I)
    entity_q = re.sub(r"\s+", " ", entity_q).strip()
    if len(entity_q) < 2:
        entity_q = re.sub(r"\s+", " ", str(query or "")).strip()
    if not entity_q:
        return {"video_urls": [], "tweet_urls": [], "photo_urls": []}

    wp_search_q = "AKA Kiernan" if entity_q.casefold() == "aka" else entity_q
    agg_videos: list[dict[str, Any]] = []
    agg_tweets: list[dict[str, Any]] = []
    agg_photos: list[dict[str, Any]] = []
    seen_v: set[str] = set()
    seen_t: set[str] = set()
    seen_p: set[str] = set()
    per_page = max(1, min(6, int(limit_per_site)))

    for site_name, base in _SA_WP_SITES:
        if len(agg_tweets) >= 12 and len(agg_videos) >= 10:
            break
        api_url = (
            f"{base.rstrip('/')}/wp-json/wp/v2/posts?search="
            + urllib.parse.quote_plus(wp_search_q)
            + f"&per_page={per_page}&_fields=title,link,content"
        )
        req = urllib.request.Request(api_url, headers={"User-Agent": _BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=7.0) as resp:
                rows = json.loads(resp.read(600_000).decode("utf-8", errors="ignore"))
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        for post in rows:
            if not isinstance(post, dict):
                continue
            post_link = str(post.get("link") or base).strip()
            t_raw = post.get("title") or {}
            post_title = BeautifulSoup(
                str(t_raw.get("rendered") if isinstance(t_raw, dict) else t_raw or ""),
                "html.parser",
            ).get_text(" ", strip=True)
            if not _wp_post_matches_entity(post_title, entity_q):
                continue
            c_raw = post.get("content") or {}
            post_html = str(c_raw.get("rendered") if isinstance(c_raw, dict) else c_raw or "")
            if not post_html:
                continue
            ext = extract_embedded_receipts_from_html(
                post_html,
                base_url=post_link,
                article_title=post_title,
                publisher=site_name,
            )
            for v in ext.get("video_urls") or []:
                if v["url"] not in seen_v:
                    seen_v.add(v["url"])
                    agg_videos.append(v)
            for tw in ext.get("tweet_urls") or []:
                if tw["url"] not in seen_t:
                    seen_t.add(tw["url"])
                    agg_tweets.append(tw)
            for ph in ext.get("photo_urls") or []:
                if ph["url"] not in seen_p:
                    seen_p.add(ph["url"])
                    agg_photos.append(ph)

    return {"video_urls": agg_videos, "tweet_urls": agg_tweets, "photo_urls": agg_photos}


def fetch_gemini_grounded_urls(
    query: str,
    claim_summary: str,
    *,
    api_key: str = "",
    limit: int = 6,
) -> list[dict[str, str]]:
    """Use Gemini Search Grounding (existing Gemini key) to discover SA articles and public social posts."""
    clean_q = _clean_text(query, 96)
    if not clean_q:
        return []
    prompt = (
        "Find public South African news articles, or public X/Twitter, TikTok, Kick, or YouTube links "
        f"showing real evidence/photos/videos of: {clean_q}. Context: {_clean_text(claim_summary, 140)}."
    )
    body = _gemini_call(
        [{"text": prompt}],
        tools=[{"google_search": {}}],
        api_key=api_key,
        thinking_level="LOW",
        timeout_s=25.0,
    )
    gm = (body.get("candidates") or [{}])[0].get("groundingMetadata") or {}
    chunks = gm.get("groundingChunks") or []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for ch in chunks:
        web = ch.get("web") or {}
        uri = str(web.get("uri") or "").strip()
        title = str(web.get("title") or "").strip()
        if not uri or uri in seen:
            continue
        seen.add(uri)
        out.append({"title": title, "link": uri, "source": title})
        if len(out) >= limit:
            break
    return out


def _fetch_html_and_final_url(url: str, *, timeout_s: float = 12.0) -> tuple[str, str]:
    """Fetch public article HTML safely, returning (final_url, html_text) or ('', '')."""
    if not url or not url.lower().startswith(("http://", "https://")):
        return "", ""
    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if ctype and ("text/html" not in ctype and "application/xhtml" not in ctype):
                return str(resp.geturl() or url), ""
            raw = resp.read(600_000)
            return str(resp.geturl() or url), raw.decode("utf-8", errors="ignore")
    except Exception:
        return "", ""


def extract_embedded_receipts_from_html(
    html: str,
    *,
    base_url: str = "",
    article_title: str = "",
    publisher: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """Extract public X/TikTok/Kick/YouTube URLs and clean article photos from public HTML."""
    tweets: list[dict[str, Any]] = []
    videos: list[dict[str, Any]] = []
    photos: list[dict[str, Any]] = []
    seen_tweets: set[str] = set()
    seen_videos: set[str] = set()
    seen_photos: set[str] = set()

    unescaped = html_lib.unescape(html or "")

    soup = None
    scan_chunks = [unescaped]
    if "<" in unescaped:
        try:
            soup = BeautifulSoup(unescaped, "html.parser")
            article_scope = soup.find("article") or soup.find("main")
            if article_scope is not None:
                scan_chunks = [str(article_scope)]
        except Exception:
            soup = None

    for chunk in scan_chunks:
        for m in _TWEET_URL_RE.finditer(chunk):
            user, status_id = m.group(1), m.group(2)
            if user.lower() in {"intent", "share", "home", "search", "i"}:
                continue
            norm_url = f"https://x.com/{user}/status/{status_id}"
            if norm_url not in seen_tweets:
                seen_tweets.add(norm_url)
                tweets.append({"url": norm_url, "author_hint": f"@{user}", "article_title": article_title, "publisher": publisher})
            if norm_url not in seen_videos:
                seen_videos.add(norm_url)
                videos.append({"id": f"x_{status_id}", "url": norm_url, "platform": "x", "title": article_title, "channel": publisher or f"@{user}", "duration": 45.0})

        for plat, pat in (
            ("tiktok", _TIKTOK_URL_RE),
            ("instagram", _INSTAGRAM_URL_RE),
            ("facebook", _FACEBOOK_URL_RE),
            ("kick", _KICK_CLIP_RE),
            ("youtube", _YT_URL_RE),
        ):
            for m in pat.finditer(chunk):
                u = m.group(0).rstrip(".,;\"'")
                if u not in seen_videos:
                    seen_videos.add(u)
                    videos.append({"id": f"{plat}_{abs(hash(u)) & 0xFFFFFF:06x}", "url": u, "platform": plat, "title": article_title, "channel": publisher or plat.upper(), "duration": 60.0})

    if soup is None:
        return {"video_urls": videos, "tweet_urls": tweets, "photo_urls": photos}

    def _add_photo(raw_src: str, alt: str = "", *, meta_priority: bool = False) -> None:
        src = str(raw_src or "").strip()
        if not src:
            return
        if base_url:
            src = urllib.parse.urljoin(base_url, src)
        if not src.lower().startswith(("http://", "https://")):
            return
        if _BAD_IMG_RE.search(src) or src in seen_photos:
            return
        seen_photos.add(src)
        photos.append({
            "url": src,
            "alt": _clean_text(alt, 100),
            "article_title": _clean_text(article_title, 100),
            "publisher": _clean_text(publisher or urllib.parse.urlparse(base_url).netloc, 48),
            "meta_priority": meta_priority,
        })

    for attr_name, attr_val in (("property", "og:image"), ("name", "twitter:image"), ("property", "twitter:image")):
        tag = soup.find("meta", attrs={attr_name: attr_val})
        if tag and tag.get("content"):
            _add_photo(str(tag["content"]), article_title, meta_priority=True)

    article_scope = soup.find("article") or soup.find("main") or soup
    for img in article_scope.find_all("img", limit=25):
        cand_src = str(img.get("data-src") or img.get("data-lazy-src") or img.get("src") or "").strip()
        srcset = str(img.get("data-srcset") or img.get("srcset") or "").strip()
        if srcset:
            best_url, best_w = "", -1
            for part in srcset.split(","):
                toks = part.strip().split()
                if not toks:
                    continue
                u_part = toks[0]
                w_val = 0
                if len(toks) > 1 and toks[1].lower().endswith("w"):
                    try:
                        w_val = int(toks[1][:-1])
                    except ValueError:
                        w_val = 0
                if w_val >= best_w:
                    best_w = w_val
                    best_url = u_part
            if best_url and (not cand_src or best_w >= 400 or cand_src.startswith("data:")):
                cand_src = best_url
        if not cand_src:
            continue
        _add_photo(cand_src, str(img.get("alt") or ""), meta_priority=False)

    return {"video_urls": videos, "tweet_urls": tweets, "photo_urls": photos}


_AMBIGUOUS_SA_SINGLE_NICKNAMES = frozenset({
    "shabba", "sol", "ghost", "zille", "yanda", "mohau", "seemo", "bonita",
})

_WIKI_FILLER_TOKENS = frozenset({
    "south", "africa", "african", "mzansi", "za", "sa", "podcast", "chill",
    "interview", "amapiano", "macg", "roast", "dj", "mc", "dr", "mr", "ms",
    "mrs", "miss", "artist", "producer", "singer", "rapper", "youtuber",
    "streamer", "celebrity", "the", "and", "with", "for", "from", "episode",
})

_FOREIGN_NAMESAKE_RE = re.compile(
    r"\b(?:shabba\s+ranks|jamaican|dancehall|reggae|kingston|bob\s+marley|"
    r"american\s+(?:politician|congressman|senator)|british\s+mp|premier\s+league|"
    r"nfl|nba|mlb|nhl)\b",
    re.IGNORECASE,
)

_OFFTOPIC_PRESS_PROMO_RE = re.compile(
    r"\b(?:chillers\s+lager|namibia\s+(?:launch|beer|tour)|alcohol\s+brand\s+launch)\b",
    re.IGNORECASE,
)

_STOCK_PROTEST_RE = re.compile(
    r"\b(?:stock\s+(?:photo|protest|crowd|image)|getty\s*images?|shutterstock|istock|alamy|123rf|"
    r"protest(?:er|ing|ors)?|demonstrat(?:or|ion|ors)|picket(?:ing)?|unidentified\s+man|yellow\s+tie)\b",
    re.IGNORECASE,
)


def is_ambiguous_sa_nickname_query(query: str) -> bool:
    """Block ambiguous single-token SA nicknames from Wikipedia image search unless paired with a full name/surname."""
    raw = re.sub(r"\s+", " ", str(query or "")).strip().casefold()
    if not raw:
        return False
    tokens = [t for t in re.findall(r"[a-z0-9]+", raw) if len(t) >= 2 and t not in _WIKI_FILLER_TOKENS]
    return len(tokens) == 1 and tokens[0] in _AMBIGUOUS_SA_SINGLE_NICKNAMES


def _get_sl_memory(state_dir: Path | None = None) -> dict[str, Any]:
    try:
        from klippingsa_neural_director import load_self_learning_memory

        eff_sd = state_dir or (Path(os.environ["KLIPPINGSA_STATE_DIR"]) if os.environ.get("KLIPPINGSA_STATE_DIR") else None)
        return load_self_learning_memory(eff_sd)
    except Exception:
        return {}


def _matches_learned_entity_mismatch(
    cand_text: str,
    entity_text: str,
    *,
    ctx_text: str = "",
    state_dir: Path | None = None,
) -> str | None:
    mem = _get_sl_memory(state_dir)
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


def _wikipedia_candidate_matches_context(
    title: str,
    extract: str,
    query: str,
    *,
    expected_entity: str = "",
    context_text: str = "",
    state_dir: Path | None = None,
) -> bool:
    """Reject overseas namesakes, cross-entity collisions, disambiguations, and non-matching bios."""
    t_str = str(title or "").strip()
    ex_str = str(extract or "").strip()
    if not t_str:
        return False
    comb_low = f"{t_str} {ex_str}".casefold()
    if "may refer to:" in comb_low or t_str.casefold().startswith("list of ") or "(disambiguation)" in comb_low:
        return False
    target_src = str(expected_entity or query or "").strip()
    target_low = target_src.casefold()
    ctx_low = f"{target_low} {str(context_text or '').casefold()}".strip()

    # Hard namesake rejections
    if _FOREIGN_NAMESAKE_RE.search(comb_low):
        m_for = _FOREIGN_NAMESAKE_RE.search(comb_low)
        if m_for and m_for.group(0).casefold() not in ctx_low:
            return False
    if "akeem" in target_low and "kaybee" not in ctx_low:
        if "prince kaybee" in comb_low or "kabelo motsamai" in comb_low:
            return False
    if "kaybee" in target_low and "akeem" not in ctx_low:
        if "prince akeem" in comb_low or "coming to america" in comb_low:
            return False
    if _matches_learned_entity_mismatch(comb_low, target_src, ctx_text=ctx_low, state_dir=state_dir):
        return False

    # Require multi-token named entities to match ALL distinctive name tokens cleanly in title+extract
    name_toks = [
        t
        for t in re.findall(r"[a-z0-9]+", target_low)
        if len(t) >= 3 and t not in _WIKI_FILLER_TOKENS and t not in _GENERIC_NAME_PREFIXES
    ]
    if len(name_toks) >= 2:
        if not all(re.search(rf"\b{re.escape(nt)}\b", comb_low) for nt in name_toks):
            return False
    elif len(name_toks) == 1:
        if name_toks[0] in _AMBIGUOUS_SA_SINGLE_NICKNAMES:
            return False
        if not re.search(rf"\b{re.escape(name_toks[0])}\b", comb_low):
            return False
    return True


def _is_web_snippet_relevant(
    title_s: str,
    snippet_s: str,
    *,
    entity_q: str,
    topic_blob: str,
    state_dir: Path | None = None,
) -> bool:
    """Require press/web snippets to match entity AND topic context (rejecting off-topic promo or unrelated people)."""
    comb = re.sub(r"\s+", " ", f"{title_s or ''} {snippet_s or ''}").strip()
    if not comb:
        return False
    comb_low = comb.casefold()
    topic_low = str(topic_blob or "").casefold()
    if _OFFTOPIC_PRESS_PROMO_RE.search(comb_low) and not _OFFTOPIC_PRESS_PROMO_RE.search(topic_low):
        return False
    if _FOREIGN_NAMESAKE_RE.search(comb_low) and not _FOREIGN_NAMESAKE_RE.search(f"{entity_q} {topic_low}"):
        return False
    if _matches_learned_entity_mismatch(comb_low, entity_q, ctx_text=topic_low, state_dir=state_dir):
        return False
    mem = _get_sl_memory(state_dir)
    for bp in (mem.get("banned_callout_patterns") or []):
        bp_low = re.sub(r"\s+", " ", str(bp or "")).strip().casefold()
        if bp_low and bp_low in comb_low and bp_low not in topic_low:
            return False

    ent_str = str(entity_q or "").strip()
    ent_toks = [
        t
        for t in re.findall(r"[a-z0-9]+", ent_str.casefold())
        if len(t) >= 3 and t not in _WIKI_FILLER_TOKENS and t not in _GENERIC_NAME_PREFIXES
    ]
    _SNIP_STOP = frozenset({
        "this", "that", "what", "when", "where", "which", "with", "from", "about",
        "story", "drama", "clip", "video", "episode", "show", "podcast", "chill",
        "macg", "south", "africa", "mzansi", "live", "single", "update", "news",
        "opens", "breaks", "reacts", "explains", "truth", "exclusive",
    }) | set(ent_toks)
    topic_toks = [
        t
        for t in re.findall(r"[a-z0-9]{4,}", topic_low)
        if t not in _SNIP_STOP
    ]
    if ent_toks:
        if topic_toks:
            ent_hit = _wp_post_matches_entity(comb, ent_str) or any(
                re.search(rf"\b{re.escape(t)}\b", comb_low) for t in ent_toks
            )
        else:
            ent_hit = _wp_post_matches_entity(comb, ent_str) or all(
                re.search(rf"\b{re.escape(t)}\b", comb_low) for t in ent_toks[:2]
            )
        if not ent_hit:
            return False
    if topic_toks:
        has_topic = any(
            re.search(rf"\b{re.escape(tt[:5] if len(tt) >= 6 else tt)}", comb_low)
            for tt in topic_toks
        )
        if not has_topic:
            return False
    return True


def search_wikipedia_entity_photos(
    query: str,
    max_items: int = 3,
    *,
    context_text: str = "",
    expected_entity: str = "",
) -> list[dict[str, Any]]:
    """Query Wikipedia's public API (bot-check-free) with extract/bio context validation."""
    clean_q = re.sub(r"\s+", " ", str(query or "")).strip()
    if not clean_q or is_ambiguous_sa_nickname_query(expected_entity or clean_q):
        return []
    url = (
        "https://en.wikipedia.org/w/api.php?action=query&generator=search"
        f"&gsrsearch={urllib.parse.quote_plus(clean_q)}&gsrlimit={max(1, min(6, int(max_items)))}"
        "&prop=pageimages|info|extracts&exintro=1&explaintext=1&exsentences=2"
        "&piprop=original|thumbnail&pithumbsize=1000&format=json"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "KlippingSA/1.0 (+https://klippingsa.co.za)"})
    try:
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    pages_raw = (data.get("query") or {}).get("pages") or {}
    pages = pages_raw.values() if isinstance(pages_raw, dict) else []
    out: list[dict[str, Any]] = []
    for pg in pages:
        if not isinstance(pg, dict):
            continue
        img_url = str(((pg.get("original") or {}).get("source") or (pg.get("thumbnail") or {}).get("source") or "")).strip()
        if not img_url or _BAD_IMG_RE.search(img_url):
            continue
        title = _clean_text(str(pg.get("title") or clean_q), 80)
        extract = _clean_text(str(pg.get("extract") or ""), 400)
        if not _wikipedia_candidate_matches_context(
            title,
            extract,
            clean_q,
            expected_entity=expected_entity,
            context_text=context_text,
        ):
            continue
        out.append({
            "url": img_url,
            "article_title": title,
            "extract": extract,
            "publisher": "Wikipedia",
            "alt": title,
            "meta_priority": True,
        })
        if len(out) >= max_items:
            break
    return out


def discover_sa_web_sources(
    req: dict[str, Any],
    *,
    api_key: str = "",
    max_articles: int = 8,
    grounded_fn: Callable[[str, str], list[dict[str, str]]] | None = None,
    rss_fn: Callable[[str], list[dict[str, str]]] | None = None,
    bing_rss_fn: Callable[[str], list[dict[str, str]]] | None = None,
    social_search_fn: Callable[[str], list[dict[str, str]]] | None = None,
    wp_social_fn: Callable[[str], dict[str, list[dict[str, Any]]]] | None = None,
    fetch_fn: Callable[[str], tuple[str, str]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Combine SA WordPress embeds + live X/TikTok/IG/FB search + Bing/Google News ZA RSS."""
    raw_alt_q = str(req.get("alt_search_query") or "").strip()
    raw_srch_q = str(req.get("search_query") or "").strip()
    show_ctx = str(req.get("show_context") or "").strip()
    lbl_title = re.sub(r"\s+", " ", str(req.get("display_label") or "")).strip().title()
    query = raw_alt_q or raw_srch_q
    if lbl_title and query:
        lbl_toks = [t.casefold() for t in re.findall(r"[A-Za-z0-9]{2,}", lbl_title)]
        q_low = query.casefold()
        if any(t not in q_low for t in lbl_toks) or len(query.split()) <= 1:
            query = f"{lbl_title} {show_ctx} South Africa".strip()
        elif "south africa" not in q_low and "mzansi" not in q_low and len(query.split()) <= 3:
            query = f"{query} {show_ctx} South Africa".strip()
    elif query and "south africa" not in query.casefold() and "mzansi" not in query.casefold() and len(query.split()) <= 3:
        query = f"{query} {show_ctx} South Africa".strip()
    claim = str(req.get("claim_summary") or "").strip()
    if not query:
        return {"video_urls": [], "tweet_urls": [], "photo_urls": [], "news_snippets": []}

    _Q_NOISE_RE = re.compile(
        r"\b(?:single|silence|opens|breaks|broken|heartbreak|fridge|meme|live|drama|truth|story|podcast|chill|episode|exclusive|reacts|explains)\b",
        re.I,
    )

    def _de_noise_q(q_txt: str) -> str:
        cleaned = _Q_NOISE_RE.sub(" ", str(q_txt or ""))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned if len(cleaned) >= 3 else str(q_txt or "").strip()

    query = _de_noise_q(query)
    lbl_clean_q = _de_noise_q(lbl_title)
    social_q = _clean_text(_de_noise_q(raw_srch_q or query), 64)
    if lbl_clean_q and lbl_clean_q.casefold() not in social_q.casefold():
        social_q = _clean_text(f"{lbl_clean_q} {social_q}", 64)
    if "south africa" not in social_q.casefold() and "mzansi" not in social_q.casefold() and len(social_q.split()) <= 3:
        social_q = _clean_text(f"{social_q} {show_ctx or 'podcast'} South Africa", 64)
    wp_q = _clean_text(lbl_clean_q or social_q, 64)

    live_defaults = grounded_fn is None and rss_fn is None
    wp_res = (
        wp_social_fn(wp_q)
        if wp_social_fn is not None
        else (fetch_sa_wp_social_receipts(wp_q, limit_per_site=4) if live_defaults else {"video_urls": [], "tweet_urls": [], "photo_urls": []})
    )
    social_hits = (
        social_search_fn(social_q)
        if social_search_fn is not None
        else (search_ddg_social_urls(social_q, limit=8) if live_defaults else [])
    )
    bing_hits = (
        bing_rss_fn(query)
        if bing_rss_fn is not None
        else (fetch_bing_news_za_rss(query, limit=6) if live_defaults else [])
    )
    grounded_hits = (
        grounded_fn(query, claim)
        if grounded_fn is not None
        else fetch_gemini_grounded_urls(query, claim, api_key=api_key, limit=8)
    )
    rss_hits = rss_fn(query) if rss_fn is not None else fetch_google_news_za_rss(query, limit=3)
    raw_hits = list(social_hits or []) + list(bing_hits or []) + list(grounded_hits or []) + list(rss_hits or [])
    fetcher = fetch_fn or _fetch_html_and_final_url

    agg_videos: list[dict[str, Any]] = []
    agg_tweets: list[dict[str, Any]] = []
    agg_photos: list[dict[str, Any]] = []
    agg_snippets: list[dict[str, str]] = []
    seen_v: set[str] = set()
    seen_t: set[str] = set()
    seen_p: set[str] = set()
    seen_snips: set[str] = set()
    fetched_articles = 0

    snippet_topic_blob = f"{claim} {req.get('topic_anchor') or ''} {req.get('transcript_excerpt') or ''} {raw_srch_q}".strip()
    snippet_ent_q = lbl_clean_q or query

    def _add_snippet(title_s: str, source_s: str, url_s: str, snippet_s: str, kind_s: str = "article") -> None:
        clean_t = _clean_text(title_s, 120)
        clean_body = _clean_text(snippet_s, 220)
        if not (clean_t or clean_body):
            return
        if not _is_web_snippet_relevant(
            clean_t,
            clean_body,
            entity_q=snippet_ent_q,
            topic_blob=snippet_topic_blob,
        ):
            return
        dedup_k = re.sub(r"[^a-z0-9]+", " ", f"{clean_t} {clean_body[:60]}".casefold()).strip()
        if not dedup_k or dedup_k in seen_snips:
            return
        seen_snips.add(dedup_k)
        agg_snippets.append({
            "title": clean_t,
            "source": _clean_text(source_s, 48),
            "url": str(url_s or "").strip()[:300],
            "snippet": clean_body,
            "kind": kind_s,
        })

    def _absorb(ext: dict[str, list[dict[str, Any]]]) -> None:
        for v in ext.get("video_urls") or []:
            if v["url"] not in seen_v:
                seen_v.add(v["url"])
                agg_videos.append(v)
        for tw in ext.get("tweet_urls") or []:
            if tw["url"] not in seen_t:
                seen_t.add(tw["url"])
                agg_tweets.append(tw)
        for ph in ext.get("photo_urls") or []:
            if ph["url"] not in seen_p:
                seen_p.add(ph["url"])
                agg_photos.append(ph)

    _absorb(wp_res or {})

    def _scan_hits(hit_rows: list[dict[str, Any]]) -> None:
        nonlocal fetched_articles
        for hit in hit_rows:
            link = str(hit.get("link") or "").strip()
            if not link:
                continue
            title = str(hit.get("title") or "")
            source = str(hit.get("source") or "")
            snip = str(hit.get("snippet") or hit.get("description") or "")
            _add_snippet(title, source, link, snip or title, kind_s="search_hit")
            _absorb(extract_embedded_receipts_from_html(link, base_url=link, article_title=title, publisher=source))

            if fetched_articles >= max_articles:
                continue
            low_link = link.lower()
            if any(
                dom in low_link
                for dom in (
                    "x.com/",
                    "twitter.com/",
                    "tiktok.com/",
                    "instagram.com/",
                    "facebook.com/",
                    "fb.watch/",
                    "kick.com/",
                    "youtube.com/",
                    "youtu.be/",
                )
            ):
                continue
            final_url, html_txt = fetcher(link)
            resolved_host = urllib.parse.urlparse(final_url or link).netloc.lower()
            if resolved_host == "news.google.com":
                continue
            if final_url:
                _absorb(extract_embedded_receipts_from_html(final_url, base_url=final_url, article_title=title, publisher=source))
            if not html_txt:
                continue
            fetched_articles += 1
            pub_host = resolved_host.replace("www.", "")
            m_desc = re.search(
                r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\']([^"\']+)["\']',
                html_txt,
                re.I,
            )
            desc_txt = html_lib.unescape(m_desc.group(1)) if m_desc else ""
            if desc_txt:
                _add_snippet(title, source or pub_host, final_url or link, desc_txt, kind_s="article_meta")
            _absorb(
                extract_embedded_receipts_from_html(
                    html_txt,
                    base_url=final_url or link,
                    article_title=title,
                    publisher=source or pub_host,
                )
            )

    _scan_hits(raw_hits)
    print(
        f"[web_src_dbg] q={wp_q!r} wp_tw={len((wp_res or {}).get('tweet_urls') or [])} "
        f"wp_vid={len((wp_res or {}).get('video_urls') or [])} ddg={len(social_hits or [])} "
        f"bing={len(bing_hits or [])} total_tw={len(agg_tweets)} total_vid={len(agg_videos)} total_ph={len(agg_photos)}",
        flush=True,
    )

    if len(agg_photos) < 3 and grounded_fn is None and lbl_title:
        extra_hits = fetch_gemini_grounded_urls(f"{lbl_title} South Africa artist photo", claim, api_key=api_key, limit=6)
        _scan_hits(extra_hits or [])

    if (grounded_fn is None or rss_fn is None) and not any(p.get("is_wikipedia") for p in agg_photos):
        lbl_clean = lbl_title or re.sub(r"\s+", " ", str(req.get("display_label") or "")).strip().title()
        if not is_ambiguous_sa_nickname_query(lbl_clean or query):
            alt_q = raw_alt_q
            srch_q = raw_srch_q
            wiki_queries: list[str] = []
            seen_wq: set[str] = set()
            extra_wqs = (f"{lbl_clean} amapiano", f"{lbl_clean} South Africa") if lbl_clean else ()
            for raw_wq in (query, lbl_clean, *extra_wqs, alt_q, srch_q):
                for cand_wq in (
                    raw_wq,
                    re.sub(
                        r"\b(?:dj|south\s+africa|producer|artist|influencer|official|trailer|screenshot)\b",
                        " ",
                        raw_wq,
                        flags=re.I,
                    ),
                ):
                    c_norm = re.sub(r"\s+", " ", str(cand_wq or "")).strip()
                    if len(c_norm) >= 3 and c_norm.casefold() not in seen_wq and not is_ambiguous_sa_nickname_query(c_norm):
                        seen_wq.add(c_norm.casefold())
                        wiki_queries.append(c_norm)
            wiki_added = 0
            for wq in wiki_queries:
                if wiki_added >= 4:
                    break
                wiki_rows = [
                    {**row, "is_wikipedia": True, "meta_priority": False}
                    for row in search_wikipedia_entity_photos(wq, max_items=3)
                    if (not lbl_clean or _wp_post_matches_entity(str(row.get("article_title") or ""), lbl_clean))
                    and _wikipedia_candidate_matches_context(
                        str(row.get("article_title") or ""),
                        str(row.get("extract") or ""),
                        wq,
                        expected_entity=lbl_clean,
                        context_text=f"{claim} {req.get('topic_anchor') or ''} {show_ctx}",
                    )
                ]
                wiki_added += len(wiki_rows)
                _absorb({"photo_urls": wiki_rows})

    return {
        "video_urls": agg_videos,
        "tweet_urls": agg_tweets,
        "photo_urls": agg_photos,
        "news_snippets": agg_snippets[:10],
    }


def _verify_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "verified_match": {"type": "BOOLEAN"},
            "topic_relevant": {"type": "BOOLEAN"},
            "is_generic_stock": {"type": "BOOLEAN"},
            "detected_subject": {"type": "STRING"},
            "confidence": {"type": "NUMBER"},
            "reason": {"type": "STRING"},
        },
        "required": ["verified_match", "confidence", "reason"],
    }


def _verify_photo_receipt(
    img_path: Path,
    req: dict[str, Any],
    photo_meta: dict[str, Any],
    *,
    api_key: str = "",
) -> dict[str, Any]:
    prompt = (
        "STRICT VISUAL PHOTO EXHIBIT PROOF GATE.\n"
        f"Card Display Label: {req.get('display_label', '')}\n"
        f"Referenced claim: {req.get('claim_summary', '')}\n"
        f"Verification question: {req.get('verification_question', '')}\n"
        f"Article / caption context: {photo_meta.get('article_title', '')} | {photo_meta.get('alt', '')}\n\n"
        "Set verified_match=true and confidence>=0.88 ONLY if this image is a clear, real photographic exhibit or official branding/artwork "
        "unmistakably depicting the exact person, gender/role, game, artist, show, house/property, venue, car, or incident requested in Card Display Label and Verification question.\n"
        "Accept clean authentic live performance, interview, studio, event, lifestyle, or portrait photographs of the named South African public figure. "
        + (
            "IMPORTANT HUMAN PORTRAIT RULE: Because Card Display Label is a named human public figure, a clean, unwatermarked single-subject studio, portrait, event, interview, or lifestyle photograph unmistakably showing THAT exact named person IS a valid match (set verified_match=true, confidence>=0.90) even when the photo itself does not literally depict the legal letter, lawsuit, quote, or specific incident described in Verification question. "
            "CRITICAL OVERRIDE — YOUTUBE THUMBNAIL & HEADLINE BANNER RULE: If the image is a YouTube video thumbnail or graphic bearing big embedded episode numbers (e.g. 'EPISODE 806'), podcast banner text, or a headline about a DIFFERENT topic unrelated to Referenced claim (e.g. 'SA ASYLUM CRISIS' on an extortion episode), STRICTLY REJECT it (set verified_match=false, topic_relevant=false, confidence<=0.10).\n"
            if req.get("is_person") is not False
            else ""
        )
        + "STRICT PERSON IDENTITY & GENDER CHECK: If Card Display Label is a named person (e.g., 'EDDIE MURPHY', 'SFISO NDLOVU', 'NOTA BALOYI', 'L-TIDO', 'DON DESIGN', 'SOMIZI'), verify BOTH the exact famous person AND their gender/known public identity. NEVER accept a random unidentified man in a suit/tie, lookalike, or someone who merely shares a surname (set verified_match=false, topic_relevant=false, confidence<=0.15, detected_subject='unknown').\n"
        "STRICT SA-ONLY & PODCAST/SHOW ENTITY RULE: NEVER accept foreign non-South-African namesakes (e.g., Jamaican dancehall musician Shabba Ranks for SA 'Shabba'; 'Prince Kaybee' for 'Prince Akeem'), politicians, researchers, or WIPO/global conference photos for a South African topic. If Card Display Label is a podcast, show, or brand (e.g., 'MUSIC PULSE', 'READ THE ROOM', 'PODCAST AND CHILL'), REJECT random single-person portraits or foreign musicians — accept ONLY unmistakable show branding, logo, studio banner, or the exact named SA host/show. Also STRICTLY REJECT official music video stills or TV soap-opera stills unless explicitly requested.\n"
        "NON-PERSON ENTITY RULE: If Card Display Label or Verification question refers to a video game, software/app, console, brand, car, movie/TV show, or institution (e.g., GTA 6, PS5, NSFAS, Apple), STRICTLY REJECT any photo showing random human selfies, podcast hosts, bloggers, influencers, or tabloid side-by-side headshots — accept ONLY official box art, official trailer/gameplay stills, or unmistakable official logos/buildings.\n"
        "STRICTLY REJECT any split-screen comparison graphic, side-by-side celebrity/meme collage, or tabloid thumbnail bearing a news-site corner badge (such as a green 'BRIEFLY' badge, 'SAVANNA', or viral blog banner). Accept ONLY a clean, unwatermarked single-subject photograph or official media artwork.\n"
        "STRICTLY REJECT generic stock photos (set is_generic_stock=true, verified_match=false, confidence<=0.15) including anonymous hands holding credit/debit cards, stock protest/crowd/placard photos, generic office laptops, abstract icons, or unrelated crowd/lifestyle stock photos.\n"
        "If the request asks for a boyfriend/man/male partner (e.g., 'Cyan Boujee's boyfriend'), REJECT photos showing only women or a group of unrelated people.\n"
        "REJECT split-screen reaction collages, YouTube thumbnail collages, random lifestyle/news author portraits, low-authority unrelated blog graphics, website logos, heavy text watermarks, blurry low-res thumbnails, or images with baked-in black/white/blurred letterbox or pillarbox bars."
    )
    for cand_model in ("gemini-3.1-pro-preview", GEMINI_MODEL):
        parsed_v = _extract_gemini_json(
            _gemini_call(
                [_inline_image_part(img_path), {"text": prompt}],
                schema=_verify_schema(),
                api_key=api_key,
                thinking_level="LOW",
                model_name=cand_model,
            )
        )
        if parsed_v:
            return parsed_v
    return {}


def _crop_photo_16x9_face_safe(im: Image.Image) -> Image.Image:
    """Crop any image to 16:9 while preserving >=18% top headroom above detected faces."""
    rgb = im.convert("RGB")
    iw, ih = rgb.size
    if iw < 64 or ih < 64:
        return rgb
    target_r = 16.0 / 9.0
    cur_r = float(iw) / float(ih)
    if abs(cur_r - target_r) < 0.04:
        return rgb
    if cur_r > target_r:
        ch = ih - (ih % 2)
        cw = min(iw, int(round(ch * target_r)) // 2 * 2)
    else:
        cw = iw - (iw % 2)
        ch = min(ih, int(round(cw / target_r)) // 2 * 2)
    if cw < 32 or ch < 32:
        return rgb

    dets: list[Any] = []
    try:
        from klippingsa_thumbnail import _detect_all
        dets = _detect_all(rgb, (0.0, 0.0, 1.0, 1.0)) or []
    except Exception:
        dets = []

    if dets:
        min_fy = min(float(b[1]) for b, _ in dets)
        max_fh = max(float(b[3]) for b, _ in dets)
        avg_cx = sum(float(b[0]) + float(b[2]) * 0.5 for b, _ in dets) / len(dets)
        x0 = max(0, min(iw - cw, int(round(avg_cx * iw - cw * 0.5))))
        y0 = max(0, min(ih - ch, int(round((min_fy - 0.55 * max_fh) * ih))))
    else:
        x0 = max(0, (iw - cw) // 2)
        y0 = max(0, min(ih - ch, int(round((ih - ch) * 0.12))))
    return rgb.crop((x0, y0, x0 + cw, y0 + ch))


def encode_photo_receipt_clip(
    img_path: Path,
    out_mp4: Path,
    *,
    duration_s: float = 4.6,
    fps: int = 25,
    border_hex: str = "#D4AF37",
) -> Path | None:
    """Encode a verified online photo into a full-bleed 1280x720 movie-tinted Ken Burns flashback MP4."""
    del border_hex
    src = Path(img_path)
    if not src.is_file():
        return None
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    norm_png = out_mp4.with_suffix(".norm.png")
    try:
        with Image.open(src) as im:
            _crop_photo_16x9_face_safe(im).save(norm_png, "PNG")
    except Exception:
        return None

    dur = max(3.0, min(6.2, float(duration_s or 4.6)))
    frames = max(75, int(round(dur * max(15, int(fps or 25)))))
    vf = (
        f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        f"zoompan=z='1+0.08*on/{frames}':x='clip(iw/2-(iw/zoom/2)+((on/{frames})-0.5)*iw*0.03,0,iw-iw/zoom)':y='(ih-(ih/zoom))*0.22':"
        f"d={frames}:s=1280x720:fps={int(fps)},"
        f"eq=saturation=0.40:contrast=1.12:brightness=-0.03,"
        f"colorbalance=rs=0.10:gs=0.03:bs=-0.10:rm=0.06:bm=-0.06,"
        f"vignette=PI/3.8,"
        f"fade=t=in:st=0:d=0.22:color=0xFFF3D6,"
        f"fade=t=out:st={max(0.4, dur - 0.22):.2f}:d=0.20:color=black,"
        f"setsar=1"
    )
    try:
        res = subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(norm_png),
                "-vf", vf,
                "-t", f"{dur:.2f}",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        return out_mp4 if res.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 4096 else None
    finally:
        norm_png.unlink(missing_ok=True)


def _fetch_photo_default(url: str, out_path: Path) -> Path | None:
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            data = resp.read(5_000_000)
        if len(data) < 6000:
            return None
        out_path.write_bytes(data)
        return out_path
    except Exception:
        return None


def build_verified_photo_receipt(
    req: dict[str, Any],
    photo_candidates: list[dict[str, Any]],
    *,
    work_dir: Path,
    api_key: str = "",
    fetch_image_fn: Callable[[str, Path], Path | None] | None = None,
    verify_photo_fn: Callable[[Path, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    badge_fn: Callable[[str, str, Path], Path] | None = None,
    min_confidence: float = 0.88,
    main_frame_hashes: list[int] | None = None,
) -> dict[str, Any] | None:
    """Download, visually verify, and Ken-Burns-encode an online photo exhibit."""
    fetcher = fetch_image_fn or _fetch_photo_default
    verifier = verify_photo_fn or (
        lambda p, r, meta: _verify_photo_receipt(p, r, meta, api_key=api_key)
    )
    if badge_fn is None:
        from klippingsa_receipts_engine import render_receipt_badge_png as badge_fn

    base_dir = Path(work_dir) / "receipts"
    base_dir.mkdir(parents=True, exist_ok=True)
    _TABLOID_COLLAGE_HOSTS = ("briefly.co.za", "savannanews.com", "zalebs.com")
    ordered_photos = sorted(
        photo_candidates or [],
        key=lambda c: (
            2 if c.get("is_yt_thumb") else (1 if any(h in str(c.get("url") or "").lower() for h in _TABLOID_COLLAGE_HOSTS) else 0),
            1 if (c.get("is_wikipedia") or "wikipedia.org" in str(c.get("url") or "").lower() or "wikimedia.org" in str(c.get("url") or "").lower()) else 0,
            0 if c.get("meta_priority") else 1,
        ),
    )
    name_toks = [t for t in re.findall(r"[a-z]+", str(req.get("display_label") or "").casefold()) if len(t) >= 3]
    lbl_low_req = re.sub(r"\s+", " ", str(req.get("display_label") or "")).strip().casefold()
    claim_low_req = str(req.get("claim_summary") or "").casefold()
    _FILENAME_GUARD_NAMES = frozenset({
        "nota", "macg", "somizi", "cassper", "blxckie", "bonang", "penuel",
        "lasizwe", "sjava", "kabza", "maphorisa", "mawhoo", "shebeshxt",
    })
    for idx, cand in enumerate(ordered_photos[:10]):
        url = str(cand.get("url") or "").strip()
        stem_toks = re.findall(r"[a-z]+", Path(urllib.parse.urlparse(url).path).stem.casefold())
        if any(
            st in _FILENAME_GUARD_NAMES
            and st not in lbl_low_req
            and st not in claim_low_req
            for st in stem_toks
        ):
            continue
        if req.get("is_person") and len(name_toks) >= 2:
            cand_meta_low = f"{cand.get('article_title', '')} {cand.get('alt', '')}".casefold()
            if re.search(rf"\b{re.escape(name_toks[-1])}\b", cand_meta_low) and not re.search(
                rf"\b{re.escape(name_toks[0])}\b", cand_meta_low
            ):
                continue
        req_blob_pre = f"{req.get('claim_summary', '')} {req.get('display_label', '')} {req.get('verification_question', '')}".casefold()
        if cand.get("extract") or cand.get("is_wikipedia"):
            if not _wikipedia_candidate_matches_context(
                str(cand.get("article_title") or ""),
                str(cand.get("extract") or ""),
                str(req.get("search_query") or ""),
                expected_entity=str(req.get("display_label") or ""),
                context_text=req_blob_pre,
            ):
                continue
        if _STOCK_PROTEST_RE.search(f"{url} {cand.get('article_title', '')} {cand.get('alt', '')}") and not _STOCK_PROTEST_RE.search(req_blob_pre):
            continue
        url_low = url.casefold()
        is_yt_thumb_cand = bool(
            cand.get("is_yt_thumb")
            or any(h in url_low for h in ("i.ytimg.com/vi/", "img.youtube.com/vi/"))
        )
        if is_yt_thumb_cand:
            yt_meta_low = f"{cand.get('article_title', '')} {cand.get('alt', '')}".casefold()
            claim_stop = frozenset({
                "this", "that", "with", "from", "what", "when", "where", "which", "about",
                "podcast", "chill", "macg", "south", "africa", "mzansi", "episode", "show",
                "video", "clip", "story", "drama", "live", "update", "news", "discussion",
            })
            ent_toks_yt = {t for t in re.findall(r"[a-z0-9]{3,}", lbl_low_req) if t not in claim_stop}
            topic_toks_yt = {
                t for t in re.findall(r"[a-z0-9]{4,}", f"{claim_low_req} {req.get('topic_anchor', '')}".casefold())
                if t not in claim_stop and t not in ent_toks_yt
            }
            if re.search(r"\bepisode\s+\d+\b|\bep\.?\s*\d+\b", yt_meta_low):
                has_topic_overlap = bool(topic_toks_yt) and any(
                    re.search(rf"\b{re.escape(tk[:5] if len(tk) >= 6 else tk)}", yt_meta_low) for tk in topic_toks_yt
                )
                if not has_topic_overlap:
                    continue
            elif topic_toks_yt and not any(
                re.search(rf"\b{re.escape(tk[:5] if len(tk) >= 6 else tk)}", yt_meta_low) for tk in topic_toks_yt
            ):
                continue
        raw_p = fetcher(url, base_dir / f"photo_raw_{abs(hash(url)) & 0xFFFF:04x}_{idx}.jpg")
        if raw_p is None or not Path(raw_p).is_file():
            continue
        try:
            with Image.open(raw_p) as im:
                pw, ph = im.size
        except Exception:
            continue
        if min(pw, ph) < 260:
            continue
        ratio = float(pw) / float(max(1, ph))
        if not (0.50 <= ratio <= 2.60):
            continue
        if main_frame_hashes:
            from klippingsa_receipts_engine import is_perceptually_duplicate_media

            if is_perceptually_duplicate_media(Path(raw_p), main_frame_hashes):
                continue

        verdict = verifier(Path(raw_p), req, cand) or {}
        is_match = (
            bool(verdict.get("verified_match", False))
            and verdict.get("topic_relevant") is not False
            and verdict.get("is_generic_stock") is not True
        )
        try:
            conf = float(verdict.get("confidence", 0.0) or 0.0)
        except Exception:
            conf = 0.0
        reason_str = str(verdict.get("reason") or "")
        reason_low = reason_str.casefold()
        det_subj_low = re.sub(r"\s+", " ", str(verdict.get("detected_subject") or "")).strip().casefold()
        lbl_low = re.sub(r"\s+", " ", str(req.get("display_label") or "")).strip().casefold()
        req_blob = f"{req.get('claim_summary', '')} {req.get('display_label', '')} {req.get('verification_question', '')}".casefold()
        if is_match and det_subj_low and det_subj_low not in {"unknown", "none", "n/a"}:
            lbl_toks_ds = [t for t in re.findall(r"[a-z0-9]{3,}", lbl_low) if t not in _GENERIC_NAME_PREFIXES]
            if lbl_toks_ds and not any(re.search(rf"\b{re.escape(t)}\b", det_subj_low) for t in lbl_toks_ds):
                is_match = False
        if is_match and _STOCK_PROTEST_RE.search(reason_low) and not _STOCK_PROTEST_RE.search(req_blob):
            is_match = False
        if is_match and _FOREIGN_NAMESAKE_RE.search(reason_low) and not _FOREIGN_NAMESAKE_RE.search(req_blob):
            is_match = False
        if is_match and lbl_low and reason_low:
            lbl_toks = [re.escape(t) for t in re.findall(r"[a-z0-9]+", lbl_low) if len(t) >= 3]
            tok_alt = "|".join([re.escape(lbl_low)] + lbl_toks)
            if re.search(
                rf"\bnot\s+(?:the\s+|rapper\s+|dj\s+|artist\s+|producer\s+)?(?:{tok_alt})\b",
                reason_low,
            ):
                is_match = False
        _OFFDOMAIN_PAT = (
            r"\b(rugby|cricket|boer\s+war|catholic|priest|parliament|springboks?|football\s+coach|"
            r"nigerian|kenyan|ghanaian|ugandan|american\s+researcher|wipo|soap\s+opera|"
            r"television\s+drama|tv\s+drama|e\.?tv|isitha|official\s+music\s+video|music\s+video)\b"
        )
        cand_art_low = str(cand.get("article_title") or "").casefold()
        if is_match and reason_low:
            m_off = re.search(_OFFDOMAIN_PAT, reason_low)
            if m_off and m_off.group(1) not in req_blob:
                is_match = False
            elif req.get("is_person") and re.search(r"\b(?:actress|female\s+actress|late\s+south\s+african\s+actress)\b", reason_low) and "actress" not in req_blob:
                is_match = False
        if is_match and cand_art_low:
            m_art = re.search(r"\b(?:official\s+music\s+video|music\s+video|isitha|e\.?tv)\b", cand_art_low)
            if m_art and m_art.group(0) not in req_blob:
                is_match = False
        is_show_req = (not req.get("is_person")) or bool(re.search(r"\b(?:podcast|show|network|channel)\b", req_blob))
        if is_match and is_show_req and reason_low and lbl_low:
            if re.search(r"\b(?:musician|producer|singer|rapper|portrait)\b", reason_low) and lbl_low not in reason_low:
                is_match = False
        print(
            f"[photo_dbg] label={req.get('display_label')!r} idx={idx} match={is_match} "
            f"conf={conf:.2f} url={url[:70]!r} reason={_clean_text(reason_str, 60)!r}",
            flush=True,
        )
        if not (is_match and conf >= min_confidence):
            continue

        dur_s = max(3.5, min(6.2, float(req.get("duration_s", 4.6) or 4.6)))
        clip_out = base_dir / f"photo_pip_{abs(hash(url)) & 0xFFFFFFFF:08x}.mp4"
        encoded = encode_photo_receipt_clip(Path(raw_p), clip_out, duration_s=dur_s)
        if encoded is None:
            continue
        src_pub = _clean_text(cand.get("publisher") or "WEB REPORT", 40)
        from klippingsa_receipts_engine import _clean_badge_sublabel
        context_sub = _clean_badge_sublabel(req, src_pub)
        badge_path = badge_fn(str(req.get("display_label") or "EXHIBIT"), context_sub, work_dir)
        return {
            "trigger_time_s": float(req["trigger_time_s"]),
            "duration_s": dur_s,
            "clip_path": str(encoded),
            "badge_path": str(badge_path),
            "raw_photo_path": str(raw_p),
            "source_url": url,
            "display_label": str(req.get("display_label") or "EXHIBIT"),
            "is_person": bool(req.get("is_person", False)),
            "source_video_id": "",
            "source_title": _clean_text(cand.get("article_title") or src_pub, 80),
            "source_channel": src_pub,
            "confidence": round(conf, 3),
            "reason": _clean_text(verdict.get("reason", ""), 140),
            "media_type": "photo_ken_burns",
            "verified_match": True,
        }
    return None


def _format_tweet_date(raw_date: str) -> str:
    txt = str(raw_date or "").strip()
    if not txt:
        return ""
    try:
        dt_obj = email.utils.parsedate_to_datetime(txt)
        return f"{dt_obj.strftime('%b')} {dt_obj.day}, {dt_obj.year}"
    except Exception:
        return _clean_text(txt, 28)


def fetch_twitter_oembed(tweet_url: str) -> dict[str, Any] | None:
    """Fetch public X/Twitter post metadata, metrics & media via FxTwitter, CDN Syndication, or oEmbed."""
    if not tweet_url:
        return None
    m_url = _TWEET_URL_RE.search(tweet_url)
    if not m_url:
        return None
    url_user, status_id = m_url.group(1), m_url.group(2)

    fx_endpoint = f"https://api.fxtwitter.com/{url_user}/status/{status_id}"
    try:
        fx_req = urllib.request.Request(fx_endpoint, headers={"User-Agent": _BROWSER_UA})
        with urllib.request.urlopen(fx_req, timeout=10.0) as resp:
            fx_data = json.loads(resp.read(400_000).decode("utf-8", errors="ignore"))
        tw = fx_data.get("tweet") or {}
        tweet_text = re.sub(r"\s+", " ", str(tw.get("text") or "")).strip()
        if len(tweet_text) >= 10 and not _UNSAFE_COMMENT_RE.search(tweet_text):
            author = tw.get("author") or {}
            author_name = _clean_text(author.get("name") or url_user or "X User", 36)
            screen_name = str(author.get("screen_name") or url_user).lstrip("@")
            handle = f"@{screen_name}" if screen_name else "@user"
            media = tw.get("media") or {}
            videos = media.get("videos") or []
            video_url = ""
            video_duration = 0.0
            thumbnail_url = ""
            if isinstance(videos, list) and videos:
                v0 = videos[0] if isinstance(videos[0], dict) else {}
                fmts = [f for f in (v0.get("formats") or []) if isinstance(f, dict) and f.get("url") and ".mp4" in str(f.get("url")).lower()]
                if fmts:
                    chosen_f = next((f for f in fmts if "mp4" in str(f.get("container") or "mp4").lower()), fmts[0])
                    video_url = str(chosen_f.get("url") or "")
                if not video_url:
                    video_url = str(v0.get("url") or "").strip()
                try:
                    video_duration = float(v0.get("duration") or 0.0)
                except Exception:
                    video_duration = 0.0
                thumbnail_url = str(v0.get("thumbnail_url") or "").strip()
            photo_urls = [
                str(p.get("url") or "").strip()
                for p in (media.get("photos") or [])
                if isinstance(p, dict) and str(p.get("url") or "").strip()
            ]
            return {
                "url": f"https://x.com/{screen_name}/status/{status_id}",
                "platform": "X / TWITTER",
                "author_name": author_name,
                "handle": handle,
                "text": tweet_text,
                "date": _format_tweet_date(str(tw.get("created_at") or "")),
                "likes": int(tw.get("likes") or 0),
                "retweets": int(tw.get("retweets") or 0),
                "video_url": video_url,
                "video_duration": video_duration,
                "photo_urls": photo_urls,
                "thumbnail_url": thumbnail_url,
            }
    except Exception:
        pass

    # Fallback 2: Twitter CDN Syndication JSON endpoint ($0, no auth)
    syn_endpoint = f"https://cdn.syndication.twimg.com/tweet-result?id={status_id}&lang=en&token=0"
    try:
        syn_req = urllib.request.Request(syn_endpoint, headers={"User-Agent": _BROWSER_UA})
        with urllib.request.urlopen(syn_req, timeout=10.0) as resp:
            syn_data = json.loads(resp.read(400_000).decode("utf-8", errors="ignore"))
        tweet_text = re.sub(r"\s+", " ", str(syn_data.get("text") or "")).strip()
        if len(tweet_text) >= 10 and not _UNSAFE_COMMENT_RE.search(tweet_text):
            user_obj = syn_data.get("user") or {}
            screen_name = str(user_obj.get("screen_name") or url_user).lstrip("@")
            author_name = _clean_text(user_obj.get("name") or screen_name or "X User", 36)
            photo_urls = [
                str(ph.get("url") or "").strip()
                for ph in (syn_data.get("photos") or [])
                if isinstance(ph, dict) and str(ph.get("url") or "").strip()
            ]
            return {
                "url": f"https://x.com/{screen_name}/status/{status_id}",
                "platform": "X / TWITTER",
                "author_name": author_name,
                "handle": f"@{screen_name}" if screen_name else "@user",
                "text": tweet_text,
                "date": _format_tweet_date(str(syn_data.get("created_at") or "")),
                "likes": int(syn_data.get("favorite_count") or 0),
                "retweets": int(syn_data.get("conversation_count") or 0),
                "video_url": "",
                "video_duration": 0.0,
                "photo_urls": photo_urls,
                "thumbnail_url": "",
            }
    except Exception:
        pass

    endpoint = "https://publish.twitter.com/oembed?url=" + urllib.parse.quote_plus(tweet_url) + "&omit_script=true"
    req = urllib.request.Request(endpoint, headers={"User-Agent": _BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

    html_snip = str(data.get("html") or "")
    soup = BeautifulSoup(html_snip, "html.parser")
    p_tag = soup.find("p")
    tweet_text = re.sub(r"\s+", " ", p_tag.get_text(" ", strip=True) if p_tag else "").strip()
    if len(tweet_text) < 10 or _UNSAFE_COMMENT_RE.search(tweet_text):
        return None
    author_name = _clean_text(data.get("author_name") or "X User", 36)
    author_url = str(data.get("author_url") or "")
    m_handle = re.search(r"/(?:x|twitter)\.com/([A-Za-z0-9_]+)", author_url, re.I) or m_url
    handle = f"@{m_handle.group(1)}" if m_handle else "@user"
    links = soup.find_all("a")
    date_txt = _clean_text(links[-1].get_text(strip=True), 32) if links else ""
    return {
        "url": tweet_url,
        "platform": "X / TWITTER",
        "author_name": author_name,
        "handle": handle,
        "text": tweet_text,
        "date": date_txt,
        "likes": 0,
        "retweets": 0,
        "video_url": "",
        "video_duration": 0.0,
        "photo_urls": [],
        "thumbnail_url": "",
    }


def fetch_social_post_metadata(post_url: str) -> dict[str, Any] | None:
    """Resolve X/Twitter, TikTok, Instagram, or Facebook post quote metadata using $0 public endpoints."""
    url = str(post_url or "").strip()
    if not url:
        return None
    if _TWEET_URL_RE.search(url):
        return fetch_twitter_oembed(url)
    if _TIKTOK_URL_RE.search(url):
        ep = "https://www.tiktok.com/oembed?url=" + urllib.parse.quote_plus(url)
        try:
            req = urllib.request.Request(ep, headers={"User-Agent": _BROWSER_UA})
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                data = json.loads(resp.read(300_000).decode("utf-8", errors="ignore"))
            title_txt = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()
            if len(title_txt) >= 10 and not _UNSAFE_COMMENT_RE.search(title_txt):
                author_name = _clean_text(data.get("author_name") or "TikTok Creator", 36)
                author_u = str(data.get("author_url") or "")
                m_h = re.search(r"/@([A-Za-z0-9_.-]+)", author_u or url)
                handle = f"@{m_h.group(1)}" if m_h else "@tiktok"
                return {
                    "url": url,
                    "platform": "TIKTOK",
                    "author_name": author_name,
                    "handle": handle,
                    "text": title_txt,
                    "date": "",
                    "likes": 0,
                    "retweets": 0,
                    "video_url": "",
                    "video_duration": 0.0,
                    "photo_urls": [],
                    "thumbnail_url": str(data.get("thumbnail_url") or "").strip(),
                }
        except Exception:
            return None
    if _INSTAGRAM_URL_RE.search(url) or _FACEBOOK_URL_RE.search(url):
        final_u, html_txt = _fetch_html_and_final_url(url, timeout_s=10.0)
        if not html_txt:
            return None
        soup = BeautifulSoup(html_txt, "html.parser")
        og_desc = ""
        og_title = ""
        for meta in soup.find_all("meta"):
            prop = str(meta.get("property") or meta.get("name") or "").lower()
            content = re.sub(r"\s+", " ", str(meta.get("content") or "")).strip()
            if prop == "og:description" and not og_desc:
                og_desc = content
            elif prop == "og:title" and not og_title:
                og_title = content
        text_body = og_desc or og_title
        if len(text_body) < 12 or _UNSAFE_COMMENT_RE.search(text_body):
            return None
        plat = "INSTAGRAM" if _INSTAGRAM_URL_RE.search(url) else "FACEBOOK"
        m_auth = re.match(r"^([^:|\-]{2,36})\s+(?:on\s+Instagram|posted)", og_title or og_desc, re.I)
        author_name = _clean_text(m_auth.group(1) if m_auth else (og_title.split("|", 1)[0] or plat.title()), 36)
        m_handle = re.search(r"@([A-Za-z0-9_.-]{2,30})", og_desc or og_title or "")
        handle = f"@{m_handle.group(1)}" if m_handle else (f"@{re.sub(r'[^a-z0-9_]+', '', author_name.lower())[:20]}" or "@creator")
        return {
            "url": final_u or url,
            "platform": plat,
            "author_name": author_name,
            "handle": handle,
            "text": text_body,
            "date": "",
            "likes": 0,
            "retweets": 0,
            "video_url": "",
            "video_duration": 0.0,
            "photo_urls": [],
            "thumbnail_url": "",
        }
    return None


def verify_tweet_receipt(
    tweet_obj: dict[str, Any],
    req: dict[str, Any],
    *,
    api_key: str = "",
) -> dict[str, Any]:
    plat_lbl = str(tweet_obj.get("platform") or "X / TWITTER")
    prompt = (
        "STRICT SOCIAL POST QUOTE PROOF GATE.\n"
        f"Platform: {plat_lbl}\n"
        f"Subject / Topic: {req.get('display_label', '')} | Claim: {req.get('claim_summary', '')}\n"
        f"Verification question: {req.get('verification_question', '')}\n"
        f"Post Author: {tweet_obj.get('author_name', '')} ({tweet_obj.get('handle', '')})\n"
        f"Post Text: {tweet_obj.get('text', '')}\n\n"
        f"Set verified_match=true and confidence>=0.80 if this real {plat_lbl} post directly quotes, "
        "reacts to, exposes, documents, or discusses the named South African public figure/story "
        "(e.g. display_label in SA entertainment, music, or podcast news).\n"
        "Strictly reject unrelated topics, car ads/brands, crypto scams, spam hashtags, or off-topic posts "
        "(verified_match=false, confidence<0.40)."
    )
    return _extract_gemini_json(
        _gemini_call([{"text": prompt}], schema=_verify_schema(), api_key=api_key, thinking_level="LOW")
    )


def _social_platform_style(platform: str) -> tuple[str, str, tuple[int, int, int, int], str]:
    p = str(platform or "X / TWITTER").upper()
    if "TIKTOK" in p:
        return "TIKTOK", "TT", (37, 244, 238, 255), "TikTok"
    if "INSTAGRAM" in p or p == "IG":
        return "INSTAGRAM", "IG", (225, 48, 108, 255), "Instagram"
    if "FACEBOOK" in p or p == "FB":
        return "FACEBOOK", "FB", (24, 119, 242, 255), "Facebook"
    return "X / TWITTER", "X", (56, 189, 248, 255), "X"


def render_tweet_receipt_card_png(
    tweet_obj: dict[str, Any],
    *,
    label: str = "VERIFIED POST",
    out_path: Path,
) -> Path:
    """Render an authentic dark-mode broadcast X / TikTok / Instagram / Facebook post card RGBA PNG (never prints 'RECEIPT')."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    w, pad = 680, 18
    plat_raw = str(tweet_obj.get("platform") or "X / TWITTER")
    plat_name, plat_glyph, accent, plat_short = _social_platform_style(plat_raw)
    author_name = _clean_text(tweet_obj.get("author_name") or f"{plat_short} Post", 32)
    handle = _clean_text(tweet_obj.get("handle") or "@creator", 28)
    if not handle.startswith("@"):
        handle = f"@{handle}"
    date_str = _clean_text(tweet_obj.get("date") or "", 28)
    try:
        likes = int(tweet_obj.get("likes") or 0)
    except Exception:
        likes = 0
    try:
        retweets = int(tweet_obj.get("retweets") or 0)
    except Exception:
        retweets = 0
    text_body = _strip_unsupported_emoji(_clean_text(tweet_obj.get("text") or "", 240))
    clean_tag = re.sub(r"\b(?:tweet\s+)?receipt\b", "", str(label or ""), flags=re.I).strip(" •-:")
    tag_str = _strip_unsupported_emoji(_clean_text(clean_tag.upper() if clean_tag else "LIVE POST", 24))

    tmp_img = Image.new("RGBA", (w, 10), (0, 0, 0, 0))
    tmp_draw = ImageDraw.Draw(tmp_img)
    f_badge = _load_font(15, bold=True)
    f_name = _load_font(23, bold=True)
    f_sub = _load_font(17, bold=False)
    f_body = _load_font(26, bold=True)
    text_lines = _wrap_text_lines(tmp_draw, f"“{text_body}”", f_body, w - 2 * pad - 64, max_lines=5)
    line_step = 34
    body_h = max(44, len(text_lines) * line_step)

    footer_parts = [f"Posted on {plat_short} • {date_str}" if date_str else f"Posted on {plat_short}"]
    if likes > 0:
        footer_parts.append(f"{_format_likes(likes)} likes")
    if retweets > 0:
        footer_parts.append(f"{_format_likes(retweets)} reposts")
    footer_str = "   •   ".join(footer_parts)
    h = 128 + body_h + 44 + 2 * pad

    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(
        w, h, pad, 20, border_rgba=(accent[0], accent[1], accent[2], 210)
    )
    draw = ImageDraw.Draw(canvas)

    # Top row: circular avatar monogram + bold display name + verified badge + handle + top-right platform badge
    av_x, av_y, av_d = x0 + 24, y0 + 20, 52
    draw.ellipse(
        [av_x, av_y, av_x + av_d, av_y + av_d],
        fill=(24, 34, 52, 255),
        outline=accent,
        width=3,
    )
    initials = "".join(part[0].upper() for part in re.findall(r"[A-Za-z0-9]+", author_name)[:2]) or plat_glyph[0]
    draw.text((av_x + av_d // 2, av_y + av_d // 2), initials, font=_load_font(20, bold=True), fill=accent, anchor="mm")

    tx_name = av_x + av_d + 14
    draw.text((tx_name, av_y + 4), author_name, font=f_name, fill=(248, 250, 252, 255))
    name_w = int(draw.textlength(author_name, font=f_name))
    chk_cx, chk_cy = min(x1 - 120, tx_name + name_w + 15), av_y + 17
    draw.ellipse([chk_cx - 9, chk_cy - 9, chk_cx + 9, chk_cy + 9], fill=accent)
    draw.line(
        [(chk_cx - 4, chk_cy), (chk_cx - 1, chk_cy + 3), (chk_cx + 4, chk_cy - 3)],
        fill=(10, 14, 22, 255),
        width=2,
    )
    draw.text((tx_name, av_y + 32), handle, font=f_sub, fill=(148, 163, 184, 245))

    # Top-right platform pill (e.g., X / TIKTOK / IG / FB) + context tag pill
    badge_w = 42 if len(plat_glyph) == 1 else 52
    bx0, by0 = x1 - badge_w - 20, y0 + 20
    draw.rounded_rectangle([bx0, by0, bx0 + badge_w, by0 + 32], radius=10, fill=accent)
    draw.text((bx0 + badge_w // 2, by0 + 16), plat_glyph, font=_load_font(18, bold=True), fill=(10, 14, 22, 255), anchor="mm")

    tag_tw = int(draw.textlength(tag_str, font=f_badge))
    tag_x0 = max(tx_name + 160, bx0 - tag_tw - 28)
    if tag_x0 < bx0 - 40:
        draw.rounded_rectangle(
            [tag_x0, by0 + 4, bx0 - 8, by0 + 28],
            radius=8,
            fill=(26, 35, 52, 240),
            outline=(accent[0], accent[1], accent[2], 140),
            width=1,
        )
        draw.text(((tag_x0 + bx0 - 8) // 2, by0 + 16), tag_str, font=f_badge, fill=accent, anchor="mm")

    # Quoted post text
    y_cur = y0 + 96
    for ln in text_lines:
        draw.text((x0 + 26, y_cur), ln, font=f_body, fill=(255, 255, 255, 255))
        y_cur += line_step

    # Clean divider + engagement/date footer
    div_y = y_cur + 8
    draw.line([(x0 + 26, div_y), (x1 - 26, div_y)], fill=(255, 255, 255, 34), width=1)
    draw.text((x0 + 26, div_y + 12), footer_str, font=_load_font(16, bold=True), fill=(168, 182, 200, 240))
    canvas.save(out, "PNG")
    return out


def fetch_youtube_top_comments(yt: Any, source_video_id: str, *, max_results: int = 40) -> list[dict[str, Any]]:
    """Fetch top public YouTube comments (1 quota unit; gracefully returns [] if disabled)."""
    if yt is None or not source_video_id:
        return []
    try:
        resp = yt.commentThreads().list(
            part="snippet",
            videoId=source_video_id,
            order="relevance",
            maxResults=max(10, min(50, int(max_results))),
            textFormat="plainText",
        ).execute()
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for item in resp.get("items") or []:
        top = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
        raw_txt = re.sub(r"\s+", " ", str(top.get("textDisplay") or "")).strip()
        if not (18 <= len(raw_txt) <= 280):
            continue
        if _UNSAFE_COMMENT_RE.search(raw_txt):
            continue
        author = _clean_text(top.get("authorDisplayName") or "@viewer", 32)
        try:
            likes = int(top.get("likeCount") or 0)
        except Exception:
            likes = 0
        out.append({
            "platform": "YouTube",
            "author": author if author.startswith("@") else f"@{author.lstrip('@')}",
            "likes": likes,
            "text": raw_txt,
        })
    out.sort(key=lambda c: int(c.get("likes") or 0), reverse=True)
    return out[:30]


def _fan_contradiction_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "should_include_any": {"type": "BOOLEAN"},
            "selections": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "comment_index": {"type": "INTEGER"},
                        "supporting_comment_indices": {
                            "type": "ARRAY",
                            "items": {"type": "INTEGER"},
                        },
                        "trigger_time_s": {"type": "NUMBER"},
                        "contradiction_strength": {"type": "NUMBER"},
                        "badge_tag": {"type": "STRING"},
                        "short_excerpt": {"type": "STRING"},
                        "reason": {"type": "STRING"},
                    },
                    "required": [
                        "comment_index",
                        "supporting_comment_indices",
                        "trigger_time_s",
                        "contradiction_strength",
                        "badge_tag",
                        "short_excerpt",
                        "reason",
                    ],
                },
            },
        },
        "required": ["should_include_any", "selections"],
    }


def select_delicate_fan_contradictions(
    cut_words: list[dict[str, Any]],
    source_start: float,
    duration: float,
    comments: list[dict[str, Any]],
    *,
    source_meta: dict[str, Any] | None = None,
    api_key: str = "",
    min_strength: float = 0.92,
    max_cards: int = 1,
    min_gap_s: float = 75.0,
    gemini_fn: Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Delicate multi-comment consensus contradiction gate (defaults to [] on 80%+ of videos)."""
    if not comments or len(comments) < 2 or float(duration or 0.0) < 35.0:
        return []
    timeline = _word_timeline(cut_words, source_start)
    if not timeline:
        return []

    t_lines: list[str] = []
    bucket: list[str] = []
    bucket_t = timeline[0][0]
    for t, word in timeline:
        if (t - bucket_t) >= 3.0 and bucket:
            t_lines.append(f"{bucket_t:6.1f}s: {' '.join(bucket)}")
            bucket = []
            bucket_t = t
        bucket.append(word)
    if bucket:
        t_lines.append(f"{bucket_t:6.1f}s: {' '.join(bucket)}")

    c_lines = [
        f"[{i}] ({c.get('platform', 'YouTube')} | {c.get('author', '@fan')} | likes={int(c.get('likes') or 0)}): {c.get('text', '')}"
        for i, c in enumerate(comments[:30])
    ]
    meta = source_meta or {}
    prompt = (
        "SELECTIVE AUDIENCE REACTION & FACT-CHECK EDITOR.\n"
        f"Title: {_clean_text(meta.get('title', ''), 120)} | Source: {_clean_text(meta.get('channel_title', ''), 50)}\n"
        f"Duration: {float(duration):.1f}s\n\n"
        "RULES:\n"
        "- Return should_include_any=true when high-engagement viewer comments either (a) push back / fact-check / call out hypocrisy "
        "in the speaker's claim at trigger_time_s, OR (b) capture a razor-sharp viral audience reaction/consensus confirmed by >=2 comments.\n"
        "- Return should_include_any=false only when comments are pure spam, gibberish, or unrelated to the clip.\n"
        "- You MUST provide comment_index (0-based primary comment) AND at least 1 distinct agreeing comment index "
        "in supporting_comment_indices (len >= 1, meaning >=2 independent real commenters share the point).\n"
        "- NEVER pick hate speech, harassment, URLs, or off-topic spam.\n"
        "- Copy short_excerpt VERBATIM from comment_index (zero paraphrasing/inventing), rate contradiction_strength "
        "(0.0-1.0, >=0.82 for strong audience reactions / >=0.90 for direct fact-checks), and pick badge_tag from "
        "['FANS PUSH BACK', 'VIEWERS CHECK THIS', 'AUDIENCE FACT-CHECK', 'X REACTS', 'VIEWERS REACT', 'TOP COMMENT'].\n\n"
        "Timestamped Transcript:\n" + "\n".join(t_lines[:150]) + "\n\nReal Comments:\n" + "\n".join(c_lines)
    )
    if gemini_fn is not None:
        parsed = gemini_fn([{"text": prompt}], _fan_contradiction_schema()) or {}
    else:
        body = _gemini_call(
            [{"text": prompt}],
            schema=_fan_contradiction_schema(),
            api_key=api_key,
            thinking_level="MEDIUM",
            timeout_s=45.0,
        )
        parsed = _extract_gemini_json(body)

    if not parsed or not parsed.get("should_include_any"):
        return []

    yt_likes = [int(c.get("likes") or 0) for c in comments if str(c.get("platform") or "YouTube").lower() == "youtube"]
    max_yt_likes = max(yt_likes) if yt_likes else 0
    min_yt_likes = 10 if max_yt_likes >= 25 else 3

    selected: list[dict[str, Any]] = []
    seen_indices: set[int] = set()
    max_t = max(12.0, float(duration) - 8.0)

    for row in parsed.get("selections") or []:
        if len(selected) >= max_cards:
            break
        try:
            c_idx = int(row.get("comment_index"))
            trig_t = float(row.get("trigger_time_s"))
            strength = float(row.get("contradiction_strength", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        if not (0 <= c_idx < len(comments)) or c_idx in seen_indices:
            continue
        if strength < min_strength or trig_t < 12.0 or trig_t > max_t:
            continue
        if any(abs(trig_t - float(prev["trigger_time_s"])) < min_gap_s for prev in selected):
            continue

        supp_indices: list[int] = []
        for raw_si in (row.get("supporting_comment_indices") or []):
            try:
                si = int(raw_si)
            except (TypeError, ValueError):
                continue
            if 0 <= si < len(comments) and si != c_idx and si not in supp_indices:
                supp_txt = str(comments[si].get("text") or "").strip()
                if supp_txt and not _UNSAFE_COMMENT_RE.search(supp_txt):
                    supp_indices.append(si)
        if not supp_indices:
            continue

        real_c = comments[c_idx]
        real_text = re.sub(r"\s+", " ", str(real_c.get("text") or "")).strip()
        if not real_text or _UNSAFE_COMMENT_RE.search(real_text):
            continue
        platform = str(real_c.get("platform") or "YouTube")
        likes = int(real_c.get("likes") or 0)
        if platform.lower() == "youtube" and likes < min_yt_likes:
            continue

        excerpt = re.sub(r"\s+", " ", str(row.get("short_excerpt") or "")).strip()
        if len(excerpt) >= 18 and excerpt.lower() in real_text.lower():
            start_pos = real_text.lower().find(excerpt.lower())
            display_text = _clean_text(real_text[start_pos : start_pos + len(excerpt)], 170)
        else:
            display_text = _clean_text(real_text, 170)

        badge = str(row.get("badge_tag") or "").strip().upper()
        if badge not in _ALLOWED_FAN_BADGES:
            badge = "X REACTS" if "x" in platform.lower() or "twitter" in platform.lower() else "FANS PUSH BACK"

        seen_indices.add(c_idx)
        selected.append({
            "comment_index": c_idx,
            "supporting_comment_indices": supp_indices,
            "consensus_count": 1 + len(supp_indices),
            "trigger_time_s": round(trig_t, 2),
            "duration_s": 4.2,
            "card_kind": "fan_comment",
            "badge_tag": badge,
            "platform": platform,
            "author": _clean_text(real_c.get("author") or "@viewer", 32),
            "likes": likes,
            "text": display_text,
            "contradiction_strength": round(strength, 3),
            "reason": _clean_text(row.get("reason") or "", 140),
        })

    return selected


def pick_face_safe_card_slot(
    video_path: Path | None,
    source_time_s: float,
    duration_s: float,
    card_w: int,
    card_h: int,
    *,
    canvas_w: int,
    canvas_h: int,
    detect_fn: Callable[[Image.Image, tuple[float, float, float, float]], list[tuple[tuple[float, float, float, float], float]]] | None = None,
    sample_frame_fn: Callable[[float], Image.Image | None] | None = None,
    allow_center: bool = False,
    prefer_order: tuple[str, ...] | None = None,
    fallback_min_overlap: bool = False,
    avoid_busy_regions: bool = True,
) -> dict[str, Any] | None:
    """Choose a top-corner card slot strictly clear of speaker faces, embedded tweets/busy regions, and the bottom 28% subtitle band."""
    import cv2
    import numpy as np

    y_max = int(canvas_h * 0.72)
    face_boxes_px: list[tuple[float, float, float, float]] = []
    sampled_grays: list[np.ndarray] = []
    yunet_cache: dict[str, Any] = {"det": None, "tried": False}

    def _default_yunet_or_haar(pil_im: Image.Image, safe_box: tuple[float, float, float, float]):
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
                rgb_arr = np.asarray(pil_im.convert("RGB"))
                iw, ih = pil_im.width, pil_im.height
                lx, ty, rx, by = safe_box
                x0, y0 = round(lx * iw), round(ty * ih)
                x1, y1 = round(rx * iw), round(by * ih)
                sub_bgr = rgb_arr[y0:y1, x0:x1, ::-1].copy()
                if sub_bgr.size > 0:
                    boxes, _ = det_fn(det_obj, sub_bgr)
                    sh, sw = sub_bgr.shape[:2]
                    out_y: list[tuple[tuple[float, float, float, float], float]] = []
                    for bx, by_px, bw, bh in boxes:
                        nx = lx + (bx / max(1, sw)) * (rx - lx)
                        ny = ty + (by_px / max(1, sh)) * (by - ty)
                        nw = (bw / max(1, sw)) * (rx - lx)
                        nh = (bh / max(1, sh)) * (by - ty)
                        if nh >= 0.05:
                            out_y.append(((nx, ny, nw, nh), 5.0))
                    if out_y:
                        return out_y
            except Exception:
                pass
        from klippingsa_thumbnail import _detect_all
        return _detect_all(pil_im, safe_box) or []

    if sample_frame_fn is not None:
        detector = detect_fn or _default_yunet_or_haar
        sample_times = [
            max(0.0, float(source_time_s) + float(duration_s) * frac)
            for frac in (0.0, 0.25, 0.50, 0.75, 0.95)
        ]
        for st in sample_times:
            pil_f = sample_frame_fn(st)
            if pil_f is None:
                continue
            if avoid_busy_regions:
                sampled_grays.append(cv2.cvtColor(np.asarray(pil_f.convert("RGB")), cv2.COLOR_RGB2GRAY))
            dets = detector(pil_f, (0.0, 0.0, 1.0, 1.0)) or []
            for (fx, fy, fw, fh), _ in dets:
                x0 = max(0.0, (float(fx) - 0.14 * float(fw)) * canvas_w)
                y0 = max(0.0, (float(fy) - 0.20 * float(fh)) * canvas_h)
                x1 = min(float(canvas_w), (float(fx) + 1.14 * float(fw)) * canvas_w)
                y1 = min(float(canvas_h), (float(fy) + 1.12 * float(fh)) * canvas_h)
                face_boxes_px.append((x0, y0, x1, y1))
    elif video_path is not None and Path(video_path).is_file():
        detector = detect_fn or _default_yunet_or_haar

        cap = cv2.VideoCapture(str(video_path))
        if cap.isOpened():
            try:
                sample_times = [
                    max(0.0, float(source_time_s) + float(duration_s) * frac)
                    for frac in (0.0, 0.25, 0.50, 0.75, 0.95)
                ]
                for st in sample_times:
                    cap.set(cv2.CAP_PROP_POS_MSEC, st * 1000.0)
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        continue
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    if avoid_busy_regions:
                        sampled_grays.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
                    pil_f = Image.fromarray(rgb)
                    dets = detector(pil_f, (0.0, 0.0, 1.0, 1.0)) or []
                    for (fx, fy, fw, fh), _ in dets:
                        x0 = max(0.0, (float(fx) - 0.14 * float(fw)) * canvas_w)
                        y0 = max(0.0, (float(fy) - 0.20 * float(fh)) * canvas_h)
                        x1 = min(float(canvas_w), (float(fx) + 1.14 * float(fw)) * canvas_w)
                        y1 = min(float(canvas_h), (float(fy) + 1.12 * float(fh)) * canvas_h)
                        face_boxes_px.append((x0, y0, x1, y1))
            finally:
                cap.release()
    elif detect_fn is not None:
        dummy_im = Image.new("RGB", (max(64, canvas_w // 4), max(64, canvas_h // 4)), (0, 0, 0))
        for (fx, fy, fw, fh), _ in (detect_fn(dummy_im, (0.0, 0.0, 1.0, 1.0)) or []):
            x0 = max(0.0, (float(fx) - 0.14 * float(fw)) * canvas_w)
            y0 = max(0.0, (float(fy) - 0.20 * float(fh)) * canvas_h)
            x1 = min(float(canvas_w), (float(fx) + 1.14 * float(fw)) * canvas_w)
            y1 = min(float(canvas_h), (float(fy) + 1.12 * float(fh)) * canvas_h)
            face_boxes_px.append((x0, y0, x1, y1))

    def _overlap_area(rx0: int, ry0: int, rx1: int, ry1: int) -> float:
        area = 0.0
        for fx0, fy0, fx1, fy1 in face_boxes_px:
            ix = min(float(rx1), fx1) - max(float(rx0), fx0)
            iy = min(float(ry1), fy1) - max(float(ry0), fy0)
            if ix > 0.0 and iy > 0.0:
                area += ix * iy
        return area

    def _slot_busy_score(rx0: int, ry0: int, rx1: int, ry1: int, side_name: str = "") -> float:
        if not (avoid_busy_regions and sampled_grays):
            return 0.0
        scores: list[float] = []
        for gray in sampled_grays[:3]:
            gh, gw = gray.shape[:2]
            if gh < 16 or gw < 16:
                continue
            x0_f = max(0, min(gw - 2, int(round(rx0 * gw / max(1, canvas_w)))))
            x1_f = max(x0_f + 2, min(gw, int(round(rx1 * gw / max(1, canvas_w)))))
            y0_f = max(0, min(gh - 2, int(round(ry0 * gh / max(1, canvas_h)))))
            y1_f = max(y0_f + 2, min(gh, int(round(ry1 * gh / max(1, canvas_h)))))
            crop = gray[y0_f:y1_f, x0_f:x1_f]
            edges = cv2.Canny(crop, 75, 175)
            slot_edge = float(np.mean(edges > 0))
            if side_name in ("left", "right"):
                hx0, hx1 = (0, gw // 2) if side_name == "left" else (gw // 2, gw)
                half_crop = gray[: max(4, int(gh * 0.72)), hx0:hx1]
                half_edge = float(np.mean(cv2.Canny(half_crop, 75, 175) > 0))
                scores.append(max(slot_edge, 0.75 * half_edge + 0.25 * slot_edge))
            else:
                scores.append(slot_edge)
        return float(sum(scores) / len(scores)) if scores else 0.0

    def _slot_coords(cur_w: int) -> dict[str, tuple[int, int]]:
        return {
            "right": (max(24, canvas_w - cur_w - 36), 160),
            "left": (36, 32),
            "center": (max(24, (canvas_w - cur_w) // 2), 28),
        }

    order = prefer_order or (("right", "left", "center") if allow_center else ("right", "left"))
    if order and order[0] != "center":
        corner_sides = [s for s in order if s != "center"]
        # Pass 1: zero-overlap corner preference (avoiding embedded-tweet busy half when frames are available)
        for scale in (1.0, 0.88, 0.78):
            cur_w = max(80, int(round(card_w * scale)))
            cur_h = max(40, int(round(card_h * scale)))
            slot_coords = _slot_coords(cur_w)
            clean_cands: list[tuple[str, int, int, float]] = []
            for side in corner_sides:
                if side not in slot_coords:
                    continue
                sx, sy = slot_coords[side]
                if sy + cur_h > y_max:
                    continue
                if _overlap_area(sx, sy, sx + cur_w, sy + cur_h) <= 0.0:
                    clean_cands.append((side, int(sx), int(sy), _slot_busy_score(sx, sy, sx + cur_w, sy + cur_h, side)))
            if clean_cands:
                chosen = clean_cands[0]
                if len(clean_cands) >= 2 and chosen[3] >= 0.045:
                    quietest = min(clean_cands, key=lambda c: c[3])
                    if quietest[3] < chosen[3] * 0.72:
                        chosen = quietest
                return {"x": chosen[1], "y": chosen[2], "scale": scale, "side": chosen[0], "overlap_px": 0.0, "busy_score": round(chosen[3], 4)}
        # Pass 2: tiny corner graze (< 4% card area) beats crowding the top-center
        if fallback_min_overlap and corner_sides:
            best_c_ov: float | None = None
            best_c_slot: dict[str, Any] | None = None
            for scale in (0.85, 0.78):
                cur_w = max(80, int(round(card_w * scale)))
                cur_h = max(40, int(round(card_h * scale)))
                slot_coords = _slot_coords(cur_w)
                for side in corner_sides:
                    if side not in slot_coords:
                        continue
                    sx, sy = slot_coords[side]
                    if sy + cur_h > y_max:
                        continue
                    ov = _overlap_area(sx, sy, sx + cur_w, sy + cur_h)
                    if ov < 0.04 * float(cur_w * cur_h) and (best_c_ov is None or ov < best_c_ov):
                        best_c_ov = ov
                        best_c_slot = {"x": int(sx), "y": int(sy), "scale": scale, "side": side, "overlap_px": round(ov, 1)}
            if best_c_slot is not None:
                return best_c_slot
        # Pass 3: clean center only if neither corner is clean
        if "center" in order:
            for scale in (1.0, 0.85, 0.78):
                cur_w = max(80, int(round(card_w * scale)))
                cur_h = max(40, int(round(card_h * scale)))
                sx, sy = _slot_coords(cur_w)["center"]
                if sy + cur_h <= y_max and _overlap_area(sx, sy, sx + cur_w, sy + cur_h) <= 0.0:
                    return {"x": int(sx), "y": int(sy), "scale": scale, "side": "center", "overlap_px": 0.0}
    else:
        for scale in (1.0, 0.85, 0.78):
            cur_w = max(80, int(round(card_w * scale)))
            cur_h = max(40, int(round(card_h * scale)))
            slot_coords = _slot_coords(cur_w)
            for side in order:
                if side not in slot_coords:
                    continue
                sx, sy = slot_coords[side]
                if sy + cur_h > y_max:
                    continue
                if _overlap_area(sx, sy, sx + cur_w, sy + cur_h) <= 0.0:
                    return {"x": int(sx), "y": int(sy), "scale": scale, "side": side, "overlap_px": 0.0}

    if fallback_min_overlap:
        best_area: float | None = None
        best_slot: dict[str, Any] | None = None
        for scale in (0.85, 1.0):
            cur_w = max(80, int(round(card_w * scale)))
            cur_h = max(40, int(round(card_h * scale)))
            slot_coords = _slot_coords(cur_w)
            for side in order:
                if side not in slot_coords:
                    continue
                sx, sy = slot_coords[side]
                if sy + cur_h > y_max:
                    continue
                ov = _overlap_area(sx, sy, sx + cur_w, sy + cur_h)
                if best_area is None or ov < best_area:
                    best_area = ov
                    best_slot = {"x": int(sx), "y": int(sy), "scale": scale, "side": side, "overlap_px": round(ov, 1)}
        if best_slot is not None:
            return best_slot

    return None


def render_fan_comment_card_png(
    card: dict[str, Any],
    *,
    out_path: Path,
    scale_factor: float = 1.0,
) -> Path:
    """Render a crisp mobile-legible frosted dark broadcast fan comment card RGBA PNG."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf = max(0.90, min(1.25, float(scale_factor or 1.0)))
    w = int(round(660 * sf)) // 2 * 2
    pad = max(14, int(round(18 * sf)))
    badge = _clean_text(card.get("badge_tag") or "FANS PUSH BACK", 24).upper()
    platform = str(card.get("platform") or "YouTube")
    author = _clean_text(card.get("author") or "@viewer", 30)
    likes = int(card.get("likes") or 0)
    quote = _clean_text(card.get("text") or "", 175)
    accent = (56, 189, 248, 255) if "x" in platform.lower() or "twitter" in platform.lower() else (245, 158, 11, 255)

    tmp_img = Image.new("RGBA", (w, 10), (0, 0, 0, 0))
    tmp_draw = ImageDraw.Draw(tmp_img)
    f_badge = _load_font(int(round(22 * sf)), bold=True)
    f_author = _load_font(int(round(21 * sf)), bold=True)
    f_body = _load_font(int(round(28 * sf)), bold=True)
    line_step = int(round(36 * sf))
    lines = _wrap_text_lines(tmp_draw, f"“{quote}”", f_body, w - 2 * pad - 52, max_lines=4)
    body_h = max(int(round(44 * sf)), len(lines) * line_step)
    h = int(round(108 * sf)) + body_h + 2 * pad

    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(
        w, h, pad, 18, border_rgba=accent
    )
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([x0 + 16, y0 + 14, x0 + 23, y1 - 14], radius=3, fill=accent)
    draw.text((x0 + 36, y0 + 14), badge, font=f_badge, fill=accent)
    likes_lbl = f" • {_format_likes(likes)} likes" if likes > 0 else ""
    draw.text((x0 + 36, y0 + int(round(48 * sf))), f"{platform} • {author}{likes_lbl}", font=f_author, fill=(226, 232, 240, 255))
    y_cur = y0 + int(round(84 * sf))
    for ln in lines:
        draw.text((x0 + 36, y_cur), ln, font=f_body, fill=(255, 255, 255, 255))
        y_cur += line_step
    canvas.save(out, "PNG")
    return out


def plan_and_verify_fan_contradictions(
    cut_words: list[dict[str, Any]],
    source_start: float,
    duration: float,
    comments: list[dict[str, Any]],
    *,
    work_dir: Path,
    source_meta: dict[str, Any] | None = None,
    api_key: str = "",
    min_strength: float = 0.92,
    card_scale: float = 1.0,
    gemini_fn: Callable[[list[dict[str, Any]], dict[str, Any]], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select delicate fan contradictions and render verified RGBA overlay cards."""
    chosen = select_delicate_fan_contradictions(
        cut_words,
        source_start,
        duration,
        comments,
        source_meta=source_meta,
        api_key=api_key,
        min_strength=min_strength,
        gemini_fn=gemini_fn,
    )
    out_cards: list[dict[str, Any]] = []
    cards_dir = Path(work_dir) / "fan_cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    for idx, card in enumerate(chosen):
        png_p = cards_dir / f"fan_contradiction_{idx}_{card['comment_index']}.png"
        render_fan_comment_card_png(card, out_path=png_p, scale_factor=card_scale)
        out_cards.append({
            **card,
            "card_path": str(png_p),
            "sha256": _sha256_file(png_p),
        })
    return out_cards


def _clean_headline_words(text: str, max_len: int = 40) -> str:
    """Truncate a headline cleanly on word boundaries without chopping mid-word or leaving trailing punctuation."""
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


def render_context_callout_card_png(
    card: dict[str, Any],
    *,
    out_path: Path,
    scale_factor: float = 1.0,
) -> Path:
    """Render a sleek obsidian-gold editorial context/slang callout card RGBA PNG."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf = max(0.85, min(1.25, float(scale_factor or 1.0)))
    w = int(round(680 * sf)) // 2 * 2
    pad = max(14, int(round(18 * sf)))
    avail_w = w - 2 * pad - 56
    badge = _strip_unsupported_emoji(_clean_text(card.get("badge_tag") or "SLANG GUIDE", 24).upper())
    headline = _strip_unsupported_emoji(_clean_headline_words(card.get("headline") or "CONTEXT", 40).upper())
    body = _strip_unsupported_emoji(_clean_text(card.get("body") or "", 175))
    if any(k in badge for k in ("CONTRADICTION", "PUSH BACK", "DISPUTED")):
        accent = (244, 63, 94, 255)
    elif any(k in badge for k in ("THESIS", "TIMELINE", "STORY")):
        accent = (56, 189, 248, 255)
    elif any(k in badge for k in ("VERDICT", "TWO SIDES", "TAKEAWAY")):
        accent = (52, 211, 153, 255)
    else:
        accent = (255, 208, 71, 255)

    tmp_img = Image.new("RGBA", (w, 10), (0, 0, 0, 0))
    tmp_draw = ImageDraw.Draw(tmp_img)

    badge_sz = int(round(26 * sf))
    badge_min = max(12, int(round(18 * sf)))
    f_badge = _load_font(badge_sz, bold=True)
    while badge_sz > badge_min and tmp_draw.textlength(badge, font=f_badge) > avail_w:
        badge_sz -= 1
        f_badge = _load_font(badge_sz, bold=True)

    head_min = max(14, int(round(26 * sf)))
    head_sz = max(head_min, int(round(36 * sf)))
    head_font = _load_font(head_sz, bold=True)
    while head_sz > head_min and tmp_draw.textlength(headline, font=head_font) > avail_w:
        head_sz = max(head_min, head_sz - 2)
        head_font = _load_font(head_sz, bold=True)

    if tmp_draw.textlength(headline, font=head_font) <= avail_w:
        head_lines = [headline] if headline else ["CONTEXT"]
    else:
        wrap_min = max(14, int(round(24 * sf)))
        wrap_sz = max(wrap_min, int(round(28 * sf)))
        head_font = _load_font(wrap_sz, bold=True)
        head_lines = _wrap_text_lines(tmp_draw, headline, head_font, avail_w, max_lines=2)
        while wrap_sz > wrap_min and any(tmp_draw.textlength(hl, font=head_font) > avail_w for hl in head_lines):
            wrap_sz = max(wrap_min, wrap_sz - 2)
            head_font = _load_font(wrap_sz, bold=True)
            head_lines = _wrap_text_lines(tmp_draw, headline, head_font, avail_w, max_lines=2)

    head_step = int(round(34 * sf))
    head_block_h = max(1, len(head_lines)) * head_step

    f_body = _load_font(int(round(36 * sf)), bold=True)
    line_step = int(round(44 * sf))
    lines = _wrap_text_lines(tmp_draw, body, f_body, avail_w, max_lines=6)
    body_h = max(int(round(46 * sf)), len(lines) * line_step)
    h = int(round(68 * sf)) + head_block_h + body_h + 2 * pad

    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(w, h, pad, 16, border_rgba=accent)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([x0 + 14, y0 + 12, x0 + 21, y1 - 12], radius=3, fill=accent)
    draw.text((x0 + 36, y0 + 14), badge, font=f_badge, fill=accent)
    y_head = y0 + int(round(48 * sf))
    for hln in head_lines:
        draw.text((x0 + 36, y_head), hln, font=head_font, fill=(255, 255, 255, 255))
        y_head += head_step
    y_cur = y0 + int(round(52 * sf)) + head_block_h + int(round(10 * sf))
    for ln in lines:
        draw.text((x0 + 36, y_cur), ln, font=f_body, fill=(255, 255, 255, 255))
        y_cur += line_step
    canvas.save(out, "PNG")
    return out
