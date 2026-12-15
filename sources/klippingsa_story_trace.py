"""Turn a discovered clip into an attributed research trail, one lead at a time."""
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import time
import sys
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from klippingsa_story_paths import Storage
from newsroom.common import write_json

from .klippingsa_source_evidence import verify_handoff
from .klippingsa_trending import CREATOR_CHANNELS, discover_recent, response_pair, topic_tokens, video_leads
from .youtube_intake import video_search_with_fallback


STORY_CUES = {
    "spark": re.compile(r"\b(?:started when|started because|first said|first brought up|goes back to|clip surfaced)\b", re.I),
    "escalation": re.compile(r"\b(?:after that|then (?:said|posted|called)|fired back|called me out)\b", re.I),
    "response": re.compile(r"\b(?:never (?:said|spoke)|didn['’]t (?:say|speak)|my response|respond to|let me explain)\b", re.I),
}
UPDATE_CUE = re.compile(
    r"\b(?:today|yesterday|this (?:morning|week)|hours? ago|days? ago|"
    r"just (?:posted|said|responded|released)|new (?:post|response|statement|update))\b", re.I,
)
REFERENCE = re.compile(
    r"\b(?i:on|at|with|about|mentioned|called|from|by)\s+"
    r"((?:[A-Z][\w-]+)(?:\s+[A-Z][\w-]+){0,2})"
)
NAMED_FORMAT = re.compile(
    r"\b(?:on|from|at|over)\s+(?:the\s+)?([a-z][\w-]*(?:\s+[a-z][\w-]*){0,2})\s+"
    r"(?:podcast|livestream|show|event|interview|episode)\b", re.I
)
SOURCE_CUES = re.compile(r"\b(?:episode|interview|livestream|podcast|posted|said|told)\b", re.I)
NETWORK = re.compile(r"\b(?:on|from|to|called)\s+(?:the\s+)?([\w-]+(?:\s+[\w-]+){0,2})\s+network\b", re.I)
EPISODE = re.compile(r"\bepisode\s+\d{1,4}\b", re.I)


def _followups(sources, topic):
    """Every proposed follow-up points to the actual words that prompted it."""
    known = topic_tokens(topic)
    seen = set()
    for source in sources:
        lines = source["lines"]
        for index, line in enumerate([*lines, *source.get("caption_search_clues", [])]):
            text = " ".join(line["text"].split())
            named_format = [m[1] for m in NAMED_FORMAT.finditer(text) if topic_tokens(m[1]) - known]
            anchors = list(dict.fromkeys([*named_format, *(
                m[1] for m in REFERENCE.finditer(text) if topic_tokens(m[1]) - known
            )]))
            network = NETWORK.search(text)
            linked_network = network and any(
                SequenceMatcher(None, word, name).ratio() >= .75
                for word in topic_tokens(network[1]) for name in known if min(len(word), len(name)) >= 4
            )
            if not (linked_network or anchors or SOURCE_CUES.search(text) or any(cue.search(text) for cue in STORY_CUES.values())):
                continue
            terms = sorted(set().union(*(topic_tokens(anchor) for anchor in anchors)) - known)
            excerpt = " ".join(text.split()[:12])
            if len(excerpt.split()) < 4 and not terms:
                continue
            if linked_network:
                query = f"{topic} podcast network original discussion"
                terms = ["network"]
            elif anchors:
                query = f"{topic} {' '.join(anchors[:2])} original podcast"
            else:
                query = f'{topic} "{excerpt}"'
            identity = frozenset(topic_tokens(query))
            if identity in seen:
                continue
            seen.add(identity)
            context = " ".join(item["text"] for item in lines[max(0, index - 1):index + 2]) if index < len(lines) else text
            priority = (4 * bool(linked_network) + 3 * bool(named_format)
                        + 2 * (line.get("basis") == "PUBLIC_ARTICLE_LEAD")
                        + 2 * any(cue.search(context) for cue in STORY_CUES.values())
                        + bool(SOURCE_CUES.search(context)) + bool(known & topic_tokens(context)))
            start = line.get("start")
            yield {"kind": "reference" if anchors or linked_network else "quote", "query": query,
                   "match_terms": terms or sorted(topic_tokens(excerpt) - known),
                   "reference_phrases": anchors[:2],
                   "from_url": source["url"], "excerpt": text,
                   "context_priority": priority,
                   "basis": line.get("basis", "SOURCE_AUDIO_ASR"),
                   "source_start": round(source.get("source_time_offset", 0) + start, 3) if start is not None else None}


def _context_references(fetcher, url):
    article = fetcher.fetch_article(url, include_provenance=True)
    if article.get("status") != "ok":
        return [], []
    posts = []
    for link in article.get("outbound_links", []):
        parsed = urlsplit(link)
        host = parsed.hostname
        path = parsed.path
        if parsed.scheme != "https":
            continue
        if ((host in {"x.com", "twitter.com", "www.x.com", "www.twitter.com"} and "/status/" in path)
                or (host in {"instagram.com", "www.instagram.com"} and path.startswith(("/p/", "/reel/")))
                or (host in {"tiktok.com", "www.tiktok.com"} and "/video/" in path)
                or (host in {"www.youtube.com", "youtube.com"} and path.startswith(("/watch", "/shorts/")))
                or host == "youtu.be"):
            posts.append(parsed._replace(fragment="", query=parsed.query if path == "/watch" else "").geturl())
    sentences = re.split(r"(?<=[.!?])\s+|\n+", article.get("analysis_text", ""))
    lines = [{"text": line.strip()[:350], "basis": "PUBLIC_ARTICLE_LEAD"}
             for line in sentences if SOURCE_CUES.search(line) or NETWORK.search(line)]
    return lines[:25], list(dict.fromkeys(posts))[:8]


