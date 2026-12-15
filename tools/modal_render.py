"""Bounded, private Modal CPU offload for the existing broadcast compositor.

Only the supplied EDL, its exact source/narration assets, and the two compositor
modules are staged. No credentials, project tree, upload, or publish path is sent.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import tempfile
import zipfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MAX_BUNDLE_BYTES = 1024 * 1024 * 1024
MAX_EDL_CLIPS = 240
MAX_DOCUMENT_ASSET_BYTES = 25 * 1024 * 1024
REMOTE_MOUNT = "/mnt/sa_viral_modal_job"
REMOTE_INPUT = f"{REMOTE_MOUNT}/input.zip"
REMOTE_OUTPUT = f"{REMOTE_MOUNT}/output.zip"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_name(name: str) -> str:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("MODAL_ARCHIVE_PATH_REJECTED")
    return path.as_posix()


def _zip_write_bytes(archive: zipfile.ZipFile, name: str, value: bytes) -> None:
    archive.writestr(_safe_archive_name(name), value, compress_type=zipfile.ZIP_DEFLATED)


def _build_input_bundle(root: Path, edl: dict[str, Any], channel: str,
                        aspect_ratio: str, encoder: str, output_path: Path,
                        bundle_path: Path) -> dict[str, Any]:
    root = Path(root).resolve(strict=True)
    if channel not in {"klippingsa", "paper_trail", "cold_joburg"}:
        raise ValueError("MODAL_RENDER_CHANNEL_UNSUPPORTED")
    if aspect_ratio not in {"16:9", "9:16"}:
        raise ValueError("MODAL_RENDER_ASPECT_RATIO_UNSUPPORTED")
    if encoder != "libx264":
        raise ValueError("MODAL_RENDER_CPU_ENCODER_REQUIRED")

    import tools.broadcast_compositor as compositor

    if compositor.verify_edl(edl).get("status") != "PASS":
        raise ValueError("MODAL_RENDER_EDL_REJECTED")
    clips = edl.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= MAX_EDL_CLIPS:
        raise ValueError("MODAL_RENDER_EDL_SEGMENT_LIMIT")

    normalized = json.loads(json.dumps(edl, ensure_ascii=False))
    archive_entries: dict[str, Path] = {}
    asset_map: dict[Path, str] = {}
    source_total = 0

    def stage_asset(raw_path: str, kind: str) -> str:
        nonlocal source_total
        source = Path(raw_path).resolve(strict=True)
        try:
            source.relative_to(root)
        except ValueError as exc:
            raise ValueError("MODAL_RENDER_ASSET_OUTSIDE_WORKSPACE") from exc
        if not source.is_file():
            raise ValueError("MODAL_RENDER_ASSET_NOT_FILE")
        suffix = source.suffix.lower()
        valid = {
            "video": {".mp4", ".mov", ".mkv", ".webm"},
            "audio": {".wav"},
            "image": {".png", ".jpg", ".jpeg"},
        }.get(kind)
        if valid is None:
            raise ValueError("MODAL_RENDER_ASSET_KIND_REJECTED")
        if suffix not in valid:
            raise ValueError("MODAL_RENDER_ASSET_EXTENSION_REJECTED")
        if kind == "image" and source.stat().st_size > MAX_DOCUMENT_ASSET_BYTES:
            raise ValueError("MODAL_RENDER_DOCUMENT_ASSET_TOO_LARGE")
        existing = asset_map.get(source)
        if existing:
            return existing
        digest = sha256_file(source)
        relative = f"assets/{digest}{suffix}"
        archive_entries[relative] = source
        asset_map[source] = relative
        source_total += source.stat().st_size
        if source_total > MAX_BUNDLE_BYTES:
            raise ValueError("MODAL_RENDER_INPUT_BUNDLE_TOO_LARGE")
        return relative

    for clip in normalized["clips"]:
        clip["source"] = stage_asset(str(clip["source"]), "video")
        if clip.get("audio_mode", "NARRATION") == "NARRATION":
            clip["narration_wav"] = stage_asset(str(clip.get("narration_wav") or ""), "audio")
        document_asset = clip.get("document_asset")
        if document_asset is not None:
            if not isinstance(document_asset, str) or not document_asset.strip():
                raise ValueError("MODAL_RENDER_DOCUMENT_ASSET_INVALID")
            expected_sha = str(clip.get("document_asset_sha256") or "").lower()
            asset_path = Path(document_asset)
            if not asset_path.is_absolute():
                asset_path = root / asset_path
            asset_path = asset_path.resolve(strict=True)
            try:
                asset_path.relative_to(root)
            except ValueError as exc:
                raise ValueError("MODAL_RENDER_ASSET_OUTSIDE_WORKSPACE") from exc
            if len(expected_sha) != 64 or sha256_file(asset_path) != expected_sha:
                raise ValueError("MODAL_RENDER_DOCUMENT_ASSET_HASH_MISMATCH")
            clip["document_asset"] = stage_asset(str(asset_path), "image")

    module_bytes = {
        "tools/broadcast_compositor.py": (ROOT / "tools" / "broadcast_compositor.py").read_bytes(),
        "tools/audio_master.py": (ROOT / "tools" / "audio_master.py").read_bytes(),
        "tools/__init__.py": b"",
    }
    metadata = {
        "schema": 1,
        "channel": channel,
        "aspect_ratio": aspect_ratio,
        "encoder": encoder,
        "output_name": Path(output_path).name,
        "edl_sha256": hashlib.sha256(json.dumps(normalized, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
        "code_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in module_bytes.items()},
        "asset_sha256": {name: sha256_file(path) for name, path in archive_entries.items()},
    }
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        _zip_write_bytes(archive, "manifest.json", json.dumps(metadata, sort_keys=True).encode("utf-8"))
        _zip_write_bytes(archive, "edl.json", json.dumps(normalized, ensure_ascii=False).encode("utf-8"))
        for name, data in module_bytes.items():
            _zip_write_bytes(archive, name, data)
        for name, source in archive_entries.items():
            archive.write(source, arcname=_safe_archive_name(name), compress_type=zipfile.ZIP_STORED)
    if bundle_path.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("MODAL_RENDER_INPUT_BUNDLE_TOO_LARGE")
    return metadata


def _safe_extract(bundle: Path, destination: Path) -> None:
    destination = Path(destination).resolve()
    with zipfile.ZipFile(bundle) as archive:
        entries = archive.infolist()
        if len(entries) > 1024 or sum(item.file_size for item in entries) > MAX_BUNDLE_BYTES:
            raise ValueError("MODAL_ARCHIVE_UNCOMPRESSED_LIMIT")
        for item in entries:
            name = _safe_archive_name(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("MODAL_ARCHIVE_SYMLINK_REJECTED")
            target = (destination / name).resolve()
            try:
                target.relative_to(destination)
            except ValueError as exc:
                raise ValueError("MODAL_ARCHIVE_PATH_REJECTED") from exc
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)


def _verify_input_bundle(bundle: Path, root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    extracted = Path(root)
    _safe_extract(bundle, extracted)
    metadata = json.loads((extracted / "manifest.json").read_text(encoding="utf-8"))
    if metadata.get("schema") != 1:
        raise ValueError("MODAL_RENDER_INPUT_SCHEMA_INVALID")
    edl = json.loads((extracted / "edl.json").read_text(encoding="utf-8"))
    actual_edl_sha = hashlib.sha256(json.dumps(edl, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    if actual_edl_sha != metadata.get("edl_sha256"):
        raise ValueError("MODAL_RENDER_EDL_HASH_MISMATCH")
    for relative, expected in metadata.get("code_sha256", {}).items():
        path = (extracted / _safe_archive_name(relative)).resolve()
        if not path.is_relative_to(extracted) or sha256_file(path) != expected:
            raise ValueError("MODAL_RENDER_CODE_HASH_MISMATCH")
    for relative, expected in metadata.get("asset_sha256", {}).items():
        path = (extracted / _safe_archive_name(relative)).resolve()
        if not path.is_relative_to(extracted) or sha256_file(path) != expected:
            raise ValueError("MODAL_RENDER_ASSET_HASH_MISMATCH")
    return metadata, edl


def _write_output_bundle(render_dir: Path, result_path: Path, receipt: dict[str, Any],
                         metadata: dict[str, Any], bundle_path: Path) -> dict[str, Any]:
    receipt = dict(receipt)
    output_file = Path(receipt.get("path", result_path)).resolve(strict=True)
    if output_file != result_path.resolve(strict=True):
        raise ValueError("MODAL_RENDER_OUTPUT_PATH_MISMATCH")
    manifest: dict[str, Any] = {
        "schema": 1,
        "input_edl_sha256": metadata["edl_sha256"],
        "broadcast_receipt": receipt,
        "files": {},
    }
    paths = [output_file, output_file.with_suffix(".broadcast.json"),
             output_file.with_name(output_file.stem + "_mastered_tmp.audio_master.json")]
    paths.extend(p for p in render_dir.rglob("*") if p.is_file() and
                 (p.suffix.lower() in {".mp4", ".sig", ".png"} or p.name == "concat.txt"))
    unique: dict[str, Path] = {}
    for path in paths:
        if path.is_file():
            relative = "artifacts/" + path.relative_to(render_dir.parent).as_posix()
            unique[relative] = path
    total = 0
    for relative, path in unique.items():
        total += path.stat().st_size
        if total > MAX_BUNDLE_BYTES:
            raise ValueError("MODAL_RENDER_OUTPUT_BUNDLE_TOO_LARGE")
        manifest["files"][relative] = {"sha256": sha256_file(path), "size": path.stat().st_size}
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        _zip_write_bytes(archive, "manifest.json", json.dumps(manifest, sort_keys=True).encode("utf-8"))
        for relative, path in unique.items():
            archive.write(path, arcname=_safe_archive_name(relative), compress_type=zipfile.ZIP_STORED)
    if bundle_path.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("MODAL_RENDER_OUTPUT_BUNDLE_TOO_LARGE")
    return {"size": bundle_path.stat().st_size, "sha256": sha256_file(bundle_path),
            "file_count": len(unique), "broadcast_sha256": receipt["sha256"]}


try:
    import modal
except ImportError:  # Local bundle helpers remain importable without Modal installed.
    modal = None


if modal is not None:
    _APP = modal.App("sa-viral-bot-modal-render", include_source=False)
    _IMAGE = (modal.Image.debian_slim(python_version="3.11")
              .apt_install("ffmpeg", "fonts-dejavu-core")
              .pip_install("Pillow==12.3.0")
              .env({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
                    "PYTHONDONTWRITEBYTECODE": "1", "SA_BOT_MODAL_RENDER": "0"}))

    @_APP.function(image=_IMAGE, cpu=16, memory=8192, timeout=1800,
                   max_containers=1, retries=0, block_network=True,
                   include_source=False, serialized=True)
    def _remote_render(volume_id: str, bundle_path: str, job_id: str) -> dict[str, Any]:
        import modal as remote_modal
        import hashlib
        import json
        import os
        import shutil
        import stat
        import subprocess
        import sys
        import time
        import tempfile
        import zipfile
        from pathlib import Path, PurePosixPath

        os.environ["SA_BOT_NO_UPLOAD"] = "1"
        os.environ["SA_BOT_NO_PUBLISH"] = "1"
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        os.environ["SA_BOT_MODAL_RENDER"] = "0"
        max_bytes = 1024 * 1024 * 1024
        remote_output = "/mnt/sa_viral_modal_job/output.zip"

        def file_sha(path: Path) -> str:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()

        def safe_name(name: str) -> str:
            path = PurePosixPath(name)
            if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
                raise ValueError("MODAL_ARCHIVE_PATH_REJECTED")
            return path.as_posix()

        def safe_extract(archive_path: Path, destination: Path) -> None:
            destination = destination.resolve()
            with zipfile.ZipFile(archive_path) as archive:
                entries = archive.infolist()
                if len(entries) > 1024 or sum(item.file_size for item in entries) > max_bytes:
                    raise ValueError("MODAL_ARCHIVE_UNCOMPRESSED_LIMIT")
                for item in entries:
                    name = safe_name(item.filename)
                    if stat.S_ISLNK(item.external_attr >> 16):
                        raise ValueError("MODAL_ARCHIVE_SYMLINK_REJECTED")
                    target = (destination / name).resolve()
                    try:
                        target.relative_to(destination)
                    except ValueError as exc:
                        raise ValueError("MODAL_ARCHIVE_PATH_REJECTED") from exc
                    if item.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(item) as src, target.open("wb") as dst:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)

        def output_bundle(render_parts: Path, output: Path, receipt: dict[str, Any],
                          metadata: dict[str, Any], archive_path: Path) -> dict[str, Any]:
            manifest = {"schema": 1, "input_edl_sha256": metadata["edl_sha256"],
                        "broadcast_receipt": receipt, "files": {}}
            paths = [output, output.with_suffix(".broadcast.json"),
                     output.with_name(output.stem + "_mastered_tmp.audio_master.json")]
            paths.extend(p for p in render_parts.rglob("*") if p.is_file() and
                         (p.suffix.lower() in {".mp4", ".sig", ".png"} or p.name == "concat.txt"))
            unique: dict[str, Path] = {}
            total = 0
            for path in paths:
                if not path.is_file():
                    continue
                relative = "artifacts/" + path.relative_to(render_parts.parent).as_posix()
                total += path.stat().st_size
                if total > max_bytes:
                    raise ValueError("MODAL_RENDER_OUTPUT_BUNDLE_TOO_LARGE")
                unique[relative] = path
                manifest["files"][relative] = {"sha256": file_sha(path), "size": path.stat().st_size}
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True).encode("utf-8"))
                for relative, path in unique.items():
                    archive.write(path, arcname=safe_name(relative), compress_type=zipfile.ZIP_STORED)
            if archive_path.stat().st_size > max_bytes:
                raise ValueError("MODAL_RENDER_OUTPUT_BUNDLE_TOO_LARGE")
            return {"size": archive_path.stat().st_size, "sha256": file_sha(archive_path),
                    "file_count": len(unique), "broadcast_sha256": receipt["sha256"]}

        incoming = Path(bundle_path)
        if not incoming.is_file() or incoming.stat().st_size > max_bytes:
            raise ValueError("MODAL_RENDER_INPUT_BUNDLE_INVALID")
        with tempfile.TemporaryDirectory(prefix="sa_modal_render_") as temp_dir:
            job = Path(temp_dir)
            input_root = job / "input"
            safe_extract(incoming, input_root)
            metadata = json.loads((input_root / "manifest.json").read_text(encoding="utf-8"))
            if (metadata.get("schema") != 1
                    or metadata.get("aspect_ratio") not in {"16:9", "9:16"}
                    or metadata.get("encoder") != "libx264"):
                raise ValueError("MODAL_RENDER_INPUT_METADATA_INVALID")
            if metadata.get("channel") not in {"klippingsa", "paper_trail", "cold_joburg"}:
                raise ValueError("MODAL_RENDER_CHANNEL_UNSUPPORTED")
            edl = json.loads((input_root / "edl.json").read_text(encoding="utf-8"))
            edl_sha = hashlib.sha256(json.dumps(edl, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            if edl_sha != metadata.get("edl_sha256"):
                raise ValueError("MODAL_RENDER_EDL_HASH_MISMATCH")
            for group in ("code_sha256", "asset_sha256"):
                for relative, expected in metadata.get(group, {}).items():
                    path = (input_root / safe_name(relative)).resolve()
                    if (not path.is_relative_to(input_root.resolve()) or not path.is_file()
                            or file_sha(path) != expected):
                        raise ValueError("MODAL_RENDER_INPUT_FILE_HASH_MISMATCH")
            out_dir = job / "output"
            render_parts = out_dir / "render_parts"
            output = out_dir / metadata["output_name"]
            output.parent.mkdir(parents=True, exist_ok=True)
            started = time.monotonic()
            remote_env = dict(os.environ)
            remote_env.update({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
                               "PYTHONDONTWRITEBYTECODE": "1", "SA_BOT_MODAL_RENDER": "0"})
            render_code = (
                "import json,sys; from pathlib import Path; "
                "from tools.broadcast_compositor import render_edl; "
                "edl=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')); "
                "render_edl(edl,Path(sys.argv[2]),channel=sys.argv[3],"
                "asset_dir=Path(sys.argv[4]),encoder=sys.argv[5],resume=False,"
                "aspect_ratio=sys.argv[6])"
            )
            command = [sys.executable, "-B", "-c", render_code,
                       str(input_root / "edl.json"), str(output), metadata["channel"],
                       str(render_parts), metadata["encoder"], metadata["aspect_ratio"]]
            proc = subprocess.run(command, cwd=input_root, env=remote_env,
                                  capture_output=True, text=True, timeout=1800)
            if proc.returncode != 0 or not output.is_file():
                raise RuntimeError("MODAL_RENDER_COMPOSITOR_FAILED:" + proc.stderr[-1200:])
            receipt_path = output.with_suffix(".broadcast.json")
            if not receipt_path.is_file():
                raise RuntimeError("MODAL_RENDER_BROADCAST_RECEIPT_MISSING")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if receipt.get("status") != "PASS_MEDIA_ONLY_REVIEW_REQUIRED":
                raise RuntimeError("MODAL_RENDER_BROADCAST_RECEIPT_INVALID")
            result = output_bundle(render_parts, output, receipt, metadata, job / "output.zip")
            result.update({"status": "SUCCESS", "backend": "modal", "cpu_cores": 16,
                           "memory_mib": 8192, "elapsed_seconds": round(time.monotonic() - started, 3),
                           "input_edl_sha256": metadata["edl_sha256"],
                           "job_id": job_id,
                           "broadcast_receipt": receipt})
            target = Path(remote_output)
            shutil.copyfile(job / "output.zip", target)
            remote_modal.Volume.from_id(volume_id).commit()
            return result


def render_edl_modal(edl: dict[str, Any], output: Path | str, *, channel: str,
                     asset_dir: Path | str, root: Path | str = ROOT,
                     encoder: str = "libx264", aspect_ratio: str = "16:9") -> dict[str, Any]:
    """Render a verified EDL on one ephemeral Modal CPU container, then read back.

    Callers must perform their own current billing/preflight checks. This function
    invokes Modal only when explicitly called and never falls back to local work.
    """
    if modal is None:
        raise RuntimeError("MODAL_SDK_NOT_INSTALLED")
    if (os.environ.get("SA_BOT_NO_UPLOAD") != "1"
            or os.environ.get("SA_BOT_NO_PUBLISH") != "1"
            or os.environ.get("PYTHONDONTWRITEBYTECODE") != "1"):
        raise RuntimeError("MODAL_RENDER_SAFETY_ENV_REQUIRED")

    output = Path(output).resolve()
    asset_dir = Path(asset_dir).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sa_modal_bundle_") as temp_dir:
        temp = Path(temp_dir)
        input_bundle = temp / "input.zip"
        metadata = _build_input_bundle(Path(root), edl, channel, aspect_ratio,
                                       encoder, output, input_bundle)
        with _APP.run():
            with modal.Volume.ephemeral() as volume:
                with volume.batch_upload() as batch:
                    batch.put_file(str(input_bundle), "input.zip")
                import uuid
                job_id = uuid.uuid4().hex
                call = _remote_render.with_options(volumes={REMOTE_MOUNT: volume}).spawn(
                    volume.object_id, REMOTE_INPUT, job_id
                )
                modal_call_id = call.object_id
                try:
                    remote = call.get(timeout=1800)
                except TimeoutError as exc:
                    try:
                        call.cancel(terminate_containers=True)
                    except Exception:
                        pass
                    raise RuntimeError("MODAL_RENDER_REMOTE_WAIT_TIMEOUT") from exc
                if not isinstance(remote, dict) or remote.get("status") != "SUCCESS":
                    raise RuntimeError("MODAL_RENDER_REMOTE_FAILED")
                if remote.get("input_edl_sha256") != metadata["edl_sha256"]:
                    raise RuntimeError("MODAL_RENDER_REMOTE_INPUT_MISMATCH")
                # Modal's SDK only permits Volume.reload() inside a running
                # function. read_file() fetches committed files directly.
                output_bundle = temp / "output.zip"
                written = 0
                with output_bundle.open("wb") as handle:
                    for chunk in volume.read_file("output.zip"):
                        written += len(chunk)
                        if written > MAX_BUNDLE_BYTES:
                            raise RuntimeError("MODAL_RENDER_OUTPUT_BUNDLE_TOO_LARGE")
                        handle.write(chunk)
                if written != remote.get("size") or sha256_file(output_bundle) != remote.get("sha256"):
                    raise RuntimeError("MODAL_RENDER_OUTPUT_BUNDLE_HASH_MISMATCH")
                local_result = _install_output_bundle(output_bundle, remote, output, asset_dir)
                render_receipt = {
                    "status": "PASS", "backend": "modal", "private": True,
                    "job_id": job_id, "modal_call_id": modal_call_id,
                    "cpu_cores": remote.get("cpu_cores"), "memory_mib": remote.get("memory_mib"),
                    "elapsed_seconds": remote.get("elapsed_seconds"),
                    "input_bundle_bytes": input_bundle.stat().st_size,
                    "input_bundle_sha256": sha256_file(input_bundle),
                    "output_bundle_bytes": written, "output_bundle_sha256": remote.get("sha256"),
                    "input_edl_sha256": metadata["edl_sha256"],
                    "video_sha256": local_result.get("sha256"),
                    "uploader_called": False, "release": "HOLD_OWNER_APPROVAL",
                }
                output.with_suffix(".modal_render.json").write_text(
                    json.dumps(render_receipt, indent=2) + "\n", encoding="utf-8")
                return {**local_result, "backend": "modal", "remote_runtime": {
                    "cpu_cores": remote.get("cpu_cores"), "memory_mib": remote.get("memory_mib"),
                    "elapsed_seconds": remote.get("elapsed_seconds"),
                    "input_bundle_bytes": input_bundle.stat().st_size,
                    "output_bundle_bytes": written,
                    "input_edl_sha256": metadata["edl_sha256"],
                    "job_id": job_id, "modal_call_id": modal_call_id,
                }}


def _install_output_bundle(bundle: Path, remote: dict[str, Any],
                           output: Path, asset_dir: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="sa_modal_unpack_", dir=output.parent) as temp_dir:
        extracted = Path(temp_dir)
        _safe_extract(bundle, extracted)
        manifest = json.loads((extracted / "manifest.json").read_text(encoding="utf-8"))
        bundled_receipt = manifest.get("broadcast_receipt", {})
        if (manifest.get("schema") != 1
                or bundled_receipt.get("status") != "PASS_MEDIA_ONLY_REVIEW_REQUIRED"
                or bundled_receipt.get("uploader_called") is not False
                or bundled_receipt.get("release") != "HOLD_OWNER_APPROVAL"):
            raise RuntimeError("MODAL_RENDER_BROADCAST_RECEIPT_INVALID")
        if manifest.get("input_edl_sha256") != remote.get("input_edl_sha256"):
            raise RuntimeError("MODAL_RENDER_OUTPUT_EDL_MISMATCH")
        if bundled_receipt.get("sha256") != remote.get("broadcast_sha256"):
            raise RuntimeError("MODAL_RENDER_BROADCAST_RECEIPT_HASH_MISMATCH")
        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            raise RuntimeError("MODAL_RENDER_OUTPUT_MANIFEST_EMPTY")
        for relative, spec in files.items():
            path = (extracted / _safe_archive_name(relative)).resolve()
            if not path.is_relative_to(extracted) or not path.is_file():
                raise RuntimeError("MODAL_RENDER_OUTPUT_FILE_MISSING")
            if path.stat().st_size != spec.get("size") or sha256_file(path) != spec.get("sha256"):
                raise RuntimeError("MODAL_RENDER_OUTPUT_FILE_HASH_MISMATCH")

        video_candidates = [(rel, spec) for rel, spec in files.items() if PurePosixPath(rel).name == output.name]
        if len(video_candidates) != 1:
            raise RuntimeError("MODAL_RENDER_OUTPUT_VIDEO_MISSING")
        video_rel, video_spec = video_candidates[0]
        video_temp = extracted / "incoming.mp4"
        shutil.copyfile(extracted / video_rel, video_temp)
        if sha256_file(video_temp) != manifest["broadcast_receipt"].get("sha256"):
            raise RuntimeError("MODAL_RENDER_BROADCAST_VIDEO_HASH_MISMATCH")

        for relative, spec in files.items():
            rel = PurePosixPath(relative)
            if rel.parts[0] != "artifacts":
                raise RuntimeError("MODAL_RENDER_OUTPUT_PATH_REJECTED")
            tail = PurePosixPath(*rel.parts[1:])
            source = extracted / relative
            if source == extracted / video_rel:
                continue
            if tail.parts and tail.parts[0] == "render_parts":
                target = (asset_dir / PurePosixPath(*tail.parts[1:])).resolve()
                if not target.is_relative_to(asset_dir):
                    raise RuntimeError("MODAL_RENDER_OUTPUT_PATH_REJECTED")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        output.parent.mkdir(parents=True, exist_ok=True)
        os.replace(video_temp, output)

        receipt = dict(manifest["broadcast_receipt"])
        receipt["path"] = str(output)
        receipt["sha256"] = sha256_file(output)
        output.with_suffix(".broadcast.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        audio_candidates = [(rel, spec) for rel, spec in files.items()
                            if PurePosixPath(rel).name == output.stem + "_mastered_tmp.audio_master.json"]
        if audio_candidates:
            audio_rel, _ = audio_candidates[0]
            audio_receipt = json.loads((extracted / audio_rel).read_text(encoding="utf-8"))
            audio_receipt["output"] = str(output)
            output.with_name(output.stem + "_mastered_tmp.audio_master.json").write_text(
                json.dumps(audio_receipt, indent=2) + "\n", encoding="utf-8")
        return {"status": receipt["status"], "path": str(output), "sha256": receipt["sha256"],
                "seconds": receipt.get("seconds"), "segments": receipt.get("segments"),
                "distinct_windows": receipt.get("distinct_windows"), "channel": receipt.get("channel"),
                "codec": receipt.get("codec"), "uploader_called": False,
                "release": receipt.get("release"), "copyright": receipt.get("copyright"),
                "asset_dir": str(asset_dir)}
