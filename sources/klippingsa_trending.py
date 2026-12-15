"""Find current KlippingSA topics and hand attributed video leads to research."""
import datetime as dt
import hashlib
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from html import unescape
from statistics import median
from urllib.request import urlopen
from xml.etree import ElementTree

from isodate import ISO8601Error, parse_duration

from klippingsa_drama_research import CONTROL_IDS
from klippingsa_story_paths import Storage
from newsroom.common import digest, write_json
from shared_quota import Deferred
from tools.local_story_research import news_context
from tools.trend_scout import TrendScout

from .youtube_intake import discover, video_search_with_fallback


GENERIC = set(
    "after and back beef clip clips controversy day drama episode exclusive finally first from full "
    "have international interview latest month national new news official over podcast pop responds "
    "response says show short shorts south africa african talks that their this trending video "
    "viral week what with world year your going tell about into been were only these this".split()
)
QUOTED_TEASER = re.compile(r"""^[“"‘'][^\n]{3,110}?[”"’']\s*:\s*""")
ENTERTAINMENT = re.compile(
    r"\b(?:actor|actress|amapiano|artist|celebrity|comedian|creator|dj|entertainment|hip[ -]hop|influencer|instagram|"
    r"livestream|musician|music|netflix|podcast|presenter|rapper|reality tv|streamer|tiktok|tour|twitter|youtube(?:rs?)?)\b",
    re.IGNORECASE,
)
SPORTS = re.compile(r"\b(?:ball tampering|cricket|fifa|football|premier league|rugby|sandpapergate)\b", re.IGNORECASE)
GLITCH_INTERNATIONAL = re.compile(r"\b(?:nigeria(?:ns?)?|tinubu|lagos|abuja)\b", re.IGNORECASE)
DRAMA = re.compile(
    r"\b(?:accusations?|accuses?|beef|backlash|breaks? (?:his |her )?silence|calls? out|claps? back|clashes?|comes? for|"
    r"controvers(?:y|ial)|confronts?|denies|dispute|drama|exposes?|fires? back|feud|hits? back|leaked|"
    r"responds?|response|reacts?|slams?|throws? shade)\b",
    re.IGNORECASE,
)
CREATOR_CHANNELS = {
    "MacG": "UC7BXdXFxVgMPKmBeDgx2QrQ",
    "L-Tido": "UCv36EOUNAx2_l_5lmunaWNA",
    "Sonwabile": "UCA7zigOzo6dVDuyN7tp4e7g",
    "Glitch Africa Studios": "UCjzMxK80T1QVR7SbJ5iuC7Q",
    "IC Phoenix": "UCt-BrIcB7Df1MpkQqMn9ffA",
    "Eish Trends TV": "UCEBU1j-Uqk8dyf3A6QFL0Qw",
    "Daily Scoop": "UCHiDBPm9fa3pLRM2CauzCkg",
    "UpClose ZA": "UCI54lZTX_z2mr1o5l-fSAaA",
}
FEED_NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
           "media": "http://search.yahoo.com/mrss/"}
PRIMARY_CREATOR_FEEDS = {"MacG", "L-Tido", "Sonwabile", "Glitch Africa Studios"}
DAILY_NEWS_QUERIES = {
    "podcasts": '(podcast OR YouTuber OR streamer) (responds OR feud OR "calls out" OR controversy)',
    "music": '(rapper OR amapiano OR DJ OR musician) (beef OR response OR backlash OR feud)',
    "social": '(influencer OR TikTok OR Instagram OR Twitter OR "reality TV") (backlash OR controversy OR "claps back" OR feud)',
    "celebrity": '(celebrity OR entertainer OR actor) (responds OR dispute OR "hits back" OR backlash)',
    "presenters": '(presenter OR comedian OR broadcaster) ("breaks silence" OR denies OR backlash OR dispute)',
    "creator_replies": '(YouTube OR podcast OR TikTok) ("fired back" OR "claps back" OR "calls out" OR exposes)',
}


