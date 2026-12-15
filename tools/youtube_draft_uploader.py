"""Local YouTube Private Draft Uploader for The Paper Trail V3 Colab Episodes (DEV only).

Runs exclusively on the local Windows machine after Colab downloads finished draft artifacts.
Hard-enforces `privacy == "private"` so automated runs NEVER publish public videos without review.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

try:
    from tools.paper_trail_research_db import DEV_ROOT, assert_not_prod_path
except ImportError:
    from paper_trail_research_db import DEV_ROOT, assert_not_prod_path  # type: ignore[no-redef]


_ESKOM_TOPIC_RE = re.compile(
    r"\b(?:eskom|kusile|matla\s+power\s+station|siyabonga\s+nkosi|73,650,994)\b",
    re.I,
)
_ESKOM_LEAK_RE = re.compile(
    r"(?:kusile_01|siyabonga|siu_statement_page1|proclamation\s+r\s+eighty\s+of\s+2022)",
    re.I,
)
_COOKIE_LEAK_RE = re.compile(
    r"(?:addtoany|we\s+use\s+cookies|story\s+headline:|more\s+info\s+accept)",
    re.I,
)


def _probe_video_streams(mp4_path: Path) -> dict[str, Any]:
    """Run ffprobe to inspect duration and audio/video stream presence."""
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"ok": False, "error": proc.stderr.strip() or "ffprobe failed"}
    data = json.loads(proc.stdout)
    streams = data.get("streams") or []
    codecs = {s.get("codec_type") for s in streams if isinstance(s, dict)}
    try:
        dur = float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        dur = 0.0
    return {
        "ok": ("video" in codecs and "audio" in codecs and dur > 0),
        "duration_s": dur,
        "has_video": "video" in codecs,
        "has_audio": "audio" in codecs,
    }


_REAL_VISUAL_MEDIA_TYPES = {
    "PHOTO_DOCUMENTARY",
    "PORTRAIT_CUTOUT",
    "DOC_SCAN_HIGHLIGHT",
    "PIP_QUOTE",
}
_STRUCTURAL_CARD_TYPES = {
    "INTRO_STING",
    "CHAPTER_CARD",
    "DETECTIVE_BOARD",
    "OUTRO_CARD",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_episode_for_youtube_draft(
    ep_dir: Path | str,
    *,
    min_real_visual_ratio: float = 0.55,
    require_gemini_score: float | None = 85.0,
) -> dict[str, Any]:
    """Validate finished Colab episode MP4, streams, duration, real visual mix, and Gemini score before upload."""
    ep_path = Path(ep_dir).resolve()
    errors: list[str] = []

    mp4_path = ep_path / "episode_v3_draft.mp4"
    thumb_path = ep_path / "thumbnail_v3.jpg"
    sb_path = ep_path / "storyboard_v3_draft.json"
    dossier_path = ep_path / "dossier.json"
    gemini_receipt_path = ep_path / "gemini_review_receipt.json"

    duration_s = 0.0
    mp4_sha = ""
    if not mp4_path.is_file():
        errors.append("MISSING_MP4: episode_v3_draft.mp4 not found")
    elif mp4_path.stat().st_size <= 1_000_000:
        errors.append(f"TINY_MP4: size {mp4_path.stat().st_size} <= 1_000_000 bytes")
    else:
        probe = _probe_video_streams(mp4_path)
        duration_s = float(probe.get("duration_s") or 0.0)
        if not probe.get("has_video") or not probe.get("has_audio"):
            errors.append(f"MISSING_STREAMS: {probe}")
        if duration_s < 540.0:
            errors.append(f"DURATION_TOO_SHORT: {duration_s:.1f}s < 540.0s")
        mp4_sha = _sha256_file(mp4_path)

    real_visual_ratio = 0.0
    topic_blob_parts = [ep_path.name]
    if dossier_path.is_file():
        try:
            dos = json.loads(dossier_path.read_text(encoding="utf-8"))
            topic_blob_parts.extend([str(dos.get("title") or ""), str(dos.get("topic") or "")])
        except Exception:
            pass
    if sb_path.is_file():
        try:
            sb_raw = sb_path.read_text(encoding="utf-8")
            sb_json = json.loads(sb_raw)
            topic_blob_parts.append(str(sb_json.get("title") or ""))
            topic_blob = " ".join(topic_blob_parts)
            is_eskom_ep = bool(_ESKOM_TOPIC_RE.search(topic_blob))
            if not is_eskom_ep and _ESKOM_LEAK_RE.search(sb_raw):
                errors.append("ESKOM_LEAK_DETECTED: non-Eskom episode contains Kusile/Nkosi/R80 assets or narration")
            if _COOKIE_LEAK_RE.search(sb_raw):
                errors.append("COOKIE_OR_HEADER_LEAK_DETECTED: storyboard contains cookie or raw header text")

            beats = [b for b in (sb_json.get("beats") or []) if isinstance(b, dict)]
            narrative_beats = [
                b for b in beats
                if str(b.get("type") or "").upper() not in _STRUCTURAL_CARD_TYPES
            ]
            real_visual_count = 0
            for nb in narrative_beats:
                nbt = str(nb.get("type") or "").upper()
                nvis = nb.get("visual") if isinstance(nb.get("visual"), dict) else {}
                if nbt in _REAL_VISUAL_MEDIA_TYPES and any(
                    str(nvis.get(k) or "").strip()
                    for k in ("photo_path", "bg_image_path", "scan_image_path", "clip")
                ):
                    real_visual_count += 1
            if narrative_beats:
                real_visual_ratio = round(real_visual_count / len(narrative_beats), 4)
                if real_visual_ratio < float(min_real_visual_ratio):
                    errors.append(
                        f"VISUAL_MEDIA_COVERAGE_TOO_LOW: {real_visual_count}/{len(narrative_beats)} "
                        f"({real_visual_ratio * 100:.1f}%) < {float(min_real_visual_ratio) * 100:.0f}%"
                    )
        except Exception as exc:
            errors.append(f"INVALID_STORYBOARD_JSON: {exc}")

    gemini_score: float | None = None
    if require_gemini_score is not None:
        if not gemini_receipt_path.is_file():
            errors.append(
                "GEMINI_REVIEW_REQUIRED: missing gemini_review_receipt.json "
                "(must pass Gemini 4 Neon review >= 85.0 before upload)"
            )
        else:
            try:
                g_rec = json.loads(gemini_receipt_path.read_text(encoding="utf-8"))
                gemini_score = float(g_rec.get("weighted_score") or 0.0)
                verdict_u = str(g_rec.get("verdict") or "").strip().upper()
                rec_sha = str(g_rec.get("video_sha256") or "").strip()
                if (
                    gemini_score < float(require_gemini_score)
                    or verdict_u != "APPROVE_EDITORIALLY"
                    or (mp4_sha and rec_sha and rec_sha != mp4_sha)
                ):
                    errors.append(
                        f"GEMINI_SCORE_BELOW_THRESHOLD: score={gemini_score}, verdict={verdict_u or 'NONE'}, "
                        f"required>={float(require_gemini_score):.1f} & APPROVE_EDITORIALLY"
                    )
            except Exception as g_exc:
                errors.append(f"INVALID_GEMINI_RECEIPT: {g_exc}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "duration_s": duration_s,
        "real_visual_ratio": real_visual_ratio,
        "gemini_score": gemini_score,
        "mp4_path": str(mp4_path),
        "thumbnail_path": str(thumb_path) if thumb_path.is_file() else None,
    }


def _clean_title(raw_title: str) -> str:
    t = re.sub(r"\s+", " ", str(raw_title or "").strip())
    if not t:
        return "The Paper Trail // Public Accountability Investigation"
    if t == t.lower():
        t = " ".join(
            w.upper() if w.lower() in {"siu", "idac", "npa", "agsa", "scopa", "saps", "sa", "lpc", "r54m", "r14m"} else w.capitalize()
            for w in t.split()
        )
    return t[:98]


def build_youtube_draft_metadata(ep_dir: Path | str, dev_root: Path | str = DEV_ROOT) -> dict[str, Any]:
    """Assemble grounded YouTube Studio title, description, source links, and tags."""
    ep_path = Path(ep_dir).resolve()
    root = Path(dev_root).resolve()

    dossier: dict[str, Any] = {}
    if (ep_path / "dossier.json").is_file():
        dossier = json.loads((ep_path / "dossier.json").read_text(encoding="utf-8"))
    manifest: dict[str, Any] = {}
    if (ep_path / "run_manifest.json").is_file():
        manifest = json.loads((ep_path / "run_manifest.json").read_text(encoding="utf-8"))
    yt_meta: dict[str, Any] = {}
    if (ep_path / "youtube_metadata_draft.json").is_file():
        yt_meta = json.loads((ep_path / "youtube_metadata_draft.json").read_text(encoding="utf-8"))
    brand: dict[str, Any] = {}
    if (root / "config" / "brand_identity.json").is_file():
        brand = json.loads((root / "config" / "brand_identity.json").read_text(encoding="utf-8"))

    raw_title = str(yt_meta.get("title") or dossier.get("title") or manifest.get("topic") or ep_path.name)
    title = _clean_title(raw_title)
    question = str(dossier.get("question") or "").strip()

    src_lines: list[str] = []
    seen_urls: set[str] = set()
    for src in (dossier.get("sources") or [])[:10]:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "").strip()
        s_title = str(src.get("title") or src.get("outlet") or "Public Record").strip()[:80]
        if url and url not in seen_urls:
            seen_urls.add(url)
            src_lines.append(f"- {s_title}: {url}")

    desc_parts = [
        f"{brand.get('brand_name', 'THE PAPER TRAIL')} — {brand.get('tagline', 'Public Records & Accountability')}",
        "",
        title,
    ]
    if question:
        desc_parts.extend(["", f"Central Question: {question}"])
    if src_lines:
        desc_parts.extend(["", "Primary Records & Archived Sources:", *src_lines])
    desc_parts.extend(
        [
            "",
            "Editorial & Legal Notice: All implicated individuals and entities retain the constitutional presumption of innocence unless and until proven guilty in a court of law.",
            str(brand.get("outro_cta") or "Subscribe and check pinned records for follow-up accountability updates."),
        ]
    )
    description = "\n".join(desc_parts)[:4900]

    tags = [
        "The Paper Trail",
        "South Africa",
        "Investigative Documentary",
        "Public Accountability",
        "Follow The Money",
    ]
    blob_l = f"{raw_title} {question}".lower()
    for kw, tag in (
        ("madlanga", "Madlanga Commission"),
        ("siu", "SIU"),
        ("idac", "IDAC"),
        ("agsa", "Auditor-General"),
        ("scopa", "SCOPA"),
        ("npa", "NPA"),
        ("zondo", "Zondo Commission"),
    ):
        if kw in blob_l and tag not in tags:
            tags.append(tag)

    return {
        "title": title,
        "description": description,
        "tags": tags[:15],
    }


def _load_dev_module(dev_root: Path, mod_name: str):
    dev_str = str(dev_root)
    if dev_str not in sys.path:
        sys.path.insert(0, dev_str)
    existing = sys.modules.get(mod_name)
    if existing is not None:
        mod_file = getattr(existing, "__file__", "") or ""
        if mod_file and Path(mod_file).resolve().parent == dev_root.resolve():
            return existing
        sys.modules.pop(mod_name, None)
    spec = importlib.util.spec_from_file_location(mod_name, dev_root / f"{mod_name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {mod_name} from {dev_root}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _build_youtube_client(dev_root: Path, channel: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    ch_auth = _load_dev_module(dev_root, "channel_auth")
    token_path = dev_root / "config" / "oauth" / channel / "token.local.json"
    if not token_path.is_file() or not ch_auth.scopes_present(token_path):
        raise RuntimeError(f"YOUTUBE_OAUTH_MISSING_OR_INVALID: {token_path}")

    creds = Credentials.from_authorized_user_file(str(token_path))
    if creds.expired:
        if not creds.refresh_token:
            raise RuntimeError(f"YOUTUBE_OAUTH_EXPIRED_NO_REFRESH: {token_path}")
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")

    client_path = dev_root / "client_secret.json"
    client_body = json.loads(client_path.read_text(encoding="utf-8"))
    project_id = str((client_body.get("installed") or client_body.get("web") or {}).get("project_id") or "").strip()
    intended_channel_id = str(ch_auth.EXPECTED.get(channel) or "").strip()
    if not intended_channel_id:
        raise RuntimeError(f"YOUTUBE_UNKNOWN_CHANNEL: {channel}")

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    return yt, project_id, intended_channel_id


def upload_episode_draft_to_youtube(
    ep_dir: Path | str,
    *,
    dev_root: Path | str = DEV_ROOT,
    channel: str = "the_paper_trail",
    privacy: str = "private",
    force: bool = False,
    min_real_visual_ratio: float = 0.55,
    require_gemini_score: float | None = 85.0,
) -> dict[str, Any]:
    """Validate and upload a finished Colab episode to YouTube Studio strictly as a Private draft."""
    if privacy != "private":
        raise RuntimeError("YOUTUBE_AUTOMATED_UPLOAD_MUST_BE_PRIVATE")

    root = assert_not_prod_path(Path(dev_root).resolve())
    ep_path = assert_not_prod_path(Path(ep_dir).resolve())

    receipt_path = ep_path / "youtube_upload_receipt.json"
    if receipt_path.is_file() and not force:
        try:
            saved = json.loads(receipt_path.read_text(encoding="utf-8"))
            if saved.get("status") == "UPLOADED_PRIVATE" and saved.get("video_id"):
                return {**saved, "idempotent_skip": True}
        except Exception:
            pass

    val = validate_episode_for_youtube_draft(
        ep_path,
        min_real_visual_ratio=min_real_visual_ratio,
        require_gemini_score=require_gemini_score,
    )
    if not val["ok"]:
        return {
            "status": "QUALITY_GATE_BLOCKED",
            "episode_dir": str(ep_path),
            "errors": val["errors"],
        }

    meta = build_youtube_draft_metadata(ep_path, dev_root=root)

    os.environ["SA_BOT_ROOT"] = str(root)
    ch_policy = _load_dev_module(root, "channel_policy")
    yt_upload = _load_dev_module(root, "upload")
    yt, project_id, intended_channel_id = _build_youtube_client(root, channel)
    quota = ch_policy.YouTubeQuotaLedger(root / "work" / "research" / "youtube_quota.sqlite3", project_id)

    video_id = yt_upload.upload(
        yt,
        Path(val["mp4_path"]),
        meta["title"],
        meta["description"],
        meta["tags"],
        privacy="private",
        intended_channel_id=intended_channel_id,
        project_id=project_id,
        quota_ledger=quota,
    )
    yt_upload.verify_uploaded_private(yt, video_id, intended_channel_id, quota)

    thumb_status = "NO_THUMBNAIL_FILE"
    if val.get("thumbnail_path"):
        try:
            yt_upload.set_thumbnail(
                yt,
                video_id,
                Path(val["thumbnail_path"]),
                project_id=project_id,
                quota_ledger=quota,
                intended_channel_id=intended_channel_id,
            )
            thumb_status = "API_ACCEPTED"
        except Exception as thumb_exc:
            thumb_status = f"SKIPPED: {type(thumb_exc).__name__}: {str(thumb_exc)[:140]}"

    receipt = {
        "status": "UPLOADED_PRIVATE",
        "video_id": video_id,
        "privacy_status": "private",
        "channel": channel,
        "channel_id": intended_channel_id,
        "title": meta["title"],
        "duration_s": val["duration_s"],
        "thumbnail_status": thumb_status,
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
        "uploaded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")

    yt_meta_path = ep_path / "youtube_metadata_draft.json"
    yt_meta_obj: dict[str, Any] = {}
    if yt_meta_path.is_file():
        try:
            yt_meta_obj = json.loads(yt_meta_path.read_text(encoding="utf-8"))
        except Exception:
            yt_meta_obj = {}
    yt_meta_obj.update(
        {
            "title": meta["title"],
            "privacy_status": "private",
            "video_id": video_id,
            "studio_url": receipt["studio_url"],
            "upload_disabled": False,
        }
    )
    yt_meta_path.write_text(json.dumps(yt_meta_obj, indent=2, ensure_ascii=False), encoding="utf-8")
    return receipt


def _build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Upload a verified Colab V3 episode as a Private YouTube Studio draft.")
    p.add_argument("--episode-dir", required=True, help="Path to episode output directory containing episode_v3_draft.mp4")
    p.add_argument("--dev-root", default=str(DEV_ROOT), help="DEV repository root (never PROD)")
    p.add_argument("--channel", default="the_paper_trail", help="Target channel key in config/oauth/")
    p.add_argument("--check-only", action="store_true", help="Validate episode quality gates without uploading")
    p.add_argument("--force", action="store_true", help="Re-upload even if youtube_upload_receipt.json exists")
    return p


if __name__ == "__main__":
    args = _build_cli().parse_args()
    ep_resolved = Path(args.episode_dir)
    if not ep_resolved.is_absolute():
        ep_resolved = (Path(args.dev_root).resolve() / ep_resolved).resolve()
    if args.check_only:
        print(json.dumps(validate_episode_for_youtube_draft(ep_resolved), indent=2))
    else:
        res = upload_episode_draft_to_youtube(
            ep_resolved,
            dev_root=Path(args.dev_root).resolve(),
            channel=args.channel,
            privacy="private",
            force=bool(args.force),
        )
        print(json.dumps(res, indent=2))
