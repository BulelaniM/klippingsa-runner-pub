"""$0 Hybrid Zero-Budget Autonomous Orchestrator for KlippingSA.

Runs lightweight orchestration on Windows (BelowNormal priority):
1) Fast YouTube quota preflight (klippingsa_gha_preflight)
2) Fresh local feeder queue + optional live trend radar discovery
3) Instant $0 word-level ASR via yt-dlp YouTube `json3` captions (bypasses Groq 403 & slow CPU Whisper)
4) Free Gemini pool editorial planning + receipt preparation
5) Heavy 1080p FFmpeg rendering offloaded to Kaggle OFFLINE CPU (`enable_internet: false, enable_gpu: false`)
6) External watchdog + YouTube upload (or --dry-run without uploading)
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
FEEDER_ROOT = DATA_ROOT / "feeder_stage"
TEMP_ROOT = DATA_ROOT / "temp"
DEFAULT_PERSIST_ROOT = FEEDER_ROOT
DEFAULT_WORK_ROOT = TEMP_ROOT / "zero_budget_work"

if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

_NON_SPEECH_TAG_RE = re.compile(r"^\[[^\]]+\]$")
_SPEAKER_ARROW_RE = re.compile(r"^>>+\s*")


def _set_below_normal_priority() -> None:
    if os.name != "nt":
        return
    try:
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(handle, 0x00004000)
    except Exception:
        pass


def _configure_zero_budget_env(
    *,
    persist_root: Path = DEFAULT_PERSIST_ROOT,
    work_root: Path = DEFAULT_WORK_ROOT,
) -> None:
    _set_below_normal_priority()
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    persist_root.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)
    for k in ("TEMP", "TMP", "TMPDIR"):
        os.environ[k] = str(TEMP_ROOT)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["KLIPPINGSA_PERSIST_ROOT"] = str(persist_root)
    os.environ["KLIPPINGSA_WORK_ROOT"] = str(work_root)

    env_path = DEV_ROOT / ".env"
    if env_path.is_file():
        vals = dotenv_values(env_path)
        for key in (
            "KLIPPINGSA_PAID_GEMINI_API_KEY",
            "GEMINI_API_KEY",
            "KLIPPINGSA_GEMINI_KEY_POOL",
            "KAGGLE_API_TOKEN",
            "KAGGLE_USERNAME",
        ):
            if not str(os.environ.get(key) or "").strip() and vals.get(key):
                os.environ[key] = str(vals[key]).strip()

    tok_path = DEV_ROOT / "config/oauth/klippingsa/token.local.json"
    if tok_path.is_file() and not str(os.environ.get("KLIPPINGSA_YT_TOKEN_JSON") or "").strip():
        os.environ["KLIPPINGSA_YT_TOKEN_JSON"] = tok_path.read_text("utf-8").strip()
    cs_path = DEV_ROOT / "client_secret.json"
    if cs_path.is_file() and not str(os.environ.get("KLIPPINGSA_YT_CLIENT_SECRET_JSON") or "").strip():
        os.environ["KLIPPINGSA_YT_CLIENT_SECRET_JSON"] = cs_path.read_text("utf-8").strip()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe_media_duration(media_path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not media_path.is_file():
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            dur = float(proc.stdout.strip())
            return dur if dur > 0 else None
    except Exception:
        pass
    return None


def parse_json3_payload(
    payload: dict[str, Any],
    *,
    source_sha256: str = "",
    time_offset_s: float = 0.0,
    max_duration_s: float | None = None,
    language: str = "en",
) -> dict[str, Any]:
    """Convert YouTube json3 subtitle events into word-level transcript schema."""
    if not isinstance(payload, dict):
        raise ValueError("JSON3_PAYLOAD_NOT_DICT")
    events = payload.get("events")
    if not isinstance(events, list):
        raise ValueError("JSON3_EVENTS_MISSING")

    offset = max(0.0, float(time_offset_s or 0.0))
    cap = float(max_duration_s) if (max_duration_s is not None and float(max_duration_s) > 0) else None

    raw_tokens: list[dict[str, Any]] = []
    for ev_idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            continue
        segs = ev.get("segs")
        if not isinstance(segs, list) or not segs:
            continue
        try:
            ev_start = float(ev["tStartMs"]) / 1000.0
        except (KeyError, TypeError, ValueError):
            continue
        ev_dur = max(0.0, float(ev.get("dDurationMs") or 0.0) / 1000.0)
        ev_end = ev_start + (ev_dur if ev_dur > 0 else 2.5)
        if ev_idx + 1 < len(events) and isinstance(events[ev_idx + 1], dict):
            nxt_ms = events[ev_idx + 1].get("tStartMs")
            if isinstance(nxt_ms, (int, float)):
                nxt_s = float(nxt_ms) / 1000.0
                if nxt_s > ev_start:
                    ev_end = min(ev_end, nxt_s)

        seg_items: list[tuple[float, str]] = []
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            txt = str(seg.get("utf8") or "").replace("\n", " ")
            txt = _SPEAKER_ARROW_RE.sub("", txt).strip()
            if not txt or _NON_SPEECH_TAG_RE.match(txt):
                continue
            t_off = max(0.0, float(seg.get("tOffsetMs") or 0.0) / 1000.0)
            seg_items.append((ev_start + t_off, txt))

        for s_i, (tok_start_abs, tok_txt) in enumerate(seg_items):
            next_abs = seg_items[s_i + 1][0] if s_i + 1 < len(seg_items) else ev_end
            next_abs = max(tok_start_abs + 0.05, next_abs)
            words_split = [w for w in tok_txt.split() if w and not _NON_SPEECH_TAG_RE.match(w)]
            if not words_split:
                continue
            step = (next_abs - tok_start_abs) / len(words_split)
            for w_i, w_text in enumerate(words_split):
                abs_s = tok_start_abs + w_i * step
                abs_e = tok_start_abs + (w_i + 1) * step
                rel_s = abs_s - offset
                rel_e = abs_e - offset
                if rel_e <= 0.0:
                    continue
                if cap is not None and rel_s >= cap:
                    continue
                rel_s = max(0.0, rel_s)
                if cap is not None:
                    rel_e = min(cap, rel_e)
                if rel_e <= rel_s + 0.01:
                    rel_e = min(cap, rel_s + 0.08) if cap is not None else (rel_s + 0.08)
                if rel_e <= rel_s:
                    continue
                raw_tokens.append({"word": w_text, "text": w_text, "start": rel_s, "end": rel_e})

    if not raw_tokens:
        raise ValueError("JSON3_NO_SPEECH_TOKENS")

    raw_tokens.sort(key=lambda w: (w["start"], w["end"]))
    last_end = 0.0
    words: list[dict[str, Any]] = []
    for tok in raw_tokens:
        ws = max(last_end, float(tok["start"]))
        we = max(ws + 0.02, float(tok["end"]))
        if cap is not None:
            if ws >= cap:
                break
            we = min(cap, we)
            if we <= ws:
                continue
        words.append(
            {
                "word": tok["word"],
                "text": tok["word"],
                "start": round(ws, 3),
                "end": round(we, 3),
            }
        )
        last_end = we

    if not words:
        raise ValueError("JSON3_NO_IN_BOUNDS_WORDS")

    segments: list[dict[str, Any]] = []
    cur_words: list[dict[str, Any]] = []
    for w in words:
        if cur_words and (
            (w["start"] - cur_words[-1]["end"]) > 1.0
            or (cur_words[-1]["word"][-1:] in ".!?" and len(cur_words) >= 4)
            or len(cur_words) >= 16
        ):
            segments.append(
                {
                    "start": cur_words[0]["start"],
                    "end": cur_words[-1]["end"],
                    "text": " ".join(x["word"] for x in cur_words),
                    "words": list(cur_words),
                }
            )
            cur_words.clear()
        cur_words.append(w)
    if cur_words:
        segments.append(
            {
                "start": cur_words[0]["start"],
                "end": cur_words[-1]["end"],
                "text": " ".join(x["word"] for x in cur_words),
                "words": list(cur_words),
            }
        )

    return {
        "source_sha256": source_sha256,
        "provider": "youtube_json3",
        "asr_model": "youtube-json3-captions",
        "asr_route": "youtube_json3",
        "language": language,
        "text": " ".join(w["word"] for w in words),
        "segments": segments,
        "words": words,
        "observed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "paid_api_calls": False,
    }


def fetch_youtube_json3_transcript(
    vid: str,
    *,
    out_dir: Path,
    source_sha256: str = "",
    time_offset_s: float = 0.0,
    max_duration_s: float | None = None,
    cookies_txt: str = "",
    run=subprocess.run,
    sleep_fn=time.sleep,
) -> dict[str, Any]:
    """Fetch instant word-level YouTube captions in `json3` format with zero Whisper/Groq cost."""
    clean_vid = str(vid or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", clean_vid):
        raise ValueError(f"INVALID_YOUTUBE_ID:{clean_vid!r}")

    out_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={clean_vid}"
    with tempfile.TemporaryDirectory(prefix="klip_json3_", dir=out_dir) as tmp:
        tmp_path = Path(tmp)
        cookie_file: Path | None = None
        cmd = [
            "yt-dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--no-playlist",
            "--force-ipv4",
            "--socket-timeout",
            "15",
            "--retries",
            "2",
            "--js-runtimes",
            "node",
            "--remote-components",
            "ejs:github",
            "--write-auto-sub",
            "--write-sub",
            "--sub-lang",
            "en",
            "--sub-format",
            "json3",
            "--skip-download",
            "-o",
            str(tmp_path / f"{clean_vid}.%(ext)s"),
        ]
        if cookies_txt.strip():
            cookie_file = tmp_path / "cookies.txt"
            cookie_file.write_text(cookies_txt.strip() + "\n", encoding="utf-8")
            cmd.extend(["--cookies", str(cookie_file)])
        cmd.append(url)

        last_err = ""
        for attempt in range(2):
            proc = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
            files = sorted(tmp_path.glob(f"{clean_vid}*.json3"))
            if files:
                raw_payload = json.loads(files[0].read_text(encoding="utf-8"))
                lang_m = re.search(r"\.([A-Za-z0-9_-]+)\.json3$", files[0].name)
                lang = lang_m.group(1) if lang_m else "en"
                return parse_json3_payload(
                    raw_payload,
                    source_sha256=source_sha256,
                    time_offset_s=time_offset_s,
                    max_duration_s=max_duration_s,
                    language=lang,
                )
            last_err = f"{proc.stderr or ''}\n{proc.stdout or ''}".strip()[-240:]
            if attempt == 0 and "429" in last_err:
                sleep_fn(2.0)
                continue
            break

        raise RuntimeError(f"YT_JSON3_TRANSCRIPT_UNAVAILABLE:{clean_vid}:{last_err[:120]}")


def _sync_local_feeder_dataset_to_persist(
    *,
    dataset_root: Path,
    persist_root: Path,
) -> dict[str, int]:
    """Copy staged feeder queues/models/reports from D:\\feeder_stage\\dataset into persist_root."""
    counts: dict[str, int] = {}
    for sub in ("long_queue", "story_bundles", "queue", "models", "reports"):
        src = dataset_root / sub
        dst = persist_root / sub
        if src.is_dir():
            if dst.exists() and dst.resolve() != src.resolve():
                shutil.rmtree(dst, ignore_errors=True)
            if dst.resolve() != src.resolve():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            counts[sub] = sum(1 for _ in dst.iterdir())
        else:
            counts[sub] = 0
    return counts


def _resolve_vid_and_offset(media_path: Path, persist_root: Path) -> tuple[str | None, float]:
    name = media_path.name
    m = re.match(r"^([A-Za-z0-9_-]{11})(?:_1080p)?\.mp4$", name)
    vid = m.group(1) if m else None
    if vid is None:
        pm = re.search(r"cloud_([A-Za-z0-9_-]{11})", str(media_path))
        vid = pm.group(1) if pm else None
    offset_s = 0.0
    if vid:
        for meta_cand in (
            persist_root / "long_queue" / vid / "meta.json",
            *sorted((persist_root / "story_bundles").glob(f"*/clips/{vid}/meta.json")),
        ):
            if meta_cand.is_file():
                try:
                    meta = json.loads(meta_cand.read_text("utf-8"))
                    offset_s = float(meta.get("source_time_offset") or 0.0)
                    break
                except Exception:
                    pass
    return vid, offset_s


def transcribe_zero_budget(
    media: Path | str,
    storage: Any,
    *,
    persist_root: Path = DEFAULT_PERSIST_ROOT,
    local_fallback=None,
    allow_whisper_fallback: bool = False,
) -> dict[str, Any]:
    """Zero-budget ASR: use YouTube json3 word-level captions first, optional local fallback."""
    source_path = storage.input(media)
    source_sha = _sha256_file(source_path)
    cache_path = storage.output(f"cache/asr/youtube_json3/{source_sha}.json")
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text("utf-8"))
            if isinstance(cached, dict) and cached.get("source_sha256") == source_sha and cached.get("words"):
                return cached
        except Exception:
            pass

    vid, offset_s = _resolve_vid_and_offset(source_path, persist_root)
    max_dur = _probe_media_duration(source_path)
    if vid:
        try:
            tr = fetch_youtube_json3_transcript(
                vid,
                out_dir=storage.temp_dir,
                source_sha256=source_sha,
                time_offset_s=offset_s,
                max_duration_s=max_dur,
                cookies_txt=os.environ.get("KLIPPINGSA_YT_COOKIES_TXT", ""),
            )
            if len(tr.get("words") or []) >= 5:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(tr, ensure_ascii=False), encoding="utf-8")
                print(
                    f"[zero-budget] json3_asr_ok vid={vid} offset={offset_s:.1f}s "
                    f"words={len(tr['words'])} segs={len(tr['segments'])}",
                    flush=True,
                )
                return tr
        except Exception as exc:
            print(f"[zero-budget] json3_asr_miss vid={vid} err={type(exc).__name__}: {str(exc)[:140]}", flush=True)

    if allow_whisper_fallback and callable(local_fallback):
        return local_fallback()
    raise RuntimeError(f"YT_JSON3_UNAVAILABLE_SKIP_WHISPER:{vid or source_path.name}")


@contextlib.contextmanager
def _zero_budget_runtime_hooks(
    *,
    persist_root: Path,
    work_root: Path,
    allow_whisper_fallback: bool = False,
    dry_run: bool = False,
):
    """Patch Groq ASR -> json3 and story_first.run -> offline Kaggle CPU render cleanly."""
    import klippingsa_story_first as story_first
    from sources import klippingsa_groq_asr

    orig_transcribe = klippingsa_groq_asr.transcribe_with_fallback
    orig_sf_run = story_first.run
    orig_env = {
        k: os.environ.get(k)
        for k in (
            "SA_BOT_KLIPPINGSA_KAGGLE_RENDER",
            "KLIPPINGSA_KAGGLE_ENABLE_INTERNET",
            "SA_BOT_NO_UPLOAD",
            "SA_BOT_NO_PUBLISH",
            "KLIPPINGSA_PERSIST_ROOT",
            "KLIPPINGSA_WORK_ROOT",
            "KLIPPINGSA_KAGGLE_QUEUE_DATASET",
        )
    }

    def _json3_transcribe(media, storage, *, local_fallback, **_kw):
        return transcribe_zero_budget(
            media,
            storage,
            persist_root=persist_root,
            local_fallback=local_fallback,
            allow_whisper_fallback=allow_whisper_fallback,
        )

    def _kaggle_offline_sf_run(root, *, manifest, config, **kwargs):
        os.environ["SA_BOT_KLIPPINGSA_KAGGLE_RENDER"] = "1"
        os.environ["KLIPPINGSA_KAGGLE_ENABLE_INTERNET"] = "0"
        os.environ["SA_BOT_KLIPPINGSA_MODAL_RENDER"] = "0"
        patched_cfg = {
            **dict(config or {}),
            "upload_enabled": False,
            "publish_enabled": False,
        }
        return orig_sf_run(root, manifest=manifest, config=patched_cfg, **kwargs)

    klippingsa_groq_asr.transcribe_with_fallback = _json3_transcribe
    story_first.run = _kaggle_offline_sf_run
    os.environ["SA_BOT_KLIPPINGSA_KAGGLE_RENDER"] = "1"
    os.environ["KLIPPINGSA_KAGGLE_ENABLE_INTERNET"] = "0"
    os.environ["KLIPPINGSA_PERSIST_ROOT"] = str(persist_root)
    os.environ["KLIPPINGSA_WORK_ROOT"] = str(work_root)
    os.environ.pop("KLIPPINGSA_KAGGLE_QUEUE_DATASET", None)
    if dry_run:
        os.environ["SA_BOT_NO_UPLOAD"] = "1"
        os.environ["SA_BOT_NO_PUBLISH"] = "1"
    try:
        yield
    finally:
        klippingsa_groq_asr.transcribe_with_fallback = orig_transcribe
        story_first.run = orig_sf_run
        for k, v in orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _maybe_refresh_with_trend_radar(persist_root: Path) -> list[dict[str, Any]]:
    """Optionally query tools.klippingsa_trend_radar if installed in repo."""
    try:
        from tools import klippingsa_trend_radar as tr
    except ImportError:
        return []
    fetch_fn = getattr(tr, "fetch_live_sa_trends", None)
    if not callable(fetch_fn):
        return []
    try:
        trends = fetch_fn(max_topics=10, state_dir=persist_root / "state")
        out_path = persist_root / "state/zero_budget_live_trends.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(trends, ensure_ascii=False, indent=2), encoding="utf-8")
        if isinstance(trends, dict):
            topics = trends.get("topics") or trends.get("hot_topics") or []
            return list(topics) if isinstance(topics, list) else []
        return list(trends) if isinstance(trends, list) else []
    except Exception:
        return []


def run_zero_budget_cycle(
    *,
    kind: str = "both",
    dry_run: bool = False,
    force: bool = False,
    seed_video_id: str = "",
    story_mode: str = "auto",
    allow_whisper_fallback: bool = False,
    persist_root: Path = DEFAULT_PERSIST_ROOT,
    work_root: Path = DEFAULT_WORK_ROOT,
    dataset_root: Path = FEEDER_ROOT / "dataset",
) -> dict[str, Any]:
    """Run the $0 hybrid cycle: preflight -> json3 ASR -> free Gemini -> Kaggle offline CPU render -> upload."""
    if kind not in {"short", "long", "both"}:
        raise ValueError(f"Unsupported kind: {kind!r}")

    _configure_zero_budget_env(persist_root=persist_root, work_root=work_root)
    from tools import klippingsa_gha_preflight as preflight
    from tools import klippingsa_gha_long_runner as long_runner
    from tools import klippingsa_gha_runner as short_runner

    if dataset_root.is_dir() and dataset_root.resolve() != persist_root.resolve():
        sync_stats = _sync_local_feeder_dataset_to_persist(dataset_root=dataset_root, persist_root=persist_root)
    else:
        sync_stats = {}

    trends_snapshot = _maybe_refresh_with_trend_radar(persist_root)
    kinds = ["short", "long"] if kind == "both" else [kind]
    results: dict[str, Any] = {}
    started_utc = dt.datetime.now(dt.timezone.utc).isoformat()

    for k in kinds:
        pf = preflight._check_youtube_live(
            kind=k,
            min_gap_hours=6.0,
            max_per_day=2,
            force=bool(force or dry_run or seed_video_id),
        )
        print(f"[zero-budget] preflight kind={k} should_run={pf['should_run']} reason={pf['reason']}", flush=True)
        if not pf.get("should_run"):
            results[k] = {"status": "SKIPPED_PREFLIGHT", "preflight": pf}
            continue

        with _zero_budget_runtime_hooks(
            persist_root=persist_root,
            work_root=work_root,
            allow_whisper_fallback=allow_whisper_fallback,
            dry_run=dry_run,
        ):
            # Ensure runner module globals track configured D:\ paths on this PC
            short_runner.PERSIST_ROOT = persist_root.resolve()
            short_runner.WORK_ROOT = work_root.resolve()
            if k == "short":
                report = short_runner.execute_cloud_cycle(
                    seed_video_id=seed_video_id.strip() or None,
                    dry_run=dry_run,
                )
            else:
                report = long_runner.execute_long_cloud_cycle(
                    seed_video_id=seed_video_id.strip() or None,
                    dry_run=dry_run,
                    v2_receipts=True,
                    v3_masterclass=True,
                    story_mode=story_mode.strip() or "auto",
                )
        results[k] = {
            "status": ((report.get("published") or {}).get("status")) or report.get("alert_code") or "NO_PUBLISH",
            "preflight": pf,
            "published": report.get("published"),
            "attempt_count": len(report.get("attempts") or []),
            "alert_code": report.get("alert_code"),
        }

    summary = {
        "started_at_utc": started_utc,
        "finished_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "kind": kind,
        "dry_run": bool(dry_run),
        "kaggle_offline_cpu": True,
        "asr_mode": "youtube_json3" + ("+whisper_fallback" if allow_whisper_fallback else ""),
        "synced_queues": sync_stats,
        "trend_radar_topics": len(trends_snapshot),
        "results": results,
    }
    receipt_path = persist_root / "state/zero_budget_latest_run.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run $0 Hybrid Zero-Budget KlippingSA pipeline.")
    parser.add_argument("--kind", choices=("short", "long", "both"), default="both")
    parser.add_argument("--dry-run", action="store_true", help="Acquire, transcribe, render on Kaggle offline CPU, and review without YouTube upload")
    parser.add_argument("--force", action="store_true", help="Bypass quota-day/cooldown preflight gate")
    parser.add_argument("--seed-video-id", default="", help="Optional specific source video ID")
    parser.add_argument("--story-mode", default="auto", choices=("auto", "trending_story", "single_clip"))
    parser.add_argument("--allow-whisper-fallback", action="store_true", help="Allow local faster-whisper fallback if json3 captions are missing")
    args = parser.parse_args(argv)

    res = run_zero_budget_cycle(
        kind=args.kind,
        dry_run=bool(args.dry_run),
        force=bool(args.force),
        seed_video_id=args.seed_video_id,
        story_mode=args.story_mode,
        allow_whisper_fallback=bool(args.allow_whisper_fallback),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
