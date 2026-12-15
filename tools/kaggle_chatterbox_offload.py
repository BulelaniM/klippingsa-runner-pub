"""Headless Kaggle GPU batch offload for frozen Chatterbox voice synthesis.

Used automatically as failover when Modal GPU offload is disabled or hits its
spend limit, keeping the frozen paper_trail voice reference synced via a private
Kaggle dataset and executing GPU batch synthesis inside a private kernel.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VOICE_DATASET_SLUG = "paper-trail-voice-ref"
KERNEL_SLUG = "paper-trail-chatterbox-gpu"
DEFAULT_REF_PATH = ROOT / "styles" / "voice_references" / "bulel_new_20261118_conditioning.wav"
DEFAULT_REF_EXT = Path(r"D:\SA_Viral_Bot\Paper_Trail\voices\bulel_new_20261118_conditioning.wav")
DEFAULT_REF_SHA256 = "136874458af759b3bb9939b87dded079011358c94b5476cdb8d41d1039b73282"


def _resolve_reference_wav(expected_sha256: str = DEFAULT_REF_SHA256) -> Path:
    candidates = [
        DEFAULT_REF_EXT if os.name == "nt" else Path("/nonexistent"),
        DEFAULT_REF_PATH,
    ]
    for cand in candidates:
        if cand.is_file():
            digest = hashlib.sha256(cand.read_bytes()).hexdigest()
            if not expected_sha256 or digest == expected_sha256:
                return cand
    raise FileNotFoundError("Frozen paper_trail voice reference WAV missing or sha256 mismatch")


def detect_kaggle_username() -> str:
    """Resolve authenticated Kaggle username from env or `kaggle kernels list --mine`."""
    env_u = str(os.environ.get("KAGGLE_USERNAME") or "").strip()
    if env_u:
        return env_u
    proc = subprocess.run(
        ["kaggle", "kernels", "list", "--mine", "--page-size", "5"],
        capture_output=True,
        text=True,
        timeout=25,
    )
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_-]+)/[A-Za-z0-9_.-]+\b", line)
            if m:
                return m.group(1)
    cfg = subprocess.run(["kaggle", "config", "view"], capture_output=True, text=True, timeout=15)
    m_u = re.search(r"username:\s*([A-Za-z0-9_-]+)", cfg.stdout or "")
    if m_u:
        return m_u.group(1)
    raise RuntimeError("KAGGLE_USERNAME_NOT_DETECTED")


def ensure_voice_dataset(username: str, ref_wav: Path) -> str:
    """Ensure `<username>/paper-trail-voice-ref` exists privately on Kaggle."""
    ds_id = f"{username}/{VOICE_DATASET_SLUG}"
    chk = subprocess.run(["kaggle", "datasets", "status", ds_id], capture_output=True, text=True, timeout=25)
    if chk.returncode == 0 and "ready" in (chk.stdout or "").lower():
        return ds_id

    with tempfile.TemporaryDirectory(prefix="kaggle_voice_ds_") as tmp:
        td = Path(tmp)
        shutil.copy2(ref_wav, td / "bulel_new_20261118_conditioning.wav")
        meta = {
            "title": "Paper Trail Voice Reference",
            "id": ds_id,
            "licenses": [{"name": "other"}],
        }
        (td / "dataset-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        # Try version first in case dataset exists in pending/non-ready state, else create
        if chk.returncode == 0:
            up = subprocess.run(
                ["kaggle", "datasets", "version", "-p", str(td), "-m", "Sync frozen voice reference", "--quiet"],
                capture_output=True,
                text=True,
                timeout=120,
            )
        else:
            up = subprocess.run(
                ["kaggle", "datasets", "create", "-p", str(td), "--quiet"],
                capture_output=True,
                text=True,
                timeout=120,
            )
        if up.returncode != 0:
            raise RuntimeError(f"KAGGLE_DATASET_PUSH_FAILED: {(up.stderr or up.stdout)[:300]}")
    # Wait briefly for Kaggle dataset readiness
    for _ in range(12):
        st = subprocess.run(["kaggle", "datasets", "status", ds_id], capture_output=True, text=True, timeout=20)
        if st.returncode == 0 and "ready" in (st.stdout or "").lower():
            return ds_id
        time.sleep(5)
    return ds_id


def build_kernel_script(items: list[dict[str, str]], reference_sha256: str, voice_settings: dict[str, Any]) -> str:
    """Generate deterministic Kaggle GPU worker script for Chatterbox batch synthesis."""
    payload_json = json.dumps(items, ensure_ascii=False)
    settings_json = json.dumps(
        {
            "exaggeration": float(voice_settings.get("exaggeration", 0.35)),
            "cfg_weight": float(voice_settings.get("cfg_weight", 0.72)),
        }
    )
    return f'''import hashlib, json, os, subprocess, sys, time
from pathlib import Path

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "chatterbox-tts==0.1.7", "transformers==5.2.0", "diffusers==0.29.0"])

import torch
import torchaudio
from chatterbox.tts import ChatterboxTTS

if not torch.cuda.is_available():
    raise RuntimeError("KAGGLE_CUDA_GPU_REQUIRED")

ITEMS = json.loads({payload_json!r})
VOICE_SETTINGS = json.loads({settings_json!r})
EXPECTED_SHA = {reference_sha256!r}

ref_candidates = list(Path("/kaggle/input").rglob("bulel_new_20261118_conditioning.wav"))
if not ref_candidates:
    raise FileNotFoundError("Voice reference WAV not found under /kaggle/input")
ref_path = ref_candidates[0]
actual_sha = hashlib.sha256(ref_path.read_bytes()).hexdigest()
if EXPECTED_SHA and actual_sha != EXPECTED_SHA:
    raise ValueError(f"Voice reference sha256 mismatch: {{actual_sha}} != {{EXPECTED_SHA}}")

model = ChatterboxTTS.from_pretrained(device="cuda")
gpu_name = torch.cuda.get_device_name(0)
out_dir = Path("/kaggle/working/wavs")
out_dir.mkdir(parents=True, exist_ok=True)

manifest = []
for row in ITEMS:
    key = str(row["key"])
    text = str(row["text"])
    t0 = time.monotonic()
    wav = model.generate(
        text,
        audio_prompt_path=str(ref_path),
        exaggeration=float(VOICE_SETTINGS["exaggeration"]),
        cfg_weight=float(VOICE_SETTINGS["cfg_weight"]),
    )
    wav_out = out_dir / f"{{key}}.wav"
    torchaudio.save(str(wav_out), wav.detach().cpu(), model.sr)
    manifest.append({{
        "key": key,
        "wav_rel": f"wavs/{{key}}.wav",
        "receipt": {{
            "backend": "kaggle_gpu",
            "gpu_name": gpu_name,
            "reference_sha256": actual_sha,
            "voice_settings": VOICE_SETTINGS,
            "duration_gen_s": round(time.monotonic() - t0, 3),
        }},
    }})

Path("/kaggle/working/manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print(f"KAGGLE_TTS_BATCH_DONE count={{len(manifest)}} gpu={{gpu_name}}")
'''


class KaggleChatterboxOffload:
    """Pushes and collects private Kaggle T4/P100 GPU Chatterbox TTS batches."""

    def __init__(self, username: str | None = None):
        self.username = username or detect_kaggle_username()

    def build_kernel_metadata(self, dataset_id: str) -> dict[str, Any]:
        return {
            "id": f"{self.username}/{KERNEL_SLUG}",
            "title": "Paper Trail Chatterbox GPU",
            "code_file": "run_tts_batch.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": "true",
            "enable_gpu": "true",
            "enable_internet": "true",
            "dataset_sources": [dataset_id],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }

    def synthesize_batch(
        self,
        items: list[dict[str, str]],
        reference_sha256: str = DEFAULT_REF_SHA256,
        voice_settings: dict[str, Any] | None = None,
        timeout_s: int = 900,
    ) -> list[dict[str, Any]]:
        if not items:
            return []
        voice_settings = voice_settings or {"exaggeration": 0.35, "cfg_weight": 0.72}
        ref_wav = _resolve_reference_wav(reference_sha256)
        ds_id = ensure_voice_dataset(self.username, ref_wav)
        kernel_id = f"{self.username}/{KERNEL_SLUG}"

        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="kaggle_tts_job_") as tmp:
            stage = Path(tmp) / "src"
            out_dir = Path(tmp) / "out"
            stage.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)

            (stage / "kernel-metadata.json").write_text(
                json.dumps(self.build_kernel_metadata(ds_id), indent=2),
                encoding="utf-8",
            )
            (stage / "run_tts_batch.py").write_text(
                build_kernel_script(items, reference_sha256, voice_settings),
                encoding="utf-8",
            )

            push = subprocess.run(["kaggle", "kernels", "push", "-p", str(stage)], capture_output=True, text=True, timeout=60)
            if push.returncode != 0:
                raise RuntimeError(f"KAGGLE_KERNEL_PUSH_FAILED: {(push.stderr or push.stdout)[:300]}")

            deadline = started + timeout_s
            final_status = ""
            while time.monotonic() < deadline:
                time.sleep(15)
                st = subprocess.run(["kaggle", "kernels", "status", kernel_id], capture_output=True, text=True, timeout=30)
                st_txt = (st.stdout or st.stderr or "").strip()
                low = st_txt.lower()
                if "complete" in low:
                    final_status = "complete"
                    break
                if "error" in low or "cancel" in low:
                    raise RuntimeError(f"KAGGLE_KERNEL_FAILED: {st_txt[:300]}")
            if final_status != "complete":
                raise RuntimeError(f"KAGGLE_KERNEL_TIMEOUT after {timeout_s}s")

            pull = subprocess.run(
                ["kaggle", "kernels", "output", kernel_id, "-p", str(out_dir), "--force"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if pull.returncode != 0:
                raise RuntimeError(f"KAGGLE_KERNEL_OUTPUT_FAILED: {(pull.stderr or pull.stdout)[:300]}")

            man_p = out_dir / "manifest.json"
            if not man_p.is_file():
                raise RuntimeError("KAGGLE_MANIFEST_MISSING")
            manifest = json.loads(man_p.read_text(encoding="utf-8"))
            results: list[dict[str, Any]] = []
            for entry in manifest:
                key = str(entry.get("key") or "")
                wav_p = out_dir / str(entry.get("wav_rel") or f"wavs/{key}.wav")
                if key and wav_p.is_file() and wav_p.stat().st_size > 1000:
                    results.append(
                        {
                            "key": key,
                            "wav_bytes": wav_p.read_bytes(),
                            "receipt": entry.get("receipt") or {},
                        }
                    )

        try:
            from tools.compute_adapter import ComputeQuotaLedger
            hours_used = max(0.01, (time.monotonic() - started) / 3600.0)
            ComputeQuotaLedger().record_usage("kaggle", round(hours_used, 3))
        except Exception:
            pass
        return results