def _public_post_metadata(url):
    import yt_dlp

    if not re.fullmatch(r"https://(?:www\.)?(?:x|twitter)\.com/[A-Za-z0-9_]+/status/\d+", url):
        return None

    class Quiet:
        def debug(self, _: str): pass
        def warning(self, _: str): pass
        def error(self, _: str): pass

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "cachedir": False, "skip_download": True,
                           "socket_timeout": 8, "retries": 0, "extractor_retries": 0, "logger": Quiet()}) as client:
        value = client.extract_info(url, download=False)
    return {"title": value.get("title") or "", "upload_date": value.get("upload_date"),
            "publisher": value.get("uploader"), "source_url": url,
            "duration": value.get("duration"), "uploader_handle": value.get("uploader_id")}


def _numbered_episode(topic, post, article_lines):
    episode = EPISODE.search(post["title"])
    if not episode:
        return None
    handle = urlsplit(post["source_url"]).path.split("/")[1]
    normalized = re.sub(r"[^a-z0-9]", "", handle.casefold())
    if normalized not in re.sub(r"[^a-z0-9]", "", topic.casefold()):
        return None
    remaining = [term for term in sorted(topic_tokens(topic)) if term not in normalized]
    if not remaining or not set(remaining) & topic_tokens(post["title"]):
        return None
    text = max((item["text"] for item in article_lines),
               key=lambda line: len(set(remaining) & topic_tokens(line)), default="")
    return {"kind": "numbered_episode", "query": f"{handle.replace('_', ' ')} {episode[0]} addressing {' '.join(remaining)}",
            "match_terms": remaining, "episode_number": episode[0].split()[-1],
            "from_url": post["source_url"], "basis": "PUBLIC_CREATOR_POST", "excerpt": text,
            "reference_phrases": [match[1] for match in NAMED_FORMAT.finditer(text)]}


def _rank_research_videos(topic, inquiry, candidates):
    """Use real reference words and make room for generic titles on a participant's feed."""
    leads = video_leads(topic, candidates)
    anchors = set(inquiry["match_terms"])
    names = topic_tokens(topic)
    participant_channels = {channel for name, channel in CREATOR_CHANNELS.items()
                            if topic_tokens(name) and topic_tokens(name) <= names}
    if not anchors and inquiry["kind"] not in {"origin", "response"}:
        return leads

    def rank(candidate):
        title = topic_tokens(candidate.get("title", ""))
        description = topic_tokens(candidate.get("description", ""))
        direct = int(candidate.get("uploader_id") in participant_channels)
        reply_title = bool(re.search(r"\b(?:addresses|answers|responds?|reply)\b", candidate.get("title", ""), re.I))
        numbered = EPISODE.search(candidate.get("title", ""))
        exact_episode = bool(numbered and numbered[0].split()[-1] == inquiry.get("episode_number"))
        return int(exact_episode) * 8 + len(anchors & title) * 4 + len(anchors & description) * 2 + direct * 3 + len(names & title) + int(reply_title)

    for candidate in candidates:
        if not candidate.get("source_url") or not candidate.get("uploader") or candidate in leads:
            continue
        if candidate.get("rights_screen", {}).get("status") == "BLOCKED_ACCESS":
            continue
        words = topic_tokens(candidate.get("title", ""))
        matching_anchor = bool(anchors) and len(anchors & words) >= min(2, len(anchors))
        is_participant = candidate.get("uploader_id") in participant_channels
        if matching_anchor or (is_participant and re.search(r"\b(?:episode|responds?|addresses?|reply)\b", candidate.get("title", ""), re.I)):
            leads.append(candidate)
    return sorted(leads, key=rank, reverse=True)


