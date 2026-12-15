"""Rights-aware stock-media search/download helpers for Editorial Pro.

Keys are read from environment variables only; never place API keys in config.json.
Pixabay API responses are cached for 24 hours to respect provider guidance.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "work" / "stock_api_cache"
DEFAULT_OUT = ROOT / "work" / "stock_media"
CACHE_TTL_SECONDS = 24 * 60 * 60
MAX_JSON_BYTES = 12 * 1024 * 1024
USER_AGENT = "EditorialPro/8.1 (stock asset discovery; contact: local project owner)"


class StockMediaError(RuntimeError):
    pass


def _clean_query(query: str) -> str:
    query = re.sub(r"[^\w\s,'-]", " ", str(query or ""), flags=re.UNICODE)
    return re.sub(r"\s+", " ", query).strip()[:100]


def _cache_path(cache_key: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / (hashlib.sha256(cache_key.encode("utf-8")).hexdigest() + ".json")


def _http_json(url: str, *, headers: dict[str, str] | None = None, cache_key: str,
               cache_ttl: int = CACHE_TTL_SECONDS, force_refresh: bool = False) -> dict[str, Any]:
    cp = _cache_path(cache_key)
    if not force_refresh and cp.exists() and time.time() - cp.stat().st_mtime < cache_ttl:
        try:
            obj = json.loads(cp.read_text("utf-8"))
            if isinstance(obj, dict):
                return obj
        except (OSError, json.JSONDecodeError):
            cp.unlink(missing_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read(MAX_JSON_BYTES + 1)
            if len(body) > MAX_JSON_BYTES:
                raise StockMediaError("Provider response exceeded the safe JSON size limit")
            data = json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not echo URL: Pixabay's key is a query-string value.
        raise StockMediaError(f"Stock provider returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise StockMediaError(f"Stock provider network error: {type(exc).__name__}") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise StockMediaError("Stock provider returned invalid JSON") from None
    if not isinstance(data, dict):
        raise StockMediaError("Unexpected stock provider response format")
    try:
        cp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    except OSError:
        pass
    return data


def _download(url: str, dest: Path, *, provider: str, max_bytes: int = 80 * 1024 * 1024) -> Path:
    parsed = urllib.parse.urlparse(url)
    allowed_hosts = {
        "pixabay": ("pixabay.com", "cdn.pixabay.com"),
        "pexels": ("pexels.com", "images.pexels.com", "videos.pexels.com"),
        "unsplash": ("unsplash.com", "images.unsplash.com"),
    }.get(provider, ())
    if parsed.scheme != "https" or not any(parsed.hostname == h or (parsed.hostname or "").endswith("." + h) for h in allowed_hosts):
        raise StockMediaError(f"Rejected non-HTTPS or non-provider download URL for {provider}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".download-", suffix=".part", dir=str(dest.parent))
    os.close(tmp_fd)
    tmp = Path(tmp_name)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=45) as resp, tmp.open("wb") as out:
            ctype = str(resp.headers.get("Content-Type", "")).lower()
            if "text/html" in ctype or "application/json" in ctype:
                raise StockMediaError("Provider returned a webpage instead of a media file")
            while True:
                chunk = resp.read(1024 * 512)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise StockMediaError(f"Media download exceeded size limit ({max_bytes // (1024*1024)} MB)")
                out.write(chunk)
        if total < 1024:
            raise StockMediaError("Downloaded media file is unexpectedly small")
        tmp.replace(dest)
        return dest
    except urllib.error.HTTPError as exc:
        raise StockMediaError(f"Media download failed with HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise StockMediaError(f"Media download network error: {type(exc).__name__}") from None
    finally:
        tmp.unlink(missing_ok=True)


def _slug(text: str, max_length: int = 48) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text or "asset"))
    return value.strip("_")[:max_length] or "asset"


def _normalise_pixabay(hit: dict[str, Any], kind: str, query: str) -> dict[str, Any] | None:
    item_id = str(hit.get("id") or "")
    if not item_id:
        return None
    tags = str(hit.get("tags") or "")
    user = str(hit.get("user") or "Pixabay contributor")
    page = str(hit.get("pageURL") or f"https://pixabay.com/{'videos' if kind == 'video' else 'images'}/")
    if kind == "video":
        variants = hit.get("videos") or {}
        choices = [variants.get(k) for k in ("large", "medium", "small", "tiny")]
        choices = [v for v in choices if isinstance(v, dict) and v.get("url") and int(v.get("width") or 0) >= 640]
        if not choices:
            return None
        # Prefer at least 960 px wide, but avoid unnecessarily large source files.
        variant = min(choices, key=lambda v: (0 if int(v.get("width") or 0) >= 960 else 1,
                                              abs(int(v.get("width") or 0) - 1920)))
        url, width, height = variant.get("url"), int(variant.get("width") or 0), int(variant.get("height") or 0)
        duration = float(hit.get("duration") or 0)
        media_kind, ext = "video", ".mp4"
    else:
        url = hit.get("fullHDURL") or hit.get("largeImageURL") or hit.get("webformatURL")
        width, height = int(hit.get("imageWidth") or hit.get("webformatWidth") or 0), int(hit.get("imageHeight") or hit.get("webformatHeight") or 0)
        duration, media_kind, ext = 0.0, "photo", ".jpg"
    if not url:
        return None
    return {"asset_id": f"pixabay_{kind}_{item_id}", "provider": "pixabay", "media_type": media_kind,
            "query": query, "tags": tags, "creator": user, "source_page": page, "download_url": url,
            "width": width, "height": height, "duration_seconds": duration, "extension": ext,
            "license_note": "Pixabay Content License is indicated by the provider; retain this source record and verify the current terms plus any third-party/model/property rights."}


def _pixabay_search(query: str, kind: str, count: int) -> list[dict[str, Any]]:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key:
        return []
    endpoint = "https://pixabay.com/api/videos/" if kind == "video" else "https://pixabay.com/api/"
    params = {"key": key, "q": query, "per_page": max(3, min(10, count)), "safesearch": "true",
              "lang": "en", "min_width": 640, "min_height": 360}
    if kind == "photo":
        params["image_type"] = "photo"
        params["orientation"] = "horizontal"
    cache_key = f"pixabay:{kind}:{query}:{params['per_page']}:v1"  # API key intentionally not stored in cache filename.
    data = _http_json(endpoint + "?" + urllib.parse.urlencode(params), cache_key=cache_key)
    return [x for hit in data.get("hits", []) if (x := _normalise_pixabay(hit, kind, query))]


def _pexels_search(query: str, kind: str, count: int) -> list[dict[str, Any]]:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        return []
    if kind == "video":
        endpoint = "https://api.pexels.com/v1/videos/search"
        path = endpoint + "?" + urllib.parse.urlencode({"query": query, "per_page": max(3, min(8, count)), "orientation": "landscape", "size": "medium"})
        cache_key = f"pexels:video:{query}:{count}:v1"
        data = _http_json(path, headers={"Authorization": key}, cache_key=cache_key)
        out = []
        for v in data.get("videos", []):
            files = [f for f in v.get("video_files", []) if f.get("link") and str(f.get("file_type", "")).lower().endswith("mp4")]
            if not files:
                continue
            f = min(files, key=lambda x: (0 if int(x.get("width") or 0) >= 960 else 1,
                                          abs(int(x.get("width") or 0) - 1920)))
            out.append({"asset_id": f"pexels_video_{v.get('id')}", "provider": "pexels", "media_type": "video",
                        "query": query, "tags": query, "creator": (v.get("user") or {}).get("name", "Pexels contributor"),
                        "source_page": v.get("url", "https://www.pexels.com/videos/"), "download_url": f["link"],
                        "width": int(f.get("width") or 0), "height": int(f.get("height") or 0),
                        "duration_seconds": float(v.get("duration") or 0), "extension": ".mp4",
                        "license_note": "Pexels API asset. Retain attribution/source metadata and verify current Pexels terms for the intended use."})
        return out
    endpoint = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": query, "per_page": max(3, min(8, count)), "orientation": "landscape"})
    data = _http_json(endpoint, headers={"Authorization": key}, cache_key=f"pexels:photo:{query}:{count}:v1")
    out = []
    for p in data.get("photos", []):
        src = p.get("src") or {}
        url = src.get("large2x") or src.get("large") or src.get("original")
        if not url:
            continue
        out.append({"asset_id": f"pexels_photo_{p.get('id')}", "provider": "pexels", "media_type": "photo",
                    "query": query, "tags": query, "creator": p.get("photographer", "Pexels photographer"),
                    "source_page": p.get("url", "https://www.pexels.com/"), "download_url": url,
                    "width": int(p.get("width") or 0), "height": int(p.get("height") or 0),
                    "duration_seconds": 0.0, "extension": ".jpg",
                    "license_note": "Pexels API asset. Retain attribution/source metadata and verify current Pexels terms for the intended use."})
    return out


def _unsplash_search(query: str, count: int) -> list[dict[str, Any]]:
    key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        return []
    endpoint = "https://api.unsplash.com/search/photos?" + urllib.parse.urlencode({"query": query, "per_page": max(3, min(8, count)), "orientation": "landscape", "content_filter": "high"})
    data = _http_json(endpoint, headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
                      cache_key=f"unsplash:photo:{query}:{count}:v1")
    out = []
    for p in data.get("results", []):
        urls = p.get("urls") or {}
        url = urls.get("regular") or urls.get("full") or urls.get("raw")
        if not url:
            continue
        user = p.get("user") or {}
        links = p.get("links") or {}
        out.append({"asset_id": f"unsplash_photo_{p.get('id')}", "provider": "unsplash", "media_type": "photo",
                    "query": query, "tags": " ".join(str(t.get("title", "")) for t in p.get("tags", []) if isinstance(t, dict)),
                    "creator": user.get("name", "Unsplash contributor"), "creator_page": (user.get("links") or {}).get("html", ""),
                    "source_page": links.get("html", "https://unsplash.com/"), "download_url": url,
                    "download_location": links.get("download_location", ""), "width": int(p.get("width") or 0),
                    "height": int(p.get("height") or 0), "duration_seconds": 0.0, "extension": ".jpg",
                    "license_note": "Unsplash API asset. Follow the API guidelines, including its download-location trigger and attribution requirements; verify current terms for the intended use."})
    return out


def search_assets(query: str, *, media_type: str = "video", providers: list[str] | None = None, limit: int = 5) -> list[dict[str, Any]]:
    """Search configured provider APIs. Returns metadata only; limit requests to small batches."""
    q = _clean_query(query)
    if len(q) < 2:
        return []
    if media_type not in {"video", "photo"}:
        raise ValueError("media_type must be 'video' or 'photo'")
    providers = [p.lower() for p in (providers or ["pixabay", "pexels"])]
    limit = max(1, min(8, int(limit)))
    candidates: list[dict[str, Any]] = []
    handlers = {"pixabay": lambda: _pixabay_search(q, media_type, limit),
                "pexels": lambda: _pexels_search(q, media_type, limit),
                "unsplash": lambda: _unsplash_search(q, limit) if media_type == "photo" else []}
    for provider in providers:
        fn = handlers.get(provider)
        if not fn:
            continue
        try:
            candidates.extend(fn())
        except StockMediaError as exc:
            # A provider outage should not take down video production; record safe, key-free status.
            candidates.append({"provider": provider, "error": str(exc), "query": q})
    # Keep the best source-size candidates, de-duplicate, and avoid excess items per provider.
    clean = [c for c in candidates if not c.get("error")]
    clean.sort(key=lambda x: (0 if int(x.get("width") or 0) >= 960 else 1,
                              -int(x.get("width") or 0), x.get("provider", "")))
    out, seen, provider_counts = [], set(), {}
    for c in clean:
        identity = c.get("asset_id")
        if not identity or identity in seen:
            continue
        if provider_counts.get(c["provider"], 0) >= limit:
            continue
        seen.add(identity)
        provider_counts[c["provider"]] = provider_counts.get(c["provider"], 0) + 1
        out.append(c)
    return out


def _unsplash_download_trigger(asset: dict[str, Any]) -> None:
    key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    location = str(asset.get("download_location") or "")
    if not key or not location:
        return
    parsed = urllib.parse.urlparse(location)
    if parsed.scheme != "https" or parsed.hostname not in {"api.unsplash.com"}:
        raise StockMediaError("Rejected unexpected Unsplash download-trigger URL")
    _http_json(location, headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
               cache_key=f"unsplash:download:{asset.get('asset_id')}:{int(time.time() // 3600)}", cache_ttl=0, force_refresh=True)


def download_asset(asset: dict[str, Any], out_dir: str | Path = DEFAULT_OUT, *, max_bytes: int = 80 * 1024 * 1024,
                   validate: bool = True, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                   min_width: int = 960, min_height: int = 540, min_fps: float = 23.0) -> dict[str, Any]:
    provider = str(asset.get("provider") or "").lower()
    media_type = str(asset.get("media_type") or "")
    if provider not in {"pixabay", "pexels", "unsplash"} or media_type not in {"video", "photo"}:
        raise StockMediaError("Invalid stock asset descriptor")
    from source_acquisition import settings,Acquisition
    _acquisition_root=Path(__file__).resolve().parent
    _acquisition_cfg=settings(_acquisition_root)
    if media_type=='video' and _acquisition_cfg['enabled']:
        source_page=asset.get('source_page')
        approved=_acquisition_cfg['approved_sources'].get(source_page)
        manifest=asset.get('format_manifest')
        if not approved or not manifest:raise StockMediaError('APPROVED_STOCK_FORMAT_MANIFEST_REQUIRED')
        def fetch_selected(plan,directory,cap):
            if len(plan['streams'])!=1:raise StockMediaError('COMBINED_STOCK_RENDITION_REQUIRED')
            chosen=next(r for r in manifest['formats'] if r['format_id']==plan['format_selector'])
            target=directory/'source.mp4'
            _download(chosen['url'],target,provider=provider,max_bytes=min(max_bytes,cap))
            return target
        target=Acquisition(_acquisition_root,_acquisition_cfg).acquire(source_page,approved,manifest,fetch_selected,
                     job='stock',detail_reason=approved.get('detail_reason'))
        return {**asset,'local_path':str(target),'downloaded_bytes':target.stat().st_size,'illustrative':True,
                'acquisition_sidecar':str(target.with_suffix(target.suffix+'.acquisition.json'))}
    if provider == "unsplash":
        _unsplash_download_trigger(asset)
    outdir = Path(out_dir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    ext = ".mp4" if media_type == "video" else ".jpg"
    target = (outdir / f"{_slug(asset.get('asset_id'))}{ext}").resolve()
    if outdir not in target.parents:
        raise StockMediaError("Rejected unsafe target path")
    if not target.exists() or target.stat().st_size < 1024:
        _download(str(asset.get("download_url") or ""), target, provider=provider, max_bytes=max_bytes)
    if validate:
        try:
            from media_ingestion import validate_media
            valid, report = validate_media(target, media_kind=media_type, full_decode=(media_type == "video"), ffmpeg=ffmpeg, ffprobe=ffprobe,
                                               min_width=min_width, min_height=min_height, min_fps=min_fps)
            asset["validation"] = report
            if not valid:
                target.unlink(missing_ok=True)
                raise StockMediaError("Downloaded stock media failed validation: " + "; ".join(report.get("errors", [])))
        except ImportError:
            pass
    asset.update({"local_path": str(target), "downloaded_bytes": target.stat().st_size,
                  "downloaded_at": datetime_iso(), "illustrative": True})
    sidecar = target.with_suffix(target.suffix + ".source.json")
    safe_meta = {k: v for k, v in asset.items() if k != "download_url" and k != "download_location"}
    sidecar.write_text(json.dumps(safe_meta, ensure_ascii=False, indent=2), "utf-8")
    return asset


def datetime_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _keywords(text: str, max_terms: int = 7) -> list[str]:
    stop = {"about", "after", "also", "because", "been", "before", "being", "could", "from", "have", "into", "just", "more", "most", "other", "over", "said", "some", "than", "that", "their", "them", "there", "these", "they", "this", "those", "through", "under", "were", "what", "when", "where", "which", "while", "with", "would", "narration", "chapter", "context", "important", "however", "explains", "discusses", "according", "around", "between", "should", "might", "often", "about", "topic"}
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", str(text or "").lower())
    counts: dict[str, int] = {}
    for token in tokens:
        if token not in stop and not token.isdigit():
            counts[token] = counts.get(token, 0) + 1
    return [x for x, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_terms]]


def fetch_documentary_broll(topic: dict[str, Any], beats: list[dict[str, Any]], *, out_dir: str | Path = DEFAULT_OUT,
                            providers: list[str] | None = None, max_assets: int = 4,
                            ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                            min_width: int = 960, min_height: int = 540, min_fps: float = 23.0) -> list[dict[str, Any]]:
    """Fetch a small, cached set of illustrative assets for the documentary tier only.

    The assets are not treated as footage of the actual event. No automated bulk harvesting is used.
    """
    if not any(os.getenv(x, "").strip() for x in ("PIXABAY_API_KEY", "PEXELS_API_KEY", "UNSPLASH_ACCESS_KEY")):
        return []
    max_assets = max(0, min(6, int(max_assets)))
    if not max_assets:
        return []
    providers = providers or ["pixabay", "pexels", "unsplash"]
    topic_text = str(topic.get("topic", ""))[:100]
    queries = [topic_text]
    # only 2 targeted subtopic queries; Pixabay explicitly discourages systematic mass requests.
    for beat in beats[:2]:
        title = _clean_query(str(beat.get("chapter", "")))
        words = _keywords(title, 4)
        q = " ".join(words[:4])
        if len(q) >= 4 and q.lower() not in {x.lower() for x in queries}:
            queries.append(q[:100])
    candidates: list[dict[str, Any]] = []
    for query in queries[:3]:
        candidates.extend(search_assets(query, media_type="video", providers=providers, limit=3))
        candidates.extend(search_assets(query, media_type="photo", providers=providers, limit=2))
    candidates = [a for a in candidates if not a.get("error")]
    # Prefer illustrative stock for context, but avoid downloading the same asset twice.
    deduped, seen = [], set()
    for a in candidates:
        aid = a.get("asset_id")
        if aid and aid not in seen:
            deduped.append(a); seen.add(aid)
    out = []
    for asset in deduped:
        if len(out) >= max_assets:
            break
        try:
            a = download_asset(dict(asset), out_dir, max_bytes=80 * 1024 * 1024, validate=True, ffmpeg=ffmpeg, ffprobe=ffprobe,
                                min_width=min_width, min_height=min_height, min_fps=min_fps)
            out.append(a)
        except Exception as exc:
            # Safe, short, key-free log. Never log request URLs.
            print(f"[stock-media] skipped {asset.get('provider')} asset {asset.get('asset_id')}: {str(exc)[:160]}")
    return out


def best_for_text(assets: list[dict[str, Any]], text: str, used_ids: set[str] | None = None) -> dict[str, Any] | None:
    """Pick the closest illustrative asset using simple lexical relevance, not a factual claim."""
    used_ids = used_ids or set()
    words = set(_keywords(text, 24))
    ranked = []
    for asset in assets:
        if asset.get("asset_id") in used_ids:
            continue
        tags = set(_keywords(str(asset.get("tags", "")) + " " + str(asset.get("query", "")), 30))
        overlap = len(words & tags)
        ranked.append((overlap, asset))
    if not ranked:
        return None
    ranked.sort(key=lambda x: (x[0], int(x[1].get("width") or 0)), reverse=True)
    # If no lexical match, only return asset when it has same topic query tags, else avoid unrelated B-roll.
    score, asset = ranked[0]
    if score <= 0 and not _clean_query(str(asset.get("query", ""))).lower() in _clean_query(text).lower():
        return None
    return asset


def configured_providers() -> dict[str, bool]:
    return {"pixabay": bool(os.getenv("PIXABAY_API_KEY", "").strip()),
            "pexels": bool(os.getenv("PEXELS_API_KEY", "").strip()),
            "unsplash": bool(os.getenv("UNSPLASH_ACCESS_KEY", "").strip())}
