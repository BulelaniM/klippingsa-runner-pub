"""Zero-quota real-time South African Entertainment Trend Radar & YouTube clip matcher."""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html as html_lib
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Sequence

from bs4 import BeautifulSoup

import klippingsa_gemini_pool

_APP_ROOT = Path(__file__).resolve().parent.parent
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_BLOCKED_CHANNEL_IDS = frozenset({
    "UCjzMxK80T1QVR7SbJ5iuC7Q",  # Glitch Africa Studios
    "UCt-BrIcB7Df1MpkQqMn9ffA",  # IC Phoenix
})
_BLOCKED_PUBLISHERS = frozenset({
    "glitch africa studios",
    "ic phoenix",
    "honest bunch",
    "glamoure",
    "umgosi entertainment",
    "mamgobhozi tv",
    "sip & relax",
    "eish trends tv",
    "daily scoop",
    "sa streams",
    "sa's top ghost",
    "sa’s top ghost",
    "clipped sa",
    "mr clipper",
    "maclippa",
    "sa clips",
    "mzansi clips",
    "pod clips",
    "rewind streams",
    "rewind streams rsa",
    "clip plug",
    "klippingsa",
    "misspodclipper",
    "south africa daily",
    "daily updates za",
    "daily cast news",
})
_CLIPPER_HUB_RE = re.compile(
    r"\b(?:sip\s*&\s*relax|eish\s*trends(?:\s*tv)?|daily\s*scoop|sa\s*streams|sa['’]?s\s*top\s*ghost|"
    r"clipped\s*sa|mr\s*clipper|maclippa|clippa\w*|[a-z0-9_]*clipper[a-z0-9_]*|sa\s*clips|mzansi\s*clips|pod\s*clips|"
    r"rewind\s*streams(?:\s*rsa)?|clip\s*plug|klippingsa|tiktok\s*compilation|"
    r"umgosi\s+entertainment|mamgobhozi\s+tv|glamoure)\b",
    re.IGNORECASE,
)
_CORPORATE_COPYRIGHT_PUB_RE = re.compile(
    r"(?:netflix|africaonnetflix|showmax|multichoice|dstv|mzansi\s*magic|mzansi\s*wethu|"
    r"mzansi\s*bioskop|1magic|moja\s*love|mojalove|honey\s*tv|kyknet|channel\s*o|bet\s*africa|mtv\s*base|"
    r"trace\s*(?:tv|urban|africa)|\bsabc\b|\be\.?tv\b|\benca\b|newzroom\s*afrika|"
    r"supersport|universal\s*music|sony\s*music|warner\s*music|\bumg\b|\bvevo\b|"
    r"prime\s*video|amazon\s*mgm|disney\s*(?:plus|\+|channel)?|\bhbo\b|paramount|"
    r"apple\s*tv|\bbbc\b|\bcnn\b|sky\s*news|al\s*jazeera|sabcradio|5fm\b)",
    re.IGNORECASE,
)
_CORPORATE_COPYRIGHT_TITLE_RE = re.compile(
    r"\b(?:official\s+(?:trailer|teaser|clip|music\s+video|audio|episode)|"
    r"full\s+(?:episode|movie)|now\s+streaming\s+on\s+(?:netflix|showmax|dstv|prime))\b",
    re.IGNORECASE,
)
_PARODY_PROMO_RE = re.compile(
    r"(?:#parody\b|\b(?:parody|spoof|official trailer|teaser|promo|livestream|"
    r"new episode|episode\s+(?:dropping|out|today|tonight|at\s+\d)|premiere|coming soon|tune in)\b)",
    re.IGNORECASE,
)
_STRICT_NOISE_RE = re.compile(
    r"(?:\b(?:betway\s+premiership|kaizer\s+chiefs|orlando\s+pirates|mamelodi\s+sundowns|amazulu|"
    r"ts\s+galaxy|richards\s+bay|bafana|psl\b|premier\s+league|champions\s+league|copa\s+del\s+rey|"
    r"omonia\s+nicosia|zamora\s+vs\s+betis|celta\s+vigo|west\s+indies\s+vs\s+pakistan|palmeiras|"
    r"stormers|springboks|wallabies|rugby|rubgy|cricket|proteas|fielding|5\s+runs|runs|wicket|innings|"
    r"ufc|post-match|watchalong|flashscore|goal\.com|supersport|carling\s+knockout|"
    r"mzansi\s+magic|dstv|showmax|"
    r"ramaphosa|malema|helen\s+zille|roelf\s+meyer|trump|biden|madlanga|zondo\s+commission|"
    r"parliament(?:ary)?|municipal\s+elections?|spoiling\s+(?:ballots?|votes?)|"
    r"anc\b|eff\b|mk\s+party|eskom|load\s*shedding|sars\b|iec\b|g20\b|immigration|asylum|"
    r"school\s+calendar|financial(?:ly)?\s+responsible|galaxy\s+a27|datanairepayday|"
    r"canal\s+walk|telkom|samsungsa|outage|"
    r"uzalo|skeem\s+saam|generations|umkhokha|inimba|inyosi|nyala\s*o|telenovela|"
    r"official\s+music\s+video|official\s+audio|audio\s+only|lyric\s+video|full\s+album|album\s+stream|"
    r"gta\s*[56]|minecraft|roblox|efootball|gameplay\s+walkthrough|"
    r"homes\s+cost|towns\s+where\s+homes|real\s+estate|property\s+for\s+sale|nobody\s+buying|"
    r"type\s+beat|instrumental|remix|visualizer|prod\.?\s+by)\b|"
    r"\[free\]|\b[a-z0-9_]+(?:\s+[a-z0-9_]+){0,2}\s+x\s+[a-z0-9_]+(?:\s+[a-z0-9_]+){0,2}\s+x\s+[a-z0-9_]+\b|\s-\s*topic$)",
    re.IGNORECASE,
)
_UNSAFE_YPP_RE = re.compile(
    r"\b(?:grade\s*(?:8|9|10|11|12)\b.{0,35}\b(?:engaged|dating|sugar\s*daddy|blesser|pregnant|4[0-9]\s*yo)|"
    r"(?:14|15|16|17)\s*(?:yr|year|yo)\b.{0,30}\b(?:engaged|dating|married|pregnant)|"
    r"sleeping\s+pills|overdose[sd]?|suicide|self[- ]harm|kill\s+myself|commit\s+suicide)\b",
    re.IGNORECASE,
)
_SA_CONTEXT_RE = re.compile(
    r"(?:south\s+africa|\#southafrica\b|🇿🇦|\b(?:south\s+african|mzansi|macg|sol\s+phenduka|"
    r"podcast\s+and\s+chill|l-tido|sonwabile|johannesburg|joburg|cape\s+town|soweto|pretoria|durban|"
    r"ekasi|amapiano|mzansi\s+magic|showmax|big\s+brother\s+mzansi|bbmzansi|love\s+is\s+blind\s+sa|"
    r"love\s+is\s+blind\s+south\s+africa|cyan\s+boujee|boujee\s+space|naqueeda|kagiso\s+lerutla|"
    r"ghost\s+hlubi|lasizwe|slik\s+talk|seemah|zillewizzy|naledi\s+mallela|open\s+chats|penuel|"
    r"nota\b|shebeshxt|cassper|black\s+coffee|kabza|maphorisa|makhadzi|tyla|master\s+kg|priddy\s+ugly|"
    r"nasty\s+c|minnie\s+dlamini|bonang|shauwn\s+mkhize|mamkhize|dr\s+musa|liesl\s+laurie|"
    r"linda\s+mtoba|luyanda\s+zuma|laconco|somizi|mpho\s+popps|siya\s+kolisi|rachel\s+kolisi|"
    r"bukhosi\s+khoza|yanda\s+woods|inno\s+morolong|kelvin\s+momo|kamo\s+mphela)\b)",
    re.IGNORECASE,
)
_FOREIGN_NON_SA_RE = re.compile(
    r"(?:🇳🇬|\b(?:nigeria(?:ns?)?|naija|tinubu|peter\s+obi|inec|naira|efcc|nollywood|lagos|abuja|"
    r"portable|gehgeh|honest\s+bunch|glitch\s+africa|very\s+dark\s+man|peller|carter\s+efe|"
    r"bobrisky|speed\s+darlington|tunde\s+ednut|bachelor\s+fantake|scru\s+face\s+jean)\b)",
    re.IGNORECASE,
)
_ENTERTAINMENT_DRAMA_RE = re.compile(
    r"\b(?:drama|beef|feud|exposed?|claps?\s+back|slams?|blasts?|responds?|reacts?|reaction|"
    r"rant|scandal|controversy|backlash|lawsuit|sued|arrested|breakup|split|divorce|cheating|"
    r"dating\s+rumours?|pregnant|pregnancy|retraction|retracted|apologiz(?:e|es|ed)|viral|"
    r"trending|interview|podcast|youtuber|streamer|tiktok(?:er)?|influencer|instagram|x\s+users|"
    r"celebrity|celeb|reunion|altercation|fight|confrontation|tell[- ]all)\b",
    re.IGNORECASE,
)
_QUERY_FILLER_RE = re.compile(
    r"\b(?:controversy|news|debate|drama|reaction|situation|updates?|backlash|"
    r"social\s+media|alleged|allegations?|rumours?|rumors?|details|unpacked|slams?)\b",
    re.IGNORECASE,
)
_TREND_STOPWORDS = frozenset({
    "south", "africa", "african", "mzansi", "2025", "2026", "news", "video", "watch", "photos",
    "today", "latest", "online", "reacts", "reaction", "viral", "trending", "celebrity", "star",
    "about", "after", "amid", "over", "with", "from", "into", "their", "that", "this", "what",
    "when", "where", "they", "have", "been", "shares", "reveals", "makes", "list",
    "making", "road", "million", "cape", "town", "takeover", "podcast", "chill", "open",
    "chats", "responds", "drama", "episode", "shows", "show", "live", "official", "part",
    "story", "update", "updates", "breaking", "exposed", "expose", "full", "interview",
})


