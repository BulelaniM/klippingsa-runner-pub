"""Append-only JSONL edit telemetry. Feedback fields are deliberately left blank for later review."""
from __future__ import annotations
import json, os, threading, time, uuid
from pathlib import Path
_LOCK = threading.RLock()


def append_jsonl(path: str | Path, row: dict) -> None:
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(row)
    payload.setdefault("logged_at_unix", time.time())
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _LOCK:
        with target.open("a", encoding="utf-8", newline="") as f:
            f.write(line); f.flush(); os.fsync(f.fileno())


def log_join(log_path, *, video_id, clip_a, clip_b, factor_scores, code_score, gemini_score=None,
             final_decision="kept", retry_count=0, issues=None, human_feedback=None, metadata=None):
    append_jsonl(log_path, {"event_id": str(uuid.uuid4()), "event_type": "join", "video_id": str(video_id),
        "clip_a_id": str(clip_a), "clip_b_id": str(clip_b), "factor_scores": factor_scores,
        "code_score": code_score, "gemini_score": gemini_score, "final_decision": final_decision,
        "retry_count": int(retry_count), "issues": list(issues or []),
        "human_feedback": human_feedback, "metadata": metadata or {}})


def log_video(log_path, *, video_id, stats, output_path=None, human_feedback=None):
    append_jsonl(log_path, {"event_id": str(uuid.uuid4()), "event_type": "video_stats", "video_id": str(video_id),
        "output_path": str(output_path) if output_path else None, "stats": stats,
        "human_feedback": human_feedback})
