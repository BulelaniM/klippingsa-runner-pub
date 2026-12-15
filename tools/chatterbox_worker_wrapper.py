"""Run the frozen local Chatterbox worker with a low-peak CPU checkpoint loader.

The worker and exact voice tensors remain the pinned ones. This wrapper caps
Torch to one CPU thread and releases each T3 checkpoint mapping before S3Gen is
allocated, avoiding a retained 2 GB state dictionary during model startup.
"""
from __future__ import annotations

import gc
import os
import runpy
import sys
from pathlib import Path


def _trace(stage: str) -> None:
    if os.environ.get("CHANNEL_DIRECTOR_CHATTERBOX_DIAGNOSTICS") == "1":
        print(f"CHATTERBOX_WRAPPER_STAGE={stage}", file=sys.stderr, flush=True)


def _low_peak_from_local(cls, ckpt_dir, device):
    """Match Chatterbox's loader while dropping the copied T3 state before S3Gen."""
    from pathlib import Path

    import torch
    import chatterbox.tts as tts

    ckpt_dir = Path(ckpt_dir)
    map_location = torch.device("cpu") if device in ("cpu", "mps") else None

    ve = tts.VoiceEncoder()
    ve.load_state_dict(tts.load_file(ckpt_dir / "ve.safetensors"))
    ve.to(device).eval()

    _trace("T3:constructor:start")
    t3 = tts.T3()
    _trace("T3:load_file:start")
    t3_state = tts.load_file(ckpt_dir / "t3_cfg.safetensors")
    _trace("T3:load_file:done")
    if "model" in t3_state:
        t3_state = t3_state["model"][0]
    t3.load_state_dict(t3_state)
    t3.to(device).eval()
    del t3_state
    gc.collect()
    _trace("T3:checkpoint_released")

    _trace("S3Gen:constructor:start")
    s3gen = tts.S3Gen()
    _trace("S3Gen:load_file:start")
    s3gen.load_state_dict(tts.load_file(ckpt_dir / "s3gen.safetensors"), strict=False)
    s3gen.to(device).eval()
    _trace("S3Gen:weights_loaded")

    tokenizer = tts.EnTokenizer(str(ckpt_dir / "tokenizer.json"))
    conds = None
    builtin_voice = ckpt_dir / "conds.pt"
    if builtin_voice.exists():
        conds = tts.Conditionals.load(builtin_voice, map_location=map_location).to(device)
    return cls(t3, s3gen, ve, tokenizer, device, conds=conds)


def main() -> int:
    if os.environ.get("SA_BOT_NO_UPLOAD") != "1" or os.environ.get("SA_BOT_NO_PUBLISH") != "1":
        raise SystemExit("SAFETY_GUARD_VIOLATION: upload and publish locks must be enabled")
    original_worker = Path(os.environ["CHANNEL_DIRECTOR_CHATTERBOX_ORIGINAL_WORKER"]).resolve(strict=True)
    if not original_worker.is_file():
        raise SystemExit("EXISTING_CHATTERBOX_WORKER_MISSING")

    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("MKL_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    import torch

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.set_num_threads = lambda _requested: None
    torch.set_num_interop_threads = lambda _requested: None
    _trace("torch_thread_caps=1/1")

    import chatterbox.tts as tts

    tts.ChatterboxTTS.from_local = classmethod(_low_peak_from_local)
    _trace("from_local=low_peak_copy_and_release")
    worker_dir = str(original_worker.parent)
    if worker_dir not in sys.path:
        sys.path.insert(0, worker_dir)
    sys.argv[0] = str(original_worker)
    _trace("frozen_worker:start")
    runpy.run_path(str(original_worker), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