def trace_handoff(root, handoff, *, search=None, context_search=None, article_references=None, post_metadata=None,
                  verify=verify_handoff, now=None, followup_limit=5, checkpoint_path=None, initial_capture=None):
    """Search for the origin, reply and fresh updates, following references found in speech."""
    storage = Storage(root)
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Africa/Johannesburg"))
    if not 0 <= followup_limit <= 10:
        raise ValueError("Follow-up budget must be between zero and ten")
    if search is None:
        search = video_search_with_fallback(root, storage)

    topic = handoff["video_query"]
    day = now.date().isoformat()
    recent_from = (now.date() - timedelta(days=6)).isoformat()
    output = storage.output("research/story_trace") / uuid4().hex[:12] / "timeline.json"
    if checkpoint_path is not None:
        output = storage.output(checkpoint_path)
    report = {"status": "RESEARCH_IN_PROGRESS", "topic": handoff["trend"]["title"], "search_anchor": topic,
              "seed_url": handoff["candidate_video"]["source_url"], "queries": [], "source_checks": [],
              "timeline": [], "gaps": [], "recent_search": {"from": recent_from, "through": day,
              "searched": False, "dated_source_urls": []}, "report_path": str(output)}
    sources = {}
    context_sources = {}
    tried_videos = set()
    post_queries = []
    captured_post = False

    def snapshot():
        report["timeline"] = []
        recent = set()
        for source in sorted(sources.values(), key=lambda item: (item["published"], item["url"])):
            offset = source.get("source_time_offset", 0)
            passages = [{"start": round(offset + line["start"], 3), "end": round(offset + line["end"], 3),
                         "text": line["text"], "research_cues": [role for role, cue in STORY_CUES.items() if cue.search(line["text"])]}
                        for line in source["lines"]]
            report["timeline"].append({"source_url": source["url"], "publisher": source["publisher"],
                                       "published": source["published"], "event_date": None,
                                       "title": source.get("public_title"),
                                       "matched_topic_terms": source.get("matched_terms", []),
                                       "matched_reference_terms": source.get("matched_reference_terms", []),
                                       "media_sha256": source["media_sha256"], "transcript_sha256": source["transcript_sha256"],
                                       **({"intake_admission": source["intake_admission"]}
                                          if source.get("intake_admission") else {}),
                                       "passages": passages})
            if recent_from <= source["published"][:10] <= day:
                recent.add(source["url"])
        report["recent_search"]["dated_source_urls"] = sorted(recent)
        from klippingsa_daily_slots import write_checkpoint
        write_checkpoint(output, report)

    def capture(candidate_handoff, known_result=None):
        rows = [candidate_handoff["candidate_video"], *candidate_handoff["related_video_leads"]]
        tried_videos.update(row["video_id"] for row in rows[:3])
        result = known_result if known_result is not None else verify(root, candidate_handoff)
        report["source_checks"].append({key: result[key] for key in ("status", "attempts", "report_path")})
        for source in [*result["sources"], *result["attributed_sources"]]:
            sources[(source["url"], source.get("source_time_offset", 0))] = source
        snapshot()
        return any(row["status"] == "PROVIDER_ACCESS_CHALLENGE" for row in result["attempts"])

    blocked = capture(handoff, initial_capture)
    pair = response_pair(report["topic"])
    reply_query = f'"{pair[1]}" "{pair[0]}" response full interview' if pair else f"{topic} response full interview"
    pending = [
        {"kind": "origin", "query": f"{topic} original first exchange podcast", "match_terms": []},
        {"kind": "response", "query": reply_query, "match_terms": []},
        {"kind": "recent", "query": f"{topic} response", "match_terms": []},
    ]
    tried_queries = set()
    for index in range(followup_limit):
        if blocked:
            break
        fresh = [lead for lead in _followups([*sources.values(), *context_sources.values()], topic)
                 if lead["query"] not in tried_queries]
        # Leave room for iterative leads and independent checks for the origin and reply.
        planned = {0: "recent", 2: "origin", 4: "response"}.get(index)
        inquiry = next((lead for lead in post_queries if lead["query"] not in tried_queries), None)
        if inquiry is None:
            inquiry = next((lead for lead in pending if lead["kind"] == planned), None)
        if inquiry is None:
            inquiry = next(iter(sorted(fresh, key=lambda lead: (lead["kind"] != "reference", -lead["context_priority"]))), None)
        if inquiry is None:
            if not pending:
                break
            inquiry = pending[0]
        if inquiry in pending:
            pending.remove(inquiry)
        tried_queries.add(inquiry["query"])
        row = {**inquiry, "status": "STARTED", "candidate_urls": []}
        report["queries"].append(row)
        try:
            if inquiry["kind"] == "recent":
                row["published_after"] = f"{recent_from}T00:00:00+02:00"
                candidates = search(inquiry["query"], published_after=row["published_after"])
            else:
                candidates = search(inquiry["query"])
        except Exception as exc:
            row.update(status="SEARCH_UNAVAILABLE", reason=type(exc).__name__)
            continue
        if inquiry["kind"] == "recent":
            report["recent_search"]["searched"] = True
            if any(candidate.get("metadata_basis") == "PUBLIC_SEARCH_UNDATED" for candidate in candidates):
                report["recent_search"]["provider_filter"] = "DATE_REQUIRES_SOURCE_READBACK"
        if inquiry.get("reference_phrases") and inquiry.get("basis") == "PUBLIC_ARTICLE_LEAD":
            alternate = " ".join(inquiry["reference_phrases"]) + " original podcast"
            if alternate.casefold() != inquiry["query"].casefold():
                try:
                    candidates = [*search(alternate), *candidates]
                    row["show_search"] = alternate
                except Exception as exc:
                    row["show_search_error"] = type(exc).__name__
        candidates = list({candidate["video_id"]: candidate for candidate in candidates
                           if candidate["video_id"] not in tried_videos}.values())
        leads = _rank_research_videos(topic, inquiry, candidates)
        row.update(status="SEARCHED", candidate_urls=[candidate["source_url"] for candidate in leads[:5]])
        captured = None
        if leads:
            lead = leads[0]
            phrases = [re.findall(r"\b\w+\b", phrase.casefold()) for phrase in inquiry.get("reference_phrases", [])]
            title_terms = sorted(topic_tokens(lead["title"]) - {"episode", "address", "addresses", "returns"})
            context = inquiry.get("excerpt", "")
            context_terms = sorted(topic_tokens(context) - topic_tokens(topic))
            if context_terms:
                phrases.append(context_terms)
            blocked = capture({**handoff, "candidate_video": lead, "related_video_leads": [],
                               "audio_search_terms": [inquiry["match_terms"], *phrases, title_terms],
                               "audio_reference_context": context})
            captured = next((source for (url, _), source in sources.items() if url == lead["source_url"]), None)
        if (context_search is not None and inquiry["kind"] in {"origin", "reference"}
                and not (captured and captured.get("matched_terms"))):
            try:
                context = context_search(inquiry["query"])
                row["public_context_leads"] = [
                    {"title": item["title"], "source_url": item.get("canonical_url") or item["url"],
                     "basis": "PUBLIC_SEARCH_LEAD"} for item in context[:5]
                ]
            except Exception as exc:
                row["context_search_error"] = type(exc).__name__
            if article_references is not None:
                for item in row.get("public_context_leads", [])[:1]:
                    url = item["source_url"]
                    if url in context_sources:
                        continue
                    try:
                        lines, posts = article_references(url)
                        context_sources[url] = {"url": url, "lines": lines}
                        item["embedded_public_posts"] = posts
                        if post_metadata is not None:
                            item["post_metadata"] = []
                            for post_url in posts[:2]:
                                try:
                                    post = post_metadata(post_url)
                                except Exception as exc:
                                    item["post_metadata"].append({"source_url": post_url, "error": type(exc).__name__})
                                    continue
                                if post:
                                    item["post_metadata"].append(post)
                                    query = _numbered_episode(topic, post, lines)
                                    if query:
                                        post_queries.append(query)
                                    elif (not captured_post and not blocked and post.get("publisher")
                                          and 0 < (post.get("duration") or 0) <= 600
                                          and len(topic_tokens(topic) & topic_tokens(post["title"])) >= 2):
                                        captured_post = True
                                        post_row = {**post, "video_id": post_url.rsplit("/", 1)[-1],
                                                    "uploader": post["publisher"], "source_kind": "public_post"}
                                        post_context = {"audio_reference_context": " ".join(
                                            line["text"] for line in lines[:4]),
                                            "audio_search_terms": [sorted(topic_tokens(post["title"]) & topic_tokens(topic))]}
                                        blocked = capture({**handoff, **post_context, "candidate_video": post_row,
                                                           "related_video_leads": []})
                                        captured = sources.get((post_url, 0))
                                        if (not blocked and captured and not captured.get("matched_terms")
                                                and post["duration"] > 180):
                                            blocked = capture({**handoff, **post_context, "related_video_leads": [],
                                                               "candidate_video": {**post_row, "source_time_offset": 95}})
                    except Exception as exc:
                        item["article_error"] = type(exc).__name__
        snapshot()
    for role in STORY_CUES:
        if not any(role in passage["research_cues"] for source in report["timeline"] for passage in source["passages"]):
            report["gaps"].append(f"No attributed passage located for the {role}.")
    if not report["recent_search"]["dated_source_urls"]:
        report["gaps"].append("No recent source captured. Coverage is limited to the recorded searches.")
    report["status"] = "RESEARCH_DRAFT" if sources else ("SOURCE_ACCESS_HELD" if blocked else "NO_SOURCE_AUDIO")
    snapshot()
    return report


