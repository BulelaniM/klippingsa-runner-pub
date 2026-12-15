"""One-shot, authorized structured replay of an existing R29 semantic request.

This driver reuses the bot-generated message bytes from the selected proof. It
does not select, repair, frame, render, or release any candidate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys


DEV_ROOT = Path(r"C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path(r"D:\SA_Viral_Bot\KlippingSA\story_first_refresh_20261117")
PROOF = DATA_ROOT / "research/story_trace/semantic_boundaries/3c20ee44d76a08c203033d0512e8c01eed52bccf5f642c973723a41b8d8a738a.json"
REPORT = DATA_ROOT / "reports/gemini_structured_replay_20261121.json"


def _safe_provider_errors(errors):
    """Persist only numeric/safe provider diagnostics, never raw messages or URLs."""
    if not isinstance(errors, list):
        return []
    allowed = {"provider", "error_type", "http_status", "provider_code",
               "retry_after_seconds", "token_limit", "requested_tokens", "quota_scope", "model", "finish_reason"}
    safe = []
    for item in errors:
        if not isinstance(item, dict):
            continue
        row = {key: item[key] for key in allowed if key in item}
        for key in ("provider", "error_type", "provider_code", "quota_scope", "model", "finish_reason"):
            value = row.get(key)
            if value is not None and (not isinstance(value, str)
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value)):
                row.pop(key, None)
        for key in ("http_status", "token_limit", "requested_tokens"):
            if key in row and (type(row[key]) is not int or row[key] < 0):
                row.pop(key, None)
        if "retry_after_seconds" in row and (type(row["retry_after_seconds"]) not in (int, float)
                or not 0 <= row["retry_after_seconds"] <= 3600):
            row.pop("retry_after_seconds", None)
        safe.append(row)
    return safe


def _safe_retry(value):
    if not isinstance(value, dict):
        return None
    safe = {key: value[key] for key in (
        "attempted", "reason", "retry_after_seconds", "outcome", "retry_count") if key in value}
    for key in ("reason", "outcome"):
        if key in safe and (not isinstance(safe[key], str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", safe[key])):
            safe.pop(key, None)
    for key in ("original_provider_errors", "retry_provider_errors"):
        if key in value:
            safe[key] = _safe_provider_errors(value[key])
    return safe


def _write_report(report):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")


def main():
    # Locks and explicit opt-ins are applied before importing the shared router.
    os.environ.update({
        "SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_UPLOAD": "1",
        "SA_VIRAL_BOT_NO_PUBLISH": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED": "1",
        "SA_BOT_KLIPPINGSA_SEMANTIC_BOUNDARIES": "1",
        "SA_BOT_KLIPPINGSA_SOURCE_LED_FREE_LLM_AUTHORIZED": "1",
        "GEMINI_MODEL": "gemini-3.6-flash",
    })
    sys.path.insert(0, str(DEV_ROOT))
    from dotenv import load_dotenv
    load_dotenv(DEV_ROOT / ".env", override=False)
    from klippingsa_story_paths import Storage
    Storage(DEV_ROOT).configure_environment()
    from sources import klippingsa_semantic_boundaries as semantic
    from sources.klippingsa_source_led import _call_authorized_router

    receipt_bytes = PROOF.read_bytes()
    receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
    receipt = json.loads(receipt_bytes)
    messages = receipt.get("messages") if isinstance(receipt, dict) else None
    if not isinstance(messages, list) or len(messages) != 2:
        raise ValueError("R29_SEMANTIC_PROOF_MESSAGES_INVALID")
    user_content = messages[-1].get("content") if isinstance(messages[-1], dict) else None
    packet = json.loads(user_content) if isinstance(user_content, str) else None
    if not isinstance(packet, dict) or type(packet.get("dialogue_batch")) is not bool:
        raise ValueError("R29_SEMANTIC_DIALOGUE_MODE_INVALID")
    dialogue_batch = packet["dialogue_batch"]
    request_sha = hashlib.sha256(json.dumps(messages, sort_keys=True).encode("utf-8")).hexdigest()
    if PROOF.stem != request_sha:
        raise ValueError("R29_SEMANTIC_PROOF_REQUEST_HASH_MISMATCH")

    report = {
        "status": "REQUEST_READY",
        "source_proof_path": str(PROOF), "source_proof_sha256": receipt_sha,
        "request_sha256": request_sha, "proof_filename_matches_request_sha256": True,
        "dialogue_batch": dialogue_batch,
        "schema_sha256": hashlib.sha256(json.dumps(
            semantic._schema(dialogue_batch), sort_keys=True).encode("utf-8")).hexdigest(),
        "response": None, "safe_output_metadata": None, "safe_provider_errors": [],
        "selection_or_av_review": "NOT_PERFORMED",
    }
    try:
        response = _call_authorized_router(DEV_ROOT, messages,
            response_format=semantic._schema(dialogue_batch),
            session_id="klippingsa-gemini-structured-diagnostic", max_tokens=2048)
        content = response.get("content") if isinstance(response, dict) else None
        try:
            parsed = json.loads(content)
            json_valid = isinstance(parsed, dict)
        except (TypeError, json.JSONDecodeError):
            json_valid = False
        report.update(status="REPLAY_COMPLETED", response=response,
            safe_output_metadata={key: response.get(key) for key in (
                "provider", "model", "finish_reason", "prompt_hash", "cached", "session_calls_used",
                ) if key in response}, response_json_object_valid=json_valid,
            safe_retry=_safe_retry(response.get("safe_retry")))
    except Exception as exc:
        report.update(status="REPLAY_FAILED", error_type=type(exc).__name__,
            safe_provider_errors=_safe_provider_errors(getattr(exc, "provider_errors", [])),
            safe_retry=_safe_retry(getattr(exc, "safe_retry", None)))
    _write_report(report)
    print(json.dumps({"status": report["status"], "report_path": str(REPORT),
        "request_sha256": request_sha, "dialogue_batch": dialogue_batch,
        "provider": (report.get("safe_output_metadata") or {}).get("provider")},
        ensure_ascii=False))
    return 0 if report["status"] == "REPLAY_COMPLETED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
