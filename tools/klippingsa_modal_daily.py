"""Dedicated Modal schedule for prepared KlippingSA review batches."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import zipfile

import modal

from tools import klippingsa_modal_render as renderer

NAME = "klippingsa-dev-daily"
VOLUME_NAME = "klippingsa-dev-review-queue"
QUEUE_MOUNT = "/mnt/klippingsa_daily"
MAX_STORAGE_BYTES = 16 * 1024**3
app = modal.App(NAME, include_source=False)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
image = modal.Image.debian_slim(python_version="3.11").apt_install("ffmpeg", "fonts-dejavu-core").pip_install("pillow")
for local_file, remote_file in renderer._modal_bootstrap_files():
    image = image.add_local_file(str(local_file), remote_path=remote_file, copy=True)


@app.function(
    image=image, volumes={QUEUE_MOUNT: volume},
    schedule=modal.Cron("0 8,15 * * *", timezone="Africa/Johannesburg"),
    cpu=(4, 4), memory=(8192, 8192), timeout=900, retries=0,
    max_containers=1, scaledown_window=2, block_network=True, serialized=True,
)
def tick():
    """Resume a committed queue independently of the submitting PC."""
    from tools.klippingsa_modal_render import MAX_BUNDLE_BYTES, sha256_file

    def _atomic_json(path, value):
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
        temporary.replace(path)

    volume.reload()
    queue_root = Path(QUEUE_MOUNT)
    today = datetime.now(timezone(timedelta(hours=2))).date().isoformat()
    queue = queue_root / "queue"
    results = queue_root / "results"
    state = queue_root / "state"
    for folder in (queue, results, state):
        folder.mkdir(exist_ok=True)
    daily_receipt = state / f"day-{today}.json"
    if daily_receipt.exists():
        return json.loads(daily_receipt.read_text(encoding="utf-8"))
    for bundle in sorted(queue.glob("*.zip")):
        job = bundle.stem
        if not re.fullmatch(r"[a-f0-9]{64}", job) or (results / f"{job}.zip").exists():
            continue
        attempt_file = state / f"job-{job}.json"
        previous = json.loads(attempt_file.read_text(encoding="utf-8")) if attempt_file.exists() else {}
        attempts = previous.get("attempts", 0)
        if attempts >= 2:
            continue
        stored = sum(path.stat().st_size for path in queue_root.rglob("*") if path.is_file())
        if stored + MAX_BUNDLE_BYTES > MAX_STORAGE_BYTES:
            return {"status": "HOLD_STORAGE_LIMIT", "date": today}
        if bundle.stat().st_size > MAX_BUNDLE_BYTES or sha256_file(bundle) != job:
            _atomic_json(attempt_file, {"status": "HOLD_BUNDLE_HASH", "attempts": 2})
            volume.commit()
            continue
        try:
            with zipfile.ZipFile(bundle) as archive:
                projects = sorted(json.loads(archive.read("bundle.json"))["projects"])
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            projects = []
        if projects != ["long", "short", "short"]:
                _atomic_json(attempt_file, {"status": "HOLD_PROJECT_COUNT", "attempts": 2})
                volume.commit()
                continue
        _atomic_json(attempt_file, {"status": "RUNNING", "attempts": attempts + 1, "date": today})
        volume.commit()
        try:
            output = renderer.render_daily_bundle(bundle, job, results, expected_formats=projects)
            receipt = {"status": "REVIEW_READY", "date": today, "job_id": job,
                       **output, "result": f"results/{output['result']}",
                       "upload_enabled": False, "publish_enabled": False}
            _atomic_json(daily_receipt, receipt)
            volume.commit()
            return receipt
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            _atomic_json(attempt_file, {"status": "HOLD_RENDER", "attempts": attempts + 1,
                                        "date": today, "reason": str(exc)[-1200:]})
            volume.commit()
            return {"status": "HOLD_RENDER", "date": today, "job_id": job}
    return {"status": "WAITING_FOR_TOPIC", "date": today}


slot_image = image.add_local_file(
    str(Path(__file__).resolve().parents[1] / "klippingsa_daily_slots.py"),
    remote_path="/root/klippingsa_daily_slots.py", copy=True,
)


@app.function(
    image=slot_image, volumes={QUEUE_MOUNT: volume},
    schedule=(modal.Cron("*/15 12-23 * * *", timezone="Africa/Johannesburg")
              if os.environ.get("SA_BOT_KLIPPINGSA_SLOT_SCHEDULE") == "1" else None),
    cpu=(4, 4), memory=(8192, 8192), timeout=2700, retries=0,
    max_containers=1, scaledown_window=2, block_network=True, serialized=True,
)
def tick_slots():
    """Render independent prepared projects; only the authorized release worker can publish."""
    from klippingsa_daily_slots import JOB_ID, tick as slot_tick, write_checkpoint

    volume.reload()
    root = Path(QUEUE_MOUNT)
    slots_root = root / "slots"
    inbox = slots_root / "queue"
    results = slots_root / "results"
    state = slots_root / "state"
    for folder in (inbox, results, state):
        folder.mkdir(parents=True, exist_ok=True)

    def discover():
        for bundle in sorted(inbox.glob("*.zip")):
            if not JOB_ID.fullmatch(bundle.stem) or bundle.stat().st_size > renderer.MAX_BUNDLE_BYTES:
                continue
            try:
                formats = renderer._validate_modal_bundle(bundle).get("projects")
            except (ValueError, OSError, KeyError, zipfile.BadZipFile):
                continue
            if formats in (["long"], ["short"]):
                yield {"job_id": bundle.stem, "kind": formats[0]}

    def render(job, kind):
        bundle = inbox / f"{job}.zip"
        receipt_path = results / f"{job}.json"
        if receipt_path.is_file():
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            output = results / f"{job}.zip"
            if output.is_file() and renderer.sha256_file(output) == receipt.get("sha256"):
                return receipt
            return {"status": "FAILED_FINAL", "reason": "STORED_RENDER_HASH_MISMATCH"}
        if not bundle.is_file() or renderer.sha256_file(bundle) != job:
            return {"status": "FAILED_FINAL", "reason": "BUNDLE_HASH_MISMATCH"}
        if renderer._validate_modal_bundle(bundle).get("projects") != [kind]:
            return {"status": "FAILED_FINAL", "reason": "BUNDLE_FORMAT_MISMATCH"}
        stored = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
        if stored + renderer.MAX_BUNDLE_BYTES > MAX_STORAGE_BYTES:
            return {"status": "RETRY_LATER", "reason": "HOLD_STORAGE_LIMIT"}
        attempt_path = state / f"{job}.json"
        count = json.loads(attempt_path.read_text(encoding="utf-8"))["attempts"] if attempt_path.is_file() else 0
        if count >= 2:
            return {"status": "FAILED_FINAL", "reason": "RENDER_ATTEMPTS_EXHAUSTED"}
        write_checkpoint(attempt_path, {"attempts": count + 1})
        volume.commit()
        try:
            output = renderer.render_daily_bundle(bundle, job, results, expected_formats=[kind])
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "RETRY_LATER", "reason": type(exc).__name__}
        receipt = {"status": "REVIEW_READY", **output}
        write_checkpoint(receipt_path, receipt)
        volume.commit()
        return receipt

    return slot_tick(state / "calendar.json", discover=discover, render=render,
                     lookup=lambda _: None, checkpoint=volume.commit)