def has_clean_english_captions_meta(yt_meta: dict[str, Any] | None) -> tuple[bool, bool]:
    """Return (has_en_captions, is_heavy_non_english) from yt-dlp metadata without extra HTTP calls."""
    if not isinstance(yt_meta, dict):
        return False, False
    subs = yt_meta.get("subtitles") or {}
    auto_subs = yt_meta.get("automatic_captions") or {}
    has_manual_en = any(str(k).lower().startswith("en") for k in subs) if isinstance(subs, dict) else False
    has_auto_en = any(str(k).lower().startswith("en") for k in auto_subs) if isinstance(auto_subs, dict) else False
    has_en = bool(has_manual_en or has_auto_en)
    lang = str(yt_meta.get("language") or "").strip().lower()
    is_non_en_lang = bool(lang) and not lang.startswith("en")
    is_heavy_non_en = is_non_en_lang and not has_manual_en
    return has_en, is_heavy_non_en


def _clean_line(text: str, max_len: int = 160) -> str:
    cleaned = html_lib.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def _http_get_bytes(url: str, *, timeout: float = 10.0, max_bytes: int = 500_000) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _BROWSER_UA,
            "Accept-Language": "en-ZA,en-US;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes)


def is_excluded_trend_text(text: str) -> bool:
    """Return True if a headline/trend is sports, politics, hard news, promo spam, or scripted TV."""
    clean = _clean_line(text, 240)
    if not clean:
        return True
    if _STRICT_NOISE_RE.search(clean) or _UNSAFE_YPP_RE.search(clean) or _PARODY_PROMO_RE.search(clean):
        return True
    if _FOREIGN_NON_SA_RE.search(clean) and not re.search(r"\b(?:south\s+africa|mzansi)\b", clean, re.I):
        return True
    return False


def is_excluded_youtube_source(publisher: str = "", title: str = "", channel_id: str = "") -> bool:
    """Return True if a YouTube channel/video is blocked, a clipper hub, corporate TV, or off-niche."""
    cid = str(channel_id or "").strip()
    pub = _clean_line(publisher, 120)
    ttl = _clean_line(title, 200)
    if cid and cid in _BLOCKED_CHANNEL_IDS:
        return True
    if pub and pub.casefold() in _BLOCKED_PUBLISHERS:
        return True
    if _CLIPPER_HUB_RE.search(pub) or _CLIPPER_HUB_RE.search(ttl):
        return True
    if _CORPORATE_COPYRIGHT_PUB_RE.search(pub) or _CORPORATE_COPYRIGHT_TITLE_RE.search(ttl):
        return True
    if is_excluded_trend_text(ttl) or _STRICT_NOISE_RE.search(pub):
        return True
    return False


def _load_watchlist_channels() -> dict[str, dict[str, Any]]:
    fallback = {
        "Ghost Hlubi": {"channel_id": "UCF210wfiAt4jvfCxW4sSXaQ", "primary": True, "category": "streamer_youtuber"},
        "Lasizwe Dambuza": {"channel_id": "UCVbVao4QtBLarbX01DX9YRg", "primary": True, "category": "celebrity_youtuber"},
        "Sonwabile": {"channel_id": "UCA7zigOzo6dVDuyN7tp4e7g", "primary": True, "category": "streamer_youtuber"},
        "SLIK TALK": {"channel_id": "UCM3GYa4qsuFxdhIifNj1bBA", "primary": True, "category": "celebrity_drama"},
        "Boujee Space": {"channel_id": "UChxsQifCB4LdBY0kk_uyhcQ", "primary": True, "category": "celebrity_youtuber"},
        "Zillewizzy": {"channel_id": "UCPv91aucisw0ARRQvaTlmJw", "primary": True, "category": "streamer_youtuber"},
        "Naledi Mallela": {"channel_id": "UCJpo3s73jsS594aGvArP7sg", "primary": True, "category": "youtuber_drama"},
        "MacG": {"channel_id": "UC7BXdXFxVgMPKmBeDgx2QrQ", "primary": False, "category": "podcast_drama"},
        "Open Chats Podcast": {"channel_id": "UCu5Ycs3Zn_9qkr57sg_BOiA", "primary": False, "category": "streamer_podcast_drama"},
        "L-Tido": {"channel_id": "UCv36EOUNAx2_l_5lmunaWNA", "primary": False, "category": "podcast_drama"},
        "The Penuel Show": {"channel_id": "UCtdTwmNiROeEqmv_SGk513g", "primary": False, "category": "podcast_drama"},
    }
    wl_path = _APP_ROOT / "config/watchlist.yaml"
    if not wl_path.is_file():
        return fallback
    try:
        import yaml

        data = yaml.safe_load(wl_path.read_text(encoding="utf-8-sig"))
        rows = data.get("youtube") if isinstance(data, dict) else None
        if not isinstance(rows, dict):
            return fallback
        out: dict[str, dict[str, Any]] = {}
        for name, cfg in rows.items():
            if not isinstance(name, str) or not isinstance(cfg, dict):
                continue
            cid = str(cfg.get("channel_id") or "").strip()
            if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", cid):
                continue
            if is_excluded_youtube_source(name, "", cid):
                continue
            out[name.strip()] = {**cfg, "channel_id": cid}
        return out or fallback
    except Exception:
        return fallback


def fetch_google_trends_za_rss(*, limit: int = 20) -> list[dict[str, Any]]:
    """Fetch live Google Trends South Africa RSS (geo=ZA) and filter out non-entertainment noise."""
    url = "https://trends.google.com/trending/rss?geo=ZA"
    try:
        raw = _http_get_bytes(url, timeout=10.0, max_bytes=400_000)
        root = ET.fromstring(raw)
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in root.findall(".//item"):
        title = _clean_line(item.findtext("title") or "", 100)
        if not title or title.casefold() in seen:
            continue
        news_titles = [
            _clean_line(el.text or "", 140)
            for el in item.iter()
            if el.tag.endswith("news_item_title") and (el.text or "").strip()
        ]
        blob = " | ".join([title, *news_titles])
        if is_excluded_trend_text(blob):
            continue
        traffic = ""
        for el in item.iter():
            if el.tag.endswith("approx_traffic") and (el.text or "").strip():
                traffic = _clean_line(el.text or "", 32)
                break
        seen.add(title.casefold())
        out.append({
            "title": title,
            "context": news_titles[0] if news_titles else "",
            "traffic": traffic,
            "pub_date": _clean_line(item.findtext("pubDate") or "", 64),
            "source": "google_trends_za",
        })
        if len(out) >= max(1, int(limit)):
            break
    return out


