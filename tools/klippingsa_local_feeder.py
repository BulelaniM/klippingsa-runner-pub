"""Lightweight external-drive (D:\\) YouTube feeder -> Private Kaggle queue -> 24/7 GitHub Actions cloud render."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
FEEDER_ROOT = DATA_ROOT / "feeder_stage"
TEMP_ROOT = DATA_ROOT / "temp"
CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
DATASET_SLUG = "klippingsa-cloud-queue"
YUNET_SRC = DATA_ROOT / "cache/models/yunet/face_detection_yunet_2023mar.onnx"
LWAZI_VOICE_REF_NAME = "lwazi_desk_20261201_conditioning.wav"
LWAZI_VOICE_REF_SHA256 = "8470080705e6967d1849cb68fab295e153fce4656ef7d6cc3e7cb367331cba28"
LWAZI_VOICE_REF_SRC = Path(
    os.environ.get(
        "KLIPPINGSA_LWAZI_VOICE_REF",
        f"D:/SA_Viral_Bot/Lwazis_Desk/voices/{LWAZI_VOICE_REF_NAME}",
    )
)
READINESS_SRC = DATA_ROOT / "reports/provider_readiness.json"
DEFAULT_YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"

if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))


def require_external_drive(root: Path = DATA_ROOT) -> None:
    """Ensure all downloads/staging go onto mounted external drive D:\\ and never C:\\."""
    drive = root.drive.rstrip(":\\/").upper()
    anchor = Path(root.anchor) if root.anchor else None
    if not drive or drive == "C" or anchor is None or not anchor.exists():
        raise RuntimeError("EXTERNAL_DRIVE_D_UNAVAILABLE")


def _stage_lwazi_voice_ref(
    models_dir: Path,
    *,
    src_path: Path | None = None,
    expected_sha256: str | None = None,
) -> tuple[Path, str]:
    """Verify Lwazi's conditioning WAV SHA-256 and bundle it into the private Kaggle models dir."""
    src = Path(src_path) if src_path is not None else Path(LWAZI_VOICE_REF_SRC)
    if not src.is_file():
        raise FileNotFoundError(f"LWAZI_VOICE_REF_MISSING: {src}")
    h = hashlib.sha256()
    with src.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    actual_sha = h.hexdigest().lower()
    expected = (
        expected_sha256 if expected_sha256 is not None else LWAZI_VOICE_REF_SHA256
    ).strip().lower()
    if expected and actual_sha != expected:
        raise RuntimeError(
            f"LWAZI_VOICE_REF_SHA256_MISMATCH: expected={expected} actual={actual_sha}"
        )
    models_dir.mkdir(parents=True, exist_ok=True)
    dst = models_dir / LWAZI_VOICE_REF_NAME
    shutil.copy2(src, dst)
    return dst, actual_sha


def _configure_env_and_paths() -> None:
    require_external_drive(DATA_ROOT)
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    FEEDER_ROOT.mkdir(parents=True, exist_ok=True)
    for sub in ("cache/long", "cache/short", "state", "dataset"):
        (FEEDER_ROOT / sub).mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = str(TEMP_ROOT)
    os.environ["TMP"] = str(TEMP_ROOT)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"

    creds = dotenv_values(DEV_ROOT / ".env")
    for key in (
        "KLIPPINGSA_PAID_GEMINI_API_KEY",
        "GEMINI_API_KEY",
        "KLIPPINGSA_GEMINI_KEY_POOL",
        "GROQ_API_KEY",
        "KAGGLE_USERNAME",
        "KAGGLE_API_TOKEN",
    ):
        if not str(os.environ.get(key) or "").strip():
            val = str(creds.get(key) or "").strip()
            if val:
                os.environ[key] = val

    tok_path = DEV_ROOT / "config/oauth/klippingsa/token.local.json"
    if tok_path.is_file() and not str(os.environ.get("KLIPPINGSA_YT_TOKEN_JSON") or "").strip():
        os.environ["KLIPPINGSA_YT_TOKEN_JSON"] = tok_path.read_text("utf-8").strip()
    cs_path = DEV_ROOT / "client_secret.json"
    if cs_path.is_file() and not str(os.environ.get("KLIPPINGSA_YT_CLIENT_SECRET_JSON") or "").strip():
        os.environ["KLIPPINGSA_YT_CLIENT_SECRET_JSON"] = cs_path.read_text("utf-8").strip()


