"""Private, local KlippingSA story-first render adapter.

The adapter accepts a prepared, source-bound story manifest. It does not research,
invent claims, call paid/network services, upload, or publish. Missing proof yields
HOLD before FFmpeg is started.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import uuid
from time import monotonic
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SPINE = ("hook", "context", "receipt", "escalation", "resolution")
DEV_ROOT = Path("C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223")
SAFE_ENV = {
    "SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
    "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
    "PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0",
}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[\w']+", str(text).casefold()))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _inside(root: Path, value: Any, *, allow_code_refs: bool = False) -> Path:
    from klippingsa_story_paths import resolve_allowed
    return resolve_allowed(root, value, allow_code_refs=allow_code_refs)


def _transcript_rows(data: Any) -> list[dict]:
    rows = []
    if isinstance(data, dict):
        data = data.get("segments", data.get("words", []))
    for row in data if isinstance(data, list) else []:
        if isinstance(row, dict) and isinstance(row.get("words"), list):
            rows.extend(w for w in row["words"] if isinstance(w, dict))
        elif isinstance(row, dict) and row.get("word"):
            rows.append(row)
    return rows


def _validate(manifest: dict, root: Path, config: dict | None = None) -> tuple[list[str], dict, list[dict], dict[str, list[dict]]]:
    config = config or {}
    issues: list[str] = []
    raw_sources = manifest.get("sources") if isinstance(manifest, dict) else None
    if isinstance(raw_sources, list) and raw_sources:
        source_rows = raw_sources
    else:
        legacy = manifest.get("source") if isinstance(manifest, dict) else None
        source_rows = [legacy] if isinstance(legacy, dict) else []
    if not source_rows:
        return ["manifest needs a source or nonempty sources catalog"], {}, [], {}
    catalog: dict[str, dict] = {}
    rows_by_source: dict[str, list[dict]] = {}
    for source_row in source_rows:
        if not isinstance(source_row, dict):
            issues.append("source catalog entry must be an object"); continue
        source_id = str(source_row.get("source_id") or source_row.get("id") or "").strip()
        if not source_id:
            issues.append("source catalog entry needs source_id"); continue
        if source_id in catalog:
            issues.append(f"duplicate source_id in catalog: {source_id}"); continue
        source = dict(source_row)
        if config.get("source_dialogue_profile") is True:
            from klippingsa_source_dialogue import control_source
            if control_source(source):
                issues.append(f"{source_id}: benchmark footage is excluded from production")
            if (not str(source.get("original_url") or "").startswith("https://")
                    or not re.match(r"^\d{4}-\d{2}-\d{2}(?:T|$)", str(source.get("published_at") or ""))):
                issues.append(f"{source_id}: a public source URL and publish date are required")
        source["source_id"] = source_id
        source_offset = _num(source.get("source_time_offset", 0.0))
        if source_offset is None or source_offset < 0:
            issues.append(f"{source_id}: source_time_offset must be finite and nonnegative")
            source_offset = 0.0
        source["source_time_offset"] = source_offset
        try: media = _inside(root, source.get("path", ""))
        except ValueError:
            issues.append(f"{source_id}: source path escapes external channel storage")
            media = root / "__invalid_source__"
        if not media.is_file():
            issues.append(f"{source_id}: source media is missing")
        expected = str(source.get("sha256", "")).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            issues.append(f"{source_id}: source.sha256 must be a full SHA-256")
        elif media.is_file() and _sha(media) != expected:
            issues.append(f"{source_id}: source media SHA-256 does not match manifest")
        elif media.is_file() and config.get("require_hd_sources"):
            from klippingsa_drama_research import require_hd_video
            try:
                require_hd_video(media)
            except (OSError, ValueError, subprocess.SubprocessError):
                issues.append(f"{source_id}: source video must be verified at 720p or higher")
        transcript = source.get("transcript")
        rows: list[dict] = []
        if not isinstance(transcript, dict) or not transcript.get("path"):
            issues.append(f"{source_id}: source-bound timestamped transcript is required")
        else:
            try: tp = _inside(root, transcript["path"])
            except ValueError:
                issues.append(f"{source_id}: transcript path escapes external channel storage")
                tp = root / "__invalid_transcript__"
            if str(transcript.get("source_sha256", "")).lower() != expected:
                issues.append(f"{source_id}: transcript is not explicitly bound to the source media SHA-256")
            if not tp.is_file():
                issues.append(f"{source_id}: transcript file is missing")
            elif not re.fullmatch(r"[0-9a-fA-F]{64}", str(transcript.get("sha256", ""))):
                issues.append(f"{source_id}: transcript.sha256 must be a full SHA-256")
            elif _sha(tp) != str(transcript["sha256"]).lower():
                issues.append(f"{source_id}: transcript SHA-256 does not match manifest")
            else:
                try: rows = _transcript_rows(_read_json(tp))
                except (OSError, ValueError): issues.append(f"{source_id}: timestamped transcript is unreadable")
        if not rows:
            issues.append(f"{source_id}: transcript has no timestamped words")
        source["_resolved_path"] = media
        source["_transcript_path"] = tp if isinstance(transcript, dict) and transcript.get("path") else None
        catalog[source_id] = source
        rows_by_source[source_id] = rows
    requested_primary = str(manifest.get("primary_source_id") or "").strip()
    legacy_primary = str((manifest.get("source") or {}).get("source_id") or "").strip()
    primary_id = requested_primary if requested_primary in catalog else legacy_primary if legacy_primary in catalog else next(iter(catalog), "")
    if not primary_id:
        return list(dict.fromkeys(issues + ["source catalog has no valid primary source"])), {}, [], rows_by_source
    source = {**catalog[primary_id], "_catalog": catalog}

    projects = manifest.get("projects") if isinstance(manifest, dict) else None
    expected_shorts = config.get("shorts_per_topic", 1)
    standalone_short = config.get("independent_short") is True
    if not standalone_short and expected_shorts == 2 and isinstance(projects, list) and not issues:
        from klippingsa_daily import companion_shorts
        try:
            projects = companion_shorts(manifest, rows_by_source, allow_shared_parent=config.get("source_dialogue_profile") is True,
                                         duration_window=config.get("companion_short_duration"))
        except (ValueError, KeyError, TypeError, StopIteration) as exc:
            issues.append(f"companion Short selection failed: {exc}")
    kinds = [p.get("kind") for p in projects if isinstance(p, dict)] if isinstance(projects, list) else []
    expected = ["short"] if standalone_short else ["long", *["short"] * expected_shorts]
    if sorted(kinds) != expected:
        issues.append("projects must contain one independent short" if standalone_short
                      else f"projects must contain one long and {expected_shorts} short project(s)")
        projects = projects if isinstance(projects, list) else []
    allow_clone = ((config.get("voice") or {}).get("cloned_voice_enabled") is True
                   or os.environ.get("SA_BOT_KLIPPINGSA_CACHED_CLONED_VOICE") == "1")
    long_narration_count = 0
    edge_receipt_usage: dict[str, dict[str, float]] = {}
    for project in projects:
        if not isinstance(project, dict):
            issues.append("project entry must be an object"); continue
        kind = project.get("kind")
        segments = project.get("segments")
        segments = segments if isinstance(segments, list) else []
        types = [str(s.get("beat_type", "")).lower() for s in segments if isinstance(s, dict)]
        hybrid_commentary = bool(
            kind == "long" and (config.get("allow_hybrid_commentary") is True or project.get("allow_hybrid_commentary") is True)
        )
        if kind == "long" and config.get("source_dialogue_profile") is True:
            from klippingsa_source_dialogue import validate_long
            if hybrid_commentary:
                src_only = [s for s in segments if isinstance(s, dict) and not (s.get("narration_path") or s.get("narration_text"))]
                if not src_only:
                    issues.append("hybrid commentary long-form requires at least one source dialogue segment")
                else:
                    issues.extend(validate_long({**project, "segments": src_only}))
            else:
                issues.extend(validate_long(project))
        if kind == "long" and not (config.get("source_dialogue_profile") is True
                                   and (project.get("source_dialogue_mode") in {"single_source", "trending_multi_clip"}
                                        or project.get("verified_receipt_sequence") is True)):
            stage_index = {stage: i for i, stage in enumerate(SPINE)}
            ordered = [stage_index[t] for t in types if t in stage_index]
            if len(ordered) != len(types) or ordered != sorted(ordered) or set(types) != set(SPINE):
                issues.append("long: segments must cover hook/context/receipt/escalation/resolution in order; stages may repeat")
        if kind == "short" and (len(segments) != 1 or project.get("story_spine", manifest.get("story_spine")) != list(SPINE)):
            issues.append("short: provide one intact passage and an ordered parent story_spine")
        if kind == "short" and project.get("parent_story_id") != manifest.get("topic_id"):
            issues.append("short: parent_story_id must link to the long topic_id")
        for index, seg in enumerate(segments):
            if not isinstance(seg, dict):
                issues.append(f"{kind}: segment {index + 1} is not an object"); continue
            try:
                start, end = float(seg["source_start"]), float(seg["source_end"])
            except (KeyError, TypeError, ValueError):
                issues.append(f"{kind}: segment {index + 1} lacks numeric source sentence bounds"); continue
            if start < 0 or end <= start:
                issues.append(f"{kind}: segment {index + 1} has invalid source bounds")
            if not seg.get("evidence_ids") or not seg.get("source_id"):
                issues.append(f"{kind}: segment {index + 1} lacks source/evidence references")
            seg_source = catalog.get(str(seg.get("source_id", "")))
            if not seg_source:
                issues.append(f"{kind}: segment {index + 1} references an unknown source_id")
                segment_rows = []
            else:
                segment_rows = rows_by_source.get(str(seg.get("source_id")), [])
            if kind == "short" and not (set(seg.get("evidence_ids", [])) & set(project.get("parent_evidence_ids", []))):
                issues.append("short: passage evidence must link to parent long-story evidence")
            quote = _norm(seg.get("evidence_quote", ""))
            if not quote or not seg.get("quote_verified"):
                issues.append(f"{kind}: segment {index + 1} needs a transcript-bound source quote")
            elif segment_rows and not _quote_matches(segment_rows, quote, start, end):
                issues.append(f"{kind}: segment {index + 1} quote does not match its source transcript within bounds")
            basis = seg.get("quote_verification_basis")
            if basis == "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION":
                if seg.get("quote_audio_verified") is not False:
                    issues.append(f"{kind}: ASR-matched quote must remain marked as not audio-verified")
            elif basis == "HUMAN_LISTENED_AND_VERIFIED":
                if seg.get("quote_audio_verified") is not True:
                    issues.append(f"{kind}: human verification basis needs quote_audio_verified=true")
            else:
                issues.append(f"{kind}: quote verification basis must distinguish transcript match from listening review")
            if not seg.get("text"):
                issues.append(f"{kind}: segment {index + 1} needs its script line")
            if (standalone_short or (config.get("source_dialogue_profile") is True and not hybrid_commentary)) and (
                    seg.get("narration_path") or seg.get("narration_text")):
                issues.append("Source-dialogue projects must use the original speech")
            # A narration file is usable only when the manifest binds both its bytes and exact script.
            if seg.get("narration_path"):
                try: np = _inside(root, seg["narration_path"])
                except ValueError:
                    issues.append(f"{kind}: segment {index + 1} narration path escapes the approved DEV workspace")
                    np = root / "__invalid_narration__"
                if not np.is_file() or _sha(np) != str(seg.get("narration_sha256", "")).lower():
                    issues.append(f"{kind}: segment {index + 1} narration file/hash is not verified")
                text_digest = hashlib.sha256(str(seg.get("narration_text", "")).encode("utf-8")).hexdigest()
                if not seg.get("narration_text") or text_digest != str(seg.get("narration_text_sha256", "")).lower():
                    issues.append(f"{kind}: segment {index + 1} narration text is not hash-bound")
                engine = str(seg.get("narration_engine", "")).casefold()
                if engine in {"chatterbox", "modal_chatterbox", "cached_chatterbox", "cloned"} and not allow_clone:
                    issues.append("cached cloned narration is disabled; opt in with SA_BOT_KLIPPINGSA_CACHED_CLONED_VOICE=1")
                elif not engine:
                    issues.append(f"{kind}: segment {index + 1} must identify its narration engine")
                if engine in {"chatterbox", "modal_chatterbox", "cached_chatterbox", "cloned"}:
                    try: rp = _inside(root, seg.get("narration_receipt_path", ""))
                    except ValueError:
                        issues.append(f"{kind}: segment {index + 1} narration receipt escapes the approved DEV workspace")
                        rp = root / "__invalid_receipt__"
                    if (not rp.is_file() or _sha(rp) != str(seg.get("narration_receipt_sha256", "")).lower()
                            or not seg.get("voice_reference_id")):
                        issues.append(f"{kind}: cached cloned narration needs a hash-verified receipt and historical voice reference ID")
                    else:
                        try:
                            receipt = _read_json(rp)
                            if (str(receipt.get("status", "")).upper() != "PASS"
                                    or str(receipt.get("engine", "")).casefold() != "chatterboxtts"
                                    or str(receipt.get("backend", "")).casefold() != "modal"
                                    or str(receipt.get("wav_sha256", "")).lower() != str(seg.get("narration_sha256", "")).lower()
                                    or str(receipt.get("text_sha256", "")).lower() != str(seg.get("narration_text_sha256", "")).lower()
                                    or str(receipt.get("reference_sha256", "")).lower() != str(seg.get("voice_reference_id", "")).lower()
                                    or seg.get("voice_profile_status") != "HISTORICAL_REFERENCE_NOT_CURRENT_PROFILE"):
                                issues.append(f"{kind}: narration does not match the verified historical Chatterbox receipt")
                        except (OSError, ValueError):
                            issues.append(f"{kind}: narration receipt is unreadable")
                elif engine == "qwen3tts":
                    try:
                        from klippingsa_owner_voice import validate_receipt
                        from klippingsa_story_paths import Storage
                        validate_receipt(seg, Storage(DEV_ROOT, data_root=root), config.get("owner_voice_policy") or {})
                    except (OSError, ValueError, KeyError) as exc:
                        issues.append(f"{kind}: owner-clone narration rejected: {exc}")
                elif engine in {"azure", "azurespeechsdk", "azure_speech_sdk"}:
                    try: rp = _inside(root, seg.get("narration_receipt_path", ""))
                    except ValueError:
                        issues.append(f"{kind}: segment {index + 1} Azure receipt escapes external channel storage")
                        rp = root / "__invalid_receipt__"
                    if not rp.is_file() or _sha(rp) != str(seg.get("narration_receipt_sha256", "")).lower():
                        issues.append(f"{kind}: Azure narration needs a hash-verified local receipt")
                    else:
                        try:
                            receipt = _read_json(rp)
                            narration_sha = str(seg.get("narration_sha256", "")).lower()
                            text_sha = str(seg.get("narration_text_sha256", "")).lower()
                            quota = receipt.get("quota") if isinstance(receipt.get("quota"), dict) else {}
                            quota_limit = _num(quota.get("max_chars_per_run"))
                            quota_used = _num(quota.get("chars_used"))
                            quota_calls = _num(quota.get("calls_used"))
                            output_path = _inside(root, receipt.get("output_path", ""))
                            voice = str(seg.get("narration_voice", seg.get("voice", "")))
                            if (receipt.get("schema") != "klippingsa.narration.v1"
                                    or str(receipt.get("status", "")).upper() != "PASS"
                                    or str(receipt.get("engine", "")).casefold() != "azurespeechsdk"
                                    or str(receipt.get("provider", "")).casefold() != "azure"
                                    or str(receipt.get("region", "")).casefold() != "southafricanorth"
                                    or str(receipt.get("text_sha256", "")).lower() != text_sha
                                    or str(receipt.get("source_text_sha256", "")).lower() != text_sha
                                    or str(receipt.get("wav_sha256", "")).lower() != narration_sha
                                    or str(receipt.get("output_sha256", "")).lower() != narration_sha
                                    or not output_path.is_file() or _sha(output_path) != narration_sha
                                    or output_path.resolve() != np.resolve()
                                    or (voice and str(receipt.get("voice", "")) != voice)
                                    or receipt.get("network_call_performed") is not True
                                    or receipt.get("paid_api_calls") is not False
                                    or receipt.get("free_tier_authorization_source") != "owner_configured_active_free_tier_credentials"
                                    or not voice
                                    or quota_limit < 1 or quota_limit > 5000
                                    or quota_used < 1 or quota_used > quota_limit
                                    or quota_calls < 1 or quota_calls > 3
                                    or not receipt.get("azure_result_id")):
                                issues.append(f"{kind}: Azure narration does not match a bounded source/text-bound receipt")
                        except (OSError, ValueError, TypeError):
                            issues.append(f"{kind}: Azure narration receipt is unreadable or escapes storage")
                elif engine in {"lwazi_vc", "gemini_sa_tts"}:
                    if kind != "long" or not (allow_clone or hybrid_commentary):
                        issues.append(f"{kind}: {engine} narration requires long-form hybrid commentary opt-in")
                    try:
                        rp = _inside(root, seg.get("narration_receipt_path", ""))
                    except ValueError:
                        issues.append(f"{kind}: segment {index + 1} {engine} receipt escapes external channel storage")
                        rp = root / "__invalid_receipt__"
                    if not rp.is_file() or _sha(rp) != str(seg.get("narration_receipt_sha256", "")).lower():
                        issues.append(f"{kind}: {engine} narration needs a hash-verified local receipt")
                    else:
                        try:
                            receipt = _read_json(rp)
                            narration_sha = str(seg.get("narration_sha256", "")).lower()
                            text_sha = str(seg.get("narration_text_sha256", "")).lower()
                            output_path = _inside(root, receipt.get("output_path", ""))
                            duration = _num(receipt.get("duration_seconds"))
                            invalid_lwazi = (
                                receipt.get("schema") != "klippingsa.narration.v1"
                                or str(receipt.get("status", "")).upper() != "PASS"
                                or str(receipt.get("engine", "")).casefold() != engine
                                or str(receipt.get("text_sha256", "")).lower() != text_sha
                                or str(receipt.get("source_text_sha256", "")).lower() != text_sha
                                or str(receipt.get("wav_sha256", "")).lower() != narration_sha
                                or str(receipt.get("output_sha256", "")).lower() != narration_sha
                                or not output_path.is_file()
                                or _sha(output_path) != narration_sha
                                or output_path.resolve() != np.resolve()
                                or int(_num(receipt.get("sample_rate"))) != 24000
                                or int(_num(receipt.get("channels"))) != 1
                                or not (duration > 0)
                                or (
                                    engine == "lwazi_vc"
                                    and str(receipt.get("reference_sha256", "")).lower()
                                    != "8470080705e6967d1849cb68fab295e153fce4656ef7d6cc3e7cb367331cba28"
                                )
                            )
                            if invalid_lwazi:
                                issues.append(f"{kind}: {engine} narration does not match its verified local receipt")
                        except (OSError, ValueError, TypeError, OverflowError):
                            issues.append(f"{kind}: {engine} narration receipt is unreadable or escapes storage")
                elif engine in {"edge_tts", "edgetts", "edge"}:
                    voice_cfg = config.get("voice") if isinstance(config.get("voice"), dict) else {}
                    fallbacks = voice_cfg.get("long_fallbacks", [])
                    edge_enabled = isinstance(fallbacks, list) and any(str(item).casefold() == "edge" for item in fallbacks)
                    if kind != "long" or not edge_enabled:
                        issues.append("Edge TTS is accepted only as an explicitly configured long-form fallback")
                    try: rp = _inside(root, seg.get("narration_receipt_path", ""))
                    except ValueError:
                        issues.append(f"{kind}: segment {index + 1} Edge receipt escapes external channel storage")
                        rp = root / "__invalid_receipt__"
                    if not rp.is_file() or _sha(rp) != str(seg.get("narration_receipt_sha256", "")).lower():
                        issues.append(f"{kind}: Edge narration needs a hash-verified local receipt")
                    else:
                        try:
                            receipt = _read_json(rp)
                            narration_sha = str(seg.get("narration_sha256", "")).lower()
                            text_sha = str(seg.get("narration_text_sha256", "")).lower()
                            quota = receipt.get("quota") if isinstance(receipt.get("quota"), dict) else {}
                            quota_limit = _num(quota.get("max_chars_per_run"))
                            quota_used = _num(quota.get("chars_used"))
                            quota_calls = _num(quota.get("calls_used"))
                            output_path = _inside(root, receipt.get("output_path", ""))
                            voice = str(seg.get("narration_voice", seg.get("voice", "")))
                            duration = _num(receipt.get("duration_seconds"))
                            invalid_edge_receipt = (receipt.get("schema") != "klippingsa.narration.v1"
                                    or str(receipt.get("status", "")).upper() != "PASS"
                                    or str(receipt.get("engine", "")).casefold() != "edgetts"
                                    or str(receipt.get("provider", "")).casefold() != "edge_tts"
                                    or str(receipt.get("region", "")).casefold() != "global"
                                    or str(receipt.get("text_sha256", "")).lower() != text_sha
                                    or str(receipt.get("source_text_sha256", "")).lower() != text_sha
                                    or str(receipt.get("wav_sha256", "")).lower() != narration_sha
                                    or str(receipt.get("output_sha256", "")).lower() != narration_sha
                                    or not output_path.is_file() or _sha(output_path) != narration_sha
                                    or output_path.resolve() != np.resolve()
                                    or (voice and str(receipt.get("voice", "")) != voice)
                                    or not voice
                                    or receipt.get("network_call_performed") is not True
                                    or receipt.get("paid_api_calls") is not False
                                    or receipt.get("free_tier_authorization_source") != "legacy_free_edge_service"
                                    or int(_num(receipt.get("sample_rate"))) != 24000
                                    or int(_num(receipt.get("channels"))) != 1
                                    or not (duration > 0)
                                    or quota_limit < 1 or quota_limit > 5000
                                    or quota_used < 1 or quota_used > quota_limit
                                    or quota_calls < 1 or quota_calls > (4 if hybrid_commentary else 3)
                                    or not receipt.get("edge_request_id"))
                            if invalid_edge_receipt:
                                issues.append(f"{kind}: Edge narration does not match the configured bounded fallback receipt")
                            else:
                                request_id = str(receipt["edge_request_id"])
                                entry = {"text_chars": float(len(str(seg.get("narration_text", "")))),
                                         "chars_used": quota_used, "calls_used": quota_calls}
                                previous = edge_receipt_usage.get(request_id)
                                if previous is not None and previous != entry:
                                    issues.append(f"{kind}: Edge request ID is reused with inconsistent quota or text")
                                else:
                                    edge_receipt_usage[request_id] = entry
                        except (OSError, ValueError, TypeError, OverflowError):
                            issues.append(f"{kind}: Edge narration receipt is unreadable or escapes storage")
                if kind == "long": long_narration_count += 1
            elif seg.get("narration_text"):
                issues.append(f"{kind}: segment {index + 1} has narration text but no verified local audio")
    if edge_receipt_usage:
        any_hybrid_edge = any(
            isinstance(p, dict) and p.get("kind") == "long"
            and (config.get("allow_hybrid_commentary") is True or p.get("allow_hybrid_commentary") is True)
            for p in projects
        )
        max_run_edge_calls = 4 if any_hybrid_edge else 3
        total_text_chars = sum(row["text_chars"] for row in edge_receipt_usage.values())
        max_recorded_chars = max(row["chars_used"] for row in edge_receipt_usage.values())
        max_recorded_calls = max(row["calls_used"] for row in edge_receipt_usage.values())
        if (len(edge_receipt_usage) > max_run_edge_calls or total_text_chars > 5000
                or max_recorded_chars > 5000 or max_recorded_calls > max_run_edge_calls):
            issues.append(f"Edge narration receipts exceed the per-run free-service quota (5000 characters/{max_run_edge_calls} calls)")
    minimum_narration = 0 if config.get("source_dialogue_profile") is True else int(
        config.get("minimum_verified_narration_segments", 2))
    if "long" in kinds and long_narration_count < minimum_narration:
        issues.append(f"long: need at least {minimum_narration} verified narration audio segments; found {long_narration_count}")
    long_project = next((p for p in projects if isinstance(p, dict) and p.get("kind") == "long"), None)
    if long_project and config.get("minimum_long_seconds", 120) is not None:
        runtime = 0.0
        for seg in long_project.get("segments", []):
            if not isinstance(seg, dict): continue
            source_duration = max(0.0, _num(seg.get("source_end")) - _num(seg.get("source_start")))
            if seg.get("narration_path"):
                try: narration_duration = _duration(_inside(root, seg["narration_path"]))
                except ValueError: narration_duration = None
                source_duration = min(source_duration, (narration_duration + .20) if narration_duration else source_duration)
            runtime += source_duration
        min_runtime = float(config.get("minimum_long_seconds", 120))
        if runtime < min_runtime:
            issues.append(f"long: selected story is {runtime:.1f}s; at least {min_runtime:.0f}s is required")
    return list(dict.fromkeys(issues)), source, projects, rows_by_source


def _quote_matches(rows: list[dict], quote: str, start: float, end: float) -> bool:
    picked = [w for w in rows if _num(w.get("end")) >= start - .15 and _num(w.get("start")) <= end + .15]
    words = [_norm(str(w.get("word", w.get("text", "")))) for w in picked]
    tokens = " ".join(w for w in words if w).split()
    target = quote.split()
    return bool(target) and any(tokens[i:i + len(target)] == target for i in range(max(0, len(tokens) - len(target) + 1)))


def _num(value: Any) -> float:
    try: return float(value)
    except (TypeError, ValueError): return -1.0


def _duration(path: Path, ffprobe: str = "ffprobe") -> float | None:
    try:
        proc = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                               "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                              capture_output=True, text=True, timeout=25, env={**os.environ, **SAFE_ENV})
        value = float(proc.stdout.strip())
        return value if proc.returncode == 0 and value > 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _video_payload_sha(path: Path, *, ffmpeg: str, run_fn) -> str:
    proc = run_fn([ffmpeg, "-nostdin", "-v", "error", "-threads", "1", "-filter_threads", "1",
                   "-i", str(path), "-map", "0:v:0", "-c:v", "copy", "-f", "hash", "-hash", "sha256", "-"])
    match = re.search(r"SHA256=([0-9a-fA-F]{64})", str(getattr(proc, "stdout", "")))
    if not match:
        raise RuntimeError("VIDEO_STREAM_HASH_UNAVAILABLE")
    return match.group(1).lower()


def master_rendered(root: str | Path, rendered: dict, *, ffmpeg: str = "ffmpeg",
                    ffprobe: str = "ffprobe", run_fn=None, master_fn=None, deadline=None) -> dict:
    """Master an output copy and verify its video packets remained bit-exact."""
    base = Path(root).resolve()
    target = None
    created = False
    try:
        source = _inside(base, rendered["path"])
        if not source.is_file():
            raise FileNotFoundError("rendered source is missing")
        target = source.with_name(source.stem + ".audio_mastered" + source.suffix)
        if target.exists():
            raise FileExistsError("mastered output already exists; refusing to overwrite")
        shutil.copy2(source, target)
        created = True
        duration = _duration(source) if run_fn is None else None

        def bounded_tool(command):
            argv = [str(x) for x in command]
            if not argv:
                raise ValueError("empty audio mastering command")
            binary, args = argv[0], argv[1:]
            if Path(binary).name.casefold().startswith("ffmpeg"):
                args = ["-nostdin", "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1", *args]
                if "-c:a" in args:
                    args = [*args[:-1], "-threads:a", "1", args[-1]]
                argv = [binary, *args]
            runner = run_fn or subprocess.run
            from klippingsa_daily_slots import remaining_timeout
            return runner(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=remaining_timeout(deadline, max(180, (duration or 0) * 2)),
                          env={**os.environ, **SAFE_ENV})

        before_video = _video_payload_sha(target, ffmpeg=ffmpeg, run_fn=bounded_tool)
        if master_fn is None:
            from audio_mastering import master as master_fn
        master_kwargs: dict[str, Any] = {
            "enabled": True,
            "ffmpeg": ffmpeg,
            "ffprobe": ffprobe,
            "target": -14,
            "peak": -1.5,
            "run_fn": bounded_tool,
        }
        try:
            if "mute_intervals" in inspect.signature(master_fn).parameters:
                master_kwargs["mute_intervals"] = rendered.get("expected_output_audio_dips") or ()
        except (TypeError, ValueError):
            pass
        audio_receipt = master_fn(target, **master_kwargs)
        if audio_receipt.get("status") != "pass" or not audio_receipt.get("full_decode_checked"):
            raise RuntimeError("audio master did not pass its two-pass/full-decode gate")
        after_video = _video_payload_sha(target, ffmpeg=ffmpeg, run_fn=bounded_tool)
        if before_video != after_video:
            raise RuntimeError("video stream payload changed during audio mastering")
        return {**rendered, "status": "PASS", "unmastered_path": str(source), "unmastered_sha256": _sha(source),
                "path": str(target), "sha256": _sha(target), "bytes": target.stat().st_size,
                "audio_master": audio_receipt, "video_stream_sha256": after_video,
                "video_preserved_bit_exactly": True}
    except Exception as exc:
        if target is not None and created:
            target.unlink(missing_ok=True)
        return {**rendered, "status": "HOLD", "audio_master": {"status": "hold",
                "reason": f"{type(exc).__name__}: {str(exc)[:220]}"}, "video_preserved_bit_exactly": False}


def _finish_mastered_outro(project, segs, mastered, root, kind):
    output = Path(mastered["path"])
    if kind == "long" and project.get("measured_outro_duck") is True and project.get("long_finish"):
        from tools.klippingsa_drama_report import finish_outro
        narration = next(s for s in segs if s.get("narration_path"))
        balanced = finish_outro(output, narration.get("output_start", 0), narration["duration"],
                                _inside(root, project["long_finish"]["path"]))
        output = Path(balanced["path"])
        mastered["outro_balance"] = balanced
        if balanced["changed"]:
            mastered["audio_master"]["measured"] = {k: balanced[k] for k in ("integrated_lufs", "true_peak_dbfs")}
    return output


def _probe_native_fps(source: Path, *, default_fps: int = 30, ffprobe: str = "ffprobe") -> int:
    """Detect source stream frame rate snapped to standard broadcast integers (24/25/30/50/60) to avoid judder."""
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=avg_frame_rate,r_frame_rate",
                "-of",
                "default=nw=1:nk=1",
                str(source),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return default_fps
        for raw_rate in proc.stdout.strip().splitlines():
            s = raw_rate.strip()
            if not s or s == "0/0":
                continue
            if "/" in s:
                num_s, den_s = s.split("/", 1)
                num, den = float(num_s), float(den_s)
                if den <= 0 or num <= 0:
                    continue
                val = num / den
            else:
                val = float(s)
            if 15.0 <= val <= 60.5:
                nearest = min((24, 25, 30, 50, 60), key=lambda std: abs(std - val))
                if abs(nearest - val) <= 1.2:
                    return nearest
                return int(round(val))
    except Exception:
        pass
    return default_fps


def _target_dimensions(render_cfg: dict[str, Any], kind: str) -> tuple[int, int]:
    """Return output (width, height), opting 16:9 long-form into 1080p when SA_BOT_KLIPPINGSA_LONG_1080P=1."""
    if kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_1080P") == "1":
        w = int(render_cfg.get("long_width", 1920))
        h = int(render_cfg.get("long_height", 1080))
        if w == 1280 and h == 720:
            return 1920, 1080
        return w, h
    default_w = 1280 if kind == "long" else 720
    default_h = 720 if kind == "long" else 1280
    return int(render_cfg.get(f"{kind}_width", default_w)), int(render_cfg.get(f"{kind}_height", default_h))


def _render_monolithic_legacy(project: dict, source_path: Path, root: Path, run_dir: Path, config: dict, *,
            code_root: Path | None = None, ffmpeg: str = "ffmpeg") -> dict:
    kind = str(project["kind"])
    output = run_dir / f"{kind}.mp4"
    segs = project["segments"]
    render_cfg = config.get("render") or {}
    visuals_cfg = project.get("visuals") if isinstance(project.get("visuals"), dict) else {}
    short_plan = (project.get("reviewed_camera_plan") or project.get("reviewed_source_framing")
                  or visuals_cfg.get("short_visual_punches"))
    inset_plan = project.get("subject_inset") or visuals_cfg.get("main_inset")
    visual_active = ((kind == "short" and isinstance(short_plan, dict) and short_plan.get("enabled") is True)
                     or (kind != "short" and isinstance(inset_plan, dict) and inset_plan.get("enabled") is True))
    segment_layouts_enabled = any(isinstance(seg.get("visual_layout"), dict)
                                  and seg["visual_layout"].get("enabled") is True for seg in segs)
    if kind == "short" and visual_active and segment_layouts_enabled:
        raise RuntimeError("Short reviewed source framing and segment visual layouts cannot be combined")
    width, height = _target_dimensions(render_cfg, kind)
    if not (320 <= width <= 1920 and 320 <= height <= 1920):
        raise ValueError("render dimensions must be between 320 and 1920 pixels")
    cmd = [ffmpeg, "-nostdin", "-n", "-hide_banner", "-loglevel", "error",
           "-filter_threads", "1", "-filter_complex_threads", "1", "-threads", "1"]
    input_map = []
    next_input_index = 0
    for seg in segs:
        render_start = float(seg.get("render_source_start", seg["source_start"]))
        render_end = float(seg.get("render_source_end", seg["source_end"]))
        segment_source_path = _inside(root, seg.get("source_path", source_path))
        cmd += ["-ss", f"{render_start:.3f}", "-t", f"{render_end - render_start:.3f}",
                "-threads", "1", "-i", str(segment_source_path)]
        source_index = next_input_index
        next_input_index += 1
        narration_index = None
        if seg.get("narration_path"):
            cmd += ["-threads", "1", "-i", str(_inside(root, seg["narration_path"]))]
            narration_index = next_input_index
            next_input_index += 1
        input_map.append({"source": source_index, "narration": narration_index,
                          "source_path": segment_source_path})
    filters = []
    labels = []
    segment_visual_receipts = []
    use_segment_visuals = kind == "long" or segment_layouts_enabled
    try:
        if use_segment_visuals:
            from klippingsa_story_visuals import build_segment_visual_filter
            from style_fingerprint import probe_media
    except Exception as exc:
        raise RuntimeError(f"segment visual layout helper unavailable: {type(exc).__name__}") from exc
    for idx, seg in enumerate(segs):
        source_idx = input_map[idx]["source"]
        narration_idx = input_map[idx]["narration"]
        visual_layout = seg.get("visual_layout") if isinstance(seg.get("visual_layout"), dict) else {}
        layout_enabled = visual_layout.get("enabled") is True
        if use_segment_visuals:
            dimensions = None
            if layout_enabled:
                source_probe = probe_media(input_map[idx]["source_path"])
                if not isinstance(source_probe, dict) or not source_probe.get("width") or not source_probe.get("height"):
                    raise RuntimeError(f"actual source dimensions unavailable for segment visual layout {idx + 1}")
                dimensions = (source_probe["width"], source_probe["height"])
            asset_index = next_input_index
            segment_input_label = f"segmentin{idx}"
            filters.append(f"[{source_idx}:v]setpts=PTS-STARTPTS[{segment_input_label}]")
            segment_visual = build_segment_visual_filter(seg, width=width, height=height,
                source_sha256=str(seg.get("source_sha256", "")), root=code_root or root, data_root=root,
                input_label=segment_input_label, asset_label=f"{asset_index}:v",
                output_label=f"v{idx}", media_dimensions=dimensions)
            if segment_visual.get("status") != "PASS":
                raise RuntimeError("segment visual layout held: " + "; ".join(segment_visual.get("issues", [])))
            filters.append(str(segment_visual.get("filtergraph", "")))
            for extra in segment_visual.get("extra_inputs", []):
                extra_path = _inside(root, extra["path"])
                render_duration = float(seg.get("render_duration_seconds",
                    seg.get("duration", float(seg["source_end"]) - float(seg["source_start"]))))
                if render_duration <= 0:
                    raise RuntimeError(f"invalid clip duration for visual layout {idx + 1}")
                cmd += ["-loop", "1", "-t", f"{render_duration:.3f}",
                        "-threads", "1", "-i", str(extra_path)]
                next_input_index += 1
            segment_visual_receipts.append({"segment_id": seg.get("id"),
                "status": segment_visual.get("status"), "geometry": segment_visual.get("geometry"),
                "issues": segment_visual.get("issues", [])})
        else:
            v = f"[{source_idx}:v]setpts=PTS-STARTPTS,"
            if kind == "short" and visual_active:
                v += "setsar=1"
            else:
                v += f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
            v += f"[v{idx}]"
            filters.append(v)
        if narration_idx is not None:
            dur = float(seg.get("render_duration_seconds", float(seg["source_end"]) - float(seg["source_start"])))
            filters.append(f"[{narration_idx}:a]aresample=48000,apad,atrim=duration={dur:.3f},asetpts=PTS-STARTPTS[a{idx}]")
        else:
            filters.append(f"[{source_idx}:a]aresample=48000,asetpts=PTS-STARTPTS[a{idx}]")
        labels.append(f"[v{idx}][a{idx}]")
    filters.append("".join(labels) + f"concat=n={len(segs)}:v=1:a=1[joinedv][outa]")
    visual_result = {"status": "PASS", "geometry": {}, "issues": [], "extra_inputs": []}
    if visual_active:
        try:
            from klippingsa_story_visuals import build_visual_filter
            visual_source_sha = str(segs[0].get("source_sha256", ""))
            visual_duration = sum(float(s.get("duration", float(s["source_end"]) - float(s["source_start"]))) for s in segs)
            media_dimensions = None
            if kind == "short":
                from style_fingerprint import probe_media
                source_probe = probe_media(_inside(root, segs[0].get("source_path", source_path)))
                declared = short_plan.get("source_dimensions") or []
                if list(declared) != [source_probe.get("width"), source_probe.get("height")]:
                    raise RuntimeError("reviewed Short crop dimensions do not match the actual source video")
                media_dimensions = (source_probe.get("width"), source_probe.get("height"))
            if kind == "short":
                short_source_start = float(segs[0].get("render_source_start", segs[0]["source_start"]))
                short_source_end = float(segs[0].get("render_source_end", segs[0]["source_end"]))
            else:
                short_source_start = 0.0
                short_source_end = visual_duration
            visual_result = build_visual_filter(project, width=width, height=height,
                source_sha256=visual_source_sha, root=code_root or root, data_root=root,
                source_start=short_source_start, source_end=short_source_end,
                media_dimensions=media_dimensions, input_label="joinedv",
                inset_label=f"{next_input_index}:v", camera_label="camera_v")
        except Exception as exc:
            raise RuntimeError(f"source-reviewed visual filter unavailable: {type(exc).__name__}: {str(exc)[:180]}") from exc
        if visual_result.get("status") != "PASS":
            raise RuntimeError("source-reviewed visual filter held: " + "; ".join(visual_result.get("issues", [])))
        filters.append(str(visual_result.get("filtergraph", "[joinedv]null[vout]")))
        for extra in visual_result.get("extra_inputs", []):
            extra_path = _inside(root, extra["path"])
            cmd += ["-threads", "1", "-i", str(extra_path)]
            next_input_index += 1
    else:
        filters.append("[joinedv]null[vout]")
    ass_path = project.get("overlay_ass_path")
    if ass_path:
        escaped = Path(ass_path).resolve().as_posix().replace(":", r"\:").replace("'", r"\'")
        filters.append(f"[vout]ass='{escaped}'[outv]")
    else:
        filters.append("[vout]null[outv]")
    inter_crf = "14" if (kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_1080P") == "1") else "21"
    enc_t = str(max(1, min(4, int(render_cfg.get("encoder_threads", 1) or 1))))
    cmd += ["-filter_complex", ";".join(filters), "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-preset", str(render_cfg.get("preset", "veryfast")), "-crf", inter_crf, "-threads", enc_t,
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(output)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1500,
                          env={**os.environ, **SAFE_ENV})
    if proc.returncode or not output.is_file() or output.stat().st_size < 1024:
        raise RuntimeError((proc.stderr or "FFmpeg did not create a valid output")[-700:])
    raw_render = {"kind": kind, "path": str(output), "sha256": _sha(output), "bytes": output.stat().st_size,
                  "ffmpeg_argv": cmd, "ffmpeg_returncode": proc.returncode,
                  "overlay_ass_path": project.get("overlay_ass_path"),
                  "segment_visuals": segment_visual_receipts,
                  "visual_filter": {k: v for k, v in visual_result.items() if k != "filtergraph"}}
    mastered = master_rendered(root, raw_render, ffmpeg=ffmpeg)
    if mastered.get("status") == "HOLD":
        raise RuntimeError("two-pass audio master HOLD: " + str((mastered.get("audio_master") or {}).get("reason", "unknown reason")))
    output = _finish_mastered_outro(project, segs, mastered, root, kind)
    decode = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-threads", "1",
                             "-filter_threads", "1", "-i", str(output), "-f", "null", "-"],
                            capture_output=True, text=True, timeout=120, env={**os.environ, **SAFE_ENV})
    if decode.returncode:
        raise RuntimeError("rendered output failed full local decode: " + (decode.stderr or "")[-500:])
    try:
        from style_fingerprint import probe_media
        probe = probe_media(output)
    except Exception as exc:
        raise RuntimeError(f"rendered output probe failed: {type(exc).__name__}: {str(exc)[:220]}") from exc
    return {**mastered, "path": str(output), "sha256": _sha(output), "bytes": output.stat().st_size,
            "decode_returncode": decode.returncode, "probe": probe,
            "visual_filter": {k: v for k, v in visual_result.items() if k != "filtergraph"}}


def compute_jump_cut_keep_spans(
    cut_words: list[dict],
    source_start: float,
    source_end: float,
    *,
    min_gap: float = 1.10,
    pad_after: float = 0.20,
    pad_before: float = 0.14,
    min_excised: float = 0.60,
    trailing_pad: float = 0.30,
    min_trailing_excised: float = 0.35,
    min_trimmed_duration: float = 24.0,
    min_total_saved: float = 0.60,
) -> list[list[float]]:
    """Compute speech-preserving [start, end] keep spans (relative to source_start) trimming long dead air."""
    dur = float(source_end) - float(source_start)
    if dur < min_trimmed_duration or not cut_words:
        return []
    raw_intervals: list[tuple[float, float]] = []
    for word in cut_words:
        if not isinstance(word, dict) or word.get("estimated") is True:
            continue
        ws = _num(word.get("start", word.get("start_s")))
        we = _num(word.get("end", word.get("end_s")))
        if ws is None or we is None:
            continue
        rel_s = max(0.0, float(ws) - float(source_start))
        rel_e = min(dur, float(we) - float(source_start))
        if rel_e > rel_s:
            raw_intervals.append((rel_s, rel_e))
    if not raw_intervals:
        return []
    raw_intervals.sort()
    merged: list[list[float]] = []
    for s, e in raw_intervals:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    spans: list[list[float]] = []
    cur_start = max(0.0, merged[0][0] - pad_before) if merged[0][0] >= 0.50 else 0.0
    for idx in range(len(merged) - 1):
        prev_end = merged[idx][1]
        next_start = merged[idx + 1][0]
        if next_start - prev_end >= min_gap:
            cut_a = prev_end + pad_after
            cut_b = next_start - pad_before
            if cut_b - cut_a >= min_excised and cut_a - cur_start >= 0.15:
                spans.append([cur_start, cut_a])
                cur_start = cut_b
    tail_end = dur
    if dur - (merged[-1][1] + trailing_pad) >= min_trailing_excised:
        tail_end = min(dur, merged[-1][1] + trailing_pad)
    if tail_end - cur_start >= 0.15:
        spans.append([cur_start, tail_end])
    elif spans:
        spans[-1][1] = max(spans[-1][1], tail_end)
    valid = [[round(a, 4), round(b, 4)] for a, b in spans if b - a >= 0.15]
    if not valid:
        return []
    kept = sum(b - a for a, b in valid)
    saved = dur - kept
    if kept < min_trimmed_duration or saved < min_total_saved:
        return []
    return valid


def remap_time_through_spans(t: float, keep_spans: list[list[float]]) -> float:
    """Map a segment-relative timestamp through kept spans into the tightened timeline."""
    cursor = 0.0
    for span in keep_spans:
        s, e = float(span[0]), float(span[1])
        if t <= s:
            return round(cursor, 4)
        if t <= e:
            return round(cursor + (t - s), 4)
        cursor += e - s
    return round(cursor, 4)


def compute_long_body_keep_spans(
    cut_words: list[dict],
    source_start: float,
    source_end: float,
    *,
    drop_ranges: list[list[float]] | None = None,
    min_gap_s: float = 1.45,
    pad_s: float = 0.25,
) -> list[list[float]]:
    """Trim dead air >= min_gap_s and validated mid-clip tangent drop_ranges from long-form studio bodies."""
    dur = float(source_end) - float(source_start)
    if dur < 60.0 or not cut_words:
        return []
    word_spans: list[tuple[float, float, bool]] = []
    for word in cut_words:
        if not isinstance(word, dict) or word.get("estimated") is True:
            continue
        ws = _num(word.get("start", word.get("start_s")))
        we = _num(word.get("end", word.get("end_s")))
        if ws is None or we is None:
            continue
        rs = max(0.0, float(ws) - float(source_start))
        re_s = min(dur, float(we) - float(source_start))
        if re_s > rs:
            w_txt = str(word.get("word") or word.get("text") or "").strip().rstrip("\"'”’")
            ends_sent = w_txt.endswith((".", "!", "?"))
            word_spans.append((rs, re_s, ends_sent))
    if len(word_spans) < 20:
        return []
    word_spans.sort()
    drops: list[tuple[float, float]] = []
    for ds, de in (drop_ranges or [])[:3]:
        try:
            a, b = float(ds), float(de)
        except (TypeError, ValueError):
            continue
        first_drop_idx = next(
            (i for i, (rs, re_s, _) in enumerate(word_spans) if (rs + re_s) * 0.5 >= a - 0.05),
            None,
        )
        last_drop_idx = next(
            (i for i in range(len(word_spans) - 1, -1, -1) if (word_spans[i][0] + word_spans[i][1]) * 0.5 <= b + 0.05),
            None,
        )
        if first_drop_idx is None or last_drop_idx is None or first_drop_idx <= 0 or last_drop_idx >= len(word_spans) - 1 or last_drop_idx < first_drop_idx:
            continue
        left_gap = word_spans[first_drop_idx][0] - word_spans[first_drop_idx - 1][1]
        right_gap = word_spans[last_drop_idx + 1][0] - word_spans[last_drop_idx][1]
        if left_gap < 0.06 or right_gap < 0.06:
            continue
        a_cut = max(2.5, word_spans[first_drop_idx - 1][1] + min(0.22, left_gap * 0.5))
        b_cut = min(dur - 4.0, word_spans[last_drop_idx + 1][0] - min(0.22, right_gap * 0.5))
        if 2.2 <= (b_cut - a_cut) <= 32.0:
            drops.append((a_cut, b_cut))
    for i in range(len(word_spans) - 1):
        prev_e = word_spans[i][1]
        prev_ends_sent = word_spans[i][2]
        next_s = word_spans[i + 1][0]
        gap = next_s - prev_e
        if gap >= min_gap_s and (prev_ends_sent or gap >= 4.5):
            da = max(1.0, prev_e + pad_s)
            db = min(dur - 1.5, next_s - pad_s)
            if db - da >= 0.60:
                drops.append((da, db))
    if not drops:
        return []
    drops.sort()
    merged_drops: list[list[float]] = []
    for ds, de in drops:
        if merged_drops and ds <= merged_drops[-1][1] + 0.35:
            merged_drops[-1][1] = max(merged_drops[-1][1], de)
        else:
            merged_drops.append([ds, de])
    kept: list[list[float]] = []
    cursor = 0.0
    for idx_d, (ds, de) in enumerate(merged_drops):
        if ds - cursor < 3.0 or dur - de < 3.0:
            continue
        if idx_d + 1 < len(merged_drops) and (merged_drops[idx_d + 1][0] - de) < 3.0:
            continue
        kept.append([round(cursor, 4), round(ds, 4)])
        cursor = max(cursor, de)
    if dur - cursor >= 3.0:
        kept.append([round(cursor, 4), round(dur, 4)])
    if len(kept) <= 1 or any((b - a) < 3.0 for a, b in kept):
        return []
    total_kept = sum(b - a for a, b in kept)
    if total_kept < max(55.0, dur * 0.70) or (dur - total_kept) < 1.0:
        return []
    return kept


def _render(project: dict, source_path: Path, root: Path, run_dir: Path, config: dict, *,
            code_root: Path | None = None, ffmpeg: str = "ffmpeg") -> dict:
    """Render each cut to a bounded intermediate, then concat and burn overlays once."""
    from klippingsa_daily_slots import remaining_timeout

    deadline = config.get("_assembly_deadline")
    protected_audio = config.get("source_dialogue_audio_dips") is True or project.get("audio_dips_enabled") is True
    if protected_audio and (config.get("render") or {}).get("legacy_monolithic") is True:
        raise ValueError("Source dialogue audio dips require the segment renderer")
    if (config.get("render") or {}).get("legacy_monolithic") is True:
        return _render_monolithic_legacy(project, source_path, root, run_dir, config,
                                         code_root=code_root, ffmpeg=ffmpeg)
    kind = str(project["kind"])
    output = run_dir / f"{kind}.mp4"
    segs = project["segments"]
    render_cfg = config.get("render") or {}
    visual_cfg = project.get("visuals") if isinstance(project.get("visuals"), dict) else {}
    short_plan = (project.get("reviewed_camera_plan") or project.get("reviewed_source_framing")
                  or visual_cfg.get("short_visual_punches"))
    inset_plan = project.get("subject_inset") or visual_cfg.get("main_inset")
    visual_active = ((kind == "short" and isinstance(short_plan, dict) and short_plan.get("enabled") is True)
                     or (kind != "short" and isinstance(inset_plan, dict) and inset_plan.get("enabled") is True))
    segment_layouts_enabled = any(isinstance(seg.get("visual_layout"), dict)
                                  and seg["visual_layout"].get("enabled") is True for seg in segs)
    if kind == "short" and visual_active and segment_layouts_enabled:
        raise RuntimeError("Short reviewed source framing and segment visual layouts cannot be combined")
    width, height = _target_dimensions(render_cfg, kind)
    fps = int(render_cfg.get("render_fps", 30))
    use_v3 = kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    if use_v3 and "render_fps" not in render_cfg:
        fps = min(30, _probe_native_fps(source_path, default_fps=fps))
    use_1080p = kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_1080P") == "1"
    use_qsv = kind == "long" and render_cfg.get("long_encoder") == "h264_qsv"
    video_encoding = (["-c:v", "h264_qsv", "-preset", "fast", "-global_quality", "20" if use_1080p else "23"] if use_qsv else
                      ["-c:v", "libx264", "-preset", str(render_cfg.get("preset", "veryfast")), "-crf", "18" if use_1080p else "21"])
    intermediate_video_encoding = (
        ["-c:v", "libx264", "-preset", str(render_cfg.get("preset", "veryfast")), "-crf", "14"]
        if (use_1080p and not use_qsv)
        else video_encoding
    )
    enc_threads = str(max(1, min(4, int(render_cfg.get("encoder_threads", 4))))) if use_1080p else "1"
    if not (320 <= width <= 1920 and 320 <= height <= 1920 and 15 <= fps <= 60):
        raise ValueError("render dimensions or frame rate are outside safe bounds")
    segment_receipts: list[dict] = []
    segment_paths: list[Path] = []
    durations: list[float] = []
    segment_visual_receipts: list[dict] = []
    use_segment_visuals = kind == "long" or segment_layouts_enabled
    for idx, seg in enumerate(segs):
        render_start = float(seg.get("render_source_start", seg["source_start"]))
        render_end = float(seg.get("render_source_end", seg["source_end"]))
        duration = float(seg.get("render_duration_seconds",
            seg.get("duration", render_end - render_start)))
        if render_end <= render_start or duration <= 0 or duration > (render_end - render_start + .05):
            raise RuntimeError(f"invalid bounded source window for segment {idx + 1}")
        src = _inside(root, seg.get("source_path", source_path))
        inputs: list[Path] = [src]
        narration_index = None
        if seg.get("narration_path"):
            narration_index = len(inputs)
            inputs.append(_inside(root, seg["narration_path"]))
        base_cmd = [ffmpeg, "-nostdin", "-n", "-hide_banner", "-loglevel", "error",
                    "-filter_threads", "1", "-filter_complex_threads", "1",
                    "-ss", f"{render_start:.3f}", "-t", f"{duration:.3f}", "-threads", "1", "-i", str(src)]
        if narration_index is not None:
            base_cmd += ["-threads", "1", "-i", str(inputs[narration_index])]
        filters: list[str] = []
        visual_result = {"status": "PASS", "geometry": {}, "issues": [], "extra_inputs": []}
        visual_layout = seg.get("visual_layout") if isinstance(seg.get("visual_layout"), dict) else {}
        layout_enabled = visual_layout.get("enabled") is True
        camera_plan = seg.get("reviewed_camera_plan")
        camera_plan_enabled = isinstance(camera_plan, dict) and camera_plan.get("enabled") is True
        if camera_plan_enabled and layout_enabled:
            raise RuntimeError("a segment cannot combine a reviewed camera plan and visual card layout")
        if (project.get("source_dialogue_profile") is True and kind == "long"
                and seg.get("beat_type") == "receipt" and project.get("source_dialogue_mode") == "conversation_with_receipts"):
            from klippingsa_source_dialogue import receipt_filter
            from style_fingerprint import probe_media
            probe = probe_media(src)
            video_label = f"receipt{idx}"
            cue = segs[idx - 1]
            background = run_dir / f"receipt_spine_{idx:03d}.png"
            last_safe_frame = max(float(cue["source_start"]), float(cue["source_end"]) - .10)
            frame_proc = subprocess.run(
                [ffmpeg, "-nostdin", "-v", "error", "-n", "-ss", str(last_safe_frame), "-i",
                 str(_inside(root, cue["source_path"])), "-frames:v", "1", str(background)],
                capture_output=True, timeout=remaining_timeout(deadline, 30), env={**os.environ, **SAFE_ENV})
            asset_input = None
            if frame_proc.returncode == 0 and background.is_file():
                asset_input = f"{len(inputs)}:v"
                base_cmd += ["-loop", "1", "-threads", "1", "-i", str(background)]
                inputs.append(background)
            graph, geometry = receipt_filter("0:v", video_label, width, height,
                                             probe["height"] > probe["width"], background=asset_input)
            if asset_input:
                geometry["background_sha256"] = _sha(background)
                geometry["background_source_seconds"] = last_safe_frame
            filters.append(graph)
            visual_result["geometry"] = geometry
        elif kind == "long" and camera_plan_enabled:
            from klippingsa_story_visuals import build_visual_filter
            from style_fingerprint import probe_media
            source_probe = probe_media(src)
            if not isinstance(source_probe, dict) or not source_probe.get("width") or not source_probe.get("height"):
                raise RuntimeError(f"actual source dimensions unavailable for camera plan on segment {idx + 1}")
            media_dimensions = (source_probe["width"], source_probe["height"])
            camera_project = {"kind": "short", "reviewed_camera_plan": camera_plan}
            visual_result = build_visual_filter(camera_project, width=width, height=height,
                source_sha256=str(seg.get("source_sha256", "")), root=code_root or root, data_root=root,
                source_start=render_start, source_end=render_end, media_dimensions=media_dimensions,
                input_label="0:v", camera_label=f"segcamera{idx}")
            if visual_result.get("status") != "PASS":
                raise RuntimeError("reviewed long camera plan held: " + "; ".join(visual_result.get("issues", [])))
            filters.append(str(visual_result.get("filtergraph", "[0:v]null[segcamera]")))
            video_label = str(visual_result.get("output_label", f"segcamera{idx}"))
        elif use_segment_visuals:
            from klippingsa_story_visuals import build_segment_visual_filter
            from style_fingerprint import probe_media
            dimensions = None
            if layout_enabled:
                source_probe = probe_media(src)
                if not isinstance(source_probe, dict) or not source_probe.get("width") or not source_probe.get("height"):
                    raise RuntimeError(f"actual source dimensions unavailable for segment visual layout {idx + 1}")
                dimensions = (source_probe["width"], source_probe["height"])
            source_label = f"segmentin{idx}"
            filters.append(f"[0:v]setpts=PTS-STARTPTS[{source_label}]")
            asset_idx = len(inputs)
            visual_result = build_segment_visual_filter(seg, width=width, height=height,
                source_sha256=str(seg.get("source_sha256", "")), root=code_root or root,
                data_root=root, input_label=source_label, asset_label=f"{asset_idx}:v",
                output_label=f"segvisual{idx}", media_dimensions=dimensions)
            if visual_result.get("status") != "PASS":
                raise RuntimeError("segment visual layout held: " + "; ".join(visual_result.get("issues", [])))
            for extra in visual_result.get("extra_inputs", []):
                asset = _inside(root, extra["path"])
                asset_options = (["-ss", str(extra["source_start"]), "-t", str(extra["source_duration"])]
                                 if extra.get("media_type") == "video" else ["-loop", "1", "-t", f"{duration:.3f}"])
                base_cmd += [*asset_options, "-threads", "1", "-i", str(asset)]
                inputs.append(asset)
            filters.append(str(visual_result.get("filtergraph", "")))
            video_label = str(visual_result.get("output_label", f"segvisual{idx}"))
            if visual_layout.get("mode") == "commentary_card":
                card_motion_lbl = f"segcardmot{idx}"
                bar_y = max(24, height - 56)
                wave_y = max(12, height - 38)
                bar_w_max = max(120, width - 192)
                wave_w_max = max(96, width // 3)
                seg_dur_safe = max(1.0, float(duration or 1.0))
                filters.append(
                    f"[{video_label}]"
                    f"drawbox=x=96:y={bar_y}:w={bar_w_max}:h=10:color=0x334155@0.55:t=fill,"
                    f"drawbox=x=96:y={bar_y}:w='max(16,trunc({bar_w_max}*min(1,t/{seg_dur_safe:.2f})))':h=10:color=0xF5C518@0.95:t=fill,"
                    f"drawbox=x=96:y={wave_y}:w='max(24,trunc({wave_w_max}*(0.25+0.75*abs(sin(t*2.4)))))':h=4:color=0x38BDF8@0.85:t=fill"
                    f"[{card_motion_lbl}]"
                )
                video_label = card_motion_lbl
        elif kind == "short" and visual_active:
            from klippingsa_story_visuals import build_visual_filter
            from style_fingerprint import probe_media
            probe = probe_media(src)
            media_dimensions = (probe.get("width"), probe.get("height"))
            declared = short_plan.get("source_dimensions") or []
            if list(declared) != [media_dimensions[0], media_dimensions[1]]:
                raise RuntimeError("reviewed Short crop dimensions do not match the actual source video")
            visual_result = build_visual_filter(project, width=width, height=height,
                source_sha256=str(seg.get("source_sha256", "")), root=code_root or root, data_root=root,
                source_start=render_start, source_end=render_end, media_dimensions=media_dimensions,
                input_label="0:v", camera_label=f"segcamera{idx}")
            if visual_result.get("status") != "PASS":
                raise RuntimeError("source-reviewed visual filter held: " + "; ".join(visual_result.get("issues", [])))
            for extra in visual_result.get("extra_inputs", []):
                asset = _inside(root, extra["path"])
                base_cmd += ["-threads", "1", "-i", str(asset)]
                inputs.append(asset)
            filters.append(str(visual_result.get("filtergraph", "[0:v]null[segcamera]")))
            video_label = str(visual_result.get("output_label", "segcamera"))
        else:
            video_label = f"segvisual{idx}"
            filters.append(f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[{video_label}]")
        if (kind == "long" and project.get("source_dialogue_profile") is True
                and seg.get("cold_open_rms") and seg.get("beat_type") != "receipt"
                and not use_v3
                and os.environ.get("SA_BOT_KLIPPINGSA_LONG_VISUAL_RHYTHM") == "1"):
            rhythm_label = f"segrhythm{idx}"
            filters.append(
                f"[{video_label}]crop=w='trunc(iw/1.07/2)*2':h='trunc(ih/1.07/2)*2':"
                f"x='(iw-ow)/2':y='(ih-oh)*0.24',"
                f"scale={width}:{height}:flags=lanczos,setsar=1[{rhythm_label}]"
            )
            video_label = rhythm_label
        elif (kind == "long" and project.get("source_dialogue_profile") is True
                and not seg.get("cold_open_rms") and seg.get("beat_type") != "receipt"
                and not (layout_enabled and visual_layout.get("mode") == "commentary_card")
                and not seg.get("narration_path")
                and os.environ.get("SA_BOT_KLIPPINGSA_LONG_VISUAL_RHYTHM") == "1"):
            rhythm_label = f"segrhythm{idx}"
            if use_v3:
                nd_zoom = 1.22
                zoom_w = int((width * nd_zoom) // 2 * 2)
                zoom_h = int((height * nd_zoom) // 2 * 2)
                has_explicit_wins = (
                    ("emphasis_zoom_windows" in seg)
                    or ("emphasis_zoom_windows_untrimmed" in project)
                    or ("emphasis_zoom_windows" in project)
                )
                if "emphasis_zoom_windows" in seg:
                    raw_wins = seg.get("emphasis_zoom_windows") or []
                else:
                    raw_wins = (
                        project.get("emphasis_zoom_windows_untrimmed")
                        if "emphasis_zoom_windows_untrimmed" in project
                        else (project.get("emphasis_zoom_windows") or [])
                    )
                    if project.get("source_dialogue_mode") == "trending_multi_clip" and raw_wins:
                        first_body = next((s for s in segs if not s.get("cold_open_rms")), segs[0])
                        body_rel_off = max(0.0, float(seg.get("output_start", 0.0)) - float(first_body.get("output_start", 0.0)))
                        sliced_wins = []
                        for w_item in raw_wins:
                            if not isinstance(w_item, dict):
                                continue
                            ws_rel = float(w_item.get("start", 0.0) or 0.0) - body_rel_off
                            we_rel = float(w_item.get("end", 0.0) or 0.0) - body_rel_off
                            if we_rel > 2.0 and ws_rel < duration - 1.5:
                                sliced_wins.append({**w_item, "start": max(0.0, ws_rel), "end": min(duration, we_rel)})
                        raw_wins = sliced_wins
                parsed_wins: list[tuple[float, float, int, int]] = []
                prev_ze = 0.0
                for zw in sorted(
                    (w for w in raw_wins if isinstance(w, dict)),
                    key=lambda item: float(item.get("start", 0.0) or 0.0),
                ):
                    try:
                        zs = max(2.0, prev_ze + 1.5 if prev_ze > 0.0 else 2.0, min(duration - 3.0, float(zw["start"])))
                        ze = min(duration - 0.5, float(zw["end"]))
                        if ze < zs + 2.0:
                            continue
                        try:
                            cx_ratio = min(1.0, max(0.0, float(zw.get("cx", 0.5) if zw.get("cx") is not None else 0.5)))
                        except (TypeError, ValueError):
                            cx_ratio = 0.5
                        try:
                            cy_ratio = min(1.0, max(0.0, float(zw.get("cy", 0.34) if zw.get("cy") is not None else 0.34)))
                        except (TypeError, ValueError):
                            cy_ratio = 0.34
                        px = max(0, min(zoom_w - width, int(round((zoom_w - width) * cx_ratio))))
                        py = max(0, min(zoom_h - height, int(round((zoom_h - height) * cy_ratio))))
                        parsed_wins.append((zs, ze, px, py))
                        prev_ze = ze
                    except (KeyError, TypeError, ValueError):
                        continue
                if parsed_wins:
                    enable_expr = "+".join(f"between(t,{zs:.2f},{ze:.2f})" for zs, ze, _, _ in parsed_wins)
                    x_expr = "clip(" + "+".join(
                        f"between(t,{zs:.2f},{ze:.2f})*{px}" for zs, ze, px, _ in parsed_wins
                    ) + f",0,{zoom_w - width})"
                    y_expr = "clip(" + "+".join(
                        f"between(t,{zs:.2f},{ze:.2f})*{py}" for zs, ze, _, py in parsed_wins
                    ) + f",0,{zoom_h - height})"
                    filters.append(
                        f"[{video_label}]split[{video_label}_w][{video_label}_z];"
                        f"[{video_label}_z]scale={zoom_w}:{zoom_h}:flags=lanczos,"
                        f"crop={width}:{height}:x='{x_expr}':y='{y_expr}'[{video_label}_zm];"
                        f"[{video_label}_w][{video_label}_zm]overlay=x=0:y=0:enable='{enable_expr}'[{rhythm_label}]"
                    )
                elif has_explicit_wins:
                    filters.append(f"[{video_label}]null[{rhythm_label}]")
                else:
                    x_mid = max(0, (zoom_w - width) // 2)
                    y_mid = max(0, int((zoom_h - height) * 0.34))
                    filters.append(
                        f"[{video_label}]split[{video_label}_w][{video_label}_z];"
                        f"[{video_label}_z]scale={zoom_w}:{zoom_h}:flags=lanczos,crop={width}:{height}:{x_mid}:{y_mid}[{video_label}_zm];"
                        f"[{video_label}_w][{video_label}_zm]overlay=x=0:y=0:enable='between(mod(t,18),7,13)'[{rhythm_label}]"
                    )
            else:
                filters.append(
                    f"[{video_label}]crop=w='if(lt(mod(t,20),10),iw,trunc(iw/1.14/2)*2)':"
                    f"h='if(lt(mod(t,20),10),ih,trunc(ih/1.14/2)*2)':"
                    f"x='(iw-ow)/2':y='if(lt(mod(t,20),10),0,(ih-oh)*0.24)',"
                    f"scale={width}:{height}:flags=lanczos,setsar=1[{rhythm_label}]"
                )
            video_label = rhythm_label
        if (kind == "long" and use_v3 and project.get("source_dialogue_profile") is True
                and not seg.get("cold_open_rms") and seg.get("beat_type") != "receipt" and duration >= 20.0):
            filters.append(f"[{video_label}]fade=t=out:st={max(0.0, duration - 0.45):.3f}:d=0.45,fps={fps},format=yuv420p,setsar=1[vout]")
        else:
            filters.append(f"[{video_label}]fps={fps},format=yuv420p,setsar=1[vout]")
        audio_dips = []
        if narration_index is not None:
            audio_input = narration_index
            filters.append(f"[{audio_input}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=duration={duration:.3f},asetpts=PTS-STARTPTS[aout]")
        else:
            audio_dip_filter = ""
            if protected_audio:
                from klippingsa_audio_dips import aligned_dips, dip_filter

                audio_dips = aligned_dips(seg.get("cut_words", []), source_start=render_start, duration=duration,
                    output_start=sum(durations), kind=kind,
                    extra_terms=config.get("source_dialogue_extra_dip_terms") or project.get("audio_dip_extra_terms") or (),
                    pad=float(project.get("audio_dip_pad", 0.025)))
                audio_dip_filter = dip_filter(audio_dips)
            seg_comp = (
                ",highpass=f=80,equalizer=f=135:t=q:w=1.2:g=2.2,equalizer=f=320:t=q:w=1.5:g=-3.0,equalizer=f=3600:t=q:w=1.2:g=2.4,"
                "dynaudnorm=f=50:g=5:p=0.92:m=32.0:r=0.42:s=10.0:b=1,"
                "acompressor=threshold=-21dB:ratio=5.5:attack=2:release=65:makeup=3.0dB,"
                "alimiter=limit=0.90:attack=2:release=25"
                if (kind == "long" and use_v3)
                else ""
            )
            if kind == "long" and use_v3 and duration >= 20.0:
                out_fade_d = 0.55
            elif kind == "long" and use_v3 and seg.get("cold_open_rms"):
                out_fade_d = 0.18
            else:
                out_fade_d = 0.08
            seg_fade = f",afade=t=in:st=0:d=0.025,afade=t=out:st={max(0.0, duration - out_fade_d):.3f}:d={out_fade_d:.2f}" if duration >= 0.35 else ""
            speech = f"[0:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,atrim=duration={duration:.3f},asetpts=PTS-STARTPTS{seg_comp}{seg_fade}"
            if seg.get("cold_open_rms"):
                music_bed = None
                try:
                    from klippingsa_viral_inserts import ensure_studio_bed_wav
                    music_bed = ensure_studio_bed_wav(run_dir)
                except Exception:
                    music_bed = None
                if music_bed is None:
                    bed_candidates = [
                        (code_root or root) / "assets/klippingsa_brand/klippingsa_music_bed.m4a",
                        Path(__file__).resolve().parent / "assets/klippingsa_brand/klippingsa_music_bed.m4a",
                    ]
                    music_bed = next((p for p in bed_candidates if p.is_file()), None)
                if music_bed is not None:
                    bed_idx = len(inputs)
                    inputs.append(music_bed)
                    base_cmd += ["-stream_loop", "-1", "-t", f"{duration:.3f}", "-threads", "1", "-i", str(music_bed)]
                    riser_st = max(0.0, duration - 1.25)
                    fade_out_open = max(0.0, duration - 0.12)
                    filters.append(speech + "[opening_dialogue]")
                    filters.append(
                        f"[{bed_idx}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,"
                        f"volume='0.28+0.14*max(0,min(1,(t-{riser_st:.3f})/1.15))':eval=frame,"
                        f"lowpass=f=3200,afade=t=in:st=0:d=0.20,afade=t=out:st={fade_out_open:.3f}:d=0.12[opening_bed]"
                    )
                    speech = "[opening_dialogue][opening_bed]amix=inputs=2:normalize=0:duration=first"
            elif use_v3 and kind == "long" and not seg.get("cold_open_rms") and seg.get("beat_type") != "receipt":
                try:
                    from klippingsa_viral_inserts import ensure_studio_bed_wav
                    music_bed = ensure_studio_bed_wav(run_dir)
                except Exception:
                    music_bed = None
                if music_bed is None:
                    bed_candidates = [
                        (code_root or root) / "assets/klippingsa_brand/klippingsa_music_bed.m4a",
                        Path(__file__).resolve().parent / "assets/klippingsa_brand/klippingsa_music_bed.m4a",
                    ]
                    music_bed = next((p for p in bed_candidates if p.is_file()), None)
                if music_bed is not None:
                    bed_idx = len(inputs)
                    inputs.append(music_bed)
                    base_cmd += ["-stream_loop", "-1", "-t", f"{duration:.3f}", "-threads", "1", "-i", str(music_bed)]
                    fade_out_body = max(0.0, duration - 0.65)
                    filters.append(speech + "[body_dialogue]")
                    filters.append(
                        f"[{bed_idx}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,"
                        f"volume=0.85,highpass=f=70,lowpass=f=3400,afade=t=in:st=0:d=0.45,afade=t=out:st={fade_out_body:.3f}:d=0.60[body_bed]"
                    )
                    speech = "[body_dialogue][body_bed]amix=inputs=2:normalize=0:duration=first"
            elif project.get("viral_audio_bed") is True and kind == "short":
                filters.append(speech + "[viral_dialogue]")
                fade_out_bed = max(0.0, duration - 0.50)
                filters.append(
                    f"aevalsrc=exprs='0.014*(0.55*sin(2*PI*110*t)+0.30*sin(2*PI*164.81*t)+0.20*sin(2*PI*220*t))*(0.72+0.28*sin(2*PI*0.5*t))'"
                    f":s=48000:d={duration:.3f}:c=stereo,lowpass=f=420,afade=t=in:st=0:d=0.35,"
                    f"afade=t=out:st={fade_out_bed:.3f}:d=0.50,aformat=sample_fmts=s16:channel_layouts=stereo[viral_bed]"
                )
                speech = "[viral_dialogue][viral_bed]amix=inputs=2:normalize=0:duration=first"
            filters.append(f"{speech}{audio_dip_filter}[aout]")
        intermediate = run_dir / f"{kind}_segment_{idx + 1:03d}.mkv"
        cmd = base_cmd + ["-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
            *intermediate_video_encoding,
            "-threads", enc_threads, "-r", str(fps), "-pix_fmt", "yuv420p",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-t", f"{duration:.3f}", str(intermediate)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=remaining_timeout(deadline, max(240, duration * 12)),
                              env={**os.environ, **SAFE_ENV})
        if proc.returncode or not intermediate.is_file() or intermediate.stat().st_size < 1024:
            raise RuntimeError(f"segment {idx + 1} FFmpeg failed: " + (proc.stderr or "no valid intermediate")[-500:])
        applied_spans: list[list[float]] | None = None
        raw_seg_keep = (
            project.get("jump_cut_keep_spans")
            if (kind == "short" and len(segs) == 1)
            else (seg.get("jump_cut_keep_spans") if kind == "long" else None)
        )
        if isinstance(raw_seg_keep, list) and raw_seg_keep:
            valid_spans = [
                (max(0.0, float(span[0])), min(duration, float(span[1])))
                for span in raw_seg_keep
                if isinstance(span, (list, tuple)) and len(span) >= 2
                and isinstance(span[0], (int, float)) and isinstance(span[1], (int, float))
                and min(duration, float(span[1])) - max(0.0, float(span[0])) >= 0.15
            ]
            if valid_spans:
                tight = run_dir / f"{kind}_segment_{idx + 1:03d}_tight.mkv"
                trimmed_dur = sum(sp_b - sp_a for sp_a, sp_b in valid_spans)
                tight_cmd = [ffmpeg, "-nostdin", "-n", "-hide_banner", "-loglevel", "error",
                             "-filter_threads", "1", "-filter_complex_threads", "1"]
                tight_filters: list[str] = []
                concat_refs: list[str] = []
                cut_fade = 0.045 if kind == "long" else 0.012
                for s_i, (sp_a, sp_b) in enumerate(valid_spans):
                    sp_dur = sp_b - sp_a
                    tight_cmd += ["-ss", f"{sp_a:.4f}", "-t", f"{sp_dur:.4f}", "-threads", "1", "-i", str(intermediate)]
                    afade_in = f"afade=t=in:st=0:d={cut_fade:.3f}:curve=qsin," if s_i > 0 else ""
                    afade_out = f"afade=t=out:st={max(0.0, sp_dur - cut_fade):.4f}:d={cut_fade:.3f}:curve=qsin," if s_i < len(valid_spans) - 1 else ""
                    tight_filters.append(f"[{s_i}:v]setpts=PTS-STARTPTS[jv{s_i}]")
                    tight_filters.append(f"[{s_i}:a]{afade_in}{afade_out}asetpts=PTS-STARTPTS[ja{s_i}]")
                    concat_refs.append(f"[jv{s_i}][ja{s_i}]")
                tight_filters.append(f"{''.join(concat_refs)}concat=n={len(valid_spans)}:v=1:a=1[vtight][atight]")
                tight_cmd += ["-filter_complex", ";".join(tight_filters), "-map", "[vtight]", "-map", "[atight]",
                              *video_encoding, "-threads", "1", "-r", str(fps), "-pix_fmt", "yuv420p",
                              "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-t", f"{trimmed_dur:.3f}", str(tight)]
                tight_proc = subprocess.run(tight_cmd, capture_output=True, text=True,
                                            timeout=remaining_timeout(deadline, max(240, trimmed_dur * 12)),
                                            env={**os.environ, **SAFE_ENV})
                if tight_proc.returncode or not tight.is_file() or tight.stat().st_size < 1024:
                    raise RuntimeError(f"segment {idx + 1} jump-cut FFmpeg failed: " + (tight_proc.stderr or "no valid tight intermediate")[-500:])
                intermediate = tight
                duration = trimmed_dur
                applied_spans = [[round(sp_a, 4), round(sp_b, 4)] for sp_a, sp_b in valid_spans]
                if protected_audio and audio_dips:
                    remapped_dips = []
                    for d_a, d_b in audio_dips:
                        na = remap_time_through_spans(d_a, applied_spans)
                        nb = remap_time_through_spans(d_b, applied_spans)
                        if nb - na >= 0.04:
                            remapped_dips.append((na, nb))
                    audio_dips = remapped_dips
        segment_paths.append(intermediate)
        durations.append(duration)
        segment_receipts.append({"segment_id": seg.get("id"), "path": str(intermediate),
            "sha256": _sha(intermediate), "bytes": intermediate.stat().st_size,
            "requested_duration_seconds": duration, "ffmpeg_argv": cmd, "ffmpeg_returncode": proc.returncode})
        if applied_spans is not None:
            segment_receipts[-1]["jump_cut_keep_spans"] = applied_spans
        if protected_audio:
            segment_receipts[-1]["profanity_audio_dips"] = [[round(start, 6), round(end, 6)] for start, end in audio_dips]
        if use_segment_visuals or visual_active or visual_result["geometry"]:
            segment_visual_receipts.append({"segment_id": seg.get("id"),
                "status": visual_result.get("status"), "geometry": visual_result.get("geometry"),
                "issues": visual_result.get("issues", [])})
        if project.get("source_dialogue_profile") is True and project.get("brand_bumper_after") == idx + 1:
            from klippingsa_source_dialogue import brand_intermediate
            bumper = run_dir / f"{kind}_bumper.mkv"
            seconds = brand_intermediate(bumper, width=width, height=height, fps=fps, outro=False, ffmpeg=ffmpeg,
                                         montage=bool(project.get("cold_open_count")))
            segment_paths.append(bumper)
            durations.append(seconds)
            segment_receipts.append({"segment_id": "KLIPPINGSA-BUMPER", "path": str(bumper),
                                     "sha256": _sha(bumper), "duration_seconds": seconds})

    content_duration = sum(durations)
    from klippingsa_entertainment import checked_finish, outro_intermediate, chapter_fades
    finish = checked_finish(project, root=code_root or root, data_root=root)
    if finish:
        outro = outro_intermediate(finish, run_dir / f"{kind}_outro.mkv", width=width, height=height, ffmpeg=ffmpeg)
        segment_paths.append(outro)
        durations.append(finish["duration_seconds"])
        segment_receipts.append({"segment_id": "KLIPPINGSA-OUTRO", "path": str(outro), "sha256": _sha(outro),
                                 "asset_sha256": finish["sha256"], "duration_seconds": finish["duration_seconds"]})
    elif project.get("source_dialogue_profile") is True and (
            kind == "long" or (kind == "short" and project.get("source_dialogue_short_outro") is True)):
        from klippingsa_source_dialogue import brand_intermediate
        outro = run_dir / f"{kind}_outro.mkv"
        seconds = brand_intermediate(outro, width=width, height=height, fps=fps, outro=True, ffmpeg=ffmpeg, body_duration_s=content_duration)
        segment_paths.append(outro)
        durations.append(seconds)
        segment_receipts.append({"segment_id": "KLIPPINGSA-OUTRO", "path": str(outro),
                                 "sha256": _sha(outro), "duration_seconds": seconds})
    concat_list = run_dir / f"{kind}_concat.ffconcat"
    def ffconcat_quote(path: Path) -> str:
        return path.resolve().as_posix().replace("'", "'\\''")
    lines = ["ffconcat version 1.0"]
    for path, duration in zip(segment_paths, durations):
        lines.extend([f"file '{ffconcat_quote(path)}'", f"duration {duration:.6f}"])
    concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
    total_duration = sum(durations)
    visual_result = {"status": "PASS", "geometry": {}, "issues": [], "extra_inputs": []}
    concat_input = ["-f", "concat", "-safe", "0", "-threads", "1", "-i", str(concat_list)]
    filters: list[str] = []
    next_in = 1
    if kind != "short" and visual_active:
        from klippingsa_story_visuals import build_visual_filter
        visual_result = build_visual_filter(project, width=width, height=height,
            source_sha256=str(segs[0].get("source_sha256", "")), root=code_root or root,
            data_root=root, source_start=0.0, source_end=total_duration,
            input_label="0:v", inset_label="1:v")
        if visual_result.get("status") != "PASS":
            raise RuntimeError("source-reviewed visual filter held: " + "; ".join(visual_result.get("issues", [])))
        for extra in visual_result.get("extra_inputs", []):
            asset = _inside(root, extra["path"])
            concat_input += ["-loop", "1", "-t", f"{total_duration:.3f}", "-threads", "1", "-i", str(asset)]
            next_in += 1
    if kind != "short" and visual_active:
        filters.append(str(visual_result.get("filtergraph", "[0:v]null[joinedv]")))
        video_input_label = str(visual_result.get("output_label", "joinedv"))
    else:
        video_input_label = "joinedv"
        filters.append("[0:v]null[joinedv]")
    long_receipts_active = (
        (kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_RECEIPTS") == "1")
        or (kind == "short" and bool(project.get("video_receipts")))
    )
    active_receipt_spans: list[tuple[float, float]] = []
    if long_receipts_active and isinstance(project.get("video_receipts"), list):
        for vr in project["video_receipts"]:
            if not isinstance(vr, dict) or not vr.get("clip_path"):
                continue
            if not _inside(root, vr["clip_path"]).is_file():
                continue
            vs = max(0.0, min(total_duration - 0.5, float(vr.get("start", 0.0))))
            ve = max(vs + 0.5, min(total_duration, float(vr.get("end", vs + 4.5))))
            active_receipt_spans.append((vs, ve))
    long_inserts_active = kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_INSERTS") == "1"
    if (kind == "short" or long_inserts_active) and isinstance(project.get("viral_inserts"), list):
        _deduplicate_social_cards_and_inserts(project)
        for i, ins in enumerate(project["viral_inserts"]):
            if not isinstance(ins, dict) or not ins.get("path"):
                continue
            card_path = _inside(root, ins["path"])
            s = max(0.0, min(total_duration - 0.1, float(ins.get("start", 0.0))))
            e = max(s + 0.1, min(total_duration, float(ins.get("end", s + 2.2))))
            if active_receipt_spans:
                skip_ins = False
                for vs, ve in active_receipt_spans:
                    if e > (vs - 0.35) and s < (ve + 0.35):
                        clamped_e = round(vs - 0.35, 3)
                        if clamped_e - s >= 1.5:
                            e = clamped_e
                        else:
                            skip_ins = True
                            break
                if skip_ins or (e - s) < 1.5:
                    continue
            fade_in = 0.16 if use_v3 else 0.15
            fade_out_d = 0.18 if use_v3 else 0.18
            fade_out = max(s + 0.05, e - fade_out_d)
            x, y = int(ins.get("x", 0)), int(ins.get("y", 200))
            in_idx = next_in
            next_in += 1
            concat_input += ["-loop", "1", "-t", f"{total_duration:.3f}", "-threads", "1", "-i", str(card_path)]
            filters.append(
                f"[{in_idx}:v]format=rgba,fade=t=in:st={s:.3f}:d={fade_in:.2f}:alpha=1,"
                f"fade=t=out:st={fade_out:.3f}:d={fade_out_d:.2f}:alpha=1[vi{i}]"
            )
            if use_v3 and ins.get("card_kind") == "context_callout":
                x_expr = str(x)
                y_expr = f"'{y}+14*pow(1-min(1,max(0,(t-{s:.3f})/0.16)),3)'"
            elif use_v3 and ins.get("card_kind") in ("tweet_receipt", "fan_comment", "person_receipt"):
                if ins.get("slide_side") == "center":
                    x_expr = str(x)
                    y_expr = f"'{y}-26*pow(1-min(1,max(0,(t-{s:.3f})/0.16)),3)'"
                else:
                    slide_dir = -1 if (ins.get("slide_side") == "left" or x < width // 2) else 1
                    dx = slide_dir * 48
                    x_expr = f"'{x}+({dx})*pow(1-min(1,max(0,(t-{s:.3f})/0.16)),3)+({dx})*pow(min(1,max(0,(t-{fade_out:.3f})/0.18)),3)'"
                    y_expr = str(y)
            elif use_v3 and ins.get("card_kind") in ("context_banner", "subject"):
                x_expr = str(x)
                y_expr = f"'{y}+38*pow(1-min(1,max(0,(t-{s:.3f})/0.16)),3)+28*pow(min(1,max(0,(t-{fade_out:.3f})/0.18)),3)'"
            else:
                x_expr = str(x)
                y_expr = f"'{y}+38*(1-min(1,max(0,(t-{s:.3f})/0.22)))+5*sin((t-{s:.3f})*3.2)'"
            filters.append(
                f"[{video_input_label}][vi{i}]overlay=x={x_expr}:y={y_expr}:"
                f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vio{i}]"
            )
            video_input_label = f"vio{i}"
    long_receipts_active = (
        (kind == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_RECEIPTS") == "1")
        or (kind == "short" and bool(project.get("video_receipts")))
    )
    neural_cfg = project.get("neural_director_params") if isinstance(project.get("neural_director_params"), dict) else {}
    t_ease_in = 0.16 if use_v3 else max(0.20, min(0.34, float(neural_cfg.get("transition_duration_s", 0.26) or 0.26)))
    t_ease_out = 0.18 if use_v3 else max(0.18, min(0.30, t_ease_in - 0.04))
    if long_receipts_active and isinstance(project.get("video_receipts"), list):
        pip_ratio = (
            max(0.34, min(0.38, float(neural_cfg.get("pip_receipt_scale", 0.36) or 0.36)))
            if use_v3
            else max(0.30, min(0.33, float(neural_cfg.get("pip_receipt_scale", 0.31) or 0.31)))
        )
        pip_w = int(round(width * pip_ratio))
        pip_h = int(round(pip_w * 9.0 / 16.0))
        pip_w -= pip_w % 2
        pip_h -= pip_h % 2
        badge_h = 72 if use_v3 else 76
        badge_y = 24 if use_v3 else 28
        pip_y = badge_y + badge_h + 4
        for r_idx, vr in enumerate(project["video_receipts"]):
            if not isinstance(vr, dict) or not vr.get("clip_path"):
                continue
            clip_p = _inside(root, vr["clip_path"])
            if not clip_p.is_file():
                continue
            side = str(vr.get("side") or "center").strip().lower()
            if side == "left":
                r_pip_x = 48 if use_v3 else 42
                r_badge_y = 40 if use_v3 else 28
                slide_dir = -1
            elif side == "right":
                r_pip_x = max(24, width - pip_w - (48 if use_v3 else 42))
                r_badge_y = 155 if use_v3 else 160
                slide_dir = 1
            else:
                r_pip_x = max(24, (width - pip_w) // 2)
                r_badge_y = 36 if use_v3 else 28
                slide_dir = 0
            r_pip_y = r_badge_y + badge_h + 4
            s = max(0.0, min(total_duration - 0.5, float(vr.get("start", 0.0))))
            e = max(s + 0.5, min(total_duration, float(vr.get("end", s + 4.5))))
            dur = max(0.5, e - s)
            fade_out = max(s + 0.25, e - t_ease_out)
            in_idx = next_in
            next_in += 1
            concat_input += ["-threads", "1", "-i", str(clip_p)]
            if use_v3 or kind == "short":
                fade_d = 0.24
                fade_out_fl = max(s + 0.25, e - fade_d)
                scale_crop = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
                    if kind == "short"
                    else f"scale={width}:{height}"
                )
                filters.append(
                    f"[{in_idx}:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS+{s:.3f}/TB,"
                    f"{scale_crop},format=rgba,"
                    f"fade=t=in:st={s:.3f}:d={fade_d:.2f}:alpha=1,fade=t=out:st={fade_out_fl:.3f}:d={fade_d:.2f}:alpha=1[vrec{r_idx}]"
                )
                filters.append(
                    f"[{video_input_label}][vrec{r_idx}]overlay=x=0:y=0:"
                    f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vreco{r_idx}]"
                )
            else:
                filters.append(
                    f"[{in_idx}:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS+{s:.3f}/TB,"
                    f"scale={pip_w}:{pip_h}[vrec{r_idx}]"
                )
                filters.append(
                    f"[{video_input_label}][vrec{r_idx}]overlay=x={r_pip_x}:y={r_pip_y}:"
                    f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vreco{r_idx}]"
                )
            video_input_label = f"vreco{r_idx}"
            if vr.get("badge_path"):
                badge_p = _inside(root, vr["badge_path"])
                if badge_p.is_file():
                    b_idx = next_in
                    next_in += 1
                    concat_input += ["-loop", "1", "-t", f"{total_duration:.3f}", "-threads", "1", "-i", str(badge_p)]
                    if use_v3 or kind == "short":
                        bw = int(round(width * (0.88 if kind == "short" else 0.68)))
                        bh = max(48, int(round(bw * 92 / 920)))
                        bw -= bw % 2
                        bh -= bh % 2
                        fade_d = 0.24
                        fade_out_fl = max(s + 0.25, e - fade_d)
                        bx = max(24, (width - bw) // 2) if kind == "short" else 48
                        by = max(140, int(round(height * 0.22))) if kind == "short" else 42
                        filters.append(
                            f"[{b_idx}:v]format=rgba,scale={bw}:{bh},"
                            f"fade=t=in:st={s:.3f}:d={fade_d:.2f}:alpha=1,fade=t=out:st={fade_out_fl:.3f}:d={fade_d:.2f}:alpha=1[vrb{r_idx}]"
                        )
                        filters.append(
                            f"[{video_input_label}][vrb{r_idx}]overlay=x={bx}:y={by}:"
                            f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vrbo{r_idx}]"
                        )
                    else:
                        filters.append(f"[{b_idx}:v]format=rgba,scale={pip_w}:{badge_h}[vrb{r_idx}]")
                        filters.append(
                            f"[{video_input_label}][vrb{r_idx}]overlay=x={r_pip_x}:y={r_badge_y}:"
                            f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vrbo{r_idx}]"
                        )
                    video_input_label = f"vrbo{r_idx}"
            if vr.get("source_watermark_path") and (use_v3 or kind == "short"):
                wm_p = _inside(root, vr["source_watermark_path"])
                if wm_p.is_file():
                    wm_idx = next_in
                    next_in += 1
                    concat_input += ["-loop", "1", "-t", f"{total_duration:.3f}", "-threads", "1", "-i", str(wm_p)]
                    wm_w = max(220, int(round(width * 0.20)))
                    wm_h = max(32, int(round(wm_w * 38 / 280)))
                    wm_w -= wm_w % 2
                    wm_h -= wm_h % 2
                    fade_d = 0.24
                    fade_out_fl = max(s + 0.25, e - fade_d)
                    filters.append(
                        f"[{wm_idx}:v]format=rgba,scale={wm_w}:{wm_h},"
                        f"fade=t=in:st={s:.3f}:d={fade_d:.2f}:alpha=1,fade=t=out:st={fade_out_fl:.3f}:d={fade_d:.2f}:alpha=1[vrwm{r_idx}]"
                    )
                    filters.append(
                        f"[{video_input_label}][vrwm{r_idx}]overlay=x={max(24, width - wm_w - 42)}:y={max(24, height - wm_h - 36)}:"
                        f"enable='between(t,{s:.3f},{e:.3f})':eof_action=pass:shortest=0[vrwmo{r_idx}]"
                    )
                    video_input_label = f"vrwmo{r_idx}"
    if use_v3 and isinstance(project.get("viral_sfx"), list):
        bass_times = [
            round(float(sfx["time"]), 3)
            for sfx in project["viral_sfx"]
            if isinstance(sfx, dict) and sfx.get("kind") == "bass_drop" and 0.5 <= float(sfx.get("time", -1.0)) <= total_duration - 0.5
        ][:2]
        if bass_times:
            dx_terms = "+".join(
                f"between(t,{bt:.3f},{bt + 0.24:.3f})*(5*exp(-8*(t-{bt:.3f}))*sin(55*(t-{bt:.3f})))"
                for bt in bass_times
            )
            dy_terms = "+".join(
                f"between(t,{bt:.3f},{bt + 0.24:.3f})*(4*exp(-8*(t-{bt:.3f}))*cos(68*(t-{bt:.3f})))"
                for bt in bass_times
            )
            filters.append(
                f"[{video_input_label}]pad=iw+16:ih+16:8:8:black,"
                f"crop={width}:{height}:x='8+({dx_terms})':y='8+({dy_terms})'[vshake]"
            )
            video_input_label = "vshake"
    ass_path = project.get("overlay_ass_path")
    fades = chapter_fades(project, content_duration)
    if fades:
        filters.append(f"[{video_input_label}]{fades}[chapterv]")
        video_input_label = "chapterv"
    if ass_path:
        escaped = Path(ass_path).resolve().as_posix().replace(":", r"\:").replace("'", r"\'")
        filters.append(f"[{video_input_label}]ass='{escaped}'[outv]")
    else:
        filters.append(f"[{video_input_label}]null[outv]")
    sfx_labels = []
    if (kind == "short" or long_inserts_active) and isinstance(project.get("viral_sfx"), list):
        for j, sfx in enumerate(project["viral_sfx"]):
            if not isinstance(sfx, dict) or not sfx.get("path"):
                continue
            sfx_path = _inside(root, sfx["path"])
            sfx_kind_low = str(sfx.get("kind") or "").strip().casefold()
            if sfx_kind_low in {"riser", "siren", "alarm", "ding"} or any(
                bad_sfx in sfx_path.name.casefold() for bad_sfx in ("siren", "riser", "alarm", "ding")
            ):
                continue
            sfx_t = max(0.0, float(sfx.get("time", 0.0)))
            if sfx_t >= max(0.1, total_duration - 0.05):
                continue
            sfx_vol = max(0.02, min(0.08, float(sfx.get("volume", 0.08))))
            delay_ms = int(round(sfx_t * 1000.0))
            in_idx = next_in
            next_in += 1
            concat_input += ["-threads", "1", "-i", str(sfx_path)]
            filters.append(
                f"[{in_idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"volume={sfx_vol:.3f},adelay={delay_ms}|{delay_ms}[vsfx{j}]"
            )
            sfx_labels.append(f"[vsfx{j}]")
    expected_output_dips: list[list[float]] = []
    if protected_audio:
        clock = 0.0
        for rendered_segment, rendered_duration in zip(segment_receipts, durations, strict=True):
            expected_output_dips.extend(
                [round(clock + start, 6), round(clock + end, 6)]
                for start, end in rendered_segment.get("profanity_audio_dips", [])
            )
            clock += rendered_duration
    valid_post_dips = [
        (max(0.0, float(s) - 0.02), max(float(s) + 0.02, float(e) + 0.02))
        for s, e in expected_output_dips
        if float(e) > float(s)
    ]
    post_dip_expr = (
        "aeval=exprs='if("
        + "+".join(f"between(t,{s:.6f},{e:.6f})" for s, e in valid_post_dips)
        + ",0,val(ch))':c=same"
    ) if valid_post_dips else ""
    if sfx_labels:
        filters.append("[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[basea]")
        post_mix_chain = ",alimiter=limit=0.80:attack=2:release=40:level=false"
        if post_dip_expr:
            post_mix_chain += f",{post_dip_expr}"
        filters.append(f"[basea]{''.join(sfx_labels)}amix=inputs={1 + len(sfx_labels)}:normalize=0:duration=first{post_mix_chain}[outa]")
    else:
        tail_dip = f",{post_dip_expr}" if post_dip_expr else ""
        filters.append(f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS{tail_dip}[outa]")
    cmd = [ffmpeg, "-nostdin", "-n", "-hide_banner", "-loglevel", "error",
        "-filter_threads", "1", "-filter_complex_threads", "1", *concat_input,
        "-filter_complex", ";".join(filters), "-map", "[outv]", "-map", "[outa]",
        *video_encoding,
        "-threads", enc_threads, "-r", str(fps), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-t", f"{total_duration:.3f}", "-movflags", "+faststart", str(output)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=remaining_timeout(deadline, max(900, total_duration * 12)),
                          env={**os.environ, **SAFE_ENV})
    if proc.returncode or not output.is_file() or output.stat().st_size < 1024:
        raise RuntimeError("final concat/filter FFmpeg failed: " + (proc.stderr or "no valid output")[-600:])
    raw_render = {"kind": kind, "path": str(output), "sha256": _sha(output), "bytes": output.stat().st_size,
        "ffmpeg_argv": cmd, "ffmpeg_returncode": proc.returncode, "overlay_ass_path": ass_path,
        "segment_renders": segment_receipts, "concat_manifest": str(concat_list),
        "concat_manifest_sha256": _sha(concat_list), "concat_duration_directives_seconds": durations,
        "segment_visuals": segment_visual_receipts,
        "visual_filter": {k: v for k, v in visual_result.items() if k != "filtergraph"}}
    if protected_audio:
        raw_render["expected_output_audio_dips"] = expected_output_dips
    mastered = master_rendered(root, raw_render, ffmpeg=ffmpeg, **({"deadline": deadline} if deadline else {}))
    if mastered.get("status") == "HOLD":
        raise RuntimeError("two-pass audio master HOLD: " + str((mastered.get("audio_master") or {}).get("reason", "unknown reason")))
    output = _finish_mastered_outro(project, segs, mastered, root, kind)
    decode = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-threads", "1",
        "-filter_threads", "1", "-i", str(output), "-f", "null", "-"],
        capture_output=True, text=True, timeout=remaining_timeout(deadline, max(120, total_duration * 2)),
        env={**os.environ, **SAFE_ENV})
    if decode.returncode:
        raise RuntimeError("rendered output failed full local decode: " + (decode.stderr or "")[-500:])
    from style_fingerprint import probe_media
    probe = probe_media(output)
    return {**mastered, "path": str(output), "sha256": _sha(output), "bytes": output.stat().st_size,
        "decode_returncode": decode.returncode, "probe": probe,
        "segment_renders": segment_receipts, "concat_manifest": str(concat_list),
        "concat_manifest_sha256": _sha(concat_list), "concat_duration_directives_seconds": durations,
        "segment_visuals": segment_visual_receipts,
        "visual_filter": {k: v for k, v in visual_result.items() if k != "filtergraph"}}


def _suppress_duplicate_card_labels(project: dict) -> None:
    """Let authored commentary-card headings replace duplicate ASS labels."""
    if project.get("kind") != "long":
        return
    for segment in project.get("segments", []):
        layout = segment.get("visual_layout") if isinstance(segment.get("visual_layout"), dict) else {}
        camera_plan = segment.get("reviewed_camera_plan") if isinstance(segment.get("reviewed_camera_plan"), dict) else {}
        if (segment.get("narration_path") and layout.get("enabled") is True
                and layout.get("mode") == "commentary_card"
                and segment.get("beat_type") in {"context", "escalation", "resolution"}):
            segment["suppress_display_label"] = True
        if (camera_plan.get("enabled") is True
                and segment.get("beat_type") in {"escalation", "resolution"}):
            segment["suppress_display_label"] = True


def _deduplicate_social_cards_and_inserts(project: dict) -> None:
    """Deduplicate verified_social_cards and viral_inserts by (sha256, card_path) and normalized (card_kind, title/author/text)."""
    if not isinstance(project, dict):
        return
    for field, path_key in (("verified_social_cards", "card_path"), ("viral_inserts", "path")):
        rows = project.get(field)
        if not isinstance(rows, list):
            continue
        deduped: list[dict] = []
        seen_sha: set[str] = set()
        seen_paths: set[str] = set()
        seen_sigs: set[tuple[str, str]] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            sha_v = str(row.get("sha256") or "").strip().lower()
            path_v = str(row.get(path_key) or row.get("path") or row.get("card_path") or "").strip().lower()
            c_kind = str(row.get("card_kind") or "card").strip().lower()
            ident_raw = row.get("headline") or row.get("title") or row.get("author") or row.get("badge_tag") or ""
            body_raw = row.get("body") or row.get("text") or ""
            ident_norm = re.sub(r"[^a-z0-9]+", " ", str(ident_raw).casefold()).strip()
            body_norm = re.sub(r"[^a-z0-9]+", " ", str(body_raw).casefold()).strip()
            if sha_v and sha_v in seen_sha:
                continue
            if path_v and path_v in seen_paths:
                continue
            if ident_norm and (c_kind, f"id:{ident_norm}") in seen_sigs:
                continue
            if body_norm and (c_kind, f"bd:{body_norm}") in seen_sigs:
                continue
            if sha_v:
                seen_sha.add(sha_v)
            if path_v:
                seen_paths.add(path_v)
            if ident_norm:
                seen_sigs.add((c_kind, f"id:{ident_norm}"))
            if body_norm:
                seen_sigs.add((c_kind, f"bd:{body_norm}"))
            deduped.append(row)
        project[field] = deduped


def run(root: str | Path, manifest: str | Path | dict | None = None,
        config: dict | None = None) -> dict:
    """Build gated paired local review renders. Never performs network or publication work."""
    base = Path(root).resolve()
    if base != DEV_ROOT.resolve():
        return {"status": "HOLD", "issues": ["story-first execution is restricted to the approved DEV workspace"]}
    cfg = dict(config or {})
    if not cfg:
        cfg_path = _inside(base, "config/klippingsa_story_first.json", allow_code_refs=True)
        try: cfg = _read_json(cfg_path)
        except (OSError, ValueError): cfg = {}
    enabled = cfg.get("enabled") is True or os.environ.get("SA_BOT_KLIPPINGSA_STORY_FIRST") == "1"
    if not enabled:
        return {"status": "DISABLED", "reason": "set SA_BOT_KLIPPINGSA_STORY_FIRST=1 or enable config"}
    if cfg.get("upload_enabled") or cfg.get("publish_enabled") or cfg.get("paid_api_calls"):
        return {"status": "HOLD", "issues": ["story-first review mode forbids upload, publication, and paid APIs"]}
    try:
        from klippingsa_story_paths import Storage
        storage = Storage(base)
        if storage.is_dev:
            storage.configure_environment()
    except (OSError, PermissionError, RuntimeError, ValueError) as exc:
        return {"status": "HOLD", "issues": [f"external channel storage unavailable: {type(exc).__name__}: {str(exc)[:200]}"]}
    if cfg.get("autonomous_drama_brief"):
        try:
            from klippingsa_drama_research import run_research
            brief = _read_json(storage.input(cfg["autonomous_drama_brief"]))
            research = run_research(brief, storage)
            if (cfg.get("drama_research_retry_enabled") is True
                    and any(issue.startswith("No source-audio match for ") for issue in research["issues"])):
                previous_report = research["report_path"]
                research = run_research({**brief, "resume_acquisition": research["acquisition_path"],
                                         "maximum_new_sources": 1}, storage)
                research["bounded_research_repair"] = {"previous_report": previous_report,
                    "maximum_repairs": 1, "maximum_additional_sources": 1}
            from tools.klippingsa_drama_production import produce
            return produce(research, cfg, storage)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            return {"status": "HOLD", "issues": [f"Autonomous drama research failed: {exc}"], "rendered": []}
    if manifest is None:
        manifest = cfg.get("research_manifest", "dossiers/klippingsa_story_first.json")
    try:
        data = manifest if isinstance(manifest, dict) else _read_json(storage.input(manifest))
    except (OSError, ValueError) as exc:
        return {"status": "HOLD", "issues": [f"story manifest unavailable: {type(exc).__name__}"]}
    drama_research = cfg.get("drama_research_manifest")
    if drama_research:
        try:
            from klippingsa_drama_story import check_render_manifest, compile_story
            research = _read_json(storage.input(drama_research))
            story_plan = compile_story(research)
            story_issues = check_render_manifest(story_plan, data)
            if story_issues:
                return {"status": "HOLD", "issues": story_issues, "rendered": []}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"status": "HOLD", "issues": [f"Drama story preflight failed: {exc}"], "rendered": []}
    if storage.is_dev:
        try:
            from klippingsa_owner_voice import check_long_voice
            policy = _read_json(base / "config/klippingsa_owner_policy.json")
            if policy.get("channel") != "klippingsa" or cfg.get("channel") != "klippingsa" or data.get("channel") != "klippingsa":
                raise ValueError("Explicit KlippingSA channel routing is required for every job")
            if cfg.get("independent_short") is not True and cfg.get("source_dialogue_profile") is not True:
                active = _read_json(storage.input(policy["reference_manifest"]))
                policy["reference_sha256"] = active["source_sha256"]
            cfg = {**cfg, "owner_voice_policy": policy}
            owner_issues = [] if cfg.get("source_dialogue_profile") is True else [
                issue for project in data.get("projects", []) for issue in check_long_voice(project, policy)]
            if owner_issues:
                return {"status": "HOLD", "issues": owner_issues, "production_ready": False, "rendered": []}
        except (OSError, ValueError, KeyError) as exc:
            return {"status": "HOLD", "issues": [f"Mandatory owner voice unavailable: {exc}"], "production_ready": False, "rendered": []}
    if cfg.get("source_dialogue_profile") is True:
        cfg = {**cfg, "require_hd_sources": True}
    issues, source, projects, words_by_source = _validate(data, storage.data_root, cfg)
    if issues:
        return {"status": "HOLD", "issues": issues, "rendered": []}
    try:
        from klippingsa_story_intelligence import build_story_intelligence
        story_intelligence = (build_story_intelligence(data, channel="klippingsa", storage=storage)
                              if storage.is_dev else {"status": "CONFINED_TEST_FIXTURE"})
        if story_intelligence.get("status") == "HOLD":
            return {"status": "HOLD", "issues": story_intelligence.get("issues", []), "rendered": []}
    except (OSError, ValueError, KeyError) as exc:
        return {"status": "HOLD", "issues": [f"story intelligence unavailable: {exc}"], "rendered": []}
    try:
        source_path = storage.input(source["path"])
        source_catalog = source.get("_catalog") or {source.get("source_id"): source}
        source_paths = {source_id: storage.input(item["path"])
                        for source_id, item in source_catalog.items()}
        out_root = storage.output(cfg.get("output_root", "renders"))
    except ValueError as exc:
        return {"status": "HOLD", "issues": [f"configured media/output path escapes the approved DEV workspace: {exc}"]}
    except (OSError, PermissionError, RuntimeError) as exc:
        return {"status": "HOLD", "issues": [f"external storage unavailable: {type(exc).__name__}: {str(exc)[:200]}"]}
    run_dir = out_root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8])
    stage_limits = {}
    if os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1":
        from klippingsa_daily_slots import load_schedule

        _, stage_limits = load_schedule(storage.root)
        cfg["_assembly_deadline"] = monotonic() + stage_limits["assembly"]
    run_dir.mkdir(parents=True, exist_ok=False)
    try:
        from cut_scorer import snap_cut
    except Exception as exc:
        return {"status": "HOLD", "issues": [f"sentence-boundary checker unavailable: {type(exc).__name__}"]}
    edl_projects = []
    for project in projects:
        enriched = []
        for seg in project["segments"]:
            start, end = float(seg["source_start"]), float(seg["source_end"])
            seg_source_id = str(seg.get("source_id", ""))
            seg_source = source_catalog.get(seg_source_id)
            if not seg_source:
                return {"status": "HOLD", "issues": [f"unknown source_id during EDL assembly: {seg_source_id}"], "rendered": []}
            transcript_words = words_by_source.get(seg_source_id, [])
            segment_source_path = source_paths[seg_source_id]
            cut_words = [dict(w, text=str(w.get("word", w.get("text", "")))) for w in transcript_words
                         if _num(w.get("end")) > _num(w.get("start"))
                         and _num(w.get("end")) > start and _num(w.get("start")) < end]
            diag = snap_cut(cut_words, [], start, end, start_preroll=0, end_postroll=0)
            offset = _num(seg.get("source_time_offset", seg_source.get("source_time_offset", 0.0)))
            if offset < 0:
                return {"status": "HOLD", "issues": [f"invalid source time offset for {seg_source_id}"], "rendered": []}
            transcript_record = seg_source.get("transcript") or {}
            row = {**seg, "source_path": str(segment_source_path), "source_sha256": seg_source["sha256"],
                   "source_id": seg_source_id, "source_time_offset": offset,
                   "transcript": {"path": str(storage.input(transcript_record["path"])),
                                  "sha256": transcript_record["sha256"],
                                  "source_sha256": seg_source["sha256"]},
                   "sentence_start": float(seg.get("sentence_start", start)),
                   "sentence_end": float(seg.get("sentence_end", end)),
                   "cut_words": cut_words, "cut_diagnostics": diag}
            row["duration"] = end - start
            if cfg.get("source_dialogue_profile") is True:
                attribution = str(seg.get("evidence_attribution") or "").strip()
                if not attribution:
                    return {"status": "HOLD", "issues": ["Every source-dialogue clip needs creator credit"], "rendered": []}
                date = str(seg_source["published_at"])[:10]
                row["display_label"] = f"Credit: {attribution} | {date}"
            if seg.get("narration_path"):
                wav_path = storage.input(seg["narration_path"])
                audio_duration = _duration(wav_path)
                if audio_duration is not None:
                    video_duration = min(end - start, audio_duration + .20)
                    row["render_source_start"] = start
                    row["render_source_end"] = start + video_duration
                    row["render_duration_seconds"] = video_duration
                    row["duration"] = video_duration
            enriched.append(row)
        montage = []
        if (cfg.get("source_dialogue_cold_open") is True and cfg.get("source_dialogue_profile") is True
                and project["kind"] == "long"):
            from klippingsa_source_dialogue import cold_open

            try:
                montage = cold_open(enriched, ffmpeg="ffmpeg")
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                return {"status": "HOLD", "issues": [f"Cold open audio analysis failed: {type(exc).__name__}"], "rendered": []}
            enriched = [*montage, *enriched]
        try:
            from edit_compiler import map_clip_output_starts
            durations = [float(seg["duration"]) for seg in enriched]
            starts = map_clip_output_starts(enriched, durations,
                join_specs=[{"mode": "hard"} for _ in range(max(0, len(enriched) - 1))],
                crossfade_seconds=0.0)
        except Exception as exc:
            return {"status": "HOLD", "issues": [f"output timeline mapping failed: {type(exc).__name__}"]}
        for seg, output_start, duration in zip(enriched, starts, durations):
            seg["output_start"] = round(float(output_start), 4)
            seg["output_end"] = round(float(output_start) + duration, 4)
        project_id = project["kind"]
        if project_id == "short" and any(p["kind"] == "short" for p in edl_projects):
            project_id = "short_2"
        edl_project = {**project, "project_id": project_id, "segments": enriched}
        edl_project.pop("source_dialogue_profile", None)
        edl_project.pop("brand_bumper_after", None)
        if cfg.get("source_dialogue_profile") is True:
            edl_project["source_dialogue_profile"] = True
            if project["kind"] == "short":
                edl_project["caption_profile"] = {"channel": "klippingsa", "font_size": 92, "high_contrast": True,
                                                  **(project.get("caption_profile") or {})}
                if project.get("suppress_body_captions") is True or data.get("suppress_body_captions") is True:
                    edl_project["suppress_body_captions"] = True
                    edl_project["caption_profile"]["suppress_body_captions"] = True
                if not edl_project.get("source_context_label"):
                    edl_project["source_context_label"] = enriched[0]["display_label"]
            elif montage:
                from klippingsa_source_dialogue import MONTAGE_BUMP_SECONDS, MONTAGE_BUMP_V3_SECONDS
                bump_sec = (
                    MONTAGE_BUMP_V3_SECONDS
                    if (project["kind"] == "long" and os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1")
                    else MONTAGE_BUMP_SECONDS
                )
                edl_project["cold_open_count"] = len(montage)
                edl_project["brand_bumper_after"] = len(montage)
                for row in enriched[len(montage):]:
                    row["output_start"] += bump_sec
                    row["output_end"] += bump_sec
            elif project.get("source_dialogue_mode") == "conversation_with_receipts":
                from klippingsa_source_dialogue import BUMP_SECONDS
                after = sum(row["beat_type"] == "hook" for row in enriched)
                if after:
                    edl_project["brand_bumper_after"] = after
                    for row in enriched[after:]:
                        row["output_start"] += BUMP_SECONDS
                        row["output_end"] += BUMP_SECONDS
        if cfg.get("source_dialogue_audio_dips") is True:
            edl_project["audio_dips_enabled"] = True
            if project["kind"] == "short":
                edl_project["audio_dip_pad"] = 0.08
            elif os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1":
                edl_project["audio_dip_pad"] = 0.055
            if cfg.get("source_dialogue_extra_dip_terms"):
                edl_project["audio_dip_extra_terms"] = list(cfg["source_dialogue_extra_dip_terms"])
        if (os.environ.get("SA_BOT_KLIPPINGSA_VIRAL_AUDIO_BED") == "1"
                and project["kind"] == "short" and len(enriched) == 1
                and not enriched[0].get("narration_path")):
            edl_project["viral_audio_bed"] = True
        if (os.environ.get("SA_BOT_KLIPPINGSA_JUMP_CUT_SILENCES") == "1"
                and project["kind"] == "short" and len(enriched) == 1
                and not enriched[0].get("narration_path")):
            spans = compute_jump_cut_keep_spans(
                enriched[0].get("cut_words") or [],
                float(enriched[0]["source_start"]),
                float(enriched[0]["source_end"]),
            )
            if spans:
                edl_project["jump_cut_keep_spans"] = spans
        if project["kind"] == "long" and enriched:
            act_segs = [s for s in enriched if not s.get("narration_path") and not s.get("cold_open_rms")] or [
                s for s in enriched if not s.get("cold_open_rms")
            ] or list(enriched)
            if project.get("source_dialogue_mode") == "trending_multi_clip":
                body_seg = next((s for s in enriched if not s.get("cold_open_rms")), enriched[0])
            else:
                body_seg = max(act_segs, key=lambda s: float(s.get("source_end", 0)) - float(s.get("source_start", 0)))
            body_offset = float(act_segs[0].get("output_start", 0.0))
            total_proj_dur = max(float(s.get("output_end", 0.0)) for s in enriched)
            for copy_k in ("source_thumb_path", "source_title", "source_channel", "verified_person_cutouts", "verified_social_cards", "shock_moments", "editorial_brief", "emphasis_zoom_windows", "neural_director_params", "neural_thumbnail_style", "thumbnail_badge", "suppress_body_captions"):
                if data.get(copy_k) is not None and edl_project.get(copy_k) is None:
                    edl_project[copy_k] = data[copy_k]
            _deduplicate_social_cards_and_inserts(edl_project)
            long_keep: list[list[float]] = []
            if (
                os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
                and len(act_segs) == 1
                and not body_seg.get("narration_path")
                and project.get("source_dialogue_mode") != "trending_multi_clip"
            ):
                orig_body_dur = max(0.0, float(body_seg["source_end"]) - float(body_seg["source_start"]))
                fb_drops = [list(r) for r in (data.get("body_drop_ranges") or []) if isinstance(r, (list, tuple)) and len(r) >= 2]
                for co_seg in montage:
                    if co_seg.get("cold_open_fallback") is True and co_seg.get("source_id") == body_seg.get("source_id"):
                        co_s = float(co_seg.get("source_start", 0.0) or 0.0)
                        co_e = float(co_seg.get("source_end", 0.0) or 0.0)
                        b_s0 = float(body_seg["source_start"])
                        b_e0 = float(body_seg["source_end"])
                        if co_s >= b_s0 + 14.0 and co_e <= b_e0 - 4.0 and (orig_body_dur - (co_e - co_s)) >= 60.0:
                            fb_drops.append([round(co_s - b_s0, 2), round(co_e - b_s0, 2)])
                long_keep = compute_long_body_keep_spans(
                    body_seg.get("cut_words") or [],
                    float(body_seg["source_start"]),
                    float(body_seg["source_end"]),
                    drop_ranges=fb_drops or None,
                )
                if long_keep:
                    body_seg["jump_cut_keep_spans"] = long_keep
                    edl_project["long_body_jump_cut_spans"] = long_keep
                    trimmed_body_dur = round(sum(b - a for a, b in long_keep), 4)
                    body_seg["output_end"] = round(body_offset + trimmed_body_dur, 4)
                    total_proj_dur = max(float(s.get("output_end", 0.0)) for s in enriched)

                    def _in_keep_spans(t_rel: float) -> bool:
                        return any(ks - 0.15 <= t_rel <= ke + 0.15 for ks, ke in long_keep)

                    if isinstance(edl_project.get("verified_social_cards"), list):
                        remapped_sc = []
                        for sc in edl_project["verified_social_cards"]:
                            if not isinstance(sc, dict):
                                continue
                            tr = float(sc.get("trigger_time_s", 0.0) or 0.0)
                            if sc.get("card_kind") == "context_callout" or _in_keep_spans(tr):
                                remapped_sc.append({
                                    **sc,
                                    "orig_trigger_time_s": round(tr, 2),
                                    "trigger_time_s": round(remap_time_through_spans(tr, long_keep), 2),
                                })
                        edl_project["verified_social_cards"] = remapped_sc
                    if isinstance(edl_project.get("verified_person_cutouts"), list):
                        remapped_pc = []
                        for pc in edl_project["verified_person_cutouts"]:
                            if not isinstance(pc, dict):
                                continue
                            tr = float(pc.get("trigger_time_s", 0.0) or 0.0)
                            if _in_keep_spans(tr):
                                remapped_pc.append({
                                    **pc,
                                    "orig_trigger_time_s": round(tr, 2),
                                    "trigger_time_s": round(remap_time_through_spans(tr, long_keep), 2),
                                })
                        edl_project["verified_person_cutouts"] = remapped_pc
                    if isinstance(edl_project.get("shock_moments"), list):
                        remapped_sm = []
                        for sm in edl_project["shock_moments"]:
                            if not isinstance(sm, dict):
                                continue
                            tr = float(sm.get("trigger_time_s", -999.0) or -999.0)
                            if _in_keep_spans(tr):
                                remapped_sm.append({**sm, "trigger_time_s": round(remap_time_through_spans(tr, long_keep), 2)})
                        edl_project["shock_moments"] = remapped_sm
                    if isinstance(edl_project.get("emphasis_zoom_windows"), list):
                        clipped_untrimmed = []
                        remapped_zw = []
                        for zw in edl_project["emphasis_zoom_windows"]:
                            if not isinstance(zw, dict):
                                continue
                            ws = float(zw.get("start", 0.0) or 0.0)
                            we = float(zw.get("end", 0.0) or 0.0)
                            for ks, ke in long_keep:
                                cs = max(ws, float(ks))
                                ce = min(we, float(ke))
                                if ce - cs >= 2.5:
                                    clipped_untrimmed.append({**zw, "start": round(cs, 2), "end": round(ce, 2)})
                                    ns = round(remap_time_through_spans(cs, long_keep), 2)
                                    ne = round(remap_time_through_spans(ce, long_keep), 2)
                                    if ne - ns >= 2.5:
                                        remapped_zw.append({**zw, "start": ns, "end": ne})
                                    break
                        edl_project["emphasis_zoom_windows_untrimmed"] = clipped_untrimmed
                        edl_project["emphasis_zoom_windows"] = remapped_zw
                    if isinstance(edl_project.get("caption_profile"), dict) and isinstance(edl_project["caption_profile"].get("lower_third_dodge_spans"), list):
                        remapped_ds = []
                        for ds in edl_project["caption_profile"]["lower_third_dodge_spans"]:
                            if isinstance(ds, (list, tuple)) and len(ds) >= 2:
                                nd0 = round(remap_time_through_spans(float(ds[0]), long_keep), 2)
                                nd1 = round(remap_time_through_spans(float(ds[1]), long_keep), 2)
                                if nd1 - nd0 >= 0.4:
                                    remapped_ds.append([nd0, nd1])
                        edl_project["caption_profile"]["lower_third_dodge_spans"] = remapped_ds
                    print(f"[long_jump_cut] spans={len(long_keep)} orig={orig_body_dur:.1f}s trimmed={trimmed_body_dur:.1f}s", flush=True)
            if isinstance(data.get("video_receipts"), list):
                _stop_r_toks = frozenset({
                    "the", "with", "from", "this", "that", "news", "clip", "money", "drama",
                    "south", "africa", "podcast", "official", "receipt",
                })
                aligned_receipts = []
                body_src_s = float(body_seg["source_start"])
                trimmed_body_cap = max(
                    5.5,
                    (float(body_seg["output_end"]) - body_offset)
                    if long_keep
                    else max(10.0, float(body_seg["source_end"]) - body_src_s),
                )
                for vr in data["video_receipts"]:
                    if not isinstance(vr, dict) or not vr.get("clip_path"):
                        continue
                    r_dur_req = float(vr.get("duration_s", 4.5) or 4.5)
                    if len(act_segs) > 1:
                        src_trig = vr.get("source_trigger_s")
                        host_act = None
                        if src_trig is not None:
                            st_f = float(src_trig)
                            host_act = next(
                                (s for s in act_segs if float(s["source_start"]) <= st_f <= float(s["source_end"])),
                                None,
                            )
                        if host_act is not None:
                            r_start = round(float(host_act["output_start"]) + max(0.5, float(src_trig) - float(host_act["source_start"])), 3)
                            r_end = round(min(float(host_act["output_end"]) - 0.5, r_start + r_dur_req), 3)
                        else:
                            v_trig = float(vr.get("trigger_time_s", 0.0) or 0.0)
                            cand_s = round(body_offset + v_trig, 3)
                            host_act = next(
                                (s for s in act_segs if float(s["output_start"]) <= cand_s < float(s["output_end"]) - 0.8),
                                None,
                            )
                            if host_act is None:
                                continue
                            r_start = cand_s
                            r_end = round(min(float(host_act["output_end"]) - 0.5, r_start + r_dur_req), 3)
                        v_trig = round(r_start - body_offset, 2)
                    else:
                        v_trig = float(vr.get("trigger_time_s", 0.0) or 0.0)
                        if long_keep:
                            if not any(ks - 0.15 <= v_trig <= ke + 0.15 for ks, ke in long_keep):
                                toks = {
                                    re.sub(r"[^a-z0-9]+", "", tok.lower())
                                    for tok in f"{vr.get('display_label') or ''} {vr.get('query') or ''}".split()
                                }
                                toks = {t for t in toks if len(t) >= 4 and t not in _stop_r_toks}
                                matched_rel = None
                                if toks:
                                    for cw in (body_seg.get("cut_words") or []):
                                        wclean = re.sub(r"[^a-z0-9]+", "", str(cw.get("word") or cw.get("text") or "").lower())
                                        if not wclean:
                                            continue
                                        w_rel = float(cw.get("start", 0.0)) - body_src_s
                                        if any(t == wclean or t in wclean for t in toks) and any(ks - 0.10 <= w_rel <= ke + 0.10 for ks, ke in long_keep):
                                            matched_rel = w_rel + 0.15
                                            break
                                if matched_rel is not None:
                                    v_trig = remap_time_through_spans(matched_rel, long_keep)
                                else:
                                    v_trig = remap_time_through_spans(v_trig, long_keep)
                            else:
                                v_trig = remap_time_through_spans(v_trig, long_keep)
                            v_trig = max(5.0, min(max(5.5, trimmed_body_cap - 5.0), v_trig))
                            while any(abs(v_trig - float(prev["trigger_time_s"])) < 10.0 for prev in aligned_receipts):
                                cand_up = v_trig + 10.0
                                if cand_up <= trimmed_body_cap - 5.0:
                                    v_trig = cand_up
                                else:
                                    break
                        r_start = round(body_offset + v_trig, 3)
                        r_end = round(min(float(body_seg.get("output_end", total_proj_dur)) - 0.5, total_proj_dur - 0.6, r_start + r_dur_req), 3)
                    if r_end > r_start + 0.8:
                        aligned_receipts.append({
                            **vr,
                            "orig_trigger_time_s": round(float(vr.get("orig_trigger_time_s", vr.get("trigger_time_s", 0.0)) or 0.0), 2),
                            "trigger_time_s": round(v_trig, 2),
                            "start": r_start,
                            "end": r_end,
                        })
                if aligned_receipts:
                    edl_project["video_receipts"] = aligned_receipts
                print(
                    f"[receipt_align] total={len(data['video_receipts'])} kept={len(aligned_receipts)} "
                    f"labels={[r.get('display_label') for r in aligned_receipts]}",
                    flush=True,
                )
            if os.environ.get("SA_BOT_KLIPPINGSA_LONG_RECEIPTS") == "1" or edl_project.get("source_thumb_path"):
                edl_project["has_source_reference_card"] = True
        is_short_inserts = (
            os.environ.get("SA_BOT_KLIPPINGSA_VIRAL_INSERTS") == "1"
            and project["kind"] == "short" and len(enriched) == 1
            and not enriched[0].get("narration_path")
        )
        is_long_inserts = (
            os.environ.get("SA_BOT_KLIPPINGSA_LONG_INSERTS") == "1"
            and project["kind"] == "long" and enriched
            and any(not s.get("narration_path") and not s.get("cold_open_rms") for s in enriched)
        )
        if is_short_inserts or is_long_inserts:
            try:
                from dotenv import dotenv_values
                from klippingsa_viral_inserts import prepare_viral_inserts

                creds = dotenv_values(base / ".env")
                paid_auth = os.environ.get("SA_BOT_KLIPPINGSA_PAID_GEMINI") == "1"
                paid_key = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or creds.get("KLIPPINGSA_PAID_GEMINI_API_KEY") or "").strip()
                free_key = str(os.environ.get("GEMINI_API_KEY") or creds.get("GEMINI_API_KEY") or "").strip()
                ins_key = paid_key if (paid_auth and paid_key) else free_key
                render_cfg = cfg.get("render") or {}
                target_w, target_h = _target_dimensions(render_cfg, project["kind"])
                dip_spans = []
                if edl_project.get("audio_dips_enabled") is True:
                    from klippingsa_audio_dips import aligned_dips
                    seg_for_dips = enriched[0] if is_short_inserts else max(
                        enriched, key=lambda s: float(s.get("source_end", 0)) - float(s.get("source_start", 0))
                    )
                    dip_spans = aligned_dips(
                        seg_for_dips.get("cut_words", []),
                        source_start=float(seg_for_dips["source_start"]),
                        duration=float(seg_for_dips["source_end"]) - float(seg_for_dips["source_start"]),
                        output_start=float(seg_for_dips.get("output_start", 0.0)),
                        kind=project["kind"],
                        extra_terms=edl_project.get("audio_dip_extra_terms") or (),
                        pad=float(edl_project.get("audio_dip_pad", 0.08 if is_short_inserts else 0.025)),
                    )
                inserts, sfx_list = prepare_viral_inserts(
                    edl_project,
                    cache_dir=storage.output("cache/viral_inserts"),
                    width=target_w,
                    height=target_h,
                    api_key=ins_key,
                    audio_dips=dip_spans,
                    is_long=bool(is_long_inserts),
                )
                if is_long_inserts and (
                    edl_project.get("source_dialogue_mode") == "trending_multi_clip"
                    or sum(1 for s in enriched if not s.get("narration_path") and not s.get("cold_open_rms")) > 1
                ):
                    from klippingsa_viral_inserts import _render_long_context_banner_png
                    from klippingsa_web_receipts import pick_face_safe_card_slot
                    from PIL import Image as _PILImg

                    non_cb = [ins for ins in (inserts or []) if ins.get("card_kind") != "context_banner"]
                    existing_keys = {
                        (str(ins.get("card_kind") or ""), round(float(ins.get("start", 0.0)), 1))
                        for ins in non_cb
                    }
                    act_segs_ins = [s for s in enriched if not s.get("narration_path") and not s.get("cold_open_rms")]
                    first_act_end = float(act_segs_ins[0].get("output_end", 0.0)) if act_segs_ins else 0.0
                    act_banners: list[dict[str, Any]] = []
                    if edl_project.get("source_dialogue_mode") == "trending_multi_clip":
                        for act_seg in act_segs_ins:
                            a_s = float(act_seg.get("output_start", 0.0))
                            a_e = float(act_seg.get("output_end", 0.0))
                            b_s = round(a_s + 0.8, 3)
                            b_e = round(min(a_e - 0.5, a_s + 6.5), 3)
                            if b_e <= b_s + 1.0:
                                continue
                            act_pub = str(act_seg.get("evidence_attribution") or edl_project.get("source_channel") or "Creator").strip()
                            act_head = str(act_seg.get("act_label") or act_seg.get("source_title") or "Story Update").strip()
                            b_png = _render_long_context_banner_png(
                                act_pub,
                                act_head,
                                storage.output("cache/viral_inserts"),
                                source_thumb_path=act_seg.get("source_thumb_path") or edl_project.get("source_thumb_path"),
                                source_title=str(act_seg.get("source_title") or ""),
                                canvas_width=target_w,
                            )
                            act_banners.append({
                                "path": str(b_png),
                                "sha256": _sha(b_png),
                                "start": b_s,
                                "end": b_e,
                                "x": 42,
                                "y": 36,
                                "title": act_head[:42] or act_pub,
                                "card_kind": "context_banner",
                            })
                    for sc in (edl_project.get("verified_social_cards") or []):
                        sc_path = Path(str(sc.get("card_path") or ""))
                        if not sc_path.is_file():
                            continue
                        c_kind = str(sc.get("card_kind") or "tweet_receipt")
                        src_trig = sc.get("source_trigger_s")
                        if src_trig is not None:
                            st_f = float(src_trig)
                            host_act = next(
                                (s for s in act_segs_ins if float(s["source_start"]) <= st_f <= float(s["source_end"])),
                                None,
                            )
                            trig_tl = round(float(host_act["output_start"]) + max(0.5, st_f - float(host_act["source_start"])), 3) if host_act else -1.0
                        else:
                            trig_tl = round(body_offset + float(sc.get("trigger_time_s", 0.0) or 0.0), 3)
                            host_act = next(
                                (s for s in act_segs_ins if float(s.get("output_start", 0.0)) <= trig_tl < float(s.get("output_end", 0.0))),
                                None,
                            )
                        if trig_tl <= first_act_end - 1.5 and (c_kind, round(trig_tl, 1)) in existing_keys:
                            continue
                        if host_act is None:
                            continue
                        dur_s = max(3.2, min(5.8, float(sc.get("duration_s", 4.5) or 4.5)))
                        tl_end = round(min(float(host_act["output_end"]) - 0.6, trig_tl + dur_s), 3)
                        if tl_end <= trig_tl + 0.8:
                            continue
                        with _PILImg.open(sc_path) as sim:
                            sw, sh = sim.size
                        src_t = float(host_act["source_start"]) + max(0.0, trig_tl - float(host_act["output_start"]))
                        act_mp4 = Path(str(host_act.get("source_path") or "")) if host_act.get("source_path") else None
                        slot = pick_face_safe_card_slot(
                            act_mp4 if (act_mp4 and act_mp4.is_file()) else None,
                            src_t,
                            dur_s,
                            sw,
                            sh,
                            canvas_w=target_w,
                            canvas_h=target_h,
                            allow_center=True,
                            prefer_order=("left", "right", "center"),
                            fallback_min_overlap=True,
                        )
                        if slot is None:
                            continue
                        non_cb.append({
                            "path": str(sc_path),
                            "sha256": _sha(sc_path),
                            "start": trig_tl,
                            "end": tl_end,
                            "x": int(slot["x"]),
                            "y": int(slot["y"]),
                            "slide_side": str(slot.get("side") or "right"),
                            "title": str(sc.get("author") or sc.get("badge_tag") or "Social Receipt")[:36],
                            "card_kind": c_kind,
                        })
                        existing_keys.add((c_kind, round(trig_tl, 1)))
                    inserts = [*act_banners, *non_cb]
                pre_inserts = [
                    x for x in (edl_project.get("viral_inserts") or [])
                    if isinstance(x, dict) and x.get("path")
                ]
                merged_inserts = list(pre_inserts)
                for ins_n in (inserts or []):
                    if not isinstance(ins_n, dict):
                        continue
                    ns, ne = float(ins_n.get("start", 0.0)), float(ins_n.get("end", 0.0))
                    if any(ns < float(pi.get("end", 0.0)) + 0.4 and ne > float(pi.get("start", 0.0)) - 0.4 for pi in merged_inserts):
                        continue
                    merged_inserts.append(ins_n)
                if merged_inserts:
                    edl_project["viral_inserts"] = merged_inserts
                _deduplicate_social_cards_and_inserts(edl_project)
                if sfx_list:
                    edl_project["viral_sfx"] = sfx_list
            except Exception:
                pass
        if project["kind"] == "long":
            card_suppress = [
                [round(float(s.get("output_start", 0.0)), 3), round(float(s.get("output_end", 0.0)), 3)]
                for s in enriched
                if (
                    s.get("narration_path")
                    or (isinstance(s.get("visual_layout"), dict) and s["visual_layout"].get("mode") == "commentary_card")
                )
                and float(s.get("output_end", 0.0)) > float(s.get("output_start", 0.0))
            ]
            if card_suppress:
                edl_project["suppress_caption_ranges"] = [
                    *(edl_project.get("suppress_caption_ranges") or []),
                    *card_suppress,
                ]
        edl_projects.append(edl_project)
    clean_sources = []
    for source_id, item in source_catalog.items():
        transcript_record = item.get("transcript") or {}
        clean_sources.append({"source_id": source_id, "path": str(source_paths[source_id]),
            "sha256": item["sha256"], "source_time_offset": float(item.get("source_time_offset", 0.0)),
            "original_url": item.get("original_url"), "published_at": item.get("published_at"),
            "transcript": {"path": str(storage.input(transcript_record["path"])),
                           "sha256": transcript_record["sha256"],
                           "source_sha256": item["sha256"]}})
    primary_transcript = source.get("transcript") or {}
    edl = {"schema": "klippingsa_story_first_edl_v1", "topic_id": data.get("topic_id"),
           "primary_source_id": source.get("source_id"), "sources": clean_sources,
           "source": {"path": str(source_path), "sha256": source["sha256"], "source_id": source.get("source_id"),
                      "transcript": {"path": str(storage.input(primary_transcript["path"])),
                                     "sha256": primary_transcript["sha256"],
                                     "source_sha256": source["sha256"]}},
           "story_spine": list(SPINE), "model_policy": {"status": "OFFLINE_NO_MODEL_CALL",
           "script_source": "grounded_manifest_no_model_call", "selected_model": None,
           "paid_api_calls": False, "network_enabled": False},
           "projects": [{**p, "output": str(run_dir / f"{p['project_id']}.mp4")} for p in edl_projects]}
    script = data.get("script", {"topic_id": data.get("topic_id")})
    (run_dir / "script.json").write_text(json.dumps({"script_source": "grounded_manifest_no_model_call",
        "model_policy": edl["model_policy"], "script": script}, ensure_ascii=False, indent=2), "utf-8")
    overlay_receipts = {}
    try:
        from klippingsa_story_overlays import write_story_ass
        render_cfg = cfg.get("render") or {}
        for project in edl_projects:
            kind = project["kind"]
            _suppress_duplicate_card_labels(project)
            _deduplicate_social_cards_and_inserts(project)
            if kind == "short" and not render_cfg.get("short_colored_word_captions", True) and not project.get("suppress_body_captions"):
                continue
            width, height = _target_dimensions(render_cfg, kind)
            ass_path = run_dir / f"{project['project_id']}.ass"
            overlay = write_story_ass(project, ass_path, width=width, height=height,
                                      **({"accent": "&H0047D0FF&"} if project.get("source_dialogue_profile") else {}),
                                      root=base, data_root=storage.data_root)
            if overlay.get("status") != "PASS":
                raise RuntimeError(f"{kind} attribution/caption overlay held: {'; '.join(overlay.get('issues', []))}")
            if kind == "short" and project.get("suppress_body_captions") is True and ass_path.is_file():
                ass_lines = ass_path.read_text(encoding="utf-8").splitlines()
                filtered_ass = [ln for ln in ass_lines if not re.match(r"^Dialogue:\s*\d+,[^,]+,[^,]+,Default,", ln)]
                if len(filtered_ass) != len(ass_lines):
                    ass_path.write_text("\n".join(filtered_ass) + "\n", encoding="utf-8")
            overlay_receipts[project["project_id"]] = overlay
            project["overlay_ass_path"] = str(ass_path)
    except Exception as exc:
        result = {"status": "HOLD", "run_dir": str(run_dir), "rendered": [],
                  "issues": [f"grounded caption/attribution overlay unavailable: {type(exc).__name__}: {str(exc)[:220]}"]}
        (run_dir / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
        return result
    for project in edl["projects"]:
        project["overlay"] = overlay_receipts.get(project["project_id"])
        if project["overlay"]:
            project["overlay_ass_path"] = str(run_dir / f"{project['project_id']}.ass")
    (run_dir / "edl.json").write_text(json.dumps(edl, ensure_ascii=False, indent=2), "utf-8")
    (run_dir / "edl.json").write_text(json.dumps(edl, ensure_ascii=False, indent=2), "utf-8")
    try:
        try:
            from flow_check import check_flow
            preflight_edl = {**edl, "projects": [{k: v for k, v in p.items() if k != "output"} for p in edl["projects"]]}
            flow = check_flow(preflight_edl, root=base, data_root=storage.data_root)
        except Exception as exc:
            raise RuntimeError(f"flow/provenance gate unavailable: {type(exc).__name__}") from exc
        if flow.get("status") != "PASS":
            result = {"status": "HOLD", "run_dir": str(run_dir), "rendered": [], "flow": flow}
            (run_dir / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
            return result
        if cfg.get("modal_daily_bundle_only") is True:
            from tools.klippingsa_modal_render import prepare_bundle
            if cfg.get("modal_independent_slots") is True:
                bundles = []
                for index, project in enumerate(edl["projects"], start=1):
                    name = f"{run_dir.name}_{index}_{project['kind']}.zip"
                    bundle = prepare_bundle({**edl, "projects": [project]}, storage.output(f"cache/modal/{name}"),
                                            data_root=storage.data_root, render_config=cfg.get("render") or {},
                                            independent_slot=True)
                    bundles.append({"kind": project["kind"], "bundle_path": bundle["bundle_path"],
                                    "bundle_sha256": bundle["bundle_sha256"]})
                result = {"status": "PASS", "stage": "MODAL_SLOT_BUNDLES_PREPARED", "bundles": bundles,
                          "run_dir": str(run_dir), "upload_enabled": False, "publish_enabled": False}
                (run_dir / "receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                return result
            bundle = prepare_bundle(edl, storage.output(f"cache/modal/{run_dir.name}_daily.zip"),
                                    data_root=storage.data_root, render_config=cfg.get("render") or {})
            result = {"status": "PASS", "stage": "MODAL_DAILY_BUNDLE_PREPARED",
                      "bundle_path": bundle["bundle_path"], "bundle_sha256": bundle["bundle_sha256"],
                      "run_dir": str(run_dir), "upload_enabled": False, "publish_enabled": False}
            (run_dir / "receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            return result
        modal_run = None
        modal_project_kinds = sorted(project.get("kind") for project in edl_projects)
        use_modal = os.environ.get("SA_BOT_KLIPPINGSA_MODAL_RENDER") == "1"
        use_kaggle = os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_RENDER") == "1"
        kaggle_fallback = os.environ.get("SA_BOT_KLIPPINGSA_KAGGLE_FALLBACK") == "1"
        if use_modal or use_kaggle:
            if modal_project_kinds not in (["short"], ["long"], ["long", "short"], ["long", "short", "short"]):
                raise RuntimeError(f"Unsupported KlippingSA Modal project set: {modal_project_kinds}")
            from tools.klippingsa_modal_render import prepare_bundle, invoke_modal
            bundle_path = storage.output(f"cache/modal/{run_dir.name}_input.zip")
            package = prepare_bundle(edl, bundle_path, data_root=storage.data_root,
                                     render_config=cfg.get("render") or {},
                                     independent_slot=(modal_project_kinds in (["short"], ["long"])))
            if use_modal:
                try:
                    snapshot_value = os.environ.get("SA_BOT_KLIPPINGSA_MODAL_BILLING_SNAPSHOT", "")
                    if not snapshot_value:
                        raise RuntimeError("Modal render requires a fresh verified billing snapshot path")
                    snapshot_path = storage.input(snapshot_value)
                    billing_snapshot = _read_json(snapshot_path)
                    modal_run = invoke_modal(bundle_path, run_dir / "modal_readback",
                                             billing_snapshot=billing_snapshot, explicit_invoke=True)
                except Exception as exc:
                    if not kaggle_fallback:
                        raise
                    from tools.klippingsa_kaggle_render import invoke_kaggle
                    modal_run = invoke_kaggle(bundle_path, run_dir / "kaggle_readback", explicit_invoke=True)
                    preflight = dict(modal_run.get("billing_preflight") or {})
                    preflight["failover_from_modal"] = f"{type(exc).__name__}: {str(exc)[:240]}"
                    modal_run["billing_preflight"] = preflight
            else:
                from tools.klippingsa_kaggle_render import invoke_kaggle
                modal_run = invoke_kaggle(bundle_path, run_dir / "kaggle_readback", explicit_invoke=True)
            if modal_run.get("status") != "PASS":
                raise RuntimeError("KlippingSA cloud render did not return verified outputs")
            modal_run["input_bundle"] = {k: package[k] for k in
                ("bundle_path", "bundle_sha256", "bundle_bytes", "edl_sha256", "asset_sha256", "code_sha256")}
            by_kind_queue = {}
            for item in modal_run["rendered"]:
                by_kind_queue.setdefault(item["kind"], []).append(item)
            rendered = [by_kind_queue[p["kind"]].pop(0) for p in edl_projects]
            edl["modal_execution"] = {k: modal_run[k] for k in
                ("backend", "workspace", "job_id", "billing_preflight", "resource_policy", "spend_cap_enforced", "input_bundle")}
        else:
            rendered = []
            for project in edl_projects:
                target = run_dir if project["project_id"] != "short_2" else run_dir / "short_2"
                target.mkdir(exist_ok=True)
                previous = os.environ.get("SA_BOT_KLIPPINGSA_REUSE_LONG_RECEIPT") if project["kind"] == "long" else None
                cached = None
                if previous:
                    from klippingsa_render_resume import reuse_long

                    try:
                        cached = reuse_long(storage, previous, project, cfg)
                    except (OSError, ValueError, KeyError, StopIteration):
                        pass
                rendered.append(cached or _render(project, source_path, storage.data_root, target, cfg, code_root=base))
                from klippingsa_daily_slots import write_checkpoint

                write_checkpoint(run_dir / "best_so_far.json", {"status": "REVIEW_REQUIRED",
                    "rendered": [{"project_id": item["project_id"], "kind": media["kind"],
                                  "path": media["path"], "sha256": media["sha256"]}
                                 for item, media in zip(edl_projects, rendered)],
                    "upload_enabled": False, "publish_enabled": False})
        for project, mastered in zip(edl["projects"], rendered, strict=True):
            if project["kind"] != mastered["kind"]:
                raise RuntimeError("Render outputs do not match project order")
            mastered["project_id"] = project["project_id"]
            project["output"] = mastered["path"]
            project["audio_master"] = mastered["audio_master"]
        (run_dir / "edl.json").write_text(json.dumps(edl, ensure_ascii=False, indent=2), "utf-8")
        post_render_checks = []
        for project in edl["projects"]:
            project_edl = {**edl, "projects": [project]}
            style_ref = base / "styles" / ("reference_short_portrait_fingerprint.json" if project.get("kind") == "short" else "reference_conversation_landscape_fingerprint.json")
            checked = check_flow(project_edl, root=base, data_root=storage.data_root,
                                 style_reference=style_ref)
            post_render_checks.append({"kind": project["kind"], "project_id": project["project_id"], **checked})
        passed = all(row.get("status") == "PASS" for row in post_render_checks)
        result = {"status": "PASS" if passed else "HOLD", "channel": "klippingsa", "run_dir": str(run_dir), "rendered": rendered,
                  "post_render_flow_and_style": post_render_checks,
                  "story_intelligence": story_intelligence,
                  "upload_enabled": False, "publish_enabled": False, "paid_api_calls": False}
        if isinstance(data.get("editorial_brief"), dict):
            result["editorial_brief"] = data["editorial_brief"]
        if cfg.get("independent_short") is True:
            result["independent_source_audio"] = True
        if cfg.get("source_dialogue_profile") is True:
            result["source_dialogue_profile"] = True
            long_project = next((project for project in edl_projects if project["kind"] == "long"), None)
            if long_project:
                from klippingsa_source_dialogue import thumbnail
                try:
                    result["thumbnail"] = thumbnail(long_project, run_dir / "thumbnail.jpg", ffmpeg="ffmpeg")
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    result["thumbnail"] = {"status": "HOLD", "reason": f"{type(exc).__name__}: {str(exc)[:180]}"}
                    result["status"] = "HOLD"
        if storage.is_dev and cfg.get("independent_short") is not True and cfg.get("source_dialogue_profile") is not True:
            owner_segments = [s for p in projects if p.get("kind") == "long"
                              for s in p["segments"] if s.get("narration_path")]
            result["owner_voice_verification"] = {
                "status": "PENDING_IDENTITY_LISTENING", "channel": "klippingsa",
                "model": policy["model"], "reference_sha256": policy["reference_sha256"],
                "identity_verified": False,
                "segments": [{"id": s["id"], "receipt_sha256": s.get("narration_receipt_sha256"),
                              "transcript_status": (s.get("owner_voice") or {}).get("transcript_status")}
                             for s in owner_segments]}
        if modal_run is not None:
            result["modal_execution"] = {k: modal_run[k] for k in
                ("backend", "workspace", "job_id", "billing_preflight", "resource_policy",
                 "spend_cap_enforced", "input_bundle", "output_dir") if k in modal_run}
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        result = {"status": "HOLD", "run_dir": str(run_dir), "rendered": [],
                  "issues": [f"local render failed: {type(exc).__name__}: {str(exc)[:250]}"]}
        best_so_far = run_dir / "best_so_far.json"
        if best_so_far.is_file():
            result["best_so_far"] = str(best_so_far)
    (run_dir / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    if result.get("rendered") and storage.is_dev:
        # Preserve the technical receipt, then gate release on actual audiovisual review.
        from klippingsa_quality_loop import review_render
        av_reviewer = None
        review_config = cfg.get("quality_review") or {}
        if review_config.get("allow_free_multimodal") is True:
            from klippingsa_av_reviewer import reviewer
            av_reviewer = reviewer(storage, channel="klippingsa", free_tier_authorized=True,
                free_transcript_fallback=(review_config.get("allow_free_transcript_fallback") is True
                                          or os.environ.get("SA_BOT_KLIPPINGSA_FREE_TRANSCRIPT_FALLBACK") == "1"))
        review = review_render(run_dir / "receipt.json", channel="klippingsa", storage=storage,
                               max_passes=2, multimodal_reviewer=av_reviewer,
                               budget_seconds=stage_limits.get("review"),
                               soft_style=(cfg.get("source_dialogue_profile") is True
                                           or os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1"))
        result["quality_review"] = review
        result["production_ready"] = review.get("status") == "PASS"
        result["technical_status"] = result["status"]
        if not result["production_ready"]:
            result["status"] = "HOLD"
        (run_dir / "review_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    return result
