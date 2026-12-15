"""Isolated Modal worker for advisory classification of one image and YuNet crops."""
from __future__ import annotations

import argparse
import base64
import hashlib
import math
import json
import os
from pathlib import Path
import re
import sys


PROFILE = "klipza5"
CHANNEL = "klippingsa"
MODEL = "Qwen/Qwen3-VL-4B-Instruct"
REVISION = "ebb281ec70b05090aa6165b016eac8ec08e71b17"
MODEL_ID = MODEL + "@" + REVISION
MODEL_DIR = "/models/qwen3-vl-4b-instruct"
MAX_ROIS = 8
MAX_FRAME_BYTES = 12_000_000
MAX_ROI_BYTES = 2_000_000
MAX_TOTAL_BYTES = 20_000_000
MAX_RAW_SIDE = 8192
MAX_FRAME_SIDE = 768
MAX_ROI_SIDE = 224
MAX_NEW_TOKENS = 512
LABELS = {"physical_face", "graphic_face", "not_face", "uncertain"}
MISSED = {"yes", "no", "uncertain"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CUDA_RUNTIME_IMAGE = "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04"
TORCHVISION_WHEEL_INDEX = "https://download.pytorch.org/whl/cu124"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def build_worker_image(modal, worker_path):
    image = (modal.Image.from_registry(CUDA_RUNTIME_IMAGE, add_python="3.11")
        .entrypoint([])
        .apt_install("libgomp1")
        .run_commands("python -m pip install --index-url " + TORCHVISION_WHEEL_INDEX +
                      " torch==2.6.0 torchvision==0.21.0")
        .pip_install("transformers==4.57.3", "accelerate==1.10.1", "Pillow==11.1.0",
                     "huggingface-hub==0.36.0")
        .run_commands("python -c \"from huggingface_hub import snapshot_download; "
            "snapshot_download('" + MODEL + "', revision='" + REVISION + "', "
            "local_dir='" + MODEL_DIR + "', token=False)\"")
        .run_commands("python -c \"from transformers import AutoProcessor; "
            "AutoProcessor.from_pretrained('" + MODEL_DIR + "', local_files_only=True)\""))
    return image.add_local_file(str(Path(worker_path).resolve()),
                                remote_path="/root/klippingsa_modal_face_verifier.py", copy=True)


def _image(raw, *, max_bytes):
    from io import BytesIO
    from PIL import Image

    if not isinstance(raw, bytes) or not 0 < len(raw) <= max_bytes:
        raise ValueError("FACE_VERIFIER_IMAGE_SIZE_REJECTED")
    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except Exception as exc:
        raise ValueError("FACE_VERIFIER_IMAGE_DECODE_FAILED") from exc
    if image.format not in {"JPEG", "PNG", "WEBP"} or max(image.size) > MAX_RAW_SIDE:
        raise ValueError("FACE_VERIFIER_IMAGE_FORMAT_OR_DIMENSION_REJECTED")
    return image.convert("RGB")


def _bounded_image(image, max_side):
    """Downscale only; preserve aspect ratio and never invent/crop pixels."""
    from PIL import Image

    bounded = image.copy()
    bounded.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return bounded


def _validate_payload(payload):
    if not isinstance(payload, dict) or set(payload) != {
            "channel", "model", "model_revision", "source_video_sha256", "frame_pts_sec",
            "frame", "frame_sha256", "proposals"}:
        raise ValueError("FACE_VERIFIER_REQUEST_SCHEMA_INVALID")
    if (payload["channel"] != CHANNEL or payload["model"] != MODEL
            or payload["model_revision"] != REVISION):
        raise ValueError("FACE_VERIFIER_REQUEST_BINDING_INVALID")
    source_sha = payload["source_video_sha256"]
    frame = payload["frame"]
    if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", source_sha):
        raise ValueError("FACE_VERIFIER_SOURCE_HASH_INVALID")
    pts = payload["frame_pts_sec"]
    if isinstance(pts, bool) or not isinstance(pts, (int, float)) or not math.isfinite(pts) or pts < 0:
        raise ValueError("FACE_VERIFIER_FRAME_PTS_INVALID")
    if not isinstance(frame, bytes) or _sha(frame) != payload["frame_sha256"]:
        raise ValueError("FACE_VERIFIER_FRAME_HASH_MISMATCH")
    full_frame = _image(frame, max_bytes=MAX_FRAME_BYTES)
    proposals = payload["proposals"]
    if not isinstance(proposals, list) or len(proposals) > MAX_ROIS:
        raise ValueError("FACE_VERIFIER_ROI_COUNT_REJECTED")
    ids, crops, total = [], [], len(frame)
    for proposal in proposals:
        if not isinstance(proposal, dict) or set(proposal) != {"candidate_id", "crop", "crop_sha256"}:
            raise ValueError("FACE_VERIFIER_ROI_SCHEMA_INVALID")
        cid, crop, crop_sha = proposal["candidate_id"], proposal["crop"], proposal["crop_sha256"]
        if not isinstance(cid, str) or not ID_RE.fullmatch(cid) or cid in ids:
            raise ValueError("FACE_VERIFIER_ROI_ID_INVALID")
        if not isinstance(crop, bytes) or _sha(crop) != crop_sha:
            raise ValueError("FACE_VERIFIER_CROP_HASH_MISMATCH")
        ids.append(cid)
        total += len(crop)
        crops.append((cid, _image(crop, max_bytes=MAX_ROI_BYTES)))
    if total > MAX_TOTAL_BYTES:
        raise ValueError("FACE_VERIFIER_TOTAL_IMAGE_BYTES_REJECTED")
    processed_frame = _bounded_image(full_frame, MAX_FRAME_SIDE)
    processed_crops = [(cid, _bounded_image(crop, MAX_ROI_SIDE)) for cid, crop in crops]
    dimensions = [{"candidate_id": "__frame__", "width": processed_frame.width,
                   "height": processed_frame.height}]
    dimensions.extend({"candidate_id": cid, "width": crop.width, "height": crop.height}
                      for cid, crop in processed_crops)
    return processed_frame, processed_crops, ids, dimensions


def _parse_model_response(text, ids):
    try:
        result = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("FACE_VERIFIER_MODEL_JSON_INVALID") from exc
    if not isinstance(result, dict) or set(result) != {"candidates", "missed_foreground_faces"}:
        raise ValueError("FACE_VERIFIER_MODEL_SCHEMA_INVALID")
    rows = result["candidates"]
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise ValueError("FACE_VERIFIER_MODEL_CANDIDATES_INVALID")
    received = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"candidate_id", "classification"}:
            raise ValueError("FACE_VERIFIER_MODEL_CANDIDATE_SCHEMA_INVALID")
        if row["candidate_id"] not in ids or row["classification"] not in LABELS:
            raise ValueError("FACE_VERIFIER_MODEL_CANDIDATE_INVALID")
        received.append(row["candidate_id"])
    if len(set(received)) != len(received) or set(received) != set(ids):
        raise ValueError("FACE_VERIFIER_MODEL_CANDIDATE_SET_MISMATCH")
    if result["missed_foreground_faces"] not in MISSED:
        raise ValueError("FACE_VERIFIER_MODEL_MISSED_ENUM_INVALID")
    return {"candidates": rows, "missed_foreground_faces": result["missed_foreground_faces"]}


