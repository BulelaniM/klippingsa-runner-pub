"""Unattended source-audio research and script drafting for a two-person brief."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import subprocess
import sys
import uuid
from email.utils import parsedate_to_datetime
from urllib.request import urlopen
from urllib.parse import quote
from xml.etree import ElementTree

from klippingsa_drama_story import delivery, research_queries
from tools.klippingsa_social_cache import canonical_post


CONTROL_IDS = {"9vgQmCDJwg4", "6zEA3mVrPTs", "-Mk-ZH2M-mw", "zPDA0reaxq4", "9EFgNYyIX98", "j3FGcyzpGx4"}


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _tokens(text):
    return set(re.findall(r"\w+", text.casefold()))


def _search(query):
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "cachedir": False,
                          "extract_flat": "in_playlist", "playlistend": 4,
                          "socket_timeout": 7, "retries": 0, "extractor_retries": 0}) as client:
        result = client.extract_info("ytsearch4:" + query, download=False)
    rows = []
    for entry in result.get("entries", []):
        if entry and re.fullmatch(r"[A-Za-z0-9_-]{11}", entry.get("id", "")) and entry["id"] not in CONTROL_IDS:
            rows.append({"url": "https://www.youtube.com/watch?v=" + entry["id"],
                         "title": entry.get("title"), "publisher": entry.get("channel") or entry.get("uploader"),
                         "channel_id": entry.get("channel_id")})
    return rows


def _publisher_search(channel_id, participants):
    """Search the discovered official channel when global search misses Shorts."""
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
        raise ValueError("Invalid public channel identifier")
    url = "https://www.youtube.com/channel/" + channel_id + "/search?query=" + quote(" ".join(participants))
    proc = subprocess.run([sys.executable, "-B", "-m", "yt_dlp", "--ignore-config", "--no-cache-dir",
        "--socket-timeout", "8", "--retries", "0", "--extractor-retries", "0", "--flat-playlist",
        "--playlist-end", "12", "--skip-download", "--dump-single-json", url],
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=40)
    rows = []
    for item in json.loads(proc.stdout).get("entries", []):
        identifier = item.get("id", "")
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier) and identifier not in CONTROL_IDS:
            rows.append({"url": "https://www.youtube.com/watch?v=" + identifier,
                "title": item.get("title", ""), "publisher": item.get("channel") or item.get("uploader"),
                "publisher_channel_search": True, "short_form": "/shorts/" in item.get("url", "")})
    return rows


def _publisher_feed(feed, participants, through):
    """Check an official publisher feed for dated episode leads."""
    url = feed["url"]
    if not url.startswith("https://feeds.simplecast.com/"):
        raise ValueError("Unsupported publisher feed")
    with urlopen(url, timeout=15) as response:
        payload = response.read(8 * 1024 * 1024 + 1)
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError("Publisher feed exceeds the read limit")
    rows = []
    for item in ElementTree.fromstring(payload).findall("./channel/item")[:100]:
        title = item.findtext("title") or ""
        names = re.sub(r"[^a-z0-9]", "", title.casefold())
        if not all(re.sub(r"[^a-z0-9]", "", person.casefold()) in names for person in participants):
            continue
        published = parsedate_to_datetime(item.findtext("pubDate")).date()
        link = item.findtext("link") or ""
        if through - timedelta(days=45) <= published <= through and link.startswith("https://"):
            enclosure = item.find("enclosure")
            rows.append({"title": title, "url": link, "feed_url": url, "episode_guid": item.findtext("guid"),
                         "audio_url": enclosure.get("url") if enclosure is not None else None,
                         "publisher": feed["publisher"],
                         "published": published.isoformat(), "basis": "PUBLISHER_FEED_METADATA"})
    return rows


def _read_video_index(handle):
    import requests

    limit = 2 * 1024 * 1024
    try:
        with requests.get(f"https://teapawt.net/{handle}", timeout=(7, 15), stream=True) as response:
            response.raise_for_status()
            payload = bytearray()
            for block in response.iter_content(32768):
                payload.extend(block)
                if len(payload) > limit:
                    raise ValueError("Public index exceeds read limit")
            return bytes(payload)
    except requests.RequestException as exc:
        raise OSError("Public publisher index unavailable") from exc


def _video_index(handle, participants, episodes, through):
    """Use public index listings for discovery, then acquire only from the original post."""
    from bs4 import BeautifulSoup

    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle):
        raise ValueError("Invalid publisher handle")
    payload = _read_video_index(handle)
    matching = []
    for item in BeautifulSoup(payload, "html.parser").select(".timeline-item")[:45]:
        text = item.select_one(".tweet-content")
        stamp = item.select_one(".tweet-date a[title]")
        author = item.select_one(".username")
        if not (text and stamp and author and item.select_one(".video-container")):
            continue
        path = re.fullmatch(r"/([A-Za-z0-9_]+)/status/(\d{15,25})(?:#m)?", stamp.get("href", ""))
        if not path or path[1].casefold() != handle.casefold() or author.get_text(strip=True).casefold() != "@" + handle.casefold():
            continue
        try:
            day = datetime.strptime(stamp["title"].split("·")[0].strip(), "%b %d, %Y").date()
        except ValueError:
            continue
        if not through - timedelta(days=6) <= day <= through:
            continue
        caption = text.get_text(" ", strip=True)
        compact = re.sub(r"[^a-z0-9]", "", caption.casefold())
        mentioned = sum(re.sub(r"[^a-z0-9]", "", p.casefold()) in compact for p in participants)
        for episode in episodes:
            if episode["published"] != day.isoformat():
                continue
            # Compare show names, without trusting archive text as dialogue.
            show = re.split(r"\b(?:ep|episode)\b", episode["title"], maxsplit=1, flags=re.I)[0]
            show_key = re.sub(r"[^a-z0-9]", "", show.casefold())
            if mentioned and show_key and show_key in compact:
                score = mentioned + len(_tokens(caption) & {"respond", "responds", "correct", "address", "forecasts"})
                matching.append((day, score, {"url": f"https://x.com/{path[1]}/status/{path[2]}",
                    "handle": handle, "publisher": episode["publisher"], "published": day.isoformat(),
                    "episode_guid": episode["episode_guid"], "discovery_basis": "PUBLIC_INDEX_MATCHED_TO_PUBLISHER_FEED"}))
                break
    return [row for _, _, row in sorted(matching, key=lambda row: row[:2], reverse=True)]


def _phrase(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def _name_in(text, name):
    pieces = re.findall(r"\w+", name.casefold())
    return bool(pieces and re.search(r"(?<!\w)" + r"[\W_]*".join(map(re.escape, pieces))
                                     + r"(?!\w)", text.casefold()))


def _term_score(text, question):
    normalized = " " + _phrase(text) + " "
    groups = [question["terms"], *question.get("alternate_terms", [])]
    return max(sum(bool(_phrase(term)) and (" " + _phrase(term) + " ") in normalized
                   for term in group) for group in groups)


def _bounded_context(lines, index):
    """Grow the match to nearby sentence boundaries without extending past the clip budget."""
    start = max(0, index - 1)
    end = min(len(lines), index + 2)

    def closes(line):
        return bool(re.search(r"""[.!?]['"”’)]*$""", line["text"].strip()))

    while start and not closes(lines[start - 1]) and lines[end - 1]["end"] - lines[start - 1]["start"] <= 35:
        start -= 1
    while end < len(lines) and not closes(lines[end - 1]) and lines[end]["end"] - lines[start]["start"] <= 35:
        end += 1
    return lines[start:end], bool(start and closes(lines[start - 1]) and closes(lines[end - 1]))


def _audio_transcript(media, storage, *, model_name="base"):
    """Use the installed local model only; paths and durations are checked upstream."""
    from faster_whisper import WhisperModel

    if model_name not in {"base", "small.en"}:
        raise ValueError("Unsupported local transcription model")
    model_path = storage.input(f"cache/models/faster-whisper-{model_name}")
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8",
                         cpu_threads=1, local_files_only=True)
    segments, _ = model.transcribe(str(media), language="en", vad_filter=True, word_timestamps=True)
    return {"source_sha256": _sha(media), "asr_model": model_path.name, "segments": [
        {"text": segment.text.strip(), "start": segment.start, "end": segment.end,
         "words": [{"word": word.word, "start": word.start, "end": word.end}
                   for word in (segment.words or [])]} for segment in segments]}