def _published_topics(storage):
    """Read verified release history, including receipts written before topic metadata."""
    history = []
    legacy = {}
    for path in storage.output("reports/story_release").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        if record.get("status") != "VERIFIED_PUBLIC":
            continue
        released = record.get("public_at") or datetime.fromtimestamp(
            path.stat().st_mtime, ZoneInfo("Africa/Johannesburg")).isoformat()
        entry = {"released": released[:10], "sources": set(record.get("story_source_urls") or []),
                 "anchor": topic_tokens(record.get("story_anchor") or "")}
        if record.get("source_url"):
            entry["sources"].add(record["source_url"])
        if not entry["sources"]:
            legacy[record["media_sha256"]] = entry
        history.append(entry)
    if legacy:
        for path in storage.output("renders").glob("*/receipt.json"):
            receipt = json.loads(path.read_text(encoding="utf-8-sig"))
            found = next((legacy[row["sha256"]] for row in receipt.get("rendered", [])
                          if row.get("sha256") in legacy), None)
            if found is not None:
                edl = json.loads(path.with_name("edl.json").read_text(encoding="utf-8-sig"))
                found["sources"].update(row["original_url"] for row in edl["sources"])
        timelines = sorted(storage.output("research/story_trace").glob("*/timeline.json"),
                           key=lambda path: path.stat().st_mtime, reverse=True)
        for path in timelines:
            pending = [item for item in legacy.values() if not item["anchor"] and item["sources"]]
            if not pending:
                break
            recorded = datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo("Africa/Johannesburg")).date().isoformat()
            timeline = json.loads(path.read_text(encoding="utf-8-sig"))
            if timeline.get("status") != "RESEARCH_DRAFT":
                continue
            urls = {row["source_url"] for row in timeline["timeline"]}
            for item in pending:
                if recorded <= item["released"] and urls & item["sources"]:
                    item["anchor"] = topic_tokens(timeline["search_anchor"])
    return history


def _candidate_evidence(handoff, report, history, *, require_relevant=False):
    timeline = report["timeline"]
    anchor = topic_tokens(handoff["video_query"])
    urls = {row["source_url"] for row in timeline}
    urls.add(handoff["candidate_video"]["source_url"])
    covered = [item for item in history if (not item["anchor"] and urls & item["sources"]) or
               (len(anchor & item["anchor"]) >= 2 and
                len(anchor & item["anchor"]) == min(len(anchor), len(item["anchor"])))]
    seen = set().union(*(item["sources"] for item in covered))
    recent = set(report["recent_search"]["dated_source_urls"])
    relevant = [row for row in timeline if row.get("matched_topic_terms") or row.get("matched_reference_terms")]
    updates = set()
    if covered:
        latest_release = max(item["released"] for item in covered)
        for row in relevant:
            if row["source_url"] not in recent - seen or row["published"][:10] <= latest_release:
                continue
            if (row.get("event_date") or "") >= latest_release or any(
                    passage.get("research_cues") and UPDATE_CUE.search(passage["text"])
                    for passage in row["passages"]):
                updates.add(row["source_url"])
    cues = {cue for row in relevant for passage in row.get("passages", [])
            for cue in passage.get("research_cues", [])}
    summary = {"title": handoff["trend"]["title"], "trace_path": report["report_path"],
               "research_status": report["status"],
               "stage_timings_sec": report.get("stage_timings_sec", {}),
               "sources": len(timeline), "relevant_sources": len({row["source_url"] for row in relevant}),
               "recent_sources": len(recent), "story_cues": sorted(cues),
               "previously_covered": bool(covered), "verified_update_urls": sorted(updates)}
    summary["status"] = ("COVERED_NO_VERIFIED_UPDATE" if covered and not updates else
                         "EVIDENCE_DRAFT_READY" if relevant or (timeline and not require_relevant) else
                         "NO_TOPIC_VERIFIED_IN_AUDIO" if timeline else report["status"])
    # Attributed audio is a research input, not proof of the discovery headline.
    # Let the optional semantic editor assess it before lexical topic ranking
    # discards it. This remains a DEV preview route, never native delivery.
    pending = (not covered and not relevant and
        os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED") == "1" and
        os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1" and any(
            row.get("intake_admission", {}).get("status") == "PASS"
            and row.get("intake_admission", {}).get("basis") == "CONFIGURED_SA_CHANNEL_ID"
            and row.get("media_sha256") and row.get("transcript_sha256") and row.get("passages")
            for row in timeline))
    if pending:
        summary.update(status="SOURCE_LED_REVIEW_PENDING", topic_audio_verified=False)
        report["source_led_review_pending"] = True
    if covered:
        report["eligible_source_urls"] = sorted(updates)
    relevant_recent = any(row["source_url"] in recent for row in relevant)
    rank = (bool(updates or relevant_recent), len(cues), summary["relevant_sources"],
            len({row.get("publisher") for row in relevant if row.get("publisher")}),
            handoff["trend"].get("composite_rank", 0))
    return rank, summary


