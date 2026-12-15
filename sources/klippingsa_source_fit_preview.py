"""Uncropped, unpublished previews after a fully observed crop-confidence HOLD."""
import hashlib
import json
import math
import os
from pathlib import Path
from newsroom.common import file_sha


def _write_immutable(path, raw):
    """Create content-addressed evidence once, rejecting any existing mismatch."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(raw)
    except FileExistsError:
        existing = path.read_bytes()
        if hashlib.sha256(existing).digest() != hashlib.sha256(raw).digest():
            raise ValueError("SOURCE_FIT_PREVIEW_IMMUTABLE_EVIDENCE_MISMATCH") from None
    return path


def plan_preview(media, start, end, source_sha, failed_receipt):
    if (os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_FIT_PREVIEW") != "1"
            or os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_LED") != "1"):
        return None
    try:
        failed_receipt = Path(failed_receipt)
        receipt_bytes = failed_receipt.read_bytes()
        receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
        report = json.loads(receipt_bytes)
        if (not isinstance(report, dict) or report.get("status") != "HOLD"
                or report.get("source_sha256") != source_sha
                or file_sha(media) != source_sha
                or report.get("reviewed_source_start") != start
                or report.get("reviewed_source_end") != end
                or report.get("unobserved_interval_count", 0) != 0
                or report.get("budget_failures")):
            return None
        dimensions = report["source_dimensions"]
        if len(dimensions) != 2 or any(type(v) is not int or v < 128 or v % 2 for v in dimensions):
            return None
        codes = set(report.get("failure_counts", {}))
        if not codes or codes - {
                "EXTRA_FACE_DETECTIONS", "FACE_COUNT_CHANGED", "TRACK_POSITION_CHANGED",
                "SINGLE_CROP_CONTAINMENT", "REACTION_PANE_CONTAINMENT"}:
            return None
        rows = report["observations"]
        if not isinstance(rows, list):
            return None
        cursor = 0.0
        if not rows:
            return None
        for row in rows:
            a, b = row["start"], row["end"]
            if not all(math.isfinite(v) for v in (a, b)) or abs(a - cursor) > .001 or b <= a:
                return None
            samples, pts = row["face_samples"], row["sample_source_pts"]
            if len(samples) != 5 or len(pts) != 5 or any(not sample for sample in samples):
                return None
            if any(not math.isfinite(t) or not start + a - 1e-6 <= t < start + b - 1e-6 for t in pts):
                return None
            motion_pts, motion_counts = row.get("motion_sample_source_pts", []), row.get("motion_face_counts", [])
            if (len(motion_pts) != 2 or len(motion_counts) != 2 or any(n < 1 for n in motion_counts)
                    or any(not math.isfinite(t) or not start + a - 1e-6 <= t < start + b - 1e-6
                           for t in motion_pts)):
                return None
            cursor = b
        if abs(cursor - (end - start)) > .001:
            return None
        evidence_dir = failed_receipt.parent / "source_fit_evidence"
        evidence_path = _write_immutable(evidence_dir / f"{receipt_sha}.observations.json",
                                        receipt_bytes)
        evidence = {"path": str(evidence_path), "sha256": receipt_sha}
        proof = evidence_dir / f"{receipt_sha}.preview.json"
        proof_body = {"status": "PREVIEW_ONLY", "framing_mode": "SOURCE_FIT_PREVIEW",
            "av_hold": True, "production_ready": False, "source_sha256": source_sha,
            "failed_crop_observations": evidence,
            "source_dimensions": dimensions, "source_start": start, "source_end": end,
            "note": "All source pixels preserved; detections are not human identity verification."}
        proof_bytes = (json.dumps(proof_body, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")) + "\n").encode("utf-8")
        _write_immutable(proof, proof_bytes)
        return {"enabled": True, "source_sha256": source_sha, "source_dimensions": dimensions,
            "reviewed_source_start": start, "reviewed_source_end": end, "top_label": "",
            "reviewer": "Automated uncropped preview; audiovisual approval pending",
            "framing_mode": "SOURCE_FIT_PREVIEW", "av_hold": True, "production_ready": False,
            "fit_uncropped_source": True,
            "shots": [{"start": 0, "end": end - start, "crop_pixels": [0, 0, *dimensions]}],
            "visual_evidence": {"path": str(proof), "sha256": file_sha(proof)},
            "observation_evidence": evidence}
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, UnicodeDecodeError):
        return None
