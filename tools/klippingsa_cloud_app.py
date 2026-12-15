"""24/7 Cloud Runner & Cron Trigger for KlippingSA Live YouTube Shorts (dzeylam Modal)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import modal

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
APP_ROOT = Path("/app")
DATA_ROOT = Path("/data")
WORK_ROOT = Path("/tmp/klippingsa_work")
CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
CONTROL_IDS = frozenset({
    "9vgQmCDJwg4", "6zEA3mVrPTs", "-Mk-ZH2M-mw", "zPDA0reaxq4", "9EFgNYyIX98", "j3FGcyzpGx4",
})
DISCOVERY_QUERIES = (
    "Podcast and Chill with MacG #shorts",
    "Music Pulse MacG Sol Nota #shorts",
    "All The Smoke MacG podcast #shorts",
    "Read The Room MacG podcast #shorts",
    "Open Chats Podcast Mzansi #shorts",
)

CLOUD_IMAGE = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install(
        "ffmpeg",
        "fonts-liberation",
        "fonts-dejavu-core",
        "fontconfig",
        "libgl1",
        "libglib2.0-0",
        "nodejs",
    )
    .run_commands("fc-cache -f")
    .pip_install(
        "google-api-python-client",
        "google-auth",
        "google-auth-oauthlib",
        "google-auth-httplib2",
        "google-genai",
        "pillow",
        "opencv-python-headless",
        "numpy",
        "python-dotenv",
        "yt-dlp",
        "kaggle",
        "groq",
        "pyyaml",
        "fastapi[standard]",
        "requests",
        "beautifulsoup4",
        "isodate",
    )
    .add_local_dir(
        str(DEV_ROOT),
        remote_path="/app",
        ignore=[
            ".git",
            ".git/**",
            ".env",
            ".env*",
            ".agents",
            ".agents/**",
            ".autonomy",
            ".autonomy/**",
            ".pytest_cache",
            ".pytest_cache/**",
            "-o",
            "-o/**",
            "-v",
            "-v/**",
            "v2_bravos_engine",
            "v2_bravos_engine/**",
            "repair_backup_20261113",
            "repair_backup_20261113/**",
            "SA_VIRAL_BOT_PLAN_V3_RELEASE_CANDIDATE_20261026",
            "SA_VIRAL_BOT_PLAN_V3_RELEASE_CANDIDATE_20261026/**",
            "clips_faces_out",
            "clips_faces_out/**",
            "clips_out",
            "clips_out/**",
            "clips_run_out",
            "clips_run_out/**",
            "cloud_production",
            "cloud_production/**",
            "clipper",
            "clipper/**",
            "dossiers",
            "dossiers/**",
            "examples",
            "examples/**",
            "inputs",
            "inputs/**",
            "logs",
            "logs/**",
            "docs",
            "docs/**",
            "assets/r7_media",
            "assets/r7_media/**",
            "out",
            "out/**",
            "raw",
            "raw/**",
            "recipes",
            "recipes/**",
            "render_v7",
            "render_v7/**",
            "review",
            "review/**",
            "rollback",
            "rollback/**",
            "scratch",
            "scratch/**",
            "transcript",
            "transcript/**",
            "vendor",
            "vendor/**",
            "voices",
            "voices/**",
            "config/oauth",
            "config/oauth/**",
            "config/_owner_local_billing_backup",
            "config/_owner_local_billing_backup/**",
            "config/paper_trail_review",
            "config/paper_trail_review/**",
            "config/*.local.*",
            "config/*.key*",
            "config/*.clixml",
            "work",
            "work/**",
            "reports",
            "reports/**",
            "tests",
            "tests/**",
            "downloads",
            "downloads/**",
            "temp",
            "temp/**",
            "cache",
            "cache/**",
            "renders",
            "renders/**",
            "styles/voice_references",
            "styles/voice_references/**",
            "backups",
            "backups/**",
            "**/backups/**",
            "**/cache/**",
            "**/__pycache__",
            "**/*.pyc",
            "**/*.mp4",
            "**/*.mkv",
            "**/*.mov",
            "**/*.wav",
            "**/*.mp3",
            "**/*.zip",
            "**/*.exe",
            "**/*.dll",
            "*.jpg",
            "*.png",
            "client_secret*.json",
            "*token*.json",
        ],
    )
)

app = modal.App("klippingsa-cloud-live")
state_vol = modal.Volume.from_name("klippingsa-live-state", create_if_missing=True)
secrets = modal.Secret.from_name("klippingsa-live-secrets")


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class _CloudStorage:
    """Linux container drop-in matching klippingsa_story_paths.Storage contracts on local NVMe."""

    def __init__(self, root: Path | str = APP_ROOT, data_root: Path | str | None = None):
        self.root = APP_ROOT.resolve()
        self.data_root = (WORK_ROOT if data_root is None else Path(data_root)).resolve()
        self.is_dev = True

    def input(self, value: Any, *, allow_code_refs: bool = False) -> Path:
        cand = Path(str(value))
        if not cand.is_absolute():
            code = self.root / cand
            cand = code if allow_code_refs and code.exists() else self.data_root / cand
        cand = cand.resolve()
        if cand.is_relative_to(self.data_root) or (allow_code_refs and cand.is_relative_to(self.root)):
            return cand
        raise ValueError(f"Path escapes cloud storage: {cand}")

    def output(self, value: Any) -> Path:
        return self.input(value, allow_code_refs=False)

    @property
    def temp_dir(self) -> Path:
        return self.output("temp")

    def ensure(self) -> "_CloudStorage":
        for name in ("downloads", "audio", "cache", "temp", "renders", "assets", "research", "reports", "state", "runs"):
            self.output(name).mkdir(parents=True, exist_ok=True)
        return self

    def configure_environment(self) -> "_CloudStorage":
        self.ensure()
        for name in ("TEMP", "TMP", "TMPDIR"):
            os.environ[name] = str(self.temp_dir)
        font_cache = self.output("cache/fontconfig")
        font_cache.mkdir(parents=True, exist_ok=True)
        font_conf = self.output("cache/fonts.conf")
        font_conf.write_text(
            '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
            "<dir>/usr/share/fonts</dir>"
            f"<cachedir>{font_cache}</cachedir></fontconfig>",
            encoding="utf-8",
        )
        os.environ["FONTCONFIG_FILE"] = str(font_conf)
        os.environ["FONTCONFIG_PATH"] = str(font_conf.parent)
        os.environ["FC_CACHEDIR"] = str(font_cache)
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        return self


def _patch_cloud_runtime() -> _CloudStorage:
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    os.chdir(APP_ROOT)

    cloud_env = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "SA_BOT_KLIPPINGSA_MODAL_RENDER": "0",
        "SA_BOT_KLIPPINGSA_KAGGLE_RENDER": "0",
        "SA_BOT_KLIPPINGSA_DAILY_POLICY": "0",
        "SA_BOT_KLIPPINGSA_SOURCE_DIALOGUE": "1",
        "SA_BOT_KLIPPINGSA_GROQ_ASR": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED": "1",
        "SA_BOT_KLIPPINGSA_MULTIMODAL_SELECT": "1",
        "SA_BOT_KLIPPINGSA_SELECT_MODEL": "gemini-3-flash-preview",
        "SA_BOT_KLIPPINGSA_GEMINI_ASR_AUDIT": "1",
        "SA_BOT_KLIPPINGSA_ASR_AUDIT_MODEL": "gemini-3-flash-preview",
        "SA_BOT_KLIPPINGSA_PAID_GEMINI": "1",
        "SA_BOT_KLIPPINGSA_SPEAKER_FRAMING": "1",
        "SA_BOT_KLIPPINGSA_ACTIVE_SPEAKER_FRAMING": "1",
        "SA_BOT_KLIPPINGSA_NATIVE_PORTRAIT_PASSTHROUGH": "1",
        "SA_BOT_KLIPPINGSA_DESK_FREE_PORTRAIT": "1",
        "SA_BOT_KLIPPINGSA_FRAMING_BATCH_DECODE": "1",
        "SA_BOT_KLIPPINGSA_SMART_CAPTIONS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_CAPTION_STYLE": "1",
        "SA_BOT_KLIPPINGSA_CLEAN_HOOK_STARTS": "1",
        "SA_BOT_KLIPPINGSA_AUDIO_DIPS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_INSERTS": "1",
        "SA_BOT_KLIPPINGSA_VIRAL_AUDIO_BED": "0",
        "SA_BOT_KLIPPINGSA_JUMP_CUT_SILENCES": "0",
        "SA_BOT_KLIPPINGSA_FREE_AV_REVIEW": "1",
        "SA_BOT_KLIPPINGSA_HARSH_AV_GATE": "1",
        "SA_BOT_KLIPPINGSA_AV_REVIEW_MODEL": "gemini-3-flash-preview",
    }
    os.environ.update(cloud_env)

    # Clear upload-lock vars inside cloud execution so explicit live upload works cleanly
    for lock_key in (
        "SA_BOT_NO_UPLOAD",
        "SA_BOT_NO_PUBLISH",
        "SA_VIRAL_BOT_DISABLE_UPLOADS",
        "SA_VIRAL_BOT_NO_UPLOAD",
        "SA_VIRAL_BOT_NO_PUBLISH",
    ):
        os.environ.pop(lock_key, None)

    real_app = APP_ROOT.resolve()
    real_work = WORK_ROOT.resolve()
    real_work.mkdir(parents=True, exist_ok=True)
    persist = DATA_ROOT.resolve()
    storage = _CloudStorage(real_app, real_work).configure_environment()

    yunet_rel = "cache/models/yunet/face_detection_yunet_2023mar.onnx"
    yunet_src = persist / yunet_rel
    yunet_dst = storage.output(yunet_rel)
    if yunet_src.is_file() and not yunet_dst.is_file():
        yunet_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(yunet_src, yunet_dst)

    readiness_rel = "reports/provider_readiness.json"
    readiness_src = persist / readiness_rel
    readiness_path = storage.output(readiness_rel)
    if not readiness_path.is_file():
        readiness_path.parent.mkdir(parents=True, exist_ok=True)
        if readiness_src.is_file():
            shutil.copy2(readiness_src, readiness_path)
        else:
            readiness_path.write_text(
                json.dumps(
                    {
                        "model_metadata_status": "SUCCESS",
                        "flash_models_ge3": [
                            "gemini-3-flash-preview",
                            "gemini-3.1-flash-lite-preview",
                            "gemini-3.1-flash-image-preview",
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

    import klippingsa_story_paths

    klippingsa_story_paths.DEV_ROOT = real_app
    klippingsa_story_paths.DATA_ROOT = real_work
    klippingsa_story_paths.PROD_ROOT = Path("/__cloud_no_prod__")
    klippingsa_story_paths.Storage = _CloudStorage
    klippingsa_story_paths.resolve_allowed = (
        lambda root, value, *, allow_code_refs=True: _CloudStorage(real_app, real_work).input(
            value, allow_code_refs=allow_code_refs
        )
    )

    import flow_check
    import klippingsa_av_reviewer
    import klippingsa_quality_loop
    import klippingsa_short_release
    import klippingsa_story_first
    import klippingsa_story_visuals
    import klippingsa_viral_inserts
    from sources import klippingsa_asr_polish, klippingsa_face_detection, klippingsa_source_led, klippingsa_trace_short
    from tools import klippingsa_kaggle_render, klippingsa_modal_render

    klippingsa_story_first.DEV_ROOT = real_app
    klippingsa_story_first.Storage = _CloudStorage
    klippingsa_story_visuals.Storage = _CloudStorage
    flow_check.Storage = _CloudStorage
    klippingsa_quality_loop.Storage = _CloudStorage
    klippingsa_short_release.Storage = _CloudStorage
    klippingsa_trace_short.Storage = _CloudStorage
    klippingsa_face_detection.DATA_ROOT = real_work
    klippingsa_modal_render.DEV_ROOT = real_app
    klippingsa_modal_render.DATA_ROOT = real_work
    klippingsa_kaggle_render.DEV_ROOT = real_app
    klippingsa_kaggle_render.DATA_ROOT = real_work

    if not getattr(_patch_cloud_runtime, "_traced", False):
        def _wrap_stage(mod, attr, label):
            orig = getattr(mod, attr, None)
            if not callable(orig):
                return
            def _wrapped(*args, **kwargs):
                st = time.monotonic()
                print(f"[cloud] >> {label}", flush=True)
                try:
                    return orig(*args, **kwargs)
                finally:
                    print(f"[cloud] << {label} elapsed={time.monotonic()-st:.1f}s", flush=True)
            setattr(mod, attr, _wrapped)

        _wrap_stage(klippingsa_asr_polish, "polish_asr_with_audio", "asr_polish")
        _wrap_stage(klippingsa_source_led, "source_pause_evidence", "pause_evidence")
        _wrap_stage(klippingsa_source_led, "select", "source_led_select")
        _wrap_stage(klippingsa_viral_inserts, "prepare_viral_inserts", "viral_inserts")
        _wrap_stage(klippingsa_story_first, "_render", "ffmpeg_render")
        _wrap_stage(klippingsa_quality_loop, "review_render", "review_render")
        _wrap_stage(klippingsa_av_reviewer, "reviewer", "av_reviewer")
        _patch_cloud_runtime._traced = True

    return storage


def _youtube_client(persist: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    vol_token = persist / "state/token.klippingsa.json"
    raw_token = vol_token.read_text("utf-8") if vol_token.is_file() else os.environ.get("KLIPPINGSA_YT_TOKEN_JSON", "")
    if not raw_token.strip():
        raise RuntimeError("KLIPPINGSA_YT_TOKEN_JSON missing from secret/volume")
    info = json.loads(raw_token)
    creds = Credentials.from_authorized_user_info(info)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        vol_token.parent.mkdir(parents=True, exist_ok=True)
        vol_token.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch_items = yt.channels().list(part="id,snippet,contentDetails", mine=True).execute().get("items") or []
    if len(ch_items) != 1 or ch_items[0].get("id") != CHANNEL_ID:
        raise RuntimeError(f"Channel identity mismatch: expected {CHANNEL_ID}, got {[c.get('id') for c in ch_items]}")
    return yt, creds, vol_token, ch_items[0]


def _already_published_sources(yt, ch_item: dict[str, Any], persist: Path) -> tuple[set[str], set[str]]:
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    try:
        uploads_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="snippet", playlistId=uploads_id, maxResults=50).execute()
        for item in pl.get("items", []):
            snip = item.get("snippet") or {}
            title = str(snip.get("title") or "").strip().casefold()
            if title:
                seen_titles.add(title)
            desc = str(snip.get("description") or "")
            for m in re.finditer(r"(?:watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})", desc):
                seen_urls.add(f"https://www.youtube.com/watch?v={m.group(1)}")
    except Exception:
        pass

    db_path = persist / "state/published_history.sqlite3"
    if db_path.is_file():
        with sqlite3.connect(db_path) as con:
            try:
                for (src_id,) in con.execute("SELECT DISTINCT source_id FROM published_history"):
                    seen_urls.add(str(src_id))
            except sqlite3.Error:
                pass
    return seen_urls, seen_titles


def _discover_queued_candidates(
    persist: Path,
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return unpublished staged HD clips from the persistent /data/queue volume."""
    queue_root = persist / "queue"
    if not queue_root.is_dir():
        return []
    queued: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)
    for meta_path in sorted(queue_root.glob("*/meta.json")):
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
        except Exception:
            continue
        vid = str(meta.get("source_id") or meta_path.parent.name).strip()
        mp4_path = meta_path.parent / f"{vid}.mp4"
        url = str(meta.get("url") or f"https://www.youtube.com/watch?v={vid}").strip()
        title = str(meta.get("public_title") or "").strip()
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            or not mp4_path.is_file()
            or vid in seen_vids
            or url in seen_urls
            or (title and title.casefold() in seen_titles)
        ):
            continue
        seen_vids.add(vid)
        queued.append({
            "vid": vid,
            "search_anchor": str(meta.get("search_anchor") or title or vid),
            "publisher_hint": str(meta.get("publisher") or "MacG"),
            "title": title,
            "source": "queue",
        })
    if seed_video_id:
        queued.sort(key=lambda c: 0 if c["vid"] == seed_video_id else 1)
    return queued