def _caption_window(lines, questions, context="", *, exclude_before=0.0, excluded_ranges=()):
    """Caption cues pick a window to listen to. They do not verify its contents."""
    def _excluded(ts):
        return ts < exclude_before or any(lo <= ts < hi for lo, hi in excluded_ranges)

    if not context:
        best = (0, 0)
        for index, (start, _) in enumerate(lines):
            if _excluded(start):
                continue
            nearby = " ".join(text for _, text in lines[index:index + 12])
            score = max((_term_score(nearby, question) for question in questions), default=0)
            if score > best[0]:
                best = (score, int(start))
        return best

    aliases = (
        frozenset({"girlfriend", "boyfriend", "partner", "woman", "girl"}),
        frozenset({"discussion", "discussed", "discuss", "talked"}),
        frozenset({"posted", "shared", "published", "uploaded"}),
        frozenset({"responded", "replied", "addressed", "answered"}),
        frozenset({"festival", "concert", "performance", "show"}),
    )
    common = {"have", "that", "their", "them", "these", "they", "this", "what", "when", "with", "would"}
    context_terms = {word for word in _phrase(context).split() if len(word) >= 4} - common
    identity = {term for question in questions for term in question.get("terms", []) if len(term) >= 3}
    best = (0, 0)
    for index, (start, _) in enumerate(lines):
        if _excluded(start):
            continue
        nearby = " ".join(text for _, text in lines[index:index + 18])
        phrase = _phrase(nearby)
        score = max((_term_score(phrase, question) for question in questions), default=0)
        # Captions often split a possessive name into ordinary words.
        direct = any(re.search(r"\b" + re.escape(term) + r"(?:s)?\b", phrase) or
                     re.search(r"\b" + re.escape(term[:-1]) + r"\s+" + re.escape(term[-1]) + r"(?:s)?\b", phrase)
                     for term in identity)
        spoken = set(phrase.split())
        contextual_matches = len(context_terms & spoken) + sum(
            bool(context_terms & group) and bool(spoken & group) and not bool(context_terms & spoken & group)
            for group in aliases)
        if contextual_matches:
            score += min(3, contextual_matches) + 5 * direct
        if score > best[0]:
            best = (score, int(start))
    return best


