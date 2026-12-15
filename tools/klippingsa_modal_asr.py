"""One admitted stateless KlippingSA Whisper-large-v3 Modal transcription."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time


PROFILE = "klipza5"
CHANNEL = "klippingsa"
MODEL = "Systran/faster-whisper-large-v3"
MODEL_REVISION = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
MODEL_ID = MODEL + "@" + MODEL_REVISION
IMAGE_MODEL_PATH = "/models/whisper-large-v3"
MAX_AUDIO_BYTES = 25_000_000
CUDA_RUNTIME_IMAGE = "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04"
ROOT = Path(__file__).resolve().parents[1]
_CUDA_RUNTIME_HANDLES = []


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _verify_cuda_runtime():
    """Load required CUDA runtime libraries before CTranslate2 is imported."""
    import ctypes

    global _CUDA_RUNTIME_HANDLES
    _CUDA_RUNTIME_HANDLES = []
    handles = []
    for library in ("libcublas.so.12", "libcudnn.so.9"):
        try:
            handles.append(ctypes.CDLL(library, mode=ctypes.RTLD_GLOBAL))
        except OSError:
            raise RuntimeError("MODAL_ASR_CUDA_RUNTIME_LIBRARY_MISSING:" + library) from None
    _CUDA_RUNTIME_HANDLES = handles


def build_worker_image(modal, worker_path):
    """Explicit CUDA 12/cuDNN 9 runtime plus the pinned offline model."""
    image = (modal.Image.from_registry(CUDA_RUNTIME_IMAGE, add_python="3.11")
        .entrypoint([])
        .apt_install("ffmpeg", "libgomp1")
        .pip_install("faster-whisper==1.2.1", "huggingface-hub==0.36.0")
        .run_commands("python -c \"from huggingface_hub import snapshot_download; "
            "snapshot_download('" + MODEL + "', revision='" + MODEL_REVISION + "', "
            "local_dir='" + IMAGE_MODEL_PATH + "')\""))
    return image.add_local_file(str(Path(worker_path).resolve()),
        remote_path="/root/klippingsa_modal_asr.py", copy=True)


def build_cpu_worker_image(modal, worker_path):
    """CPU Debian runtime plus the pinned offline Whisper-large-v3 model (no GPU card required)."""
    image = (modal.Image.debian_slim(python_version="3.11")
        .apt_install("ffmpeg", "libgomp1")
        .pip_install("faster-whisper==1.2.1", "huggingface-hub==0.36.0")
        .run_commands("python -c \"from huggingface_hub import snapshot_download; "
            "snapshot_download('" + MODEL + "', revision='" + MODEL_REVISION + "', "
            "local_dir='" + IMAGE_MODEL_PATH + "')\""))
    return image.add_local_file(str(Path(worker_path).resolve()),
        remote_path="/root/klippingsa_modal_asr.py", copy=True)


def transcribe_worker(payload: dict) -> dict:
    """Modal function body; only stateless audio bytes cross the boundary."""
    import tempfile

    if not isinstance(payload, dict) or payload.get("channel") != CHANNEL:
        raise ValueError("MODAL_ASR_CHANNEL_REJECTED")
    source_sha = payload.get("source_sha256")
    if not isinstance(source_sha, str) or len(source_sha) != 64 or any(
            char not in "0123456789abcdef" for char in source_sha.lower()):
        raise ValueError("MODAL_ASR_SOURCE_HASH_INVALID")
    raw = payload.get("audio")
    expected_audio_sha = payload.get("audio_sha256")
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_AUDIO_BYTES:
        raise ValueError("MODAL_ASR_AUDIO_SIZE_REJECTED")
    actual_audio_sha = _sha(raw)
    if actual_audio_sha != expected_audio_sha:
        raise ValueError("MODAL_ASR_AUDIO_HASH_MISMATCH")

    use_cpu = payload.get("device") == "cpu"
    if not use_cpu:
        _verify_cuda_runtime()
    from faster_whisper import WhisperModel

    started = time.perf_counter()
    if use_cpu:
        model = WhisperModel(IMAGE_MODEL_PATH, device="cpu", compute_type="int8",
                             cpu_threads=4, local_files_only=True)
    else:
        model = WhisperModel(IMAGE_MODEL_PATH, device="cuda", compute_type="float16",
                             cpu_threads=4, local_files_only=True)
    with tempfile.NamedTemporaryFile(suffix=".flac") as audio_file:
        audio_file.write(raw)
        audio_file.flush()
        transcribe_kwargs = {"language": None, "word_timestamps": True,
                             "condition_on_previous_text": True, "vad_filter": True}
        if use_cpu:
            transcribe_kwargs["beam_size"] = 2
        initial_prompt = payload.get("initial_prompt")
        if isinstance(initial_prompt, str) and initial_prompt.strip():
            cleaned_prompt = initial_prompt.strip()[:220]
            transcribe_kwargs["initial_prompt"] = cleaned_prompt
            transcribe_kwargs["condition_on_previous_text"] = False
            hotwords = cleaned_prompt.split("Today we discuss ", 1)[-1].rstrip(" .")
            if hotwords:
                transcribe_kwargs["hotwords"] = hotwords
        segments, info = model.transcribe(audio_file.name, **transcribe_kwargs)
        rows = []
        for segment in segments:
            words = []
            for word in segment.words or []:
                if float(word.end) > float(word.start):
                    words.append({"word": str(word.word), "text": str(word.word),
                                  "start": float(word.start), "end": float(word.end),
                                  "probability": float(word.probability)})
            if float(segment.end) > float(segment.start) and words:
                rows.append({"start": float(segment.start), "end": float(segment.end),
                             "text": str(segment.text).strip(), "words": words})
    elapsed = time.perf_counter() - started
    if not rows:
        raise ValueError("MODAL_ASR_NO_TIMESTAMPED_SPEECH")
    return {"status": "PASS", "channel": CHANNEL, "source_sha256": source_sha,
            "audio_sha256": actual_audio_sha, "worker_verified_audio_sha256": actual_audio_sha,
            "provider": "modal", "model": MODEL_ID, "asr_model": "faster-whisper-large-v3",
            "language": getattr(info, "language", None), "segments": rows,
            "actual_elapsed_seconds": float(elapsed)}


def _launch(args):
    sys.path.insert(0, str(ROOT))
    from klippingsa_provider_admission import admit
    from klippingsa_story_paths import Storage
    from tools.klippingsa_modal_render import _fresh_budget_snapshot

    store = Storage().configure_environment()
    use_cpu = os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR_CPU") == "1"
    snapshot_path = store.input(args.billing_snapshot)
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    _fresh_budget_snapshot(snapshot)
    admission = admit(channel=CHANNEL, provider="modal", snapshot=snapshot,
        seconds=600, cpu=4, memory_gib=8, gpu=None if use_cpu else "T4")
    if admission.get("paid_usage_authorized") is not False:
        raise ValueError("MODAL_ASR_PAID_USAGE_NOT_AUTHORIZED")

    # Configure the named isolated profile in this child process before Modal
    # SDK import; no Paper Trail profile or token environment is consulted.
    from tools.klippingsa_modal_profile import expected_workspace, profile_environment, status
    _, _, profile_env = profile_environment()
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"):
        os.environ.pop(key, None)
    os.environ.update({key: value for key, value in profile_env.items()
                       if key.startswith("MODAL_")})
    os.environ.update({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"})
    checked = status(verify=True)
    if checked.get("status") != "PASS" or checked.get("workspace") != expected_workspace():
        raise ValueError("MODAL_ASR_PROFILE_NOT_VERIFIED")

    import modal

    worker_file = Path(__file__).resolve()
    image = build_cpu_worker_image(modal, worker_file) if use_cpu else build_worker_image(modal, worker_file)
    app = modal.App("klippingsa-source-asr-cpu-v1" if use_cpu else "klippingsa-source-asr-v1",
                    include_source=False)
    fn_kwargs = {"image": image, "cpu": (4, 4), "memory": (8192, 8192),
                 "timeout": 600, "retries": 0, "max_containers": 1, "min_containers": 0,
                 "scaledown_window": 2, "block_network": True, "include_source": False,
                 "serialized": True}
    if not use_cpu:
        fn_kwargs["gpu"] = "T4"
    remote = app.function(**fn_kwargs)(transcribe_worker)
    audio_path = store.input(args.audio_path)
    raw = audio_path.read_bytes()
    payload = {"channel": CHANNEL, "source_sha256": args.source_sha256,
               "audio_sha256": args.audio_sha256, "audio": raw}
    if use_cpu:
        payload["device"] = "cpu"
    if getattr(args, "initial_prompt", "") and args.initial_prompt.strip():
        payload["initial_prompt"] = args.initial_prompt.strip()[:220]
    with app.run():
        result = remote.remote(payload)
    if not isinstance(result, dict):
        raise ValueError("MODAL_ASR_RESULT_INVALID")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


def main():
    if os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") != "1":
        raise RuntimeError("MODAL_ASR_EXPLICIT_OPT_IN_REQUIRED")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--invoke", action="store_true")
    parser.add_argument("--billing-snapshot", required=True)
    parser.add_argument("--audio-path", required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--audio-sha256", required=True)
    parser.add_argument("--initial-prompt", default="")
    args = parser.parse_args()
    if not args.invoke:
        raise ValueError("MODAL_ASR_EXPLICIT_INVOKE_REQUIRED")
    _launch(args)


if __name__ == "__main__":
    main()