def verify_worker(payload):
    """Modal function body; processes only hashed frame/crop bytes, never source AV."""
    import torch
    from transformers import AutoProcessor, Qwen3VLForConditionalGeneration

    full_frame, crops, ids, dimensions = _validate_payload(payload)
    model = Qwen3VLForConditionalGeneration.from_pretrained(
        MODEL_DIR, dtype=torch.float16, low_cpu_mem_usage=True,
        device_map="cuda:0", attn_implementation="sdpa", local_files_only=True)
    processor = AutoProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    processor.image_processor.max_pixels = MAX_FRAME_SIDE * MAX_FRAME_SIDE
    processor.image_processor.min_pixels = MAX_ROI_SIDE * MAX_ROI_SIDE
    content = [{"type": "image", "image": full_frame},
               {"type": "text", "text": "This is the exact source frame. The following images are detector crops with fixed IDs."}]
    for candidate_id, crop in crops:
        content.extend([{"type": "text", "text": "Candidate ID: " + candidate_id},
                        {"type": "image", "image": crop}])
    content.append({"type": "text", "text": (
        "Classify only each supplied crop ID as physical_face (visible human face in real photographic/video imagery), "
        "graphic_face (clearly decorative/nonphotographic logo, cartoon, drawing, or face-like design), not_face, or uncertain. "
        "A photographic portrait, caller image, picture-in-picture, or face on a screen is not graphic_face; "
        "use physical_face only when a real photographed face is clear, and uncertain when its visual/context role is ambiguous. "
        "Inspect the full frame for any additional clearly visible foreground physical human face not represented "
        "by a supplied crop. Return JSON only with exactly keys candidates and missed_foreground_faces. "
        "candidates must include every supplied ID exactly once as {candidate_id, classification}. "
        "missed_foreground_faces must be yes, no, or uncertain. Do not provide names, coordinates, explanations, "
        "or claims about audio, the full video, or story approval. If ambiguous use uncertain. IDs: " +
        json.dumps(ids, separators=(",", ":")))})
    messages = [{"role": "user", "content": content}]
    inputs = processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
        return_dict=True, return_tensors="pt")
    inputs.pop("token_type_ids", None)
    inputs = inputs.to(model.device)
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False)
    generated = output[0][inputs["input_ids"].shape[-1]:]
    decoded = processor.decode(generated, skip_special_tokens=True)
    parsed = _parse_model_response(decoded, ids)
    return {"status": "CLASSIFIED", "model": MODEL_ID,
            "source_video_sha256": payload["source_video_sha256"],
            "frame_sha256": payload["frame_sha256"],
            "input_crop_sha256s": [{"candidate_id": row["candidate_id"],
                                      "crop_sha256": row["crop_sha256"]}
                                     for row in payload["proposals"]],
            "processed_image_sizes": dimensions, "max_new_tokens": MAX_NEW_TOKENS,
            **parsed}