def _trace_public_context(root, handoff, *, followup_limit=5, checkpoint_path=None, initial_capture=None):
    from .http_safe import SafeFetcher
    from .search_router import SearchRouter
    from .windows_tls import WindowsTLS

    storage = Storage(root)
    fetcher = SafeFetcher(storage.output("cache/story_trace_http"),
                          transport=WindowsTLS(storage.root) if os.name == "nt" else None)

    def public_context(query):
        return SearchRouter(root).search(query, "klippingsa_public_context", "C", collect_all=True,
                                         allow_providers={"google_news"}, max_results=5, budget_seconds=10)

    return trace_handoff(root, handoff, context_search=public_context,
                         article_references=lambda url: _context_references(fetcher, url),
                         post_metadata=_public_post_metadata, followup_limit=followup_limit,
                         checkpoint_path=checkpoint_path, initial_capture=initial_capture)


def _worker_exit(storage, args, log_path, seconds):
    with log_path.open("wb") as output:
        command = [sys.executable, "-B", "-m", "sources.klippingsa_story_trace", *map(str, args)]
        with subprocess.Popen(command, cwd=storage.root, stdout=output, stderr=subprocess.STDOUT) as worker:
            try:
                return worker.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                try:
                    if os.name == "nt":
                        subprocess.run(["taskkill.exe", "/PID", str(worker.pid), "/T", "/F"],
                                       capture_output=True, timeout=15)
                except (OSError, subprocess.SubprocessError):
                    pass
                finally:
                    if worker.poll() is None:
                        worker.kill()
                    worker.wait(timeout=15)
                return None


def _budgeted_discovery(storage, *, seconds):
    folder = storage.output("research/story_trace_workers") / uuid4().hex
    folder.mkdir(parents=True)
    result = folder / "discovery.json"
    start = monotonic()
    code = _worker_exit(storage, ("--discover", result), folder / "worker.log", seconds)
    timing = {"discovery": round(monotonic() - start, 3)}
    if code == 0 and result.is_file():
        return {**json.loads(result.read_text(encoding="utf-8")), "stage_timings_sec": timing}
    partial = (json.loads(result.read_text(encoding="utf-8")) if result.is_file() else
               {"dossiers": [], "stories": [], "candidate_pool": []})
    return {**partial, "status": "DISCOVERY_TIMEOUT" if code is None else "DISCOVERY_FAILED",
            "stage_timings_sec": timing, "worker_log": str(folder / "worker.log")}


def _budgeted_trace(storage, handoff, *, seconds=600, acquisition_seconds=900):
    folder = storage.output("research/story_trace_workers") / uuid4().hex
    folder.mkdir(parents=True)
    request = folder / "handoff.json"
    result = folder / "result.json"
    write_json(request, handoff)
    evidence = folder / "acquisition.json"
    start = monotonic()
    acquisition = _worker_exit(storage, ("--acquire", request, evidence), folder / "acquisition.log", acquisition_seconds)
    timings = {"acquisition": round(monotonic() - start, 3)}
    observed = json.loads(evidence.read_text(encoding="utf-8")) if evidence.is_file() else {}
    if not observed or (acquisition is None and not (observed.get("sources") or observed.get("attributed_sources"))):
        return {"status": "ACQUISITION_TIMEOUT" if acquisition is None else "NO_VERIFIED_SOURCE",
                "acquisition_attempts": observed.get("attempts", []), "stage_timings_sec": timings,
                "report_path": str(evidence) if observed else str(folder), "timeline": [],
                "recent_search": {"dated_source_urls": []}}
    start = monotonic()
    code = _worker_exit(storage, (request, result, evidence), folder / "worker.log", seconds)
    timings["enrichment"] = round(monotonic() - start, 3)
    metadata = {"stage_timings_sec": timings, "acquisition_timed_out": acquisition is None}
    if code != 0 or not result.is_file():
        status = "RESEARCH_TIMEOUT" if code is None else "RESEARCH_FAILED"
        partial_path = folder / "trace.json"
        if partial_path.is_file():
            partial = json.loads(partial_path.read_text(encoding="utf-8"))
            return {**partial, **metadata, "status": status, "enrichment_timed_out": code is None, "worker_exit_code": code}
        return {**metadata, "status": status, "report_path": str(folder), "timeline": [],
                "recent_search": {"dated_source_urls": []}}
    return {**json.loads(result.read_text(encoding="utf-8")), **metadata}


