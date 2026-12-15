"""Private, opt-in Modal GPU synthesis for the frozen Chatterbox voice.

The normal path remains local. This module is imported only when
``SA_BOT_MODAL_TTS=1`` and keeps one bounded Modal app context open for a
manifest so a warm T4 can serve all missing narration chunks in that batch.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

MODEL_REPO = "ResembleAI/chatterbox"
MODEL_REVISION = "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18"
DEFAULT_REFERENCE_PATH = Path(__file__).resolve().parents[1] / "styles" / "voice_references" / "bulel_new_20261118_conditioning.wav"
DEFAULT_REFERENCE_SHA256 = "136874458af759b3bb9939b87dded079011358c94b5476cdb8d41d1039b73282"
_APP_NAME = "sa-viral-bot-chatterbox-offload"
_MAX_TEXT_CHARS = 220
_MAX_REFERENCE_BYTES = 8 * 1024 * 1024
_MAX_REQUESTS_PER_BATCH = 250
_MAX_BATCH_SECONDS = 1200
_MAX_QUEUE_WAIT_SECONDS = 300
# Modal request identifiers, in preference order. The worker validates the
# returned NVIDIA device label separately because Modal's A10 can report A10G.
_ALLOWED_GPU_NAMES = ("T4", "L4", "A10")
_GPU_CLASS_PATTERN = re.compile(r"(?<![A-Z0-9])(?P<class>A10G|A10|L4|T4)(?![A-Z0-9])", re.IGNORECASE)


def _gpu_hardware_class(gpu_name: str) -> str | None:
    """Return an exact supported GPU token; never accept a larger-name substring."""
    match = _GPU_CLASS_PATTERN.search(str(gpu_name or ""))
    return match.group("class").upper() if match else None

try:
    import modal
except ImportError:  # pragma: no cover - exercised only on opt-in
    modal = None

_MODEL = None
_VC_MODEL = None

if modal is not None:  # Importing the module never starts a remote container.
    _image = (
        modal.Image.debian_slim(python_version="3.11")
        .apt_install("ffmpeg")
        .pip_install(
            "chatterbox-tts==0.1.7",
            "torch==2.6.0",
            "torchaudio==2.6.0",
            "transformers==5.2.0",
            "diffusers==0.29.0",
            "numpy==1.26.4",
        )
        .env({
            "SA_BOT_NO_UPLOAD": "1",
            "SA_BOT_NO_PUBLISH": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
    )
    _app = modal.App(_APP_NAME, include_source=False)
    _hf_cache_vol = modal.Volume.from_name("paper-trail-hf-cache", create_if_missing=True) if hasattr(modal, "Volume") else None
    _hf_volumes = {"/root/.cache/huggingface": _hf_cache_vol} if _hf_cache_vol is not None else {}

    @_app.function(
        image=_image,
        serialized=True,
        include_source=False,
        gpu=list(_ALLOWED_GPU_NAMES),
        cpu=2,
        memory=8192,
        timeout=1200,
        max_containers=1,
        scaledown_window=60,
        volumes=_hf_volumes,
        env={"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1"},
    )
    def _modal_synthesize(
        text: str,
        reference_wav: bytes,
        reference_sha256: str,
        voice_settings: dict[str, float],
        model_revision: str,
    ) -> dict[str, Any]:
        """Run standard Chatterbox TTS on an approved CUDA GPU and return one WAV."""
        global _MODEL
        started = time.monotonic()
        import re
        import torch
        from chatterbox.tts import ChatterboxTTS
        from huggingface_hub import hf_hub_download

        if (os.environ.get("SA_BOT_NO_UPLOAD") != "1"
                or os.environ.get("SA_BOT_NO_PUBLISH") != "1"):
            raise RuntimeError("SAFETY_LOCKS_REQUIRED")
        if model_revision != MODEL_REVISION:
            raise ValueError("CHATTERBOX_MODEL_REVISION_MISMATCH")
        if not torch.cuda.is_available():
            raise RuntimeError("MODAL_CHATTERBOX_CUDA_REQUIRED")
        device = "cuda"
        gpu_name = torch.cuda.get_device_name(0)
        def gpu_hardware_class(name: str) -> str | None:
            match = re.search(
                r"(?<![A-Z0-9])(?P<class>A10G|A10|L4|T4)(?![A-Z0-9])",
                str(name or ""),
                flags=re.IGNORECASE,
            )
            return match.group("class").upper() if match else None

        gpu_class = gpu_hardware_class(gpu_name)
        if gpu_class is None:
            raise RuntimeError("MODAL_CHATTERBOX_EXPECTED_T4_L4_OR_A10:" + gpu_name)
        if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT_CHARS:
            raise ValueError("CHATTERBOX_TEXT_CONTRACT_FAILED")
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_REFERENCE_SIZE_CONTRACT_FAILED")
        actual_ref_hash = hashlib.sha256(reference_wav).hexdigest()
        if actual_ref_hash != reference_sha256:
            raise ValueError("CHATTERBOX_REFERENCE_HASH_MISMATCH")
        cfg_weight = float(voice_settings["cfg_weight"])
        exaggeration = float(voice_settings["exaggeration"])
        if not (0.0 <= cfg_weight <= 1.0 and 0.0 <= exaggeration <= 1.0):
            raise ValueError("CHATTERBOX_VOICE_SETTINGS_OUT_OF_RANGE")

        if _MODEL is None:
            print("MODAL_CHATTERBOX_STAGE=model_download_start", flush=True)
            files = ("ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt")
            paths = [
                hf_hub_download(repo_id=MODEL_REPO, filename=name, revision=MODEL_REVISION)
                for name in files
            ]
            snapshot = Path(paths[0]).parent
            if any(Path(path).parent != snapshot for path in paths):
                raise RuntimeError("CHATTERBOX_MODEL_SNAPSHOT_MISMATCH")
            print("MODAL_CHATTERBOX_STAGE=model_load_start", flush=True)
            _MODEL = ChatterboxTTS.from_local(snapshot, device=device)
            print("MODAL_CHATTERBOX_STAGE=model_ready", flush=True)
        elif getattr(_MODEL, "device", None) != device:
            raise RuntimeError("CHATTERBOX_MODEL_DEVICE_MISMATCH")

        with tempfile.TemporaryDirectory(prefix="sa-chatterbox-") as temp_dir:
            reference_path = Path(temp_dir) / "approved_reference.wav"
            output_path = Path(temp_dir) / "narration.wav"
            reference_path.write_bytes(reference_wav)
            print("MODAL_CHATTERBOX_STAGE=generate_start", flush=True)
            audio = _MODEL.generate(
                text,
                audio_prompt_path=str(reference_path),
                exaggeration=exaggeration,
                cfg_weight=cfg_weight,
            )
            import torchaudio

            if not isinstance(audio, torch.Tensor) or audio.numel() == 0:
                raise RuntimeError("CHATTERBOX_EMPTY_GPU_AUDIO")
            audio = audio.detach()
            if not torch.isfinite(audio).all():
                raise RuntimeError("CHATTERBOX_NONFINITE_GPU_AUDIO")
            if audio.ndim == 1:
                audio = audio.unsqueeze(0)
            if audio.ndim != 2 or audio.shape[0] != 1:
                raise RuntimeError("CHATTERBOX_GPU_AUDIO_CHANNEL_CONTRACT_FAILED")
            torchaudio.save(
                str(output_path),
                audio.cpu(),
                int(_MODEL.sr),
                format="wav",
                encoding="PCM_S",
                bits_per_sample=16,
            )
            wav_bytes = output_path.read_bytes()
            with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
                sample_rate = wav.getframerate()
                frames = wav.getnframes()
                channels = wav.getnchannels()
            if sample_rate < 8000 or frames <= 0 or channels not in (1, 2):
                raise RuntimeError("CHATTERBOX_GPU_WAV_CONTRACT_FAILED")
            print("MODAL_CHATTERBOX_STAGE=generate_complete", flush=True)

        return {
            "status": "PASS",
            "engine": "ChatterboxTTS",
            "model_repo": MODEL_REPO,
            "model_revision": MODEL_REVISION,
            "device": device,
            "gpu_name": gpu_name,
            "gpu_class": gpu_class,
            "reference_sha256": actual_ref_hash,
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "voice_settings": {"cfg_weight": cfg_weight, "exaggeration": exaggeration},
            "sample_rate": sample_rate,
            "frames": frames,
            "channels": channels,
            "worker_elapsed_seconds": round(time.monotonic() - started, 3),
            "wav_sha256": hashlib.sha256(wav_bytes).hexdigest(),
            "wav_bytes": wav_bytes,
        }

    @_app.function(
        image=_image,
        serialized=True,
        include_source=False,
        gpu=list(_ALLOWED_GPU_NAMES),
        cpu=2,
        memory=8192,
        timeout=1200,
        max_containers=2,
        scaledown_window=60,
        volumes=_hf_volumes,
        env={"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1"},
    )
    def _modal_synthesize_batch(
        items: list[dict[str, str]],
        reference_wav: bytes,
        reference_sha256: str,
        voice_settings: dict[str, float],
        model_revision: str,
    ) -> list[dict[str, Any]]:
        """Load Chatterbox once on GPU with cached HF weights and synthesize a batch of chunks."""
        global _MODEL
        import re
        import torch
        import torchaudio
        from chatterbox.tts import ChatterboxTTS
        from huggingface_hub import hf_hub_download

        if (os.environ.get("SA_BOT_NO_UPLOAD") != "1"
                or os.environ.get("SA_BOT_NO_PUBLISH") != "1"):
            raise RuntimeError("SAFETY_LOCKS_REQUIRED")
        if model_revision != MODEL_REVISION:
            raise ValueError("CHATTERBOX_MODEL_REVISION_MISMATCH")
        if not torch.cuda.is_available():
            raise RuntimeError("MODAL_CHATTERBOX_CUDA_REQUIRED")
        device = "cuda"
        gpu_name = torch.cuda.get_device_name(0)
        m_gpu = re.search(r"(?<![A-Z0-9])(?P<class>A10G|A10|L4|T4)(?![A-Z0-9])", str(gpu_name or ""), re.I)
        gpu_class = m_gpu.group("class").upper() if m_gpu else None
        if gpu_class is None:
            raise RuntimeError("MODAL_CHATTERBOX_EXPECTED_T4_L4_OR_A10:" + gpu_name)
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_REFERENCE_SIZE_CONTRACT_FAILED")
        actual_ref_hash = hashlib.sha256(reference_wav).hexdigest()
        if actual_ref_hash != reference_sha256:
            raise ValueError("CHATTERBOX_REFERENCE_HASH_MISMATCH")
        cfg_weight = float(voice_settings["cfg_weight"])
        exaggeration = float(voice_settings["exaggeration"])
        if not (0.0 <= cfg_weight <= 1.0 and 0.0 <= exaggeration <= 1.0):
            raise ValueError("CHATTERBOX_VOICE_SETTINGS_OUT_OF_RANGE")

        if _MODEL is None:
            print("MODAL_CHATTERBOX_STAGE=model_download_start", flush=True)
            files = ("ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt")
            paths = [hf_hub_download(repo_id=MODEL_REPO, filename=name, revision=MODEL_REVISION) for name in files]
            snapshot = Path(paths[0]).parent
            if any(Path(p).parent != snapshot for p in paths):
                raise RuntimeError("CHATTERBOX_MODEL_SNAPSHOT_MISMATCH")
            _MODEL = ChatterboxTTS.from_local(snapshot, device=device)
            if _hf_cache_vol is not None:
                try:
                    _hf_cache_vol.commit()
                except Exception:
                    pass
            print("MODAL_CHATTERBOX_STAGE=model_ready", flush=True)
        elif getattr(_MODEL, "device", None) != device:
            raise RuntimeError("CHATTERBOX_MODEL_DEVICE_MISMATCH")

        outputs: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="sa-chatterbox-batch-") as temp_dir:
            reference_path = Path(temp_dir) / "approved_reference.wav"
            reference_path.write_bytes(reference_wav)
            for idx, item in enumerate(items or []):
                key = str(item.get("key") or f"item_{idx}")
                text = str(item.get("text") or "").strip()
                if not text or len(text) > _MAX_TEXT_CHARS:
                    raise ValueError("CHATTERBOX_TEXT_CONTRACT_FAILED")
                t_start = time.monotonic()
                audio = _MODEL.generate(
                    text,
                    audio_prompt_path=str(reference_path),
                    exaggeration=exaggeration,
                    cfg_weight=cfg_weight,
                )
                if not isinstance(audio, torch.Tensor) or audio.numel() == 0:
                    raise RuntimeError("CHATTERBOX_EMPTY_GPU_AUDIO")
                audio = audio.detach()
                if not torch.isfinite(audio).all():
                    raise RuntimeError("CHATTERBOX_NONFINITE_GPU_AUDIO")
                if audio.ndim == 1:
                    audio = audio.unsqueeze(0)
                if audio.ndim != 2 or audio.shape[0] != 1:
                    raise RuntimeError("CHATTERBOX_GPU_AUDIO_CHANNEL_CONTRACT_FAILED")
                out_p = Path(temp_dir) / f"out_{idx:04d}.wav"
                torchaudio.save(str(out_p), audio.cpu(), int(_MODEL.sr), format="wav", encoding="PCM_S", bits_per_sample=16)
                wav_bytes = out_p.read_bytes()
                with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                    sr, frames, ch = wf.getframerate(), wf.getnframes(), wf.getnchannels()
                if sr < 8000 or frames <= 0 or ch not in (1, 2):
                    raise RuntimeError("CHATTERBOX_GPU_WAV_CONTRACT_FAILED")
                wav_hash = hashlib.sha256(wav_bytes).hexdigest()
                receipt = {
                    "backend": "modal",
                    "status": "PASS",
                    "remote_execution": True,
                    "engine": "ChatterboxTTS",
                    "model_repo": MODEL_REPO,
                    "model_revision": MODEL_REVISION,
                    "device": device,
                    "gpu_name": gpu_name,
                    "gpu_class": gpu_class,
                    "reference_sha256": actual_ref_hash,
                    "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "text_chars": len(text),
                    "voice_settings": {"cfg_weight": cfg_weight, "exaggeration": exaggeration},
                    "sample_rate": sr,
                    "frames": frames,
                    "channels": ch,
                    "worker_elapsed_seconds": round(time.monotonic() - t_start, 3),
                    "wav_sha256": wav_hash,
                }
                outputs.append({"key": key, "wav_bytes": wav_bytes, "receipt": receipt})
        return outputs

    @_app.function(
        image=_image,
        serialized=True,
        include_source=False,
        gpu=list(_ALLOWED_GPU_NAMES),
        cpu=2,
        memory=8192,
        timeout=1200,
        max_containers=2,
        scaledown_window=60,
        volumes=_hf_volumes,
        env={"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1"},
    )
    def _modal_voice_convert_batch(
        items: list[dict[str, Any]],
        reference_wav: bytes,
        reference_sha256: str,
        model_revision: str,
    ) -> list[dict[str, Any]]:
        """Run ChatterboxVC on GPU to transfer South African guide speech into the owner's voice."""
        global _VC_MODEL
        import re
        import torch
        import torchaudio
        from chatterbox.vc import ChatterboxVC

        if (os.environ.get("SA_BOT_NO_UPLOAD") != "1"
                or os.environ.get("SA_BOT_NO_PUBLISH") != "1"):
            raise RuntimeError("SAFETY_LOCKS_REQUIRED")
        if model_revision != MODEL_REVISION:
            raise ValueError("CHATTERBOX_MODEL_REVISION_MISMATCH")
        if not torch.cuda.is_available():
            raise RuntimeError("MODAL_CHATTERBOX_CUDA_REQUIRED")
        device = "cuda"
        gpu_name = torch.cuda.get_device_name(0)
        m_gpu = re.search(r"(?<![A-Z0-9])(?P<class>A10G|A10|L4|T4)(?![A-Z0-9])", str(gpu_name or ""), re.I)
        gpu_class = m_gpu.group("class").upper() if m_gpu else None
        if gpu_class is None:
            raise RuntimeError("MODAL_CHATTERBOX_EXPECTED_T4_L4_OR_A10:" + gpu_name)
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_REFERENCE_SIZE_CONTRACT_FAILED")
        actual_ref_hash = hashlib.sha256(reference_wav).hexdigest()
        if actual_ref_hash != reference_sha256:
            raise ValueError("CHATTERBOX_REFERENCE_HASH_MISMATCH")

        if _VC_MODEL is None:
            print("MODAL_CHATTERBOX_VC_STAGE=model_load_start", flush=True)
            try:
                _VC_MODEL = ChatterboxVC.from_pretrained(device=device)
            except TypeError:
                _VC_MODEL = ChatterboxVC.from_pretrained(device)
            if _hf_cache_vol is not None:
                try:
                    _hf_cache_vol.commit()
                except Exception:
                    pass
            print("MODAL_CHATTERBOX_VC_STAGE=model_ready", flush=True)

        outputs: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="sa-chatterbox-vc-") as temp_dir:
            reference_path = Path(temp_dir) / "approved_reference.wav"
            reference_path.write_bytes(reference_wav)
            for idx, item in enumerate(items or []):
                key = str(item.get("key") or f"item_{idx}")
                src_wav = item.get("src_wav")
                text_sha = str(item.get("text_sha256") or "")
                if not isinstance(src_wav, (bytes, bytearray)) or len(src_wav) <= 44:
                    raise ValueError("CHATTERBOX_VC_SOURCE_WAV_INVALID")
                src_p = Path(temp_dir) / f"src_{idx:04d}.wav"
                src_p.write_bytes(bytes(src_wav))
                t_start = time.monotonic()
                audio = _VC_MODEL.generate(str(src_p), target_voice_path=str(reference_path))
                if not isinstance(audio, torch.Tensor) or audio.numel() == 0:
                    raise RuntimeError("CHATTERBOX_VC_EMPTY_GPU_AUDIO")
                audio = audio.detach()
                if not torch.isfinite(audio).all():
                    raise RuntimeError("CHATTERBOX_VC_NONFINITE_GPU_AUDIO")
                if audio.ndim == 1:
                    audio = audio.unsqueeze(0)
                if audio.ndim != 2 or audio.shape[0] != 1:
                    raise RuntimeError("CHATTERBOX_VC_AUDIO_CHANNEL_CONTRACT_FAILED")
                out_p = Path(temp_dir) / f"vc_out_{idx:04d}.wav"
                sr_vc = int(getattr(_VC_MODEL, "sr", 24000) or 24000)
                torchaudio.save(str(out_p), audio.cpu(), sr_vc, format="wav", encoding="PCM_S", bits_per_sample=16)
                wav_bytes = out_p.read_bytes()
                with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                    sr, frames, ch = wf.getframerate(), wf.getnframes(), wf.getnchannels()
                if sr < 8000 or frames <= 0 or ch not in (1, 2):
                    raise RuntimeError("CHATTERBOX_VC_WAV_CONTRACT_FAILED")
                wav_hash = hashlib.sha256(wav_bytes).hexdigest()
                receipt = {
                    "backend": "modal",
                    "status": "PASS",
                    "remote_execution": True,
                    "engine": "chatterbox_vc_modal",
                    "guide_voice": str(item.get("guide_voice") or "en-ZA-LukeNeural"),
                    "model_repo": MODEL_REPO,
                    "model_revision": MODEL_REVISION,
                    "device": device,
                    "gpu_name": gpu_name,
                    "gpu_class": gpu_class,
                    "reference_sha256": actual_ref_hash,
                    "text_sha256": text_sha,
                    "text_chars": int(item.get("text_chars") or 0),
                    "sample_rate": sr,
                    "frames": frames,
                    "channels": ch,
                    "worker_elapsed_seconds": round(time.monotonic() - t_start, 3),
                    "wav_sha256": wav_hash,
                }
                outputs.append({"key": key, "wav_bytes": wav_bytes, "receipt": receipt})
        return outputs