HD_VIDEO_FORMAT = (
    "bv[ext=mp4][width>=720][height>=720]+ba[ext=m4a]/b[ext=mp4][width>=720][height>=720]"
)


class SourceBelowHD(ValueError):
    """The available source video falls below the KlippingSA resolution floor."""


def require_hd_video(path):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "V:0",
         "-show_entries", "stream=width,height", "-of", "json", str(path)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    streams = json.loads(probe.stdout).get("streams", [])
    if not streams or min(streams[0]["width"], streams[0]["height"]) < 720:
        raise SourceBelowHD("VIDEO_RESOLUTION_BELOW_720P")
    return streams[0]


def _acquire(candidate, output):
    """Fetch a short public video or a caption-relevant window from a long one."""
    url = candidate["url"]
    common = [sys.executable, "-B", "-m", "yt_dlp", "--ignore-config", "--no-cache-dir",
              "--no-playlist", "--socket-timeout", "10", "--retries", "0", "--extractor-retries", "0"]
    probe = subprocess.run([*common, "--skip-download", "--dump-single-json", url],
                           capture_output=True, text=True, encoding="utf-8", check=True, timeout=35)
    item = json.loads(probe.stdout)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,32}", str(item.get("id", ""))):
        raise ValueError("Unexpected provider media identifier")
    if item["id"] in CONTROL_IDS:
        raise ValueError("CONTROL_SOURCE_FOOTAGE_PROHIBITED")
    publisher = item.get("uploader") or item.get("channel")
    duration = item.get("duration") or 0
    handle = candidate.get("handle")
    bounded_post = handle and candidate.get("public_post_window") is True
    attribution_ok = (str(item.get("uploader_id", "")).casefold().lstrip("@") == handle.casefold().lstrip("@")
                      and item.get("availability") in (None, "public") and duration <= (600 if bounded_post else 180)
                      if handle else publisher == candidate["publisher"] and item.get("availability") == "public")
    if not attribution_ok or not 0 < duration <= 10800 or not item.get("upload_date"):
        raise ValueError("Candidate could not be verified as a dated public source")
    if candidate.get("publisher_id") and candidate["publisher_id"] != item.get("channel_id"):
        raise ValueError("Public source channel ID changed")
    published = datetime.strptime(item["upload_date"], "%Y%m%d").date().isoformat()
    published_at = None
    if isinstance(item.get("timestamp"), (int, float)) and not isinstance(item["timestamp"], bool):
        try:
            observed_stamp = datetime.fromtimestamp(item["timestamp"], timezone.utc)
            if observed_stamp.date().isoformat() == published:
                published_at = observed_stamp.isoformat()
        except (OSError, OverflowError, ValueError):
            pass
    if handle and published != candidate["published"]:
        raise ValueError("Original post date disagrees with the public index")
    import os
    intake_admission = None
    caption_search = None
    if os.environ.get("SA_BOT_KLIPPINGSA_INTAKE_ROUTING") == "1":
        from pathlib import Path
        from klippingsa_story_paths import Storage
        from sources.klippingsa_intake_routing import admit_metadata, configured_sa_channels
        intake_storage = Storage(Path.cwd())
        if not intake_storage.is_dev:
            raise ValueError("KLIPPINGSA_INTAKE_REQUIRES_DEV")
        intake_admission = admit_metadata(candidate, item,
                                          sa_channel_ids=configured_sa_channels(intake_storage.root))
    offset = 0
    window = []
    caption = None
    extended = candidate.get("extended_source_seconds")
    max_bytes = 128 * 1024 * 1024
    if extended is not None:
        anchor = candidate.get("extended_source_anchor")
        if (handle or type(extended) is not int or not 485 <= extended <= 600 or duration < 485
                or not isinstance(anchor, (int, float)) or not 0 <= anchor < duration):
            raise ValueError("Invalid extended creator source request")
        offset = int(min(max(0, anchor - 90), max(0, duration - extended)))
        window = ["--download-sections", f"*{offset}-{min(offset + extended, duration)}", "--merge-output-format", "mp4"]
        max_bytes = 320 * 1024 * 1024
    elif bounded_post and duration > 175:
        offset = int(candidate.get("source_time_offset") or 0)
        if not 0 <= offset < duration:
            raise ValueError("Public post offset outside source duration")
        window = ["--download-sections", f"*{offset}-{min(offset + 100, duration)}", "--merge-output-format", "mp4"]
    elif duration > 180:
        caption_language = "en-orig"
        if intake_admission:
            available = set(item.get("automatic_captions", {})) | set(item.get("subtitles", {}))
            english = sorted(k for k in available if re.fullmatch(r"en(?:-[A-Za-z]+)?", k))
            if "en-orig" not in available and english:
                caption_language = "en" if "en" in english else english[0]
        caption = output / (item["id"] + "." + caption_language + ".json3")
        if not (caption.is_file() and caption.stat().st_size > 0):
            subprocess.run([*common, "--quiet", "--skip-download", "--write-auto-subs",
                            *(["--write-subs"] if intake_admission else []),
                            "--sub-langs", caption_language, "--sub-format", "json3",
                            "-o", str(output / (item["id"] + ".%(ext)s")), url],
                           capture_output=True, check=True, timeout=45)
        if not caption.is_file() or caption.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Long source has no bounded English caption index")
        events = _read(caption)["events"]
        lines = [(event["tStartMs"] / 1000, "".join(s.get("utf8", "") for s in event.get("segs", [])))
                 for event in events if event.get("segs")]
        excluded_ranges = tuple((float(pair[0]), float(pair[1]))
                                for pair in (candidate.get("excluded_caption_ranges") or ())
                                if isinstance(pair, (list, tuple)) and len(pair) == 2)
        alt_fallback = os.environ.get("SA_BOT_KLIPPINGSA_ALT_WINDOW_FALLBACK") == "1"
        skip_intro = float(candidate.get("skip_intro_seconds") or 0.0)
        if alt_fallback and duration > 600 and not skip_intro:
            skip_intro = 120.0
        if skip_intro or excluded_ranges:
            best = _caption_window(lines, candidate["questions"], candidate.get("context", ""),
                                   exclude_before=skip_intro, excluded_ranges=excluded_ranges)
            if best[0] < 2 and not excluded_ranges and not (intake_admission and intake_admission["semantic_caption_search_allowed"]):
                best = _caption_window(lines, candidate["questions"], candidate.get("context", ""))
        else:
            best = _caption_window(lines, candidate["questions"], candidate.get("context", ""))
        if best[0] < 2:
            if not intake_admission or not intake_admission["semantic_caption_search_allowed"]:
                raise ValueError("No relevant caption window found")
            from sources.klippingsa_intake_routing import choose_caption_window
            effective_excluded = list(excluded_ranges)
            if skip_intro > 0:
                effective_excluded.append((0.0, skip_intro))
            if effective_excluded:
                routed_start, caption_search = choose_caption_window(
                    candidate, item, caption, intake_storage, intake_admission,
                    excluded_ranges=tuple(effective_excluded))
            else:
                routed_start, caption_search = choose_caption_window(
                    candidate, item, caption, intake_storage, intake_admission)
        # A tight keyword window can lose the premise before a response or
        # truncate a denial. Retain bounded surrounding context for ASR;
        # the editor still selects a complete, shorter passage afterwards.
        offset = int(routed_start) if caption_search else max(0, best[1] - 45)
        try:
            chunk_seconds = max(100, min(180, int(os.environ.get("SA_BOT_KLIPPINGSA_DIALOGUE_WINDOW_SECONDS", "100"))))
        except ValueError:
            chunk_seconds = 100
        window = ["--download-sections", f"*{offset}-{min(offset + chunk_seconds, duration)}", "--merge-output-format", "mp4"]
    media = output / (item["id"] + (f"_{offset}" if window else "") + ".mp4")
    if media.is_file():
        try:
            require_hd_video(media)
        except SourceBelowHD:
            media.unlink()
    if not media.is_file():
        try:
            subprocess.run([*common, "--quiet", "--max-filesize", f"{max_bytes // (1024 * 1024)}M", "--no-overwrites",
                            "--merge-output-format", "mp4", "-S", "res:720" if extended else "res:1080",
                            *window, "-f", HD_VIDEO_FORMAT, "-o", str(media), url],
                           capture_output=True, check=True, timeout=600 if extended else 180)
        except subprocess.CalledProcessError as exc:
            if b"Requested format is not available" in (exc.stderr or b""):
                raise SourceBelowHD("NO_COMPATIBLE_720P_SOURCE_FORMAT") from exc
            raise
    if not media.is_file() or media.stat().st_size > max_bytes:
        raise ValueError("Candidate media unavailable or outside size cap")
    try:
        resolution = require_hd_video(media)
    except SourceBelowHD:
        media.unlink()
        raise
    return {"source_id": item["id"], "path": str(media), "sha256": _sha(media), "url": url,
            "resolution": resolution,
            "source_time_offset": offset,
            "publisher": publisher, "published": published,
            **({"published_at": published_at} if published_at else {}),
            "public_title": item.get("title"), "publisher_id": item.get("channel_id"),
            "provider_duration_seconds": duration,
            **({"intake_admission": intake_admission} if intake_admission else {}),
            **({"caption_search": caption_search} if caption_search else {}),
            **({"caption_index_path": str(caption), "caption_index_basis": "SEARCH_CLUE_ONLY",
                "caption_index_language": caption_language, "caption_index_sha256": _sha(caption),
                "caption_original_languages": sorted(k for k in item.get("automatic_captions", {})
                                                     if k.endswith("-orig"))}
               if caption is not None else {})}


