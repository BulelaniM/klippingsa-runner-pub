"""Curated, Wikimedia, and bounded public-video entity stills with attribution.

The video fallback uses yt-dlp's ordinary public search/extraction path, never cookies or access
restriction bypasses. Private people are never searched. Unknown people require exact-name results
from more than one public channel before a video still is considered. Network failures degrade to
nameplates and never fail the render.
"""
from __future__ import annotations
import json, os, re, shutil, subprocess, threading, time, urllib.parse, urllib.request, hashlib
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()
_USER_AGENT = "KlippingSAEditorialPro/7.0 (Wikimedia Commons attribution-aware visual asset lookup)"


def _norm(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "", str(value or "")).strip(" .")[:100]


def _api_json(url: str, timeout: float = 5.0, opener=None) -> dict:
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json"})
    with opener(req, timeout=timeout) as response:
        if getattr(response, "status", 200) != 200:
            raise RuntimeError(f"MediaWiki returned HTTP {getattr(response, 'status', '?')}")
        data = json.loads(response.read().decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise RuntimeError("unexpected MediaWiki JSON")
    return data


def curated_asset(name: str, root: str | Path) -> Path | None:
    base = Path(root) / "assets" / "people"
    if not base.exists():
        return None
    slug = _slug(name)
    candidates = [base / f"{slug}.png", base / f"{slug.replace(' ', '_')}.png", base / f"{slug.replace(' ', '-')}.png"]
    for p in candidates:
        if p.is_file():
            return p
    # Case-insensitive exact stem matching is useful on Windows and harmless elsewhere.
    target = _norm(name)
    try:
        for p in base.glob("*.png"):
            if _norm(p.stem) == target:
                return p
    except OSError:
        pass
    return None


def verify_wikipedia_identity(name: str, *, timeout: float = 5.0, opener=None) -> dict | None:
    """Require an exact article or an explicit MediaWiki redirect; reject disambiguation pages."""
    if not name.strip():
        return None
    query = urllib.parse.urlencode({"action": "query", "format": "json", "redirects": 1,
                                    "prop": "pageprops|info", "inprop": "url", "titles": name})
    try:
        data = _api_json("https://en.wikipedia.org/w/api.php?" + query, timeout, opener)
        q = data.get("query", {})
        pages = q.get("pages", {})
        page = next(iter(pages.values()), None)
        if not isinstance(page, dict) or "missing" in page or page.get("invalid") is not None:
            return None
        if "disambiguation" in (page.get("pageprops") or {}):
            return None
        title = str(page.get("title", ""))
        exact = _norm(title) == _norm(name)
        redirected = bool(q.get("redirects")) and _norm(str(q["redirects"][0].get("from", ""))) == _norm(name)
        if not exact and not redirected:
            return None
        return {"title": title, "url": page.get("fullurl") or "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                "pageid": page.get("pageid"), "redirected": redirected}
    except Exception:
        return None


def _commons_candidates(name: str, timeout=5.0, opener=None) -> list[dict]:
    query = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search",
                                    "gsrsearch": f'filetype:bitmap "{name}"', "gsrnamespace": 6, "gsrlimit": 12,
                                    "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 900})
    data = _api_json("https://commons.wikimedia.org/w/api.php?" + query, timeout, opener)
    pages = (data.get("query") or {}).get("pages") or {}
    return [v for v in pages.values() if isinstance(v, dict)]


def _candidate_score(title: str, name: str) -> float:
    wanted = [x for x in _norm(name).split() if len(x) > 1]
    actual = _norm(title).split()
    if not wanted:
        return 0.0
    matched = sum(t in actual for t in wanted)
    # All name tokens must occur in the file title; this intentionally favors precision over recall.
    if matched != len(wanted):
        return 0.0
    if re.search(r"\b(disambiguation|logo of unknown|unrelated|fan art|parody)\b", title, re.I):
        return 0.0
    return 1.0 + (0.25 if re.search(r"\b(portrait|headshot|logo|official|photo)\b", title, re.I) else 0.0)


def _metadata_value(ext: dict, key: str) -> str:
    value = (ext or {}).get(key) or {}
    return str(value.get("value", "") if isinstance(value, dict) else value).strip()


def _download_to(path: Path, url: str, timeout: float = 10.0, opener=None) -> None:
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with opener(req, timeout=timeout) as response:
        data = response.read(15 * 1024 * 1024 + 1)
    if not data or len(data) > 15 * 1024 * 1024:
        raise RuntimeError("image is empty or exceeds 15 MiB")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    try:
        from PIL import Image
        with Image.open(tmp) as image:
            image.verify()
    except Exception:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("downloaded Wikimedia asset is not a valid image")
    os.replace(tmp, path)


def _name_tokens(value: str) -> list[str]:
    return [t for t in _norm(value).split() if len(t) > 1 and t not in {"the", "and", "official", "real"}]


def _video_title_matches(title: str, name: str) -> bool:
    wanted = _name_tokens(name)
    actual = set(_norm(title).split())
    return bool(wanted) and all(t in actual for t in wanted)


def _select_video_candidate(entries: list[dict], entity: dict) -> dict | None:
    """Pick only strong title matches; unknown people need repeated independent public references."""
    name = _text(entity.get("name"))
    typ = str(entity.get("type", "")).lower()
    status = str(entity.get("public_status", "unknown")).lower()
    if not name or (typ == "person" and status == "private"):
        return None
    candidates = []
    for row in entries:
        if not isinstance(row, dict):
            continue
        title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip()[:240]
        if not _video_title_matches(title, name):
            continue
        if row.get("is_live") or row.get("live_status") in {"is_live", "is_upcoming"}:
            continue
        try:
            duration = float(row.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        # Reject extremely long streams and unknown-duration items instead of accidentally
        # selecting a livestream or ambiguous result.
        if duration and (duration < 6 or duration > 7200):
            continue
        url = str(row.get("webpage_url") or row.get("original_url") or row.get("url") or "")
        vid = str(row.get("id") or "")
        extractor = str(row.get("extractor_key") or row.get("ie_key") or row.get("extractor") or "").lower()
        if not url.startswith(("https://", "http://")):
            if "youtube" in extractor and vid:
                url = f"https://www.youtube.com/watch?v={vid}"
            else:
                continue
        # This feature is explicitly video-based; reject arbitrary web results.
        if "youtube.com/watch" not in url and "youtu.be/" not in url:
            continue
        candidates.append({**row, "title": title, "duration": duration, "webpage_url": url,
                           "_channel_key": _norm(str(row.get("channel_id") or row.get("uploader_id") or row.get("channel") or row.get("uploader") or ""))})
    candidates.sort(key=lambda r: (bool(re.search(r"\b(interview|official|full|podcast|statement|live)\b", r["title"], re.I)),
                                   min(float(r.get("view_count") or 0), 10_000_000)), reverse=True)
    if not candidates:
        return None
    if typ == "person" and status != "public":
        # Public web presence must be strong enough to distinguish a public personality from
        # a private namesake: two exact-name video titles from different channels are required.
        channels = {r["_channel_key"] for r in candidates if r["_channel_key"]}
        if len(channels) < 2:
            return None
    return candidates[0]


def _grabcut_subject(frame, output: Path, *, person: bool) -> bool:
    """Create an approximate transparent upper-body cutout with OpenCV GrabCut.

    This is a fast CPU heuristic, not a semantic segmentation model; callers retain a normal
    framed still when the mask is low quality. For people, a detected face anchors the crop.
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return False
    h, w = frame.shape[:2]
    cascade_path = getattr(getattr(cv2, "data", None), "haarcascades", "")
    face_box = None
    if person and cascade_path:
        try:
            cascade = cv2.CascadeClassifier(str(Path(cascade_path) / "haarcascade_frontalface_default.xml"))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, 1.1, 5, minSize=(36, 36)) if not cascade.empty() else []
            if len(faces):
                face_box = max(faces, key=lambda b: int(b[2]) * int(b[3]))
        except Exception:
            face_box = None
    if person and face_box is None:
        return False
    if face_box:
        x, y, fw, fh = [int(v) for v in face_box]
        x0 = max(0, x - int(fw * 1.5)); x1 = min(w, x + fw + int(fw * 1.5))
        y0 = max(0, y - int(fh * 0.65)); y1 = min(h, y + fh + int(fh * 3.0))
    else:
        # For objects/places, limit the attempted foreground mask to the visual centre.
        x0, y0, x1, y1 = int(w*.08), int(h*.06), int(w*.92), int(h*.94)
    roi = frame[y0:y1, x0:x1]
    rh, rw = roi.shape[:2]
    if rw < 80 or rh < 80:
        return False
    mask = np.zeros((rh, rw), np.uint8)
    inset_x, inset_y = max(3, int(rw*.035)), max(3, int(rh*.035))
    rect = (inset_x, inset_y, max(2, rw-2*inset_x), max(2, rh-2*inset_y))
    bgd = np.zeros((1, 65), np.float64); fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(roi, mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
        alpha = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fraction = float((alpha > 0).mean())
        if fraction < .08 or fraction > .92:
            return False
        alpha = cv2.GaussianBlur(alpha, (5, 5), 0.8)
        rgba = cv2.cvtColor(roi, cv2.COLOR_BGR2RGBA)
        rgba[:, :, 3] = alpha
        from PIL import Image
        Image.fromarray(rgba).save(output, "PNG")
        return True
    except Exception:
        return False


def public_video_frame_asset(entity: dict, root: str | Path, *, query: str = "", cache_dir: str | Path | None = None,
                             yt_dlp: str = "yt-dlp", ffmpeg: str = "ffmpeg", timeout: float = 10.0,
                             max_results: int = 5, opener=None) -> dict | None:
    """Search public YouTube metadata, extract a short section and cache one credited still.

    No cookies, credentials, private URLs, or access-control bypasses are used. Search is bounded
    to five results; only exact-name title matches are accepted. The extracted section is <=8s.
    """
    from source_acquisition import settings
    if settings(root)['enabled']:
        # Generic web frame extraction has no per-asset permission record.
        # The curated asset path remains available; public access is insufficient.
        return None
    name = _text(entity.get("name"))
    typ = str(entity.get("type", "")).lower()
    status = str(entity.get("public_status", "unknown")).lower()
    if not name or (typ == "person" and status == "private"):
        return None
    exe = str(yt_dlp or "yt-dlp")
    if not (Path(exe).is_file() or shutil.which(exe)):
        return None
    cache = Path(cache_dir or (Path(root) / "work" / "entity_assets"))
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((name + "|" + str(query) + "|video-frame-v1").encode("utf-8")).hexdigest()[:20]
    meta_file = cache / f"online_video_{key}.json"
    miss_file = cache / f"online_video_{key}.miss.json"
    if miss_file.is_file():
        try:
            miss = json.loads(miss_file.read_text("utf-8"))
            if time.time() - float(miss.get("time", 0)) < 86400:
                return None
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text("utf-8"))
            if meta.get("path") and Path(meta["path"]).is_file():
                return {"kind": "image", **meta}
        except (OSError, json.JSONDecodeError):
            pass
    search_text = " ".join(dict.fromkeys([name] + _name_tokens(query)))[:180]
    result_limit = max(1, min(5, int(max_results)))
    search_target = f"ytsearch{result_limit}:{search_text}"
    env = os.environ.copy()
    # Do not inherit browser cookies or login secrets; yt-dlp runs as a clean public search.
    env.pop("YOUTUBE_COOKIES", None)
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([exe, "--no-warnings", "--no-progress", "--skip-download", "--flat-playlist",
                               "--dump-single-json", "--socket-timeout", "6", "--playlist-end", str(result_limit), search_target],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=max(4.0, min(12.0, timeout)), env=env, creationflags=no_window)
        if proc.returncode != 0 or not proc.stdout.strip():
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "public video search failed"}), encoding="utf-8")
            return None
        data = json.loads(proc.stdout)
        entries = data.get("entries", []) if isinstance(data, dict) else []
        candidate = _select_video_candidate([r for r in entries if isinstance(r, dict)], entity)
        if not candidate:
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "no strong exact-name public video match"}), encoding="utf-8")
            return None
        # A short metadata lookup provides a usable duration/license when the flat search entry omits it.
        detail = candidate
        try:
            det = subprocess.run([exe, "--no-warnings", "--no-progress", "--skip-download", "--dump-single-json",
                                  "--no-playlist", "--socket-timeout", "7", "--extractor-retries", "1",
                                  str(candidate["webpage_url"])], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=6, env=env, creationflags=no_window)
            if det.returncode == 0 and det.stdout.strip():
                parsed = json.loads(det.stdout)
                if isinstance(parsed, dict) and str(parsed.get("id", "")) == str(candidate.get("id", "")):
                    detail = {**candidate, **parsed}
        except Exception:
            pass
        duration = float(detail.get("duration") or candidate.get("duration") or 0)
        if duration < 6 or duration > 7200:
            return None
        # Download only a short time section. No full source-video download is requested here.
        section_len = 8.0
        start = max(0.0, min(max(0.0, duration-section_len), duration*0.22))
        section = f"*{start:.2f}-{min(duration, start+section_len):.2f}"
        template = str(cache / f"online_source_{key}.%(ext)s")
        try:
            grab = subprocess.run([exe, "--no-warnings", "--no-progress", "--no-playlist", "--socket-timeout", "6",
                                   "--retries", "1", "--extractor-retries", "1", "--max-filesize", "20M",
                                   "--download-sections", section, "--force-keyframes-at-cuts", "-f",
                                   "best[height<=720]/best", "-o", template, str(detail.get("webpage_url") or candidate["webpage_url"])],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=24, env=env, creationflags=no_window)
            if grab.returncode != 0:
                miss_file.write_text(json.dumps({"time": time.time(), "reason": "bounded video section download failed"}), encoding="utf-8")
                return None
        except Exception:
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "bounded video section download timed out"}), encoding="utf-8")
            return None
        media_candidates = [p for p in cache.glob(f"online_source_{key}.*")
                            if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".m4v"} and p.stat().st_size > 4096]
        if not media_candidates:
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "no short video section downloaded"}), encoding="utf-8")
            return None
        segment = sorted(media_candidates, key=lambda p:p.stat().st_mtime, reverse=True)[0]
        frames_dir = cache / f"online_frames_{key}"; frames_dir.mkdir(parents=True, exist_ok=True)
        # Extract up to four candidate stills; do not run Python frame loops at video frame rate.
        frame_pattern = frames_dir / "frame_%02d.jpg"
        try:
            fr = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(segment),
                                 "-vf", "fps=0.5,scale='min(960,iw)':-2", "-frames:v", "4", "-q:v", "3", str(frame_pattern)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                                creationflags=no_window)
            if fr.returncode != 0:
                return None
        except Exception:
            return None
        frame_paths = sorted(frames_dir.glob("frame_*.jpg"))
        if not frame_paths:
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "no frame candidates extracted"}), encoding="utf-8")
            return None
        selected = None; selected_face = None; selected_score = -1.0; selected_frame_offset = 0.0
        try:
            import cv2
            import numpy as np
            face_cascade = None
            if typ == "person":
                cascade_path = getattr(getattr(cv2, "data", None), "haarcascades", "")
                if cascade_path:
                    face_cascade = cv2.CascadeClassifier(str(Path(cascade_path)/"haarcascade_frontalface_default.xml"))
            for fp in frame_paths:
                frame = cv2.imread(str(fp))
                if frame is None: continue
                faces = []
                if face_cascade is not None and not face_cascade.empty():
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    faces = face_cascade.detectMultiScale(gray, 1.1, 5, minSize=(32, 32))
                face = max(faces, key=lambda b:int(b[2])*int(b[3])) if len(faces) else None
                if typ == "person" and face is None: continue
                sharpness = float(cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
                face_area = (int(face[2])*int(face[3])/(frame.shape[0]*frame.shape[1])) if face is not None else 0.0
                score = sharpness * (1.0 + min(2.0, face_area*20.0))
                if score > selected_score:
                    selected, selected_face, selected_score = frame, face, score
                    try: selected_frame_offset = max(0, int(fp.stem.rsplit("_", 1)[-1]) - 1) * 2.0
                    except (ValueError, IndexError): selected_frame_offset = 0.0
        except Exception:
            selected = None
        if selected is None:
            miss_file.write_text(json.dumps({"time": time.time(), "reason": "no suitable frame detected"}), encoding="utf-8")
            return None
        output = cache / f"online_video_{key}.png"
        cutout = _grabcut_subject(selected, output, person=(typ == "person"))
        if not cutout:
            try:
                import cv2
                from PIL import Image
                rgb = cv2.cvtColor(selected, cv2.COLOR_BGR2RGB)
                Image.fromarray(rgb).save(output, "PNG")
            except Exception:
                return None
        title = re.sub(r"\s+", " ", str(detail.get("title") or candidate.get("title") or "")).strip()[:200]
        channel = re.sub(r"\s+", " ", str(detail.get("channel") or detail.get("uploader") or candidate.get("channel") or candidate.get("uploader") or "")).strip()[:120]
        source_url = str(detail.get("webpage_url") or candidate.get("webpage_url") or "")
        license_name = re.sub(r"\s+", " ", str(detail.get("license") or "reuse license not verified")).strip()[:100]
        frame_time = start + selected_frame_offset
        credit = f"{name}: frame at {frame_time:.1f}s from \"{title}\" by {channel or 'unknown channel'}; {license_name}; {source_url}"
        meta = {"name": name, "path": str(output), "source": "public_video_frame", "credit": credit,
                "license": license_name, "source_url": source_url, "video_title": title,
                "video_channel": channel, "frame_source_time_seconds": round(frame_time, 2),
                "background_removed": bool(cutout), "retrieved_at": time.time(),
                "note": "public video search; no cookies/access restriction bypass used"}
        meta_file.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        miss_file.unlink(missing_ok=True)
        return {"kind": "image", **meta}
    except Exception as exc:
        try: miss_file.write_text(json.dumps({"time": time.time(), "reason": f"{type(exc).__name__}: {str(exc)[:120]}"}), encoding="utf-8")
        except OSError: pass
        return None


def resolve_entity_asset(entity: dict, root: str | Path, *, cache_dir: str | Path | None = None,
                         timeout: float = 5.0, opener=None, allow_video_search: bool = False,
                         yt_dlp: str = "yt-dlp", ffmpeg: str = "ffmpeg", video_query: str = "",
                         video_timeout: float = 10.0, video_max_results: int = 5) -> dict:
    """Return a cached/licensed image candidate, a public-video still, or a nameplate fallback."""
    name = _slug(str(entity.get("name", "")))
    if not name:
        return {"kind": "nameplate", "path": None, "reason": "empty entity name"}
    typ = str(entity.get("type", "")).lower()
    public_status = str(entity.get("public_status", "unknown")).lower()
    is_person = typ == "person"
    # Never search for or display a photo of a person explicitly marked private.
    if is_person and public_status == "private":
        return {"kind": "nameplate", "path": None, "reason": "person explicitly marked private"}
    # Unknown people only qualify if public video search demonstrates repeated exact-name
    # references on independent public channels. A single namesake result is not enough.
    if is_person and public_status != "public":
        if allow_video_search:
            video = public_video_frame_asset(entity, root, query=video_query or str(entity.get("image_query", "")),
                cache_dir=cache_dir, yt_dlp=yt_dlp, ffmpeg=ffmpeg, timeout=video_timeout, max_results=video_max_results)
            if video:
                return video
        return {"kind": "nameplate", "path": None, "reason": "person not verified public by exact-name video references"}
    curated = curated_asset(name, root)
    if curated:
        return {"kind": "image", "path": str(curated), "source": "curated", "credit": "Curated local asset",
                "license": "user-provided; confirm reuse rights", "source_url": ""}
    identity = verify_wikipedia_identity(name, timeout=timeout, opener=opener)
    reason = "no exact Commons image with attributable license" if identity else "no exact non-disambiguation Wikipedia article"
    try:
        if not identity:
            raise LookupError("no exact non-disambiguation Wikipedia article")
        candidates = _commons_candidates(name, timeout=timeout, opener=opener)
        scored = sorted(((_candidate_score(str(c.get("title", "")), name), c) for c in candidates),
                        key=lambda pair: pair[0], reverse=True)
        for score, page in scored:
            if score <= 0:
                continue
            info = (page.get("imageinfo") or [{}])[0]
            url = info.get("thumburl") or info.get("url")
            if not url:
                continue
            ext = info.get("extmetadata") or {}
            license_name = _metadata_value(ext, "LicenseShortName") or _metadata_value(ext, "UsageTerms")
            artist = _metadata_value(ext, "Artist") or _metadata_value(ext, "Credit")
            attribution = _metadata_value(ext, "Attribution")
            if not license_name or not (artist or attribution):
                continue
            source_url = str(info.get("descriptionurl") or "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(str(page.get("title", "")).replace(" ", "_")))
            cache_root = Path(cache_dir or (Path(root) / "work" / "entity_assets"))
            cache_root.mkdir(parents=True, exist_ok=True)
            key = re.sub(r"[^a-zA-Z0-9_-]+", "_", _norm(name)).strip("_")[:64]
            dest = cache_root / f"wikimedia_{key}.jpg"
            if not dest.is_file():
                _download_to(dest, str(url), timeout=max(8.0, timeout), opener=opener)
            credit = f"{name}: {artist or attribution}; {license_name}; {source_url}"
            meta = {"name": name, "path": str(dest), "source": "Wikimedia Commons", "credit": credit,
                    "license": license_name, "artist": artist, "attribution": attribution,
                    "source_url": source_url, "wikipedia_url": (identity or {}).get("url", ""), "retrieved_at": time.time()}
            meta_path = dest.with_suffix(".json")
            meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"kind": "image", **meta}
    except Exception as exc:
        reason = f"Wikimedia lookup failed: {type(exc).__name__}: {str(exc)[:130]}"
    if allow_video_search:
        video = public_video_frame_asset(entity, root, query=video_query or str(entity.get("image_query", "")),
            cache_dir=cache_dir, yt_dlp=yt_dlp, ffmpeg=ffmpeg, timeout=video_timeout, max_results=video_max_results)
        if video:
            return video
        reason += "; no exact usable public-video frame found"
    return {"kind": "nameplate", "path": None, "reason": reason}


def record_missing(entity: dict, root: str | Path, *, run_name: str = "") -> None:
    base = Path(root) / "work" / "entity_assets"
    base.mkdir(parents=True, exist_ok=True)
    path = base / "missing_entities.jsonl"
    record = {"name": _text(entity.get("name")), "type": str(entity.get("type", "")),
              "run": str(run_name), "public_status": str(entity.get("public_status", "unknown")), "time": time.time()}
    if not record["name"]: return
    with _LOCK:
        rows = []
        try:
            rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
        except (OSError, json.JSONDecodeError): pass
        rows.append(record)
        cutoff = time.time() - 90 * 86400
        rows = [r for r in rows if float(r.get("time", 0)) >= cutoff]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.replace(tmp, path)


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:100]


def record_found(entity: dict, root: str | Path, *, run_name: str = "", source: str = "") -> None:
    """Record resolution so people-missing stops listing names once an image is available."""
    base = Path(root) / "work" / "entity_assets"
    base.mkdir(parents=True, exist_ok=True)
    path = base / "missing_entities.jsonl"
    record = {"name": _text(entity.get("name")), "type": str(entity.get("type", "")),
              "run": str(run_name), "public_status": str(entity.get("public_status", "unknown")),
              "status": "found", "source": str(source), "time": time.time()}
    if not record["name"]: return
    with _LOCK:
        rows = []
        try: rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
        except (OSError, json.JSONDecodeError): pass
        rows.append(record)
        cutoff = time.time() - 90 * 86400
        rows = [r for r in rows if float(r.get("time", 0)) >= cutoff]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.replace(tmp, path)


def list_missing(root: str | Path, limit: int = 100) -> list[dict]:
    path = Path(root) / "work" / "entity_assets" / "missing_entities.jsonl"
    latest: dict[str, dict] = {}
    try:
        for line in path.read_text("utf-8").splitlines():
            if not line.strip(): continue
            row = json.loads(line); key = _norm(str(row.get("name", "")))
            if key: latest[key] = row
    except (OSError, json.JSONDecodeError):
        return []
    people = [r for r in latest.values() if r.get("status", "missing") != "found"
              and curated_asset(str(r.get("name", "")), root) is None]
    return sorted(people, key=lambda r: float(r.get("time", 0)), reverse=True)[:max(1, int(limit))]


def append_attributions(description: str, credits: list[str]) -> str:
    unique = list(dict.fromkeys(str(c).strip() for c in credits if str(c).strip()))
    if not unique: return description
    groups = {}
    for credit in unique:
        low = credit.lower()
        if "wikimedia commons" in low or "wikimedia.org" in low or "creativecommons.org" in low:
            heading = "Image credits (Wikimedia Commons / openly licensed media):"
        elif "youtube.com/watch" in low or "youtu.be/" in low or "frame from \"" in low:
            heading = "Source-video stills (verify reuse rights for your jurisdiction/use):"
        else:
            heading = "Additional visual credits:"
        groups.setdefault(heading, []).append(credit)
    block = "\n\n".join(heading + "\n" + "\n".join(f"- {c}" for c in rows) for heading, rows in groups.items())
    if block in description: return description
    return (description.rstrip() + "\n\n" + block)[:4900]


def speaker_frame_asset(entity: dict, speaker_name: str, media_path: str | Path, timestamp: float,
                        cache_dir: str | Path, *, ffmpeg: str = "ffmpeg") -> dict | None:
    """Use a source-video frame only when metadata says the named public person is the speaker."""
    name = _text(entity.get("name"))
    if (str(entity.get("type", "")).lower() != "person"
            or str(entity.get("public_status", "unknown")).lower() != "public"
            or not name or _norm(name) != _norm(speaker_name)):
        return None
    cache = Path(cache_dir); cache.mkdir(parents=True, exist_ok=True)
    key = re.sub(r"[^A-Za-z0-9_-]+", "_", _norm(name)).strip("_")[:64]
    out = cache / f"speaker_frame_{key}_{int(max(0,float(timestamp))*10):06d}.jpg"
    if not out.is_file():
        import subprocess
        proc = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0,float(timestamp)):.3f}",
                               "-i", str(media_path), "-frames:v", "1", "-q:v", "3", str(out)],
                              capture_output=True, text=True, timeout=20)
        if proc.returncode or not out.is_file() or out.stat().st_size < 1024:
            out.unlink(missing_ok=True)
            return None
    return {"kind": "image", "path": str(out), "source": "source_video_frame",
            "credit": "Frame captured from the credited source video; source is listed in the video description",
            "license": "source-video frame; rights follow source video", "source_url": ""}