def research_recent(root, *, handoffs_override=None):
    daily_policy = os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1"
    if daily_policy:
        from klippingsa_daily_slots import load_schedule

        storage = Storage(root)
        _, limits = load_schedule(root)
        discovery = ({"status": "RESEARCH_PENDING", "candidate_pool": [],
                      "shortlist": list(handoffs_override), "ranked_topics": []}
                     if handoffs_override is not None else _budgeted_discovery(storage, seconds=limits["discovery"]))
    elif handoffs_override is not None:
        discovery = {"status": "RESEARCH_PENDING", "candidate_pool": [],
                     "shortlist": list(handoffs_override), "ranked_topics": []}
    else:
        discovery = discover_recent(root)
    shortlist = discovery.get("shortlist") or []
    if not shortlist and discovery.get("research_handoff"):
        shortlist = [discovery["research_handoff"]]
    if shortlist:
        storage = Storage(root)
        history = _published_topics(storage)

        def investigate(handoff):
            try:
                return (_budgeted_trace(storage, handoff, seconds=limits["enrichment"], acquisition_seconds=limits["acquisition"])
                        if daily_policy else _trace_public_context(root, handoff))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                return {"status": "RESEARCH_FAILED", "report_path": None, "timeline": [],
                        "recent_search": {"dated_source_urls": []}, "failure": type(exc).__name__}

        ranked = []
        comparisons = []
        queue_mode = os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1"
        queue_path = None
        queue_run_id = uuid4().hex
        completed = set()
        pending = list(shortlist)
        if os.environ.get("SA_BOT_KLIPPINGSA_PRIMARY_STUDIOS_FIRST") == "1":
            from .klippingsa_trending import PRIMARY_CREATOR_FEEDS

            def _priority_key(h):
                trend = h.get("trend") or {}
                cand = h.get("candidate_video") or {}
                title = str(
                    trend.get("topic")
                    or trend.get("title")
                    or cand.get("public_title")
                    or cand.get("title")
                    or h.get("topic")
                    or ""
                )
                publisher = str(cand.get("publisher") or trend.get("publisher") or "")
                is_primary = bool(
                    trend.get("primary_creator_feed") is True
                    or cand.get("primary_creator_feed") is True
                    or publisher in PRIMARY_CREATOR_FEEDS
                )
                not_watchalong = not re.search(
                    r"\b(?:watchalong|premiership|betway|matchday|highlights|live stream|6pm\s+today|7pm\s+today|8pm\s+today|premiere|coming\s+soon)\b",
                    title, re.I,
                )
                is_core_podcast_studio = publisher in {"MacG", "L-Tido"} or bool(
                    re.search(r"\b(?:podcast\s+and\s+chill|macg|sol\s+phenduka|l-tido)\b", title, re.I)
                )
                not_music_pulse_panel = not re.search(r"\bmusic\s+pulse\b", title, re.I)
                flagship_show = publisher in {"MacG", "L-Tido"} or bool(
                    re.search(r"\b(?:podcast\s+and\s+chill|macg\s*&\s*sol|l-tido|episode\s+\d+)\b", title, re.I)
                )
                flagship_debate = bool(re.search(
                    r"\b(?:podcast\s+and\s+chill|macg\s*&\s*sol|music\s+pulse|l-tido|defends|slams|slamming|exposes|exposed|calls\s+out|beef|vs\.?|drama|laughs\s+off|weighs\s+in|reacts|in\s+danger)\b",
                    title, re.I,
                ))
                focused_single_topic = title.count("|") <= 1
                return (
                    is_primary,
                    not_watchalong,
                    is_core_podcast_studio,
                    not_music_pulse_panel,
                    focused_single_topic,
                    flagship_debate,
                    flagship_show,
                )

            pending.sort(key=_priority_key, reverse=True)
        if queue_mode:
            queue_path = storage.output(f"research/trend_first/queue-{queue_run_id}.json")
        deadline = time.monotonic() + 3600 if queue_mode else float("inf")
        while pending and time.monotonic() < deadline:
            batch, pending = pending[:3], pending[3:]
            if daily_policy:
                with ThreadPoolExecutor(max_workers=3) as workers:
                    reports = list(workers.map(investigate, batch))
            else:
                reports = list(map(investigate, batch))
            for handoff, report in zip(batch, reports):
                rank, summary = _candidate_evidence(handoff, report, history, require_relevant=daily_policy)
                comparisons.append(summary)
                completed.add(_handoff_queue_id(handoff))
                if summary["status"] in {"EVIDENCE_DRAFT_READY", "SOURCE_LED_REVIEW_PENDING"}:
                    ranked.append((rank, handoff, report))
            ranked.sort(key=lambda item: item[0], reverse=True)
            if queue_mode:
                _save_queue_state(queue_path, queue_run_id, completed_ids=sorted(completed), pending=pending,
                    comparisons=comparisons, ranked=[{"rank": rank, "handoff": handoff, "trace": report}
                    for rank, handoff, report in ranked], deadline_exhausted=time.monotonic() >= deadline)
            if ranked:
                break
        ranked.sort(key=lambda item: item[0], reverse=True)
        comparison_path = storage.output("research/trend_first/compared-latest.json")
        write_json(comparison_path, {"handoff_path": discovery.get("handoff_path"), "comparisons": comparisons,
                                    "ranked_topics": [item[2]["topic"] for item in ranked]})
        discovery.update(discovery_status=discovery["status"], comparisons=comparisons,
                         comparison_path=str(comparison_path),
                         ranked_topics=[{"handoff": handoff, "trace": report} for _, handoff, report in ranked],
                         pending_handoffs=pending if queue_mode else [],
                         pending_research_count=len(pending) if queue_mode else 0,
                         discovered_count=discovery.get("discovered_count", len(discovery.get("candidate_pool") or [])),
                         handed_off_count=discovery.get("handed_off_count", len(shortlist)),
                         unexamined_count=discovery.get("unexamined_count", max(0, len(discovery.get("candidate_pool") or []) - len(completed))),
                         research_queue_path=str(queue_path) if queue_path else None,
                         research_queue_run_id=queue_run_id if queue_mode else None,
                         research_queue_deadline=deadline if queue_mode else None)
        if ranked:
            _, handoff, report = ranked[0]
            discovery.update(status=report["status"], story_trace=report, research_handoff=handoff)
        elif queue_mode and pending:
            discovery.update(status="RESEARCH_QUEUE_PENDING", research_handoff=None,
                             pending_research_count=len(pending), research_queue_path=str(queue_path))
        else:
            discovery.update(status="NO_ELIGIBLE_STORY", research_handoff=None)
    return discovery