def _parse_rss_items(xml_bytes: bytes, source_label: str, *, limit: int = 12) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    try:
        root = ET.fromstring(xml_bytes)
        items = root.findall(".//item")
    except Exception:
        items = []

    if items:
        for item in items[: max(1, int(limit))]:
            title = _clean_line(item.findtext("title") or "", 180)
            link = str(item.findtext("link") or "").strip()
            src_el = item.find("source")
            pub_src = _clean_line(src_el.text if src_el is not None and src_el.text else "", 60) or source_label
            pub_date = _clean_line(item.findtext("pubDate") or "", 64)
            if title and link:
                out.append({"title": title, "link": link, "source": pub_src, "pub_date": pub_date})
        return out

    try:
        soup = BeautifulSoup(xml_bytes.decode("utf-8", errors="ignore"), "html.parser")
        for item in soup.find_all("item")[: max(1, int(limit))]:
            t_el = item.find("title")
            l_el = item.find("link")
            title = _clean_line(t_el.get_text(" ", strip=True) if t_el else "", 180)
            link = (l_el.get_text(strip=True) if l_el else "").strip()
            if not link and l_el and l_el.next_sibling:
                link = str(l_el.next_sibling).strip()
            if title and link:
                out.append({"title": title, "link": link, "source": source_label, "pub_date": ""})
    except Exception:
        pass
    return out


def fetch_google_news_sa_entertainment(*, limit: int = 28) -> list[dict[str, str]]:
    """Fetch Google News ZA Entertainment + SA celeb/creator RSS + SA entertainment publications."""
    rss_urls = (
        ("GNews SA Ent", "https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?hl=en-ZA&gl=ZA&ceid=ZA:en"),
        (
            "GNews SA Creators",
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote_plus(
                '(YouTuber OR streamer OR podcaster OR TikTok OR Instagram) ("South Africa" OR Mzansi) '
                "(drama OR beef OR reacts OR responds OR exposed OR viral) when:3d"
            )
            + "&hl=en-ZA&gl=ZA&ceid=ZA:en",
        ),
        (
            "GNews SA Celeb",
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote_plus(
                '(celebrity OR influencer OR amapiano OR "Love Is Blind" OR BBMzansi) '
                '("South Africa" OR Mzansi) (drama OR backlash OR lawsuit OR split OR feud OR rumours) when:3d'
            )
            + "&hl=en-ZA&gl=ZA&ceid=ZA:en",
        ),
        ("Briefly", "https://briefly.co.za/rss/entertainment.rss"),
        ("The South African", "https://www.thesouthafrican.com/lifestyle/celeb-news/feed/"),
    )
    wp_endpoints = (
        ("SA Hip Hop Mag", "https://sahiphopmag.co.za/wp-json/wp/v2/posts?per_page=8"),
        ("Youth Village", "https://youthvillage.co.za/wp-json/wp/v2/posts?per_page=8"),
        ("Zkhiphani", "https://zkhiphani.co.za/wp-json/wp/v2/posts?per_page=8"),
    )

    def _fetch_rss(spec: tuple[str, str]) -> list[dict[str, str]]:
        src_name, url = spec
        try:
            raw = _http_get_bytes(url, timeout=10.0, max_bytes=800_000)
            return _parse_rss_items(raw, src_name, limit=10)
        except Exception:
            return []

    def _fetch_wp(spec: tuple[str, str]) -> list[dict[str, str]]:
        src_name, url = spec
        try:
            raw = _http_get_bytes(url, timeout=10.0, max_bytes=400_000)
            rows = json.loads(raw.decode("utf-8", errors="ignore"))
            if not isinstance(rows, list):
                return []
            items: list[dict[str, str]] = []
            for row in rows[:8]:
                if not isinstance(row, dict):
                    continue
                ttl = _clean_line((row.get("title") or {}).get("rendered") or "", 180)
                lk = str(row.get("link") or "").strip()
                pub_d = str(row.get("date_gmt") or row.get("date") or "").strip()
                if ttl and lk:
                    items.append({"title": ttl, "link": lk, "source": src_name, "pub_date": pub_d})
            return items
        except Exception:
            return []

    collected: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for batch in pool.map(_fetch_rss, rss_urls):
            collected.extend(batch)
        for batch in pool.map(_fetch_wp, wp_endpoints):
            collected.extend(batch)

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in collected:
        title = item.get("title") or ""
        norm = re.sub(r"\s+-\s+[^-]{2,40}$", "", title).strip().casefold()
        if not norm or norm in seen or is_excluded_trend_text(title):
            continue
        seen.add(norm)
        out.append(item)
        if len(out) >= max(1, int(limit)):
            break
    return out


def fetch_x_twitter_sa_trends(*, limit: int = 35) -> list[str]:
    """Fetch live South Africa X/Twitter trends and filter out sports/politics/promo noise."""
    sources = (
        ("https://trends24.in/south-africa/", ".trend-card__list li a, .trend-name a"),
        ("https://getdaytrends.com/south-africa/", "table.trends td.main a"),
    )
    raw_trends: list[str] = []
    seen: set[str] = set()
    for url, css_sel in sources:
        try:
            html_txt = _http_get_bytes(url, timeout=10.0, max_bytes=300_000).decode("utf-8", errors="ignore")
            soup = BeautifulSoup(html_txt, "html.parser")
            for a_tag in soup.select(css_sel):
                tok = _clean_line(a_tag.get_text(" ", strip=True), 64)
                if not tok or tok.casefold() in seen:
                    continue
                seen.add(tok.casefold())
                if is_excluded_trend_text(tok):
                    continue
                if tok.casefold() in {"south africa", "kenya", "lula", "entrance 3", "the firs", "doomsday"}:
                    continue
                raw_trends.append(tok)
                if len(raw_trends) >= max(1, int(limit)):
                    return raw_trends
        except Exception:
            continue
    return raw_trends


def _fetch_ddg_lite_query(query: str, source_label: str, *, limit: int = 8) -> list[dict[str, str]]:
    url = "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote_plus(query)
    try:
        html_txt = _http_get_bytes(url, timeout=10.0, max_bytes=300_000).decode("utf-8", errors="ignore")
    except Exception:
        return []
    soup = BeautifulSoup(html_txt, "html.parser")
    out: list[dict[str, str]] = []
    seen_links: set[str] = set()
    for a_tag in soup.select("a.result-link, a.result__a"):
        href = str(a_tag.get("href") or "").strip()
        m_uddg = re.search(r"[?&]uddg=([^&]+)", href)
        if m_uddg:
            href = urllib.parse.unquote(m_uddg.group(1))
        if not href.lower().startswith(("http://", "https://")) or href in seen_links:
            continue
        title = _clean_line(a_tag.get_text(" ", strip=True), 180)
        if not title or is_excluded_trend_text(title):
            continue
        if "wikipedia.org" in href.lower():
            continue
        seen_links.add(href)
        out.append({"title": title, "link": href, "source": source_label})
        if len(out) >= max(1, int(limit)):
            break
    return out