class ModalChatterboxOffload:
    """One bounded private Modal app run, reused across one narration manifest."""

    def __init__(self) -> None:
        if modal is None:
            raise RuntimeError("MODAL_PACKAGE_REQUIRED_FOR_MODAL_TTS")
        if os.environ.get("SA_BOT_MODAL_TTS") != "1" and os.environ.get("SA_BOT_MODAL_CHATTERBOX") != "1":
            raise RuntimeError("MODAL_CHATTERBOX_REQUIRES_EXPLICIT_OPT_IN")
        if (os.environ.get("SA_BOT_NO_UPLOAD") != "1"
                or os.environ.get("SA_BOT_NO_PUBLISH") != "1"):
            raise RuntimeError("SAFETY_LOCKS_REQUIRED")
        self._context = _app.run()
        self._context.__enter__()
        self._closed = False
        self._started = time.monotonic()
        self._request_count = 0

    def synthesize(
        self,
        text: str,
        reference_path: str | Path,
        reference_sha256: str,
        voice_settings: dict[str, float],
        raw_wav_path: str | Path,
        receipt_path: str | Path,
    ) -> dict[str, Any]:
        if self._closed:
            raise RuntimeError("MODAL_CHATTERBOX_SESSION_CLOSED")
        if time.monotonic() - self._started >= _MAX_BATCH_SECONDS:
            raise RuntimeError("MODAL_CHATTERBOX_BATCH_TIME_LIMIT")
        if self._request_count >= _MAX_REQUESTS_PER_BATCH:
            raise RuntimeError("MODAL_CHATTERBOX_BATCH_REQUEST_LIMIT")
        reference_path = Path(reference_path)
        reference_wav = reference_path.read_bytes()
        if hashlib.sha256(reference_wav).hexdigest() != reference_sha256:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_HASH_MISMATCH")
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_SIZE_CONTRACT_FAILED")

        function_call = _modal_synthesize.spawn(
            text,
            reference_wav,
            reference_sha256,
            dict(voice_settings),
            MODEL_REVISION,
        )
        remaining = max(1, int(_MAX_BATCH_SECONDS - (time.monotonic() - self._started)))
        wait_timeout = min(_MAX_QUEUE_WAIT_SECONDS, remaining)
        try:
            result = function_call.get(timeout=wait_timeout)
        except TimeoutError as exc:
            try:
                function_call.cancel(terminate_containers=True)
            except Exception:
                pass
            raise RuntimeError("MODAL_CHATTERBOX_REMOTE_WAIT_TIMEOUT") from exc
        self._request_count += 1
        wav_bytes = result.pop("wav_bytes", None)
        if result.get("status") != "PASS" or not isinstance(wav_bytes, bytes):
            raise RuntimeError("MODAL_CHATTERBOX_INVALID_REMOTE_RESULT")
        wav_hash = hashlib.sha256(wav_bytes).hexdigest()
        if result.get("wav_sha256") != wav_hash:
            raise RuntimeError("MODAL_CHATTERBOX_OUTPUT_HASH_MISMATCH")
        if result.get("reference_sha256") != reference_sha256:
            raise RuntimeError("MODAL_CHATTERBOX_REMOTE_REFERENCE_HASH_MISMATCH")
        if result.get("text_sha256") != hashlib.sha256(text.encode("utf-8")).hexdigest():
            raise RuntimeError("MODAL_CHATTERBOX_REMOTE_TEXT_HASH_MISMATCH")
        expected_settings = {
            "cfg_weight": float(voice_settings["cfg_weight"]),
            "exaggeration": float(voice_settings["exaggeration"]),
        }
        if (result.get("model_repo") != MODEL_REPO
                or result.get("model_revision") != MODEL_REVISION
                or result.get("device") != "cuda"
                or _gpu_hardware_class(str(result.get("gpu_name", ""))) is None
                or result.get("gpu_class") != _gpu_hardware_class(str(result.get("gpu_name", "")))
                or result.get("voice_settings") != expected_settings):
            raise RuntimeError("MODAL_CHATTERBOX_REMOTE_PROVENANCE_MISMATCH")

        raw_wav_path = Path(raw_wav_path)
        raw_wav_path.parent.mkdir(parents=True, exist_ok=True)
        temp_wav = raw_wav_path.with_suffix(raw_wav_path.suffix + ".tmp")
        temp_wav.write_bytes(wav_bytes)
        with wave.open(str(temp_wav), "rb") as wav:
            if (wav.getframerate() != result.get("sample_rate")
                    or wav.getnframes() != result.get("frames")
                    or wav.getnchannels() != result.get("channels")):
                temp_wav.unlink(missing_ok=True)
                raise RuntimeError("MODAL_CHATTERBOX_OUTPUT_METADATA_MISMATCH")
        temp_wav.replace(raw_wav_path)

        receipt = {key: value for key, value in result.items() if key != "wav_bytes"}
        receipt.update({
            "backend": "modal",
            "status": "PASS",
            "remote_execution": True,
            "reference_path_local": str(reference_path),
            "text_chars": len(text),
            "wav_path_local": str(raw_wav_path),
            "wav_sha256": wav_hash,
        })
        receipt_path = Path(receipt_path)
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        temp_receipt = receipt_path.with_suffix(receipt_path.suffix + ".tmp")
        import json

        temp_receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp_receipt.replace(receipt_path)
        return receipt

    def synthesize_batch(
        self,
        items: list[dict[str, str]],
        reference_path: str | Path,
        reference_sha256: str,
        voice_settings: dict[str, float],
    ) -> list[dict[str, Any]]:
        """Synthesize a list of {'key','text'} items via warm GPU batch calls."""
        if self._closed:
            raise RuntimeError("MODAL_CHATTERBOX_SESSION_CLOSED")
        if not items:
            return []
        reference_path = Path(reference_path)
        reference_wav = reference_path.read_bytes()
        if hashlib.sha256(reference_wav).hexdigest() != reference_sha256:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_HASH_MISMATCH")
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_SIZE_CONTRACT_FAILED")

        expected_settings = {
            "cfg_weight": float(voice_settings["cfg_weight"]),
            "exaggeration": float(voice_settings["exaggeration"]),
        }
        all_rows: list[dict[str, Any]] = []
        for start in range(0, len(items), 40):
            chunk = [
                {"key": str(it["key"]), "text": str(it["text"]).strip()}
                for it in items[start:start + 40]
                if str(it.get("text") or "").strip()
            ]
            if not chunk:
                continue
            rows = _modal_synthesize_batch.remote(
                chunk,
                reference_wav,
                reference_sha256,
                expected_settings,
                MODEL_REVISION,
            )
            for row in rows or []:
                wav_bytes = row.get("wav_bytes")
                rec = row.get("receipt") or {}
                if (
                    rec.get("status") != "PASS"
                    or not isinstance(wav_bytes, (bytes, bytearray))
                    or rec.get("wav_sha256") != hashlib.sha256(wav_bytes).hexdigest()
                    or rec.get("reference_sha256") != reference_sha256
                    or rec.get("model_revision") != MODEL_REVISION
                    or _gpu_hardware_class(str(rec.get("gpu_name", ""))) is None
                    or rec.get("voice_settings") != expected_settings
                ):
                    raise RuntimeError("MODAL_CHATTERBOX_REMOTE_PROVENANCE_MISMATCH")
                rec["reference_path_local"] = str(reference_path)
                all_rows.append(row)
            self._request_count += 1
        return all_rows

    def synthesize_sa_vc_batch(
        self,
        items: list[dict[str, str]],
        reference_path: str | Path,
        reference_sha256: str,
        *,
        guide_voice: str = "en-ZA-LukeNeural",
        rate: str | None = None,
        pitch: str = "-2Hz",
    ) -> list[dict[str, Any]]:
        """Synthesize natural South African guide speech via edge_tts then convert to owner voice on Modal T4."""
        eff_rate = rate if rate is not None else os.environ.get("PAPER_TRAIL_VOICE_RATE", "-12%")
        if self._closed:
            raise RuntimeError("MODAL_CHATTERBOX_SESSION_CLOSED")
        if not items:
            return []
        reference_path = Path(reference_path)
        reference_wav = reference_path.read_bytes()
        if hashlib.sha256(reference_wav).hexdigest() != reference_sha256:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_HASH_MISMATCH")
        if not reference_wav or len(reference_wav) > _MAX_REFERENCE_BYTES:
            raise ValueError("CHATTERBOX_LOCAL_REFERENCE_SIZE_CONTRACT_FAILED")

        import asyncio
        import re
        import shutil
        import subprocess
        import edge_tts

        clean_items = [
            {"key": str(it["key"]), "text": str(it["text"]).strip()}
            for it in items
            if str(it.get("text") or "").strip()
        ]
        if not clean_items:
            return []

        async def _synth_all() -> dict[str, bytes]:
            out_wavs: dict[str, bytes] = {}
            td = tempfile.mkdtemp(prefix="sa-luke-guide-")
            tdp = Path(td)
            sem = asyncio.Semaphore(4)

            async def _one(idx: int, k: str, txt: str) -> None:
                safe_stem = re.sub(r"[^A-Za-z0-9_-]", "_", k)[:48] or f"item_{idx}"
                mp3_p = tdp / f"{safe_stem}_{idx}.mp3"
                wav_p = tdp / f"{safe_stem}_{idx}.wav"
                last_exc: Exception | None = None
                async with sem:
                    for attempt in range(3):
                        try:
                            comm = edge_tts.Communicate(txt, voice=guide_voice, rate=eff_rate, pitch=pitch)
                            await comm.save(str(mp3_p))
                            await asyncio.to_thread(
                                subprocess.run,
                                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3_p), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(wav_p)],
                                check=True,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE,
                            )
                            out_wavs[k] = wav_p.read_bytes()
                            return
                        except Exception as exc:
                            last_exc = exc
                            await asyncio.sleep(0.5 * (attempt + 1))
                    raise RuntimeError(f"EDGE_TTS_GUIDE_FAILED:{k}:{last_exc}")

            try:
                await asyncio.gather(*(_one(idx, it["key"], it["text"]) for idx, it in enumerate(clean_items)))
            finally:
                shutil.rmtree(td, ignore_errors=True)
            return out_wavs

        guide_wavs = asyncio.run(_synth_all())

        all_rows: list[dict[str, Any]] = []
        vc_jobs = [
            {
                "key": it["key"],
                "src_wav": guide_wavs[it["key"]],
                "text_sha256": hashlib.sha256(it["text"].encode("utf-8")).hexdigest(),
                "text_chars": len(it["text"]),
                "guide_voice": guide_voice,
            }
            for it in clean_items
        ]
        for start in range(0, len(vc_jobs), 40):
            chunk = vc_jobs[start:start + 40]
            rows = _modal_voice_convert_batch.remote(
                chunk,
                reference_wav,
                reference_sha256,
                MODEL_REVISION,
            )
            for row in rows or []:
                wav_bytes = row.get("wav_bytes")
                rec = row.get("receipt") or {}
                if (
                    rec.get("status") != "PASS"
                    or not isinstance(wav_bytes, (bytes, bytearray))
                    or rec.get("wav_sha256") != hashlib.sha256(wav_bytes).hexdigest()
                    or rec.get("reference_sha256") != reference_sha256
                    or rec.get("model_revision") != MODEL_REVISION
                    or _gpu_hardware_class(str(rec.get("gpu_name", ""))) is None
                ):
                    raise RuntimeError("MODAL_CHATTERBOX_VC_PROVENANCE_MISMATCH")
                rec["reference_path_local"] = str(reference_path)
                all_rows.append(row)
            self._request_count += 1
        return all_rows

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._context.__exit__(None, None, None)