def _handoff_queue_id(handoff):
    video = handoff.get("candidate_video") or {}
    return str(video.get("video_id") or handoff.get("video_query") or
               (handoff.get("trend") or {}).get("title") or "unknown")


def _save_queue_state(path, run_id, **updates):
    state = {}
    if path and path.is_file():
        try:
            prior = json.loads(path.read_text(encoding="utf-8"))
            if prior.get("run_id") == run_id:
                state.update(prior)
            else:
                raise ValueError("RESEARCH_QUEUE_RUN_ID_MISMATCH")
        except (OSError, TypeError):
            pass
    state.update(updates)
    state["run_id"] = run_id
    write_json(path, state)


def run_ranked_topics(root, pipeline, discovery, *, expand, review, release, run_native, review_batch=None):
    """Try the next ranked topic after a hold, stopping before any second delivery attempt."""
    attempts = []
    result = {key: discovery.get(key) for key in ("status", "handoff_path", "comparison_path", "comparisons")}
    result["researched_count"] = len(result.get("comparisons") or [])
    result["candidate_pool_size"] = len(discovery.get("candidate_pool") or [])
    result["topic_attempts"] = attempts
    candidates = list(discovery.get("ranked_topics", []))
    pending_handoffs = list(discovery.get("pending_handoffs", []))
    reviewed = set()
    completed_research_ids = []
    queue_value = discovery.get("research_queue_path")
    queue_path = Storage(root).input(queue_value) if queue_value else None
    try:
        if queue_path and queue_path.is_file():
            state = json.loads(queue_path.read_text(encoding="utf-8"))
            if state.get("run_id") == discovery.get("research_queue_run_id"):
                reviewed = set(state.get("reviewed_ids", []))
                completed_research_ids = list(state.get("completed_ids", []))
                if "comparisons" in state:
                    result["comparisons"] = list(state["comparisons"])
                    result["researched_count"] = len(result["comparisons"])
                candidates = list(state.get("ranked", [])) + candidates
                if "pending" in state:
                    pending_handoffs = list(state["pending"])
            else:
                # A stale file is not this run's resumable state; never overwrite it.
                queue_path = None
    except (OSError, TypeError):
        pass
    queue_mode = os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1"
    deadline = discovery.get("research_queue_deadline") or time.monotonic() + 3600
    index = 0
    while True:
        while index < len(candidates):
            candidate = candidates[index]
            index += 1
            handoff, trace = candidate["handoff"], candidate["trace"]
            candidate_id = _handoff_queue_id(handoff)
            if queue_mode and candidate_id in reviewed:
                continue
            attempt = {"title": trace["topic"], "trace_path": trace["report_path"]}
            attempts.append(attempt)
            if review_batch is not None:
                try:
                    batch = review_batch(root, trace)
                except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    batch = {"status": "BATCH_RENDER_ERROR", "issues": [type(exc).__name__]}
                attempt["source_dialogue_batch"] = {key: batch[key] for key in
                    ("status", "run_dir", "manifest_path", "issues", "reason", "source_led_issue",
                     "production_ready", "thumbnail", "best_so_far") if key in batch}
                if sorted(row["kind"] for row in batch.get("rendered", [])) == ["long", "short", "short"]:
                    return {**result, "status": "SOURCE_DIALOGUE_BATCH_RENDERED", "selected_topic": attempt["title"],
                            "rendered": [{key: row[key] for key in ("kind", "path", "sha256")} for row in batch["rendered"]]}
            leads = [handoff["candidate_video"], *handoff["related_video_leads"]]
            if trace.get("source_led_review_pending"):
                leads = []
            if "eligible_source_urls" in trace:
                leads = [lead for lead in leads if lead["source_url"] in trace["eligible_source_urls"]]
            if leads:
                scoped_handoff = {**handoff, "candidate_video": leads[0], "related_video_leads": leads[1:]}
                try:
                    native = expand(pipeline, scoped_handoff)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    native = {"dossiers": [], "attempts": [{"outcome": "NATIVE_EVIDENCE_FAILED",
                                                           "reason": type(exc).__name__}]}
                attempt["native_attempts"] = native.get("attempts", [])
                if native["dossiers"]:
                    # The native dispatcher may have begun an upload. Leave reconciliation to it.
                    delivery = run_native(root, dossier_scope=native["dossiers"][0])
                    releases = []
                    for public in (delivery.get("public_publication") or {}).get("events", []):
                        if public.get("status") == "VERIFIED_PUBLIC":
                            releases.append(public)
                            storage = Storage(root)
                            write_json(storage.output(f"reports/story_release/native-{public['video_id']}.json"),
                                       {**public, "public_at": datetime.now(ZoneInfo("Africa/Johannesburg")).isoformat(),
                                        "story_anchor": trace["search_anchor"],
                                        "story_source_urls": sorted({row["source_url"] for row in trace["timeline"]})})
                    return {**result, "status": "VERIFIED_PUBLIC" if releases else "NATIVE_HANDOFF_PENDING",
                            "selected_topic": attempt["title"], "native_delivery": delivery}
            try:
                short = review(root, trace)
            except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                attempt["short_review"] = {"status": "SHORT_REVIEW_FAILED", "reason": type(exc).__name__}
                reviewed.add(candidate_id)
                continue
            if queue_mode:
                reviewed.add(candidate_id)
                if queue_path:
                    _save_queue_state(queue_path, discovery.get("research_queue_run_id"),
                        reviewed_ids=sorted(reviewed), pending=pending_handoffs, ranked=candidates[index:])
            attempt["short_review"] = {key: short[key] for key in ("status", "run_dir", "manifest_path", "issues", "best_so_far",
                                       "reason", "source_led_issue", "source_led_selection_report")
                                       if key in short}
            quality_review = short.get("quality_review") or {}
            attempt["short_review"]["findings"] = quality_review.get("findings", [])
            if trace.get("source_led_review_pending") and short.get("rendered"):
                return {**result, "status": "SOURCE_LED_PREVIEW_RENDERED", "selected_topic": attempt["title"],
                        "rendered": short["rendered"], "source_topic_verification_pending": True}
            if short.get("framing_mode") == "SOURCE_FIT_PREVIEW":
                return {**result, "status": "FRAMING_PREVIEW_HELD", "selected_topic": attempt["title"],
                        "rendered": short.get("rendered", []), "av_hold": True,
                        "framing_preview_release_blocked": True}
            if trace.get("boundary_basis") == "SEMANTIC_INFERENCE" or short.get("boundary_basis") == "SEMANTIC_INFERENCE":
                attempt["short_review"]["semantic_inference_release_blocked"] = True
                return {**result, "status": "SEMANTIC_PREVIEW_HELD", "selected_topic": attempt["title"],
                        "semantic_inference_release_blocked": True}
            for key in ("checkpoint_path", "passes_used", "soft_tickets_logged"):
                if key in quality_review:
                    attempt["short_review"][key] = quality_review[key]
            if quality_review.get("owner_approval_queue"):
                attempt["short_review"]["owner_approval_queue"] = quality_review["owner_approval_queue"]
                continue
            ready = short.get("production_ready") is True
            if not ready and short.get("rendered") and os.environ.get("SA_BOT_KLIPPINGSA_LOW_RISK_FALLBACK") == "1":
                from klippingsa_short_release import _release_artifacts

                try:
                    _, _, _, _, proof = _release_artifacts(
                        Storage(root), Path(short["run_dir"]) / "receipt.json", allow_low_risk=True,
                        soft_style=os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1")
                    ready = proof.get("review_basis") == "LOW_RISK_DETERMINISTIC"
                except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
                    attempt["short_review"]["deterministic_fallback"] = str(exc) if isinstance(exc, ValueError) and re.fullmatch(
                        r"[A-Z0-9_]+", str(exc)) else type(exc).__name__
            if ready:
                publication = release(root, Path(short["run_dir"]) / "receipt.json", story_context=trace)
                attempt["publication"] = publication
                if publication["status"] == "SHORT_RELEASE_HELD":
                    continue
                return {**result, "status": publication["status"], "selected_topic": attempt["title"],
                        "publication": publication, "tier_used": "T2_SINGLE_CLIP"}
        if not queue_mode or not pending_handoffs or time.monotonic() >= deadline:
            break
        next_batch, pending_handoffs = pending_handoffs[:3], pending_handoffs[3:]
        more = research_recent(root, handoffs_override=next_batch)
        candidates.extend(more.get("ranked_topics", []))
        result["comparisons"] = [*(result.get("comparisons") or []), *(more.get("comparisons") or [])]
        result["researched_count"] = result.get("researched_count", 0) + len(more.get("comparisons") or [])
        completed_research_ids.extend(_handoff_queue_id(h) for h in next_batch)
        result["completed_research_ids"] = list(dict.fromkeys(completed_research_ids))
        result["discovered_count"] = discovery.get("discovered_count", len(discovery.get("candidate_pool") or []))
        result["handed_off_count"] = discovery.get("handed_off_count", result.get("handed_off_count", 0))
        result["unexamined_count"] = max(0, result["handed_off_count"] - result["researched_count"])
        if queue_mode and queue_path:
            _save_queue_state(queue_path, discovery.get("research_queue_run_id"),
                reviewed_ids=sorted(reviewed), pending=pending_handoffs, ranked=candidates[index:],
                completed_ids=result["completed_research_ids"],
                comparisons=result["comparisons"])
    result["pending_research_count"] = len(pending_handoffs)
    result["completed_research_ids"] = list(dict.fromkeys(completed_research_ids))
    result["discovered_count"] = discovery.get("discovered_count", len(discovery.get("candidate_pool") or []))
    result["handed_off_count"] = discovery.get("handed_off_count", len(candidates) + len(pending_handoffs))
    result["unexamined_count"] = max(0, result["handed_off_count"] - result["researched_count"])
    if queue_mode and pending_handoffs:
        result["status"] = "RESEARCH_QUEUE_PENDING"
    elif attempts:
        result["status"] = "NO_RANKED_TOPIC_PASSED_REVIEW"
    return result


if __name__ == "__main__":
    storage = Storage(Path.cwd())
    if sys.argv[1] == "--discover":
        result_path = storage.input(sys.argv[2])
        discover_recent(storage.root, report_path=result_path)
        raise SystemExit(0)
    if sys.argv[1] == "--acquire":
        from klippingsa_daily_slots import write_checkpoint

        handoff_path, result_path = map(storage.input, sys.argv[2:])
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        acquired = verify_handoff(storage.root, handoff, progress=lambda report: write_checkpoint(result_path, report))
        write_checkpoint(result_path, acquired)
        raise SystemExit(0)
    handoff_path, result_path = map(storage.input, sys.argv[1:3])
    evidence = json.loads(storage.input(sys.argv[3]).read_text(encoding="utf-8")) if len(sys.argv) > 3 else None
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    write_json(result_path, _trace_public_context(storage.root, handoff, followup_limit=3,
                                                  checkpoint_path=result_path.with_name("trace.json"), initial_capture=evidence))
