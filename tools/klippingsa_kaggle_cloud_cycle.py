"""Zero-cost private Kaggle GPU/CPU cloud execution backend for KlippingSA.

Runs both Shorts (`klippingsa_gha_runner.py`) and Long-Form
(`klippingsa_gha_long_runner.py`) inside a strictly private Kaggle GPU kernel
(`is_private: true`) with an encrypted runtime secrets bundle so scheduled
publishing continues cleanly with $0 cost even when GitHub Actions billing or
minutes are locked.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
DATA_ROOT = Path("D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117")
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from tools.klippingsa_deploy_gha import STAGE_REPO, _collect_secrets, stage_clean_repo  # noqa: E402
from tools.klippingsa_kaggle_render import detect_kaggle_username, sha256_file  # noqa: E402

CODE_DATASET_SLUG = "klippingsa-cloud-code"
WORKER_KERNEL_SLUG = "klippingsa-cloud-cpu-worker"
GPU_WORKER_KERNEL_SLUG = "klippingsa-cloud-gpu-worker"
QUEUE_DATASET_SLUG = "klippingsa-cloud-queue"
DEFAULT_TIMEOUT_S = 4200
POLL_SECONDS = 15
DEFAULT_QUEUED_TIMEOUT_S = 900


def _load_kaggle_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess environment with `.env` Kaggle token without touching upload flags."""
    env = dict(base_env if base_env is not None else os.environ)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env_file = DEV_ROOT / ".env"
    vals = dotenv_values(env_file) if env_file.is_file() else {}
    for k in ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME"):
        if not str(env.get(k) or "").strip() and vals.get(k):
            env[k] = str(vals[k]).strip()
    return env


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    total = 0
    while total < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        blocks.append(block)
        total += len(block)
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_runtime_env(secrets_map: dict[str, str], key_bytes: bytes) -> bytes:
    """Encrypt runtime environment secrets using SHA-256 CTR + HMAC-SHA256."""
    if not isinstance(secrets_map, dict):
        raise TypeError("secrets_map must be a dict")
    if len(key_bytes) < 16:
        raise ValueError("key_bytes must be at least 16 bytes")
    enc_key = hashlib.sha256(b"klippingsa.enc.v1:" + key_bytes).digest()
    mac_key = hashlib.sha256(b"klippingsa.mac.v1:" + key_bytes).digest()
    plaintext = json.dumps(secrets_map, ensure_ascii=False, sort_keys=True).encode("utf-8")
    nonce = secrets.token_bytes(16)
    stream = _keystream(enc_key, nonce, len(plaintext))
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
    tag = hmac.new(mac_key, b"klippingsa.env.v1" + nonce + ciphertext, hashlib.sha256).digest()
    return nonce + ciphertext + tag