def discovery_hours():
    """Share the same bounded freshness policy between discovery and editing."""
    try:
        hours = int(os.environ.get("SA_BOT_KLIPPINGSA_DISCOVERY_HOURS", "48"))
    except ValueError:
        raise ValueError("KLIPPINGSA_DISCOVERY_HOURS_INVALID") from None
    if not 24 <= hours <= 168:
        raise ValueError("KLIPPINGSA_DISCOVERY_HOURS_INVALID")
    return hours


def load_watchlist(path):
    import yaml

    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    rows = data.get("youtube") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or not rows:
        raise ValueError("KlippingSA watchlist requires a YouTube publisher mapping")
    for name, row in rows.items():
        if (not isinstance(name, str) or not name.strip() or not isinstance(row, dict)
                or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", str(row.get("channel_id", "")))):
            raise ValueError("KlippingSA watchlist contains an invalid YouTube publisher")
    return rows


def creator_signals(now, watchlist=None, *, opener=None):
    """Read public uploads as leads and return coverage for every configured publisher."""
    opener = opener or urlopen
    if watchlist is None:
        watchlist = {name: {"channel_id": channel_id, "primary": name in PRIMARY_CREATOR_FEEDS,
                            "require_sa_for_international_titles": name == "Glitch Africa Studios"}
                     for name, channel_id in CREATOR_CHANNELS.items()}

    def read_feed(pair):
        name, config = pair
        channel_id = config["channel_id"]
        try:
            with opener(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}", timeout=6) as response:
                feed = ElementTree.fromstring(response.read(256_000))
        except (OSError, ElementTree.ParseError) as exc:
            return [], {"publisher": name, "status": type(exc).__name__, "signals": 0}
        uploads = []
        for entry in feed.findall("atom:entry", FEED_NS)[:12]:
            video_id = entry.findtext("yt:videoId", "", FEED_NS)
            title = entry.findtext("atom:title", "", FEED_NS).strip()
            published = entry.findtext("atom:published", "", FEED_NS)
            try:
                age = (now - dt.datetime.fromisoformat(published)).total_seconds() / 3600
            except (TypeError, ValueError):
                continue
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or video_id in CONTROL_IDS or not 0 <= age <= 168:
                continue
            stats = entry.find("media:group/media:community/media:statistics", FEED_NS)
            count = stats.get("views", "") if stats is not None else ""
            rate = int(count) / max(age, 1) if count.isascii() and count.isdecimal() else None
            uploads.append((video_id, title, published, age, rate))
        rates = [rate for _, _, _, _, rate in uploads if rate is not None]
        baseline = median(rates) if len(rates) >= 3 else None
        rows = []
        for video_id, title, published, age, rate in uploads:
            if config.get("require_sa_for_international_titles") and GLITCH_INTERNATIONAL.search(title) and not re.search(
                    r"\b(?:south africa|mzansi)\b", title, re.IGNORECASE):
                continue
            primary_episode = (os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1"
                               and config.get("primary", False)
                               and not re.search(r"\b(?:official trailer|teaser|promo)\b", title, re.I))
            if (DRAMA.search(title) or primary_episode) and not SPORTS.search(title):
                ratio = rate / baseline if baseline and rate is not None else None
                recency = 1 - age / 336
                velocity_weight = ratio / (1 + ratio) if ratio is not None else .5
                score = .75 * recency + .25 * velocity_weight
                rows.append({
                    "title": title, "source": "youtube_creator_feed", "publisher": name, "channel_fit": "klippingsa",
                    "primary_creator_feed": config.get("primary", False),
                    "age_hours": age, "composite_rank": round(score, 4),
                    "velocity": {"views_per_hour": rate, "publisher_median_views_per_hour": baseline,
                                 "relative_to_publisher": ratio, "sample_size": len(rates)},
                    "seed_video": {"video_id": video_id, "title": title, "published": published,
                                   "uploader": name, "uploader_id": channel_id,
                                   "source_url": f"https://www.youtube.com/watch?v={video_id}"},
                })
        return rows, {"publisher": name, "status": "PASS", "signals": len(rows)}

    with ThreadPoolExecutor(max_workers=4) as executor:
        feeds = list(executor.map(read_feed, watchlist.items()))
    return [row for rows, _ in feeds for row in rows], [status for _, status in feeds]


def _cached_creator_feed_rows(storage, watchlist, now, *, publishers, source_hours):
    """Recover recent creator-feed observations from bot-owned discovery archives only."""
    receipt = {"enabled": True, "status": "NOT_NEEDED" if not publishers else "NO_VALID_ARCHIVE",
        "snapshot_ttl_hours": 6, "source_freshness_hours": source_hours,
        "empty_refresh_publishers": sorted(publishers), "reused_record_count": 0,
        "snapshots": [], "measurement_status": "CACHED_NOT_NEW_MEASUREMENT"}
    if not publishers:
        return [], receipt
    archive_root = storage.output("research/story_trace_workers")
    if not archive_root.is_dir():
        return [], receipt
    try:
        archives = sorted(archive_root.glob("*/discovery.json"),
                          key=lambda path: path.stat().st_mtime, reverse=True)[:128]
    except OSError:
        return [], receipt
    trusted_channels = {name: row["channel_id"] for name, row in (watchlist or {}).items()
                        if isinstance(name, str) and isinstance(row, dict)
                        and isinstance(row.get("channel_id"), str)}
    try:
        from klippingsa_drama_research import CONTROL_IDS
    except ImportError:
        return [], receipt

    def timestamp(value):
        if not isinstance(value, str):
            return None
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else None

    rows, seen, snapshot_index = [], set(), {}
    now_utc = now.astimezone(dt.timezone.utc)
    root_resolved = archive_root.resolve()
    for path in archives:
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
                continue
            raw = resolved.read_bytes()
            archive_sha = hashlib.sha256(raw).hexdigest()
            saved = json.loads(raw)
            if not isinstance(saved, dict) or saved.get("status") != "RESEARCH_PENDING":
                continue
            checks = saved.get("trend_checks")
            observed = timestamp(checks.get("checked_at")) if isinstance(checks, dict) else None
            if observed is None or not dt.timedelta(0) <= now_utc - observed <= dt.timedelta(hours=6):
                continue
            feed_coverage = checks.get("creator_feeds", [])
            covered = {row.get("publisher") for row in feed_coverage
                       if isinstance(row, dict) and row.get("status") == "PASS"
                       and isinstance(row.get("signals"), int) and row["signals"] > 0}
            if not covered:
                continue
            shortlist = saved.get("shortlist")
            if not isinstance(shortlist, list):
                continue
            snapshot_rows = 0
            for item in shortlist:
                trend = item.get("trend") if isinstance(item, dict) else None
                if not isinstance(trend, dict) or trend.get("source") != "youtube_creator_feed":
                    continue
                publisher = trend.get("publisher")
                if publisher not in publishers or publisher not in covered or publisher not in trusted_channels:
                    continue
                channel_id = trusted_channels[publisher]
                seed = trend.get("seed_video")
                if not isinstance(seed, dict):
                    continue
                video_id, url, uploader_id = seed.get("video_id"), seed.get("source_url"), seed.get("uploader_id")
                published = timestamp(seed.get("published"))
                if (not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
                        or video_id in CONTROL_IDS or uploader_id != channel_id
                        or url != f"https://www.youtube.com/watch?v={video_id}"
                        or published is None):
                    continue
                age_hours = (now_utc - published).total_seconds() / 3600
                if not 0 <= age_hours <= source_hours:
                    continue
                title = trend.get("title")
                rank = trend.get("composite_rank")
                old_age = trend.get("age_hours")
                velocity = trend.get("velocity")
                primary_creator_feed = trend.get("primary_creator_feed")
                if (not isinstance(title, str) or not title.strip() or title != seed.get("title")
                        or trend.get("channel_fit") != "klippingsa"
                        or type(primary_creator_feed) is not bool
                        or published > observed
                        or isinstance(rank, bool) or not isinstance(rank, (int, float))
                        or not math.isfinite(rank) or not 0 <= rank <= 1
                        or isinstance(old_age, bool) or not isinstance(old_age, (int, float))
                        or not math.isfinite(old_age) or not isinstance(velocity, dict)):
                    continue
                cache_key = (publisher, video_id)
                if cache_key in seen:
                    continue
                seen.add(cache_key)
                cached = {key: trend[key] for key in (
                    "title", "source", "publisher", "channel_fit", "primary_creator_feed",
                    "composite_rank", "velocity", "seed_video") if key in trend}
                cached.update(age_hours=age_hours, observation_status="CACHED_NOT_NEW_MEASUREMENT",
                    cache_provenance={"snapshot_path": str(resolved), "snapshot_sha256": archive_sha,
                        "observed_at": observed.isoformat(), "original_age_hours": old_age,
                        "source_published_at": seed["published"], "cached_at": now_utc.isoformat()})
                rows.append(cached)
                snapshot_rows += 1
            if snapshot_rows:
                snapshot_index[str(resolved)] = {"snapshot_sha256": archive_sha,
                    "snapshot_path": str(resolved), "observed_at": observed.isoformat(),
                    "reused_record_count": snapshot_rows}
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            continue
    receipt["reused_record_count"] = len(rows)
    receipt["snapshots"] = list(snapshot_index.values())
    if rows:
        receipt["status"] = "USED"
    return rows, receipt


def topic_tokens(title):
    normalized = unescape(title).casefold().replace("’", "'")
    normalized = re.sub(r"'s\b", "", normalized).replace("'", "")
    return {word for word in re.findall(r"[^\W_]+", normalized) if len(word) >= 3 and not word.isdecimal()} - GENERIC


def response_pair(title):
    response = re.fullmatch(r"(.*?)\s+(?:responds? to|fires? back at|calls? out)\s+(.+)", title, re.IGNORECASE)
    if response:
        left = re.sub(r"\s+finally$", "", response[1], flags=re.IGNORECASE)
        right = re.split(r"['’]s\b|[!?|]", response[2], maxsplit=1)[0]
        right = re.sub(r"[^\w\s-]", "", right).strip()
        if left and right and len(left.split()) <= 4 and len(right.split()) <= 4:
            return left, right
    return None


def video_query(title):
    topical_title = QUOTED_TEASER.sub("", title)
    if topical_title != title:
        topical_title = re.sub(r"\b(?:forced to|agrees to|plans to)\s+\w+\b", " ", topical_title, flags=re.I)
        title = " ".join(topical_title.split())
    pair = response_pair(title)
    if pair:
        return " ".join(pair)
    reaction = re.search(r"\b(?:reacts? to|weighs in on)\s+(.+)", title, re.IGNORECASE)
    if reaction:
        parts = re.split(r"\s+(?:being|is|was|has|who|faces|over)\s+", reaction[1],
                         maxsplit=1, flags=re.IGNORECASE)
        subject = parts[0].rstrip("!?")
        if 1 <= len(subject.split()) <= 5:
            identifier = re.search(r"\b[A-Z]{2,}\b", parts[1]) if len(parts) > 1 else None
            if identifier:
                return f"{subject} {identifier[0]}"
            if len(topic_tokens(subject)) >= 2:
                return subject
    prefix, divider, _ = title.partition(":")
    if divider:
        subject = re.sub(r"\s+unfiltered\s*$", "", prefix, flags=re.IGNORECASE).strip()
        if 2 <= len(topic_tokens(subject)) <= 4:
            return subject
    names = [
        phrase for phrase in re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b", title)
        if topic_tokens(phrase)
    ]
    if len(title.split()) > 8 and len(names) >= 2:
        return " ".join(names[:3])
    return title


def video_leads(title, candidates):
    topic = topic_tokens(title)
    if not topic:
        return []
    leads = []
    seen = set()
    for row in candidates:
        video_id = row.get("video_id")
        if not all(row.get(key) for key in ("video_id", "title", "source_url", "uploader")):
            continue
        if video_id in CONTROL_IDS or video_id in seen or row.get("rights_screen", {}).get("status") == "BLOCKED_ACCESS":
            continue
        if re.search(r"\b(?:whatsapp status|type beat)\b", row["title"], re.IGNORECASE):
            continue
        candidate = topic_tokens(row["title"])
        matched = topic & candidate
        if len(matched) < min(2, len(topic)):
            continue
        if len(topic) == 1 and (len(next(iter(topic))) < 5 or not ENTERTAINMENT.search(row["title"])):
            continue
        seen.add(video_id)
        leads.append({**row, "matched_terms": sorted(matched)})
    leads.sort(key=lambda row: -len(row["matched_terms"]))
    return leads[:5]


def _trend_pool(trends, *, fresh_hours=None):
    entertainment_terms = [
        topic_tokens(row["title"]) for row in trends if row.get("source") == "google_news_za_klippingsa"
    ]
    tried = set()
    for trend in sorted(trends, key=lambda row: (-row["composite_rank"],
                                                -int(row.get("primary_creator_feed", row.get("publisher") in PRIMARY_CREATOR_FEEDS)))):
        if trend.get("source") in (None, "offline_cache") or trend.get("channel_fit") != "klippingsa":
            continue
        age = trend.get("age_hours")
        if fresh_hours is not None and (not isinstance(age, (float, int)) or not 0 <= age <= fresh_hours):
            continue
        title = " ".join(trend["title"].split())
        if SPORTS.search(title):
            continue
        if trend["source"] == "google_news_za_klippingsa" and not (
                DRAMA.search(title) and ENTERTAINMENT.search(title)):
            continue
        identity = frozenset(topic_tokens(QUOTED_TEASER.sub("", title)))
        if not identity or identity in tried:
            continue
        matched_news = len(identity) >= 2 and any(
            len(identity & terms) >= max(2, (len(identity) + 1) // 2) for terms in entertainment_terms
        )
        if trend["source"] not in {"google_news_za_klippingsa", "youtube_creator_feed"} and not (
                matched_news and DRAMA.search(title)):
            continue
        query = video_query(title)
        identity = frozenset(topic_tokens(query))
        if not identity or identity in tried:
            continue
        tried.add(identity)
        yield trend, title, query


def select_handoff(trends, search, *, expand=None, max_topics=10, shortlist_size=1, fresh_hours=None,
                   checkpoint=lambda _: None):
    intake_routing = os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1"
    result = {"status": "WAITING_FOR_TRENDS", "dossiers": [], "stories": [], "research_handoff": None}
    pool = list(_trend_pool(trends, fresh_hours=fresh_hours))
    result["candidate_pool"] = [{"title": title, "query": query, "score": trend["composite_rank"],
                                 "publisher": trend.get("publisher"), "velocity": trend.get("velocity"),
                                 **({"observation_status": trend["observation_status"],
                                     "cache_provenance": trend["cache_provenance"]}
                                    if trend.get("observation_status") == "CACHED_NOT_NEW_MEASUREMENT"
                                    else {})}
                                for trend, title, query in pool]
    shortlist = []
    checkpoint(result)
    for trend, title, query in pool[:max_topics]:
        try:
            # A configured creator-feed seed is already a concrete lead. Skip a
            # redundant broad search; acquire/verify its public metadata later.
            candidates = [] if intake_routing and trend.get("seed_video") else search(query)
        except Exception as exc:
            result["status"] = "VIDEO_SEARCH_UNAVAILABLE"
            result["stories"].append({"title": title, "outcome": result["status"], "reason": type(exc).__name__})
            checkpoint(result)
            if not trend.get("seed_video"):
                continue
            candidates = []
        if trend.get("seed_video"):
            seed = trend["seed_video"]
            full_metadata = next((row for row in candidates if row.get("video_id") == seed["video_id"]), {})
            candidates = [{**seed, **full_metadata}, *candidates]
        leads = video_leads(query, candidates)
        result["status"] = "RESEARCH_PENDING" if leads else "WAITING_FOR_RELEVANT_VIDEO"
        result["stories"].append({"title": title, "outcome": result["status"], "reason": f"{len(leads)} attributed video leads"})
        if leads:
            handoff = {
                "trend": trend,
                "video_query": query,
                "candidate_video": leads[0],
                "related_video_leads": leads[1:],
            }
            if expand is None:
                shortlist.append(handoff)
                result.update(shortlist=shortlist, research_handoff=shortlist[0])
                checkpoint(result)
                if len(shortlist) >= shortlist_size:
                    break
                continue
            research = expand(handoff)
            result["stories"][-1]["research"] = research
            if research["dossiers"]:
                result.update(status="DOSSIER_READY", dossiers=research["dossiers"], research_handoff=handoff)
                break
        checkpoint(result)
    if shortlist:
        result.update(status="RESEARCH_PENDING", research_handoff=shortlist[0], shortlist=shortlist,
                      discovered_count=len(pool), handed_off_count=len(shortlist),
                      unexamined_count=max(0, len(pool) - len(shortlist)))
    else:
        result.update(discovered_count=len(pool), handed_off_count=0, unexamined_count=len(pool))
    if expand is not None and not result["dossiers"] and any("research" in story for story in result["stories"]):
        result["status"] = "NO_RENDER_READY_DOSSIER"
    return result


def expand_native_handoff(pipeline, handoff):
    """Pass compatible video leads through the native evidence gates."""
    candidates = [handoff["candidate_video"], *handoff["related_video_leads"]]
    results = []
    for row in candidates:
        try:
            seconds = parse_duration(row["duration"]).total_seconds()
        except (KeyError, AttributeError, TypeError, ISO8601Error):
            seconds = 0
        url = row["source_url"]
        if not 28 <= seconds <= 55:
            results.append({"source_url": url, "reason": "NATIVE_RELEASE_REQUIRES_SHORT_SOURCE_WINDOW"})
            continue
        if row["video_id"] in CONTROL_IDS or url != "https://www.youtube.com/watch?v=" + row["video_id"]:
            continue
        seed = {
            "url": url, "canonical_url": url, "kind": "video", "title": row["title"],
            "outlet": row["uploader"], "author": row["uploader"],
            "published_at": row.get("published"), "duration": seconds,
        }
        identity = digest(["story_v2", "klippingsa", url])[:24]
        try:
            outcome = pipeline.process(identity, [seed], target_channel="klippingsa")
        except Deferred as exc:
            outcome = {"outcome": "DEFERRED", "reason": str(exc)}
        summary = {key: outcome.get(key) for key in ("outcome", "reason")}
        results.append({"source_url": url, **summary})
        if outcome.get("dossiers"):
            return {"status": "DOSSIER_READY", "dossiers": outcome["dossiers"], "attempts": results}
    return {"status": "NO_RENDER_READY_DOSSIER", "dossiers": [], "attempts": results}


def discover_recent(root, *, expand=None, report_path=None):
    storage = Storage(root)
    scout = TrendScout(cache_dir=storage.output("cache/trend_first"))
    trends = scout.fetch_live_trends(force_refresh=True)
    offline = bool(os.environ.get("SA_BOT_OFFLINE"))
    daily_policy = os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1"
    headlines, news_status = ([], "OFFLINE") if offline else news_context("klippingsa", days=7)
    news_lanes = {}
    if daily_policy and not offline:
        def fetch_news(query):
            return news_context("klippingsa", days=7,
                                query_override=f'("South Africa" OR Mzansi OR "South African") {query}')
        with ThreadPoolExecutor(max_workers=4) as workers:
            for name, (rows, status) in zip(DAILY_NEWS_QUERIES, workers.map(fetch_news, DAILY_NEWS_QUERIES.values())):
                headlines.extend(rows)
                news_lanes[name] = {"status": status, "headlines": len(rows)}
    now = dt.datetime.now(dt.timezone.utc)
    watchlist = load_watchlist(storage.root / "config/watchlist.yaml") if not offline else None
    feeds, coverage = ([], []) if offline else creator_signals(now, watchlist)
    cache_receipt = None
    if (not offline and watchlist is not None
            and os.environ.get("SA_BOT_KLIPPINGSA_DISCOVERY_FEED_CACHE") == "1"):
        empty_publishers = {row["publisher"] for row in coverage
            if isinstance(row, dict) and (row.get("status") != "PASS"
                                          or row.get("signals", 0) == 0)}
        cached_feeds, cache_receipt = _cached_creator_feed_rows(storage, watchlist, now,
            publishers=empty_publishers, source_hours=discovery_hours())
        feeds.extend(cached_feeds)
    trends.extend(feeds)
    for row in headlines:
        try:
            age = (now - parsedate_to_datetime(row["published"])).total_seconds() / 3600
        except (TypeError, ValueError):
            continue
        if not 0 <= age <= 168:
            continue
        title = row["title"].removesuffix(" - " + row["publisher"])
        trends.append(scout.calculate_story_score({
            **row, "title": title, "source": "google_news_za_klippingsa",
            "channel_fit": ("klippingsa" if daily_policy and DRAMA.search(title) and ENTERTAINMENT.search(title)
                            else scout.classify_channel_fit(title)), "age_hours": age,
            "speed_to_publish_score": 0.7,
        }))
    path = storage.output(report_path or ("research/trend_first/force-run-latest.json" if expand else
                                          "research/trend_first/latest.json"))
    from klippingsa_daily_slots import write_checkpoint

    intake_routing = os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1"
    primary_first = os.environ.get("SA_BOT_KLIPPINGSA_PRIMARY_STUDIOS_FIRST") == "1"
    result = select_handoff(trends, video_search_with_fallback(root, storage, primary=discover), expand=expand,
                            max_topics=24 if (daily_policy and primary_first) else 15 if daily_policy else 10 if expand else 6,
                            shortlist_size=24 if (intake_routing and primary_first and expand is None) else 15 if intake_routing and expand is None else 1 if expand else 3,
                            fresh_hours=discovery_hours() if daily_policy else None,
                            checkpoint=lambda partial: write_checkpoint(path, {**partial, "handoff_path": str(path)}))
    result["trend_checks"] = {
        "entertainment_news": news_status,
        "entertainment_news_lanes": news_lanes,
        "creator_feeds": coverage,
        "scout_sources": sorted({row["source"] for row in trends if row.get("source") not in (None, "offline_cache")}),
        "checked_at": now.isoformat(),
    }
    if daily_policy:
        result["trend_checks"]["fresh_pool"] = {"count": len(result["candidate_pool"]), "target": 15,
                                                  "max_age_hours": discovery_hours()}
    if cache_receipt is not None:
        pool_cached_count = sum(row.get("observation_status") == "CACHED_NOT_NEW_MEASUREMENT"
                                for row in result.get("candidate_pool", []))
        handoffs = result.get("shortlist") or ([result["research_handoff"]]
                    if isinstance(result.get("research_handoff"), dict) else [])
        handed_off_cached_count = sum(row.get("trend", {}).get("observation_status")
                    == "CACHED_NOT_NEW_MEASUREMENT" for row in handoffs)
        cache_receipt["cached_candidates_in_pool_count"] = pool_cached_count
        cache_receipt["handed_off_cached_count"] = handed_off_cached_count
        cache_receipt["unexamined_cached_count"] = max(0, pool_cached_count - handed_off_cached_count)
        cache_receipt["handoff_count_note"] = "Only explicit handed_off_count rows were sent to research; other cached leads remain unexamined."
        result["creator_feed_cache_fallback"] = cache_receipt
    result["handoff_path"] = str(path)
    write_json(path, result)
    return result
