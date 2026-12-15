"""Prepare a local, source-bound KlippingSA draft manifest on external storage.

This tool only reads reviewed research/source assets and writes transcript/manifest
and preflight reports under the KlippingSA D: data root. It never renders or publishes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys
from typing import Any

CODE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_ROOT))
from klippingsa_story_paths import DEV_ROOT, DATA_ROOT, Storage

SAFE_ENV = {
    "SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
    "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
    "PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0",
}
SPINE = ["hook", "context", "receipt", "escalation", "resolution"]


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _words(data: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for segment in data.get("segments", []) if isinstance(data, dict) else []:
        for word in segment.get("words", []) if isinstance(segment, dict) else []:
            if isinstance(word, dict) and float(word.get("end", 0)) > float(word.get("start", 0)):
                rows.append(dict(word, text=str(word.get("word", word.get("text", "")))))
    return sorted(rows, key=lambda row: (float(row["start"]), float(row["end"])))


def _asset_record(storage: Storage, asset_manifest: dict, name: str) -> dict:
    asset = asset_manifest.get(name)
    if not isinstance(asset, dict):
        raise ValueError(f"asset manifest is missing {name}")
    path = storage.input(asset.get("path"))
    expected = str(asset.get("sha256", "")).lower()
    if not path.is_file() or _sha(path) != expected:
        raise ValueError(f"asset {name} is missing or hash-mismatched")
    return {**asset, "_resolved_path": str(path)}


def _normalize_call_transcript(storage: Storage, raw_path: Path, captions_path: Path,
                               source_sha: str) -> tuple[Path, dict, list[dict]]:
    raw = _json(raw_path)
    captions = _json(captions_path)
    raw_sha, captions_sha = _sha(raw_path), _sha(captions_path)
    if str(raw.get("source_sha256", "")).lower() != source_sha:
        raise ValueError("call ASR transcript is not bound to the selected source")
    if str(captions.get("source_url", "")).split("v=")[-1] != "RjawHS6bJ7I":
        raise ValueError("call correction captions are not bound to the selected YouTube source")
    corrections: list[dict] = []
    omitted: list[dict] = []
    normalized_segments = []
    for seg in raw.get("segments", []):
        new_words = []
        for row in seg.get("words", []):
            word = dict(row)
            start, end = float(word.get("start", 0)), float(word.get("end", 0))
            text = str(word.get("word", word.get("text", "")))
            lower = text.strip().strip(".,!?;:").casefold()
            replacement = None
            reason = None
            if 3.35 <= start < 5.85:
                correction_tokens = {"one": ("Nota", "YT caption: 'Nota has chosen to be disrespectful.'"),
                                     "is": ("has", "YT caption: 'Nota has chosen to be disrespectful.'"),
                                     "choosing": ("chosen", "YT caption: 'Nota has chosen to be disrespectful.'")}
                if lower in correction_tokens:
                    replacement, reason = correction_tokens[lower]
            elif lower == "noja":
                replacement, reason = "Nota", "YT caption spells the name Nota in the same call."
            elif lower in {"no", "way"} and 18.35 <= start < 19.2:
                if lower == "no":
                    replacement, reason = "nowhere", "YT caption: 'the beef comes from nowhere.'"
                else:
                    omitted.append({"start": start, "end": end, "raw_word": text,
                                    "reason": "Duplicate ASR token; YT caption has single word 'nowhere'."})
                    continue
            elif lower in {"don't", "dont"} and (35.0 <= start <= 45.0 or 70.0 <= start <= 91.0):
                replacement, reason = "Don", "YT original caption identifies Don Design at this timestamp."
            elif 13.30 <= start < 13.90 and lower.startswith("man"):
                omitted.append({"start": start, "end": end, "raw_word": text,
                                "reason": "Omitted ambiguous ASR lead-in; YT caption says 'Bear in mind' but has no word-level alignment."})
                continue
            if replacement is not None:
                word["raw_word"] = text
                word["word"] = replacement
                word["text"] = replacement
                corrections.append({"start": start, "end": end, "raw_word": text,
                                    "normalized_word": replacement, "basis": reason})
            else:
                word["text"] = text
            new_words.append(word)
        if new_words:
            normalized_segments.append({"start": min(float(w["start"]) for w in new_words),
                "end": max(float(w["end"]) for w in new_words),
                "text": " ".join(str(w.get("word", "")) for w in new_words), "words": new_words})
    transcript = {"source_sha256": source_sha, "source_path": str(raw.get("source_path", "")),
        "provider": "local_faster_whisper_small.en_with_youtube_caption_corrections",
        "model": "small.en", "language": raw.get("language", "en"),
        "network_call_performed": False, "paid_api_calls": False,
        "normalization": {"status": "TRANSPARENT_NORMALIZED_TRANSCRIPT",
            "raw_transcript_path": str(raw_path), "raw_transcript_sha256": raw_sha,
            "youtube_caption_index_path": str(captions_path), "youtube_caption_index_sha256": captions_sha,
            "caption_basis": captions.get("basis"), "timings_changed": False,
            "corrections": corrections, "omitted_asr_words": omitted},
        "segments": normalized_segments}
    target = storage.output("research/normalized_transcripts/RjawHS6bJ7I.whisper-small.en.caption-normalized.json")
    _write(target, transcript)
    return target, transcript, _words(transcript)


def _source_entry(storage: Storage, source_file: Path, transcript_override: Path | None = None) -> dict:
    raw = _json(source_file)
    media = storage.input(raw.get("path"))
    media_sha = str(raw.get("sha256", "")).lower()
    if not media.is_file() or _sha(media) != media_sha:
        raise ValueError(f"source media is missing or hash-mismatched: {raw.get('source_id')}")
    tr = raw.get("transcript") if isinstance(raw.get("transcript"), dict) else {}
    transcript_path = transcript_override or storage.input(tr.get("path"))
    if not transcript_path.is_file() or str(tr.get("source_sha256", "")).lower() != media_sha:
        raise ValueError(f"source transcript is not bound to media: {raw.get('source_id')}")
    if _sha(transcript_path) != str(tr.get("sha256", "")).lower() and transcript_override is None:
        raise ValueError(f"source transcript SHA-256 mismatch: {raw.get('source_id')}")
    transcript_sha = _sha(transcript_path)
    return {"source_id": str(raw["source_id"]), "path": str(media), "sha256": media_sha,
        "source_time_offset": float(raw.get("source_time_offset", 0)), "original_url": raw.get("original_url"),
        "transcript": {"path": str(transcript_path), "sha256": transcript_sha,
                       "source_sha256": media_sha}}


def _narration(storage: Storage, name: str, voice_cfg: dict) -> dict:
    receipt_path = storage.input(f"audio/narration/{name}.edge.receipt.json")
    receipt = _json(receipt_path)
    wav = storage.input(receipt.get("output_path", ""))
    wav_sha = _sha(wav) if wav.is_file() else ""
    text = str(receipt.get("text", ""))
    text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if (not text or receipt.get("schema") != "klippingsa.narration.v1"
            or str(receipt.get("status", "")).upper() != "PASS"
            or str(receipt.get("engine", "")).casefold() != "edgetts"
            or str(receipt.get("provider", "")).casefold() != "edge_tts"
            or receipt.get("paid_api_calls") is not False
            or receipt.get("free_tier_authorization_source") != "legacy_free_edge_service"
            or receipt.get("text_sha256") != text_sha or receipt.get("source_text_sha256") != text_sha
            or receipt.get("wav_sha256") != wav_sha or receipt.get("output_sha256") != wav_sha
            or not receipt.get("edge_request_id")):
        raise ValueError(f"Edge narration receipt failed local verification: {name}")
    return {"narration_path": str(wav), "narration_sha256": wav_sha,
        "narration_text": text, "narration_text_sha256": text_sha,
        "narration_engine": "EdgeTTS", "narration_voice": str(receipt.get("voice", "")),
        "narration_receipt_path": str(receipt_path), "narration_receipt_sha256": _sha(receipt_path),
        "voice_provenance": {"provider": receipt.get("provider"), "region": receipt.get("region"),
            "voice": receipt.get("voice"), "edge_request_id": receipt.get("edge_request_id"),
            "free_tier_authorization_source": receipt.get("free_tier_authorization_source")}}


def _visual_layout(asset: dict, source_sha: str, mode: str, source_rect: list[int],
                   content_rect: list[int]) -> dict:
    return {"enabled": True, "mode": mode,
        "background_path": asset["_resolved_path"], "background_sha256": asset["sha256"],
        "source_sha256": source_sha,
        "reviewer": str(asset.get("reviewer") or "Codex source-frame review"),
        "visual_evidence": "Reviewed hash-bound source frame and non-overlapping editorial layout; see asset_manifest.json provenance.",
        "background_source_frame_path": asset.get("source_frame_path"),
        "background_source_frame_sha256": asset.get("source_frame_sha256"),
        "layout_rects": {"source_rect": source_rect, "content_rect": content_rect}}


def _segment(source_id: str, source: dict, words: list[dict], *, beat: str, start: float,
             end: float, quote: str, evidence_id: str, text: str, label: str,
             stage_notes: str, visual: dict | None = None, narration: dict | None = None,
             preserve_requested_bounds: bool = False) -> dict:
    from cut_scorer import snap_cut
    selected = [w for w in words if float(w.get("end", 0)) > float(w.get("start", 0))
                and float(w["end"]) > start and float(w["start"]) < end]
    diag = snap_cut(selected, [], start, end, start_preroll=0, end_postroll=0)
    s, e = float(diag.get("start", -1)), float(diag.get("end", -1))
    if diag.get("quality") != "word_aligned" or e <= s:
        raise ValueError(f"{evidence_id}: no complete word-aligned source window")
    normalize = lambda value: " ".join(re.findall(r"[\w']+", str(value).casefold()))
    evidence_tokens = normalize(" ".join(str(w.get("word", "")) for w in selected))
    if normalize(quote) not in evidence_tokens:
        raise ValueError(f"{evidence_id}: chosen source quote is not in the aligned transcript window")
    if preserve_requested_bounds:
        s, e = float(start), float(end)
    row = {"id": evidence_id, "beat_type": beat, "source_id": source_id,
        "evidence_ids": [evidence_id], "evidence_quote": quote, "quote_verified": True,
        "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
        "quote_audio_verified": False, "source_start": s, "source_end": e,
        "sentence_start": s, "sentence_end": e, "text": text,
        "display_label": label, "editorial_note": stage_notes}
    row["cut_words"] = [dict(w, text=str(w.get("word", w.get("text", "")))) for w in selected]
    row["cut_diagnostics"] = diag
    if visual:
        row["visual_layout"] = visual
    if narration:
        row.update(narration)
        row["audio_mode"] = "narration_broll_source_muted"
    return row


def prepare(root: str | Path = DEV_ROOT, *, output: str | Path | None = None) -> dict[str, Any]:
    """Build a draft manifest and preflight receipts only; never invoke rendering."""
    base = Path(root).resolve()
    if base != DEV_ROOT.resolve():
        return {"status": "HOLD", "issues": ["builder is restricted to the approved DEV workspace"]}
    storage = Storage(base)
    storage.configure_environment()
    data_root = storage.data_root
    target = storage.output(output or (data_root / "research" / "story_manifest.json"))
    result: dict[str, Any] = {"status": "HOLD", "manifest_path": str(target), "issues": [],
                              "draft_only": True, "render_started": False}
    try:
        research = storage.output("research")
        raw_sources = [_json(research / name) for name in (
            "RjawHS6bJ7I_source.json", "U2dDsitP-bo_840_950_source.json",
            "U2dDsitP-bo_2038_2060_source.json")]
        call_source_raw = raw_sources[0]
        call_asr = storage.input(call_source_raw["transcript"]["path"])
        captions = storage.input("chief_research/RjawHS6bJ7I.caption_index.json")
        normalized_path, normalized_data, call_words = _normalize_call_transcript(
            storage, call_asr, captions, str(call_source_raw["sha256"]).lower())
        call_source = _source_entry(storage, research / "RjawHS6bJ7I_source.json", normalized_path)
        response_source = _source_entry(storage, research / "U2dDsitP-bo_840_950_source.json")
        position_source = _source_entry(storage, research / "U2dDsitP-bo_2038_2060_source.json")
        sources = [call_source, response_source, position_source]
        source_catalog = {row["source_id"]: row for row in sources}
        word_sets = {call_source["source_id"]: call_words}
        for source_row, source_file in zip(sources[1:], (research / "U2dDsitP-bo_840_950_source.json",
                                                          research / "U2dDsitP-bo_2038_2060_source.json")):
            transcript_path = Path(source_row["transcript"]["path"])
            word_sets[source_row["source_id"]] = _words(_json(transcript_path))

        asset_doc = _json(research / "asset_manifest.json")
        call_panel = _asset_record(storage, asset_doc, "call_panel")
        context_card = _asset_record(storage, asset_doc, "context_card")
        bridge_card = _asset_record(storage, asset_doc, "bridge_card")
        camera_review = asset_doc.get("camera_review") or {}
        camera_review_path = storage.input(camera_review.get("path", ""))
        if not camera_review_path.is_file() or _sha(camera_review_path) != str(camera_review.get("sha256", "")).lower():
            raise ValueError("reviewed Short camera evidence is missing or hash-mismatched")
        for key in ("before_split", "phone_panel", "interrupter_panel"):
            frame = asset_doc.get(key) or {}
            frame_path = storage.input(frame.get("frame", ""))
            if not frame_path.is_file() or _sha(frame_path) != str(frame.get("frame_sha256", "")).lower():
                raise ValueError(f"Short framing source frame is missing or hash-mismatched: {key}")
        context_voice = _narration(storage, "context_03fe91dca78d", {"long_fallbacks": ["edge"]})
        bridge_voice = _narration(storage, "bridge_220f5ad66581", {"long_fallbacks": ["edge"]})

        call_sha = call_source["sha256"]
        response_sha = response_source["sha256"]
        position_sha = position_source["sha256"]
        call_visual = _visual_layout(call_panel, call_sha, "portrait_context_panel",
            [0, 0, 608, 720], [632, 24, 624, 672])
        context_visual = _visual_layout(context_card, call_sha, "commentary_card",
            [832, 140, 384, 520], [48, 40, 736, 640])
        bridge_visual = _visual_layout(bridge_card, response_sha, "commentary_card",
            [784, 248, 432, 243], [48, 40, 696, 640])
        def seg(source_id, beat, a, b, quote, eid, text, label, note, *, visual=None, narration=None):
            return _segment(source_id, source_catalog[source_id], word_sets[source_id], beat=beat,
                start=a, end=b, quote=quote, evidence_id=eid, text=text, label=label,
                stage_notes=note, visual=visual, narration=narration)

        topic_id = "klippingsa-call-and-later-response-20261118"
        long_segments = [
            seg(call_source["source_id"], "hook", 13.94, 14.98, "This guy is beefing alone.",
                "CALL-HOOK-BEEFING-ALONE", "The call includes the line, ‘This guy is beefing alone.’",
                "PHONE CALL", "Unattributed opening quote; no speaker identity inferred.", visual=call_visual),
            seg(call_source["source_id"], "context", .68, 29.30, "This guy is beefing alone.",
                "CALL-CONTEXT-NARRATION", context_voice["narration_text"], "CALL CONTEXT",
                "Exact hash-bound Edge TTS narration; source audio is muted for this B-roll beat.",
                visual=context_visual, narration=context_voice),
            seg(call_source["source_id"], "context", .68, 12.04,
                "Nota has chosen to be disrespectful.", "CALL-EARLIER-DENIAL",
                "An earlier passage in the call says Nota has chosen to be disrespectful.",
                "EARLIER IN THE CALL", "Source statement, transcript normalized against the original YouTube caption index.",
                visual=call_visual),
            seg(call_source["source_id"], "context", 15.24, 29.30,
                "And the beef comes from nowhere.", "CALL-BEEF-CONTEXT",
                "The call describes the beef as coming from nowhere.", "CALL ACCOUNT",
                "Source account; ‘nowhere’ spelling follows the original caption, with ASR timings retained.",
                visual=call_visual),
            seg(call_source["source_id"], "receipt", 36.66, 40.92,
                "Are you defending Don Design, yes or no?", "CALL-DON-DESIGN-QUESTION",
                "A voice in the call asks whether the other person is defending Don Design.",
                "THE QUESTION", "Proper-name spelling is corrected from original YouTube captions; timings are unchanged.",
                visual=call_visual),
            seg(call_source["source_id"], "receipt", 97.30, 99.20,
                "First of all, let me answer the question.", "CALL-LATER-ANSWER-OPENING",
                "Much later in the call, the speaker begins, ‘First of all, let me answer the question.’",
                "LATER IN THE SAME CALL", "The selected passage ends at the start of an answer; no answer to the earlier question is claimed.",
                visual=call_visual),
            seg(response_source["source_id"], "escalation", 40.08, 54.92,
                "I've never spoken about your girl.", "LATER-RESPONSE-CONTEXT",
                "In the later response, the speaker asks what he is being attacked for and says he has not spoken about the other person's partner.",
                "HIS ACCOUNT • SEPARATE CLAIM", "Source-attributed statement that provides context for the later denial; not independently verified."),
            seg(response_source["source_id"], "escalation", 57.58, 104.46,
                "Completely false.", "LATER-RESPONSE-BRIDGE", bridge_voice["narration_text"],
                "LATER RESPONSE", "Exact hash-bound Edge TTS narration distinguishes the later claim from the call question.",
                visual=bridge_visual, narration=bridge_voice),
            seg(response_source["source_id"], "escalation", 57.58, 80.22,
                "Completely false.", "LATER-RESPONSE-CLAIM", "In the later clip, the speaker calls a separate claim completely false.",
                "LATER RESPONSE", "Source-attributed statement; not presented as a reply to the Don Design question."),
            seg(response_source["source_id"], "escalation", 80.22, 90.64,
                "No, why would I do that?", "LATER-RESPONSE-DENIAL", "He continues by denying that he did so, then asks, ‘No, why would I do that?’",
                "LATER RESPONSE", "Source-attributed denial; entity spellings are not invented from the ASR."),
            seg(position_source["source_id"], "resolution", 1.46, 21.76,
                "I do not want to partake in any of it.", "LATER-PODCAST-POSITION",
                "In another section of the later program, the speaker says he does not want to take part in that podcast style and describes the space in terms of love and good laughs.",
                "LATER PODCAST POSITION", "Attributed statement; this does not answer the earlier Don Design question."),
        ]

        # Three specifically reviewed long-form sections get source-bound wide/close
        # camera coverage. Source/audio windows stay intact; only video framing changes.
        long_camera_review_path = storage.input("research/long_camera_window_review.json")
        long_camera_review = _json(long_camera_review_path)
        review_contact = storage.input(long_camera_review.get("path", ""))
        if (long_camera_review.get("review_status") != "APPROVED_SAMPLED_GEOMETRY"
                or not long_camera_review.get("reviewer")
                or not review_contact.is_file()
                or _sha(review_contact) != str(long_camera_review.get("sha256", "")).lower()):
            raise ValueError("long camera windows lack current hash-bound root/chief review")
        if len(long_camera_review.get("frames", [])) < 12:
            raise ValueError("long camera review has too few sampled source frames")
        source_by_sha = {row["sha256"]: row for row in sources}
        for frame in long_camera_review["frames"]:
            frame_source = source_by_sha.get(str(frame.get("source_sha256", "")).lower())
            frame_path = storage.input(frame.get("frame_path", ""))
            if (frame_source is None or not frame_path.is_file()
                    or _sha(frame_path) != str(frame.get("frame_sha256", "")).lower()):
                raise ValueError("long camera review contains a missing or unbound sampled frame")
        from style_fingerprint import probe_media
        from klippingsa_story_visuals import build_visual_filter
        full_rect = [0, 0, 1280, 720]
        reviewed_close = list(long_camera_review.get("crop_pixels", []))
        if reviewed_close != [192, 36, 896, 504]:
            raise ValueError("approved long camera crop does not match the reviewed face-safe rectangle")
        camera_specs = {
            "LATER-RESPONSE-CLAIM": ([5.8, 11.6, 17.4], [False, True, False, True]),
            "LATER-RESPONSE-DENIAL": ([5.2], [False, True]),
            "LATER-PODCAST-POSITION": ([5.24, 8.84, 14.22], [False, True, False, True]),
        }
        for segment in long_segments:
            spec = camera_specs.get(segment["id"])
            if spec is None:
                continue
            source_row = source_catalog[segment["source_id"]]
            media_probe = probe_media(storage.input(source_row["path"]))
            media_dimensions = [int(media_probe.get("width", 0)), int(media_probe.get("height", 0))]
            if media_dimensions != [1280, 720]:
                raise ValueError(f"reviewed long camera source dimensions changed: {segment['id']}")
            duration = float(segment["source_end"]) - float(segment["source_start"])
            breaks, close_pattern = spec
            if not breaks or breaks[-1] >= duration or len(close_pattern) != len(breaks) + 1:
                raise ValueError(f"reviewed camera timing does not fit source window: {segment['id']}")
            bounds = [0.0, *breaks, duration]
            shots = [{"start": round(a, 3), "end": round(b, 3),
                      "crop_pixels": reviewed_close if close else full_rect}
                     for a, b, close in zip(bounds, bounds[1:], close_pattern)]
            camera_plan = {"enabled": True, "source_sha256": source_row["sha256"],
                "source_dimensions": media_dimensions, "reviewer": long_camera_review["reviewer"],
                "visual_evidence": {"path": str(long_camera_review_path),
                    "sha256": _sha(long_camera_review_path),
                    "method": "Root and chief approved hash-bound source frames and close crop."},
                "reviewed_source_start": float(segment["source_start"]),
                "reviewed_source_end": float(segment["source_end"]),
                "top_label": "L-TIDO PODCAST • EP49", "shots": shots}
            visual_check = build_visual_filter({"kind": "short", "reviewed_camera_plan": camera_plan},
                width=1280, height=720, source_sha256=source_row["sha256"], root=base,
                data_root=data_root, source_start=float(segment["source_start"]),
                source_end=float(segment["source_end"]), media_dimensions=media_dimensions)
            if visual_check.get("status") != "PASS":
                raise ValueError(f"reviewed camera plan preflight held for {segment['id']}: "
                                 + "; ".join(visual_check.get("issues", [])))
            segment["reviewed_camera_plan"] = camera_plan
            segment["suppress_display_label"] = True

        from style_fingerprint import probe_media
        call_probe = probe_media(storage.input(call_source["path"]))
        dimensions = [int(call_probe.get("width", 0)), int(call_probe.get("height", 0))]
        if dimensions[0] <= 0 or dimensions[1] <= 0:
            raise ValueError("actual Short source dimensions could not be probed")
        transition = float(asset_doc["native_layout_transition_seconds"])
        short_start, short_end = .68, 29.30
        clip_duration = short_end - short_start
        transition_local = transition - short_start
        full = [0, 0, dimensions[0], dimensions[1]]
        preclose = list(asset_doc["before_split"]["crop_pixels"])
        topclose = list(asset_doc["phone_panel"]["crop_pixels"])
        shots = []
        def shot(a, b, crop): shots.append({"start": round(a, 3), "end": round(b, 3), "crop_pixels": crop})
        for i in range(7):
            shot(2.0 * i, 2.0 * i + 2.0, full if i % 2 == 0 else preclose)
        shot(14.0, transition_local, preclose)
        t = transition_local
        for i in range(6):
            shot(t, t + 2.0, full if i % 2 == 0 else topclose); t += 2.0
        shot(t, clip_duration, full)
        camera_plan = {"enabled": True, "source_sha256": call_sha, "source_dimensions": dimensions,
            "reviewer": "Codex visual review of actual source-frame crop previews",
            "visual_evidence": {"path": str(camera_review_path), "sha256": camera_review["sha256"],
                                "method": camera_review.get("method", "Actual source-frame crop review")},
            "reviewed_source_start": short_start, "reviewed_source_end": short_end,
            "shots": shots}
        short_evidence = "CALL-HOOK-BEEFING-ALONE"
        short_segment = _segment(call_source["source_id"], source_catalog[call_source["source_id"]], call_words,
            beat="receipt", start=short_start, end=short_end, quote="This guy is beefing alone.",
            evidence_id=short_evidence, text="This guy is beefing alone.", label="PHONE CALL",
            stage_notes="Intact original-audio passage; generic label and reviewed crop windows.",
            preserve_requested_bounds=True)
        manifest = {"schema": "klippingsa.story_manifest.v1", "draft_status": "ASR_DRAFT_NOT_RENDER_FINAL",
            "topic_id": topic_id, "primary_source_id": call_source["source_id"],
            "story_spine": SPINE, "script_source": "grounded_manifest_no_model_call",
            "script": {"title": "A Call, a Question, and a Different Reply",
                "status": "SOURCE-GROUNDED EDITORIAL DRAFT",
                "opening": "This guy is beefing alone.",
                "thesis": "The November 3 call contains a Don Design question; the selected later interview material addresses a separate claim and is not presented as an answer to that question.",
                "sections": [
                    {"beat_type": "hook", "text": "An unattributed line in the call says, ‘This guy is beefing alone.’", "evidence_ids": ["CALL-HOOK-BEEFING-ALONE"]},
                    {"beat_type": "context", "text": context_voice["narration_text"], "evidence_ids": ["CALL-CONTEXT-NARRATION"]},
                    {"beat_type": "receipt", "text": "The interviewer asks whether the other person is defending Don Design, yes or no.", "evidence_ids": ["CALL-DON-DESIGN-QUESTION"]},
                    {"beat_type": "escalation", "text": bridge_voice["narration_text"], "evidence_ids": ["LATER-RESPONSE-BRIDGE"]},
                    {"beat_type": "resolution", "text": "A later section gives the speaker’s stated podcast position; it does not resolve the earlier question.", "evidence_ids": ["LATER-PODCAST-POSITION"]}],
                "source_correction_note": "Call transcript is normalized from hash-bound local small.en ASR with original YouTube caption-index spelling corrections. Raw ASR remains unchanged; word timings were preserved; ambiguous lead-in captions were omitted."},
            "sources": sources,
            "projects": [{"kind": "long", "title": "A Call, a Question, and a Different Reply",
                "story_spine": SPINE, "segments": long_segments},
                {"kind": "short", "title": "This guy is beefing alone",
                 "parent_story_id": topic_id, "story_spine": SPINE,
                 "parent_evidence_ids": [short_evidence, "CALL-CONTEXT-NARRATION"],
                 "reviewed_camera_plan": camera_plan, "segments": [short_segment]}],
            "provenance": {"call_asr_raw_path": str(call_asr), "call_asr_raw_sha256": _sha(call_asr),
                "call_normalized_transcript_path": str(normalized_path), "call_normalized_transcript_sha256": _sha(normalized_path),
                "original_youtube_caption_index_path": str(captions), "original_youtube_caption_index_sha256": _sha(captions),
                "asset_manifest_path": str(research / "asset_manifest.json"),
                "asset_manifest_sha256": _sha(research / "asset_manifest.json"),
                "quote_audio_verified": False, "paid_api_calls": False, "network_model_calls": False}}
        _write(target, manifest)

        # Structural preflight mirrors the engine but does not write renders or call providers.
        from klippingsa_story_first import _validate
        config = {"minimum_verified_narration_segments": 2, "minimum_long_seconds": 120,
                  "voice": {"long_fallbacks": ["edge"]}}
        validation_issues, primary, projects, rows_by_source = _validate(manifest, data_root, config)
        edl_projects = []
        for project in projects:
            enriched = []
            for seg in project["segments"]:
                source_row = source_catalog[seg["source_id"]]
                words = rows_by_source[seg["source_id"]]
                cut_words = [dict(w, text=str(w.get("word", w.get("text", "")))) for w in words
                    if float(w.get("end", 0)) > float(w.get("start", 0))
                    and float(w["end"]) > float(seg["source_start"])
                    and float(w["start"]) < float(seg["source_end"])]
                from cut_scorer import snap_cut
                diagnostics = snap_cut(cut_words, [], float(seg["source_start"]), float(seg["source_end"]),
                                       start_preroll=0, end_postroll=0)
                enriched.append({**seg, "source_path": source_row["path"], "source_sha256": source_row["sha256"],
                    "transcript": source_row["transcript"], "source_time_offset": source_row["source_time_offset"],
                    "cut_words": cut_words, "cut_diagnostics": diagnostics})
            edl_projects.append({**project, "segments": enriched})
        edl = {"schema": "klippingsa_story_first_edl_v1", "topic_id": topic_id,
            "primary_source_id": call_source["source_id"], "sources": sources,
            "source": call_source, "story_spine": SPINE,
            "model_policy": {"status": "OFFLINE_NO_MODEL_CALL", "script_source": "grounded_manifest_no_model_call",
                             "selected_model": None, "paid_api_calls": False, "network_enabled": False},
            "projects": edl_projects}
        try:
            from flow_check import check_flow
            flow = check_flow(edl, root=base, data_root=data_root)
        except Exception as exc:
            flow = {"status": "HOLD", "issues": [{"code": "PREFLIGHT_ERROR", "message": type(exc).__name__}]}
        preflight = {"status": "PASS" if not validation_issues and flow.get("status") == "PASS" else "HOLD",
            "validation_issues": validation_issues, "flow": flow,
            "manifest_sha256": _sha(target), "draft_status": manifest["draft_status"],
            "render_started": False, "upload_enabled": False, "publish_enabled": False,
            "paid_api_calls": False}
        report_path = storage.output("reports/story_manifest_preflight.json")
        _write(report_path, preflight)
        result = {"status": preflight["status"], "manifest_path": str(target),
            "manifest_sha256": preflight["manifest_sha256"], "preflight_path": str(report_path),
            "issues": validation_issues, "flow_status": flow.get("status"),
            "flow_issues": flow.get("issues", []), "draft_only": True, "render_started": False}
    except Exception as exc:
        result["issues"].append(f"{type(exc).__name__}: {str(exc)[:240]}")
        _write(storage.output("reports/story_manifest_preflight.json"), result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="Manifest output path under the KlippingSA D: data root")
    args = parser.parse_args()
    result = prepare(output=args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") == "PASS" else 2


if __name__ == "__main__":
    for key, value in SAFE_ENV.items():
        os.environ[key] = value
    raise SystemExit(main())
