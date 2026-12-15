"""Fail-closed, channel-scoped authorization for KlippingSA live operations.

Owner acceptance of editorial reuse risk is recorded separately from source
permission; this module never upgrades or fabricates a rights decision.
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
from pathlib import Path
from typing import Any, Callable

CHANNEL = "klippingsa"
AUTHORIZATION_PATH = Path("config/klippingsa_live_authorization.json")
FORMATS = {"long", "short"}
OPERATIONS = {"discover", "plan", "render", "private_upload", "public_promote"}

TOOL_MODULES = {
    "trend_scout": "tools.trend_scout",
    "benchmark_analyzer": "tools.benchmark_analyzer",
    "llm_router": "tools.llm_router",
    "compute_adapter": "tools.compute_adapter",
    "script_builder": "tools.script_builder",
    "chatterbox_narrator": "tools.chatterbox_narrator",
    "footage_planner": "tools.footage_planner",
    "edl_builder": "tools.edl_builder",
    "adapter_bakeoff": "tools.adapter_bakeoff",
    "broadcast_compositor": "tools.broadcast_compositor",
    "audio_master": "tools.audio_master",
    "visual_critic": "tools.visual_critic",
    "qc_gate": "tools.qc_gate",
    "retention_loop": "tools.retention_loop",
    "evidence_pack": "tools.evidence_pack",
    "thumbnail_generator": "tools.thumbnail_generator",
    "produce_full_video": "tools.produce_full_video",
}
ADAPTER_CLASSES = {
    "RemotionAdapter": "RemotionAdapter",
    "ReelMimicAdapter": "ReelMimicAdapter",
    "KinocutAdapter": "KinocutAdapter",
    "TimelineStudioAdapter": "TimelineStudioAdapter",
}


def unavailable_executor(name: str, error_type: str):
    class UnavailableExecutor:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError(f"BIBLE_EXECUTOR_UNAVAILABLE:{name}:{error_type}")
    UnavailableExecutor.__name__ = f"Unavailable{name}"
    return UnavailableExecutor


def load_bible_registry(importer: Callable[[str], Any] | None = None):
    """Load tools independently; missing optional modules remain visible."""
    importer = importer or importlib.import_module
    registry: dict[str, Any] = {}
    unavailable: dict[str, dict[str, str]] = {}
    modules: dict[str, Any] = {}
    for key, module_name in TOOL_MODULES.items():
        try:
            modules[key] = importer(module_name)
            registry[key] = modules[key]
        except Exception as exc:
            unavailable[key] = {"status": "UNAVAILABLE", "error_type": type(exc).__name__}

    adapters: dict[str, Any] = {}
    adapter_unavailable: dict[str, dict[str, str]] = {}
    bakeoff = modules.get("adapter_bakeoff")
    for alias, class_name in ADAPTER_CLASSES.items():
        if bakeoff is None:
            error_type = unavailable.get("adapter_bakeoff", {}).get("error_type", "ImportError")
            adapters[alias] = unavailable_executor(alias, error_type)
            adapter_unavailable[alias] = {"status": "UNAVAILABLE", "error_type": error_type}
            continue
        try:
            adapters[alias] = getattr(bakeoff, class_name)
        except Exception as exc:
            adapters[alias] = unavailable_executor(alias, type(exc).__name__)
            adapter_unavailable[alias] = {"status": "UNAVAILABLE", "error_type": type(exc).__name__}
    return registry, unavailable, adapters, adapter_unavailable


def authorize_klippingsa(root: Path | str, *, operation: str,
                         format_type: str | None = None,
                         channel: str = CHANNEL) -> dict[str, Any]:
    """Validate the owner receipt and exact configured destination, fail closed."""
    if channel != CHANNEL:
        raise ValueError("LIVE_CHANNEL_NOT_AUTHORIZED")
    if operation not in OPERATIONS:
        raise ValueError("LIVE_OPERATION_NOT_AUTHORIZED")
    if operation in {"plan", "render", "private_upload", "public_promote"} and format_type is None:
        raise ValueError("KLIPPINGSA_FORMAT_REQUIRED")
    if format_type is not None and format_type not in FORMATS:
        raise ValueError("LIVE_FORMAT_NOT_AUTHORIZED")
    root = Path(root).resolve(strict=True)
    path = (root / AUTHORIZATION_PATH).resolve(strict=True)
    if not path.is_file() or not path.is_relative_to(root):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_REQUIRED")
    try:
        receipt = json.loads(path.read_text(encoding="utf-8-sig"))
        config = json.loads((root / "config/autonomous_production.json").read_text(encoding="utf-8-sig"))
        if not isinstance(receipt, dict):
            raise ValueError("receipt object required")
        channel_cfg = config.get("channels", {}).get(CHANNEL, {})
        expected_channel_id = str(channel_cfg.get("youtube_channel_id") or "")
        authorized_formats = receipt.get("formats")
        authorized_operations = receipt.get("allowed_operations")
        authorized_date = dt.date.fromisoformat(str(receipt.get("authorization_date") or ""))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_MALFORMED") from exc
    if not isinstance(authorized_formats, list) or not all(isinstance(x, str) for x in authorized_formats):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_FORMATS_INVALID")
    if not isinstance(authorized_operations, list) or not all(isinstance(x, str) for x in authorized_operations):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_OPERATIONS_INVALID")
    if not isinstance(channel_cfg, dict):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_MALFORMED")
    if (receipt.get("owner_authorized") is not True
            or receipt.get("channel") != CHANNEL
            or not expected_channel_id
            or receipt.get("youtube_channel_id") != expected_channel_id):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_MISMATCH")
    if set(authorized_formats) != FORMATS or (format_type is not None and format_type not in authorized_formats):
        raise ValueError("KLIPPINGSA_FORMAT_NOT_AUTHORIZED")
    if set(authorized_operations) != OPERATIONS or operation not in authorized_operations:
        raise ValueError("KLIPPINGSA_OPERATION_NOT_AUTHORIZED")
    if (receipt.get("owner_accepts_editorial_reuse_risk") is not True
            or receipt.get("permission_verified") is not False
            or receipt.get("waive_first_five_manual_review") is not True
            or receipt.get("media_quality_gates_required") is not True
            or not str(receipt.get("authorization_basis") or "").strip()
            or authorized_date > dt.date.today()):
        raise ValueError("KLIPPINGSA_OWNER_AUTHORIZATION_FIELDS_INVALID")
    return {
        "status": "AUTHORIZED",
        "channel": CHANNEL,
        "youtube_channel_id": expected_channel_id,
        "operation": operation,
        "formats": sorted(authorized_formats),
        "format_type": format_type,
        "editorial_reuse_risk_accepted": True,
        "permission_verified": False,
        "waive_first_five_manual_review": True,
        "media_quality_gates_required": True,
        "authorization_sha256": __import__("hashlib").sha256(path.read_bytes()).hexdigest(),
    }
