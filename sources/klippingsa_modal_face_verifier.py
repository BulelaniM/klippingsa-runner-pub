"""Admitted stateless visual classification prototype for YuNet proposals.

This module is intentionally not wired into framing selection or release gates.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys


CHANNEL = "klippingsa"
PROFILE = "klipza5"
MODEL = "Qwen/Qwen3-VL-4B-Instruct"
MODEL_REVISION = "ebb281ec70b05090aa6165b016eac8ec08e71b17"
MODEL_ID = MODEL + "@" + MODEL_REVISION
POLICY = "klippingsa-modal-face-verifier-prototype-v1"
MAX_ROIS = 8
MAX_FRAME_BYTES = 12_000_000
MAX_ROI_BYTES = 2_000_000
MAX_TOTAL_BYTES = 20_000_000
MAX_FRAME_SIDE = 768
MAX_ROI_SIDE = 224
MAX_NEW_TOKENS = 512
MAX_IMAGE_SIDE = 4096
LABELS = {"physical_face", "graphic_face", "not_face", "uncertain"}
MISSED = {"yes", "no", "uncertain"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_CREDENTIAL_RE = re.compile(
    r"(?i)\b(MODAL_TOKEN_ID|MODAL_TOKEN_SECRET|HF_TOKEN|HUGGINGFACE_HUB_TOKEN|GROQ_API_KEY)\b"
    r"(\s*[:=]\s*)[^\s,;]+")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_HF_TOKEN_RE = re.compile(r"\bhf_[A-Za-z0-9]{12,}\b")
DIAGNOSTIC_TAIL_CHARS = 6000
DIAGNOSTIC_TAIL_LINES = 48


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _is_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _sanitize_diagnostic(raw):
    """Return only a bounded, credential-redacted tail of worker stderr/stdout."""
    if not isinstance(raw, str):
        return ""
    raw = _ANSI_RE.sub("", raw)
    raw = _CREDENTIAL_RE.sub(r"\1\2[REDACTED]", raw)
    raw = _BEARER_RE.sub("Bearer [REDACTED]", raw)
    raw = _HF_TOKEN_RE.sub("[REDACTED_HF_TOKEN]", raw)
    lines = raw.splitlines()[-DIAGNOSTIC_TAIL_LINES:]
    return "\n".join(lines)[-DIAGNOSTIC_TAIL_CHARS:]


def _retain_worker_failure(*, code, returncode=None, stderr="", stdout="", storage=None):
    """Retain sanitized failure details only under approved D: temp storage."""
    from klippingsa_story_paths import Storage
    from newsroom.common import write_json

    storage = storage or Storage().configure_environment()
    path = storage.output("temp/modal_face_verifier/worker-failure.json")
    write_json(path, {"status": "WORKER_FAILED", "code": code,
        "returncode": returncode, "stderr_tail": _sanitize_diagnostic(stderr),
        "stdout_tail": _sanitize_diagnostic(stdout)})
    return path


def _validate_result(result, *, source_video_sha256, frame_sha256, candidate_ids, crop_sha256s):
    """Strictly validate model output; valid output is advisory, never an approval."""
    if not isinstance(result, dict) or set(result) != {
            "status", "model", "source_video_sha256", "frame_sha256",
            "input_crop_sha256s", "processed_image_sizes", "max_new_tokens",
            "candidates", "missed_foreground_faces"}:
        raise ValueError("FACE_VERIFIER_RESULT_SCHEMA_INVALID")
    if (result["status"] != "CLASSIFIED" or result["model"] != MODEL_ID
            or result["source_video_sha256"] != source_video_sha256
            or result["frame_sha256"] != frame_sha256
            or not _is_sha(result["source_video_sha256"]) or not _is_sha(result["frame_sha256"])):
        raise ValueError("FACE_VERIFIER_RESULT_BINDING_INVALID")
    if result["missed_foreground_faces"] not in MISSED:
        raise ValueError("FACE_VERIFIER_RESULT_MISSED_ENUM_INVALID")
    if result["max_new_tokens"] != MAX_NEW_TOKENS:
        raise ValueError("FACE_VERIFIER_RESULT_TOKEN_BUDGET_INVALID")
    crops = result["input_crop_sha256s"]
    expected_crops = [{"candidate_id": cid, "crop_sha256": crop_sha256s[cid]} for cid in candidate_ids]
    if crops != expected_crops:
        raise ValueError("FACE_VERIFIER_RESULT_CROP_HASH_MISMATCH")
    sizes = result["processed_image_sizes"]
    if not isinstance(sizes, list) or len(sizes) != len(candidate_ids) + 1:
        raise ValueError("FACE_VERIFIER_RESULT_IMAGE_SIZES_INVALID")
    expected_size_ids = ["__frame__", *candidate_ids]
    for index, row in enumerate(sizes):
        max_side = MAX_FRAME_SIDE if index == 0 else MAX_ROI_SIDE
        if (not isinstance(row, dict) or set(row) != {"candidate_id", "width", "height"}
                or row["candidate_id"] != expected_size_ids[index]
                or isinstance(row["width"], bool) or not isinstance(row["width"], int)
                or isinstance(row["height"], bool) or not isinstance(row["height"], int)
                or not 1 <= row["width"] <= max_side or not 1 <= row["height"] <= max_side):
            raise ValueError("FACE_VERIFIER_RESULT_IMAGE_SIZES_INVALID")
    candidates = result["candidates"]
    if not isinstance(candidates, list) or len(candidates) != len(candidate_ids):
        raise ValueError("FACE_VERIFIER_RESULT_CANDIDATES_INVALID")
    received = []
    normalized = []
    for row in candidates:
        if not isinstance(row, dict) or set(row) != {"candidate_id", "classification"}:
            raise ValueError("FACE_VERIFIER_RESULT_CANDIDATE_SCHEMA_INVALID")
        candidate_id, label = row["candidate_id"], row["classification"]
        if not isinstance(candidate_id, str) or candidate_id not in candidate_ids or label not in LABELS:
            raise ValueError("FACE_VERIFIER_RESULT_CANDIDATE_INVALID")
        received.append(candidate_id)
        normalized.append({"candidate_id": candidate_id, "classification": label})
    if len(set(received)) != len(received) or set(received) != set(candidate_ids):
        raise ValueError("FACE_VERIFIER_RESULT_CANDIDATE_SET_MISMATCH")
    return {"status": "CLASSIFIED", "model": MODEL_ID,
            "source_video_sha256": source_video_sha256, "frame_sha256": frame_sha256,
            "candidates": normalized, "missed_foreground_faces": result["missed_foreground_faces"],
            "advisory_only": True, "approval": False}


def _fresh_admission(storage):
    snapshot_ref = os.getenv("SA_BOT_KLIPPINGSA_MODAL_FACE_BILLING_SNAPSHOT")
    if not snapshot_ref:
        raise ValueError("FACE_VERIFIER_BILLING_SNAPSHOT_REQUIRED")
    snapshot_path = storage.input(snapshot_ref)
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("FACE_VERIFIER_BILLING_SNAPSHOT_INVALID") from exc
    from klippingsa_provider_admission import admit
    from tools.klippingsa_modal_render import _fresh_budget_snapshot

    budget = _fresh_budget_snapshot(snapshot)
    admission = admit(channel=CHANNEL, provider="modal", snapshot=snapshot,
        seconds=600, cpu=4, memory_gib=16, gpu="T4")
    if admission.get("paid_usage_authorized") is not False:
        raise ValueError("FACE_VERIFIER_PAID_USAGE_NOT_AUTHORIZED")
    return snapshot_path, budget, admission


def _validate_request(frame: bytes, source_video_sha256: str, frame_pts_sec: float, proposals: list):
    if not _is_sha(source_video_sha256):
        raise ValueError("FACE_VERIFIER_SOURCE_HASH_INVALID")
    if isinstance(frame_pts_sec, bool) or not isinstance(frame_pts_sec, (int, float)) or not math.isfinite(frame_pts_sec) or frame_pts_sec < 0:
        raise ValueError("FACE_VERIFIER_FRAME_PTS_INVALID")
    if not isinstance(frame, bytes) or not 0 < len(frame) <= MAX_FRAME_BYTES:
        raise ValueError("FACE_VERIFIER_FRAME_SIZE_REJECTED")
    if not isinstance(proposals, list) or len(proposals) > MAX_ROIS:
        raise ValueError("FACE_VERIFIER_ROI_COUNT_REJECTED")
    rows, ids, total = [], [], len(frame)
    for row in proposals:
        if not isinstance(row, dict) or set(row) != {"candidate_id", "crop"}:
            raise ValueError("FACE_VERIFIER_ROI_SCHEMA_INVALID")
        candidate_id, crop = row["candidate_id"], row["crop"]
        if not isinstance(candidate_id, str) or not ID_RE.fullmatch(candidate_id) or candidate_id in ids:
            raise ValueError("FACE_VERIFIER_ROI_ID_INVALID")
        if not isinstance(crop, bytes) or not 0 < len(crop) <= MAX_ROI_BYTES:
            raise ValueError("FACE_VERIFIER_ROI_SIZE_REJECTED")
        ids.append(candidate_id)
        total += len(crop)
        rows.append({"candidate_id": candidate_id, "crop": crop, "crop_sha256": _sha(crop)})
    if total > MAX_TOTAL_BYTES:
        raise ValueError("FACE_VERIFIER_TOTAL_IMAGE_BYTES_REJECTED")
    return {"channel": CHANNEL, "model": MODEL, "model_revision": MODEL_REVISION,
            "source_video_sha256": source_video_sha256, "frame_pts_sec": float(frame_pts_sec),
            "frame": frame, "frame_sha256": _sha(frame), "proposals": rows}


def _invoke_modal_worker(payload, *, snapshot_path, subprocess_run=subprocess.run):
    """Pass only the bounded image request through a D: temporary JSON payload."""
    from tools.klippingsa_modal_profile import profile_environment
    from klippingsa_story_paths import Storage

    storage = Storage().configure_environment()
    _, _, child_env = profile_environment()
    child_env.pop("GROQ_API_KEY", None)
    child_env["SA_BOT_KLIPPINGSA_MODAL_FACE_VERIFIER"] = "1"
    worker = Path(__file__).resolve().parents[1] / "tools" / "klippingsa_modal_face_verifier.py"
    staged = storage.output("temp/modal_face_verifier/request.json")
    staged.parent.mkdir(parents=True, exist_ok=True)
    def b64(raw):
        import base64
        return base64.b64encode(raw).decode("ascii")
    staged.write_text(json.dumps({**payload, "frame": b64(payload["frame"]),
        "proposals": [{"candidate_id": row["candidate_id"], "crop": b64(row["crop"]),
                       "crop_sha256": row["crop_sha256"]} for row in payload["proposals"]]},
        separators=(",", ":")), encoding="utf-8")
    command = [sys.executable, "-B", str(worker), "--invoke", "--billing-snapshot",
               str(snapshot_path), "--request-json", str(staged)]
    try:
        completed = subprocess_run(command, cwd=str(worker.parents[1]), env=child_env,
                                    capture_output=True, text=True, timeout=660)
    except subprocess.TimeoutExpired as exc:
        receipt = _retain_worker_failure(code="FACE_VERIFIER_WORKER_TIMEOUT",
            stderr=getattr(exc, "stderr", "") or "", stdout=getattr(exc, "stdout", "") or "")
        raise RuntimeError("FACE_VERIFIER_WORKER_TIMEOUT; diagnostics=" + str(receipt)) from exc
    if completed.returncode != 0:
        receipt = _retain_worker_failure(code="FACE_VERIFIER_WORKER_FAILED",
            returncode=completed.returncode, stderr=completed.stderr or "", stdout=completed.stdout or "")
        raise RuntimeError("FACE_VERIFIER_WORKER_FAILED; diagnostics=" + str(receipt))
    try:
        return json.loads(completed.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        receipt = _retain_worker_failure(code="FACE_VERIFIER_WORKER_RESULT_INVALID",
            returncode=completed.returncode, stderr=completed.stderr or "", stdout=completed.stdout or "")
        raise ValueError("FACE_VERIFIER_WORKER_RESULT_INVALID; diagnostics=" + str(receipt)) from exc


def classify_frame(frame_path, *, source_video_sha256, frame_pts_sec, proposals, storage,
                   worker_call=None):
    """Classify one exact frame and up to eight already-extracted proposal crops.

    `source_video_sha256` is provenance supplied by the caller; the worker only
    verifies the exact frame/crop bytes and does not inspect the video or audio.
    """
    frame_path = storage.input(frame_path)
    frame = frame_path.read_bytes()
    crop_rows = []
    for item in proposals:
        crop_path = storage.input(item["crop_path"])
        crop_rows.append({"candidate_id": item["candidate_id"], "crop": crop_path.read_bytes()})
    payload = _validate_request(frame, source_video_sha256, frame_pts_sec, crop_rows)
    snapshot_path, _, _ = _fresh_admission(storage)
    if worker_call is None:
        worker_call = _invoke_modal_worker
    remote = worker_call(payload, snapshot_path=snapshot_path)
    return _validate_result(remote, source_video_sha256=source_video_sha256,
                            frame_sha256=payload["frame_sha256"],
                            candidate_ids=[row["candidate_id"] for row in payload["proposals"]],
                            crop_sha256s={row["candidate_id"]: row["crop_sha256"]
                                          for row in payload["proposals"]})


def main():
    if os.environ.get("SA_BOT_KLIPPINGSA_MODAL_FACE_VERIFIER") != "1":
        raise RuntimeError("FACE_VERIFIER_EXPLICIT_OPT_IN_REQUIRED")
    from klippingsa_story_paths import Storage

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame", required=True, help="Exact frame image path in approved D: storage")
    parser.add_argument("--source-video-sha256", required=True)
    parser.add_argument("--frame-pts-sec", type=float, required=True)
    parser.add_argument("--proposals-json", required=True,
                        help="D: JSON list of {candidate_id,crop_path} already extracted from the same frame")
    args = parser.parse_args()
    storage = Storage().configure_environment()
    proposal_path = storage.input(args.proposals_json)
    proposals = json.loads(proposal_path.read_text(encoding="utf-8"))
    result = classify_frame(args.frame, source_video_sha256=args.source_video_sha256,
        frame_pts_sec=args.frame_pts_sec, proposals=proposals, storage=storage)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
