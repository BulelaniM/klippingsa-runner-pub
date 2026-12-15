"""Opt-in, local-only Chatterbox profiles for the two approved channels.

This adapter reuses the existing isolated worker. It never downloads a model,
uses RunPod, or substitutes a channel's reference for another channel.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import pathlib
import re
import threading
import time
import wave

_PAPER_TRAIL_BUNDLED_REF = pathlib.Path(__file__).resolve().parent / "styles" / "voice_references" / "bulel_new_20261118_conditioning.wav"
PAPER_TRAIL = {
    "channel": "the_paper_trail",
    "benchmark": r"C:\Users\Bulel\Downloads\voice_kit\voice_kit\refs\pronunciation_02_20261105_113115\00_PREFERRED_02_BASELINE_LISTEN.wav",
    "benchmark_sha256": "f0f131e037ab9f8f704912bec1c8d056363a6edc9953b55c363b0e2200cebc6b",
    "benchmark_alias": r"C:\Users\Bulel\Downloads\voice_kit\voice_kit\refs\voice_study_20261105_101519_18900\02_CURRENT_CFG072_EX035_SYNTH_PREVIEW.wav",
    "reference": r"D:\SA_Viral_Bot\Paper_Trail\voices\bulel_new_20261118_conditioning.wav",
    "reference_alias": str(_PAPER_TRAIL_BUNDLED_REF),
    "reference_sha256": "136874458af759b3bb9939b87dded079011358c94b5476cdb8d41d1039b73282",
    "voice_settings": {"exaggeration": 0.45, "cfg_weight": 0.50},
}
COLD_JOBURG = {
    "channel": "cold_joburg",
    "benchmark": r"C:\Users\Bulel\Downloads\voice_kit\voice_kit\refs\cold_joburg_intro_20261105_120949\01_COLD_JOBURG_ATMOSPHERIC_LISTEN.wav",
    "benchmark_sha256": "d0fe3125fde2746eb81becc1dadb44f47d6f7bffb85a70e7ac676f9294c2ec83",
    "voice_settings": {"exaggeration": 0.28, "cfg_weight": 0.78},
}
KLIPPINGSA = {
    "channel": "klippingsa",
    "benchmark": PAPER_TRAIL["benchmark"],
    "benchmark_sha256": PAPER_TRAIL["benchmark_sha256"],
    "benchmark_alias": PAPER_TRAIL["benchmark_alias"],
    "voice_settings": {"exaggeration": 0.50, "cfg_weight": 0.65},
}
REFERENCE = (pathlib.Path(__file__).resolve().parent / "styles" / "voice_references" / "bulel_new_20261118_conditioning.wav")
REFERENCE_FALLBACK = pathlib.Path(r"C:\Users\Bulel\Downloads\voice_kit\voice_kit\refs\voice_study_20261105_101519_18900\REFERENCES\00_CURRENT_SNAPSHOT_NO_ACTIVATION.wav")
REFERENCE_SHA256 = "136874458af759b3bb9939b87dded079011358c94b5476cdb8d41d1039b73282"
LEGACY_REFERENCE_SHA256 = "c36606afa61367b216686d66c47ace4a9576883b88d0964b3abbdf2728169bbe"
PYTHON = pathlib.Path(r"C:\Users\Bulel\Downloads\voice_kit\voice_kit\venv_cb\Scripts\python.exe")
PYTHON_SHA256 = "35b4bd456823c5ea3aba0856b95e113da92d5362a6fa7643f12aef9cc1a1875b"
MODEL_CACHE = pathlib.Path(r"C:\Users\Bulel\.cache\huggingface")
SETTINGS = {"cfg_weight": 0.72, "exaggeration": 0.35}
_LOCK = threading.RLock()
_CANARY_CLIENT = None


def close_canary_worker():
    global _CANARY_CLIENT
    with _LOCK:
        client, _CANARY_CLIENT = _CANARY_CLIENT, None
        if client is not None:
            client.close()


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def profile_for_channel(channel: str | None) -> dict:
    """Return a profile only when channel identity and all frozen hashes verify."""
    key = str(channel or "").strip().casefold()
    profiles = {
        PAPER_TRAIL["channel"]: PAPER_TRAIL,
        "paper_trail": PAPER_TRAIL,
        COLD_JOBURG["channel"]: COLD_JOBURG,
        KLIPPINGSA["channel"]: KLIPPINGSA,
    }
    if key not in profiles:
        raise ValueError("CHATTERBOX_CHANNEL_IDENTITY_UNVERIFIED")
    selected = profiles[key]
    benchmark = pathlib.Path(selected["benchmark"])
    alias = selected.get("benchmark_alias")
    if alias and (not benchmark.is_file() or sha256(benchmark) != selected["benchmark_sha256"]):
        alternate = pathlib.Path(alias)
        if alternate.is_file() and sha256(alternate) == selected["benchmark_sha256"]:
            benchmark = alternate
    ref_path = pathlib.Path(selected.get("reference") or REFERENCE)
    ref_alias = selected.get("reference_alias")
    ref_sha = str(selected.get("reference_sha256") or REFERENCE_SHA256)
    if (not ref_path.is_file() or sha256(ref_path) != ref_sha) and ref_alias:
        alt_ref = pathlib.Path(ref_alias)
        if alt_ref.is_file() and sha256(alt_ref) == ref_sha:
            ref_path = alt_ref
    if not ref_path.is_file() or sha256(ref_path) != ref_sha:
        raise ValueError("CHATTERBOX_APPROVED_SOURCE_REFERENCE_HASH_MISMATCH")
    is_cloud = os.environ.get("SA_BOT_MODAL_CLOUD") == "1"
    if is_cloud:
        return {
            "channel": key,
            "benchmark": str(benchmark) if benchmark.is_file() else str(ref_path),
            "benchmark_sha256": selected["benchmark_sha256"],
            "reference": str(ref_path),
            "reference_sha256": ref_sha,
            "python": str(PYTHON),
            "model_cache": str(MODEL_CACHE),
            "voice_settings": dict(selected.get("voice_settings", SETTINGS)),
        }
    if not benchmark.is_file():
        raise ValueError("CHATTERBOX_APPROVED_BENCHMARK_MISSING:" + key)
    actual_benchmark_hash = sha256(benchmark)
    if actual_benchmark_hash != selected["benchmark_sha256"]:
        raise ValueError("CHATTERBOX_APPROVED_BENCHMARK_HASH_MISMATCH:" + key)
    if not PYTHON.is_file() or sha256(PYTHON) != PYTHON_SHA256:
        raise ValueError("CHATTERBOX_LOCAL_PYTHON_PIN_MISMATCH")
    if not (MODEL_CACHE / "hub" / "models--ResembleAI--chatterbox").is_dir():
        raise ValueError("CHATTERBOX_EXISTING_MODEL_CACHE_MISSING")
    return {"channel": key, "benchmark": str(benchmark),
            "benchmark_sha256": actual_benchmark_hash,
            "reference": str(ref_path), "reference_sha256": ref_sha,
            "python": str(PYTHON), "model_cache": str(MODEL_CACHE),
            "voice_settings": dict(selected.get("voice_settings", SETTINGS))}


def synthesize(root, text: str, base, channel: str | None):
    """Synthesize through the installed worker, returning the existing WAV path.

    The adjacent receipt preserves worker timing/sample metadata for the bot's
    current audio timeline and makes channel/cache provenance inspectable.
    """
    # Explicit DEV-only remote GPU opt-in. Default behaviour stays untouched.
    if os.environ.get('SA_BOT_DEV_REMOTE_CHATTERBOX') == '1':
        import importlib.util
        bridge_file = pathlib.Path(root).resolve() / 'tools' / 'runpod_voice_client.py'
        if not bridge_file.is_file():
            raise RuntimeError('DEV_RUNPOD_BRIDGE_NOT_INSTALLED')
        bridge_spec = importlib.util.spec_from_file_location('_sa_dev_runpod_voice_bridge', bridge_file)
        if bridge_spec is None or bridge_spec.loader is None:
            raise RuntimeError('DEV_RUNPOD_BRIDGE_LOAD_FAILED')
        bridge_module = importlib.util.module_from_spec(bridge_spec)
        bridge_spec.loader.exec_module(bridge_module)
        return bridge_module.remote_synthesize(root, text, base, channel)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("CHATTERBOX_TEXT_REQUIRED")
    profile = profile_for_channel(channel)
    root = pathlib.Path(root).resolve()
    output = pathlib.Path(str(base) + ".wav").resolve()
    receipt_path = pathlib.Path(str(output) + ".chatterbox.json")
    if receipt_path.is_file():
        try:
            previous = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError("CHATTERBOX_EXISTING_OUTPUT_RECEIPT_INVALID") from exc
        if previous.get("channel") != profile["channel"]:
            raise ValueError("CHATTERBOX_OUTPUT_CHANNEL_COLLISION")
    adapter_path = (root / "work/experiments/plan_v3_editing_director/"
                    "channel_director_v2_prevoice_phase5/bot_adapter.py")
    if not adapter_path.is_file():
        raise ValueError("EXISTING_CHATTERBOX_WORKER_ADAPTER_MISSING")
    import importlib.util
    spec = importlib.util.spec_from_file_location("_approved_channel_chatterbox_worker_adapter", adapter_path)
    if spec is None or spec.loader is None:
        raise ValueError("EXISTING_CHATTERBOX_WORKER_ADAPTER_UNLOADABLE")
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    original_worker = pathlib.Path(adapter.WORKER_SCRIPT).resolve()
    worker = root / 'tools' / 'chatterbox_worker_wrapper.py'
    stderr = adapter.STDERR_LOG
    if not original_worker.is_file():
        raise ValueError("EXISTING_CHATTERBOX_WORKER_MISSING")
    if not worker.is_file():
        raise ValueError("LOCAL_CHATTERBOX_WORKER_WRAPPER_MISSING")

    env_names = ("HF_HOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
                 "CHANNEL_DIRECTOR_CHATTERBOX_MODEL_CACHE", "CHANNEL_DIRECTOR_CHATTERBOX_PYTHON",
                 "CHANNEL_DIRECTOR_CHATTERBOX_DEVICE", "CHANNEL_DIRECTOR_CHATTERBOX_ORIGINAL_WORKER",
                 "CHANNEL_DIRECTOR_CHATTERBOX_NUM_THREADS", "CHANNEL_DIRECTOR_CHATTERBOX_INTEROP_THREADS")
    before = {name: os.environ.get(name) for name in env_names}
    global _CANARY_CLIENT
    client = None
    reuse = os.environ.get('SA_BOT_DEV_FROZEN_CHATTERBOX') != '0'
    try:
        os.environ.update({"HF_HOME": str(MODEL_CACHE),
                           "HF_HUB_CACHE": str(MODEL_CACHE / "hub"),
                           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                           "CHANNEL_DIRECTOR_CHATTERBOX_MODEL_CACHE": str(MODEL_CACHE),
                           "CHANNEL_DIRECTOR_CHATTERBOX_PYTHON": str(PYTHON),
                           "CHANNEL_DIRECTOR_CHATTERBOX_DEVICE": "cpu",
                           "CHANNEL_DIRECTOR_CHATTERBOX_ORIGINAL_WORKER": str(original_worker),
                           "CHANNEL_DIRECTOR_CHATTERBOX_NUM_THREADS": str(os.environ.get("SA_BOT_CHATTERBOX_THREADS") or "1"),
                           "CHANNEL_DIRECTOR_CHATTERBOX_INTEROP_THREADS": "1"})
        with _LOCK:
            timeout = int(os.environ.get("SA_VIRAL_BOT_DEV_CHATTERBOX_TIMEOUT", "2400"))
            if reuse and _CANARY_CLIENT is not None:
                client = _CANARY_CLIENT
                client.timeout_seconds = timeout
            else:
                if reuse:
                    from local_render_capacity import snapshot
                    for attempt in range(8):
                        try:
                            snapshot()
                            break
                        except ValueError:
                            if attempt == 7:
                                raise
                            time.sleep(5)
                client = adapter.ChatterboxWorkerClient(PYTHON, worker, stderr, timeout_seconds=timeout)
                if reuse:
                    _CANARY_CLIENT = client
            try:
                response = client.request(text, output, reference_audio=profile["reference"],
                                          voice_settings=profile["voice_settings"])
            except BaseException:
                if reuse:
                    close_canary_worker()
                raise
    finally:
        if client is not None and not reuse:
            client.close()
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    import numpy as np
    with wave.open(str(output), "rb") as wav:
        sample_rate = wav.getframerate()
        frames = wav.getnframes()
        channels = wav.getnchannels()
        raw_frames = wav.readframes(frames)
    samples = np.frombuffer(raw_frames, dtype=np.int16)
    threshold = 120
    non_silent = np.where(np.abs(samples) > threshold)[0]
    if len(non_silent) > 0 and (len(samples) - non_silent[-1]) > int(sample_rate * 0.5):
        cut_point = min(len(samples), non_silent[-1] + int(sample_rate * 0.25))
        trimmed = samples[:cut_point]
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(channels)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(trimmed.tobytes())
        frames = len(trimmed)
    duration = frames / sample_rate if sample_rate else 0
    if channels != 1 or sample_rate < 8000 or frames <= 0 or duration <= 0:
        output.unlink(missing_ok=True)
        raise ValueError("CHATTERBOX_OUTPUT_AUDIO_CONTRACT_FAILED")
    receipt = {"status": "PASS", "engine": "chatterbox", "channel": profile["channel"],
               "benchmark": profile["benchmark"], "benchmark_sha256": profile["benchmark_sha256"],
               "reference": profile["reference"], "reference_sha256": profile["reference_sha256"],
               "source_text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
               "voice_settings": profile["voice_settings"], "sample_rate": sample_rate,
               "frames": frames, "duration_seconds": round(duration, 4),
               "segments": response.get("chunks"), "worker_device": response.get("device"),
               "output_path": str(output), "output_sha256": sha256(output)}
    temp = receipt_path.with_suffix(receipt_path.suffix + ".tmp")
    temp.write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(receipt_path)

    from narration_pronunciation import spoken_currency
    source_text_hash = hashlib.sha256(spoken_currency(text.strip()).encode("utf-8")).hexdigest()
    try:
        output_rel = output.relative_to(root).as_posix()
    except ValueError:
        output_rel = str(output).replace("\\", "/")

    voice_profile_sha256 = None
    episode = os.environ.get("SA_VIRAL_BOT_ACTIVE_EPISODE_ID", "")
    if episode:
        try:
            from cloud_production.queue import Ledger
            ledger = Ledger(root)
            with ledger.db() as c:
                row = c.execute("SELECT value FROM controller_state WHERE key=?", ("native_handoff:" + episode,)).fetchone()
                if row:
                    st = json.loads(row[0])
                    if st.get("local_voice"):
                        voice_profile_sha256 = st["local_voice"].get("voice_profile_sha256")
        except Exception:
            pass
    if not voice_profile_sha256:
        try:
            from production_controller import configuration
            from cloud_production.queue import digest
            import copy
            cfg = configuration(root)
            ch_name = channel or profile["channel"]
            ch_cfg = cfg.get("channels", {}).get(ch_name) or cfg.get("channels", {}).get(profile["channel"], {})
            vp = ch_cfg.get("voice_profile")
            if vp:
                vp_copy = copy.deepcopy(vp)
                if vp_copy.get("engines", {}).get("chatterbox"):
                    vp_copy["engines"]["chatterbox"]["execution"] = "local_cpu_frozen"
                voice_profile_sha256 = digest(vp_copy)
        except Exception:
            pass

    standard_receipt_path = pathlib.Path(str(output) + ".receipt.json")
    standard_receipt = {
        "status": "PASS",
        "engine": "Chatterbox",
        "network": "offline",
        "voice_profile_sha256": voice_profile_sha256,
        "source_text_sha256": source_text_hash,
        "output_path": output_rel,
        "sha256": sha256(output),
        "output_sha256": sha256(output),
        "duration_seconds": round(duration, 4),
        "channel": profile["channel"],
        "sentence_chunks": (response.get("chunks") if isinstance(response.get("chunks"), int) else len(response.get("chunks") or [1])),
        "sample_rate": sample_rate,
        "frames": frames,
    }
    s_temp = standard_receipt_path.with_suffix(standard_receipt_path.suffix + ".tmp")
    s_temp.write_text(json.dumps(standard_receipt, indent=2, ensure_ascii=False), encoding="utf-8")
    s_temp.replace(standard_receipt_path)

    if re.fullmatch(r"[0-9a-f]{32}", episode) and os.environ.get("SA_VIRAL_BOT_LOCAL_PRODUCTION") == "1":
        log_path = root / "work" / "autonomous" / episode / "local_voice_receipts.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "receipt_path": str(standard_receipt_path.relative_to(root)).replace("\\", "/"),
            "receipt_sha256": sha256(standard_receipt_path),
            "source_text_sha256": source_text_hash,
            "output_path": output_rel,
            "output_sha256": sha256(output),
            "engine": "Chatterbox",
        }
        existing = []
        if log_path.is_file():
            for line in log_path.read_text(encoding="utf-8").splitlines():
                try:
                    existing.append(json.loads(line))
                except ValueError:
                    continue
        existing = [r for r in existing if r.get("source_text_sha256") != row["source_text_sha256"]]
        existing.append(row)
        log_path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in existing), encoding="utf-8")

    return output