def _source_evidence(source, storage, output, transcribe, *, max_seconds=180):
    media = storage.input(source["path"])
    digest = _sha(media)
    if digest != source["sha256"]:
        raise ValueError("Source media hash changed")
    reference = source.get("transcript")
    if reference:
        transcript_path = storage.input(reference["path"])
        if _sha(transcript_path) != reference["sha256"]:
            raise ValueError("Transcript hash changed")
        transcript = _read(transcript_path)
    else:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "default=noprint_wrappers=1:nokey=1", str(media)],
                               capture_output=True, text=True, check=True, timeout=20)
        if not 0 < float(probe.stdout) <= max_seconds:
            raise ValueError(f"Untranscribed source exceeds {max_seconds} seconds")
        transcript = transcribe(media, storage)
        transcript_path = output / (digest + ".asr.json")
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    if transcript.get("source_sha256") != digest:
        raise ValueError("Transcript is not bound to this audio/video")

    lines = []
    for row in transcript.get("segments", []):
        words = row.get("words") or []
        text = row.get("text") or "".join(str(w.get("word", "")) for w in words)
        if text.strip() and words:
            start, end = float(words[0]["start"]), float(words[-1]["end"])
            if 0 <= start < end:
                lines.append({"start": start, "end": end, "text": text.strip()})
    if not lines:
        raise ValueError("No timestamped speech in source")
    return {"source_id": source["source_id"], "url": source["url"], "publisher": source["publisher"],
            "published": source["published"], "path": str(media), "media_sha256": digest,
            **({"published_at": source["published_at"]} if source.get("published_at") else {}),
            "public_title": source.get("public_title"), "publisher_id": source.get("publisher_id"),
            "source_time_offset": source.get("source_time_offset", 0),
            "transcript_path": str(transcript_path), "transcript_sha256": _sha(transcript_path),
            **({"intake_admission": source["intake_admission"]} if source.get("intake_admission") else {}),
            **({"caption_search": source["caption_search"]} if source.get("caption_search") else {}),
            **{key: source[key] for key in ("caption_index_path", "caption_index_sha256",
                "caption_index_basis", "caption_index_language", "caption_original_languages") if key in source},
            "transcript_basis": "SOURCE_AUDIO_ASR", "lines": lines}