def fetch_ddg_sa_drama_snippets(*, limit: int = 16) -> list[dict[str, str]]:
    """Query DuckDuckGo Lite + GNews social RSS for fresh SA X/Twitter/YouTuber drama snippets."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _fetch_ddg_lite_query(
        "South Africa YouTuber OR streamer OR celebrity drama beef reacts 2026",
        "DDG SA Drama",
        limit=8,
    ):
        key = row["title"].casefold()
        if key not in seen:
            seen.add(key)
            out.append(row)

    gnews_q = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote_plus(
            '(Twitter OR "X users" OR YouTuber OR streamer OR podcast) ("South Africa" OR Mzansi) '
            "(drama OR beef OR reacts OR clapback OR trending) when:3d"
        )
        + "&hl=en-ZA&gl=ZA&ceid=ZA:en"
    )
    try:
        raw = _http_get_bytes(gnews_q, timeout=10.0, max_bytes=400_000)
        for row in _parse_rss_items(raw, "GNews X/Creator SA", limit=10):
            ttl = row.get("title") or ""
            if ttl and not is_excluded_trend_text(ttl) and ttl.casefold() not in seen:
                seen.add(ttl.casefold())
                out.append(row)
    except Exception:
        pass
    return out[: max(1, int(limit))]


def fetch_tiktok_ig_sa_drama(*, limit: int = 16) -> list[dict[str, str]]:
    """Query DuckDuckGo Lite + GNews ZA RSS for TikTok/Instagram SA drama snippets."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _fetch_ddg_lite_query(
        "(TikTok OR Instagram) South Africa Mzansi influencer OR celebrity drama viral",
        "TikTok/IG SA",
        limit=8,
    ):
        key = row["title"].casefold()
        if key not in seen:
            seen.add(key)
            out.append(row)

    gnews_q = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote_plus(
            '(TikTok OR Instagram OR "IG live") ("South Africa" OR Mzansi) '
            "(drama OR viral OR reacts OR backlash OR exposed) when:3d"
        )
        + "&hl=en-ZA&gl=ZA&ceid=ZA:en"
    )
    try:
        raw = _http_get_bytes(gnews_q, timeout=10.0, max_bytes=400_000)
        for row in _parse_rss_items(raw, "TikTok/IG GNews SA", limit=10):
            ttl = row.get("title") or ""
            if ttl and not is_excluded_trend_text(ttl) and ttl.casefold() not in seen:
                seen.add(ttl.casefold())
                out.append(row)
    except Exception:
        pass
    return out[: max(1, int(limit))]


def _compact_search_query(raw_text: str, *, append_sa: bool = True) -> str:
    head = re.split(r":\s+|\s+[-|:]\s+|\s+/\s+", _clean_line(raw_text, 120), maxsplit=1)[0]
    head = re.sub(r"\bSA\b", "South Africa", head)
    head = _QUERY_FILLER_RE.sub(" ", head)
    head = re.sub(r"[\"'“”‘’#/@|()\[\]&]+", " ", head)
    toks = [t for t in head.split() if len(t) >= 2 and t.casefold() not in {"and", "the", "for", "with"}]
    q = " ".join(toks[:5]).strip()
    if q and not _SA_CONTEXT_RE.search(q) and (append_sa or len(toks) <= 1):
        q = f"{q} South Africa"
    return q[:64].strip()


def _score_headline_item(title: str, source: str) -> float:
    score = 10.0
    if _SA_CONTEXT_RE.search(title):
        score += 18.0
    if _ENTERTAINMENT_DRAMA_RE.search(title):
        score += 22.0
    src_low = source.casefold()
    if any(k in src_low for k in ("tiktok", "ddg", "creators", "x", "briefly", "south african")):
        score += 8.0
    if re.search(r"\b(?:vs\.?|slams?|claps?\s+back|exposed?|retreats?|retract|lawsuit|fight|beef)\b", title, re.I):
        score += 12.0
    return score


def _synthesize_trends_deterministic(
    raw_items: list[dict[str, str]],
    x_trends: list[str],
    *,
    max_topics: int,
) -> dict[str, Any]:
    scored: list[tuple[float, dict[str, str]]] = []
    for item in raw_items:
        ttl = item.get("title") or ""
        if not ttl or is_excluded_trend_text(ttl):
            continue
        if not (_SA_CONTEXT_RE.search(ttl) or _ENTERTAINMENT_DRAMA_RE.search(ttl)):
            continue
        scored.append((_score_headline_item(ttl, item.get("source") or ""), item))
    scored.sort(key=lambda r: r[0], reverse=True)

    hot_topics: list[str] = []
    search_queries: list[str] = []
    topics: list[dict[str, Any]] = []
    seen_topic_sigs: set[str] = set()
    seen_queries: set[str] = set()

    for sc, item in scored:
        ttl = re.sub(r"\s+-\s+[^-]{2,40}$", "", item["title"]).strip()
        sig_toks = tuple(sorted(w for w in re.findall(r"[a-z0-9]{4,}", ttl.casefold()) if w not in _TREND_STOPWORDS)[:3])
        sig = "|".join(sig_toks) if sig_toks else ttl.casefold()[:36]
        if sig in seen_topic_sigs:
            continue
        seen_topic_sigs.add(sig)
        q = _compact_search_query(ttl)
        hot_topics.append(ttl[:120])
        if q and q.casefold() not in seen_queries:
            seen_queries.add(q.casefold())
            search_queries.append(q)
        topics.append({
            "topic": ttl[:120],
            "query": q,
            "category": "tiktok_ig" if "tiktok" in (item.get("source") or "").casefold() else "sa_entertainment",
            "sources": [item.get("source") or "rss"],
            "score": round(sc, 1),
        })
        if len(hot_topics) >= max_topics:
            break

    tw_ent = [
        t for t in x_trends
        if (_SA_CONTEXT_RE.search(t) or _ENTERTAINMENT_DRAMA_RE.search(t) or len(t) >= 5)
        and not is_excluded_trend_text(t)
    ][:8]
    for tw in tw_ent:
        if len(search_queries) >= 8:
            break
        q = _compact_search_query(f"{tw} South Africa drama")
        if q and q.casefold() not in seen_queries:
            seen_queries.add(q.casefold())
            search_queries.append(q)

    return {
        "hot_topics": hot_topics[:max_topics],
        "search_queries": search_queries[:8],
        "twitter_trends_entertainment": tw_ent[:6],
        "topics": topics[:max_topics],
        "used_gemini": False,
    }