def decrypt_runtime_env(blob: bytes, key_bytes: bytes) -> dict[str, str]:
    """Verify HMAC and decrypt runtime environment secrets."""
    if len(blob) < 48:
        raise ValueError("KLIP_ENV_BLOB_TOO_SHORT")
    enc_key = hashlib.sha256(b"klippingsa.enc.v1:" + key_bytes).digest()
    mac_key = hashlib.sha256(b"klippingsa.mac.v1:" + key_bytes).digest()
    nonce = blob[:16]
    tag = blob[-32:]
    ciphertext = blob[16:-32]
    expected_tag = hmac.new(mac_key, b"klippingsa.env.v1" + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("KLIP_ENV_HMAC_INVALID")
    stream = _keystream(enc_key, nonce, len(ciphertext))
    plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream))
    parsed = json.loads(plaintext.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("KLIP_ENV_PAYLOAD_NOT_DICT")
    return {str(k): str(v) for k, v in parsed.items()}


def build_kernel_metadata(
    username: str,
    *,
    code_ds_id: str,
    queue_ds_id: str,
    enable_gpu: bool = False,
) -> dict[str, Any]:
    """Build strictly private Kaggle kernel metadata mounting queue + encrypted code."""
    slug = GPU_WORKER_KERNEL_SLUG if enable_gpu else WORKER_KERNEL_SLUG
    title = "KlippingSA Cloud GPU Worker" if enable_gpu else "KlippingSA Cloud CPU Worker"
    return {
        "id": f"{username}/{slug}",
        "title": title,
        "code_file": "run_klippingsa_cloud_worker.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": "true",
        "enable_gpu": "true" if enable_gpu else "false",
        "enable_internet": "true",
        "dataset_sources": [queue_ds_id, code_ds_id],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }


def _collect_full_runtime_secrets() -> dict[str, str]:
    secrets_map = _collect_secrets()
    creds = dotenv_values(DEV_ROOT / ".env") if (DEV_ROOT / ".env").is_file() else {}
    cookies = str(creds.get("KLIPPINGSA_YT_COOKIES_TXT") or os.environ.get("KLIPPINGSA_YT_COOKIES_TXT") or "").strip()
    if cookies:
        secrets_map["KLIPPINGSA_YT_COOKIES_TXT"] = cookies
    return secrets_map


def _kaggle_bin() -> str:
    found = shutil.which("kaggle")
    if found:
        return found
    win_default = Path(r"C:\Users\Bulel\AppData\Local\Programs\Python\Python311\Scripts\kaggle.exe")
    return str(win_default) if win_default.is_file() else "kaggle"


def stage_and_push_code_dataset(
    username: str,
    *,
    job_id: str,
    secrets_map: dict[str, str],
    key_bytes: bytes,
    temp_dir: Path,
    env: dict[str, str],
) -> tuple[str, str]:
    """Package staged app code + encrypted runtime env into a private Kaggle dataset."""
    stage_clean_repo()
    ds_id = f"{username}/{CODE_DATASET_SLUG}"
    kbin = _kaggle_bin()
    chk = subprocess.run(
        [kbin, "datasets", "status", ds_id],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    temp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="klip_cloud_code_", dir=temp_dir) as tmp:
        stage = Path(tmp)
        bundle_path = stage / "code.bundle"
        with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(STAGE_REPO.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(STAGE_REPO).as_posix()
                    zf.write(p, rel)
        code_sha = sha256_file(bundle_path)
        (stage / "runtime_env.enc").write_bytes(encrypt_runtime_env(secrets_map, key_bytes))
        (stage / "job_meta.json").write_text(
            json.dumps(
                {
                    "job_id": job_id,
                    "code_sha256": code_sha,
                    "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                },
                sort_keys=True,
                indent=2,
            ),
            encoding="utf-8",
        )
        # Never pass --public; default dataset visibility on Kaggle is private.
        (stage / "dataset-metadata.json").write_text(
            json.dumps(
                {
                    "title": "KlippingSA Cloud Code",
                    "id": ds_id,
                    "licenses": [{"name": "other"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        if chk.returncode == 0:
            up = subprocess.run(
                [kbin, "datasets", "version", "-p", str(stage), "-m", f"KlippingSA cloud code {job_id[:12]}", "--quiet"],
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        else:
            up = subprocess.run(
                [kbin, "datasets", "create", "-p", str(stage), "--quiet"],
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        if up.returncode != 0:
            raise RuntimeError(f"KLIP_CLOUD_CODE_PUSH_FAILED: {(up.stderr or up.stdout or '')[:350]}")

    for _ in range(24):
        st = subprocess.run(
            [kbin, "datasets", "status", ds_id],
            env=env,
            capture_output=True,
            text=True,
            timeout=25,
        )
        if st.returncode == 0 and "ready" in (st.stdout or "").lower():
            time.sleep(5)
            return ds_id, code_sha
        time.sleep(5)
    raise RuntimeError(f"KLIP_CLOUD_CODE_NOT_READY: {ds_id}")


def build_cloud_worker_script(
    *,
    job_id: str,
    expected_code_sha256: str,
    key_b64: str,
    kind: str,
    dry_run: bool,
    force: bool,
    seed_video_id: str,
    story_mode: str,
) -> str:
    """Generate self-contained Kaggle worker script running preflight + cloud runners."""
    return f'''import base64
import hashlib
import hmac
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import traceback
import zipfile
from pathlib import Path, PurePosixPath

JOB_ID = {job_id!r}
EXPECTED_CODE_SHA256 = {expected_code_sha256!r}
KEY_B64 = {key_b64!r}
KIND = {kind!r}
DRY_RUN = {bool(dry_run)!r}
FORCE = {bool(force)!r}
SEED_VIDEO_ID = {seed_video_id!r}
STORY_MODE = {story_mode!r}


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_name(name: str) -> str:
    value = PurePosixPath(name)
    if value.is_absolute() or not value.parts or any(p in ("", ".", "..") for p in value.parts):
        raise ValueError(f"KLIP_SAFE_ZIP_REJECTED:{{name}}")
    return value.as_posix()


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks = []
    counter = 0
    total = 0
    while total < length:
        b = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        blocks.append(b)
        total += len(b)
        counter += 1
    return b"".join(blocks)[:length]


def _decrypt_env(blob: bytes, key_bytes: bytes) -> dict:
    if len(blob) < 48:
        raise ValueError("KLIP_ENV_BLOB_TOO_SHORT")
    enc_key = hashlib.sha256(b"klippingsa.enc.v1:" + key_bytes).digest()
    mac_key = hashlib.sha256(b"klippingsa.mac.v1:" + key_bytes).digest()
    nonce = blob[:16]
    tag = blob[-32:]
    ct = blob[16:-32]
    expected = hmac.new(mac_key, b"klippingsa.env.v1" + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("KLIP_ENV_HMAC_INVALID")
    ks = _keystream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    return json.loads(pt.decode("utf-8"))


def _ensure_system_tools() -> None:
    ff = shutil.which("ffmpeg")
    has_ass = False
    if ff:
        p = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30)
        has_ass = " ass " in (p.stdout or "")
    has_font = False
    if shutil.which("fc-list"):
        fc = subprocess.run(["fc-list", ":family"], capture_output=True, text=True, timeout=20)
        low = (fc.stdout or "").lower()
        has_font = ("liberation sans" in low) or ("dejavu sans" in low)
    has_node = bool(shutil.which("node") or shutil.which("nodejs"))
    if ff and has_ass and has_font and has_node:
        return
    subprocess.run(["apt-get", "update", "-qq"], check=False, timeout=120)
    subprocess.run(
        ["apt-get", "install", "-y", "-qq", "ffmpeg", "fonts-liberation", "fonts-dejavu-core", "fontconfig", "libgl1", "libglib2.0-0", "nodejs"],
        check=False,
        timeout=240,
    )
    if shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f"], check=False, timeout=60)


def _ensure_python_deps() -> None:
    pkgs = [
        "google-api-python-client",
        "google-auth",
        "google-auth-oauthlib",
        "google-auth-httplib2",
        "google-genai",
        "python-dotenv",
        "yt-dlp[default]",
        "faster-whisper",
        "groq",
        "kaggle",
        "isodate",
        "pyyaml",
        "beautifulsoup4",
        "opencv-python-headless",
        "pillow",
        "numpy",
        "requests",
    ]
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", *pkgs],
        check=True,
        timeout=300,
    )


def _stage_mounted_queue(persist_dir: Path) -> dict:
    stats = {{"queue_zips": 0, "queue_dirs": 0}}
    input_root = Path("/kaggle/input")
    for sub in ("queue", "long_queue", "story_bundles", "models", "reports"):
        dst_dir = persist_dir / sub
        zip_cands = [p for p in input_root.rglob(f"{{sub}}.zip") if p.is_file()]
        if zip_cands:
            dst_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_cands[0], "r") as zf:
                zf.extractall(dst_dir)
            stats["queue_zips"] += 1
            continue
        dir_cands = [p for p in input_root.rglob(sub) if p.is_dir() and not p.is_relative_to(persist_dir)]
        if dir_cands:
            src_dir = dir_cands[0]
            if not dst_dir.exists():
                shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)
                stats["queue_dirs"] += 1
    return stats


def _copy_non_secret_outputs(persist_dir: Path, working_dir: Path) -> None:
    state_dir = persist_dir / "state"
    safe_names = (
        "latest_run.json",
        "latest_long_run.json",
        "latest_long_preview.jpg",
        "latest_long_thumbnail.jpg",
        "latest_long_thumb.jpg",
        "latest_short_preview.jpg",
        "recent_holds.json",
        "recent_long_holds.json",
    )
    for name in safe_names:
        src = state_dir / name
        if src.is_file():
            shutil.copy2(src, working_dir / name)


def _main() -> None:
    t0 = time.monotonic()
    working = Path("/kaggle/working")
    working.mkdir(parents=True, exist_ok=True)
    input_root = Path("/kaggle/input")

    bundles = [p for p in input_root.rglob("code.bundle") if p.is_file()]
    envs = [p for p in input_root.rglob("runtime_env.enc") if p.is_file()]
    if not bundles or not envs:
        raise FileNotFoundError("KLIP_KAGGLE_CLOUD_INPUTS_MISSING")
    bundle_path = bundles[0]
    env_path = envs[0]
    if _file_sha(bundle_path) != EXPECTED_CODE_SHA256:
        raise RuntimeError("KLIP_KAGGLE_CLOUD_CODE_SHA_MISMATCH")

    app_dir = Path("/tmp/klippingsa_app")
    persist_dir = Path("/tmp/klippingsa_persist")
    work_dir = Path("/tmp/klippingsa_work")
    for d in (app_dir, persist_dir, work_dir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(bundle_path, "r") as zf:
        for item in zf.infolist():
            name = _safe_name(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("KLIP_ARCHIVE_SYMLINK")
            target = (app_dir / name).resolve()
            if not target.is_relative_to(app_dir.resolve()):
                raise ValueError("KLIP_ARCHIVE_TRAVERSAL")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(item) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)

    secrets_map = _decrypt_env(env_path.read_bytes(), base64.b64decode(KEY_B64))
    for k, v in secrets_map.items():
        if str(k) and str(v):
            os.environ[str(k)] = str(v)

    os.environ["KLIPPINGSA_APP_ROOT"] = str(app_dir)
    os.environ["KLIPPINGSA_PERSIST_ROOT"] = str(persist_dir)
    os.environ["KLIPPINGSA_WORK_ROOT"] = str(work_dir)
    os.environ["PYTHONUNBUFFERED"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

    _ensure_system_tools()
    _ensure_python_deps()
    q_stats = _stage_mounted_queue(persist_dir)
    if (
        (q_stats["queue_zips"] > 0 or q_stats["queue_dirs"] > 0)
        and (persist_dir / "models/face_detection_yunet_2023mar.onnx").is_file()
    ):
        os.environ.pop("KLIPPINGSA_KAGGLE_QUEUE_DATASET", None)

    cuda_count = 0
    whisper_probe = "cpu"
    try:
        import ctranslate2
        cuda_count = int(ctranslate2.get_cuda_device_count() or 0)
        if cuda_count > 0:
            from faster_whisper import WhisperModel
            _ = WhisperModel("tiny", device="cuda", compute_type="float16")
            os.environ["KLIPPINGSA_WHISPER_DEVICE"] = "cuda"
            whisper_probe = "cuda_float16"
    except Exception as exc_cuda:
        os.environ["KLIPPINGSA_WHISPER_DEVICE"] = "cpu"
        whisper_probe = f"cpu_fallback:{{type(exc_cuda).__name__}}"
    print(f"[kaggle-cloud] job={{JOB_ID}} cuda_count={{cuda_count}} whisper={{whisper_probe}} q_stats={{q_stats}}", flush=True)

    kinds = ["short", "long"] if KIND == "both" else [KIND]
    results = {{}}
    for k in kinds:
        gh_out = Path(f"/tmp/gh_out_{{k}}.txt")
        if gh_out.exists():
            gh_out.unlink()
        pf_cmd = [
            sys.executable, "-B", str(app_dir / "tools/klippingsa_gha_preflight.py"),
            "--kind", k,
            "--min-gap-hours", "6.0",
            "--max-per-day", "2",
            "--github-output", str(gh_out),
        ]
        if DRY_RUN or FORCE or SEED_VIDEO_ID:
            pf_cmd.append("--force")
        pf_proc = subprocess.run(pf_cmd, cwd=app_dir, capture_output=True, text=True, timeout=60)
        print(f"[kaggle-cloud] preflight kind={{k}} rc={{pf_proc.returncode}} out={{pf_proc.stdout.strip()}}", flush=True)
        should_run = False
        if gh_out.is_file():
            for line in gh_out.read_text("utf-8").splitlines():
                if line.strip() == "should_run=true":
                    should_run = True
        if not should_run:
            results[k] = {{"status": "SKIPPED_PREFLIGHT", "preflight_stdout": pf_proc.stdout.strip()}}
            continue

        if k == "short":
            run_cmd = [sys.executable, "-B", str(app_dir / "tools/klippingsa_gha_runner.py")]
        else:
            run_cmd = [
                sys.executable, "-B", str(app_dir / "tools/klippingsa_gha_long_runner.py"),
                "--v2-receipts", "--v3-masterclass", "--story-mode", STORY_MODE,
            ]
        if DRY_RUN:
            run_cmd.append("--dry-run")
        if SEED_VIDEO_ID:
            run_cmd.extend(["--seed-video-id", SEED_VIDEO_ID])
        print(f"[kaggle-cloud] start kind={{k}} dry_run={{DRY_RUN}}", flush=True)
        run_timeout = 2700 if k == "long" else 1500
        run_proc = subprocess.run(run_cmd, cwd=app_dir, text=True, timeout=run_timeout)
        receipt_file = persist_dir / "state" / ("latest_run.json" if k == "short" else "latest_long_run.json")
        receipt_obj = json.loads(receipt_file.read_text("utf-8")) if receipt_file.is_file() else None
        results[k] = {{
            "returncode": run_proc.returncode,
            "published": (receipt_obj or {{}}).get("published"),
            "attempt_count": len((receipt_obj or {{}}).get("attempts") or []),
            "alert_code": (receipt_obj or {{}}).get("alert_code"),
        }}

    _copy_non_secret_outputs(persist_dir, working)
    summary = {{
        "job_id": JOB_ID,
        "kind": KIND,
        "dry_run": DRY_RUN,
        "cuda_count": cuda_count,
        "whisper_probe": whisper_probe,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "results": results,
    }}
    (working / "kaggle_cloud_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"KLIP_KAGGLE_CLOUD_DONE job_id={{JOB_ID}} elapsed={{summary['elapsed_s']}}s", flush=True)


if __name__ == "__main__":
    try:
        _main()
    except Exception:
        Path("/kaggle/working").mkdir(parents=True, exist_ok=True)
        Path("/kaggle/working/worker_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
'''


def poll_kaggle_worker(
    *,
    kernel_id: str = "",
    expected_job_id: str | None = None,
    out_dir: Path | None = None,
    dispatch_info: dict[str, Any] | None = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    queued_timeout_s: int = DEFAULT_QUEUED_TIMEOUT_S,
) -> dict[str, Any]:
    """Poll a private Kaggle worker kernel until completion, ignoring transient CLI network glitches."""
    run_env = _load_kaggle_env()
    kbin = _kaggle_bin()
    if not kernel_id:
        username = detect_kaggle_username(run_env)
        kernel_id = f"{username}/{WORKER_KERNEL_SLUG}"
    target_out = out_dir or (
        DATA_ROOT / "reports" / f"kaggle_cloud_{(expected_job_id or 'attach')[:12]}"
    )
    target_out.mkdir(parents=True, exist_ok=True)
    base_info = dict(dispatch_info or {"kernel_id": kernel_id, "job_id": expected_job_id or ""})

    started = time.monotonic()
    deadline = started + max(120, int(timeout_s))
    saw_active = False
    queued_since: float | None = None
    stale_complete_until = started + (75.0 if expected_job_id else 0.0)
    final_status = ""
    consecutive_net_errors = 0
    last_logged_status = ""

    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        try:
            st = subprocess.run(
                [kbin, "kernels", "status", kernel_id],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=35,
            )
        except subprocess.TimeoutExpired:
            consecutive_net_errors += 1
            print(f"[kaggle-cloud] poll_timeout count={consecutive_net_errors}, retrying...", flush=True)
            continue

        st_txt = (st.stdout or st.stderr or "").strip()
        low = st_txt.lower()
        if st.returncode != 0 or "traceback" in low or "urllib3" in low or "connectionerror" in low:
            consecutive_net_errors += 1
            print(f"[kaggle-cloud] poll_transient_err count={consecutive_net_errors}: {st_txt[:140]}", flush=True)
            continue
        consecutive_net_errors = 0
        if st_txt != last_logged_status:
            last_logged_status = st_txt
            print(f"[kaggle-cloud] status={st_txt} elapsed={time.monotonic()-started:.0f}s", flush=True)

        if "kernelworkerstatus.running" in low or '"running"' in low:
            saw_active = True
            queued_since = None
            continue
        if "kernelworkerstatus.queued" in low or '"queued"' in low:
            saw_active = True
            if queued_since is None:
                queued_since = time.monotonic()
            elif queued_timeout_s > 0 and (time.monotonic() - queued_since) >= float(queued_timeout_s):
                raise RuntimeError(
                    f"KLIP_CLOUD_KERNEL_QUEUED_LOCKED: {kernel_id} stayed QUEUED for "
                    f"{int(time.monotonic() - queued_since)}s (check Kaggle phone verification or quota)"
                )
            continue
        if "kernelworkerstatus.error" in low or "kernelworkerstatus.cancel" in low or '"error"' in low or '"cancel' in low:
            subprocess.run([kbin, "kernels", "output", kernel_id, "-p", str(target_out), "--force"], env=run_env, capture_output=True, text=True, timeout=180)
            final_status = st_txt
            err_file = target_out / "worker_error.txt"
            err_tail = err_file.read_text("utf-8")[-600:] if err_file.is_file() else ""
            raise RuntimeError(f"KLIP_CLOUD_KERNEL_FAILED: {st_txt[:300]} (outputs -> {target_out}) {err_tail}")
        if "kernelworkerstatus.complete" in low or '"complete"' in low:
            if expected_job_id and not saw_active and time.monotonic() < stale_complete_until:
                continue
            dl = subprocess.run([kbin, "kernels", "output", kernel_id, "-p", str(target_out), "--force"], env=run_env, capture_output=True, text=True, timeout=180)
            if dl.returncode != 0 and expected_job_id and not saw_active and time.monotonic() < stale_complete_until + 60.0:
                continue
            summary_path = target_out / "kaggle_cloud_summary.json"
            if summary_path.is_file():
                try:
                    summary = json.loads(summary_path.read_text("utf-8"))
                except Exception:
                    summary = {}
                if not expected_job_id or summary.get("job_id") == expected_job_id:
                    return {**base_info, "status": "COMPLETE", "output_dir": str(target_out), "summary": summary}
                if not saw_active and time.monotonic() < started + 150.0:
                    continue
            return {**base_info, "status": "COMPLETE_NO_MATCHING_SUMMARY", "output_dir": str(target_out), "kernel_status": st_txt}

    raise TimeoutError(f"KLIP_CLOUD_KERNEL_TIMEOUT after {timeout_s}s ({final_status})")


def run_kaggle_cloud_cycle(
    *,
    kind: str = "both",
    dry_run: bool = False,
    force: bool = False,
    seed_video_id: str = "",
    story_mode: str = "auto",
    enable_gpu: bool = False,
    wait: bool = True,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    skip_if_active: bool = False,
) -> dict[str, Any]:
    """Push code + encrypted runtime env + private Kaggle worker kernel and optionally wait."""
    if kind not in {"short", "long", "both"}:
        raise ValueError(f"Unsupported kind: {kind!r}")
    run_env = _load_kaggle_env()
    username = detect_kaggle_username(run_env)
    kbin = _kaggle_bin()
    kernel_slug = GPU_WORKER_KERNEL_SLUG if enable_gpu else WORKER_KERNEL_SLUG
    kernel_id = f"{username}/{kernel_slug}"
    if skip_if_active:
        try:
            chk_st = subprocess.run(
                [kbin, "kernels", "status", kernel_id],
                env=run_env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            chk_txt = (chk_st.stdout or chk_st.stderr or "").strip()
            chk_low = chk_txt.lower()
            if chk_st.returncode == 0 and (
                "kernelworkerstatus.running" in chk_low
                or "kernelworkerstatus.queued" in chk_low
                or '"running"' in chk_low
                or '"queued"' in chk_low
            ):
                return {"status": "SKIPPED_ACTIVE", "kernel_id": kernel_id, "kernel_status": chk_txt}
        except Exception:
            pass
    job_id = uuid.uuid4().hex
    key_bytes = secrets.token_bytes(32)
    key_b64 = base64.b64encode(key_bytes).decode("ascii")
    secrets_map = _collect_full_runtime_secrets()

    temp_root = DATA_ROOT / "temp"
    temp_root.mkdir(parents=True, exist_ok=True)
    code_ds_id, code_sha = stage_and_push_code_dataset(
        username,
        job_id=job_id,
        secrets_map=secrets_map,
        key_bytes=key_bytes,
        temp_dir=temp_root,
        env=run_env,
    )
    queue_ds_id = f"{username}/{QUEUE_DATASET_SLUG}"

    with tempfile.TemporaryDirectory(prefix="klip_cloud_kernel_", dir=temp_root) as tmp:
        stage = Path(tmp)
        kmeta = build_kernel_metadata(
            username,
            code_ds_id=code_ds_id,
            queue_ds_id=queue_ds_id,
            enable_gpu=enable_gpu,
        )
        (stage / "kernel-metadata.json").write_text(json.dumps(kmeta, indent=2), encoding="utf-8")
        (stage / "run_klippingsa_cloud_worker.py").write_text(
            build_cloud_worker_script(
                job_id=job_id,
                expected_code_sha256=code_sha,
                key_b64=key_b64,
                kind=kind,
                dry_run=dry_run,
                force=force,
                seed_video_id=seed_video_id.strip(),
                story_mode=story_mode.strip() or "auto",
            ),
            encoding="utf-8",
        )
        push = subprocess.run(
            [kbin, "kernels", "push", "-p", str(stage)],
            env=run_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        push_out = f"{push.stderr or ''}\n{push.stdout or ''}".strip()
        if push.returncode != 0 or "kernel push error" in push_out.lower():
            raise RuntimeError(f"KLIP_CLOUD_KERNEL_PUSH_FAILED: {push_out[:350]}")

    dispatch_info: dict[str, Any] = {
        "status": "DISPATCHED",
        "job_id": job_id,
        "kernel_id": kernel_id,
        "code_ds_id": code_ds_id,
        "queue_ds_id": queue_ds_id,
        "kind": kind,
        "dry_run": dry_run,
        "enable_gpu": enable_gpu,
    }
    if not wait:
        return dispatch_info

    out_dir = DATA_ROOT / "reports" / f"kaggle_cloud_{job_id[:12]}"
    return poll_kaggle_worker(
        kernel_id=kernel_id,
        expected_job_id=job_id,
        out_dir=out_dir,
        dispatch_info=dispatch_info,
        timeout_s=timeout_s,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run KlippingSA Shorts/Long-Form on private Kaggle GPU worker.")
    parser.add_argument("--kind", choices=("short", "long", "both"), default="both")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--seed-video-id", default="")
    parser.add_argument("--story-mode", default="auto")
    parser.add_argument("--gpu", action="store_true", help="Opt in to Kaggle GPU (may wait in GPU queue)")
    parser.add_argument("--no-gpu", action="store_true", help="Deprecated alias; CPU is already default")
    parser.add_argument("--no-wait", action="store_true")
    parser.add_argument("--skip-if-active", action="store_true", help="Skip pushing if worker kernel is already QUEUED or RUNNING")
    parser.add_argument("--attach", action="store_true", help="Attach and poll the currently pushed worker without re-pushing")
    parser.add_argument("--timeout-s", type=int, default=DEFAULT_TIMEOUT_S)
    args = parser.parse_args()

    use_gpu = bool(args.gpu and not args.no_gpu)
    if args.attach:
        res = poll_kaggle_worker(timeout_s=args.timeout_s)
    else:
        res = run_kaggle_cloud_cycle(
            kind=args.kind,
            dry_run=args.dry_run,
            force=args.force,
            seed_video_id=args.seed_video_id,
            story_mode=args.story_mode,
            enable_gpu=use_gpu,
            wait=not args.no_wait,
            timeout_s=args.timeout_s,
            skip_if_active=bool(args.skip_if_active),
        )
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