def run_research(brief, storage, *, through=None, search=_search, transcribe=_audio_transcript,
                 acquire=_acquire, index=_video_index, publisher_search=_publisher_search):
    """Search and examine speech, then write story beats before proposing clip ranges."""
    if brief.get("channel") != "klippingsa":
        raise ValueError("Explicit KlippingSA brief required")
    people = brief["participants"]
    if len(people) != 2 or len(set(people)) != 2 or any(not 1 <= len(p) <= 80 for p in people):
        raise ValueError("Two distinct named participants required")
    through = through or date.today()
    if brief.get("reuse_previous_runs") is True and not brief.get("resume_acquisition"):
        learning = storage.output("reports/drama/learning.jsonl")
        if learning.is_file() and learning.stat().st_size <= 2 * 1024 * 1024:
            for line in reversed(learning.read_text(encoding="utf-8").splitlines()[-30:]):
                try:
                    previous = json.loads(line)
                except json.JSONDecodeError:
                    continue  # A terminated process may leave one partial record.
                if previous.get("participants") == people and previous.get("acquisition_path"):
                    brief = {**brief, "resume_acquisition": previous["acquisition_path"]}
                    break
    recent_from = through - timedelta(days=6)
    output = storage.output("research/autonomous_drama") / uuid.uuid4().hex[:12]
    output.mkdir(parents=True)
    queries = research_queries(people, through)
    attempts = []
    records, unavailable, episode_leads = [], [], []
    for feed in brief.get("publisher_feeds", [])[:3]:
        try:
            episode_leads.extend(_publisher_feed(feed, people, through))
        except (OSError, ValueError, TypeError, ElementTree.ParseError) as exc:
            unavailable.append({"url": feed.get("url"), "reason": type(exc).__name__})
    if brief.get("search_youtube") is True:
        pair = " ".join(people)
        searches = [("origin", queries["origin"][0]), ("accounts", queries["accounts"][0]),
                    ("accounts", queries["accounts"][1]), ("recent", pair + " response " +
                     (through - timedelta(days=1)).strftime("%B %Y"))]
        searches.extend(("lead", lead) for lead in brief.get("search_leads", [])[:6]
                        if isinstance(lead, str) and 1 <= len(lead) <= 160)
        searches.extend(("publisher_episode", row["title"][:140]) for row in episode_leads[:3])
        for phase, query in searches:
            try:
                attempts.append({"phase": phase, "query": query, "status": "SEARCHED",
                                 "candidates": search(query)})
            except Exception as exc:
                attempts.append({"phase": phase, "query": query, "status": type(exc).__name__})
    approved = set(brief.get("approved_publishers", []))
    channels = list(dict.fromkeys(c.get("channel_id") for a in attempts for c in a.get("candidates", [])
        if c.get("publisher") in approved and c.get("channel_id")))[:3]
    for channel in channels:
        try:
            attempts.append({"phase": "publisher_channel", "channel_id": channel, "status": "SEARCHED",
                             "candidates": publisher_search(channel, people)})
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            unavailable.append({"channel_id": channel, "reason": type(exc).__name__})
    sources = list(brief.get("sources", []))[:12]
    if brief.get("resume_acquisition"):
        saved = _read(storage.input(brief["resume_acquisition"]))
        if saved.get("channel") != "klippingsa" or saved.get("participants") != people:
            raise ValueError("Saved acquisition belongs to a different brief")
        sources.extend(saved["sources"][:17])
    sources = list({(row["url"], row["path"]): row for row in sources}.values())[:17]
    allowed = set(brief.get("approved_publishers", []))
    known = {source["url"] for source in sources}
    new = []
    for attempt in attempts:
        for candidate in attempt.get("candidates", []):
            if candidate["url"] not in known and candidate["publisher"] in allowed:
                title = candidate.get("title") or ""
                name_tokens = _tokens(title)
                both = all(_name_in(title, person) for person in people)
                has_lead = any(_tokens(term) <= name_tokens for term in brief.get("discovery_terms", [])
                               if _tokens(term))
                if both or (has_lead and any(_name_in(title, person) for person in people)):
                    known.add(candidate["url"])
                    new.append(candidate)
    social = []
    for handle in brief.get("publisher_video_handles", [])[:3]:
        try:
            social.extend(index(handle, people, episode_leads, through))
        except (OSError, ValueError, RuntimeError) as exc:
            unavailable.append({"handle": handle, "reason": type(exc).__name__})
    social = [row for row in social if row["url"] not in known]
    discovery_path = output / "discovery.json"
    discovery_path.write_text(json.dumps({"search_attempts": attempts, "publisher_episode_leads": episode_leads,
        "publisher_video_candidates": social}, indent=2, ensure_ascii=False), encoding="utf-8")
    # A native Short containing a call may be absent from global video results.
    # Prefer that publisher-owned lead while retaining four other episode slots.
    new.sort(key=lambda c: bool(c.get("publisher_channel_search") and c.get("short_form")
                               and "call" in c.get("title", "").casefold()), reverse=True)
    acquisition_limit = brief.get("maximum_new_sources", 6)
    if isinstance(acquisition_limit, bool) or not isinstance(acquisition_limit, int) or not 1 <= acquisition_limit <= 6:
        raise ValueError("New source acquisition limit must be between one and six")
    # A one-source recovery must examine the newly found missing clip rather
    # than spend its only slot on another recent social repost.
    candidates = new[:5] + social[:1] if brief.get("resume_acquisition") else social[:1] + new[:5]
    for candidate in candidates[:acquisition_limit]:
        try:
            sources.append(acquire({**candidate, "questions": brief["questions"]}, output))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            unavailable.append({"url": candidate["url"], "reason": str(exc)[:220] if isinstance(exc, ValueError)
                                else type(exc).__name__})
    acquisition_path = output / "acquisition.json"
    acquisition_path.write_text(json.dumps({"channel": "klippingsa", "participants": people, "sources": sources},
                                          indent=2, ensure_ascii=False), encoding="utf-8")
    for source in sources:
        try:
            url = canonical_post(source["url"])
            if any(control in url for control in CONTROL_IDS):
                raise ValueError("Control footage prohibited")
            if not source.get("publisher") or date.fromisoformat(source["published"]) > through:
                raise ValueError("Publisher and valid publication date required")
            records.append(_source_evidence({**source, "url": url}, storage, output, transcribe))
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            unavailable.append({"source_id": source.get("source_id"), "reason": str(exc)[:250]})

    # A topic question is a search lead. Only transcript text can answer it.
    verified_sources = [{"source_id": row["source_id"], "url": row["url"], "path": row["path"],
        "sha256": row["media_sha256"], "publisher": row["publisher"], "published": row["published"],
        "source_time_offset": row["source_time_offset"],
        "transcript": {"path": row["transcript_path"], "sha256": row["transcript_sha256"]}}
        for row in records]
    acquisition_path.write_text(json.dumps({"channel": "klippingsa", "participants": people,
        "sources": verified_sources}, indent=2), encoding="utf-8")
    beats = []
    for question in brief["questions"]:
        candidates = []
        for source in records:
            if question["role"] == "latest" and date.fromisoformat(source["published"]) < recent_from:
                continue
            matches = question.get("source_ids")
            if matches and source["source_id"] not in matches:
                continue
            for i, line in enumerate(source["lines"]):
                context = source["lines"][max(0, i - 1):i + 2]
                text = " ".join(part["text"] for part in context)
                score = _term_score(text, question)
                if score >= int(question.get("minimum_terms", 2)):
                    candidates.append((score, source, i))
        if not candidates:
            beats.append({"question": question["question"], "role": question["role"],
                          "status": "UNRESOLVED", "source": None})
            continue
        if question["role"] == "latest":
            _, source, index = max(candidates, key=lambda item: (item[1]["published"], item[0]))
        elif question["role"] == "spark":
            _, source, index = min(candidates, key=lambda item: (item[1]["published"], -item[0]))
        else:
            _, source, index = max(candidates, key=lambda item: item[0])
        context, boundary_candidate = _bounded_context(source["lines"], index)
        # Narration uses an attributed question. It cannot convert matching words into a factual claim.
        setup = f"{question['question']} Let's go to {source['publisher']}."
        beats.append({"question": question["question"], "role": question["role"],
                      "status": "ATTRIBUTED_TRANSCRIPT_MATCH", "setup": delivery(setup),
                      "source": {k: v for k, v in source.items() if k != "lines"},
                      "boundary_basis": ("ASR_SENTENCE_EDGES" if boundary_candidate else "INCOMPLETE_OR_UNCERTAIN"),
                      "evidence": context})
    beats.sort(key=lambda beat: (beat["source"]["published"] if beat["source"] else "", beat["role"]))
    script = {"channel": "klippingsa", "participants": people, "beats": beats,
              "basis": "Attribution and source-audio transcript before clip proposals"}
    script_path = output / "script.json"
    script_path.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
    clips = [{"source_id": beat["source"]["source_id"], "source_url": beat["source"]["url"],
              "media_sha256": beat["source"]["media_sha256"],
              "transcript_sha256": beat["source"]["transcript_sha256"],
              "role": beat["role"], "start": beat["evidence"][0]["start"],
              "end": beat["evidence"][-1]["end"],
              "episode_start": round(beat["source"]["source_time_offset"] + beat["evidence"][0]["start"], 3),
              "episode_end": round(beat["source"]["source_time_offset"] + beat["evidence"][-1]["end"], 3),
              "boundary_basis": beat["boundary_basis"],
              "status": "CANDIDATE_NEEDS_CUT_VALIDATION"}
             for beat in beats if beat["source"]]
    recent = [row["source_id"] for row in records if recent_from <= date.fromisoformat(row["published"]) <= through]
    report = {"status": "HOLD", "stage": "RESEARCH_AND_SCRIPT_DRAFT", "channel": "klippingsa",
              "script_path": str(script_path), "script_sha256": _sha(script_path), "clip_proposals": clips,
              "search_attempts": attempts, "query_plan": queries, "unavailable_source_audio": unavailable,
              "publisher_episode_leads": episode_leads, "publisher_video_candidates": social,
              "discovery_path": str(discovery_path),
              "acquisition_path": str(acquisition_path),
              "recent_search": {"from": recent_from.isoformat(), "through": through.isoformat(),
                                "transcript_sources": recent,
                                "publisher_episode_leads": [item for item in episode_leads
                                    if recent_from <= date.fromisoformat(item["published"]) <= through],
                                "coverage": "PARTIAL_PUBLIC_SEARCH"},
              "issues": [f"No source-audio match for {b['role']}." for b in beats if not b["source"]] +
                        ["A transcript match can support an account of the spark. Establishing the original event needs its own evidence.",
                         "Proposed clip boundaries and narration still require production integration."],
              "generated_at": datetime.now(timezone.utc).isoformat(), "rendered": []}
    report_path = output / "research.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    learning = storage.output("reports/drama/learning.jsonl")
    learning.parent.mkdir(parents=True, exist_ok=True)
    with learning.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"participants": people, "research": str(report_path),
            "acquisition_path": str(acquisition_path), "status": "RESEARCH_DRAFT",
            "source_failures": unavailable, "unresolved_roles": [b["role"] for b in beats if not b["source"]]}) + "\n")
    return {**report, "report_path": str(report_path)}