def _synthesize_trends_with_gemini(
    raw_items: list[dict[str, str]],
    x_trends: list[str],
    *,
    max_topics: int,
    today_str: str,
) -> dict[str, Any] | None:
    keys = klippingsa_gemini_pool.get_active_api_keys()
    if not keys:
        keys = klippingsa_gemini_pool.get_api_keys()
    if not keys:
        return None

    headline_lines = [f"[{r.get('source', 'SA')}] {r.get('title', '')}" for r in raw_items[:36]]
    prompt = (
        f"Today is {today_str}. Analyze these LIVE South African trends and multi-platform headlines "
        "(Google Trends ZA, X/Twitter SA, TikTok, Instagram, Google News ZA, Briefly, The South African, SA Hip Hop Mag, Youth Village, Zkhiphani) "
        f"and surface the top {max(6, min(12, max_topics))} HOTTEST real-life stories TRENDING IN SOUTH AFRICAN ENTERTAINMENT RIGHT NOW: "
        "YouTuber drama, celebrity drama, streamers, influencers, unscripted reality TV (Love Is Blind SA, BBMzansi), "
        "Amapiano/hip-hop beefs, viral X/TikTok/IG moments, and podcasters.\n"
        "STRICTLY EXCLUDE: sports/soccer/rugby/cricket, politics/parliament/commissions/elections/government news, "
        "telecom/brand promos, and scripted TV soapies (Uzalo, Skeem Saam, Generations, Umkhokha, Inimba).\n"
        "Return ONLY valid JSON with keys:\n"
        '- "hot_topics": ["Person / Show: concise drama summary", ...]\n'
        '- "search_queries": ["3-6 word YouTube search query", ...] (up to 8 queries)\n'
        '- "twitter_trends_entertainment": ["entertainment X trend", ...] (up to 6)\n\n'
        + "X/TWITTER SA TRENDS:\n"
        + (", ".join(x_trends[:30]) if x_trends else "(none)")
        + "\n\nSA ENTERTAINMENT & SOCIAL HEADLINES:\n"
        + ("\n".join(f"- {h}" for h in headline_lines) if headline_lines else "(none)")
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    try:
        raw, _used_model, _used_key = klippingsa_gemini_pool.generate_content(
            payload,
            primary_key=keys[0],
            timeout=30.0,
        )
        txt = klippingsa_gemini_pool.extract_text(raw)
        m_json = re.search(r"\{.*\}", txt, re.S)
        parsed = json.loads(m_json.group(0)) if m_json else {}
    except Exception:
        return None

    hot: list[str] = []
    for x in parsed.get("hot_topics") or []:
        s_x = f"{x.get('title', '')}: {x.get('description', '')}".strip(": ") if isinstance(x, dict) else str(x)
        s_x = _clean_line(s_x, 120)
        if s_x and not is_excluded_trend_text(s_x):
            hot.append(s_x)
    queries = [
        _clean_line(q, 64)
        for q in (parsed.get("search_queries") or [])
        if str(q).strip() and not is_excluded_trend_text(str(q))
    ]
    tw_ent = [
        _clean_line(t, 64)
        for t in (parsed.get("twitter_trends_entertainment") or [])
        if str(t).strip() and not is_excluded_trend_text(str(t))
    ]
    if not hot and not queries:
        return None
    topics = [
        {
            "topic": ht,
            "query": queries[idx] if idx < len(queries) else _compact_search_query(ht),
            "category": "sa_entertainment",
            "sources": ["gemini_trend_radar"],
            "score": round(100.0 - idx * 4.0, 1),
        }
        for idx, ht in enumerate(hot[:max_topics])
    ]
    return {
        "hot_topics": hot[:max_topics],
        "search_queries": queries[:8],
        "twitter_trends_entertainment": tw_ent[:6],
        "topics": topics,
        "used_gemini": True,
    }


def fetch_sa_watchlist_rss_headlines(*, max_age_hours: float = 96.0, limit: int = 16) -> list[dict[str, str]]:
    """Zero-quota fetch of fresh SA creator/podcast upload titles from watchlist Atom RSS feeds."""
    watchlist = _load_watchlist_channels()
    cids = [
        (name, cfg["channel_id"])
        for name, cfg in watchlist.items()
        if cfg.get("long_form_eligible") is not False
    ]
    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        rss_maps = list(pool.map(_fetch_channel_rss_entries, [cid for _n, cid in cids]))
    for (pub_name, cid), cmap in zip(cids, rss_maps):
        for vid, ent in cmap.items():
            ttl = _clean_line(ent.get("title") or "", 180)
            pub_at = str(ent.get("published_at") or "").strip()
            if not ttl or ttl.casefold() in seen:
                continue
            if _parse_age_hours(pub_at, now_ts=now_ts) > float(max_age_hours):
                continue
            if is_excluded_youtube_source(pub_name, ttl, cid):
                continue
            seen.add(ttl.casefold())
            out.append({
                "title": f"{pub_name}: {ttl}",
                "link": f"https://www.youtube.com/watch?v={vid}",
                "source": f"Watchlist RSS ({pub_name})",
                "pub_date": pub_at,
            })
            if len(out) >= max(1, int(limit)):
                return out
    return out


def fetch_live_sa_trends(
    max_topics: int = 12,
    *,
    state_dir: Path | str | None = None,
    use_gemini: bool = True,
    cache_ttl_s: float = 1800.0,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Fetch live SA entertainment trends from free RSS/web/X/TikTok sources ($0, zero YT API quota)."""
    cap = max(1, int(max_topics))
    now = time.time()
    cache_p = (Path(state_dir) / "sa_trend_radar_cache.json") if state_dir is not None else None
    if not force_refresh and cache_p is not None and cache_ttl_s > 0.0 and cache_p.is_file():
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and (now - float(cached.get("fetched_at") or 0.0)) < float(cache_ttl_s)
                and cached.get("hot_topics")
            ):
                return cached
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=6) as pool:
        f_gtrends = pool.submit(fetch_google_trends_za_rss, limit=20)
        f_gnews = pool.submit(fetch_google_news_sa_entertainment, limit=28)
        f_x = pool.submit(fetch_x_twitter_sa_trends, limit=35)
        f_ddg = pool.submit(fetch_ddg_sa_drama_snippets, limit=14)
        f_tt = pool.submit(fetch_tiktok_ig_sa_drama, limit=14)
        f_wl = pool.submit(fetch_sa_watchlist_rss_headlines, max_age_hours=96.0, limit=16)

        gtrends_items = f_gtrends.result()
        gnews_items = f_gnews.result()
        x_trends = f_x.result()
        ddg_items = f_ddg.result()
        tt_items = f_tt.result()
        wl_items = f_wl.result()

    combined_items: list[dict[str, str]] = []
    for gt in gtrends_items:
        label = gt["title"]
        if gt.get("context"):
            label = f"{label}: {gt['context']}"
        combined_items.append({"title": label, "link": "", "source": "Google Trends ZA"})
    combined_items.extend(wl_items)
    combined_items.extend(gnews_items)
    combined_items.extend(ddg_items)
    combined_items.extend(tt_items)

    today_str = dt.date.today().isoformat()
    synth: dict[str, Any] | None = None
    if use_gemini and (combined_items or x_trends):
        synth = _synthesize_trends_with_gemini(combined_items, x_trends, max_topics=cap, today_str=today_str)
    if synth is None:
        synth = _synthesize_trends_deterministic(combined_items, x_trends, max_topics=cap)

    out = {
        "fetched_at": now,
        "date": today_str,
        "hot_topics": list(synth.get("hot_topics") or [])[:cap],
        "search_queries": list(synth.get("search_queries") or [])[:8],
        "twitter_trends_entertainment": list(synth.get("twitter_trends_entertainment") or [])[:6],
        "topics": list(synth.get("topics") or [])[:cap],
        "source_counts": {
            "google_trends_za": len(gtrends_items),
            "google_news_and_rss": len(gnews_items),
            "x_twitter_trends": len(x_trends),
            "ddg_drama": len(ddg_items),
            "tiktok_ig_drama": len(tt_items),
            "watchlist_rss": len(wl_items),
        },
        "used_gemini": bool(synth.get("used_gemini")),
    }
    if cache_p is not None and out["hot_topics"]:
        try:
            cache_p.parent.mkdir(parents=True, exist_ok=True)
            cache_p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    return out


def _ytdlp_flat_search(query: str, *, max_results: int = 10, this_week_only: bool = True) -> list[dict[str, Any]]:
    """Run zero-quota yt-dlp flat search (YouTube 'This Week' filter first, ytsearch fallback)."""
    q = str(query or "").strip()
    if not q:
        return []
    targets: list[str] = []
    if this_week_only:
        targets.append(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}&sp=EgQIAhAB")
    targets.append(f"ytsearch{max(1, int(max_results))}:{q}")

    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for target in targets:
        cmd = [
            "yt-dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--force-ipv4",
            "--socket-timeout",
            "15",
            "--flat-playlist",
            "--playlist-end",
            str(max(1, int(max_results))),
            "--dump-single-json",
            "--no-warnings",
            target,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                continue
            payload = json.loads(proc.stdout)
            entries = [e for e in (payload.get("entries") or []) if isinstance(e, dict)]
            for e in entries:
                eid = str(e.get("id") or "").strip()
                if eid and eid not in seen_ids:
                    seen_ids.add(eid)
                    merged.append(e)
            if len(merged) >= 3:
                return merged
        except Exception:
            continue
    return merged


def _fetch_channel_rss_entries(channel_id: str) -> dict[str, dict[str, Any]]:
    """Zero-quota fetch of latest 15 videos from a channel's public Atom RSS feed."""
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", str(channel_id or "").strip()):
        return {}
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        raw = _http_get_bytes(url, timeout=8.0, max_bytes=300_000)
        root = ET.fromstring(raw)
    except Exception:
        return {}

    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/",
    }
    author_el = root.find("atom:author/atom:name", ns)
    ch_name = _clean_line(author_el.text if author_el is not None and author_el.text else "", 100)
    by_vid: dict[str, dict[str, Any]] = {}
    for ent in root.findall("atom:entry", ns):
        vid = str(ent.findtext("yt:videoId", "", ns) or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            continue
        pub_at = str(ent.findtext("atom:published", "", ns) or "").strip()
        title = _clean_line(ent.findtext("atom:title", "", ns) or "", 180)
        views_el = ent.find(".//media:statistics", ns)
        views = int(views_el.attrib.get("views") or 0) if views_el is not None else 0
        by_vid[vid] = {
            "vid": vid,
            "channel_id": channel_id,
            "channel": ch_name,
            "title": title,
            "published_at": pub_at,
            "view_count": views,
        }
    return by_vid


def _parse_age_hours(published_at: str, *, now_ts: float | None = None) -> float:
    raw = str(published_at or "").strip()
    if not raw:
        return 9999.0
    now = float(now_ts) if now_ts is not None else dt.datetime.now(dt.timezone.utc).timestamp()
    try:
        if re.fullmatch(r"\d{8}", raw):
            dt_obj = dt.datetime.strptime(raw, "%Y%m%d").replace(tzinfo=dt.timezone.utc)
        else:
            dt_obj = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt_obj.tzinfo is None:
                dt_obj = dt_obj.replace(tzinfo=dt.timezone.utc)
        return max(0.5, (now - dt_obj.timestamp()) / 3600.0)
    except Exception:
        try:
            dt_obj = email.utils.parsedate_to_datetime(raw)
            if dt_obj.tzinfo is None:
                dt_obj = dt_obj.replace(tzinfo=dt.timezone.utc)
            return max(0.5, (now - dt_obj.timestamp()) / 3600.0)
        except Exception:
            return 9999.0


def _compute_viral_heat(view_count: int, comment_count: int, age_hours: float) -> tuple[float, float]:
    age_h = max(2.0, float(age_hours))
    vph = float(view_count) / age_h
    eng = ((float(comment_count) * 1000.0) / max(1000.0, float(view_count))) / 5.0
    heat = vph * (1.0 + min(2.0, eng))
    return round(vph, 2), round(heat, 2)


def _extract_queries_from_topics(topics: dict[str, Any] | Sequence[str], *, max_queries: int) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    seen_q: set[str] = set()
    if isinstance(topics, dict):
        raw_qs = [str(q).strip() for q in (topics.get("search_queries") or []) if str(q).strip()]
        hots = [str(h).strip() for h in (topics.get("hot_topics") or []) if str(h).strip()]
        # Interleave entity-core hot topic heads with LLM search queries so broad YouTube titles match too
        for idx, ht in enumerate(hots):
            anchor_q = _compact_search_query(ht, append_sa=False)
            if anchor_q and anchor_q.casefold() not in seen_q:
                seen_q.add(anchor_q.casefold())
                pairs.append((anchor_q, ht))
            if idx < len(raw_qs):
                sq = _compact_search_query(raw_qs[idx])
                if sq and sq.casefold() not in seen_q:
                    seen_q.add(sq.casefold())
                    pairs.append((sq, ht))
        for q in raw_qs:
            cq = _compact_search_query(q)
            if cq and cq.casefold() not in seen_q:
                seen_q.add(cq.casefold())
                pairs.append((cq, q))
    else:
        for t in topics:
            s = str(t or "").strip()
            cq = _compact_search_query(s)
            if cq and cq.casefold() not in seen_q:
                seen_q.add(cq.casefold())
                pairs.append((cq, s))
    return pairs[: max(1, int(max_queries))]


def _extract_seed_queries_from_candidates(
    seed_candidates: Sequence[dict[str, Any]] | None,
    *,
    max_seed_queries: int = 4,
) -> list[tuple[str, str]]:
    """Extract clean entity-focused search queries from top watchlist/queued drama candidates."""
    if not seed_candidates:
        return []
    out: list[tuple[str, str]] = []
    seen_q: set[str] = set()
    ordered = sorted(
        [c for c in seed_candidates if isinstance(c, dict)],
        key=lambda c: (-int(c.get("drama_score") or 60), -float(c.get("viral_heat") or 0.0)),
    )
    for sc in ordered:
        ttl = str(sc.get("title") or sc.get("public_title") or "").strip()
        if not ttl or is_excluded_trend_text(ttl):
            continue
        # Prefer named entities / capitalized multi-word spans or before '|'
        head = ttl.split("|", 1)[0].strip()
        caps = [
            tok for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9'-]{2,}\b", head)
            if tok.casefold() not in _TREND_STOPWORDS
            and tok.upper() not in {"WATCH", "SHARES", "REVEALS", "SPEAKS", "ALMOST", "SMASHED", "COUSIN", "CONFESSES"}
            and (tok[0].isupper() or tok.isupper())
        ]
        q_raw = " ".join(caps[:4]) if len(caps) >= 2 else head
        cq = _compact_search_query(q_raw, append_sa=True)
        if cq and cq.casefold() not in seen_q:
            seen_q.add(cq.casefold())
            out.append((cq, ttl[:120]))
        if len(out) >= max_seed_queries:
            break
    return out


def discover_trending_youtube_clips(
    topics: dict[str, Any] | Sequence[str],
    *,
    max_age_hours: float = 72.0,
    max_results_per_topic: int = 10,
    max_total: int = 24,
    min_duration_s: float = 25.0,
    max_duration_s: float = 7200.0,
    verify_metadata: bool = True,
    yt: Any = None,
    seen_urls: set[str] | None = None,
    seen_titles: set[str] | None = None,
    seen_vids: set[str] | None = None,
    include_watchlist_rss: bool = True,
    max_queries: int = 8,
    seed_candidates: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Match live SA entertainment topics to fresh (<=72h) YouTube clips with ZERO YouTube search.list quota."""
    query_pairs = _extract_queries_from_topics(topics, max_queries=max_queries)
    seen_qp = {q.casefold() for q, _a in query_pairs}
    for sq, sa in _extract_seed_queries_from_candidates(seed_candidates, max_seed_queries=4):
        if sq.casefold() not in seen_qp:
            seen_qp.add(sq.casefold())
            query_pairs.append((sq, sa))
    watchlist = _load_watchlist_channels()
    watchlist_cids = {cfg["channel_id"] for cfg in watchlist.values()}
    seen_urls_l = seen_urls or set()
    seen_titles_l = seen_titles or set()
    seen_vids_l = set(seen_vids or set())
    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()

    filtered_counts = {
        "politics_sports_news": 0,
        "clipper_hub_or_corp": 0,
        "stale_gt_max_age": 0,
        "non_sa_or_low_traction": 0,
    }

    raw_pool: dict[str, dict[str, Any]] = {}

    def _search_worker(pair: tuple[str, str]) -> tuple[str, str, list[dict[str, Any]]]:
        q, anchor = pair
        return q, anchor, _ytdlp_flat_search(q, max_results=max_results_per_topic, this_week_only=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for q, anchor, entries in pool.map(_search_worker, query_pairs):
            for ent in entries:
                vid = str(ent.get("id") or "").strip()
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or vid in seen_vids_l:
                    continue
                url = f"https://www.youtube.com/watch?v={vid}"
                title = _clean_line(ent.get("title") or "", 180)
                pub = _clean_line(ent.get("channel") or ent.get("uploader") or "", 100)
                cid = str(ent.get("channel_id") or "").strip()
                dur = float(ent.get("duration") or 0.0)
                if url in seen_urls_l or not title or title.casefold() in seen_titles_l:
                    continue
                if dur > 0.0 and not (min_duration_s <= dur <= max_duration_s):
                    continue
                if _CLIPPER_HUB_RE.search(pub) or _CLIPPER_HUB_RE.search(title) or pub.casefold() in _BLOCKED_PUBLISHERS or cid in _BLOCKED_CHANNEL_IDS or _CORPORATE_COPYRIGHT_PUB_RE.search(pub) or _CORPORATE_COPYRIGHT_TITLE_RE.search(title):
                    filtered_counts["clipper_hub_or_corp"] += 1
                    continue
                if is_excluded_trend_text(title) or _STRICT_NOISE_RE.search(pub):
                    filtered_counts["politics_sports_news"] += 1
                    continue
                row = raw_pool.get(vid)
                if row is None:
                    raw_pool[vid] = {
                        "vid": vid,
                        "url": url,
                        "title": title,
                        "publisher_hint": pub or "SA Creator",
                        "channel_id": cid,
                        "duration_s": dur,
                        "view_count": int(ent.get("view_count") or 0),
                        "comment_count": int(ent.get("comment_count") or 0),
                        "published_at": str(ent.get("upload_date") or ent.get("timestamp") or ""),
                        "matched_queries": [q],
                        "search_anchor": anchor,
                    }
                else:
                    if q not in row["matched_queries"]:
                        row["matched_queries"].append(q)

    # Zero-quota Watchlist Channel RSS check for fresh breaking creator uploads matching today's topics
    rss_by_cid: dict[str, dict[str, dict[str, Any]]] = {}
    need_cids = {r["channel_id"] for r in raw_pool.values() if r.get("channel_id") and not r.get("published_at")}
    if include_watchlist_rss:
        need_cids.update(watchlist_cids)

    if verify_metadata and need_cids:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for cid, cmap in zip(need_cids, pool.map(_fetch_channel_rss_entries, need_cids)):
                rss_by_cid[cid] = cmap

    if include_watchlist_rss:
        topic_tokens = {
            tok
            for q, anchor in query_pairs
            for tok in re.findall(r"[a-z0-9]{4,}", f"{q} {anchor}".casefold())
            if tok not in _TREND_STOPWORDS
        }
        for pub_name, cfg in watchlist.items():
            cid = cfg["channel_id"]
            if cfg.get("long_form_eligible") is False:
                continue
            for vid, r_ent in (rss_by_cid.get(cid) or {}).items():
                if vid in raw_pool or vid in seen_vids_l:
                    continue
                ttl = r_ent.get("title") or ""
                if not ttl or is_excluded_youtube_source(pub_name, ttl, cid):
                    continue
                age_h = _parse_age_hours(r_ent.get("published_at") or "", now_ts=now_ts)
                if age_h > max_age_hours:
                    continue
                ttl_cf = ttl.casefold()
                hits = [tok for tok in topic_tokens if tok in ttl_cf]
                if not hits and not _ENTERTAINMENT_DRAMA_RE.search(ttl):
                    continue
                raw_pool[vid] = {
                    "vid": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "title": ttl,
                    "publisher_hint": pub_name,
                    "channel_id": cid,
                    "duration_s": 0.0,
                    "view_count": int(r_ent.get("view_count") or 0),
                    "comment_count": 0,
                    "published_at": r_ent.get("published_at") or "",
                    "matched_queries": hits[:3] or [pub_name],
                    "search_anchor": ttl,
                }

    # Verify any missing published_at / duration / country via yt.videos().list (1 unit/50 IDs, ZERO search.list) or yt-dlp fallback
    ch_countries: dict[str, str] = {}
    for row in raw_pool.values():
        cid = row.get("channel_id") or ""
        vid = row["vid"]
        if not row.get("published_at") and cid in rss_by_cid and vid in rss_by_cid[cid]:
            rss_hit = rss_by_cid[cid][vid]
            row["published_at"] = rss_hit.get("published_at") or ""
            if not row["view_count"] and rss_hit.get("view_count"):
                row["view_count"] = int(rss_hit["view_count"])

    unresolved_vids = [
        vid for vid, row in raw_pool.items()
        if verify_metadata and (not row.get("published_at") or row.get("duration_s", 0.0) <= 0.0)
    ]
    if verify_metadata and unresolved_vids and yt is not None and callable(getattr(yt, "videos", None)):
        try:
            import isodate

            for i in range(0, len(unresolved_vids), 50):
                batch = unresolved_vids[i : i + 50]
                vresp = yt.videos().list(part="contentDetails,snippet,statistics", id=",".join(batch)).execute()
                for vr in vresp.get("items") or []:
                    vid = str(vr.get("id") or "").strip()
                    if vid not in raw_pool:
                        continue
                    snip = vr.get("snippet") or {}
                    stats = vr.get("statistics") or {}
                    raw_pool[vid]["published_at"] = str(snip.get("publishedAt") or raw_pool[vid]["published_at"])
                    raw_pool[vid]["channel_id"] = str(snip.get("channelId") or raw_pool[vid]["channel_id"])
                    raw_pool[vid]["publisher_hint"] = str(snip.get("channelTitle") or raw_pool[vid]["publisher_hint"])
                    raw_pool[vid]["category_id"] = str(snip.get("categoryId") or "")
                    raw_pool[vid]["live_state"] = str(snip.get("liveBroadcastContent") or "none")
                    raw_pool[vid]["view_count"] = int(stats.get("viewCount") or raw_pool[vid]["view_count"] or 0)
                    raw_pool[vid]["comment_count"] = int(stats.get("commentCount") or raw_pool[vid]["comment_count"] or 0)
                    try:
                        dur_s = float(isodate.parse_duration(str((vr.get("contentDetails") or {}).get("duration") or "")).total_seconds())
                        raw_pool[vid]["duration_s"] = dur_s
                    except Exception:
                        pass
            cids_chk = sorted({
                r["channel_id"] for r in raw_pool.values()
                if r.get("channel_id") and r["channel_id"] not in watchlist_cids
            })
            if cids_chk and callable(getattr(yt, "channels", None)):
                cresp = yt.channels().list(part="snippet", id=",".join(cids_chk[:50])).execute()
                for ch_it in cresp.get("items") or []:
                    ch_id = str(ch_it.get("id") or "").strip()
                    if ch_id:
                        ch_countries[ch_id] = str((ch_it.get("snippet") or {}).get("country") or "").strip().upper()
        except Exception:
            pass

    still_missing = [
        vid for vid, row in raw_pool.items()
        if verify_metadata and (not row.get("published_at") or row.get("duration_s", 0.0) <= 0.0)
    ]
    if verify_metadata and still_missing:
        still_missing.sort(
            key=lambda v: (
                1 if raw_pool[v].get("channel_id") in watchlist_cids else 0,
                int(raw_pool[v].get("view_count") or 0),
            ),
            reverse=True,
        )

        def _probe_ytdlp_single(vid: str) -> tuple[str, dict[str, Any] | None]:
            try:
                proc = subprocess.run(
                    [
                        "yt-dlp",
                        "--ignore-config",
                        "--no-cache-dir",
                        "--no-playlist",
                        "--skip-download",
                        "--dump-single-json",
                        "--no-warnings",
                        f"https://www.youtube.com/watch?v={vid}",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=24,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    obj = json.loads(proc.stdout)
                    return vid, (obj if isinstance(obj, dict) else None)
            except Exception:
                pass
            return vid, None

        with ThreadPoolExecutor(max_workers=4) as pool:
            for vid, ymeta in pool.map(_probe_ytdlp_single, still_missing[:16]):
                if not ymeta or vid not in raw_pool:
                    continue
                if isinstance(ymeta.get("timestamp"), (int, float)):
                    raw_pool[vid]["published_at"] = dt.datetime.fromtimestamp(
                        float(ymeta["timestamp"]), dt.timezone.utc
                    ).isoformat()
                elif ymeta.get("upload_date"):
                    raw_pool[vid]["published_at"] = str(ymeta["upload_date"])
                if float(ymeta.get("duration") or 0.0) > 0.0:
                    raw_pool[vid]["duration_s"] = float(ymeta["duration"])
                if int(ymeta.get("view_count") or 0) > 0:
                    raw_pool[vid]["view_count"] = int(ymeta["view_count"])
                if int(ymeta.get("comment_count") or 0) > 0:
                    raw_pool[vid]["comment_count"] = int(ymeta["comment_count"])
                if ymeta.get("is_live"):
                    raw_pool[vid]["live_state"] = "live"
                cats = {str(c).casefold() for c in (ymeta.get("categories") or [])}
                if cats & {"news & politics", "sports", "music", "gaming"}:
                    raw_pool[vid]["category_id"] = "25"

    clips: list[dict[str, Any]] = []
    for vid, row in raw_pool.items():
        if row.get("live_state", "none") != "none" or row.get("category_id") in {"10", "17", "20", "25"}:
            filtered_counts["politics_sports_news"] += 1
            continue
        pub = row["publisher_hint"]
        ttl = row["title"]
        cid = row["channel_id"]
        if is_excluded_youtube_source(pub, ttl, cid):
            filtered_counts["clipper_hub_or_corp"] += 1
            continue
        dur_s = float(row.get("duration_s") or 0.0)
        if dur_s > 0.0 and not (min_duration_s <= dur_s <= max_duration_s):
            continue
        pub_at = str(row.get("published_at") or "").strip()
        age_h = _parse_age_hours(pub_at, now_ts=now_ts) if pub_at else 9999.0
        if verify_metadata and (not pub_at or age_h > float(max_age_hours)):
            filtered_counts["stale_gt_max_age"] += 1
            continue
        if not pub_at:
            age_h = 36.0
        ch_ctry = ch_countries.get(cid, "")
        is_wl = cid in watchlist_cids
        if cid and not is_wl and ch_ctry and ch_ctry != "ZA":
            filtered_counts["non_sa_or_low_traction"] += 1
            continue
        has_sa = is_wl or (ch_ctry == "ZA") or bool(_SA_CONTEXT_RE.search(f"{ttl} {pub}"))
        if not has_sa:
            filtered_counts["non_sa_or_low_traction"] += 1
            continue
        vc = int(row.get("view_count") or 0)
        cc = int(row.get("comment_count") or 0)
        vph, heat = _compute_viral_heat(vc, cc, age_h)
        has_traction = is_wl or (
            (vc >= 150 or vph >= 15.0) if age_h <= 24.0 else (vc >= 1500 or vph >= 60.0)
        )
        if not has_traction:
            filtered_counts["non_sa_or_low_traction"] += 1
            continue

        clips.append({
            "vid": vid,
            "url": row["url"],
            "title": ttl,
            "publisher_hint": pub,
            "channel_id": cid,
            "published_at": pub_at,
            "duration_s": round(dur_s, 1),
            "view_count": vc,
            "comment_count": cc,
            "age_hours": round(age_h, 1),
            "views_per_hour": vph,
            "viral_heat": heat,
            "ch_country": ch_ctry or ("ZA" if is_wl else ""),
            "primary": is_wl or bool(_ENTERTAINMENT_DRAMA_RE.search(ttl)),
            "allow_discovered_sa": True,
            "search_anchor": row.get("search_anchor") or ttl,
            "matched_queries": row.get("matched_queries") or [],
            "source": "trend_radar",
        })

    clips.sort(key=lambda c: (len(c.get("matched_queries") or []), float(c.get("viral_heat") or 0.0)), reverse=True)
    seed_extra = [
        dict(sc)
        for sc in (seed_candidates or [])
        if isinstance(sc, dict)
        and str(sc.get("vid") or "").strip()
        and str(sc.get("vid") or "").strip() not in {c["vid"] for c in clips}
        and not is_excluded_youtube_source(
            str(sc.get("publisher_hint") or ""),
            str(sc.get("title") or ""),
            str(sc.get("channel_id") or ""),
        )
    ]
    bundles = build_story_bundles_from_candidates(
        [*clips, *seed_extra],
        topics if not query_pairs else {"hot_topics": [a for _q, a in query_pairs], "search_queries": [q for q, _a in query_pairs]},
        max_bundles=8,
    )
    clips = clips[: max(1, int(max_total))]

    long_cands = [c for c in clips if float(c.get("duration_s") or 0.0) >= 220.0 or float(c.get("duration_s") or 0.0) == 0.0]
    short_cands = [c for c in clips if 25.0 <= float(c.get("duration_s") or 0.0) <= 240.0]

    return {
        "clips": clips,
        "long_candidates": long_cands,
        "short_candidates": short_cands,
        "story_bundles": bundles,
        "queries_run": [q for q, _ in query_pairs],
        "filtered_out_counts": filtered_counts,
    }


def _concrete_title_entity_tokens(title: str) -> set[str]:
    """Extract non-stopword concrete entity/topic tokens strictly from a clip's actual title."""
    return {
        t for t in re.findall(r"[a-z0-9]{4,}", str(title or "").casefold())
        if t not in _TREND_STOPWORDS
    }


def build_story_bundles_from_candidates(
    candidates: Sequence[dict[str, Any]],
    topics: dict[str, Any] | Sequence[str],
    *,
    max_bundles: int = 8,
) -> list[dict[str, Any]]:
    """Group multi-channel SA clips sharing a real concrete entity in their titles into story bundles."""
    query_pairs = _extract_queries_from_topics(topics, max_queries=12)
    bundles: list[dict[str, Any]] = []
    seen_sigs: set[frozenset[str]] = set()
    for q, anchor in query_pairs:
        q_toks = [t for t in re.findall(r"[a-z0-9]{4,}", q.casefold()) if t not in _TREND_STOPWORDS]
        if not q_toks:
            continue
        matched: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for cl in candidates:
            dur = float(cl.get("duration_s") or 0.0)
            if dur > 0.0 and dur < 60.0:
                continue
            pub_s = str(cl.get("publisher_hint") or cl.get("publisher") or cl.get("channel") or "").strip()
            ttl_s = str(cl.get("title") or cl.get("public_title") or "").strip()
            cid_s = str(cl.get("channel_id") or cl.get("publisher_id") or "").strip()
            if not ttl_s or is_excluded_youtube_source(pub_s, ttl_s, cid_s):
                continue
            ckey = cid_s or pub_s or str(cl.get("vid") or "").strip()
            if not ckey or ckey in seen_cids:
                continue
            title_toks = _concrete_title_entity_tokens(ttl_s)
            overlap = set(q_toks) & title_toks
            has_strong = any(len(t) >= 5 for t in overlap)
            if len(overlap) >= min(2, len(q_toks)) or (len(overlap) >= 1 and has_strong):
                seen_cids.add(ckey)
                matched.append(cl)
        if len(matched) < 2:
            continue

        # Verify clips actually share a concrete entity token directly between their own titles
        anchor_toks = _concrete_title_entity_tokens(
            str(matched[0].get("title") or matched[0].get("public_title") or "")
        )
        cohesive: list[dict[str, Any]] = [matched[0]]
        for cand_cl in matched[1:]:
            c_toks = _concrete_title_entity_tokens(
                str(cand_cl.get("title") or cand_cl.get("public_title") or "")
            )
            shared = (anchor_toks & c_toks) & set(q_toks)
            if not shared:
                shared = anchor_toks & c_toks
            if any(len(t) >= 4 for t in shared):
                cohesive.append(cand_cl)
        if len(cohesive) < 2:
            continue

        # Sort bundle clips so clips with clean transcript_json / English captions / non-heavy-nonEn lead
        cohesive.sort(
            key=lambda c: (
                1 if c.get("has_transcript_json") else 0,
                1 if c.get("has_en_subs", True) and not c.get("is_heavy_non_english", False) else 0,
                float(c.get("viral_heat") or c.get("views_per_hour") or 0.0),
            ),
            reverse=True,
        )
        sig = frozenset(str(c.get("vid") or c.get("source_id") or "") for c in cohesive[:6])
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        slug = re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")[:28] or "sa_trend"
        bid = f"{slug}_{hashlib.sha256(q.encode('utf-8')).hexdigest()[:8]}"
        bundles.append({
            "bundle_id": bid,
            "topic": anchor,
            "query": q,
            "clips": cohesive[:6],
            "distinct_channels": len(cohesive[:6]),
            "combined_heat": round(sum(float(c.get("viral_heat") or 0.0) for c in cohesive[:6]), 2),
        })
    bundles.sort(key=lambda b: (b["distinct_channels"], b["combined_heat"]), reverse=True)
    return bundles[: max(1, int(max_bundles))]