def _launch(args):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from klippingsa_provider_admission import admit
    from klippingsa_story_paths import Storage
    from tools.klippingsa_modal_render import _fresh_budget_snapshot
    from tools.klippingsa_modal_profile import profile_environment, status

    storage = Storage().configure_environment()
    billing_path = storage.input(args.billing_snapshot)
    snapshot = json.loads(billing_path.read_text(encoding="utf-8"))
    _fresh_budget_snapshot(snapshot)
    admission = admit(channel=CHANNEL, provider="modal", snapshot=snapshot,
        seconds=600, cpu=4, memory_gib=16, gpu="T4")
    if admission.get("paid_usage_authorized") is not False:
        raise ValueError("FACE_VERIFIER_PAID_USAGE_NOT_AUTHORIZED")
    _, _, profile_env = profile_environment()
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "HF_TOKEN", "HUGGINGFACE_HUB_TOKEN"):
        os.environ.pop(key, None)
    os.environ.update({key: value for key, value in profile_env.items() if key.startswith("MODAL_")})
    os.environ.update({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"})
    checked = status(verify=True)
    if checked.get("status") != "PASS" or checked.get("workspace") != PROFILE:
        raise ValueError("FACE_VERIFIER_PROFILE_NOT_VERIFIED")
    import modal

    request_path = storage.input(args.request_json)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    request["frame"] = base64.b64decode(request["frame"], validate=True)
    for row in request["proposals"]:
        row["crop"] = base64.b64decode(row["crop"], validate=True)
    image = build_worker_image(modal, Path(__file__).resolve())
    app = modal.App("klippingsa-face-verifier-prototype-v1", include_source=False)
    remote = app.function(image=image, gpu="T4", cpu=(4, 4), memory=(16384, 16384),
        timeout=600, retries=0, max_containers=1, min_containers=0,
        scaledown_window=2, block_network=True, include_source=False,
        serialized=True)(verify_worker)
    with app.run():
        result = remote.remote(request)
    if not isinstance(result, dict):
        raise ValueError("FACE_VERIFIER_RESULT_INVALID")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


def main():
    if os.environ.get("SA_BOT_KLIPPINGSA_MODAL_FACE_VERIFIER") != "1":
        raise RuntimeError("FACE_VERIFIER_EXPLICIT_OPT_IN_REQUIRED")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--invoke", action="store_true")
    parser.add_argument("--billing-snapshot", required=True)
    parser.add_argument("--request-json", required=True)
    args = parser.parse_args()
    if not args.invoke:
        raise ValueError("FACE_VERIFIER_EXPLICIT_INVOKE_REQUIRED")
    _launch(args)


if __name__ == "__main__":
    main()
