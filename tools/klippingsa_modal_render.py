"""Isolated Modal adapter for the prepared KlippingSA story-first EDL.

The default command only builds a local, hash-verified bundle. Cloud execution
requires the caller to opt in, a fresh klipza5 workspace check, and a recent
free-credit snapshot. It never imports or invokes the Paper Trail Modal tools.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Any

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
PROFILE = "klipza5"
APP_NAME = "klippingsa-story-first-review-v1"
REMOTE_MOUNT = "/mnt/klippingsa_story_first"
REMOTE_ROOT = f"{REMOTE_MOUNT}/workspace"
MAX_BUNDLE_BYTES = 1536 * 1024 * 1024
MAX_PROJECTS = 3
MAX_SEGMENTS = 80
MODAL_CPU = 4
MODAL_MEMORY_MIB = 8192
MODAL_TIMEOUT_SECONDS = 600
MODAL_RETRIES = 0
MODAL_MAX_CONTAINERS = 1
MODAL_SCALEDOWN_SECONDS = 2
MAX_RESERVE_ESTIMATE_USD = 0.25  # Estimate only; Modal does not enforce this as a spend cap.
VERIFIED_CPU_PRICE_USD = 0.0000131
VERIFIED_GIB_MEMORY_PRICE_USD = 0.00000222
PRICING_CHECKED_DATE = "2026-11-18"

CODE_FILES = (
    "klippingsa_audio_dips.py",
    "klippingsa_daily_slots.py",
    "klippingsa_entertainment.py",
    "klippingsa_source_dialogue.py",
    "klippingsa_story_first.py",
    "klippingsa_story_visuals.py",
    "klippingsa_viral_inserts.py",
    "sources/__init__.py",
    "sources/klippingsa_stack_visuals.py",
    "klippingsa_story_paths.py",
    "style_fingerprint.py",
    "edit_compiler.py",
    "audio_mastering.py",
    "newsroom/__init__.py",
    "newsroom/common.py",
    "tools/klippingsa_remote_storage.py",
    "tools/klippingsa_drama_report.py",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_name(name: str) -> str:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("KLIP_MODAL_ARCHIVE_PATH_REJECTED")
    return path.as_posix()


def resource_policy() -> dict[str, Any]:
    estimate = (MODAL_CPU * MODAL_TIMEOUT_SECONDS * VERIFIED_CPU_PRICE_USD
                + (MODAL_MEMORY_MIB / 1024) * MODAL_TIMEOUT_SECONDS * VERIFIED_GIB_MEMORY_PRICE_USD)
    return {"cpu_request": MODAL_CPU, "cpu_limit": MODAL_CPU,
        "memory_request_mib": MODAL_MEMORY_MIB, "memory_limit_mib": MODAL_MEMORY_MIB,
        "timeout_seconds": MODAL_TIMEOUT_SECONDS, "retries": MODAL_RETRIES,
        "max_containers": MODAL_MAX_CONTAINERS, "scaledown_window": MODAL_SCALEDOWN_SECONDS,
        "block_network": True, "preemptible_default": True,
        "estimated_compute_usd": round(estimate, 6),
        "reserve_estimate_usd": MAX_RESERVE_ESTIMATE_USD,
        "hard_dollar_cap_enforced": False, "pricing_checked_date": PRICING_CHECKED_DATE}


def _expected_workspace() -> str:
    from tools.klippingsa_modal_profile import expected_workspace

    return expected_workspace()


def _fresh_budget_snapshot(snapshot: dict[str, Any] | None, *, now: datetime | None = None) -> dict[str, Any]:
    expected = _expected_workspace()
    if (not isinstance(snapshot, dict) or snapshot.get("workspace") != expected
            or snapshot.get("verification_method") != "Observed authenticated Modal billing UI"
            or snapshot.get("spend_limit_saved_and_verified") is not True
            or float(snapshot.get("spend_limit_usd", -1)) != 0.0
            or float(snapshot.get("total_spend_usd", -1)) != 0.0
            or float(snapshot.get("charges_usd", -1)) != 0.0
            or snapshot.get("persistent_storage_authorized") is not False):
        raise ValueError("KLIP_MODAL_BILLING_PREFLIGHT_REQUIRED")
    try:
        checked = datetime.fromisoformat(str(snapshot.get("verified_at_utc", "")).replace("Z", "+00:00"))
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)
        age = ((now or datetime.now(timezone.utc)) - checked.astimezone(timezone.utc)).total_seconds()
        credits = float(snapshot.get("remaining_credits_usd", 0))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("KLIP_MODAL_BILLING_SNAPSHOT_INVALID") from exc
    if age < 0 or age > 900 or credits < MAX_RESERVE_ESTIMATE_USD:
        raise ValueError("KLIP_MODAL_BILLING_SNAPSHOT_STALE_OR_INSUFFICIENT")
    return {"workspace": expected, "checked_at": checked.isoformat(),
        "available_free_credits_usd": credits, "reserve_estimate_usd": MAX_RESERVE_ESTIMATE_USD,
        "estimated_compute_usd": resource_policy()["estimated_compute_usd"],
        "hard_dollar_cap_enforced": False,
        "source": str(snapshot.get("source", "operator-verified Modal dashboard snapshot")),
        "spend_limit_usd": 0.0, "spend_limit_saved_and_verified": True,
        "persistent_storage_authorized": False}


def _add_asset(storage, raw_path: Any, expected_sha: Any, kind: str,
               assets: dict[str, Path], path_map: dict[Path, str]) -> str:
    if not isinstance(raw_path, (str, Path)) or not str(raw_path).strip():
        raise ValueError("KLIP_MODAL_REQUIRED_ASSET_PATH_MISSING")
    source = storage.input(raw_path)
    if not source.is_file():
        raise ValueError("KLIP_MODAL_REQUIRED_ASSET_MISSING")
    digest = sha256_file(source)
    expected = str(expected_sha or "").lower()
    if expected and digest != expected:
        raise ValueError("KLIP_MODAL_ASSET_HASH_MISMATCH")
    ext = source.suffix.lower()
    allowed = {"video": {".mp4", ".mkv", ".mov", ".webm"},
        "audio": {".wav"}, "image": {".png", ".jpg", ".jpeg"},
        "transcript": {".json"}, "receipt": {".json"}, "overlay": {".ass"}}
    if ext not in allowed.get(kind, set()):
        raise ValueError("KLIP_MODAL_ASSET_EXTENSION_REJECTED")
    existing = path_map.get(source)
    if existing:
        return existing
    relative = f"assets/{digest}{ext}"
    assets[relative] = source
    path_map[source] = relative
    return relative


def _rewrite_asset(storage, obj: dict, path_key: str, hash_key: str, kind: str,
                   assets: dict[str, Path], path_map: dict[Path, str], *, required=True) -> None:
    raw = obj.get(path_key)
    if not raw and not required:
        return
    rel = _add_asset(storage, raw, obj.get(hash_key), kind, assets, path_map)
    obj[path_key] = rel
    if not obj.get(hash_key):
        obj[hash_key] = sha256_file(assets[rel])


def _rewrite_evidence(storage, value: Any, assets: dict[str, Path], path_map: dict[Path, str]) -> None:
    if isinstance(value, dict) and value.get("path"):
        extension = Path(str(value.get("path"))).suffix.lower()
        kind = "transcript" if extension == ".json" else "image"
        _rewrite_asset(storage, value, "path", "sha256", kind, assets, path_map)


def prepare_bundle(edl: dict[str, Any] | Path | str, bundle_path: Path | str, *,
                   data_root: Path | str = DATA_ROOT,
                   render_config: dict[str, Any] | None = None,
                   require_flow_pass: bool = True,
                   independent_slot: bool = False) -> dict[str, Any]:
    """Build an offline bundle from exact EDL references, never the whole workspace."""
    from klippingsa_story_paths import Storage
    storage = Storage(DEV_ROOT, data_root=data_root)
    if isinstance(edl, (str, Path)):
        edl_path = storage.input(edl)
        data = json.loads(edl_path.read_text(encoding="utf-8"))
    else:
        data = json.loads(json.dumps(edl, ensure_ascii=False))
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
        raise ValueError("KLIP_MODAL_EDL_INVALID")
    projects = data["projects"]
    formats = sorted(str(p.get("kind")) for p in projects if isinstance(p, dict))
    allowed_formats = (["long"], ["short"]) if independent_slot else (["long", "short"], ["long", "short", "short"])
    if len(formats) != len(projects) or formats not in allowed_formats:
        raise ValueError("KLIP_MODAL_PROJECTS_INVALID")
    if sum(len(p.get("segments", [])) for p in projects if isinstance(p, dict)) > MAX_SEGMENTS:
        raise ValueError("KLIP_MODAL_SEGMENT_LIMIT")
    # A source-only pre-render gate must not inspect stale partial render outputs.
    # The post-render flow/style gate remains the caller's required review step.
    data.pop("rendered_path", None)
    for project in projects:
        if isinstance(project, dict):
            project.pop("output", None)
            project.pop("audio_master", None)
    if require_flow_pass:
        from flow_check import check_flow
        gate = check_flow(data, root=DEV_ROOT, data_root=storage.data_root)
        if gate.get("status") != "PASS":
            raise ValueError("KLIP_MODAL_EDL_PREFLIGHT_HOLD")

    assets: dict[str, Path] = {}
    path_map: dict[Path, str] = {}
    source_catalog = data.get("sources")
    if not isinstance(source_catalog, list) or not source_catalog:
        raise ValueError("KLIP_MODAL_SOURCE_CATALOG_MISSING")
    sources_by_id = {}
    for source in source_catalog:
        if not isinstance(source, dict) or not source.get("source_id"):
            raise ValueError("KLIP_MODAL_SOURCE_CATALOG_INVALID")
        sources_by_id[str(source["source_id"])] = source
        _rewrite_asset(storage, source, "path", "sha256", "video", assets, path_map)
        transcript = source.get("transcript")
        if not isinstance(transcript, dict):
            raise ValueError("KLIP_MODAL_TRANSCRIPT_BINDING_MISSING")
        _rewrite_asset(storage, transcript, "path", "sha256", "transcript", assets, path_map)
        if transcript.get("source_sha256") != source.get("sha256"):
            raise ValueError("KLIP_MODAL_TRANSCRIPT_SOURCE_MISMATCH")

    for project in projects:
        if not isinstance(project, dict) or not isinstance(project.get("segments"), list):
            raise ValueError("KLIP_MODAL_PROJECT_INVALID")
        project.pop("output", None)
        if isinstance(project.get("long_finish"), dict) and project["long_finish"].get("enabled") is True:
            if project.get("channel") != "klippingsa" or project.get("kind") != "long" or project["long_finish"].get("channel") != "klippingsa":
                raise ValueError("KLIP_MODAL_FINISH_CHANNEL_MISMATCH")
            _rewrite_asset(storage, project["long_finish"], "path", "sha256", "video", assets, path_map)
        if project.get("overlay_ass_path"):
            _rewrite_asset(storage, project, "overlay_ass_path", "overlay_ass_sha256", "overlay", assets, path_map)
        if isinstance(project.get("subject_inset"), dict):
            _rewrite_asset(storage, project["subject_inset"], "path", "sha256", "image", assets, path_map)
        visuals = project.get("visuals")
        if isinstance(visuals, dict) and isinstance(visuals.get("main_inset"), dict):
            _rewrite_asset(storage, visuals["main_inset"], "path", "sha256", "image", assets, path_map)
        for insert in project.get("viral_inserts") or []:
            if isinstance(insert, dict) and insert.get("path"):
                _rewrite_asset(storage, insert, "path", "sha256", "image", assets, path_map)
        for sfx in project.get("viral_sfx") or []:
            if isinstance(sfx, dict) and sfx.get("path"):
                _rewrite_asset(storage, sfx, "path", "sha256", "audio", assets, path_map)
        for key in ("reviewed_camera_plan", "reviewed_source_framing"):
            plan = project.get(key)
            if isinstance(plan, dict):
                _rewrite_evidence(storage, plan.get("visual_evidence"), assets, path_map)
        for segment in project["segments"]:
            if not isinstance(segment, dict):
                raise ValueError("KLIP_MODAL_SEGMENT_INVALID")
            source = sources_by_id.get(str(segment.get("source_id")))
            if source is None or str(segment.get("source_sha256", "")).lower() != str(source.get("sha256", "")).lower():
                raise ValueError("KLIP_MODAL_SEGMENT_SOURCE_BINDING_MISMATCH")
            segment["source_path"] = source["path"]
            if isinstance(segment.get("transcript"), dict):
                segment["transcript"] = source["transcript"]
            if segment.get("narration_path"):
                _rewrite_asset(storage, segment, "narration_path", "narration_sha256", "audio", assets, path_map)
            if segment.get("narration_receipt_path"):
                _rewrite_asset(storage, segment, "narration_receipt_path", "narration_receipt_sha256", "receipt", assets, path_map)
            camera_plan = segment.get("reviewed_camera_plan")
            if isinstance(camera_plan, dict):
                _rewrite_evidence(storage, camera_plan.get("visual_evidence"), assets, path_map)
            layout = segment.get("visual_layout")
            if isinstance(layout, dict) and layout.get("enabled") is True:
                _rewrite_asset(storage, layout, "background_path", "background_sha256", "image", assets, path_map)
                _rewrite_asset(storage, layout, "background_source_frame_path", "background_source_frame_sha256",
                               "image", assets, path_map, required=False)
                _rewrite_evidence(storage, layout.get("visual_evidence"), assets, path_map)
                if isinstance(layout.get("reviewed_advert_mask"), dict):
                    _rewrite_evidence(storage, layout["reviewed_advert_mask"].get("visual_evidence"), assets, path_map)
                supporting = layout.get("supporting_video")
                if isinstance(supporting, dict) and supporting.get("enabled") is True:
                    _rewrite_asset(storage, supporting, "path", "sha256", "video", assets, path_map)
                    _rewrite_evidence(storage, supporting.get("visual_evidence"), assets, path_map)
    if isinstance(data.get("source"), dict):
        primary = sources_by_id.get(str(data["source"].get("source_id") or data.get("primary_source_id") or ""))
        if primary:
            data["source"] = {key: primary[key] for key in
                ("source_id", "path", "sha256", "source_time_offset", "original_url", "transcript") if key in primary}
    # No D: paths or unused research blobs need to enter the worker bundle.
    data.pop("provenance", None)
    data["sources"] = source_catalog
    code: dict[str, bytes] = {}
    for relative in CODE_FILES:
        path = (DEV_ROOT / relative).resolve(strict=True)
        if not path.is_file() or not path.is_relative_to(DEV_ROOT.resolve()):
            raise ValueError("KLIP_MODAL_CODE_ALLOWLIST_INVALID")
        code[relative] = path.read_bytes()
    code["tools/__init__.py"] = b""
    total = sum(path.stat().st_size for path in assets.values()) + sum(len(v) for v in code.values())
    if total > MAX_BUNDLE_BYTES:
        raise ValueError("KLIP_MODAL_INPUT_BUNDLE_TOO_LARGE")
    metadata = {"schema": "klippingsa.modal_bundle.v1", "profile": PROFILE,
        "app_name": APP_NAME, "projects": [p["kind"] for p in projects],
        "source_count": len(source_catalog), "segment_count": sum(len(p["segments"]) for p in projects),
        "edl_sha256": hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
        "code_sha256": {name: hashlib.sha256(value).hexdigest() for name, value in code.items()},
        "asset_sha256": {name: sha256_file(path) for name, path in assets.items()},
        "render": dict(render_config or {}), "resource_policy": resource_policy(),
        "network_enabled": False, "upload_enabled": False, "publish_enabled": False,
        "credentials_included": False}
    bundle_path = Path(bundle_path)
    bundle_path = storage.output(bundle_path)
    if bundle_path.exists():
        raise FileExistsError("KLIP_MODAL_BUNDLE_EXISTS")
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr("bundle.json", json.dumps(metadata, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        archive.writestr("edl.json", json.dumps(data, ensure_ascii=False).encode("utf-8"))
        for name, raw in code.items():
            archive.writestr(_safe_name("code/" + name), raw, compress_type=zipfile.ZIP_DEFLATED)
        for name, source in assets.items():
            archive.write(source, arcname=_safe_name(name), compress_type=zipfile.ZIP_STORED)
    if bundle_path.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("KLIP_MODAL_INPUT_BUNDLE_TOO_LARGE")
    return {**metadata, "bundle_path": str(bundle_path), "bundle_sha256": sha256_file(bundle_path),
            "bundle_bytes": bundle_path.stat().st_size}


def _extract_verified(bundle: Path, workspace: Path) -> dict[str, Any]:
    workspace = workspace.resolve()
    with zipfile.ZipFile(bundle) as archive:
        entries = archive.infolist()
        if len(entries) > 512 or sum(item.file_size for item in entries) > MAX_BUNDLE_BYTES:
            raise ValueError("KLIP_MODAL_ARCHIVE_LIMIT")
        for item in entries:
            name = _safe_name(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("KLIP_MODAL_ARCHIVE_SYMLINK_REJECTED")
            target = (workspace / name).resolve()
            if not target.is_relative_to(workspace):
                raise ValueError("KLIP_MODAL_ARCHIVE_PATH_REJECTED")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
    metadata = json.loads((workspace / "bundle.json").read_text(encoding="utf-8"))
    if metadata.get("schema") != "klippingsa.modal_bundle.v1" or metadata.get("profile") != PROFILE:
        raise ValueError("KLIP_MODAL_BUNDLE_METADATA_INVALID")
    for group in ("code_sha256", "asset_sha256"):
        for relative, expected in metadata.get(group, {}).items():
            path = (workspace / _safe_name(("code/" if group == "code_sha256" else "") + relative)).resolve()
            if not path.is_relative_to(workspace) or not path.is_file() or sha256_file(path) != expected:
                raise ValueError("KLIP_MODAL_BUNDLE_HASH_MISMATCH")
    return metadata


def _modal_bootstrap_files() -> tuple[tuple[Path, str], ...]:
    """Exact source files needed before Modal cloudpickle deserializes the worker."""
    root = DEV_ROOT.resolve(strict=True)
    entries = (
        (root / "tools" / "__init__.py", "/root/tools/__init__.py"),
        (root / "tools" / "klippingsa_modal_render.py", "/root/tools/klippingsa_modal_render.py"),
        (root / "tools" / "klippingsa_remote_storage.py", "/root/tools/klippingsa_remote_storage.py"),
    )
    for local, _remote in entries:
        resolved = local.resolve(strict=True)
        if not resolved.is_file() or not resolved.is_relative_to(root):
            raise ValueError("KLIP_MODAL_BOOTSTRAP_ALLOWLIST_INVALID")
    return entries


def _remote_render(volume_id: str | None, bundle_path: str, job_id: str,
                   work_mount: str = REMOTE_MOUNT, *, require_hd: bool = False) -> dict[str, Any]:
    """Modal worker: hash-check bundle, render only the included long/short EDL."""
    import modal
    import hashlib
    import json
    import os
    import shutil
    import stat
    import sys
    import zipfile
    from pathlib import Path
    from pathlib import PurePosixPath

    max_bundle_bytes = 1536 * 1024 * 1024
    mount = Path(work_mount)

    def safe_name(name: str) -> str:
        value = PurePosixPath(name)
        if value.is_absolute() or not value.parts or any(p in ("", ".", "..") for p in value.parts):
            raise ValueError("KLIP_MODAL_ARCHIVE_PATH_REJECTED")
        return value.as_posix()

    def file_sha(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    for key, value in {"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0"}.items():
        os.environ[key] = value
    workspace = mount / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    bundle = Path(bundle_path)
    if not bundle.is_file() or bundle.stat().st_size > max_bundle_bytes:
        raise ValueError("KLIP_MODAL_BUNDLE_INVALID")
    with zipfile.ZipFile(bundle) as archive:
        items = archive.infolist()
        if len(items) > 512 or sum(item.file_size for item in items) > max_bundle_bytes:
            raise ValueError("KLIP_MODAL_ARCHIVE_LIMIT")
        for item in items:
            name = safe_name(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("KLIP_MODAL_ARCHIVE_SYMLINK_REJECTED")
            target = (workspace / name).resolve()
            if not target.is_relative_to(workspace.resolve()):
                raise ValueError("KLIP_MODAL_ARCHIVE_PATH_REJECTED")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
    metadata = json.loads((workspace / "bundle.json").read_text(encoding="utf-8"))
    if metadata.get("schema") != "klippingsa.modal_bundle.v1" or metadata.get("profile") != "klipza5":
        raise ValueError("KLIP_MODAL_BUNDLE_METADATA_INVALID")
    for group in ("code_sha256", "asset_sha256"):
        for relative, expected in metadata.get(group, {}).items():
            prefix = "code/" if group == "code_sha256" else ""
            path = (workspace / safe_name(prefix + relative)).resolve()
            if not path.is_relative_to(workspace.resolve()) or not path.is_file() or file_sha(path) != expected:
                raise ValueError("KLIP_MODAL_BUNDLE_HASH_MISMATCH")
    code_root = workspace / "code"
    sys.path.insert(0, str(code_root))
    # The bootstrap loads tools before the bundle is unpacked. Allow its
    # validated companion modules to be imported from this job's code too.
    import tools as bundled_tools
    bundled_tools.__path__.insert(0, str(code_root / "tools"))
    os.chdir(workspace)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(workspace / "temp")
    (workspace / "temp").mkdir(exist_ok=True)
    from tools.klippingsa_remote_storage import RemoteStorage
    import klippingsa_story_paths as paths
    import klippingsa_story_first as engine
    import klippingsa_story_visuals as visuals
    paths.Storage = RemoteStorage
    paths.resolve_allowed = lambda root, value, allow_code_refs=False: RemoteStorage(
        root, sandbox_root=mount).input(value, allow_code_refs=allow_code_refs)
    visuals.Storage = RemoteStorage
    edl = json.loads((workspace / "edl.json").read_text(encoding="utf-8"))
    if require_hd:
        from style_fingerprint import probe_media
        for source in edl["sources"]:
            probe = probe_media(workspace / safe_name(source["path"]))
            if min(probe["width"], probe["height"]) < 720:
                raise ValueError("KLIP_MODAL_SOURCE_BELOW_720P")
    run_dir = workspace / "render"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(exist_ok=False)
    config = {"render": metadata.get("render") or {}}
    results = []
    for index, project in enumerate(edl["projects"]):
        if project.get("overlay_ass_path"):
            project["overlay_ass_path"] = str((workspace / project["overlay_ass_path"]).resolve())
        source_path = workspace / project["segments"][0]["source_path"]
        project_dir = run_dir / str(index)
        project_dir.mkdir()
        rendered = engine._render(project, source_path, workspace, project_dir, config, code_root=workspace)
        if rendered.get("status") != "PASS" or not rendered.get("path"):
            raise RuntimeError("KLIP_MODAL_RENDER_RESULT_HOLD")
        if require_hd:
            probe = probe_media(rendered["path"])
            if min(probe["width"], probe["height"]) < 720:
                raise ValueError("KLIP_MODAL_OUTPUT_BELOW_720P")
        results.append({"kind": project["kind"], "path": rendered["path"], "sha256": rendered["sha256"],
            "bytes": rendered["bytes"], "audio_master": rendered.get("audio_master"),
            "decode_returncode": rendered.get("decode_returncode"),
            "probe": rendered.get("probe"), "visual_filter": rendered.get("visual_filter"),
            "concat_manifest_sha256": rendered.get("concat_manifest_sha256"),
            "segment_renders": [{k: v for k, v in item.items() if k != "ffmpeg_argv"}
                                for item in rendered.get("segment_renders", [])]})
    outdir = workspace / "results"
    if outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir()
    payload = {"status": "PASS", "profile": "klipza5", "job_id": job_id,
        "network_enabled": False, "uploader_called": False, "publisher_called": False,
        "bundle_edl_sha256": metadata["edl_sha256"], "rendered": []}
    short_number = 0
    for result in results:
        kind = result["kind"]
        if kind == "short":
            short_number += 1
        name = "short_2" if kind == "short" and short_number == 2 else kind
        target = outdir / f"{name}.mp4"
        shutil.copy2(result["path"], target)
        payload["rendered"].append({**result, "path": target.name, "sha256": file_sha(target)})
    result_json = outdir / "receipt.json"
    result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    out_bundle = mount / "output.zip"
    with zipfile.ZipFile(out_bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.write(result_json, "receipt.json")
        for item in payload["rendered"]:
            archive.write(outdir / item["path"], safe_name(item["path"]), compress_type=zipfile.ZIP_STORED)
    if volume_id is not None:
        modal.Volume.from_id(volume_id).commit()
    return {"status": "PASS", "job_id": job_id, "bundle_edl_sha256": metadata["edl_sha256"],
        "output_bytes": out_bundle.stat().st_size, "output_sha256": file_sha(out_bundle),
        "rendered": [{k: v for k, v in item.items() if k != "path"} for item in payload["rendered"]]}


def render_daily_bundle(bundle: Path, job: str, results: Path, *, expected_formats: list[str]) -> dict[str, str]:
    """Run in a clean worker process and persist only a hash-verified output."""
    scratch = Path(REMOTE_MOUNT)
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temporary:
        worker = subprocess.run([sys.executable, "-B", "-c",
            "import json,sys; from tools.klippingsa_modal_render import _remote_render; "
            "print(json.dumps(_remote_render(None, *sys.argv[1:], require_hd=True)))",
            str(bundle), job, temporary], cwd="/root", capture_output=True, text=True, timeout=870)
        if worker.returncode or not worker.stdout.strip():
            raise RuntimeError(worker.stderr[-900:])
        rendered = json.loads(worker.stdout.splitlines()[-1])
        if sorted(item["kind"] for item in rendered["rendered"]) != expected_formats:
            raise ValueError("KLIP_MODAL_RENDER_FORMAT_MISMATCH")
        candidate = Path(temporary) / "output.zip"
        if candidate.stat().st_size > MAX_BUNDLE_BYTES:
            raise ValueError("Output exceeds cloud storage budget")
        staged = results / (job + ".part")
        try:
            shutil.copyfile(candidate, staged)
            if sha256_file(staged) != rendered["output_sha256"]:
                raise ValueError("Persisted output hash does not match render")
            output = results / f"{job}.zip"
            staged.replace(output)
        finally:
            staged.unlink(missing_ok=True)
        return {"result": output.name, "sha256": rendered["output_sha256"]}


def _validate_modal_bundle(bundle: Path) -> dict[str, Any]:
    with zipfile.ZipFile(bundle) as archive:
        metadata = json.loads(archive.read("bundle.json"))
    if (metadata.get("profile") != PROFILE or metadata.get("network_enabled") is not False
            or metadata.get("upload_enabled") is not False or metadata.get("publish_enabled") is not False
            or metadata.get("credentials_included") is not False):
        raise ValueError("KLIP_MODAL_BUNDLE_NOT_ISOLATED")
    return metadata


def offline_worker_smoke(bundle_path: Path | str, scratch_path: Path | str, *,
                         exercise_visual_graphs: bool = True) -> dict[str, Any]:
    """Extract and import exactly as the worker would, without importing Modal or rendering."""
    from klippingsa_story_paths import Storage
    storage = Storage(DEV_ROOT)
    bundle = storage.input(bundle_path)
    scratch = storage.output(scratch_path)
    if scratch.exists():
        raise FileExistsError("KLIP_MODAL_SMOKE_SCRATCH_EXISTS")
    workspace = scratch / "workspace"
    workspace.mkdir(parents=True)
    metadata = _extract_verified(bundle, workspace)
    code_root = workspace / "code"
    smoke_code = r'''import hashlib,json,sys,os
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "code"))
from tools.klippingsa_remote_storage import RemoteStorage
import klippingsa_story_paths as paths
paths.resolve_allowed=lambda root,value,allow_code_refs=False:RemoteStorage(root,sandbox_root=Path(root).resolve().parent).input(value,allow_code_refs=allow_code_refs)
import klippingsa_story_first,klippingsa_story_visuals,style_fingerprint,audio_mastering
root=Path.cwd().resolve()
class ScratchStorage(RemoteStorage):
 def __init__(self,root=root,data_root=None,**kwargs):
  super().__init__(root,data_root,sandbox_root=Path(root).resolve().parent)
paths.Storage=ScratchStorage
klippingsa_story_visuals.Storage=ScratchStorage
store=RemoteStorage(root,sandbox_root=root.parent)
edl=json.loads((root/"edl.json").read_text(encoding="utf-8"))
render_config=json.loads((root/"bundle.json").read_text(encoding="utf-8")).get("render",{})
checked=[]
graphs=[]
camera_graphs=[]
def check(record,pathkey,hashkey):
 p=store.input(record[pathkey]); expected=record.get(hashkey)
 if not p.is_file(): raise RuntimeError("REMOTE_SMOKE_FILE_MISSING")
 h=hashlib.sha256(p.read_bytes()).hexdigest()
 if expected and h != expected: raise RuntimeError("REMOTE_SMOKE_HASH_MISMATCH")
 checked.append(p.relative_to(root).as_posix())
for source in edl.get("sources",[]):
 check(source,"path","sha256"); check(source["transcript"],"path","sha256")
for project in edl.get("projects",[]):
 if (project.get("long_finish") or {}).get("enabled") is True:
  check(project["long_finish"],"path","sha256")
  from klippingsa_entertainment import checked_finish
  checked_finish(project,root=root,data_root=root)
 if project.get("overlay_ass_path"):
  p=store.input(project["overlay_ass_path"])
  if not p.is_file(): raise RuntimeError("REMOTE_SMOKE_OVERLAY_MISSING")
  checked.append(p.relative_to(root).as_posix())
 for key in ("subject_inset",):
  if isinstance(project.get(key),dict): check(project[key],"path","sha256")
 plan=project.get("reviewed_camera_plan") or project.get("reviewed_source_framing") or {}
 if isinstance(plan.get("visual_evidence"),dict): check(plan["visual_evidence"],"path","sha256")
 for seg in project.get("segments",[]):
  check(seg,"source_path","source_sha256")
  if seg.get("transcript"): check(seg["transcript"],"path","sha256")
  camera_plan=seg.get("reviewed_camera_plan") or {}
  if isinstance(camera_plan.get("visual_evidence"),dict): check(camera_plan["visual_evidence"],"path","sha256")
  for pk,hk in (("narration_path","narration_sha256"),("narration_receipt_path","narration_receipt_sha256")):
   if seg.get(pk): check(seg,pk,hk)
  layout=seg.get("visual_layout") or {}
  if layout.get("enabled"):
   check(layout,"background_path","background_sha256")
   if layout.get("background_source_frame_path"): check(layout,"background_source_frame_path","background_source_frame_sha256")
  if os.environ.get("KLIP_MODAL_SMOKE_VISUALS")=="1" and project.get("kind")=="long":
   probe=style_fingerprint.probe_media(store.input(seg["source_path"]))
   camera_plan=seg.get("reviewed_camera_plan") or {}
   if camera_plan.get("enabled") is True:
    camera_project={"kind":"short","reviewed_camera_plan":camera_plan}
    camera=klippingsa_story_visuals.build_visual_filter(camera_project,width=1280,height=720,
     source_sha256=seg["source_sha256"],root=root,data_root=root,
     source_start=float(seg.get("render_source_start",seg["source_start"])),
     source_end=float(seg.get("render_source_end",seg["source_end"])),
     media_dimensions=(probe.get("width"),probe.get("height")))
    if camera.get("status")!="PASS": raise RuntimeError("REMOTE_SMOKE_SEGMENT_CAMERA_HELD")
    camera_graphs.append({"segment_id":seg.get("id"),"geometry":camera["geometry"],
     "output_label":camera["output_label"]})
   result=klippingsa_story_visuals.build_segment_visual_filter(seg,width=int(render_config.get("long_width",1280)),height=int(render_config.get("long_height",720)),
    source_sha256=seg["source_sha256"],root=root,data_root=root,
    media_dimensions=(probe.get("width"),probe.get("height")))
   if result.get("status")!="PASS": raise RuntimeError("REMOTE_SMOKE_SEGMENT_VISUAL_HELD:"+str(seg.get("id"))+":"+str(result.get("issues")))
   graphs.append(result["geometry"])
 if os.environ.get("KLIP_MODAL_SMOKE_VISUALS")=="1" and project.get("kind")=="short":
  plan=project.get("reviewed_camera_plan") or project.get("reviewed_source_framing") or {}
  if plan.get("enabled") is True:
   seg=project["segments"][0];probe=style_fingerprint.probe_media(store.input(seg["source_path"]))
   result=klippingsa_story_visuals.build_visual_filter(project,width=int(render_config.get("short_width",720)),height=int(render_config.get("short_height",1280)),
    source_sha256=seg["source_sha256"],root=root,data_root=root,
    source_start=float(seg.get("render_source_start",seg["source_start"])),
    source_end=float(seg.get("render_source_end",seg["source_end"])),
    media_dimensions=(probe.get("width"),probe.get("height")))
   if result.get("status")!="PASS": raise RuntimeError("REMOTE_SMOKE_CAMERA_VISUAL_HELD")
   graphs.append(result["geometry"])
print(json.dumps({"status":"PASS","projects":len(edl.get("projects",[])),"checked_files":len(checked),
 "checked_paths":checked,
 "visual_graphs":len(graphs),"long_camera_graphs":camera_graphs,
 "modules":["klippingsa_story_first","klippingsa_story_visuals","style_fingerprint","audio_mastering","edit_compiler"]}))
'''
    env = dict(os.environ)
    env.update({"PYTHONPATH": str(code_root), "PYTHONDONTWRITEBYTECODE": "1",
        "SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1"})
    if exercise_visual_graphs:
        env["KLIP_MODAL_SMOKE_VISUALS"] = "1"
    proc = subprocess.run([sys.executable, "-B", "-c", smoke_code], cwd=workspace,
        env=env, capture_output=True, text=True, timeout=60)
    if proc.returncode:
        raise RuntimeError("KLIP_MODAL_OFFLINE_WORKER_SMOKE_FAILED:" + (proc.stderr or "")[-500:])
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    if result.get("status") != "PASS":
        raise RuntimeError("KLIP_MODAL_OFFLINE_WORKER_SMOKE_INVALID")
    return {**result, "bundle_sha256": sha256_file(bundle),
        "workspace": str(workspace), "network_used": False, "modal_imported": False}


_SUPPORTED_MODAL_PROJECT_SETS = (["short"], ["long"], ["long", "short"], ["long", "short", "short"])


def _expected_render_files(projects: list[str]) -> list[tuple[str, str]]:
    """Return the worker filenames in the same order as the validated projects."""
    counts: dict[str, int] = {}
    expected = []
    for kind in projects:
        counts[kind] = counts.get(kind, 0) + 1
        stem = f"{kind}_2" if kind == "short" and counts[kind] == 2 else kind
        expected.append((kind, f"{stem}.mp4"))
    return expected


def _validate_modal_readback(archive: zipfile.ZipFile, metadata: dict[str, Any],
                             remote_result: dict[str, Any]) -> list[tuple[dict[str, Any], str, bytes]]:
    """Validate exact output identity, names, counts, and hashes before extraction."""
    projects = metadata.get("projects")
    if not isinstance(projects, list) or sorted(projects) not in _SUPPORTED_MODAL_PROJECT_SETS:
        raise RuntimeError("KLIP_MODAL_PROJECTS_INVALID")
    expected = _expected_render_files(projects)
    expected_names = {"receipt.json", *(name for _, name in expected)}
    names = archive.namelist()
    if len(names) != len(set(names)) or set(names) != expected_names:
        raise RuntimeError("KLIP_MODAL_OUTPUT_FILES_MISMATCH")

    expected_kinds = [kind for kind, _ in expected]
    remote_rows = remote_result.get("rendered")
    if (not isinstance(remote_rows, list) or len(remote_rows) != len(expected)
            or any(not isinstance(row, dict) for row in remote_rows)
            or [row.get("kind") for row in remote_rows] != expected_kinds):
        raise RuntimeError("KLIP_MODAL_OUTPUT_RENDERED_MISMATCH")
    try:
        receipt = json.loads(archive.read("receipt.json"))
    except (ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise RuntimeError("KLIP_MODAL_OUTPUT_RECEIPT_INVALID") from exc
    if (not isinstance(receipt, dict) or receipt.get("status") != "PASS"
            or receipt.get("bundle_edl_sha256") != metadata.get("edl_sha256")):
        raise RuntimeError("KLIP_MODAL_OUTPUT_RECEIPT_INVALID")
    rows = receipt.get("rendered")
    if (not isinstance(rows, list) or len(rows) != len(expected)
            or any(not isinstance(row, dict) for row in rows)
            or [row.get("kind") for row in rows] != expected_kinds):
        raise RuntimeError("KLIP_MODAL_OUTPUT_RENDERED_MISMATCH")

    validated = []
    for (kind, name), item, remote_item in zip(expected, rows, remote_rows, strict=True):
        if item.get("path") != name or remote_item.get("sha256") != item.get("sha256"):
            raise RuntimeError("KLIP_MODAL_OUTPUT_RENDERED_MISMATCH")
        raw = archive.read(name)
        if not isinstance(item.get("sha256"), str) or hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise RuntimeError("KLIP_MODAL_OUTPUT_MEDIA_HASH_MISMATCH")
        validated.append((item, name, raw))
    return validated


def _invoke_modal_in_isolated_process(bundle_path: Path | str, output_dir: Path | str, *,
                                      billing_snapshot: dict[str, Any]) -> dict[str, Any]:
    """Execute the Modal render SDK call inside an uncontaminated Python process."""
    budget = _fresh_budget_snapshot(billing_snapshot)
    from klippingsa_provider_admission import admit
    admission = admit(channel="klippingsa", provider="modal", snapshot=billing_snapshot,
                      seconds=MODAL_TIMEOUT_SECONDS, cpu=MODAL_CPU,
                      memory_gib=MODAL_MEMORY_MIB / 1024)
    budget["channel_admission"] = admission
    from klippingsa_story_paths import Storage
    storage = Storage(DEV_ROOT)
    bundle = storage.input(bundle_path)
    if not bundle.is_file():
        raise FileNotFoundError("KLIP_MODAL_BUNDLE_NOT_FOUND")
    metadata = _validate_modal_bundle(bundle)
    if sorted(metadata["projects"]) not in _SUPPORTED_MODAL_PROJECT_SETS:
        raise RuntimeError("Use the dedicated KlippingSA Modal daily queue for unsupported output sets")
    if metadata["resource_policy"] != resource_policy():
        raise RuntimeError("KLIP_MODAL_RESOURCE_POLICY_MISMATCH")
    from tools.klippingsa_modal_profile import profile_environment, status as profile_status
    storage, config_path, profile_env = profile_environment()
    expected = _expected_workspace()
    verified_profile = profile_status(verify=True)
    if verified_profile.get("status") != "PASS" or verified_profile.get("workspace") != expected:
        raise RuntimeError("KLIP_MODAL_KLIPZA5_PROFILE_NOT_VERIFIED")
    previous = {key: os.environ.get(key) for key in (
        "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_CONFIG_PATH", "MODAL_PROFILE")}
    try:
        for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"):
            os.environ.pop(key, None)
        os.environ.update({k: v for k, v in profile_env.items() if k.startswith("MODAL_")})
        os.environ.update({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
            "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
            "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"})
        import modal
        if (getattr(modal.config, "_profile", None) != PROFILE
                or Path(str(modal.config.user_config_path)).resolve() != Path(config_path).resolve()):
            raise RuntimeError("KLIP_MODAL_PROFILE_ISOLATION_VIOLATION")
        image = modal.Image.debian_slim(python_version="3.11").apt_install("ffmpeg", "fonts-dejavu-core").pip_install("pillow")
        for local_file, remote_file in _modal_bootstrap_files():
            image = image.add_local_file(str(local_file), remote_path=remote_file, copy=True)
        app = modal.App(APP_NAME, include_source=False)
        remote = app.function(image=image, cpu=(MODAL_CPU, MODAL_CPU),
            memory=(MODAL_MEMORY_MIB, MODAL_MEMORY_MIB),
            timeout=MODAL_TIMEOUT_SECONDS, retries=MODAL_RETRIES,
            max_containers=MODAL_MAX_CONTAINERS, scaledown_window=MODAL_SCALEDOWN_SECONDS,
            block_network=True, include_source=False, serialized=True)(_remote_render)
        output_dir = storage.output(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix="klip_modal_readback_", dir=storage.temp_dir) as temp_name:
            with app.run():
                with modal.Volume.ephemeral() as volume:
                    with volume.batch_upload() as batch:
                        batch.put_file(str(bundle), "input.zip")
                    call = remote.with_options(volumes={REMOTE_MOUNT: volume}).spawn(
                        volume.object_id, f"{REMOTE_MOUNT}/input.zip", job_id)
                    try:
                        remote_result = call.get(timeout=MODAL_TIMEOUT_SECONDS + 30)
                    except TimeoutError as exc:
                        try:
                            call.cancel(terminate_containers=True)
                        except Exception:
                            pass
                        raise RuntimeError("KLIP_MODAL_WORKER_TIMEOUT") from exc
                    if not isinstance(remote_result, dict) or remote_result.get("status") != "PASS":
                        raise RuntimeError("KLIP_MODAL_REMOTE_RESULT_HOLD")
                    if remote_result.get("bundle_edl_sha256") != metadata["edl_sha256"]:
                        raise RuntimeError("KLIP_MODAL_OUTPUT_RECEIPT_INVALID")
                    readback = Path(temp_name) / "output.zip"
                    total = 0
                    with readback.open("wb") as handle:
                        for chunk in volume.read_file("output.zip"):
                            total += len(chunk)
                            if total > MAX_BUNDLE_BYTES:
                                raise RuntimeError("KLIP_MODAL_OUTPUT_LIMIT")
                            handle.write(chunk)
                    if total != remote_result.get("output_bytes") or sha256_file(readback) != remote_result.get("output_sha256"):
                        raise RuntimeError("KLIP_MODAL_OUTPUT_HASH_MISMATCH")
                    target_dir = output_dir / job_id
                    target_dir.mkdir(parents=True, exist_ok=False)
                    with zipfile.ZipFile(readback) as archive:
                        validated_rows = _validate_modal_readback(archive, metadata, remote_result)
                        rendered_rows = []
                        for item, name, raw in validated_rows:
                            target = target_dir / name
                            with target.open("xb") as dst:
                                dst.write(raw)
                            from style_fingerprint import probe_media
                            probe = probe_media(target)
                            rendered_rows.append({**item, "status": "PASS", "backend": "modal",
                                "path": str(target), "probe": probe, "bytes": target.stat().st_size})
                        with archive.open("receipt.json") as src, (target_dir / "receipt.json").open("xb") as dst:
                            shutil.copyfileobj(src, dst, 1024 * 1024)
        return {"status": "PASS", "backend": "modal", "workspace": expected,
            "job_id": job_id, "output_dir": str(target_dir), "billing_preflight": budget,
            "resource_policy": resource_policy(), "spend_cap_enforced": False,
            "rendered": rendered_rows}
    except Exception as exc:
        modal_exception = getattr(sys.modules.get("modal"), "exception", None)
        modal_error = getattr(modal_exception, "Error", ())
        if modal_error and isinstance(exc, modal_error):
            log_dir = storage.data_root / "reports"
            log_dir.mkdir(parents=True, exist_ok=True)
            failure_id = uuid.uuid4().hex
            failure_path = log_dir / f"klippingsa_modal_failure_{failure_id}.json"
            failure_path.write_text(json.dumps({
                "status": "HOLD", "failure_id": failure_id,
                "error_type": type(exc).__name__, "error": str(exc)[:2000],
                "workspace": expected, "app_name": APP_NAME,
                "retry_count": 0, "network_enabled": False,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            raise RuntimeError("KLIP_MODAL_SDK_FAILURE:" + type(exc).__name__) from exc
        raise
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def invoke_modal(bundle_path: Path | str, output_dir: Path | str, *,
                 billing_snapshot: dict[str, Any], explicit_invoke: bool = False) -> dict[str, Any]:
    """Invoke one private render in an isolated child process pinned to klipza5."""
    if not explicit_invoke or not (os.environ.get("SA_BOT_KLIPPINGSA_MODAL_INVOKE") == "1"
                                    or os.environ.get("SA_BOT_KLIPPINGSA_MODAL_RENDER") == "1"):
        raise RuntimeError("KLIP_MODAL_EXPLICIT_INVOKE_REQUIRED")
    _fresh_budget_snapshot(billing_snapshot)
    from klippingsa_provider_admission import admit
    admit(channel="klippingsa", provider="modal", snapshot=billing_snapshot,
          seconds=MODAL_TIMEOUT_SECONDS, cpu=MODAL_CPU,
          memory_gib=MODAL_MEMORY_MIB / 1024)
    from klippingsa_story_paths import Storage
    storage = Storage(DEV_ROOT)
    bundle = storage.input(bundle_path)
    if not bundle.is_file():
        raise FileNotFoundError("KLIP_MODAL_BUNDLE_NOT_FOUND")
    metadata = _validate_modal_bundle(bundle)
    if sorted(metadata["projects"]) not in _SUPPORTED_MODAL_PROJECT_SETS:
        raise RuntimeError("Use the dedicated KlippingSA Modal daily queue for unsupported output sets")
    if metadata["resource_policy"] != resource_policy():
        raise RuntimeError("KLIP_MODAL_RESOURCE_POLICY_MISMATCH")
    from tools.klippingsa_modal_profile import profile_environment, status as profile_status
    storage, _config_path, profile_env = profile_environment()
    expected = _expected_workspace()
    verified_profile = profile_status(verify=True)
    if verified_profile.get("status") != "PASS" or verified_profile.get("workspace") != expected:
        raise RuntimeError("KLIP_MODAL_KLIPZA5_PROFILE_NOT_VERIFIED")
    child_env = dict(profile_env)
    child_env["SA_BOT_KLIPPINGSA_MODAL_INVOKE"] = "1"
    child_env["SA_BOT_KLIPPINGSA_MODAL_RENDER"] = "1"
    resolved_out = storage.output(output_dir)
    with tempfile.TemporaryDirectory(prefix="klip_modal_snap_", dir=storage.temp_dir) as tmp_dir:
        snap_path = Path(tmp_dir) / "billing.json"
        snap_path.write_text(json.dumps(billing_snapshot, ensure_ascii=False), encoding="utf-8")
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()),
               "--invoke-worker", "--bundle", str(bundle),
               "--output-dir", str(resolved_out), "--billing-snapshot", str(snap_path)]
        try:
            completed = subprocess.run(cmd, cwd=str(DEV_ROOT), env=child_env,
                                       capture_output=True, text=True,
                                       timeout=MODAL_TIMEOUT_SECONDS + 180)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("KLIP_MODAL_WORKER_TIMEOUT") from exc
    if completed.returncode != 0:
        last_line = completed.stdout.strip().splitlines()[-1] if completed.stdout.strip() else ""
        try:
            err_payload = json.loads(last_line)
        except (ValueError, json.JSONDecodeError):
            err_payload = None
        if isinstance(err_payload, dict) and err_payload.get("error"):
            raise RuntimeError(str(err_payload["error"]))
        raise RuntimeError("KLIP_MODAL_WORKER_PROCESS_FAILED:" + (completed.stderr or "")[-500:])
    try:
        result = json.loads(completed.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError("KLIP_MODAL_WORKER_RESULT_INVALID") from exc
    if not isinstance(result, dict) or result.get("status") != "PASS":
        raise RuntimeError("KLIP_MODAL_REMOTE_RESULT_HOLD")
    return result


if __name__ == "__main__":
    import argparse
    if str(DEV_ROOT) not in sys.path:
        sys.path.insert(0, str(DEV_ROOT))
    parser = argparse.ArgumentParser()
    parser.add_argument("--invoke-worker", action="store_true")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--billing-snapshot", required=True)
    args = parser.parse_args()
    if args.invoke_worker:
        try:
            snapshot_data = json.loads(Path(args.billing_snapshot).read_text(encoding="utf-8"))
            res = _invoke_modal_in_isolated_process(args.bundle, args.output_dir, billing_snapshot=snapshot_data)
            print(json.dumps(res, ensure_ascii=False, allow_nan=False))
        except Exception as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            raise SystemExit(2)