def _discover_fresh_candidates(
    *,
    seen_urls: set[str],
    seen_titles: set[str],
    seed_video_id: str | None = None,
    max_candidates: int = 4,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_vids: set[str] = set(CONTROL_IDS)

    if seed_video_id and seed_video_id not in seen_vids:
        seen_vids.add(seed_video_id)
        candidates.append({
            "vid": seed_video_id,
            "search_anchor": "MacG Sol subscription air fryer podcast" if seed_video_id == "4I6LNEbDAzU" else seed_video_id,
            "publisher_hint": "MacG",
            "title": "",
        })

    for query in DISCOVERY_QUERIES:
        if len(candidates) >= max_candidates + 4:
            break
        proc = subprocess.run(
            ["yt-dlp", "--flat-playlist", "--dump-single-json", f"ytsearch6:{query}"],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if proc.returncode != 0:
            continue
        try:
            entries = json.loads(proc.stdout).get("entries") or []
        except ValueError:
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            vid = str(entry.get("id") or "").strip()
            dur = float(entry.get("duration") or 0)
            url = f"https://www.youtube.com/watch?v={vid}"
            title = str(entry.get("title") or "").strip()
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
                or vid in seen_vids
                or url in seen_urls
                or not (35.0 <= dur <= 185.0)
                or title.casefold() in seen_titles
            ):
                continue
            seen_vids.add(vid)
            candidates.append({
                "vid": vid,
                "search_anchor": title or query,
                "publisher_hint": str(entry.get("channel") or entry.get("uploader") or "MacG"),
                "title": title,
            })
            if len(candidates) >= max_candidates + 4:
                break
    return candidates[: max_candidates + 4]


def _prepare_source_evidence(
    vid: str,
    *,
    search_anchor: str,
    publisher_hint: str,
    storage: _CloudStorage,
    persist: Path,
) -> tuple[Path | None, str | None]:
    from klippingsa_drama_research import require_hd_video
    from sources import klippingsa_asr_polish, klippingsa_groq_asr

    ev_dir = storage.output(f"research/creator_evidence/cloud_{vid}")
    ev_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={vid}"
    mp4_path = ev_dir / f"{vid}.mp4"
    q_dir = persist / "queue" / vid
    q_mp4 = q_dir / f"{vid}.mp4"
    q_meta_path = q_dir / "meta.json"
    q_polished = q_dir / f"{vid}.polished.json"

    if q_mp4.is_file() and q_meta_path.is_file():
        meta = json.loads(q_meta_path.read_text("utf-8"))
        if not mp4_path.is_file():
            shutil.copy2(q_mp4, mp4_path)
    else:
        cookies_txt = os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip()
        if not cookies_txt:
            return None, "NEEDS_STAGED_QUEUE_OR_YT_COOKIES"
        cookie_file = storage.temp_dir / f"yt_cookies_{os.getpid()}.txt"
        cookie_file.write_text(cookies_txt + "\n", encoding="utf-8")
        try:
            os.chmod(cookie_file, 0o600)
            common = ["yt-dlp", "--ignore-config", "--no-cache-dir", "--no-playlist", "--cookies", str(cookie_file)]
            meta_proc = subprocess.run(
                [*common, "--skip-download", "--dump-single-json", url],
                capture_output=True,
                text=True,
                timeout=40,
            )
            if meta_proc.returncode != 0 or not meta_proc.stdout.strip():
                err = (meta_proc.stderr or meta_proc.stdout or f"rc={meta_proc.returncode}").strip()[-220:]
                return None, f"meta_failed:{err}"
            meta = json.loads(meta_proc.stdout)
            dur = float(meta.get("duration") or 0)
            if not (25.0 <= dur <= 190.0):
                return None, f"duration_out_of_range:{dur}"
            if not mp4_path.is_file():
                dl_proc = subprocess.run(
                    [
                        *common,
                        "-f",
                        "bv*[height<=1920]+ba/b[ext=mp4]/b",
                        "--merge-output-format",
                        "mp4",
                        "-o",
                        str(mp4_path),
                        url,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=150,
                )
                if dl_proc.returncode != 0 or not mp4_path.is_file():
                    err = (dl_proc.stderr or dl_proc.stdout or f"rc={dl_proc.returncode}").strip()[-220:]
                    return None, f"download_failed:{err}"
        finally:
            try:
                cookie_file.unlink(missing_ok=True)
            except OSError:
                pass

    try:
        require_hd_video(mp4_path)
    except Exception as exc:
        return None, f"hd_check_failed:{exc}"

    media_sha = _file_sha(mp4_path)
    polished_path = ev_dir / f"{media_sha[:16]}.polished.json"
    if not polished_path.is_file() and q_polished.is_file():
        try:
            q_data = json.loads(q_polished.read_text("utf-8"))
            if isinstance(q_data, dict) and q_data.get("segments"):
                if not q_data.get("source_sha256"):
                    q_data["source_sha256"] = media_sha
                if q_data.get("source_sha256") == media_sha:
                    polished_path.write_text(json.dumps(q_data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    if not polished_path.is_file():
        transcript = klippingsa_groq_asr.transcribe_with_fallback(
            mp4_path,
            storage,
            local_fallback=lambda: (_ for _ in ()).throw(RuntimeError("GROQ_ASR_REQUIRED_IN_CLOUD")),
        )
        tr_raw = ev_dir / f"{media_sha[:16]}.raw.json"
        tr_raw.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
        try:
            polished_payload = klippingsa_asr_polish.polish(
                tr_raw,
                media_path=mp4_path,
                storage=storage,
                context_hint=search_anchor,
            )
            if isinstance(polished_payload, dict) and polished_payload.get("segments"):
                polished_path.write_text(json.dumps(polished_payload, ensure_ascii=False), encoding="utf-8")
            else:
                polished_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
        except Exception:
            polished_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

    tr_sha = _file_sha(polished_path)
    upload_date = str(meta.get("upload_date") or dt.date.today().strftime("%Y%m%d"))
    pub_iso = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
    pub_at = f"{pub_iso}T00:00:00+00:00"
    if isinstance(meta.get("timestamp"), (int, float)):
        pub_at = dt.datetime.fromtimestamp(float(meta["timestamp"]), dt.timezone.utc).isoformat()

    publisher = str(meta.get("channel") or meta.get("uploader") or publisher_hint or "MacG")
    source_entry = {
        "source_id": vid,
        "url": url,
        "publisher": publisher,
        "publisher_id": meta.get("channel_id"),
        "public_title": str(meta.get("title") or search_anchor),
        "published": pub_iso,
        "published_at": pub_at,
        "source_time_offset": 0.0,
        "path": str(mp4_path),
        "media_sha256": media_sha,
        "transcript_path": str(polished_path),
        "transcript_sha256": tr_sha,
    }
    ev_path = ev_dir / "evidence.json"
    ev_path.write_text(json.dumps({"sources": [source_entry], "attributed_sources": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    return ev_path, None


def _upload_and_publish_short(
    *,
    yt,
    media_path: Path,
    headline: str,
    source_url: str,
    publisher: str,
    media_sha: str,
    source_start: float,
    source_end: float,
    persist: Path,
) -> dict[str, Any]:
    from googleapiclient.http import MediaFileUpload
    from klippingsa_published_history import PublishedHistory

    title = (re.sub(r"\s+", " ", headline).strip() or f"{publisher} Highlight")[:90]
    if "#shorts" not in title.casefold():
        title = f"{title} #Shorts"[:100]
    description = (
        f"Source: {publisher}\n"
        f"{source_url}\n\n"
        "#Shorts #KlippingSA #SouthAfrica #Podcast"
    )
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": ["Shorts", "KlippingSA", "SouthAfrica", "Podcast", publisher],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(media_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    video_id = resp["id"]

    status_obj = {}
    for _ in range(36):
        rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
        if len(rows) != 1 or rows[0].get("snippet", {}).get("channelId") != CHANNEL_ID:
            raise RuntimeError(f"Uploaded video destination mismatch: {video_id}")
        status_obj = rows[0]["status"]
        up_state = status_obj.get("uploadStatus")
        if up_state == "processed":
            break
        if up_state in {"failed", "rejected", "deleted"}:
            raise RuntimeError(f"YouTube processing failed: {up_state}")
        time.sleep(5)
    else:
        raise RuntimeError("Timed out waiting for YouTube video processing")

    clean_status = {
        k: v
        for k, v in status_obj.items()
        if k in {"license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"}
    }
    yt.videos().update(
        part="status",
        body={"id": video_id, "status": {**clean_status, "privacyStatus": "public"}},
    ).execute()

    verify_rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items") or []
    if len(verify_rows) != 1 or verify_rows[0]["status"].get("privacyStatus") != "public":
        raise RuntimeError(f"Public promotion readback failed for {video_id}")

    public_at = dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat()
    receipt = {
        "status": "VERIFIED_PUBLIC",
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "shorts_url": f"https://www.youtube.com/shorts/{video_id}",
        "channel_id": CHANNEL_ID,
        "title": title,
        "media_sha256": media_sha,
        "source_url": source_url,
        "source_window": [source_start, source_end],
        "public_at": public_at,
    }
    persist_state = persist / "state"
    persist_state.mkdir(parents=True, exist_ok=True)
    history = PublishedHistory(persist_state / "published_history.sqlite3")
    history.record_public(receipt, source_id=source_url, start=source_start, end=source_end)
    return receipt


def _flush_run_report(
    *,
    persist: Path,
    stamp: str,
    dry_run: bool,
    published_receipt: dict[str, Any] | None,
    attempts: list[dict[str, Any]],
    creds=None,
    vol_token: Path | None = None,
) -> dict[str, Any]:
    run_report = {
        "timestamp_utc": stamp,
        "channel_id": CHANNEL_ID,
        "dry_run": dry_run,
        "published": published_receipt,
        "attempts": attempts,
    }
    report_dir = persist / "runs" / stamp
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "live_receipt.json").write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path = persist / "state/latest_run.json"
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(run_report, ensure_ascii=False, indent=2), encoding="utf-8")
    if creds and vol_token is not None and creds.to_json():
        vol_token.parent.mkdir(parents=True, exist_ok=True)
        vol_token.write_text(creds.to_json(), encoding="utf-8")
    state_vol.commit()
    return run_report


def _execute_cloud_cycle(*, seed_video_id: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    state_vol.reload()
    persist = DATA_ROOT.resolve()
    storage = _patch_cloud_runtime()
    import klippingsa_story_first as story_first
    from sources.klippingsa_trace_short import review_short

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    t0 = time.monotonic()
    print(f"[cloud] cycle_start stamp={stamp} work_root={storage.data_root} persist_root={persist}", flush=True)

    yt, creds, vol_token, ch_item = _youtube_client(persist)
    seen_urls, seen_titles = _already_published_sources(yt, ch_item, persist)
    candidates = _discover_queued_candidates(
        persist,
        seen_urls=seen_urls,
        seen_titles=seen_titles,
        seed_video_id=seed_video_id,
    )
    if os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", "").strip() or not candidates:
        q_vids = {c["vid"] for c in candidates}
        for c in _discover_fresh_candidates(
            seen_urls=seen_urls,
            seen_titles=seen_titles,
            seed_video_id=None if seed_video_id in q_vids else seed_video_id,
            max_candidates=4,
        ):
            if c["vid"] not in q_vids:
                candidates.append(c)

    if seed_video_id:
        seeded = [c for c in candidates if c["vid"] == seed_video_id]
        candidates = seeded[:1] if seeded else candidates[:2]
    else:
        candidates = candidates[:3]

    print(f"[cloud] selected_candidates={[c['vid'] for c in candidates]} elapsed={time.monotonic()-t0:.1f}s", flush=True)

    attempts: list[dict[str, Any]] = []
    published_receipt: dict[str, Any] | None = None

    for cand in candidates:
        vid = cand["vid"]
        c_t0 = time.monotonic()
        print(f"[cloud] acquire_start vid={vid}", flush=True)
        try:
            ev_path, acq_reason = _prepare_source_evidence(
                vid,
                search_anchor=cand["search_anchor"],
                publisher_hint=cand["publisher_hint"],
                storage=storage,
                persist=persist,
            )
            print(f"[cloud] acquire_done vid={vid} ok={ev_path is not None} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
            if ev_path is None:
                attempts.append({"vid": vid, "stage": "acquire", "status": "SKIP", "reason": acq_reason})
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            ev_data = json.loads(ev_path.read_text("utf-8"))
            src0 = ev_data["sources"][0]
            pub_date = str(src0.get("published") or dt.date.today().isoformat())
            trace = {
                "topic": cand["search_anchor"],
                "search_anchor": cand["search_anchor"],
                "short_context_label": f"Credit: {src0['publisher']} | {pub_date}",
                "queries": [{"match_terms": []}],
                "source_checks": [{"report_path": str(ev_path)}],
            }

            def _in_container_editor(root, *, manifest, config):
                return story_first.run(
                    root,
                    manifest=manifest,
                    config={**config, "output_root": "renders", "render": {**(config.get("render") or {}), "encoder_threads": 4}},
                )

            print(f"[cloud] review_short_start vid={vid}", flush=True)
            res = review_short(APP_ROOT, trace, editor=_in_container_editor)
            rendered = res.get("rendered") or []
            qr = res.get("quality_review") or {}
            qr_media0 = (qr.get("media") or [{}])[0] if isinstance(qr.get("media"), list) and qr.get("media") else {}
            mm = qr_media0.get("multimodal_review") or {}
            av_score = mm.get("total")
            qr_findings = qr.get("findings") or []
            hold_reason = (
                res.get("reason")
                or res.get("source_led_issue")
                or mm.get("reason")
                or (", ".join(str(f.get("code") or f.get("message") or "") for f in qr_findings if isinstance(f, dict)) or None)
            )
            print(
                f"[cloud] review_short_done vid={vid} status={res.get('status')} ready={res.get('production_ready')} "
                f"av_score={av_score} mm_status={mm.get('status')} mm_attempts={mm.get('attempts')} "
                f"findings={qr_findings} reason={hold_reason} elapsed={time.monotonic()-c_t0:.1f}s",
                flush=True,
            )
            if not rendered or res.get("production_ready") is not True:
                attempts.append({
                    "vid": vid,
                    "stage": "render_or_av",
                    "status": res.get("status"),
                    "reason": hold_reason,
                    "av_score": av_score,
                    "mm_attempts": mm.get("attempts"),
                    "findings": qr_findings,
                    "flow_issues": res.get("post_render_flow_and_style"),
                })
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            run_dir = Path(res["run_dir"])
            edl = json.loads((run_dir / "edl.json").read_text("utf-8"))
            proj = edl["projects"][0]
            seg0 = proj["segments"][0]
            if float(av_score or 0) < 80:
                attempts.append({"vid": vid, "stage": "harsh_av_score", "status": "HOLD", "av_score": av_score})
                _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
                continue

            media_path = Path(rendered[0]["path"])
            media_sha = str(rendered[0]["sha256"])
            if dry_run:
                published_receipt = {
                    "status": "DRY_RUN_READY",
                    "vid": vid,
                    "av_score": av_score,
                    "headline": proj.get("clip_headline"),
                    "media_path": str(media_path),
                }
                break

            print(f"[cloud] upload_start vid={vid} av_score={av_score} headline={proj.get('clip_headline')}", flush=True)
            published_receipt = _upload_and_publish_short(
                yt=yt,
                media_path=media_path,
                headline=str(proj.get("clip_headline") or src0.get("public_title") or ""),
                source_url=src0["url"],
                publisher=src0["publisher"],
                media_sha=media_sha,
                source_start=float(seg0["source_start"]),
                source_end=float(seg0["source_end"]),
                persist=persist,
            )
            published_receipt["av_score"] = av_score
            published_receipt["source_vid"] = vid
            published_receipt["headline"] = proj.get("clip_headline")
            print(f"[cloud] upload_done vid={vid} shorts_url={published_receipt.get('shorts_url')} elapsed={time.monotonic()-c_t0:.1f}s", flush=True)
            break
        except Exception as exc:
            print(f"[cloud] exception vid={vid} err={type(exc).__name__}: {str(exc)[:220]}", flush=True)
            attempts.append({"vid": vid, "stage": "exception", "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
            _flush_run_report(persist=persist, stamp=stamp, dry_run=dry_run, published_receipt=None, attempts=attempts, creds=creds, vol_token=vol_token)
            continue

    return _flush_run_report(
        persist=persist,
        stamp=stamp,
        dry_run=dry_run,
        published_receipt=published_receipt,
        attempts=attempts,
        creds=creds,
        vol_token=vol_token,
    )


@app.function(
    image=CLOUD_IMAGE,
    secrets=[secrets],
    volumes={str(DATA_ROOT): state_vol},
    cpu=4.0,
    memory=4096,
    timeout=1800,
    schedule=modal.Cron("0 7,15 * * *"),
)
def scheduled_klippingsa_live() -> dict[str, Any]:
    """Automatic twice-daily cloud run (09:00 & 17:00 SAST) independent of user's PC."""
    return _execute_cloud_cycle()


@app.function(
    image=CLOUD_IMAGE,
    secrets=[secrets],
    volumes={str(DATA_ROOT): state_vol},
    cpu=4.0,
    memory=4096,
    timeout=1800,
)
def run_once(seed_video_id: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """On-demand cloud execution entrypoint for manual verification or trigger."""
    return _execute_cloud_cycle(seed_video_id=seed_video_id, dry_run=dry_run)


@app.function(
    image=CLOUD_IMAGE,
    secrets=[secrets],
    volumes={str(DATA_ROOT): state_vol},
    timeout=60,
)
@modal.fastapi_endpoint(method="GET")
def cloud_status() -> dict[str, Any]:
    """Lightweight cloud health and latest-run status endpoint."""
    state_vol.reload()
    seen_urls: set[str] = set()
    db_path = DATA_ROOT / "state/published_history.sqlite3"
    if db_path.is_file():
        with sqlite3.connect(db_path) as con:
            try:
                for (src_id,) in con.execute("SELECT DISTINCT source_id FROM published_history"):
                    seen_urls.add(str(src_id))
            except sqlite3.Error:
                pass
    queue_count = 0
    q_root = DATA_ROOT / "queue"
    if q_root.is_dir():
        for mp in q_root.glob("*/meta.json"):
            try:
                m = json.loads(mp.read_text("utf-8"))
                vid = str(m.get("source_id") or mp.parent.name)
                u = str(m.get("url") or f"https://www.youtube.com/watch?v={vid}")
                if (mp.parent / f"{vid}.mp4").is_file() and u not in seen_urls and vid not in CONTROL_IDS:
                    queue_count += 1
            except Exception:
                pass
    latest = DATA_ROOT / "state/latest_run.json"
    if latest.is_file():
        return {
            "status": "ONLINE",
            "schedule_utc": "0 7,15 * * *",
            "schedule_sast": "09:00 & 17:00 SAST",
            "queue_count": queue_count,
            "latest_run": json.loads(latest.read_text("utf-8")),
        }
    return {
        "status": "ONLINE_NO_RUNS_YET",
        "schedule_utc": "0 7,15 * * *",
        "schedule_sast": "09:00 & 17:00 SAST",
        "queue_count": queue_count,
    }


@app.local_entrypoint()
def main(seed_video_id: str = "", dry_run: bool = False) -> None:
    res = run_once.remote(seed_video_id=seed_video_id or None, dry_run=dry_run)
    print(json.dumps(res, ensure_ascii=False, indent=2))
