"""Dedicated opt-in Kaggle cloud render backend for KlippingSA story-first EDLs.

Reuses the hash-verified bundle format from `tools.klippingsa_modal_render`
without importing Modal or touching Paper Trail Kaggle resources. Can run
directly (`SA_BOT_KLIPPINGSA_KAGGLE_RENDER=1`) or act as automatic failover
when `SA_BOT_KLIPPINGSA_KAGGLE_FALLBACK=1` is set alongside Modal render.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from tools.klippingsa_modal_render import (
    DEV_ROOT,
    MAX_BUNDLE_BYTES,
    PROFILE,
    _SUPPORTED_MODAL_PROJECT_SETS,
    _validate_modal_bundle,
    _validate_modal_readback,
    prepare_bundle,
    sha256_file,
)

DATASET_SLUG = "klippingsa-render-bundle"
KERNEL_SLUG = "klippingsa-story-render"
KAGGLE_TIMEOUT_SECONDS = 900
KAGGLE_POLL_SECONDS = 12


def _kaggle_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return process env with upload/publish locks and quiet `.env` Kaggle token."""
    env = dict(base_env if base_env is not None else os.environ)
    env.update(
        {
            "SA_BOT_NO_UPLOAD": "1",
            "SA_BOT_NO_PUBLISH": "1",
            "SA_VIRAL_BOT_DISABLE_UPLOADS": "1",
            "SA_VIRAL_BOT_NO_PUBLISH": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if not str(env.get("KAGGLE_API_TOKEN") or "").strip():
        env_file = DEV_ROOT / ".env"
        if env_file.is_file():
            try:
                from dotenv import dotenv_values

                vals = dotenv_values(env_file)
                token = str(vals.get("KAGGLE_API_TOKEN") or "").strip()
                if token:
                    env["KAGGLE_API_TOKEN"] = token
                if not str(env.get("KAGGLE_USERNAME") or "").strip() and vals.get("KAGGLE_USERNAME"):
                    env["KAGGLE_USERNAME"] = str(vals["KAGGLE_USERNAME"]).strip()
            except Exception:
                pass
    return env


def resource_policy(
    *,
    enable_gpu: bool = False,
    enable_internet: bool = False,
    timeout_seconds: int = KAGGLE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Return Kaggle cloud render execution policy metadata."""
    return {
        "backend": "kaggle",
        "enable_gpu": bool(enable_gpu),
        "enable_internet": bool(enable_internet),
        "timeout_seconds": int(timeout_seconds),
        "free_tier": True,
    }


def detect_kaggle_username(env: dict[str, str] | None = None) -> str:
    """Resolve authenticated Kaggle username from env or `kaggle` CLI listing."""
    run_env = _kaggle_env(env)
    env_u = str(run_env.get("KAGGLE_USERNAME") or "").strip()
    if env_u:
        return env_u
    for cmd in (
        ["kaggle", "kernels", "list", "--mine", "--page-size", "5"],
        ["kaggle", "datasets", "list", "--mine", "--page-size", "5"],
    ):
        proc = subprocess.run(cmd, env=run_env, capture_output=True, text=True, timeout=25)
        if proc.returncode == 0:
            for line in (proc.stdout or "").splitlines():
                match = re.match(r"^\s*([A-Za-z0-9_-]+)/[A-Za-z0-9_.-]+\b", line)
                if match:
                    return match.group(1)
    cfg = subprocess.run(["kaggle", "config", "view"], env=run_env, capture_output=True, text=True, timeout=15)
    match = re.search(r"username:\s*([A-Za-z0-9_-]+)", cfg.stdout or "")
    if match:
        return match.group(1)
    raise RuntimeError("KLIP_KAGGLE_USERNAME_NOT_DETECTED")


def push_render_bundle_dataset(
    username: str,
    bundle_path: Path,
    job_id: str,
    bundle_sha256: str,
    *,
    temp_dir: Path,
    env: dict[str, str] | None = None,
) -> str:
    """Upload bundle under `.bundle` suffix (avoiding Kaggle zip auto-extract) to private dataset."""
    run_env = _kaggle_env(env)
    ds_id = f"{username}/{DATASET_SLUG}"
    chk = subprocess.run(
        ["kaggle", "datasets", "status", ds_id],
        env=run_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    temp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="klip_kaggle_ds_", dir=temp_dir) as tmp:
        stage = Path(tmp)
        shutil.copy2(bundle_path, stage / "klippingsa_input.bundle")
        (stage / "job_meta.json").write_text(
            json.dumps({"job_id": job_id, "bundle_sha256": bundle_sha256}, sort_keys=True),
            encoding="utf-8",
        )
        (stage / "dataset-metadata.json").write_text(
            json.dumps(
                {
                    "title": "KlippingSA Render Bundle",
                    "id": ds_id,
                    "licenses": [{"name": "other"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        if chk.returncode == 0:
            up = subprocess.run(
                [
                    "kaggle",
                    "datasets",
                    "version",
                    "-p",
                    str(stage),
                    "-m",
                    f"KlippingSA bundle {job_id[:12]}",
                    "--quiet",
                ],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        else:
            up = subprocess.run(
                ["kaggle", "datasets", "create", "-p", str(stage), "--quiet"],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        if up.returncode != 0:
            raise RuntimeError(f"KLIP_KAGGLE_DATASET_PUSH_FAILED: {(up.stderr or up.stdout or '')[:300]}")

    for _ in range(24):
        st = subprocess.run(
            ["kaggle", "datasets", "status", ds_id],
            env=run_env,
            capture_output=True,
            text=True,
            timeout=25,
        )
        if st.returncode == 0 and "ready" in (st.stdout or "").lower():
            if chk.returncode == 0:
                time.sleep(5)
            return ds_id
        time.sleep(5)
    raise RuntimeError(f"KLIP_KAGGLE_DATASET_NOT_READY: {ds_id}")


def build_kaggle_worker_script(
    job_id: str,
    expected_bundle_sha256: str,
    *,
    require_hd: bool = True,
    enable_internet: bool = False,
) -> str:
    """Generate deterministic Kaggle worker script with zero Modal SDK dependency."""
    return f'''import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path
from pathlib import PurePosixPath

JOB_ID = {job_id!r}
EXPECTED_BUNDLE_SHA256 = {expected_bundle_sha256!r}
REQUIRE_HD = {bool(require_hd)!r}
ENABLE_INTERNET = {bool(enable_internet)!r}
MAX_BUNDLE_BYTES = {MAX_BUNDLE_BYTES}
PROFILE = {PROFILE!r}

for k, v in {{
    "SA_BOT_NO_UPLOAD": "1",
    "SA_BOT_NO_PUBLISH": "1",
    "SA_VIRAL_BOT_DISABLE_UPLOADS": "1",
    "SA_VIRAL_BOT_NO_PUBLISH": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}}.items():
    os.environ[k] = v


def _safe_name(name: str) -> str:
    value = PurePosixPath(name)
    if value.is_absolute() or not value.parts or any(p in ("", ".", "..") for p in value.parts):
        raise ValueError("KLIP_KAGGLE_ARCHIVE_PATH_REJECTED")
    return value.as_posix()


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_ffmpeg_and_fonts() -> None:
    ff = shutil.which("ffmpeg")
    has_ass = False
    if ff:
        flt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30)
        has_ass = " ass " in (flt.stdout or "")
    has_font = False
    if shutil.which("fc-list"):
        fc = subprocess.run(["fc-list", ":family"], capture_output=True, text=True, timeout=20)
        low = (fc.stdout or "").lower()
        has_font = ("liberation sans" in low) or ("arial" in low) or ("dejavu sans" in low)
    if ff and has_ass and has_font:
        return
    if not ENABLE_INTERNET:
        raise RuntimeError(
            f"KLIP_KAGGLE_OFFLINE_TOOLS_MISSING: ffmpeg={{bool(ff)}} ass={{has_ass}} font={{has_font}}"
        )
    try:
        subprocess.run(["apt-get", "update", "-qq"], check=True, timeout=120)
        subprocess.run(
            ["apt-get", "install", "-y", "-qq", "ffmpeg", "fonts-dejavu-core", "fonts-liberation", "fontconfig"],
            check=True,
            timeout=180,
        )
        if shutil.which("fc-cache"):
            subprocess.run(["fc-cache", "-f"], check=False, timeout=60)
    except Exception as exc:
        if not (shutil.which("ffmpeg") and has_ass):
            raise RuntimeError(f"KLIP_KAGGLE_FFMPEG_OR_LIBASS_MISSING: {{exc}}") from exc


def _main() -> None:
    _ensure_ffmpeg_and_fonts()
    candidates = list(Path("/kaggle/input").rglob("klippingsa_input.bundle"))
    if not candidates:
        raise FileNotFoundError("KLIP_KAGGLE_INPUT_BUNDLE_MISSING")
    bundle = candidates[0]
    actual_bundle_sha = _file_sha(bundle)
    if actual_bundle_sha != EXPECTED_BUNDLE_SHA256:
        raise RuntimeError(
            f"KLIP_KAGGLE_STALE_DATASET_VERSION: got={{actual_bundle_sha}} expected={{EXPECTED_BUNDLE_SHA256}}"
        )
    if not bundle.is_file() or bundle.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("KLIP_KAGGLE_BUNDLE_INVALID")

    mount = Path("/tmp/klip_work")
    if mount.exists():
        shutil.rmtree(mount, ignore_errors=True)
    workspace = mount / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(bundle) as archive:
            items = archive.infolist()
            if len(items) > 512 or sum(item.file_size for item in items) > MAX_BUNDLE_BYTES:
                raise ValueError("KLIP_KAGGLE_ARCHIVE_LIMIT")
            for item in items:
                name = _safe_name(item.filename)
                if stat.S_ISLNK(item.external_attr >> 16):
                    raise ValueError("KLIP_KAGGLE_ARCHIVE_SYMLINK_REJECTED")
                target = (workspace / name).resolve()
                if not target.is_relative_to(workspace.resolve()):
                    raise ValueError("KLIP_KAGGLE_ARCHIVE_PATH_REJECTED")
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)

        metadata = json.loads((workspace / "bundle.json").read_text(encoding="utf-8"))
        if metadata.get("schema") != "klippingsa.modal_bundle.v1" or metadata.get("profile") != PROFILE:
            raise ValueError("KLIP_KAGGLE_BUNDLE_METADATA_INVALID")
        for group in ("code_sha256", "asset_sha256"):
            for relative, expected in metadata.get(group, {{}}).items():
                prefix = "code/" if group == "code_sha256" else ""
                path = (workspace / _safe_name(prefix + relative)).resolve()
                if not path.is_relative_to(workspace.resolve()) or not path.is_file() or _file_sha(path) != expected:
                    raise ValueError("KLIP_KAGGLE_BUNDLE_HASH_MISMATCH")

        code_root = workspace / "code"
        sys.path.insert(0, str(code_root))
        os.chdir(workspace)
        for name in ("TMP", "TEMP", "TMPDIR"):
            os.environ[name] = str(workspace / "temp")
        (workspace / "temp").mkdir(exist_ok=True)

        from functools import partial
        import tools.klippingsa_remote_storage as remote_storage_mod
        remote_storage_mod.REMOTE_SANDBOX = mount
        BoundRemoteStorage = partial(remote_storage_mod.RemoteStorage, sandbox_root=mount)
        import klippingsa_story_paths as paths
        import klippingsa_story_first as engine
        import klippingsa_story_visuals as visuals

        paths.Storage = BoundRemoteStorage
        paths.resolve_allowed = lambda root, value, allow_code_refs=False: remote_storage_mod.RemoteStorage(
            root, sandbox_root=mount
        ).input(value, allow_code_refs=allow_code_refs)
        visuals.Storage = BoundRemoteStorage

        edl = json.loads((workspace / "edl.json").read_text(encoding="utf-8"))
        if REQUIRE_HD:
            from style_fingerprint import probe_media
            for source in edl["sources"]:
                probe = probe_media(workspace / _safe_name(source["path"]))
                if min(probe["width"], probe["height"]) < 720:
                    raise ValueError("KLIP_KAGGLE_SOURCE_BELOW_720P")

        run_dir = workspace / "render"
        run_dir.mkdir(exist_ok=False)
        config = {{"render": metadata.get("render") or {{}}}}
        results = []
        for index, project in enumerate(edl["projects"]):
            if project.get("overlay_ass_path"):
                project["overlay_ass_path"] = str((workspace / project["overlay_ass_path"]).resolve())
            source_path = workspace / project["segments"][0]["source_path"]
            project_dir = run_dir / str(index)
            project_dir.mkdir()
            rendered = engine._render(project, source_path, workspace, project_dir, config, code_root=workspace)
            if rendered.get("status") != "PASS" or not rendered.get("path"):
                raise RuntimeError("KLIP_KAGGLE_RENDER_RESULT_HOLD")
            if REQUIRE_HD:
                from style_fingerprint import probe_media
                probe = probe_media(rendered["path"])
                if min(probe["width"], probe["height"]) < 720:
                    raise ValueError("KLIP_KAGGLE_OUTPUT_BELOW_720P")
            results.append({{
                "kind": project["kind"],
                "path": rendered["path"],
                "sha256": rendered["sha256"],
                "bytes": rendered["bytes"],
                "audio_master": rendered.get("audio_master"),
                "decode_returncode": rendered.get("decode_returncode"),
                "probe": rendered.get("probe"),
                "visual_filter": rendered.get("visual_filter"),
                "concat_manifest_sha256": rendered.get("concat_manifest_sha256"),
                **({{"expected_output_audio_dips": rendered["expected_output_audio_dips"]}} if "expected_output_audio_dips" in rendered else {{}}),
                "segment_renders": [
                    {{k: v for k, v in item.items() if k != "ffmpeg_argv"}}
                    for item in rendered.get("segment_renders", [])
                ],
            }})

        outdir = workspace / "results"
        outdir.mkdir()
        payload = {{
            "status": "PASS",
            "profile": PROFILE,
            "job_id": JOB_ID,
            "network_enabled": False,
            "uploader_called": False,
            "publisher_called": False,
            "bundle_edl_sha256": metadata["edl_sha256"],
            "rendered": [],
        }}
        short_number = 0
        for result in results:
            kind = result["kind"]
            if kind == "short":
                short_number += 1
            name = "short_2" if kind == "short" and short_number == 2 else kind
            target = outdir / f"{{name}}.mp4"
            shutil.copy2(result["path"], target)
            payload["rendered"].append({{**result, "path": target.name, "sha256": _file_sha(target)}})

        result_json = outdir / "receipt.json"
        result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        working = Path("/kaggle/working")
        working.mkdir(parents=True, exist_ok=True)
        out_bundle = working / "output.zip"
        with zipfile.ZipFile(out_bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.write(result_json, "receipt.json")
            for item in payload["rendered"]:
                archive.write(outdir / item["path"], _safe_name(item["path"]), compress_type=zipfile.ZIP_STORED)

        remote_result = {{
            "status": "PASS",
            "backend": "kaggle",
            "job_id": JOB_ID,
            "bundle_edl_sha256": metadata["edl_sha256"],
            "output_bytes": out_bundle.stat().st_size,
            "output_sha256": _file_sha(out_bundle),
            "rendered": [{{k: v for k, v in item.items() if k != "path"}} for item in payload["rendered"]],
        }}
        (working / "remote_result.json").write_text(
            json.dumps(remote_result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"KLIP_KAGGLE_RENDER_DONE job_id={{JOB_ID}} output_bytes={{remote_result['output_bytes']}}")
    finally:
        shutil.rmtree(mount, ignore_errors=True)


if __name__ == "__main__":
    try:
        _main()
    except Exception:
        Path("/kaggle/working").mkdir(parents=True, exist_ok=True)
        Path("/kaggle/working/worker_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
'''


def build_kaggle_batch_worker_script(
    job_id: str,
    expected_bundle_sha256: str,
    *,
    require_hd: bool = True,
    enable_internet: bool = False,
) -> str:
    """Generate deterministic multi-slot Kaggle batch worker script with zero Modal SDK dependency."""
    return f'''import hashlib
import importlib
import json
import os
import shutil
import stat
import subprocess
import sys
import traceback
import zipfile
from functools import partial
from pathlib import Path, PurePosixPath

JOB_ID = {job_id!r}
EXPECTED_BUNDLE_SHA256 = {expected_bundle_sha256!r}
REQUIRE_HD = {bool(require_hd)!r}
ENABLE_INTERNET = {bool(enable_internet)!r}
MAX_BUNDLE_BYTES = {MAX_BUNDLE_BYTES}
PROFILE = {PROFILE!r}

for k, v in {{
    "SA_BOT_NO_UPLOAD": "1",
    "SA_BOT_NO_PUBLISH": "1",
    "SA_VIRAL_BOT_DISABLE_UPLOADS": "1",
    "SA_VIRAL_BOT_NO_PUBLISH": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}}.items():
    os.environ[k] = v


def _safe_name(name: str) -> str:
    value = PurePosixPath(name)
    if value.is_absolute() or not value.parts or any(p in ("", ".", "..") for p in value.parts):
        raise ValueError("KLIP_KAGGLE_ARCHIVE_PATH_REJECTED")
    return value.as_posix()


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_ffmpeg_and_fonts() -> None:
    ff = shutil.which("ffmpeg")
    has_ass = False
    if ff:
        flt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30)
        has_ass = " ass " in (flt.stdout or "")
    has_font = False
    if shutil.which("fc-list"):
        fc = subprocess.run(["fc-list", ":family"], capture_output=True, text=True, timeout=20)
        low = (fc.stdout or "").lower()
        has_font = ("liberation sans" in low) or ("arial" in low) or ("dejavu sans" in low)
    if ff and has_ass and has_font:
        return
    if not ENABLE_INTERNET:
        raise RuntimeError(
            f"KLIP_KAGGLE_OFFLINE_TOOLS_MISSING: ffmpeg={{bool(ff)}} ass={{has_ass}} font={{has_font}}"
        )
    try:
        subprocess.run(["apt-get", "update", "-qq"], check=True, timeout=120)
        subprocess.run(
            ["apt-get", "install", "-y", "-qq", "ffmpeg", "fonts-dejavu-core", "fonts-liberation", "fontconfig"],
            check=True,
            timeout=180,
        )
        if shutil.which("fc-cache"):
            subprocess.run(["fc-cache", "-f"], check=False, timeout=60)
    except Exception as exc:
        if not (shutil.which("ffmpeg") and has_ass):
            raise RuntimeError(f"KLIP_KAGGLE_FFMPEG_OR_LIBASS_MISSING: {{exc}}") from exc


def _extract_safe_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        items = archive.infolist()
        if len(items) > 1024 or sum(item.file_size for item in items) > MAX_BUNDLE_BYTES:
            raise ValueError("KLIP_KAGGLE_ARCHIVE_LIMIT")
        for item in items:
            name = _safe_name(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("KLIP_KAGGLE_ARCHIVE_SYMLINK_REJECTED")
            target = (dest_root / name).resolve()
            if not target.is_relative_to(dest_root):
                raise ValueError("KLIP_KAGGLE_ARCHIVE_PATH_REJECTED")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)


def _render_slot(slot_id: str, slot_zip: Path, slot_out_dir: Path, slot_mount: Path) -> dict:
    if slot_mount.exists():
        shutil.rmtree(slot_mount, ignore_errors=True)
    workspace = slot_mount / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        _extract_safe_zip(slot_zip, workspace)
        metadata = json.loads((workspace / "bundle.json").read_text(encoding="utf-8"))
        if metadata.get("schema") != "klippingsa.modal_bundle.v1" or metadata.get("profile") != PROFILE:
            raise ValueError(f"KLIP_KAGGLE_BUNDLE_METADATA_INVALID:{{slot_id}}")
        for group in ("code_sha256", "asset_sha256"):
            for relative, expected in metadata.get(group, {{}}).items():
                prefix = "code/" if group == "code_sha256" else ""
                path = (workspace / _safe_name(prefix + relative)).resolve()
                if not path.is_relative_to(workspace.resolve()) or not path.is_file() or _file_sha(path) != expected:
                    raise ValueError(f"KLIP_KAGGLE_BUNDLE_HASH_MISMATCH:{{slot_id}}")

        code_root = workspace / "code"
        if str(code_root) not in sys.path:
            sys.path.insert(0, str(code_root))
        os.chdir(workspace)
        for name in ("TMP", "TEMP", "TMPDIR"):
            os.environ[name] = str(workspace / "temp")
        (workspace / "temp").mkdir(exist_ok=True)

        remote_storage_mod = importlib.import_module("tools.klippingsa_remote_storage")
        remote_storage_mod.REMOTE_SANDBOX = slot_mount
        BoundRemoteStorage = partial(remote_storage_mod.RemoteStorage, sandbox_root=slot_mount)
        paths = importlib.import_module("klippingsa_story_paths")
        engine = importlib.import_module("klippingsa_story_first")
        visuals = importlib.import_module("klippingsa_story_visuals")

        paths.Storage = BoundRemoteStorage
        paths.resolve_allowed = lambda root, value, allow_code_refs=False: remote_storage_mod.RemoteStorage(
            root, sandbox_root=slot_mount
        ).input(value, allow_code_refs=allow_code_refs)
        visuals.Storage = BoundRemoteStorage

        edl = json.loads((workspace / "edl.json").read_text(encoding="utf-8"))
        if REQUIRE_HD:
            from style_fingerprint import probe_media
            for source in edl["sources"]:
                probe = probe_media(workspace / _safe_name(source["path"]))
                if min(probe["width"], probe["height"]) < 720:
                    raise ValueError(f"KLIP_KAGGLE_SOURCE_BELOW_720P:{{slot_id}}")

        run_dir = workspace / "render"
        run_dir.mkdir(exist_ok=False)
        config = {{"render": metadata.get("render") or {{}}}}
        results = []
        for index, project in enumerate(edl["projects"]):
            if project.get("overlay_ass_path"):
                project["overlay_ass_path"] = str((workspace / project["overlay_ass_path"]).resolve())
            source_path = workspace / project["segments"][0]["source_path"]
            project_dir = run_dir / str(index)
            project_dir.mkdir()
            rendered = engine._render(project, source_path, workspace, project_dir, config, code_root=workspace)
            if rendered.get("status") != "PASS" or not rendered.get("path"):
                raise RuntimeError(f"KLIP_KAGGLE_RENDER_RESULT_HOLD:{{slot_id}}")
            if REQUIRE_HD:
                from style_fingerprint import probe_media
                probe = probe_media(rendered["path"])
                if min(probe["width"], probe["height"]) < 720:
                    raise ValueError(f"KLIP_KAGGLE_OUTPUT_BELOW_720P:{{slot_id}}")
            results.append({{
                "kind": project["kind"],
                "path": rendered["path"],
                "sha256": rendered["sha256"],
                "bytes": rendered["bytes"],
                "audio_master": rendered.get("audio_master"),
                "decode_returncode": rendered.get("decode_returncode"),
                "probe": rendered.get("probe"),
                "visual_filter": rendered.get("visual_filter"),
                "concat_manifest_sha256": rendered.get("concat_manifest_sha256"),
                **({{"expected_output_audio_dips": rendered["expected_output_audio_dips"]}} if "expected_output_audio_dips" in rendered else {{}}),
                "segment_renders": [
                    {{k: v for k, v in item.items() if k != "ffmpeg_argv"}}
                    for item in rendered.get("segment_renders", [])
                ],
            }})

        outdir = workspace / "results"
        outdir.mkdir()
        payload = {{
            "status": "PASS",
            "profile": PROFILE,
            "job_id": f"{{JOB_ID}}:{{slot_id}}",
            "network_enabled": False,
            "uploader_called": False,
            "publisher_called": False,
            "bundle_edl_sha256": metadata["edl_sha256"],
            "rendered": [],
        }}
        short_number = 0
        for result in results:
            kind = result["kind"]
            if kind == "short":
                short_number += 1
            name = "short_2" if kind == "short" and short_number == 2 else kind
            target = outdir / f"{{name}}.mp4"
            shutil.copy2(result["path"], target)
            payload["rendered"].append({{**result, "path": target.name, "sha256": _file_sha(target)}})

        result_json = outdir / "receipt.json"
        result_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        slot_out_dir.mkdir(parents=True, exist_ok=True)
        out_bundle = slot_out_dir / "output.zip"
        with zipfile.ZipFile(out_bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.write(result_json, "receipt.json")
            for item in payload["rendered"]:
                archive.write(outdir / item["path"], _safe_name(item["path"]), compress_type=zipfile.ZIP_STORED)

        return {{
            "status": "PASS",
            "backend": "kaggle_batch",
            "job_id": f"{{JOB_ID}}:{{slot_id}}",
            "bundle_edl_sha256": metadata["edl_sha256"],
            "output_bytes": out_bundle.stat().st_size,
            "output_sha256": _file_sha(out_bundle),
            "rendered": [{{k: v for k, v in item.items() if k != "path"}} for item in payload["rendered"]],
        }}
    finally:
        shutil.rmtree(slot_mount, ignore_errors=True)


def _main() -> None:
    _ensure_ffmpeg_and_fonts()
    candidates = list(Path("/kaggle/input").rglob("klippingsa_input.bundle"))
    if not candidates:
        raise FileNotFoundError("KLIP_KAGGLE_INPUT_BUNDLE_MISSING")
    bundle = candidates[0]
    actual_bundle_sha = _file_sha(bundle)
    if actual_bundle_sha != EXPECTED_BUNDLE_SHA256:
        raise RuntimeError(
            f"KLIP_KAGGLE_STALE_DATASET_VERSION: got={{actual_bundle_sha}} expected={{EXPECTED_BUNDLE_SHA256}}"
        )
    if not bundle.is_file() or bundle.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("KLIP_KAGGLE_BUNDLE_INVALID")

    batch_mount = Path("/tmp/klip_batch")
    if batch_mount.exists():
        shutil.rmtree(batch_mount, ignore_errors=True)
    batch_mount.mkdir(parents=True, exist_ok=True)
    try:
        _extract_safe_zip(bundle, batch_mount)
        manifest = json.loads((batch_mount / "batch_manifest.json").read_text(encoding="utf-8"))
        if manifest.get("schema") != "klippingsa.kaggle_batch.v1":
            raise ValueError("KLIP_KAGGLE_BATCH_MANIFEST_INVALID")
        slot_results = {{}}
        out_slots_dir = batch_mount / "out_slots"
        for slot in manifest.get("slots", []):
            slot_id = str(slot["slot_id"])
            slot_zip = (batch_mount / "slots" / _safe_name(slot_id) / "input.zip").resolve()
            if not slot_zip.is_file() or _file_sha(slot_zip) != slot["bundle_sha256"]:
                raise ValueError(f"KLIP_KAGGLE_SLOT_BUNDLE_HASH_MISMATCH:{{slot_id}}")
            slot_mount = Path("/tmp/klip_work") / slot_id
            slot_results[slot_id] = _render_slot(slot_id, slot_zip, out_slots_dir / slot_id, slot_mount)

        working = Path("/kaggle/working")
        working.mkdir(parents=True, exist_ok=True)
        batch_out = working / "batch_output.zip"
        with zipfile.ZipFile(batch_out, "w", compression=zipfile.ZIP_STORED) as archive:
            for slot in manifest.get("slots", []):
                slot_id = str(slot["slot_id"])
                slot_out_zip = out_slots_dir / slot_id / "output.zip"
                archive.write(slot_out_zip, f"slots/{{slot_id}}/output.zip")

        remote_result = {{
            "status": "PASS",
            "backend": "kaggle_batch",
            "job_id": JOB_ID,
            "output_bytes": batch_out.stat().st_size,
            "output_sha256": _file_sha(batch_out),
            "slots": slot_results,
        }}
        (working / "batch_remote_result.json").write_text(
            json.dumps(remote_result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"KLIP_KAGGLE_BATCH_DONE job_id={{JOB_ID}} slots={{len(slot_results)}} output_bytes={{remote_result['output_bytes']}}")
    finally:
        shutil.rmtree(batch_mount, ignore_errors=True)
        shutil.rmtree(Path("/tmp/klip_work"), ignore_errors=True)


if __name__ == "__main__":
    try:
        _main()
    except Exception:
        Path("/kaggle/working").mkdir(parents=True, exist_ok=True)
        Path("/kaggle/working/worker_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
'''


def invoke_kaggle(
    bundle_path: Path | str,
    output_dir: Path | str,
    *,
    explicit_invoke: bool = False,
    enable_gpu: bool = False,
    enable_internet: bool | None = None,
    timeout_s: int = KAGGLE_TIMEOUT_SECONDS,
    queued_timeout_s: int = 600,
) -> dict[str, Any]:
    """Execute one prepared KlippingSA render bundle on private Kaggle compute (offline CPU default)."""
    if not explicit_invoke or not (
        os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_RENDER") == "1"
        or os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_FALLBACK") == "1"
    ):
        raise RuntimeError("KLIP_KAGGLE_EXPLICIT_INVOKE_REQUIRED")
    if enable_internet is None:
        enable_internet = os.environ.get("KLIPPINGSA_KAGGLE_ENABLE_INTERNET") == "1"
    use_internet = bool(enable_internet)

    from klippingsa_story_paths import Storage

    storage = Storage(DEV_ROOT)
    bundle = storage.input(bundle_path)
    if not bundle.is_file():
        raise FileNotFoundError("KLIP_KAGGLE_BUNDLE_NOT_FOUND")
    metadata = _validate_modal_bundle(bundle)
    if sorted(metadata["projects"]) not in _SUPPORTED_MODAL_PROJECT_SETS:
        raise RuntimeError("KLIP_KAGGLE_PROJECTS_INVALID")
    bundle_sha = sha256_file(bundle)
    run_env = _kaggle_env()
    username = detect_kaggle_username(run_env)
    job_id = uuid.uuid4().hex
    ds_id = push_render_bundle_dataset(
        username,
        bundle,
        job_id,
        bundle_sha,
        temp_dir=storage.temp_dir,
        env=run_env,
    )
    kernel_id = f"{username}/{KERNEL_SLUG}"
    resolved_out = storage.output(output_dir)
    resolved_out.mkdir(parents=True, exist_ok=True)

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="klip_kaggle_job_", dir=storage.temp_dir) as tmp:
        stage = Path(tmp) / "src"
        dl_dir = Path(tmp) / "out"
        stage.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)

        kernel_meta = {
            "id": kernel_id,
            "title": "KlippingSA Story Render",
            "code_file": "run_klippingsa_render.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": "true",
            "enable_gpu": "true" if enable_gpu else "false",
            "enable_internet": "true" if use_internet else "false",
            "dataset_sources": [ds_id],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
        (stage / "kernel-metadata.json").write_text(json.dumps(kernel_meta, indent=2), encoding="utf-8")
        (stage / "run_klippingsa_render.py").write_text(
            build_kaggle_worker_script(job_id, bundle_sha, require_hd=True, enable_internet=use_internet),
            encoding="utf-8",
        )
        push = subprocess.run(
            ["kaggle", "kernels", "push", "-p", str(stage)],
            env=run_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        push_out = f"{push.stderr or ''}\n{push.stdout or ''}".strip()
        if push.returncode != 0 or "kernel push error" in push_out.lower():
            raise RuntimeError(f"KLIP_KAGGLE_KERNEL_PUSH_FAILED: {push_out[:300]}")

        deadline = started + timeout_s
        remote_result: dict[str, Any] | None = None
        stale_complete_deadline = time.monotonic() + 75.0
        queued_since: float | None = None
        while time.monotonic() < deadline:
            time.sleep(KAGGLE_POLL_SECONDS)
            st = subprocess.run(
                ["kaggle", "kernels", "status", kernel_id],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            st_txt = (st.stdout or st.stderr or "").strip()
            low = st_txt.lower()
            if "error" in low or "cancel" in low:
                fail_dir = storage.data_root / "reports" / f"klippingsa_kaggle_failure_{job_id[:12]}"
                fail_dir.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    ["kaggle", "kernels", "output", kernel_id, "-p", str(fail_dir), "--force"],
                    env=run_env,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                raise RuntimeError(f"KLIP_KAGGLE_KERNEL_FAILED: {st_txt[:300]}")
            if "queued" in low:
                if queued_since is None:
                    queued_since = time.monotonic()
                elif queued_timeout_s > 0 and (time.monotonic() - queued_since) >= float(queued_timeout_s):
                    raise RuntimeError(
                        f"KLIP_KAGGLE_KERNEL_QUEUED_LOCKED: {kernel_id} stayed QUEUED for "
                        f"{int(time.monotonic() - queued_since)}s"
                    )
                continue
            queued_since = None
            if "complete" not in low:
                continue

            for existing in dl_dir.iterdir():
                if existing.is_dir():
                    shutil.rmtree(existing, ignore_errors=True)
                else:
                    existing.unlink(missing_ok=True)
            pull = subprocess.run(
                ["kaggle", "kernels", "output", kernel_id, "-p", str(dl_dir), "--force"],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=240,
            )
            if pull.returncode != 0:
                raise RuntimeError(f"KLIP_KAGGLE_OUTPUT_FAILED: {(pull.stderr or pull.stdout or '')[:300]}")
            rr_path = dl_dir / "remote_result.json"
            if rr_path.is_file():
                candidate = json.loads(rr_path.read_text(encoding="utf-8"))
                if isinstance(candidate, dict) and candidate.get("job_id") == job_id:
                    remote_result = candidate
                    break
            if time.monotonic() >= stale_complete_deadline:
                raise RuntimeError("KLIP_KAGGLE_OUTPUT_JOB_MISMATCH")

        if remote_result is None:
            raise RuntimeError(f"KLIP_KAGGLE_KERNEL_TIMEOUT after {timeout_s}s")
        if remote_result.get("status") != "PASS":
            raise RuntimeError("KLIP_KAGGLE_REMOTE_RESULT_HOLD")
        if remote_result.get("bundle_edl_sha256") != metadata["edl_sha256"]:
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_RECEIPT_INVALID")

        readback = dl_dir / "output.zip"
        if not readback.is_file():
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_ARCHIVE_MISSING")
        out_size = readback.stat().st_size
        if out_size > MAX_BUNDLE_BYTES:
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_LIMIT")
        if out_size != remote_result.get("output_bytes") or sha256_file(readback) != remote_result.get("output_sha256"):
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_HASH_MISMATCH")

        target_dir = resolved_out / job_id
        target_dir.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(readback) as archive:
            validated_rows = _validate_modal_readback(archive, metadata, remote_result)
            rendered_rows = []
            from style_fingerprint import probe_media

            for item, name, raw in validated_rows:
                target = target_dir / name
                with target.open("xb") as dst:
                    dst.write(raw)
                probe = probe_media(target)
                rendered_rows.append(
                    {
                        **item,
                        "status": "PASS",
                        "backend": "kaggle",
                        "path": str(target),
                        "probe": probe,
                        "bytes": target.stat().st_size,
                    }
                )
            with archive.open("receipt.json") as src, (target_dir / "receipt.json").open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)

    if enable_gpu:
        try:
            from tools.compute_adapter import ComputeQuotaLedger

            hours_used = max(0.01, (time.monotonic() - started) / 3600.0)
            ComputeQuotaLedger().record_usage("kaggle", round(hours_used, 3))
        except Exception:
            pass

    return {
        "status": "PASS",
        "backend": "kaggle",
        "workspace": username,
        "job_id": job_id,
        "output_dir": str(target_dir),
        "billing_preflight": {
            "provider": "kaggle",
            "workspace": username,
            "cost_usd": 0.0,
            "free_tier": True,
            "enable_gpu": bool(enable_gpu),
            "enable_internet": use_internet,
        },
        "resource_policy": resource_policy(
            enable_gpu=enable_gpu,
            enable_internet=use_internet,
            timeout_seconds=timeout_s,
        ),
        "spend_cap_enforced": True,
        "rendered": rendered_rows,
    }


def invoke_kaggle_batch(
    slot_bundles: list[tuple[str, Path | str, Path | str]],
    *,
    explicit_invoke: bool = False,
    enable_gpu: bool = False,
    enable_internet: bool | None = None,
    timeout_s: int = KAGGLE_TIMEOUT_SECONDS,
    queued_timeout_s: int = 600,
) -> dict[str, Any]:
    """Execute multiple prepared KlippingSA bundles in one private Kaggle dataset+kernel run."""
    if not explicit_invoke or not (
        os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_RENDER") == "1"
        or os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_FALLBACK") == "1"
    ):
        raise RuntimeError("KLIP_KAGGLE_EXPLICIT_INVOKE_REQUIRED")
    if enable_internet is None:
        enable_internet = os.environ.get("KLIPPINGSA_KAGGLE_ENABLE_INTERNET") == "1"
    use_internet = bool(enable_internet)
    if not slot_bundles:
        raise ValueError("KLIP_KAGGLE_BATCH_EMPTY")

    from klippingsa_story_paths import Storage

    storage = Storage(DEV_ROOT)
    validated_slots: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_slot_id, bundle_path, output_dir in slot_bundles:
        slot_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw_slot_id)).strip("_")
        if not slot_id or slot_id in seen_ids:
            raise ValueError(f"KLIP_KAGGLE_BATCH_SLOT_INVALID:{raw_slot_id}")
        seen_ids.add(slot_id)
        bundle = storage.input(bundle_path)
        if not bundle.is_file():
            raise FileNotFoundError(f"KLIP_KAGGLE_BUNDLE_NOT_FOUND:{slot_id}")
        metadata = _validate_modal_bundle(bundle)
        if sorted(metadata["projects"]) not in _SUPPORTED_MODAL_PROJECT_SETS:
            raise RuntimeError(f"KLIP_KAGGLE_PROJECTS_INVALID:{slot_id}")
        resolved_out = storage.output(output_dir)
        resolved_out.mkdir(parents=True, exist_ok=True)
        validated_slots.append(
            {
                "slot_id": slot_id,
                "bundle_path": bundle,
                "bundle_sha256": sha256_file(bundle),
                "metadata": metadata,
                "output_dir": resolved_out,
            }
        )

    run_env = _kaggle_env()
    username = detect_kaggle_username(run_env)
    job_id = uuid.uuid4().hex
    kernel_id = f"{username}/{KERNEL_SLUG}"
    started = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="klip_kaggle_batch_", dir=storage.temp_dir) as tmp:
        tmp_path = Path(tmp)
        batch_zip = tmp_path / "klippingsa_batch.zip"
        manifest = {
            "schema": "klippingsa.kaggle_batch.v1",
            "job_id": job_id,
            "slots": [
                {
                    "slot_id": item["slot_id"],
                    "bundle_sha256": item["bundle_sha256"],
                    "edl_sha256": item["metadata"]["edl_sha256"],
                }
                for item in validated_slots
            ],
        }
        with zipfile.ZipFile(batch_zip, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("batch_manifest.json", json.dumps(manifest, sort_keys=True, indent=2))
            for item in validated_slots:
                archive.write(item["bundle_path"], f"slots/{item['slot_id']}/input.zip")
        if batch_zip.stat().st_size > MAX_BUNDLE_BYTES:
            raise ValueError("KLIP_KAGGLE_BATCH_BUNDLE_LIMIT")
        batch_sha = sha256_file(batch_zip)
        ds_id = push_render_bundle_dataset(
            username,
            batch_zip,
            job_id,
            batch_sha,
            temp_dir=storage.temp_dir,
            env=run_env,
        )

        stage = tmp_path / "src"
        dl_dir = tmp_path / "out"
        stage.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        kernel_meta = {
            "id": kernel_id,
            "title": "KlippingSA Story Render",
            "code_file": "run_klippingsa_render.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": "true",
            "enable_gpu": "true" if enable_gpu else "false",
            "enable_internet": "true" if use_internet else "false",
            "dataset_sources": [ds_id],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
        (stage / "kernel-metadata.json").write_text(json.dumps(kernel_meta, indent=2), encoding="utf-8")
        (stage / "run_klippingsa_render.py").write_text(
            build_kaggle_batch_worker_script(job_id, batch_sha, require_hd=True, enable_internet=use_internet),
            encoding="utf-8",
        )
        push = subprocess.run(
            ["kaggle", "kernels", "push", "-p", str(stage)],
            env=run_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        push_out = f"{push.stderr or ''}\n{push.stdout or ''}".strip()
        if push.returncode != 0 or "kernel push error" in push_out.lower():
            raise RuntimeError(f"KLIP_KAGGLE_KERNEL_PUSH_FAILED: {push_out[:300]}")

        deadline = started + timeout_s
        remote_result: dict[str, Any] | None = None
        stale_complete_deadline = time.monotonic() + 75.0
        queued_since: float | None = None
        while time.monotonic() < deadline:
            time.sleep(KAGGLE_POLL_SECONDS)
            st = subprocess.run(
                ["kaggle", "kernels", "status", kernel_id],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            st_txt = (st.stdout or st.stderr or "").strip()
            low = st_txt.lower()
            if "error" in low or "cancel" in low:
                fail_dir = storage.data_root / "reports" / f"klippingsa_kaggle_failure_{job_id[:12]}"
                fail_dir.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    ["kaggle", "kernels", "output", kernel_id, "-p", str(fail_dir), "--force"],
                    env=run_env,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                raise RuntimeError(f"KLIP_KAGGLE_KERNEL_FAILED: {st_txt[:300]}")
            if "queued" in low:
                if queued_since is None:
                    queued_since = time.monotonic()
                elif queued_timeout_s > 0 and (time.monotonic() - queued_since) >= float(queued_timeout_s):
                    raise RuntimeError(
                        f"KLIP_KAGGLE_KERNEL_QUEUED_LOCKED: {kernel_id} stayed QUEUED for "
                        f"{int(time.monotonic() - queued_since)}s"
                    )
                continue
            queued_since = None
            if "complete" not in low:
                continue

            for existing in dl_dir.iterdir():
                if existing.is_dir():
                    shutil.rmtree(existing, ignore_errors=True)
                else:
                    existing.unlink(missing_ok=True)
            pull = subprocess.run(
                ["kaggle", "kernels", "output", kernel_id, "-p", str(dl_dir), "--force"],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if pull.returncode != 0:
                raise RuntimeError(f"KLIP_KAGGLE_OUTPUT_FAILED: {(pull.stderr or pull.stdout or '')[:300]}")
            rr_path = dl_dir / "batch_remote_result.json"
            if rr_path.is_file():
                candidate = json.loads(rr_path.read_text(encoding="utf-8"))
                if isinstance(candidate, dict) and candidate.get("job_id") == job_id:
                    remote_result = candidate
                    break
            if time.monotonic() >= stale_complete_deadline:
                raise RuntimeError("KLIP_KAGGLE_OUTPUT_JOB_MISMATCH")

        if remote_result is None:
            raise RuntimeError(f"KLIP_KAGGLE_KERNEL_TIMEOUT after {timeout_s}s")
        if remote_result.get("status") != "PASS":
            raise RuntimeError("KLIP_KAGGLE_REMOTE_RESULT_HOLD")

        readback = dl_dir / "batch_output.zip"
        if not readback.is_file():
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_ARCHIVE_MISSING")
        out_size = readback.stat().st_size
        if out_size > MAX_BUNDLE_BYTES:
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_LIMIT")
        if out_size != remote_result.get("output_bytes") or sha256_file(readback) != remote_result.get("output_sha256"):
            raise RuntimeError("KLIP_KAGGLE_OUTPUT_HASH_MISMATCH")

        slot_outputs: dict[str, Any] = {}
        from style_fingerprint import probe_media

        with zipfile.ZipFile(readback) as batch_archive:
            for item in validated_slots:
                slot_id = item["slot_id"]
                slot_rr = (remote_result.get("slots") or {}).get(slot_id)
                if not isinstance(slot_rr, dict) or slot_rr.get("status") != "PASS":
                    raise RuntimeError(f"KLIP_KAGGLE_SLOT_REMOTE_HOLD:{slot_id}")
                if slot_rr.get("bundle_edl_sha256") != item["metadata"]["edl_sha256"]:
                    raise RuntimeError(f"KLIP_KAGGLE_OUTPUT_RECEIPT_INVALID:{slot_id}")
                slot_member = f"slots/{slot_id}/output.zip"
                slot_zip_local = tmp_path / f"slot_{slot_id}_output.zip"
                with batch_archive.open(slot_member) as src, slot_zip_local.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                if (
                    slot_zip_local.stat().st_size != slot_rr.get("output_bytes")
                    or sha256_file(slot_zip_local) != slot_rr.get("output_sha256")
                ):
                    raise RuntimeError(f"KLIP_KAGGLE_SLOT_HASH_MISMATCH:{slot_id}")

                target_dir = item["output_dir"] / job_id
                target_dir.mkdir(parents=True, exist_ok=False)
                with zipfile.ZipFile(slot_zip_local) as slot_archive:
                    validated_rows = _validate_modal_readback(slot_archive, item["metadata"], slot_rr)
                    rendered_rows = []
                    for r_item, name, raw in validated_rows:
                        target = target_dir / name
                        with target.open("xb") as dst:
                            dst.write(raw)
                        probe = probe_media(target)
                        rendered_rows.append(
                            {
                                **r_item,
                                "status": "PASS",
                                "backend": "kaggle_batch",
                                "path": str(target),
                                "probe": probe,
                                "bytes": target.stat().st_size,
                            }
                        )
                    with slot_archive.open("receipt.json") as src, (target_dir / "receipt.json").open("xb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                slot_outputs[slot_id] = {
                    "status": "PASS",
                    "backend": "kaggle_batch",
                    "workspace": username,
                    "job_id": f"{job_id}:{slot_id}",
                    "output_dir": str(target_dir),
                    "rendered": rendered_rows,
                }

    return {
        "status": "PASS",
        "backend": "kaggle_batch",
        "workspace": username,
        "job_id": job_id,
        "billing_preflight": {
            "provider": "kaggle",
            "workspace": username,
            "cost_usd": 0.0,
            "free_tier": True,
            "enable_gpu": bool(enable_gpu),
            "enable_internet": use_internet,
        },
        "resource_policy": resource_policy(
            enable_gpu=enable_gpu,
            enable_internet=use_internet,
            timeout_seconds=timeout_s,
        ),
        "spend_cap_enforced": True,
        "slots": slot_outputs,
    }


__all__ = [
    "DATASET_SLUG",
    "KERNEL_SLUG",
    "KAGGLE_TIMEOUT_SECONDS",
    "build_kaggle_batch_worker_script",
    "build_kaggle_worker_script",
    "detect_kaggle_username",
    "invoke_kaggle",
    "invoke_kaggle_batch",
    "prepare_bundle",
    "push_render_bundle_dataset",
    "resource_policy",
]
