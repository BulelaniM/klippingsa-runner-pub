#!/usr/bin/env python3
"""Select a plausible complete, DEV-only native documentary, never a part clip.

This does not establish rights, story quality, media provenance, or judge approval.
It refuses to guess when the available files are insufficient.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

DEV_NAME = "sa_viral_bot_dev_planv2_gate_20261014_172223"
BRANCH = "qwen-runpod-dev"
BAD_DIRS = {
    "parts", "part", "segments", "segment", "clips", "clips_out", "clips_run_out",
    "clips_faces_out", "scratch", "cache", "tmp", "temp", "quality_loop",
    "prelive_acceptance", "tests", "synthetic", "thumbnails", "shots",
}
TITLE = re.compile(r"(^|[_\-.])(documentary|longform|long_form|full_story|story_full|final_video|final_documentary|master_video)([_\-.]|$)", re.I)
SEGMENT = re.compile(r"^\d{1,6}$|^(?:clip|segment|part|scene|shot)[_\-]?\d+(?:[_\-].*)?$", re.I)


def inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(parent.resolve(strict=True))
        return True
    except (ValueError, FileNotFoundError):
        return False


def safe_candidate(root: Path, path: Path) -> tuple[bool, str]:
    work = root / "work"
    if not path.is_file() or path.is_symlink() or path.suffix.lower() != ".mp4":
        return False, "NOT_REGULAR_MP4"
    if not inside(path, work):
        return False, "NOT_IN_DEV_WORK"
    relative = path.resolve().relative_to(work.resolve())
    parts = [p.lower() for p in relative.parts[:-1]]
    if any(p in BAD_DIRS or p.startswith("parts_") or p.startswith("segment_") for p in parts):
        return False, "PART_OR_QA_DIRECTORY"
    if SEGMENT.fullmatch(path.stem):
        return False, "NUMBERED_OR_PART_CLIP"
    if not TITLE.search(path.stem):
        return False, "NO_DOCUMENTARY_FILENAME_EVIDENCE"
    return True, "NAME_OK"


def probe(path: Path) -> dict:
    proc = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height",
        "-of", "json", str(path),
    ], capture_output=True, text=True, timeout=25)
    if proc.returncode:
        return {"valid": False, "reason": "FFPROBE_FAILED"}
    try:
        obj = json.loads(proc.stdout)
        duration = float(obj.get("format", {}).get("duration", 0))
        streams = obj.get("streams", [])
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
        return {"valid": bool(video and audio), "duration_seconds": duration,
                "width": (video or {}).get("width", 0), "height": (video or {}).get("height", 0),
                "reason": "OK" if video and audio else "VIDEO_OR_AUDIO_MISSING"}
    except (ValueError, TypeError, json.JSONDecodeError):
        return {"valid": False, "reason": "INVALID_PROBE_JSON"}


def require_root(root: Path) -> None:
    if root.name != DEV_NAME or not root.is_dir():
        raise RuntimeError("DEV_ROOT_REFUSED")
    cmd = ["git", "-C", str(root), "rev-parse", "--show-toplevel"]
    top = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
    if Path(top).resolve() != root.resolve():
        raise RuntimeError("GIT_ROOT_REFUSED")
    branch = subprocess.run(["git", "-C", str(root), "branch", "--show-current"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if branch != BRANCH:
        raise RuntimeError("WRONG_BRANCH")


def find(root: Path, explicit: Path | None = None, minimum: float = 60.0) -> tuple[dict | None, list[dict]]:
    work = root / "work"
    if not work.is_dir():
        return None, [{"reason": "WORK_DIRECTORY_MISSING"}]
    candidates = [explicit] if explicit is not None else sorted(work.rglob("*.mp4"))
    considered: list[dict] = []
    accepted: list[tuple[float, float, Path, dict]] = []
    for path in candidates:
        safe, reason = safe_candidate(root, path)
        if not safe:
            if explicit is not None or reason in ("NUMBERED_OR_PART_CLIP", "PART_OR_QA_DIRECTORY"):
                considered.append({"path": str(path), "reason": reason})
            continue
        try:
            doc = probe(path)
        except (subprocess.TimeoutExpired, OSError):
            doc = {"valid": False, "reason": "PROBE_ERROR"}
        if not doc["valid"]:
            considered.append({"path": str(path), "reason": doc["reason"]})
            continue
        if doc["duration_seconds"] < minimum:
            considered.append({"path": str(path), "reason": "DURATION_BELOW_MINIMUM", "seconds": doc["duration_seconds"]})
            continue
        if not doc["width"] or not doc["height"]:
            considered.append({"path": str(path), "reason": "MISSING_DIMENSIONS"})
            continue
        accepted.append((path.stat().st_mtime, doc["duration_seconds"], path, doc))
    if not accepted:
        return None, considered[-30:]
    accepted.sort(key=lambda x: (x[0], x[1]), reverse=True)
    _, _, selected, info = accepted[0]
    return {"path": str(selected), "profile": info, "selection": "STRICT_FILENAME_AND_MEDIA_PROFILE_ONLY", "native_origin_verified": False}, considered[-30:]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--minimum-seconds", type=float, default=60)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    try:
        root = args.dev.resolve(strict=True)
        require_root(root)
        if args.minimum_seconds < 60:
            raise RuntimeError("DOCUMENTARY_MINIMUM_MUST_BE_AT_LEAST_60_SECONDS")
        dest = args.receipt.resolve()
        if dest.is_symlink() or not dest.parent.exists() or not inside(dest.parent, root / "work"):
            raise RuntimeError("RECEIPT_LOCATION_REFUSED")
        chosen, rejected = find(root, args.candidate, args.minimum_seconds)
        result = {"utc": datetime.now(timezone.utc).isoformat(),
                  "status": "SELECTED_FOR_TECHNICAL_QA_ONLY" if chosen else "BLOCKED_NO_REPRESENTATIVE_DOCUMENTARY",
                  "selected": chosen, "rejected_sample": rejected,
                  "limitations": ["No verified native origin from filename alone",
                                  "Motion and caption evidence must come from the native renderer",
                                  "Independent judge needed before acceptance"]}
        temp = dest.with_suffix(dest.suffix + ".tmp")
        temp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, dest)
        print("STEP4B_STATUS=" + result["status"])
        print("STEP4B_RECEIPT=" + str(dest))
        if chosen:
            print("STEP4B_SELECTED=" + chosen["path"])
            print("STEP4B_DURATION=" + str(round(chosen["profile"]["duration_seconds"], 2)))
            return 0
        print("STEP4B_REJECTED_SAMPLES=" + str(len(rejected)))
        return 3
    except Exception as exc:
        print("STEP4B_STATUS=ERROR", file=sys.stderr)
        print("STEP4B_ERROR=" + str(exc)[:240], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