def _ytdlp_base_cmd() -> list[str]:
    return [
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


def _pub_dates_from_meta(meta: dict[str, Any]) -> tuple[str, str]:
    upload_date = str(meta.get("upload_date") or dt.date.today().strftime("%Y%m%d")).strip()
    pub_iso = (
        f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
        if len(upload_date) == 8 and upload_date.isdigit()
        else dt.date.today().isoformat()
    )
    pub_at = f"{pub_iso}T00:00:00+00:00"
    if isinstance(meta.get("timestamp"), (int, float)):
        pub_at = dt.datetime.fromtimestamp(float(meta["timestamp"]), dt.timezone.utc).isoformat()
    return pub_iso, pub_at


def _is_fresh_pub(published_at: str, max_days: float = 7.0, *, now_ts: float | None = None) -> bool:
    raw = str(published_at or "").strip()
    if not raw:
        return False
    try:
        iso = raw if "T" in raw else f"{raw[:10]}T00:00:00+00:00"
        pub_dt = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        now = float(now_ts) if now_ts is not None else dt.datetime.now(dt.timezone.utc).timestamp()
        return (now - pub_dt.timestamp()) <= max_days * 86400.0
    except Exception:
        return False


def _download_source_thumb(vid: str, meta: dict[str, Any], out_path: Path) -> None:
    if out_path.is_file() and out_path.stat().st_size > 4096:
        return
    for url in (
        f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg",
        str(meta.get("thumbnail") or "").strip(),
        f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
    ):
        if not url:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                raw = resp.read()
            if len(raw) > 4096:
                out_path.write_bytes(raw)
                return
        except Exception:
            continue


def _probe_meta_cookieless(url: str) -> dict[str, Any] | None:
    try:
        proc = subprocess.run(
            [*_ytdlp_base_cmd(), "--skip-download", "--dump-single-json", url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=55,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        obj = json.loads(proc.stdout)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def _yt_meta_max_video_height(yt_meta: dict[str, Any]) -> int | None:
    """Return max available video height from yt-dlp metadata formats, or None if unknown."""
    heights: list[int] = []
    for fmt in yt_meta.get("formats") or []:
        if not isinstance(fmt, dict):
            continue
        if str(fmt.get("vcodec") or "").lower() == "none":
            continue
        try:
            h = int(fmt.get("height") or 0)
        except (TypeError, ValueError):
            h = 0
        if h > 0:
            heights.append(h)
    return max(heights) if heights else None


def _is_format_unavailable_err(detail: str) -> bool:
    low = str(detail or "").casefold()
    return "requested format is not available" in low or "no video formats found" in low


_EXCLUDED_FOREIGN_RECAP_PUBS = frozenset({"bachelor fantake", "scru face jean"})


def _is_excluded_feeder_source(pub: str, title: str, cid: str, *, sr: Any, lr: Any) -> bool:
    """Return True if source is corporate IP, blocked/clipper-hub channel/publisher, or YPP-unsafe topic."""
    pub_cf = str(pub or "").strip().casefold()
    cid_s = str(cid or "").strip()
    if pub_cf and pub_cf in _EXCLUDED_FOREIGN_RECAP_PUBS:
        return True
    try:
        from tools import klippingsa_trend_radar as tr

        if tr.is_excluded_youtube_source(pub, title, cid_s):
            return True
    except Exception:
        pass
    if sr.is_corporate_copyright_source(pub, title, cid_s):
        return True
    is_hub_fn = getattr(sr, "is_clipper_hub_source", None)
    if callable(is_hub_fn) and is_hub_fn(pub, title, cid_s):
        return True
    is_unsafe_fn = getattr(sr, "is_ypp_unsafe_topic", None)
    if callable(is_unsafe_fn) and is_unsafe_fn(title):
        return True
    if cid_s and cid_s in getattr(sr, "BLOCKED_CHANNEL_IDS", ()):
        return True
    if pub_cf and pub_cf in getattr(sr, "BLOCKED_PUBLISHERS", ()):
        return True
    if pub_cf and pub_cf in getattr(lr, "LONG_FORM_EXCLUDED_PUBLISHERS", ()):
        return True
    return False


def _download_long_slice_cookieless(
    vid: str,
    meta: dict[str, Any],
    cache_dir: Path,
    *,
    win_start: float,
    win_end: float,
    reason_out: list[str] | None = None,
) -> Path | None:
    mp4_path = cache_dir / f"{vid}_1080p.mp4"
    if mp4_path.is_file() and mp4_path.stat().st_size >= 1_000_000:
        return mp4_path

    url = f"https://www.youtube.com/watch?v={vid}"
    dur = float(meta.get("duration") or 0.0)
    common = _ytdlp_base_cmd()
    fmt_args = [
        "-S", "res:1080,vcodec:h264",
        "-f", "bv*[height<=1080][height>=720]+ba/b[height>=720]",
        "--merge-output-format", "mp4",
    ]
    sec_fmt_args = [
        "-S", "res:1080,vcodec:h264",
        "-f", (
            "bv*[height<=1080][height>=720][protocol^=http]+ba[protocol^=http][language^=en]/"
            "bv*[height<=1080][height>=720][protocol^=http]+ba[protocol^=http]/"
            "bv*[height<=1080][height>=720]+ba/b[height>=720]"
        ),
        "--merge-output-format", "mp4",
    ]
    raw_mp4 = cache_dir / f"{vid}_raw.mp4"
    for p_left in cache_dir.glob(f"{vid}*.part*"):
        p_left.unlink(missing_ok=True)
    raw_mp4.unlink(missing_ok=True)

    # Primary: partial section remux download (zero full-file download, zero local CPU re-encoding)
    # NOTE: do NOT pass --max-filesize here, or yt-dlp checks full-video Content-Length and rejects >1h podcasts!
    if dur > 780.0 and (win_end - win_start) >= 180.0:
        section_spec = f"*{int(win_start)}-{int(win_end)}"
        mp4_path.unlink(missing_ok=True)
        span_s = win_end - win_start
        sec_timeout = 180 if span_s <= 365.0 else (480 if span_s > 420.0 else 300)
        try:
            sec_proc = subprocess.run(
                [
                    *common,
                    "--download-sections", section_spec,
                    "--concurrent-fragments", "8",
                    *sec_fmt_args,
                    "-o", str(mp4_path),
                    url,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=sec_timeout,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            print(f"[feeder] section_dl_fail vid={vid} rc=timeout err={type(exc).__name__}", flush=True)
            sec_proc = None
        if sec_proc is not None and sec_proc.returncode == 0 and mp4_path.is_file() and mp4_path.stat().st_size >= 2_000_000:
            return mp4_path
        if sec_proc is not None:
            tail = ((sec_proc.stderr or sec_proc.stdout or "").strip().splitlines() or [""])[-1][:220]
            print(f"[feeder] section_dl_fail vid={vid} rc={sec_proc.returncode} tail={tail!r}", flush=True)
            if reason_out is not None and tail:
                reason_out.append(tail)
        elif reason_out is not None:
            reason_out.append("section_timeout")
        mp4_path.unlink(missing_ok=True)
        for p_left in cache_dir.glob(f"{vid}*.part*"):
            p_left.unlink(missing_ok=True)
        if dur > 1800.0:
            return None
        if sec_proc is not None and _is_format_unavailable_err(
            (sec_proc.stderr or sec_proc.stdout or "")
        ):
            return None

    # Fallback: concurrent fragment download (~25-45s) + zero-CPU `-c copy` slice
    try:
        full_proc = subprocess.run(
            [*common, "--concurrent-fragments", "4", "--max-filesize", "1400M", *fmt_args, "-o", str(raw_mp4), url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        print(f"[feeder] full_dl_fail vid={vid} rc=timeout err={type(exc).__name__}", flush=True)
        if reason_out is not None:
            reason_out.append(f"full_timeout:{type(exc).__name__}")
        full_proc = None

    if full_proc is not None and full_proc.returncode != 0:
        tail = ((full_proc.stderr or full_proc.stdout or "").strip().splitlines() or [""])[-1][:220]
        print(f"[feeder] full_dl_fail vid={vid} rc={full_proc.returncode} tail={tail!r}", flush=True)
        if reason_out is not None and tail:
            reason_out.append(tail)

    if full_proc is not None and full_proc.returncode == 0 and raw_mp4.is_file() and raw_mp4.stat().st_size >= 1_000_000:
        if dur > 780.0 and (win_end - win_start) >= 240.0:
            try:
                slice_proc = subprocess.run(
                    [
                        "ffmpeg", "-nostdin", "-y", "-v", "error",
                        "-ss", f"{win_start:.2f}", "-t", f"{win_end - win_start:.2f}",
                        "-i", str(raw_mp4), "-c", "copy", "-movflags", "+faststart", str(mp4_path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
            except (subprocess.TimeoutExpired, OSError):
                slice_proc = None
            raw_mp4.unlink(missing_ok=True)
            if slice_proc is not None and slice_proc.returncode == 0 and mp4_path.is_file() and mp4_path.stat().st_size >= 1_000_000:
                return mp4_path
            mp4_path.unlink(missing_ok=True)
        else:
            raw_mp4.replace(mp4_path)
            return mp4_path

    raw_mp4.unlink(missing_ok=True)
    for p_left in cache_dir.glob(f"{vid}*.part*"):
        p_left.unlink(missing_ok=True)
    return None


def _download_short_cookieless(
    vid: str,
    cache_dir: Path,
    *,
    reason_out: list[str] | None = None,
) -> Path | None:
    mp4_path = cache_dir / f"{vid}.mp4"
    if mp4_path.is_file() and mp4_path.stat().st_size >= 200_000:
        return mp4_path
    url = f"https://www.youtube.com/watch?v={vid}"
    try:
        proc = subprocess.run(
            [
                *_ytdlp_base_cmd(),
                "--concurrent-fragments", "4",
                "--max-filesize", "120M",
                "-f", "bv*[height<=1920]+ba/b[ext=mp4]/b",
                "--merge-output-format", "mp4",
                "-o", str(mp4_path),
                url,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        print(f"[feeder] short_dl_fail vid={vid} rc=timeout err={type(exc).__name__}", flush=True)
        if reason_out is not None:
            reason_out.append(f"short_timeout:{type(exc).__name__}")
        proc = None
    if proc is not None and proc.returncode == 0 and mp4_path.is_file() and mp4_path.stat().st_size >= 200_000:
        return mp4_path
    if proc is not None and proc.returncode != 0:
        tail = ((proc.stderr or proc.stdout or "").strip().splitlines() or [""])[-1][:220]
        print(f"[feeder] short_dl_fail vid={vid} rc={proc.returncode} tail={tail!r}", flush=True)
        if reason_out is not None and tail:
            reason_out.append(tail)
    mp4_path.unlink(missing_ok=True)
    for p_left in cache_dir.glob(f"{vid}*.part*"):
        p_left.unlink(missing_ok=True)
    return None


def _load_state(state_path: Path) -> dict[str, Any]:
    try:
        if state_path.is_file():
            obj = json.loads(state_path.read_text("utf-8"))
            if isinstance(obj, dict):
                return obj
    except Exception:
        pass
    return {}


def _prune_cache(cache_sub: Path, *, active_vids: set[str], seen_urls: set[str], now_ts: float) -> int:
    removed = 0
    if not cache_sub.is_dir():
        return 0
    cutoff = now_ts - 7 * 86400.0
    for item in cache_sub.iterdir():
        if not item.is_dir():
            continue
        vid = item.name
        url = f"https://www.youtube.com/watch?v={vid}"
        is_published = url in seen_urls
        has_payload = (item / "meta.json").is_file() or any(item.glob("*.mp4"))
        is_empty_orphan = (vid not in active_vids) and not has_payload
        is_stale = (vid not in active_vids) and (item.stat().st_mtime < cutoff)
        if is_published or is_empty_orphan or is_stale:
            shutil.rmtree(item, ignore_errors=True)
            removed += 1
    return removed


def _prune_bundle_cache(
    bundle_cache_root: Path,
    *,
    active_bids: set[str],
    seen_urls: set[str],
    now_ts: float,
    sr: Any,
    lr: Any,
) -> int:
    removed = 0
    if not bundle_cache_root.is_dir():
        return 0
    cutoff = now_ts - 7 * 86400.0
    for item in bundle_cache_root.iterdir():
        if not item.is_dir():
            continue
        bid = item.name
        if bid in active_bids:
            continue
        bjson = item / "bundle.json"
        if not bjson.is_file():
            shutil.rmtree(item, ignore_errors=True)
            removed += 1
            continue
        try:
            bmeta = json.loads(bjson.read_text("utf-8"))
            clips = bmeta.get("clips") or []
            usable = 0
            for cl in clips:
                rvid = str(cl.get("source_id") or "").strip()
                rurl = str(cl.get("url") or f"https://www.youtube.com/watch?v={rvid}")
                rpub = str(cl.get("publisher") or cl.get("channel") or "").strip()
                rtitle = str(cl.get("public_title") or cl.get("title") or "").strip()
                rcid = str(cl.get("channel_id") or cl.get("publisher_id") or "").strip()
                rpub_at = str(cl.get("published_at") or cl.get("published") or "")
                rmp4 = item / "clips" / rvid / f"{rvid}_1080p.mp4"
                if (
                    rvid
                    and rmp4.is_file()
                    and rurl not in seen_urls
                    and _is_fresh_pub(rpub_at, max_days=7.0, now_ts=now_ts)
                    and not _is_excluded_feeder_source(rpub, rtitle, rcid, sr=sr, lr=lr)
                ):
                    usable += 1
            if usable < 2 or item.stat().st_mtime < cutoff:
                shutil.rmtree(item, ignore_errors=True)
                removed += 1
        except Exception:
            shutil.rmtree(item, ignore_errors=True)
            removed += 1
    return removed


def _supplement_short_candidates_ytdlp(
    yt: Any,
    *,
    fire_topics: dict[str, Any] | None,
    seen_urls: set[str],
    seen_titles: set[str],
    existing_vids: set[str],
    rejected_vids: dict[str, Any],
    now_ts: float,
    sr: Any,
    lr: Any,
    max_extra: int = 16,
) -> list[dict[str, Any]]:
    """Zero-quota YouTube search supplement for Shorts when API search quota is exhausted or thin."""
    import isodate

    raw_qs = [str(q).strip() for q in ((fire_topics or {}).get("search_queries") or []) if str(q).strip()]
    queries = list(raw_qs[:4])
    for fb in (
        "South Africa YouTuber drama responds",
        "Mzansi celebrity streamer beef clip",
        "South Africa podcast drama highlights",
    ):
        if len(queries) >= 5:
            break
        if fb not in queries:
            queries.append(fb)

    cand_vids: list[str] = []
    seen_local = set(existing_vids) | set(rejected_vids.keys()) | set(getattr(sr, "CONTROL_IDS", ()))
    for q in queries[:5]:
        for vid in lr._ytdlp_search_video_ids(f"{q} shorts", max_results=8):
            if vid not in seen_local:
                seen_local.add(vid)
                cand_vids.append(vid)
        if len(cand_vids) >= 35:
            break
    if not cand_vids:
        return []

    try:
        vid_resp = yt.videos().list(
            part="contentDetails,snippet,statistics",
            id=",".join(cand_vids[:35]),
        ).execute()
    except Exception:
        return []

    vid_rows = list(vid_resp.get("items") or [])
    ch_countries: dict[str, str] = {}
    cids = sorted({
        str((vr.get("snippet") or {}).get("channelId") or "").strip()
        for vr in vid_rows
        if str((vr.get("snippet") or {}).get("channelId") or "").strip()
    })
    if cids and callable(getattr(yt, "channels", None)):
        try:
            ch_resp = yt.channels().list(part="snippet", id=",".join(cids[:50])).execute()
            for ch_it in ch_resp.get("items") or []:
                ch_id = str(ch_it.get("id") or "").strip()
                if ch_id:
                    ch_countries[ch_id] = str((ch_it.get("snippet") or {}).get("country") or "").strip().upper()
        except Exception:
            pass

    out: list[dict[str, Any]] = []
    for vr in vid_rows:
        vid = str(vr.get("id") or "").strip()
        snip = vr.get("snippet") or {}
        stats = vr.get("statistics") or {}
        cid = str(snip.get("channelId") or "").strip()
        pub_title = str(snip.get("channelTitle") or "").strip()
        cat_id = str(snip.get("categoryId") or "").strip()
        ch_country = ch_countries.get(cid, "")
        title = str(snip.get("title") or "").strip()
        url = f"https://www.youtube.com/watch?v={vid}"
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or not cid
            or (bool(ch_country) and ch_country != "ZA")
            or _is_excluded_feeder_source(pub_title, title, cid, sr=sr, lr=lr)
            or cat_id in {"10", "17", "20", "25"}
            or str(snip.get("liveBroadcastContent") or "none") != "none"
        ):
            continue
        try:
            dur = float(isodate.parse_duration(str((vr.get("contentDetails") or {}).get("duration") or "")).total_seconds())
        except Exception:
            continue
        has_sa = (ch_country == "ZA") or bool(sr._SA_CONTEXT_RE.search(f"{title} {pub_title}"))
        if (
            not (25.0 <= dur <= 240.0)
            or url in seen_urls
            or not title
            or title.casefold() in seen_titles
            or sr._is_off_niche_title(title, require_sa_for_international=False)
            or not has_sa
            or bool(sr._NON_CLIP_TRENDING_RE.search(title))
            or bool(sr._NON_CLIP_TRENDING_RE.search(pub_title))
        ):
            continue
        pub_at = str(snip.get("publishedAt") or "").strip()
        if not _is_fresh_pub(pub_at, max_days=7.0, now_ts=now_ts):
            continue
        age_h = lr._parse_age_hours(pub_at, now_ts=now_ts)
        view_cnt = int(stats.get("viewCount") or 0)
        comment_cnt = int(stats.get("commentCount") or 0)
        vph, viral_heat = lr._compute_viral_heat(view_cnt, comment_cnt, age_h)
        if view_cnt < 3000 and vph < 150.0:
            continue
        out.append({
            "vid": vid,
            "search_anchor": title,
            "publisher_hint": pub_title or "SA Trending",
            "channel_id": cid,
            "title": title,
            "published_at": pub_at,
            "primary": True,
            "view_count": view_cnt,
            "views_per_hour": vph,
            "viral_heat": viral_heat,
            "age_hours": round(age_h, 1),
            "ch_country": ch_country,
            "allow_discovered_sa": True,
            "source": "ytdlp_short_supplement",
        })
    out.sort(key=lambda r: float(r.get("viral_heat") or 0.0), reverse=True)
    return out[:max_extra]


class _ZeroSearchQuotaYTProxy:
    """Delegate YouTube Data API calls while disabling .search() (100-unit quota burn)."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.search = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


_LAST_TRANSCRIPT_NET_TS = 0.0


def _prefetch_transcript_json(
    vid: str,
    mp4_path: Path,
    *,
    cache_dir: Path,
    time_offset_s: float = 0.0,
    max_duration_s: float | None = None,
) -> Path | None:
    """Pre-fetch $0 YouTube json3 transcript on residential PC and persist transcript.json beside media."""
    global _LAST_TRANSCRIPT_NET_TS
    if not mp4_path.is_file():
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    tr_path = cache_dir / "transcript.json"
    media_sha = _sha256_file(mp4_path)
    if tr_path.is_file():
        try:
            existing = json.loads(tr_path.read_text("utf-8"))
            if (
                isinstance(existing, dict)
                and existing.get("source_sha256") == media_sha
                and isinstance(existing.get("words"), list)
                and len(existing["words"]) > 0
                and isinstance(existing.get("segments"), list)
                and len(existing["segments"]) > 0
            ):
                return tr_path
        except Exception:
            pass

    from tools.klippingsa_zero_budget_runner import fetch_youtube_json3_transcript

    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    for attempt in range(2):
        if not in_pytest and _LAST_TRANSCRIPT_NET_TS > 0.0:
            gap = time.monotonic() - _LAST_TRANSCRIPT_NET_TS
            if gap < 2.5:
                time.sleep(2.5 - gap)
        _LAST_TRANSCRIPT_NET_TS = time.monotonic()
        try:
            call_kwargs: dict[str, Any] = {
                "out_dir": cache_dir,
                "source_sha256": media_sha,
                "time_offset_s": float(time_offset_s or 0.0),
                "max_duration_s": max_duration_s,
            }
            if attempt == 1:
                def _run_with_extractor_args(cmd: list[str], **kw: Any) -> Any:
                    patched = list(cmd)
                    extra = ["--ignore-no-formats-error", "--extractor-args", "youtube:player_client=web_safari,web"]
                    if len(patched) >= 2:
                        patched = [patched[0], *extra, *patched[1:]]
                    return subprocess.run(patched, **kw)

                call_kwargs["run"] = _run_with_extractor_args

            payload = fetch_youtube_json3_transcript(vid, **call_kwargs)
            if not payload.get("words") or not payload.get("segments"):
                return None
            tr_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            print(
                f"[feeder] transcript_prefetched vid={vid} words={len(payload['words'])} segs={len(payload['segments'])}",
                flush=True,
            )
            return tr_path
        except Exception as exc:
            err_s = str(exc)
            if attempt == 0 and ("429" in err_s or "too many requests" in err_s.casefold()):
                if not in_pytest:
                    time.sleep(6.0)
                continue
            print(f"[feeder] transcript_prefetch_skip vid={vid} err={err_s[:120]}", flush=True)
            return None
    return None


def _has_clean_transcript_json(cache_dir: Path, *, min_words: int = 8) -> bool:
    """Return True iff cache_dir/transcript.json exists with non-empty segments and >= min_words words."""
    tr_path = Path(cache_dir) / "transcript.json"
    if not tr_path.is_file():
        return False
    try:
        obj = json.loads(tr_path.read_text("utf-8"))
        words = obj.get("words") if isinstance(obj, dict) else None
        segs = obj.get("segments") if isinstance(obj, dict) else None
        return isinstance(words, list) and len(words) >= min_words and isinstance(segs, list) and len(segs) >= 1
    except Exception:
        return False


def _is_bundle_clip_traction_ok(view_count: int, vph: float, *, is_watchlist: bool) -> bool:
    """Allow corroborating multi-clip bundle commentary from fresh channels alongside high-velocity anchors."""
    if is_watchlist:
        return True
    if view_count <= 0 and vph <= 0.0:
        return True
    return view_count >= 150 or vph >= 15.0


def _synthesize_fallback_bundles_from_staged(
    staged_long: list[dict[str, Any]],
    *,
    long_cache_root: Path,
    short_cache_root: Path | None = None,
    bundle_cache_root: Path,
    fire_topics: dict[str, Any] | None,
    seen_urls: set[str],
    rejected_vids: dict[str, Any],
    now_ts: float,
    sr: Any,
    lr: Any,
    require_hd_fn: Any,
    max_bundles: int = 2,
) -> list[dict[str, Any]]:
    """Synthesize clean multi-clip story_bundles from already-staged 1080p clips on shared topics/entities."""
    pool_rows: list[dict[str, Any]] = []
    seen_vids: set[str] = set()

    def _add_row(vid: str, c_dir: Path, meta: dict[str, Any], *, mp4_name: str | None = None) -> None:
        if not vid or vid in seen_vids or vid in rejected_vids:
            return
        mp4_p = c_dir / (mp4_name or f"{vid}_1080p.mp4")
        if not mp4_p.is_file():
            return
        url = str(meta.get("url") or f"https://www.youtube.com/watch?v={vid}")
        pub = str(meta.get("publisher") or meta.get("channel") or "").strip()
        ttl = str(meta.get("public_title") or meta.get("title") or "").strip()
        cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        pub_at = str(meta.get("published_at") or meta.get("published") or "")
        if (
            not ttl
            or url in seen_urls
            or not _is_fresh_pub(pub_at, max_days=7.0, now_ts=now_ts)
            or _is_excluded_feeder_source(pub, ttl, cid, sr=sr, lr=lr)
            or sr._is_off_niche_title(ttl)
        ):
            return
        try:
            require_hd_fn(mp4_p)
        except Exception:
            return
        seen_vids.add(vid)
        pool_rows.append({"vid": vid, "cache_dir": c_dir, "mp4_path": mp4_p, "meta": meta})

    for row in staged_long:
        _add_row(str(row.get("vid") or "").strip(), Path(row["cache_dir"]), dict(row["meta"]))
    if long_cache_root.is_dir():
        for mp in sorted(long_cache_root.glob("*/meta.json")):
            try:
                _add_row(mp.parent.name.strip(), mp.parent, json.loads(mp.read_text("utf-8")))
            except Exception:
                continue
    if short_cache_root is not None and short_cache_root.is_dir():
        for mp in sorted(short_cache_root.glob("*/meta.json")):
            try:
                svid = mp.parent.name.strip()
                smeta = json.loads(mp.read_text("utf-8"))
                _add_row(svid, mp.parent, smeta, mp4_name=f"{svid}.mp4")
            except Exception:
                continue

    if len(pool_rows) < 2:
        return []

    stop_toks = {
        "south", "africa", "african", "mzansi", "podcast", "chill", "episode", "shows", "reacts",
        "drama", "story", "video", "today", "latest", "about", "after", "their", "almost", "smashed",
        "wedding", "cousin", "brand", "watch", "official", "full", "interview", "online",
    }

    def _row_tokens(m: dict[str, Any]) -> set[str]:
        txt = str(m.get("public_title") or m.get("title") or "").casefold()
        return {t for t in re.findall(r"[a-z0-9]{4,}", txt) if t not in stop_toks}

    pool_rows.sort(
        key=lambda r: (
            1 if _has_clean_transcript_json(r["cache_dir"], min_words=20) else 0,
            1 if r["meta"].get("has_en_subs", True) and not r["meta"].get("is_heavy_non_english", False) else 0,
            float(r["meta"].get("views_per_hour") or 0.0),
        ),
        reverse=True,
    )

    groups: list[tuple[str, list[dict[str, Any]]]] = []
    for ht in (fire_topics or {}).get("hot_topics") or []:
        ht_s = str(ht).strip()
        ht_toks = {t for t in re.findall(r"[a-z0-9]{4,}", ht_s.casefold()) if t not in stop_toks}
        if not ht_toks:
            continue
        matched: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for r in pool_rows:
            cid = str(r["meta"].get("channel_id") or r["meta"].get("publisher_id") or r["vid"]).strip()
            if cid in seen_cids:
                continue
            rtoks = _row_tokens(r["meta"])
            if len(ht_toks & rtoks) >= 1 and any(len(t) >= 5 for t in (ht_toks & rtoks)):
                seen_cids.add(cid)
                matched.append(r)
        if len(matched) >= 2:
            groups.append((ht_s, matched))

    if not groups:
        token_buckets: dict[str, list[dict[str, Any]]] = {}
        for r in pool_rows:
            for t in _row_tokens(r["meta"]):
                if len(t) >= 5:
                    token_buckets.setdefault(t, []).append(r)
        for tok, rows in sorted(token_buckets.items(), key=lambda kv: len(kv[1]), reverse=True):
            matched = []
            seen_cids = set()
            for r in rows:
                cid = str(r["meta"].get("channel_id") or r["meta"].get("publisher_id") or r["vid"]).strip()
                if cid in seen_cids:
                    continue
                seen_cids.add(cid)
                matched.append(r)
            if len(matched) >= 2:
                groups.append((f"SA Entertainment: {tok.title()}", matched))
                break

    out_bundles: list[dict[str, Any]] = []
    seen_sigs: set[frozenset[str]] = set()
    for topic_label, rows in groups:
        if len(out_bundles) >= max_bundles:
            break
        picks = rows[:4]
        sig = frozenset(r["vid"] for r in picks)
        if sig in seen_sigs or len(picks) < 2:
            continue
        seen_sigs.add(sig)
        slug = re.sub(r"[^a-z0-9]+", "_", topic_label.lower()).strip("_")[:24] or "sa_bundle"
        bid = f"{slug}_{hashlib.sha256(topic_label.encode('utf-8')).hexdigest()[:8]}"
        b_dir = bundle_cache_root / bid
        clips_meta: list[dict[str, Any]] = []
        for r in picks:
            cvid = r["vid"]
            cl_dir = b_dir / "clips" / cvid
            cl_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(r["mp4_path"], cl_dir / f"{cvid}_1080p.mp4")
            th_p = r["cache_dir"] / "source_thumb.jpg"
            if th_p.is_file():
                shutil.copy2(th_p, cl_dir / "source_thumb.jpg")
            tr_p = r["cache_dir"] / "transcript.json"
            if tr_p.is_file():
                shutil.copy2(tr_p, cl_dir / "transcript.json")
            cmeta = dict(r["meta"])
            cmeta["search_anchor"] = topic_label
            (cl_dir / "meta.json").write_text(json.dumps(cmeta, ensure_ascii=False, indent=2), encoding="utf-8")
            clips_meta.append(cmeta)
        b_meta = {
            "schema_v": 5,
            "bundle_id": bid,
            "topic": topic_label,
            "query": topic_label,
            "combined_heat": round(sum(float(c.get("views_per_hour") or 0.0) for c in clips_meta), 2),
            "clips": clips_meta,
            "staged_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        (b_dir / "bundle.json").write_text(json.dumps(b_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[feeder] bundle_synthesized_from_staged id={bid} clips={[c['source_id'] for c in clips_meta]}", flush=True)
        out_bundles.append({
            "bundle_id": bid,
            "topic": topic_label,
            "query": topic_label,
            "cache_dir": b_dir,
            "meta": b_meta,
        })
    return out_bundles


def _backfill_shorts_from_staged_long(
    staged_shorts: list[dict[str, Any]],
    *,
    staged_long: list[dict[str, Any]],
    long_cache_root: Path,
    max_shorts: int,
    seen_short_vids: set[str],
    seen_urls: set[str],
    seen_titles: set[str],
    rejected_vids: dict[str, Any],
    now_ts: float,
    sr: Any,
    lr: Any,
    require_hd_fn: Any,
) -> list[dict[str, Any]]:
    """Backfill Shorts queue from verified 1080p drama clips in staged_long / cache/long."""
    if len(staged_shorts) >= max_shorts:
        return []

    candidates: list[dict[str, Any]] = []
    seen_local = set(seen_short_vids)

    def _consider(vid: str, cache_dir: Path, meta: dict[str, Any]) -> None:
        if not vid or vid in seen_local or vid in rejected_vids:
            return
        mp4_p = cache_dir / f"{vid}_1080p.mp4"
        if not mp4_p.is_file():
            return
        url = str(meta.get("url") or f"https://www.youtube.com/watch?v={vid}").strip()
        title = str(meta.get("public_title") or meta.get("title") or "").strip()
        pub = str(meta.get("publisher") or meta.get("channel") or "").strip()
        cid = str(meta.get("channel_id") or meta.get("publisher_id") or "").strip()
        pub_at = str(meta.get("published_at") or meta.get("published") or "")
        if (
            not title
            or url in seen_urls
            or title.casefold() in seen_titles
            or not _is_fresh_pub(pub_at, max_days=7.0, now_ts=now_ts)
            or _is_excluded_feeder_source(pub, title, cid, sr=sr, lr=lr)
            or sr._is_off_niche_title(title)
            or sr._NON_CLIP_TRENDING_RE.search(title)
            or sr._NON_CLIP_TRENDING_RE.search(pub)
            or int(meta.get("drama_score") or 75) < 60
        ):
            return
        try:
            require_hd_fn(mp4_p)
        except Exception:
            return
        seen_local.add(vid)
        smeta = dict(meta)
        smeta["backfilled_from"] = "staged_long"
        has_tr = _has_clean_transcript_json(cache_dir, min_words=20)
        en_ok = bool(smeta.get("has_en_subs", True)) and not bool(smeta.get("is_heavy_non_english", False))
        candidates.append((has_tr, en_ok, int(smeta.get("drama_score") or 75), {"vid": vid, "mp4": mp4_p, "meta": smeta, "polished": None}))

    for row in staged_long:
        _consider(str(row.get("vid") or "").strip(), Path(row["cache_dir"]), dict(row["meta"]))
    if len(staged_shorts) + len(candidates) < max_shorts and long_cache_root.is_dir():
        for mp in sorted(long_cache_root.glob("*/meta.json")):
            try:
                _consider(mp.parent.name.strip(), mp.parent, json.loads(mp.read_text("utf-8")))
            except Exception:
                continue

    candidates.sort(key=lambda item: (1 if item[0] else 0, 1 if item[1] else 0, item[2]), reverse=True)
    added: list[dict[str, Any]] = []
    for _tr_ok, _en_ok, _sc, row in candidates:
        if len(staged_shorts) >= max_shorts:
            break
        staged_shorts.append(row)
        seen_short_vids.add(row["vid"])
        added.append(row)
        print(f"[feeder] short_backfill_from_long vid={row['vid']} pub={row['meta'].get('publisher')!r}", flush=True)
    return added


def _merge_unique_candidates(primary: list[dict[str, Any]], secondary: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_vids: set[str] = set()
    for row in [*primary, *secondary]:
        vid = str(row.get("vid") or "").strip()
        if not vid or vid in seen_vids:
            continue
        seen_vids.add(vid)
        merged.append(row)
    return merged


def _prioritize_bundle_clips_in_long_candidates(
    long_cands: list[dict[str, Any]],
    bundles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Put clips belonging to multi-clip story_bundles ahead of standalone episodes."""
    bundle_vids: set[str] = set()
    for bun in bundles:
        for cl in bun.get("clips") or []:
            vid = str(cl.get("vid") or cl.get("source_id") or "").strip()
            if vid:
                bundle_vids.add(vid)
    if not bundle_vids:
        return long_cands
    return sorted(
        long_cands,
        key=lambda c: (
            1 if str(c.get("vid") or "").strip() in bundle_vids else 0,
            1 if c.get("source") == "trend_radar" else 0,
            int(c.get("drama_score") or 0),
            float(c.get("viral_heat") or 0.0),
        ),
        reverse=True,
    )


def _dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _enforce_dataset_size_budget(
    ds_dir: Path,
    *,
    max_bytes: int = 1750 * 1024 * 1024,
) -> dict[str, Any]:
    """Keep staged Kaggle dataset comfortably below Kaggle's ~2 GiB zip 404 limit."""
    trimmed: list[str] = []
    initial_bytes = _dir_bytes(ds_dir)
    total_bytes = initial_bytes
    if total_bytes <= max_bytes:
        total_mib = round(total_bytes / (1024 * 1024), 2)
        print(f"[feeder] dataset_budget total_mib={total_mib} trimmed={trimmed}", flush=True)
        return {"initial_mib": total_mib, "total_mib": total_mib, "max_mib": round(max_bytes / (1024 * 1024), 2), "trimmed": trimmed}

    def _prune_stage_bucket(bucket: str, min_keep: int) -> None:
        nonlocal total_bytes
        b_dir = ds_dir / bucket
        if not b_dir.is_dir():
            return
        items = [p for p in b_dir.iterdir() if p.is_dir()]
        # Prune largest items first so one greedy trim restores budget cleanly.
        items.sort(key=_dir_bytes, reverse=True)
        while total_bytes > max_bytes and len(items) > min_keep:
            victim = items.pop(0)
            v_bytes = _dir_bytes(victim)
            shutil.rmtree(victim, ignore_errors=True)
            total_bytes = max(0, total_bytes - v_bytes)
            trimmed.append(f"{bucket}/{victim.name}")

    _prune_stage_bucket("story_bundles", 1)
    if total_bytes > max_bytes:
        _prune_stage_bucket("story_bundles", 0)
    if total_bytes > max_bytes:
        _prune_stage_bucket("long_queue", 2)
    if total_bytes > max_bytes:
        _prune_stage_bucket("queue", 4)
    if total_bytes > max_bytes:
        _prune_stage_bucket("long_queue", 1)
    if total_bytes > max_bytes:
        _prune_stage_bucket("queue", 1)

    total_bytes = _dir_bytes(ds_dir)
    total_mib = round(total_bytes / (1024 * 1024), 2)
    print(f"[feeder] dataset_budget total_mib={total_mib} trimmed={trimmed}", flush=True)
    return {
        "initial_mib": round(initial_bytes / (1024 * 1024), 2),
        "total_mib": total_mib,
        "max_mib": round(max_bytes / (1024 * 1024), 2),
        "trimmed": trimmed,
    }


def run_feeder(
    *,
    max_long: int = 3,
    max_shorts: int = 6,
    upload: bool = False,
    force_upload: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    _configure_env_and_paths()
    from klippingsa_drama_research import require_hd_video
    import klippingsa_neural_director as nd
    from tools import klippingsa_gha_long_runner as lr
    from tools import klippingsa_gha_runner as sr
    from tools import klippingsa_trend_radar as tr
    from tools.klippingsa_kaggle_render import _kaggle_env, detect_kaggle_username
    from tools.klippingsa_stage_cloud_queue import CONTROL_IDS as LEGACY_CTRL, _collect_sources as _collect_legacy_shorts

    state_path = FEEDER_ROOT / "feeder_state.json"
    prev_state = _load_state(state_path)
    now_ts = time.time()
    raw_rejected = prev_state.get("rejected_vids") or {}
    rejected_vids: dict[str, dict[str, Any]] = {
        k: v for k, v in raw_rejected.items()
        if isinstance(v, dict) and float(v.get("ts") or 0.0) >= (now_ts - 7 * 86400.0)
    }

    yt, _creds, _vol_token, ch_item = sr._youtube_client(FEEDER_ROOT)
    yt_no_search = _ZeroSearchQuotaYTProxy(yt)
    seen_urls, seen_titles = sr._already_published_sources(yt, ch_item, FEEDER_ROOT)
    watchlist = sr._load_watchlist()
    allowed_cids = {cfg["channel_id"] for cfg in watchlist.values()}
    intl_cids = {cfg["channel_id"] for cfg in watchlist.values() if cfg.get("require_sa_for_international_titles")}

    dna_path = DEV_ROOT / "styles/klippingsa/clipped_sa_dna.json"
    dna = json.loads(dna_path.read_text("utf-8")) if dna_path.is_file() else {}
    director = nd.KlippingSANeuralDirector(FEEDER_ROOT / "state", dna=dna)

    # 1. Zero-quota SA Entertainment Trend Radar + Watchlist Seed Bundle Discovery
    fire_topics = tr.fetch_live_sa_trends(max_topics=12, state_dir=FEEDER_ROOT / "state")
    if not (fire_topics.get("hot_topics") or fire_topics.get("search_queries")):
        fire_topics = lr._fetch_sa_fire_topics_live(FEEDER_ROOT / "state")

    wl_long_cands = lr._discover_long_candidates(
        yt_no_search,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        max_candidates=24,
        fire_topics=fire_topics,
        use_viral_search=False,
    )
    raw_short_cands = sr._discover_fresh_candidates(
        yt_no_search,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        max_candidates=24,
        fire_topics=fire_topics,
    )
    radar_res = tr.discover_trending_youtube_clips(
        fire_topics,
        max_age_hours=120.0,
        max_results_per_topic=12,
        max_total=40,
        max_queries=10,
        yt=yt_no_search,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seen_vids=set(rejected_vids.keys()) | set(getattr(sr, "CONTROL_IDS", ())),
        seed_candidates=[*wl_long_cands, *raw_short_cands],
    )
    print(
        f"[feeder] trend_radar topics={len(fire_topics.get('hot_topics') or [])} "
        f"long={len(radar_res.get('long_candidates') or [])} "
        f"short={len(radar_res.get('short_candidates') or [])} "
        f"bundles={len(radar_res.get('story_bundles') or [])}",
        flush=True,
    )

    long_cands = _merge_unique_candidates(
        list(radar_res.get("long_candidates") or []),
        wl_long_cands,
    )
    long_cands = [
        c for c in long_cands
        if c["vid"] not in rejected_vids
        and not _is_excluded_feeder_source(
            str(c.get("publisher_hint") or ""),
            str(c.get("title") or ""),
            str(c.get("channel_id") or ""),
            sr=sr,
            lr=lr,
        )
    ]
    long_cands = lr._rank_long_candidates_with_gemini(long_cands, dna=dna, fire_topics=fire_topics)
    long_cands = _prioritize_bundle_clips_in_long_candidates(
        long_cands,
        list(radar_res.get("story_bundles") or []),
    )

    # Order candidates with channel diversity first (one per creator before any second pick)
    first_ch_cands: list[dict[str, Any]] = []
    extra_ch_cands: list[dict[str, Any]] = []
    seen_rank_cids: set[str] = set()
    for c in long_cands:
        ckey = str(c.get("channel_id") or c.get("publisher_hint") or c["vid"]).strip()
        if ckey not in seen_rank_cids:
            seen_rank_cids.add(ckey)
            first_ch_cands.append(c)
        else:
            extra_ch_cands.append(c)

    staged_long: list[dict[str, Any]] = []
    staged_ch_counts: dict[str, int] = {}
    failed_dl_vids: set[str] = set()
    long_cache_root = FEEDER_ROOT / "cache/long"
    for allow_repeat in (False, True):
        if len(staged_long) >= max_long:
            break
        if allow_repeat and len(staged_long) >= min(3, max_long):
            break
        pass_list = extra_ch_cands if allow_repeat else first_ch_cands
        max_per_ch = 2 if allow_repeat else 1
        for cand in pass_list:
            if len(staged_long) >= max_long:
                break
            vid = cand["vid"]
            if any(r["vid"] == vid for r in staged_long) or vid in failed_dl_vids or vid in rejected_vids:
                continue
            cand_cid = str(cand.get("channel_id") or "").strip()
            if cand_cid and staged_ch_counts.get(cand_cid, 0) >= max_per_ch:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            if url in seen_urls:
                continue
            c_dir = long_cache_root / vid
            meta_file = c_dir / "meta.json"
            cached_mp4 = c_dir / f"{vid}_1080p.mp4"

            if cached_mp4.is_file() and meta_file.is_file():
                try:
                    require_hd_video(cached_mp4)
                    qmeta = json.loads(meta_file.read_text("utf-8"))
                    qtitle = str(qmeta.get("public_title") or "").strip()
                    qpub = str(qmeta.get("publisher") or qmeta.get("channel") or "").strip()
                    qcid = str(qmeta.get("channel_id") or qmeta.get("publisher_id") or cand_cid or "").strip()
                    qvc = int(qmeta.get("view_count") or cand.get("view_count") or 0)
                    qvph = float(qmeta.get("views_per_hour") or cand.get("views_per_hour") or 0.0)
                    fresh_slice_ok = (int(qmeta.get("slice_target_seconds") or 0) >= 700) or (float(qmeta.get("duration_s") or 0.0) <= 780.0)
                    fresh_pub_ok = _is_fresh_pub(str(qmeta.get("published_at") or qmeta.get("published") or ""), max_days=7.0, now_ts=now_ts)
                    if (
                        fresh_slice_ok
                        and fresh_pub_ok
                        and qtitle
                        and not _is_excluded_feeder_source(qpub, qtitle, qcid, sr=sr, lr=lr)
                        and (not (qvc > 0 or qvph > 0.0) or lr.has_discovered_creator_traction(qvc, qvph, is_watchlist=(qcid in allowed_cids)))
                        and not sr._is_off_niche_title(qtitle)
                        and not sr._NON_CLIP_TRENDING_RE.search(qtitle)
                        and not sr._NON_CLIP_TRENDING_RE.search(qpub)
                        and int(cand.get("drama_score") or qmeta.get("drama_score") or 0) >= 75
                        and qtitle.casefold() not in seen_titles
                    ):
                        if int(cand.get("drama_score") or 0) > 0:
                            qmeta["drama_score"] = int(cand["drama_score"])
                        staged_long.append({"vid": vid, "cache_dir": c_dir, "meta": qmeta})
                        if cand_cid:
                            staged_ch_counts[cand_cid] = staged_ch_counts.get(cand_cid, 0) + 1
                        continue
                except Exception:
                    pass

            yt_meta = _probe_meta_cookieless(url)
            if not yt_meta:
                failed_dl_vids.add(vid)
                continue
            mcid = str(yt_meta.get("channel_id") or "").strip()
            if mcid and staged_ch_counts.get(mcid, 0) >= max_per_ch:
                continue
            mtitle = str(yt_meta.get("title") or cand.get("title") or "").strip()
            mpub = str(yt_meta.get("channel") or yt_meta.get("uploader") or cand.get("publisher_hint") or "").strip()
            allow_sa_cand = cand.get("source") in {"sa_viral_search", "za_trending", "trend_radar"} and int(cand.get("drama_score") or 0) >= 75
            req_sa = (mcid in intl_cids) or (bool(allowed_cids) and not allow_sa_cand and mcid not in allowed_cids)
            dur = float(yt_meta.get("duration") or 0.0)
            if _is_excluded_feeder_source(mpub, mtitle, mcid, sr=sr, lr=lr) or (allowed_cids and not allow_sa_cand and mcid not in allowed_cids):
                continue
            mvc = int(cand.get("view_count") or yt_meta.get("view_count") or 0)
            mvph = float(cand.get("views_per_hour") or 0.0)
            if (mvc > 0 or mvph > 0.0) and not lr.has_discovered_creator_traction(mvc, mvph, is_watchlist=(mcid in allowed_cids)):
                continue
            pub_iso_chk, pub_at_chk = _pub_dates_from_meta(yt_meta)
            if not _is_fresh_pub(pub_at_chk or pub_iso_chk, max_days=7.0, now_ts=now_ts):
                continue
            if sr._is_off_niche_title(mtitle, require_sa_for_international=req_sa) or sr._NON_CLIP_TRENDING_RE.search(mtitle) or sr._NON_CLIP_TRENDING_RE.search(mpub) or dur < 220.0:
                continue
            if mtitle.casefold() in seen_titles:
                continue
            max_h = _yt_meta_max_video_height(yt_meta)
            if max_h is not None and 0 < max_h < 720:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:MAX_FORMAT_{max_h}P_BELOW_720P"}
                continue

            win_start, win_end = lr._pick_download_window(yt_meta, req_sa_intl=req_sa)
            c_dir.mkdir(parents=True, exist_ok=True)
            cached_mp4.unlink(missing_ok=True)
            dl_errs: list[str] = []
            mp4_path = _download_long_slice_cookieless(
                vid, yt_meta, c_dir, win_start=win_start, win_end=win_end, reason_out=dl_errs
            )
            if not mp4_path:
                failed_dl_vids.add(vid)
                if any(_is_format_unavailable_err(e) for e in dl_errs):
                    rejected_vids[vid] = {"ts": now_ts, "reason": "hd_check:FORMAT_UNAVAILABLE_720P"}
                shutil.rmtree(c_dir, ignore_errors=True)
                print(f"[feeder] long_skip vid={vid} pub={mpub!r} reason=download_failed", flush=True)
                continue
            try:
                require_hd_video(mp4_path)
            except Exception as exc:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:{exc}"}
                shutil.rmtree(c_dir, ignore_errors=True)
                continue

            pub_name = mpub or "MacG"
            ev = director.score_candidate_source(
                mp4_path,
                meta={"publisher": pub_name, "title": mtitle, "drama_score": cand.get("drama_score", 75), "duration_s": dur},
            )
            if ev.get("hard_reject_reason") or float(ev.get("source_score") or 0.0) < 0.45:
                rej = str(ev.get("hard_reject_reason") or f"NEURAL_SCORE_LOW:{ev.get('source_score'):.2f}")
                rejected_vids[vid] = {"ts": now_ts, "reason": rej}
                shutil.rmtree(c_dir, ignore_errors=True)
                continue

            _download_source_thumb(vid, yt_meta, c_dir / "source_thumb.jpg")
            pub_iso, pub_at = _pub_dates_from_meta(yt_meta)
            has_en_subs, is_heavy_non_en = tr.has_clean_english_captions_meta(yt_meta)
            qmeta = {
                "source_id": vid,
                "url": url,
                "publisher": pub_name,
                "publisher_id": mcid,
                "channel": pub_name,
                "channel_id": mcid,
                "public_title": mtitle,
                "title": mtitle,
                "published": pub_iso,
                "published_at": pub_at,
                "source_time_offset": round(win_start, 3),
                "slice_target_seconds": 780,
                "duration_s": round(dur, 2),
                "drama_score": cand.get("drama_score", 75),
                "view_count": int(cand.get("view_count") or yt_meta.get("view_count") or 0),
                "views_per_hour": float(cand.get("views_per_hour") or 0.0),
                "allow_discovered_sa": bool(allow_sa_cand),
                "has_en_subs": has_en_subs,
                "is_heavy_non_english": is_heavy_non_en,
                "neural_source_score": round(float(ev["source_score"]), 4),
                "search_anchor": cand.get("search_anchor") or mtitle,
                "staged_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
            meta_file.write_text(json.dumps(qmeta, ensure_ascii=False, indent=2), encoding="utf-8")
            _prefetch_transcript_json(
                vid,
                mp4_path,
                cache_dir=c_dir,
                time_offset_s=round(win_start, 3),
                max_duration_s=780.0,
            )
            print(f"[feeder] long_staged vid={vid} pub={pub_name!r} score={qmeta['drama_score']} vph={qmeta['views_per_hour']} dur={int(dur)}s slice={win_start:.0f}-{win_end:.0f}s", flush=True)
            staged_long.append({"vid": vid, "cache_dir": c_dir, "meta": qmeta})
            if mcid:
                staged_ch_counts[mcid] = staged_ch_counts.get(mcid, 0) + 1

    # Backfill from valid cached long_queue slices when live search/quota limits fewer than max_long
    if len(staged_long) < max_long and long_cache_root.is_dir():
        backfill_cands: list[dict[str, Any]] = []
        already_staged_vids = {r["vid"] for r in staged_long}
        for bf_meta_p in long_cache_root.glob("*/meta.json"):
            try:
                bf_vid = bf_meta_p.parent.name.strip()
                if bf_vid in already_staged_vids or bf_vid in rejected_vids:
                    continue
                bf_mp4 = bf_meta_p.parent / f"{bf_vid}_1080p.mp4"
                if not bf_mp4.is_file():
                    continue
                bf_meta = json.loads(bf_meta_p.read_text("utf-8"))
                bf_url = str(bf_meta.get("url") or f"https://www.youtube.com/watch?v={bf_vid}").strip()
                bf_title = str(bf_meta.get("public_title") or bf_meta.get("title") or "").strip()
                bf_pub = str(bf_meta.get("publisher") or bf_meta.get("channel") or "").strip()
                bf_cid = str(bf_meta.get("channel_id") or bf_meta.get("publisher_id") or "").strip()
                bf_vc = int(bf_meta.get("view_count") or 0)
                bf_vph = float(bf_meta.get("views_per_hour") or 0.0)
                bf_score = int(bf_meta.get("drama_score") or 0)
                if (
                    not bf_title
                    or bf_url in seen_urls
                    or bf_title.casefold() in seen_titles
                    or not _is_fresh_pub(str(bf_meta.get("published_at") or bf_meta.get("published") or ""), max_days=7.0, now_ts=now_ts)
                    or _is_excluded_feeder_source(bf_pub, bf_title, bf_cid, sr=sr, lr=lr)
                    or sr._is_off_niche_title(bf_title)
                    or sr._NON_CLIP_TRENDING_RE.search(bf_title)
                    or sr._NON_CLIP_TRENDING_RE.search(bf_pub)
                    or ((bf_vc > 0 or bf_vph > 0.0) and not lr.has_discovered_creator_traction(bf_vc, bf_vph, is_watchlist=(bf_cid in allowed_cids)))
                    or bf_score < 75
                ):
                    continue
                require_hd_video(bf_mp4)
                backfill_cands.append({"vid": bf_vid, "cache_dir": bf_meta_p.parent, "meta": bf_meta})
            except Exception:
                continue
        backfill_cands.sort(
            key=lambda r: (
                str(r["meta"].get("published_at") or "")[:10],
                int(r["meta"].get("drama_score") or 75),
                float(r["meta"].get("views_per_hour") or 0.0),
            ),
            reverse=True,
        )
        for bf_cap in (1, 2):
            if len(staged_long) >= max_long or (bf_cap == 2 and len(staged_long) >= min(3, max_long)):
                break
            for bf_row in backfill_cands:
                if len(staged_long) >= max_long:
                    break
                if any(r["vid"] == bf_row["vid"] for r in staged_long):
                    continue
                bf_cid = str(bf_row["meta"].get("channel_id") or bf_row["meta"].get("publisher_id") or "").strip()
                if bf_cid and staged_ch_counts.get(bf_cid, 0) >= bf_cap:
                    continue
                staged_long.append(bf_row)
                if bf_cid:
                    staged_ch_counts[bf_cid] = staged_ch_counts.get(bf_cid, 0) + 1
                print(f"[feeder] long_cache_backfill vid={bf_row['vid']} pub={bf_row['meta'].get('publisher')!r}", flush=True)

    # Discover Shorts metadata up front (prioritizing zero-quota Trend Radar Shorts + watchlist Shorts)
    combined_short_cands = _merge_unique_candidates(
        list(radar_res.get("short_candidates") or []),
        list(raw_short_cands),
    )
    short_cands = [
        c for c in combined_short_cands
        if c["vid"] not in rejected_vids
        and not _is_excluded_feeder_source(
            str(c.get("publisher_hint") or ""),
            str(c.get("title") or ""),
            str(c.get("channel_id") or ""),
            sr=sr,
            lr=lr,
        )
    ]
    if len(short_cands) < max(max_shorts, 10):
        extra_shorts = _supplement_short_candidates_ytdlp(
            yt_no_search,
            fire_topics=fire_topics,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            existing_vids={c["vid"] for c in short_cands},
            rejected_vids=rejected_vids,
            now_ts=now_ts,
            sr=sr,
            lr=lr,
            max_extra=16,
        )
        if extra_shorts:
            print(f"[feeder] short_ytdlp_supplement added={len(extra_shorts)}", flush=True)
            short_cands.extend(extra_shorts)
    short_cands = lr._rank_long_candidates_with_gemini(
        short_cands,
        dna=dna,
        fire_topics=fire_topics,
        min_score=65,
        min_keep=12,
    )
    short_cands.sort(
        key=lambda c: (
            1 if c.get("source") == "trend_radar" else 0,
            int(c.get("drama_score") or 0),
            float(c.get("viral_heat") or 0.0),
        ),
        reverse=True,
    )

    # 1B. Stage Trending Multi-Clip Story Bundles (prioritizing Trend Radar multi-clip bundles first)
    staged_bundles: list[dict[str, Any]] = []
    staged_long_by_vid: dict[str, dict[str, Any]] = {r["vid"]: r for r in staged_long}
    bundle_cache_root = FEEDER_ROOT / "cache/bundles"
    bundle_cache_root.mkdir(parents=True, exist_ok=True)
    raw_bundles = list(radar_res.get("story_bundles") or [])
    seen_bids = {str(b.get("bundle_id") or "") for b in raw_bundles}
    combined_bundle_pool = _merge_unique_candidates(
        list(radar_res.get("clips") or []),
        [*long_cands, *short_cands],
    )
    for syn_b in tr.build_story_bundles_from_candidates(combined_bundle_pool, fire_topics, max_bundles=8):
        if str(syn_b.get("bundle_id") or "") not in seen_bids:
            seen_bids.add(str(syn_b.get("bundle_id") or ""))
            raw_bundles.append(syn_b)
    if len(raw_bundles) < 4:
        for extra_b in lr._discover_trending_story_bundles(
            yt_no_search,
            fire_topics=fire_topics,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            seed_candidates=list(long_cands) + list(short_cands),
            max_bundles=8,
        ):
            if str(extra_b.get("bundle_id") or "") not in seen_bids:
                seen_bids.add(str(extra_b.get("bundle_id") or ""))
                raw_bundles.append(extra_b)
    print(f"[feeder] bundle_discovery count={len(raw_bundles)}", flush=True)
    for bun in raw_bundles:
        if len(staged_bundles) >= 3:
            break
        bid = str(bun.get("bundle_id") or "").strip()
        if not bid:
            continue
        b_dir = bundle_cache_root / bid
        b_json = b_dir / "bundle.json"
        if b_json.is_file():
            try:
                old_b = json.loads(b_json.read_text("utf-8"))
                reusable: list[dict[str, Any]] = []
                if old_b.get("schema_v") == 5:
                    for rcl in old_b.get("clips") or []:
                        rvid = str(rcl.get("source_id") or "").strip()
                        rmp4 = b_dir / "clips" / rvid / f"{rvid}_1080p.mp4"
                        r_url = str(rcl.get("url") or f"https://www.youtube.com/watch?v={rvid}")
                        rpub = str(rcl.get("publisher") or rcl.get("channel") or "").strip()
                        rtitle = str(rcl.get("public_title") or rcl.get("title") or "").strip()
                        rcid = str(rcl.get("channel_id") or rcl.get("publisher_id") or "").strip()
                        rpub_at = str(rcl.get("published_at") or rcl.get("published") or "")
                        rvc = int(rcl.get("view_count") or 0)
                        rvph = float(rcl.get("views_per_hour") or 0.0)
                        if (
                            rvid
                            and rmp4.is_file()
                            and r_url not in seen_urls
                            and rvid not in rejected_vids
                            and _is_fresh_pub(rpub_at, max_days=7.0, now_ts=now_ts)
                            and not _is_excluded_feeder_source(rpub, rtitle, rcid, sr=sr, lr=lr)
                            and _is_bundle_clip_traction_ok(rvc, rvph, is_watchlist=(rcid in allowed_cids))
                        ):
                            reusable.append(rcl)
                if len(reusable) >= 2:
                    staged_bundles.append({
                        "bundle_id": bid,
                        "topic": old_b.get("topic") or bun.get("topic") or bid,
                        "query": old_b.get("query") or bun.get("query") or "",
                        "cache_dir": b_dir,
                        "meta": {**old_b, "clips": reusable},
                    })
                    print(f"[feeder] bundle_cache_hit id={bid} clips={len(reusable)}", flush=True)
                    continue
            except Exception:
                pass

        staged_b_clips: list[dict[str, Any]] = []
        seen_b_cids: set[str] = set()
        for cl in (bun.get("clips") or [])[:10]:
            vid = str(cl.get("vid") or "").strip()
            if not vid or vid in rejected_vids or vid in failed_dl_vids:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            if url in seen_urls:
                continue
            cl_dir = b_dir / "clips" / vid
            if vid in staged_long_by_vid:
                sl_row = staged_long_by_vid[vid]
                sl_meta = dict(sl_row["meta"])
                sl_cid = str(sl_meta.get("channel_id") or sl_meta.get("publisher_id") or cl.get("channel_id") or "").strip()
                sl_pub = str(sl_meta.get("publisher") or sl_meta.get("channel") or "").strip()
                sl_ttl = str(sl_meta.get("public_title") or sl_meta.get("title") or "").strip()
                if _is_excluded_feeder_source(sl_pub, sl_ttl, sl_cid, sr=sr, lr=lr):
                    continue
                if sl_cid and sl_cid in seen_b_cids:
                    continue
                src_mp4 = sl_row["cache_dir"] / f"{vid}_1080p.mp4"
                if src_mp4.is_file():
                    cl_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_mp4, cl_dir / f"{vid}_1080p.mp4")
                    src_th = sl_row["cache_dir"] / "source_thumb.jpg"
                    if src_th.is_file():
                        shutil.copy2(src_th, cl_dir / "source_thumb.jpg")
                    sl_meta["search_anchor"] = bun.get("topic") or sl_meta.get("title") or ""
                    (cl_dir / "meta.json").write_text(json.dumps(sl_meta, ensure_ascii=False, indent=2), encoding="utf-8")
                    staged_b_clips.append(sl_meta)
                    if sl_cid:
                        seen_b_cids.add(sl_cid)
                    print(f"[feeder] bundle_reuse_long id={bid} vid={vid} pub={sl_meta.get('publisher')!r}", flush=True)
                    if len(staged_b_clips) >= 4:
                        break
                    continue

            yt_meta = _probe_meta_cookieless(url)
            if not yt_meta:
                failed_dl_vids.add(vid)
                continue
            mcid = str(yt_meta.get("channel_id") or cl.get("channel_id") or "").strip()
            if mcid and mcid in seen_b_cids:
                continue
            mtitle = str(yt_meta.get("title") or cl.get("title") or "").strip()
            mpub = str(yt_meta.get("channel") or yt_meta.get("uploader") or cl.get("publisher_hint") or "").strip()
            dur = float(yt_meta.get("duration") or cl.get("duration_s") or 0.0)
            bvc = int(cl.get("view_count") or yt_meta.get("view_count") or 0)
            bvph = float(cl.get("views_per_hour") or 0.0)
            if (
                _is_excluded_feeder_source(mpub, mtitle, mcid, sr=sr, lr=lr)
                or not _is_bundle_clip_traction_ok(bvc, bvph, is_watchlist=(mcid in allowed_cids))
                or sr._is_off_niche_title(mtitle, require_sa_for_international=(mcid in intl_cids))
                or sr._NON_CLIP_TRENDING_RE.search(mtitle)
                or sr._NON_CLIP_TRENDING_RE.search(mpub)
                or dur < 60.0
                or (mtitle and mtitle.casefold() in seen_titles)
            ):
                continue
            pub_iso_chk, pub_at_chk = _pub_dates_from_meta(yt_meta)
            if not _is_fresh_pub(pub_at_chk or pub_iso_chk, max_days=7.0, now_ts=now_ts):
                continue
            max_h = _yt_meta_max_video_height(yt_meta)
            if max_h is not None and 0 < max_h < 720:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:MAX_FORMAT_{max_h}P_BELOW_720P"}
                continue

            cl_dir.mkdir(parents=True, exist_ok=True)
            ws0, we0 = lr._pick_download_window(yt_meta, req_sa_intl=(mcid in intl_cids))
            we0 = min(we0, ws0 + 360.0)
            dl_errs_b: list[str] = []
            mp4_path = _download_long_slice_cookieless(vid, yt_meta, cl_dir, win_start=ws0, win_end=we0, reason_out=dl_errs_b)
            if not mp4_path:
                failed_dl_vids.add(vid)
                if any(_is_format_unavailable_err(e) for e in dl_errs_b):
                    rejected_vids[vid] = {"ts": now_ts, "reason": "hd_check:FORMAT_UNAVAILABLE_720P"}
                shutil.rmtree(cl_dir, ignore_errors=True)
                continue
            try:
                require_hd_video(mp4_path)
            except Exception as exc:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:{exc}"}
                shutil.rmtree(cl_dir, ignore_errors=True)
                continue
            pub_name = mpub or cl.get("publisher_hint") or "SA Creator"
            ev = director.score_candidate_source(
                mp4_path,
                meta={"publisher": pub_name, "title": mtitle, "drama_score": cl.get("drama_score", 80), "duration_s": dur},
            )
            if ev.get("hard_reject_reason") or float(ev.get("source_score") or 0.0) < 0.45:
                rejected_vids[vid] = {"ts": now_ts, "reason": str(ev.get("hard_reject_reason") or "NEURAL_SCORE_LOW")}
                shutil.rmtree(cl_dir, ignore_errors=True)
                continue
            _download_source_thumb(vid, yt_meta, cl_dir / "source_thumb.jpg")
            pub_iso, pub_at = _pub_dates_from_meta(yt_meta)
            has_en_subs_b, is_heavy_non_en_b = tr.has_clean_english_captions_meta(yt_meta)
            cl_meta = {
                "source_id": vid,
                "url": url,
                "publisher": pub_name,
                "publisher_id": mcid,
                "channel": pub_name,
                "channel_id": mcid,
                "public_title": mtitle,
                "title": mtitle,
                "published": pub_iso,
                "published_at": pub_at,
                "source_time_offset": round(ws0, 3),
                "slice_target_seconds": 360,
                "duration_s": round(dur, 2),
                "drama_score": cl.get("drama_score", 80),
                "view_count": int(cl.get("view_count") or yt_meta.get("view_count") or 0),
                "views_per_hour": float(cl.get("views_per_hour") or 0.0),
                "allow_discovered_sa": True,
                "has_en_subs": has_en_subs_b,
                "is_heavy_non_english": is_heavy_non_en_b,
                "neural_source_score": round(float(ev["source_score"]), 4),
                "search_anchor": bun.get("topic") or mtitle,
                "staged_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
            (cl_dir / "meta.json").write_text(json.dumps(cl_meta, ensure_ascii=False, indent=2), encoding="utf-8")
            _prefetch_transcript_json(
                vid,
                mp4_path,
                cache_dir=cl_dir,
                time_offset_s=round(ws0, 3),
                max_duration_s=360.0,
            )
            staged_b_clips.append(cl_meta)
            if mcid:
                seen_b_cids.add(mcid)
            if len(staged_b_clips) >= 4:
                break

        if len(staged_b_clips) >= 2:
            b_meta = {
                "schema_v": 5,
                "bundle_id": bid,
                "topic": bun.get("topic") or bid,
                "query": bun.get("query") or "",
                "combined_heat": float(bun.get("combined_heat") or 0.0),
                "clips": staged_b_clips,
                "staged_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
            b_json.write_text(json.dumps(b_meta, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[feeder] bundle_staged id={bid} topic={b_meta['topic']!r} clips={[c['source_id'] for c in staged_b_clips]}", flush=True)
            staged_bundles.append({
                "bundle_id": bid,
                "topic": b_meta["topic"],
                "query": b_meta["query"],
                "cache_dir": b_dir,
                "meta": b_meta,
            })
        else:
            shutil.rmtree(b_dir, ignore_errors=True)

    # Backfill valid (<7d) cached multi-clip bundles even if today's query hash rotated
    if len(staged_bundles) < 2 and bundle_cache_root.is_dir():
        already_bids = {b["bundle_id"] for b in staged_bundles}
        bf_bundles: list[dict[str, Any]] = []
        for bf_bjson in sorted(bundle_cache_root.glob("*/bundle.json")):
            try:
                bf_b = json.loads(bf_bjson.read_text("utf-8"))
                bf_bid = str(bf_b.get("bundle_id") or bf_bjson.parent.name).strip()
                if not bf_bid or bf_bid in already_bids or bf_b.get("schema_v") != 5:
                    continue
                reusable_bf: list[dict[str, Any]] = []
                bf_cids: set[str] = set()
                for rcl in bf_b.get("clips") or []:
                    rvid = str(rcl.get("source_id") or "").strip()
                    rmp4 = bf_bjson.parent / "clips" / rvid / f"{rvid}_1080p.mp4"
                    r_url = str(rcl.get("url") or f"https://www.youtube.com/watch?v={rvid}")
                    rpub = str(rcl.get("publisher") or rcl.get("channel") or "").strip()
                    rtitle = str(rcl.get("public_title") or rcl.get("title") or "").strip()
                    rcid = str(rcl.get("channel_id") or rcl.get("publisher_id") or "").strip()
                    rpub_at = str(rcl.get("published_at") or rcl.get("published") or "")
                    if (
                        rvid
                        and rmp4.is_file()
                        and r_url not in seen_urls
                        and rvid not in rejected_vids
                        and (not rcid or rcid not in bf_cids)
                        and _is_fresh_pub(rpub_at, max_days=7.0, now_ts=now_ts)
                        and not _is_excluded_feeder_source(rpub, rtitle, rcid, sr=sr, lr=lr)
                        and not sr._is_off_niche_title(rtitle)
                        and not sr._NON_CLIP_TRENDING_RE.search(rtitle)
                    ):
                        require_hd_video(rmp4)
                        reusable_bf.append(rcl)
                        if rcid:
                            bf_cids.add(rcid)
                if len(reusable_bf) >= 2:
                    bf_bundles.append({
                        "bundle_id": bf_bid,
                        "topic": bf_b.get("topic") or bf_bid,
                        "query": bf_b.get("query") or "",
                        "cache_dir": bf_bjson.parent,
                        "meta": {**bf_b, "clips": reusable_bf},
                    })
            except Exception:
                continue
        bf_bundles.sort(key=lambda b: float(b["meta"].get("combined_heat") or 0.0), reverse=True)
        for bf_bun in bf_bundles:
            if len(staged_bundles) >= 2:
                break
            staged_bundles.append(bf_bun)
            print(f"[feeder] bundle_cache_backfill id={bf_bun['bundle_id']} clips={len(bf_bun['meta']['clips'])}", flush=True)

    if len(staged_bundles) < 2:
        existing_bids = {str(b.get("bundle_id") or "") for b in staged_bundles}
        for syn_bun in _synthesize_fallback_bundles_from_staged(
            staged_long,
            long_cache_root=long_cache_root,
            short_cache_root=FEEDER_ROOT / "cache/short",
            bundle_cache_root=bundle_cache_root,
            fire_topics=fire_topics,
            seen_urls=seen_urls,
            rejected_vids=rejected_vids,
            now_ts=now_ts,
            sr=sr,
            lr=lr,
            require_hd_fn=require_hd_video,
            max_bundles=max(1, 2 - len(staged_bundles)),
        ):
            if str(syn_bun.get("bundle_id") or "") not in existing_bids:
                staged_bundles.append(syn_bun)
                existing_bids.add(str(syn_bun.get("bundle_id") or ""))
            if len(staged_bundles) >= 2:
                break

    # 2. Stage Shorts Queue (+ legacy backfill on D:\)
    staged_shorts: list[dict[str, Any]] = []
    seen_short_vids: set[str] = set()
    staged_short_ch_counts: dict[str, int] = {}
    short_cache_root = FEEDER_ROOT / "cache/short"
    podcast_cids = {
        str(cfg.get("channel_id") or "").strip()
        for cfg in watchlist.values()
        if "podcast" in str(cfg.get("category") or "").casefold()
    }
    staged_podcast_shorts = 0
    has_non_podcast_short = any(
        str(c.get("channel_id") or "").strip() not in podcast_cids
        and int(c.get("drama_score") or 75) >= 55
        for c in short_cands
    )

    for score_floor in (65, 50):
        if len(staged_shorts) >= max_shorts:
            break
        if score_floor < 65 and len(staged_shorts) >= max(4, max_shorts // 2):
            break
        for cand in short_cands:
            if len(staged_shorts) >= max_shorts:
                break
            vid = cand["vid"]
            cand_drama = int(cand.get("drama_score") or 75)
            if cand_drama < score_floor:
                continue
            cand_cid = str(cand.get("channel_id") or "").strip()
            if _is_excluded_feeder_source(
                str(cand.get("publisher_hint") or ""),
                str(cand.get("title") or ""),
                cand_cid,
                sr=sr,
                lr=lr,
            ):
                continue
            if cand_cid in podcast_cids and has_non_podcast_short and staged_podcast_shorts >= 4:
                continue
            if cand_cid and staged_short_ch_counts.get(cand_cid, 0) >= 2:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            if url in seen_urls or vid in seen_short_vids or vid in failed_dl_vids or vid in rejected_vids:
                continue
            c_dir = short_cache_root / vid
            meta_file = c_dir / "meta.json"
            cached_mp4 = c_dir / f"{vid}.mp4"
            if cached_mp4.is_file() and meta_file.is_file():
                try:
                    require_hd_video(cached_mp4)
                    smeta = json.loads(meta_file.read_text("utf-8"))
                    stitle = str(smeta.get("public_title") or "").strip()
                    spub = str(smeta.get("publisher") or "").strip()
                    sm_cid = str(smeta.get("publisher_id") or cand_cid or "").strip()
                    if sm_cid and staged_short_ch_counts.get(sm_cid, 0) >= 2:
                        continue
                    if (
                        _is_fresh_pub(str(smeta.get("published_at") or smeta.get("published") or ""), max_days=7.0, now_ts=now_ts)
                        and stitle
                        and not _is_excluded_feeder_source(spub, stitle, sm_cid, sr=sr, lr=lr)
                        and not sr._is_off_niche_title(stitle)
                        and not sr._NON_CLIP_TRENDING_RE.search(stitle)
                        and not sr._NON_CLIP_TRENDING_RE.search(spub)
                        and stitle.casefold() not in seen_titles
                    ):
                        smeta["drama_score"] = cand_drama
                        smeta["viral_heat"] = float(cand.get("viral_heat") or smeta.get("viral_heat") or 0.0)
                        meta_file.write_text(json.dumps(smeta, ensure_ascii=False, indent=2), encoding="utf-8")
                        staged_shorts.append({"vid": vid, "mp4": cached_mp4, "meta": smeta, "polished": None})
                        seen_short_vids.add(vid)
                        if sm_cid:
                            staged_short_ch_counts[sm_cid] = staged_short_ch_counts.get(sm_cid, 0) + 1
                            if sm_cid in podcast_cids:
                                staged_podcast_shorts += 1
                        continue
                except Exception:
                    pass

            yt_meta = _probe_meta_cookieless(url)
            if not yt_meta:
                failed_dl_vids.add(vid)
                continue
            mcid = str(yt_meta.get("channel_id") or "").strip()
            if mcid and staged_short_ch_counts.get(mcid, 0) >= 2:
                continue
            if mcid in podcast_cids and has_non_podcast_short and staged_podcast_shorts >= 4:
                continue
            mtitle = str(yt_meta.get("title") or cand.get("title") or "").strip()
            mpub = str(yt_meta.get("channel") or yt_meta.get("uploader") or cand.get("publisher_hint") or "").strip()
            allow_sa_short = bool(cand.get("allow_discovered_sa"))
            dur = float(yt_meta.get("duration") or 0.0)
            if _is_excluded_feeder_source(mpub, mtitle, mcid, sr=sr, lr=lr) or (allowed_cids and not allow_sa_short and mcid not in allowed_cids):
                continue
            req_sa_short = (mcid in intl_cids) or (bool(allowed_cids) and not allow_sa_short and mcid not in allowed_cids)
            pub_iso_s, pub_at_s = _pub_dates_from_meta(yt_meta)
            if not _is_fresh_pub(pub_at_s or pub_iso_s, max_days=7.0, now_ts=now_ts):
                continue
            if (
                sr._is_off_niche_title(mtitle, require_sa_for_international=req_sa_short)
                or sr._NON_CLIP_TRENDING_RE.search(mtitle)
                or sr._NON_CLIP_TRENDING_RE.search(mpub)
                or (allow_sa_short and cand.get("ch_country") != "ZA" and not sr._SA_CONTEXT_RE.search(f"{mtitle} {mpub}"))
                or not (25.0 <= dur <= 240.0)
            ):
                continue
            max_h_s = _yt_meta_max_video_height(yt_meta)
            if max_h_s is not None and 0 < max_h_s < 720:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:MAX_FORMAT_{max_h_s}P_BELOW_720P"}
                continue
            c_dir.mkdir(parents=True, exist_ok=True)
            dl_errs_s: list[str] = []
            mp4_path = _download_short_cookieless(vid, c_dir, reason_out=dl_errs_s)
            if not mp4_path:
                failed_dl_vids.add(vid)
                if any(_is_format_unavailable_err(e) for e in dl_errs_s):
                    rejected_vids[vid] = {"ts": now_ts, "reason": "hd_check:FORMAT_UNAVAILABLE_720P"}
                shutil.rmtree(c_dir, ignore_errors=True)
                continue
            try:
                require_hd_video(mp4_path)
            except Exception as exc:
                rejected_vids[vid] = {"ts": now_ts, "reason": f"hd_check:{exc}"}
                shutil.rmtree(c_dir, ignore_errors=True)
                continue
            pub_name = mpub or "MacG"
            pub_iso, pub_at = _pub_dates_from_meta(yt_meta)
            has_en_subs_s, is_heavy_non_en_s = tr.has_clean_english_captions_meta(yt_meta)
            smeta = {
                "source_id": vid,
                "url": url,
                "publisher": pub_name,
                "publisher_id": mcid,
                "public_title": mtitle,
                "published": pub_iso,
                "published_at": pub_at,
                "drama_score": cand_drama,
                "viral_heat": float(cand.get("viral_heat") or 0.0),
                "allow_discovered_sa": allow_sa_short,
                "has_en_subs": has_en_subs_s,
                "is_heavy_non_english": is_heavy_non_en_s,
                "search_anchor": cand.get("search_anchor") or mtitle,
            }
            meta_file.write_text(json.dumps(smeta, ensure_ascii=False, indent=2), encoding="utf-8")
            staged_shorts.append({"vid": vid, "mp4": mp4_path, "meta": smeta, "polished": None})
            seen_short_vids.add(vid)
            if mcid:
                staged_short_ch_counts[mcid] = staged_short_ch_counts.get(mcid, 0) + 1
                if mcid in podcast_cids:
                    staged_podcast_shorts += 1

    # Backfill from valid cached short MP4s when live YT probe/download leaves < max_shorts
    if len(staged_shorts) < max_shorts and short_cache_root.is_dir():
        bf_shorts: list[dict[str, Any]] = []
        for bf_meta_p in short_cache_root.glob("*/meta.json"):
            try:
                bf_vid = bf_meta_p.parent.name.strip()
                if not bf_vid or bf_vid in seen_short_vids or bf_vid in rejected_vids:
                    continue
                bf_mp4 = bf_meta_p.parent / f"{bf_vid}.mp4"
                if not bf_mp4.is_file():
                    continue
                bf_meta = json.loads(bf_meta_p.read_text("utf-8"))
                bf_url = str(bf_meta.get("url") or f"https://www.youtube.com/watch?v={bf_vid}").strip()
                bf_title = str(bf_meta.get("public_title") or bf_meta.get("title") or "").strip()
                bf_pub = str(bf_meta.get("publisher") or bf_meta.get("channel") or "").strip()
                bf_cid = str(bf_meta.get("publisher_id") or bf_meta.get("channel_id") or "").strip()
                if (
                    not bf_title
                    or bf_url in seen_urls
                    or bf_title.casefold() in seen_titles
                    or not _is_fresh_pub(str(bf_meta.get("published_at") or bf_meta.get("published") or ""), max_days=7.0, now_ts=now_ts)
                    or _is_excluded_feeder_source(bf_pub, bf_title, bf_cid, sr=sr, lr=lr)
                    or sr._is_off_niche_title(bf_title)
                    or sr._NON_CLIP_TRENDING_RE.search(bf_title)
                    or sr._NON_CLIP_TRENDING_RE.search(bf_pub)
                    or int(bf_meta.get("drama_score") or 0) < 50
                ):
                    continue
                require_hd_video(bf_mp4)
                bf_shorts.append({"vid": bf_vid, "mp4": bf_mp4, "meta": bf_meta, "polished": None})
            except Exception:
                continue
        bf_shorts.sort(
            key=lambda r: (
                1 if int(r["meta"].get("drama_score") or 0) >= 65 else 0,
                int(r["meta"].get("drama_score") or 50),
                float(r["meta"].get("viral_heat") or 0.0),
                str(r["meta"].get("published_at") or ""),
            ),
            reverse=True,
        )
        for bf_row in bf_shorts:
            if len(staged_shorts) >= max_shorts:
                break
            bf_cid = str(bf_row["meta"].get("publisher_id") or bf_row["meta"].get("channel_id") or "").strip()
            if bf_cid and staged_short_ch_counts.get(bf_cid, 0) >= 2:
                continue
            staged_shorts.append(bf_row)
            seen_short_vids.add(bf_row["vid"])
            if bf_cid:
                staged_short_ch_counts[bf_cid] = staged_short_ch_counts.get(bf_cid, 0) + 1
            print(f"[feeder] short_cache_backfill vid={bf_row['vid']} pub={bf_row['meta'].get('publisher')!r}", flush=True)

    # Backfill from verified 1080p drama clips in staged_long / cache/long when Shorts < max_shorts (8-10 target)
    if len(staged_shorts) < max_shorts:
        _backfill_shorts_from_staged_long(
            staged_shorts,
            staged_long=staged_long,
            long_cache_root=long_cache_root,
            max_shorts=max_shorts,
            seen_short_vids=seen_short_vids,
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            rejected_vids=rejected_vids,
            now_ts=now_ts,
            sr=sr,
            lr=lr,
            require_hd_fn=require_hd_video,
        )

    # Prioritize clips/bundles with clean prefetched transcript.json and English/code-switched metadata
    staged_long.sort(
        key=lambda r: (
            1 if _has_clean_transcript_json(r["cache_dir"], min_words=20) else 0,
            1 if r["meta"].get("has_en_subs", True) and not r["meta"].get("is_heavy_non_english", False) else 0,
            int(r["meta"].get("drama_score") or 75),
            float(r["meta"].get("views_per_hour") or 0.0),
        ),
        reverse=True,
    )
    staged_bundles.sort(
        key=lambda b: (
            sum(1 for cl in (b["meta"].get("clips") or []) if _has_clean_transcript_json(b["cache_dir"] / "clips" / str(cl.get("source_id") or ""), min_words=20)),
            sum(1 for cl in (b["meta"].get("clips") or []) if cl.get("has_en_subs", True) and not cl.get("is_heavy_non_english", False)),
            float(b["meta"].get("combined_heat") or 0.0),
        ),
        reverse=True,
    )
    staged_shorts.sort(
        key=lambda r: (
            1 if _has_clean_transcript_json(r["mp4"].parent, min_words=8) else 0,
            1 if r["meta"].get("has_en_subs", True) and not r["meta"].get("is_heavy_non_english", False) else 0,
            int(r["meta"].get("drama_score") or 65),
            float(r["meta"].get("viral_heat") or 0.0),
        ),
        reverse=True,
    )

    # 3. Assemble Kaggle dataset on D:\
    ds_dir = FEEDER_ROOT / "dataset"
    if ds_dir.exists():
        shutil.rmtree(ds_dir)
    for sub in ("long_queue", "story_bundles", "queue", "models", "reports"):
        (ds_dir / sub).mkdir(parents=True, exist_ok=True)

    for row in staged_long:
        vid = row["vid"]
        dst = ds_dir / "long_queue" / vid
        dst.mkdir(parents=True, exist_ok=True)
        mp4_src = row["cache_dir"] / f"{vid}_1080p.mp4"
        shutil.copy2(mp4_src, dst / f"{vid}_1080p.mp4")
        (dst / "meta.json").write_text(json.dumps(row["meta"], ensure_ascii=False, indent=2), encoding="utf-8")
        thumb = row["cache_dir"] / "source_thumb.jpg"
        if thumb.is_file():
            shutil.copy2(thumb, dst / "source_thumb.jpg")
        tr_file = _prefetch_transcript_json(
            vid,
            mp4_src,
            cache_dir=row["cache_dir"],
            time_offset_s=float(row["meta"].get("source_time_offset") or 0.0),
            max_duration_s=float(row["meta"].get("slice_target_seconds") or 780.0),
        )
        if tr_file is not None and tr_file.is_file():
            shutil.copy2(tr_file, dst / "transcript.json")

    for row in staged_bundles:
        bid = row["bundle_id"]
        dst = ds_dir / "story_bundles" / bid
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "bundle.json").write_text(json.dumps(row["meta"], ensure_ascii=False, indent=2), encoding="utf-8")
        for cl in (row["meta"].get("clips") or []):
            cvid = str(cl.get("source_id") or "").strip()
            src_cl = row["cache_dir"] / "clips" / cvid
            if not cvid or not src_cl.is_dir():
                continue
            dst_cl = dst / "clips" / cvid
            dst_cl.mkdir(parents=True, exist_ok=True)
            mp4_s = src_cl / f"{cvid}_1080p.mp4"
            if mp4_s.is_file():
                shutil.copy2(mp4_s, dst_cl / f"{cvid}_1080p.mp4")
            meta_s = src_cl / "meta.json"
            if meta_s.is_file():
                shutil.copy2(meta_s, dst_cl / "meta.json")
            th_s = src_cl / "source_thumb.jpg"
            if th_s.is_file():
                shutil.copy2(th_s, dst_cl / "source_thumb.jpg")
            tr_s = _prefetch_transcript_json(
                cvid,
                mp4_s,
                cache_dir=src_cl,
                time_offset_s=float(cl.get("source_time_offset") or 0.0),
                max_duration_s=float(cl.get("slice_target_seconds") or 360.0),
            )
            if tr_s is not None and tr_s.is_file():
                shutil.copy2(tr_s, dst_cl / "transcript.json")

    for row in staged_shorts:
        vid = row["vid"]
        dst = ds_dir / "queue" / vid
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(row["mp4"], dst / f"{vid}.mp4")
        (dst / "meta.json").write_text(json.dumps(row["meta"], ensure_ascii=False, indent=2), encoding="utf-8")
        if row["polished"] is not None:
            shutil.copy2(row["polished"], dst / f"{vid}.polished.json")
        tr_q = _prefetch_transcript_json(
            vid,
            row["mp4"],
            cache_dir=row["mp4"].parent,
            time_offset_s=float(row["meta"].get("source_time_offset") or 0.0),
            max_duration_s=(float(row["meta"].get("slice_target_seconds") or 0.0) or None),
        )
        if tr_q is not None and tr_q.is_file():
            shutil.copy2(tr_q, dst / "transcript.json")

    if not YUNET_SRC.is_file():
        YUNET_SRC.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(DEFAULT_YUNET_URL, YUNET_SRC)
    shutil.copy2(YUNET_SRC, ds_dir / "models" / YUNET_SRC.name)
    lwazi_staged, lwazi_sha = _stage_lwazi_voice_ref(ds_dir / "models")

    if READINESS_SRC.is_file():
        shutil.copy2(READINESS_SRC, ds_dir / "reports" / "provider_readiness.json")
    else:
        (ds_dir / "reports" / "provider_readiness.json").write_text(
            json.dumps(
                {
                    "model_metadata_status": "SUCCESS",
                    "flash_models_ge3": [
                        "gemini-3.8-flash",
                        "gemini-3.7-flash",
                        "gemini-3.6-flash",
                        "gemini-3.5-flash",
                        "gemini-3-flash-preview",
                        "gemini-3.5-flash-lite",
                        "gemini-3.1-flash-lite",
                        "gemini-3.1-flash-lite-preview",
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    username = detect_kaggle_username()
    dataset_id = f"{username}/{DATASET_SLUG}"
    (ds_dir / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "KlippingSA Cloud Queue",
                "id": dataset_id,
                "licenses": [{"name": "other"}],
                "isPrivate": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    budget_info = _enforce_dataset_size_budget(ds_dir)
    staged_long = [r for r in staged_long if (ds_dir / "long_queue" / r["vid"]).is_dir()]
    staged_bundles = [r for r in staged_bundles if (ds_dir / "story_bundles" / r["bundle_id"]).is_dir()]
    staged_shorts = [r for r in staged_shorts if (ds_dir / "queue" / r["vid"]).is_dir()]

    manifest_pairs = sorted(
        [("long", r["vid"]) for r in staged_long]
        + [("bundle", r["bundle_id"]) for r in staged_bundles]
        + [("short", r["vid"]) for r in staged_shorts]
        + [("model", f"{lwazi_staged.name}:{lwazi_sha[:12]}")]
    )
    manifest_sha = hashlib.sha256(json.dumps(manifest_pairs).encode("utf-8")).hexdigest()[:24]
    unchanged = manifest_sha == prev_state.get("last_uploaded_manifest_sha")

    uploaded = False
    upload_skipped_reason = None
    if not staged_long and not staged_bundles and not staged_shorts:
        upload_skipped_reason = "EMPTY_QUEUE"
    elif dry_run:
        upload_skipped_reason = "DRY_RUN"
    elif upload:
        if unchanged and not force_upload:
            upload_skipped_reason = "MANIFEST_UNCHANGED"
        else:
            kenv = _kaggle_env()
            chk = subprocess.run(
                ["kaggle", "datasets", "status", dataset_id],
                env=kenv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if chk.returncode == 0:
                cmd = [
                    "kaggle", "datasets", "version",
                    "-p", str(ds_dir),
                    "-m", f"Feeder sync: {len(staged_long)} long + {len(staged_shorts)} shorts",
                    "-r", "zip",
                ]
            else:
                cmd = ["kaggle", "datasets", "create", "-p", str(ds_dir), "-r", "zip"]
            up_proc = subprocess.run(cmd, env=kenv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
            if up_proc.returncode != 0:
                raise RuntimeError(f"Kaggle upload failed (rc={up_proc.returncode}): {(up_proc.stderr or up_proc.stdout or '')[-300:]}")
            uploaded = True

    pruned_long = _prune_cache(long_cache_root, active_vids={r["vid"] for r in staged_long}, seen_urls=seen_urls, now_ts=now_ts)
    pruned_short = _prune_cache(short_cache_root, active_vids={r["vid"] for r in staged_shorts}, seen_urls=seen_urls, now_ts=now_ts)
    pruned_bundles = _prune_bundle_cache(
        bundle_cache_root,
        active_bids={r["bundle_id"] for r in staged_bundles},
        seen_urls=seen_urls,
        now_ts=now_ts,
        sr=sr,
        lr=lr,
    )

    summary = {
        "updated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "external_root": str(FEEDER_ROOT),
        "dataset_id": dataset_id,
        "staged_long": len(staged_long),
        "staged_bundles": len(staged_bundles),
        "staged_shorts": len(staged_shorts),
        "long_vids": [r["vid"] for r in staged_long],
        "bundle_ids": [r["bundle_id"] for r in staged_bundles],
        "short_vids": [r["vid"] for r in staged_shorts],
        "manifest_sha": manifest_sha,
        "dataset_budget": budget_info,
        "lwazi_voice_ref_sha256": lwazi_sha,
        "last_uploaded_manifest_sha": manifest_sha if uploaded else prev_state.get("last_uploaded_manifest_sha"),
        "uploaded": uploaded,
        "upload_skipped_reason": upload_skipped_reason,
        "pruned": {"long": pruned_long, "short": pruned_short, "bundles": pruned_bundles},
        "rejected_vids": rejected_vids,
    }
    state_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Stage clean cookieless SA clips on D:\\ and sync to Kaggle buffer.")
    parser.add_argument("--max-long", type=int, default=3)
    parser.add_argument("--max-shorts", type=int, default=6)
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--force-upload", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    out = run_feeder(
        max_long=args.max_long,
        max_shorts=args.max_shorts,
        upload=args.upload,
        force_upload=args.force_upload,
        dry_run=args.dry_run,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
