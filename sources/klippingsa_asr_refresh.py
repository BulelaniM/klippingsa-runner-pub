"""Resume a captured source with requested stronger ASR without rewriting evidence."""
import os
import hashlib
import json


def refresh_requested_asr(source, payload, storage, *, initial_prompt=None):
    if not storage.is_dev or os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") != "1":
        return source, payload
    prompt = (initial_prompt.strip()[:320]
              if isinstance(initial_prompt, str) and initial_prompt.strip() else None)
    from .klippingsa_modal_asr import MODEL_ID, transcribe_with_fallback
    if (payload.get("provider") == "modal" and payload.get("model") == MODEL_ID
            and (prompt is None or payload.get("asr_initial_prompt") == prompt)):
        return source, payload
    from newsroom.common import file_sha, write_json
    media = storage.input(source["path"])
    if file_sha(media) != source["media_sha256"]:
        raise ValueError("SOURCE_ASR_REFRESH_MEDIA_CHANGED")
    key_material = source['media_sha256'] + MODEL_ID + (f"|{prompt}" if prompt else "")
    source_key = hashlib.sha256(key_material.encode()).hexdigest()[:24]
    index = storage.output(f"research/source_asr_refresh/index/{source_key}.json")
    try:
        reference = json.loads(index.read_text(encoding="utf-8"))
        cached_path = storage.input(reference["path"])
        cached = json.loads(cached_path.read_text(encoding="utf-8"))
        if not isinstance(cached, dict):
            raise ValueError("SOURCE_ASR_REFRESH_CACHE_INVALID")
        if (file_sha(cached_path) == reference["sha256"] and cached.get("provider") == "modal"
                and cached.get("model") == MODEL_ID and cached.get("source_sha256") == source["media_sha256"]):
            return {**source, "transcript_path": str(cached_path), "transcript_sha256": reference["sha256"],
                    "asr_refresh": {"previous_transcript_path": source["transcript_path"],
                        "previous_transcript_sha256": source["transcript_sha256"],
                        "provider": "modal", "model": MODEL_ID, "reused_verified_artifact": True}}, cached
    except (OSError, ValueError, KeyError, TypeError):
        pass
    transcribe_kwargs = {"initial_prompt": prompt} if prompt is not None else {}
    result = transcribe_with_fallback(media, storage, local_fallback=lambda: payload, **transcribe_kwargs)
    if result.get("provider") != "modal" or result.get("model") != MODEL_ID:
        # The adapter recorded its failed attempt. Preserve the original evidence
        # rather than labelling local fallback as a successful provider upgrade.
        return source, payload
    if result.get("source_sha256") != source["media_sha256"]:
        raise ValueError("SOURCE_ASR_REFRESH_BINDING_CHANGED")
    if prompt is not None:
        result = {**result, "asr_initial_prompt": prompt}
    result_hash = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()[:16]
    path = storage.output(f"research/source_asr_refresh/{source['media_sha256'][:16]}.{result_hash}.modal.json")
    write_json(path, result)
    refreshed = {**source, "transcript_path": str(path), "transcript_sha256": file_sha(path),
        "asr_refresh": {"previous_transcript_path": source["transcript_path"],
                        "previous_transcript_sha256": source["transcript_sha256"],
                        "provider": "modal", "model": MODEL_ID}}
    write_json(path.with_suffix(".provenance.json"), {"source_sha256": source["media_sha256"],
        "previous_transcript_path": source["transcript_path"],
        "previous_transcript_sha256": source["transcript_sha256"],
        "transcript_path": str(path), "transcript_sha256": refreshed["transcript_sha256"]})
    write_json(index, {"path": str(path), "sha256": refreshed["transcript_sha256"]})
    return refreshed, result
