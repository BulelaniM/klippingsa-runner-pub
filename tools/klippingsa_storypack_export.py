"""Export a hash-bound KlippingSA research StoryPack; never renders or publishes."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

CODE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_ROOT))
from klippingsa_story_paths import DATA_ROOT, DEV_ROOT, Storage

STYLE_FILES = (
    "styles/klippingsa/control_fingerprint.json",
    "styles/klippingsa/edl_profile.json",
    "styles/klippingsa/ffmpeg_preset.json",
    "styles/klippingsa/learned_render_params.json",
    "styles/klippingsa/neural_policy_weights.json",
    "styles/klippingsa/few_shot_examples.json",
    "styles/klippingsa/qa_rubric.json",
)

CARD_COPY = {
    "call_panel.png": [
        "THE PHONE CALL", "L-Tido on the line", "I haven’t said one thing…",
        "Words heard in the call", "Later-episode source frame", "Music Pulse",
        "Published 3 Nov 2026",
    ],
    "context_card.png": [
        "THE PUBLIC CALL", "A calm denial.", "Then the interruption.",
        "Music Pulse • 3 Nov 2026", "Frame: later EP49, 11 Nov", "L-Tido",
        "On the phone in the published call",
    ],
    "bridge_card.png": [
        "THE LATER EPISODE", "A separate allegation.",
        "Did he direct New Gen’s comments?", "Completely false.",
        "His denial is not a finding about the call.",
        "L-Tido Podcast • 11 Nov 2026", "The later response concerns a different claim.",
    ],
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(storage: Storage, value: str | Path, *, code_refs: bool = False) -> tuple[Path, dict]:
    path = storage.input(value, allow_code_refs=code_refs)
    if not path.is_file():
        raise FileNotFoundError("STORYPACK_INPUT_MISSING")
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("STORYPACK_JSON_OBJECT_REQUIRED")
    return path, obj


def _time(seconds: float) -> str:
    value = max(0, int(round(float(seconds))))
    return f"{value // 60:02d}:{value % 60:02d}"


def _join_words(rows: list[dict]) -> str:
    return " ".join(str(row.get("text", row.get("word", ""))).strip() for row in rows
                    if str(row.get("text", row.get("word", ""))).strip())


def _render_time_range(start: float, end: float, offset: float) -> dict:
    absolute_start, absolute_end = float(start) + offset, float(end) + offset
    return {"source_local_seconds": [round(float(start), 3), round(float(end), 3)],
        "source_local_timecode": f"{_time(start)}–{_time(end)}",
        "full_source_seconds": [round(absolute_start, 3), round(absolute_end, 3)],
        "full_source_timecode": f"{_time(absolute_start)}–{_time(absolute_end)}"}


def _verify_source(storage: Storage, source: dict) -> dict:
    media = storage.input(source.get("path"))
    expected = str(source.get("sha256", "")).lower()
    if not media.is_file() or sha256_file(media) != expected:
        raise ValueError(f"STORYPACK_SOURCE_HASH_MISMATCH:{source.get('source_id', '')}")
    transcript = source.get("transcript") or {}
    transcript_path = storage.input(transcript.get("path"))
    if (not transcript_path.is_file()
            or sha256_file(transcript_path) != str(transcript.get("sha256", "")).lower()
            or str(transcript.get("source_sha256", "")).lower() != expected):
        raise ValueError(f"STORYPACK_TRANSCRIPT_BINDING_MISMATCH:{source.get('source_id', '')}")
    return {**source, "path": str(media), "transcript": {**transcript, "path": str(transcript_path)}}


def _style_snapshots(storage: Storage, output: Path) -> list[dict]:
    records = []
    style_dir = output / "references" / "style"
    style_dir.mkdir(parents=True, exist_ok=True)
    for relative in STYLE_FILES:
        source = storage.input(DEV_ROOT / relative, allow_code_refs=True)
        if not source.is_file():
            records.append({"path": relative, "status": "MISSING"})
            continue
        digest = sha256_file(source)
        target = style_dir / Path(relative).name
        with target.open("xb") as handle:
            handle.write(source.read_bytes())
        records.append({"channel": "klippingsa", "path": relative,
            "snapshot_path": str(target), "sha256": digest, "status": "SNAPSHOTTED"})
    return records


def _card_record(storage: Storage, segment: dict) -> dict | None:
    layout = segment.get("visual_layout")
    if not isinstance(layout, dict) or not layout.get("enabled"):
        return None
    path = storage.input(layout.get("background_path"))
    expected = str(layout.get("background_sha256", "")).lower()
    if not path.is_file() or sha256_file(path) != expected:
        raise ValueError(f"STORYPACK_CARD_HASH_MISMATCH:{segment.get('id', '')}")
    copy = CARD_COPY.get(path.name)
    source_frame_record = None
    source_frame = layout.get("background_source_frame_path")
    if source_frame:
        frame_path = storage.input(source_frame)
        frame_sha = sha256_file(frame_path) if frame_path.is_file() else ""
        if frame_sha != str(layout.get("background_source_frame_sha256", "")).lower():
            raise ValueError(f"STORYPACK_CARD_SOURCE_FRAME_MISMATCH:{segment.get('id', '')}")
        source_frame_record = {"path": str(frame_path), "sha256": frame_sha}
    return {"asset_path": str(path), "sha256": expected, "mode": layout.get("mode"),
        "reviewer": layout.get("reviewer"), "source_sha256": layout.get("source_sha256"),
        "source_frame": source_frame_record,
        "exact_authored_text": copy,
        "text_source": "tools/klippingsa_fresh_story_assets.py; exact source copy; not proof of claims",
        "claim_review": "HUMAN_REVIEW_REQUIRED" if copy else "CARD_TEXT_NOT_EXTRACTED"}


def _source_status(source: dict) -> dict:
    return {"source_id": source.get("source_id"), "original_url": source.get("original_url"),
        "local_path": source.get("path"), "sha256": source.get("sha256"),
        "source_time_offset_seconds": float(source.get("source_time_offset", 0)),
        "transcript_path": (source.get("transcript") or {}).get("path"),
        "transcript_sha256": (source.get("transcript") or {}).get("sha256"),
        "verification_status": "LOCAL_HASH_AND_TRANSCRIPT_BINDING_VERIFIED; source authenticity, edit history, speaker identity and rights not independently verified"}


def _selected_quote(segment: dict) -> str:
    words = segment.get("cut_words")
    if isinstance(words, list):
        return _join_words(words)
    return str(segment.get("source_transcript_text", ""))


def _clip_row(storage: Storage, project: dict, segment: dict, source: dict,
              output_start: float, output_end: float) -> dict:
    start = float(segment.get("source_start", 0))
    end = float(segment.get("source_end", 0))
    offset = float(source.get("source_time_offset", 0))
    render_start = float(segment.get("render_source_start", start))
    render_end = float(segment.get("render_source_end", end))
    card = _card_record(storage, segment)
    narration_path = segment.get("narration_path")
    camera_plan = segment.get("reviewed_camera_plan")
    if isinstance(camera_plan, dict) and isinstance(camera_plan.get("visual_evidence"), dict):
        evidence = camera_plan["visual_evidence"]
        evidence_path = storage.input(evidence.get("path"))
        if not evidence_path.is_file() or sha256_file(evidence_path) != str(evidence.get("sha256", "")).lower():
            raise ValueError(f"STORYPACK_CAMERA_EVIDENCE_MISMATCH:{segment.get('id', '')}")
    narration = None
    if narration_path:
        audio = storage.input(narration_path)
        digest = sha256_file(audio) if audio.is_file() else ""
        if digest != str(segment.get("narration_sha256", "")).lower():
            raise ValueError(f"STORYPACK_NARRATION_HASH_MISMATCH:{segment.get('id', '')}")
        receipt_path = storage.input(segment.get("narration_receipt_path"))
        receipt_sha = sha256_file(receipt_path) if receipt_path.is_file() else ""
        if receipt_sha != str(segment.get("narration_receipt_sha256", "")).lower():
            raise ValueError(f"STORYPACK_NARRATION_RECEIPT_MISMATCH:{segment.get('id', '')}")
        narration = {"text": segment.get("narration_text", ""),
            "text_sha256": segment.get("narration_text_sha256"), "engine": segment.get("narration_engine"),
            "voice": segment.get("narration_voice"), "audio_path": str(audio), "audio_sha256": digest,
            "receipt_path": str(receipt_path), "receipt_sha256": receipt_sha,
            "audio_mode": segment.get("audio_mode", "")}
    return {"project": project.get("kind"), "clip_id": segment.get("id"),
        "role": segment.get("beat_type"), "source_id": source.get("source_id"),
        "source_url": source.get("original_url"), "source_start_end": _render_time_range(start, end, offset),
        "rendered_source_start_end": _render_time_range(render_start, render_end, offset),
        "output_timecode": f"{_time(output_start)}–{_time(output_end)}",
        "exact_transcript": _selected_quote(segment),
        "script_or_narration_claim": str(segment.get("text", "")),
        "evidence_quote": str(segment.get("evidence_quote", "")),
        "evidence_ids": list(segment.get("evidence_ids", [])),
        "quote_verification_basis": segment.get("quote_verification_basis"),
        "quote_audio_verified": segment.get("quote_audio_verified") is True,
        "speaker": "Not independently identified; do not infer identity from on-screen reaction shots",
        "verification_status": "EXACT_HASH_BOUND_TRANSCRIPT_WINDOW; listening/authenticity verification pending",
        "cut_diagnostics": segment.get("cut_diagnostics"), "display_label": segment.get("display_label"),
        "suppress_display_label": segment.get("suppress_display_label") is True,
        "narration": narration, "authored_visual_card": card,
        "reviewed_camera_plan": camera_plan,
        "source_asset_sha256": source.get("sha256")}


def _critique_summary() -> dict:
    return {"source": "user-provided judge critique and chief FINAL005 reconciliation",
        "scope": "sampled-frame/automated checks; no complete listening or semantic review claimed",
        "prior_verdicts": {"short": "REVISE", "long": "BLOCK"},
        "confirmed_or_retained_findings": [
            "Both reviewed outputs were 720p; requested delivery is 1080x1920 Short and 1920x1080 long.",
            "A long context card and bridge card dominate extended intervals; preserve context but use live footage and concise overlays.",
            "The later source footage includes a publisher watermark/logo; third-party reuse and attribution need human review.",
            "The later allegation/denial requires careful source attribution and a human risk review.",
            "The Short includes a quiet source pause; do not cover it with an arbitrary sound effect.",
        ],
        "corrections_from_chief_reconciliation": [
            "The reviewed long render did begin with a real call clip; the earlier claim that it opened with 17 seconds of cards was inaccurate for FINAL005.",
            "The long source ending had reviewed framing changes; this does not settle the near-raw/reuse concern.",
            "The selected later denial is about a separate claim, not an answer to the earlier Don Design question.",
            "The Short passage starts at a complete source sentence; the approved next revision is a single intact 13.94–29.30 passage.",
        ],
        "not_verified": ["quote audio and syllable boundaries", "speaker identity", "lip sync",
            "source authenticity/manipulation", "current trend velocity", "copyright status", "thumbnail"]}


def _snapshot_assets(version_dir: Path, records: list[dict]) -> list[dict]:
    asset_dir = version_dir / "assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    copied: dict[str, str] = {}
    result = []
    for record in records:
        item = dict(record)
        for key, target_key in (("asset_path", "pack_asset_path"), ("source_frame", "pack_source_frame")):
            source = item.get(key)
            if not source:
                continue
            path = Path(source if isinstance(source, str) else source.get("path", ""))
            expected = (item.get("sha256") if key == "asset_path" else source.get("sha256"))
            digest = sha256_file(path) if path.is_file() else ""
            if digest != str(expected or "").lower():
                raise ValueError("STORYPACK_ASSET_CHANGED_DURING_EXPORT")
            if digest not in copied:
                target = asset_dir / f"{digest}{path.suffix.lower()}"
                with target.open("xb") as handle:
                    handle.write(path.read_bytes())
                copied[digest] = str(target)
            item[target_key] = copied[digest]
        result.append(item)
    return result


def _markdown(pack: dict) -> str:
    lines = ["# KlippingSA StoryPack", "", f"**Status:** {pack['editorial_status']}",
        f"**Pack version:** {pack['pack_version']}", "", "## L1 — What happened", "",
        pack["layers"]["L1_what_happened"], "", "## Why it may matter now", "",
        pack["why_it_matters_now"], "", "## Three true hook options", ""]
    for hook in pack["hook_options"]:
        lines.append(f"- {hook['quote']} — `{hook['clip_id']}` at {hook['source_timecode']}")
    lines += ["", "## Timeline", ""]
    for event in pack["timeline"]:
        lines.append(f"- **{event['date_label']}** — {event['event']} [{event['status']}] ({event['source_id']})")
    lines += ["", "## Clip table", ""]
    for clip in pack["clip_table"]:
        lines += [f"### {clip['clip_id']} · {clip['role']} ({clip['project']})",
            f"- Source: {clip['source_url']} · {clip['source_start_end']['full_source_timecode']}",
            f"- Exact transcript: “{clip['exact_transcript']}”",
            f"- Script/narration: {clip['script_or_narration_claim']}",
            f"- Verification: {clip['verification_status']}", ""]
        card = clip.get("authored_visual_card")
        if card:
            lines.append("- Card copy: " + " / ".join(card.get("exact_authored_text") or ["text not extracted"]))
    lines += ["", "## L3 — Context and response distinction", "", pack["layers"]["L3_context"],
        "", "## L4 — Reaction and outcome", "", pack["layers"]["L4_reaction_outcome"],
        "", "## Claim-to-clip map", ""]
    for item in pack["claim_to_clip_map"]:
        lines.append(f"- **{item['claim_type']}** `{item['clip_id']}` — {item['statement']} [{item['status']}] ")
    lines += ["", "## Risks and open questions", ""]
    for risk in pack["risk_flags"]:
        lines.append(f"- **{risk['level']}** {risk['risk']} — {risk['status']}")
    if pack.get('supporting_media'):
        lines += ['', '## Supporting social media', '']
        for media in pack['supporting_media']:
            lines.append(f"- {media['source_url']} · source {media['source_seconds']} · muted={media['muted']} · output {media['output_absolute_seconds']} · SHA-256 {media['sha256']}")
    if pack.get('branding_assets'):
        lines += ['', '## Channel branding assets', '']
        for asset in pack['branding_assets']:
            lines.append(f"- {asset['asset_role']} · {asset['duration_seconds']:.3f}s · {asset['snapshot_path']} · music: {asset['music_status']} · vocals: {asset['vocals_status']}")
    lines += ["", "## Packaging draft", "", f"**Title:** {pack['packaging']['title_draft']}", "",
        pack["packaging"]["description_draft"], "",
        f"**Thumbnail:** {pack['packaging']['thumbnail_status']}",
        f"**Judge status:** {pack['release_gate']['judge_status']}", ""]
    supplied = pack['packaging'].get('supplied_snapshot')
    if supplied:
        lines += [f"**Packaging snapshot:** {supplied['snapshot_path']}",
            f"**Thumbnail snapshot:** {supplied['thumbnail']['snapshot_path']}", ""]
        for kind, title in pack['packaging']['title_drafts'].items():
            lines += [f"### {kind.title()} packaging", "", title, "",
                pack['packaging']['description_drafts'].get(kind, ''), ""]
    return "\n".join(lines)


def _packaging_snapshot(storage: Storage, value: str | Path, output: Path) -> dict:
    """Bind supplied D-side packaging and its declared thumbnail to this pack."""
    source = storage.input(value)
    raw = source.read_bytes()
    packaging = json.loads(raw.decode('utf-8'))
    if not isinstance(packaging, dict) or packaging.get('channel') != 'klippingsa':
        raise ValueError('STORYPACK_PACKAGING_CHANNEL_MISMATCH')
    if packaging.get('publish_enabled') is not False or packaging.get('upload_enabled') is not False:
        raise ValueError('STORYPACK_PACKAGING_PUBLICATION_MUST_REMAIN_DISABLED')
    for kind in ('long', 'short'):
        project = packaging.get(kind)
        if (not isinstance(project, dict) or not isinstance(project.get('title'), str)
                or not project['title'].strip() or not isinstance(project.get('description'), str)
                or not project['description'].strip()):
            raise ValueError('STORYPACK_PACKAGING_TITLE_DESCRIPTION_REQUIRED:' + kind)
    thumbnail = storage.input(packaging['long'].get('thumbnail_path'))
    image = thumbnail.read_bytes()
    image_sha = hashlib.sha256(image).hexdigest()
    if image_sha != str(packaging['long'].get('thumbnail_sha256', '')).lower():
        raise ValueError('STORYPACK_PACKAGING_THUMBNAIL_HASH_MISMATCH')
    from PIL import Image
    import io
    with Image.open(io.BytesIO(image)) as preview:
        dimensions = list(preview.size)
        preview.verify()
    if dimensions != packaging['long'].get('thumbnail_canvas') or dimensions != [1280, 720]:
        raise ValueError('STORYPACK_PACKAGING_THUMBNAIL_DIMENSIONS_MISMATCH')
    target_dir = output / 'references' / 'packaging'
    target_dir.mkdir(parents=True, exist_ok=True)
    snapshot = target_dir / 'packaging.json'
    thumbnail_snapshot = target_dir / ('thumbnail' + thumbnail.suffix.lower())
    with snapshot.open('xb') as handle:
        handle.write(raw)
    with thumbnail_snapshot.open('xb') as handle:
        handle.write(image)
    packaging_sha = hashlib.sha256(raw).hexdigest()
    if sha256_file(snapshot) != packaging_sha or sha256_file(thumbnail_snapshot) != image_sha:
        raise ValueError('STORYPACK_PACKAGING_SNAPSHOT_HASH_MISMATCH')
    return {'source_path': str(source), 'snapshot_path': str(snapshot), 'sha256': packaging_sha,
        'thumbnail': {'source_path': str(thumbnail), 'snapshot_path': str(thumbnail_snapshot),
            'sha256': image_sha, 'canvas': dimensions},
        'long': packaging['long'], 'short': packaging['short'],
        'status': 'HASH_VERIFIED_SNAPSHOT; EDITORIAL/JUDGE APPROVAL PENDING',
        'approval_scope': 'File and thumbnail bytes only; no new crop, full audiovisual or publication approval'}


def _supplementary_assets(storage: Storage, edl: dict, version_dir: Path) -> tuple[list, list]:
    supporting, branding = [], []
    for project in edl.get('projects', []):
        cursor = 0.0
        for segment in project.get('segments', []):
            duration = float(segment.get('render_duration_seconds', segment.get('duration',
                float(segment.get('source_end', 0)) - float(segment.get('source_start', 0)))))
            video = (segment.get('visual_layout') or {}).get('supporting_video')
            if isinstance(video, dict) and video.get('enabled'):
                if video.get('channel') != 'klippingsa' or video.get('muted') is not True:
                    raise ValueError('STORYPACK_SUPPORTING_VIDEO_CHANNEL_OR_MUTED_MISMATCH')
                path = storage.input(video.get('path'))
                digest = sha256_file(path)
                if digest != str(video.get('sha256', '')).lower():
                    raise ValueError('STORYPACK_SUPPORTING_VIDEO_HASH_MISMATCH')
                start, end = float(video['source_start']), float(video['source_end'])
                local = float(video.get('output_start', 0))
                if start < 0 or end <= start or local < 0 or local + end - start > duration + .05:
                    raise ValueError('STORYPACK_SUPPORTING_VIDEO_BOUNDS_INVALID')
                proof = video.get('visual_evidence') or {}
                proof_path, review = _read_json(storage, proof.get('path'))
                proof_sha = sha256_file(proof_path)
                if (proof_sha != str(proof.get('sha256', '')).lower()
                        or str(review.get('source_sha256', '')).lower() != digest):
                    raise ValueError('STORYPACK_SUPPORTING_VIDEO_REVIEW_HASH_MISMATCH')
                target_dir = version_dir / 'references' / 'supporting_media'
                target_dir.mkdir(parents=True, exist_ok=True)
                target = target_dir / (proof_sha[:12] + '_' + proof_path.name)
                if not target.exists():
                    with target.open('xb') as handle:
                        handle.write(proof_path.read_bytes())
                supporting.append({'project': project.get('kind'), 'clip_id': segment.get('id'),
                    'source_url': video.get('source_url'), 'path': str(path), 'sha256': digest,
                    'source_seconds': [start, end], 'muted': True,
                    'segment_relative_output_start_seconds': local,
                    'output_absolute_seconds': [round(cursor + local, 3), round(cursor + local + end - start, 3)],
                    'output_timing_basis': 'EDL segment durations and segment-relative supporting-video offset',
                    'caption': video.get('caption'), 'video_snapshot': 'REFERENCED_HASH_BOUND_ORIGINAL_NOT_COPIED',
                    'review': {'path': str(proof_path), 'snapshot_path': str(target), 'sha256': proof_sha,
                              'status': review.get('status'), 'scope': review.get('scope')},
                    'editorial_approval': 'NO_NEW_FULL_AUDIOVISUAL_OR_PUBLICATION_APPROVAL'})
            cursor += duration
        finish = project.get('long_finish')
        if isinstance(finish, dict) and finish.get('enabled'):
            if finish.get('channel') != 'klippingsa':
                raise ValueError('STORYPACK_BRANDING_CHANNEL_MISMATCH')
            path = storage.input(finish.get('path'))
            digest = sha256_file(path)
            if digest != str(finish.get('sha256', '')).lower():
                raise ValueError('STORYPACK_BRANDING_HASH_MISMATCH')
            probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                '-of', 'json', str(path)], capture_output=True, text=True, encoding='utf-8',
                timeout=30, check=True)
            duration = float(json.loads(probe.stdout)['format']['duration'])
            target_dir = version_dir / 'assets' / 'branding'
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / (digest[:12] + '_' + path.name)
            if not target.exists():
                with target.open('xb') as handle:
                    handle.write(path.read_bytes())
            if sha256_file(target) != digest:
                raise ValueError('STORYPACK_BRANDING_SNAPSHOT_HASH_MISMATCH')
            branding.append({'project': project.get('kind'), 'path': str(path), 'sha256': digest,
                'snapshot_path': str(target), 'duration_seconds': duration,
                'output_absolute_seconds': [round(cursor, 3), round(cursor + duration, 3)],
                'asset_role': finish.get('asset_role'), 'music_status': finish.get('music_status'),
                'vocals_status': finish.get('vocals_status'),
                'chapter_transition_seconds': finish.get('chapter_transition_seconds'),
                'chapter_transition_at': finish.get('chapter_transition_at'),
                'editorial_approval': 'BRANDING_SNAPSHOT_ONLY; FULL_AUDIOVISUAL/JUDGE_APPROVAL_PENDING'})
    return supporting, branding


def export_storypack(manifest_path: str | Path, edl_path: str | Path, *,
                     receipt_path: str | Path | None = None,
                     packaging_path: str | Path | None = None,
                     output_root: str | Path | None = None,
                     data_root: str | Path = DATA_ROOT) -> dict:
    """Write a versioned, source-bound judge bundle under the KlippingSA D: root."""
    storage = Storage(DEV_ROOT, data_root=data_root)
    manifest_file, manifest = _read_json(storage, manifest_path)
    edl_file, edl = _read_json(storage, edl_path)
    if manifest.get("schema") != "klippingsa.story_manifest.v1" or edl.get("schema") != "klippingsa_story_first_edl_v1":
        raise ValueError("STORYPACK_SCHEMA_MISMATCH")
    source_rows = edl.get("sources")
    if not isinstance(source_rows, list) or not source_rows:
        raise ValueError("STORYPACK_SOURCE_CATALOG_MISSING")
    verified_sources = {str(row.get("source_id")): _verify_source(storage, row) for row in source_rows}
    manifest_sources = {str(row.get("source_id")): row for row in manifest.get("sources", [])}
    for source_id, source in verified_sources.items():
        if str((manifest_sources.get(source_id) or {}).get("sha256", "")).lower() != str(source.get("sha256", "")).lower():
            raise ValueError(f"STORYPACK_MANIFEST_SOURCE_MISMATCH:{source_id}")

    output_base = storage.output(output_root or (storage.data_root / "reports" / "storypacks"))
    output_base.mkdir(parents=True, exist_ok=True)
    edl_sha = sha256_file(edl_file)
    manifest_sha = sha256_file(manifest_file)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    existing_versions = [p for p in output_base.iterdir() if p.is_dir() and re.match(r"v\d{3}_", p.name)]
    version = len(existing_versions) + 1
    version_dir = output_base / f"v{version:03d}_{stamp}_{edl_sha[:8]}"
    version_dir.mkdir(parents=False, exist_ok=False)
    supplied_packaging = _packaging_snapshot(storage, packaging_path, version_dir) if packaging_path else None

    style_refs = _style_snapshots(storage, version_dir)
    judge_brief_path = storage.input(storage.data_root / "reports" / "judge_brief_extracted.txt")
    judge_brief_sha = sha256_file(judge_brief_path) if judge_brief_path.is_file() else None
    chief_audit_path = storage.input(storage.data_root / "reports" / "chief_final005_judge_gap_audit.md")
    chief_map_path = storage.input(storage.data_root / "reports" / "chief_final005_claim_map.json")
    chief_audit_sha = sha256_file(chief_audit_path) if chief_audit_path.is_file() else None
    chief_map = None
    chief_map_sha = None
    if chief_map_path.is_file():
        chief_map = json.loads(chief_map_path.read_text(encoding="utf-8"))
        chief_map_sha = sha256_file(chief_map_path)
    refs_dir = version_dir / "references" / "editorial"
    refs_dir.mkdir(parents=True, exist_ok=True)
    chief_audit_snapshot = None
    chief_map_snapshot = None
    if chief_audit_sha:
        target = refs_dir / "chief_judge_gap_audit.md"
        with target.open("xb") as handle:
            handle.write(chief_audit_path.read_bytes())
        chief_audit_snapshot = {"path": str(target), "sha256": chief_audit_sha}
    if chief_map_sha:
        target = refs_dir / "chief_claim_map.json"
        with target.open("xb") as handle:
            handle.write(chief_map_path.read_bytes())
        chief_map_snapshot = {"path": str(target), "sha256": chief_map_sha,
            "edl_path": chief_map.get("edl") if isinstance(chief_map, dict) else None,
            "applies_to_this_edl": bool(isinstance(chief_map, dict)
                and Path(str(chief_map.get("edl", ""))).resolve() == edl_file.resolve())}
    judge_brief_snapshot = None
    if judge_brief_sha:
        target = version_dir / "references" / "judge_brief_extracted.txt"
        with target.open("xb") as handle:
            handle.write(judge_brief_path.read_bytes())
        judge_brief_snapshot = {"path": str(target), "sha256": judge_brief_sha}
    clip_table = []
    claim_map = []
    timeline = []
    source_records = [_source_status(src) for src in verified_sources.values()]
    display_credit_by_source = {"RjawHS6bJ7I": "Music Pulse (editorial-card attribution; source catalogue lacks title metadata)",
        "U2dDsitP-bo_840_950": "L-Tido Podcast EP49 (editorial-card attribution; source catalogue lacks title metadata)",
        "U2dDsitP-bo_2038_2060": "L-Tido Podcast EP49 (editorial-card attribution; source catalogue lacks title metadata)"}
    for project in edl.get("projects", []):
        output_cursor = 0.0
        for segment in project.get("segments", []):
            source_id = str(segment.get("source_id", ""))
            source = verified_sources.get(source_id)
            if source is None or str(segment.get("source_sha256", "")).lower() != str(source.get("sha256", "")).lower():
                raise ValueError(f"STORYPACK_SEGMENT_SOURCE_MISMATCH:{segment.get('id', '')}")
            start = float(segment.get("source_start", 0))
            end = float(segment.get("source_end", 0))
            if end <= start:
                raise ValueError(f"STORYPACK_SEGMENT_BOUNDS_INVALID:{segment.get('id', '')}")
            duration = float(segment.get("render_duration_seconds", segment.get("duration", end - start)))
            row = _clip_row(storage, project, segment, source, output_cursor, output_cursor + duration)
            clip_table.append(row)
            output_cursor += duration
            quote = str(segment.get("evidence_quote", ""))
            if quote:
                claim_map.append({"claim_type": "SOURCE_QUOTE", "clip_id": segment.get("id"),
                    "statement": quote, "source_id": source_id, "source_timecode": row["source_start_end"]["full_source_timecode"],
                    "status": "HASH_BOUND_TRANSCRIPT_MATCH; audio not independently listened"})
            if segment.get("text"):
                claim_map.append({"claim_type": "SCRIPT_OR_NARRATION", "clip_id": segment.get("id"),
                    "statement": str(segment["text"]), "source_id": source_id,
                    "evidence_ids": list(segment.get("evidence_ids", [])),
                    "source_timecode": row["source_start_end"]["full_source_timecode"],
                    "status": "ATTRIBUTED_SCRIPT_DRAFT; claim truth not independently established"})
            card = row.get("authored_visual_card")
            if card:
                for card_line in card.get("exact_authored_text") or []:
                    claim_map.append({"claim_type": "AUTHORED_CARD_COPY", "clip_id": segment.get("id"),
                        "statement": card_line, "source_id": source_id,
                        "card_asset_sha256": card["sha256"], "status": card["claim_review"]})
            source_label = display_credit_by_source.get(source_id, "Source channel/title not recorded in the catalogue")
            if source_id == "RjawHS6bJ7I":
                date_label = "3 Nov 2026 upload (chief review of official-channel metadata)"
                timeline_event = "Selected excerpt from the call upload; upload date does not establish when the discussion occurred."
            elif source_id.startswith("U2dDsitP-bo"):
                date_label = "11 Nov 2026 upload (chief review of official-channel metadata)"
                timeline_event = "Selected excerpt from a later-program upload; separate from the earlier call question."
            else:
                date_label = "Date not established"
                timeline_event = "Selected source excerpt; date not established in available research."
            if segment.get("id") and not any(t["clip_id"] == segment.get("id") for t in timeline):
                timeline.append({"clip_id": segment.get("id"), "date_label": date_label,
                    "event": timeline_event, "source_id": source_id, "source_credit_label": source_label,
                    "source_url": source.get("original_url"),
                    "source_timecode": row["source_start_end"]["full_source_timecode"],
                    "status": "UPLOAD DATE REVIEWED; EVENT DATE NOT ESTABLISHED"})

    manifest_script = manifest.get("script") if isinstance(manifest.get("script"), dict) else {}
    known_clip_ids = {str(row.get("clip_id")) for row in clip_table}
    script_sections = []
    for section in manifest_script.get("sections", []):
        if not isinstance(section, dict):
            continue
        evidence_ids = [str(value) for value in section.get("evidence_ids", [])]
        mapped = [value for value in evidence_ids if value in known_clip_ids]
        status = "MAPPED_TO_HASH_BOUND_CLIP" if mapped else "SCRIPT_SECTION_WITHOUT_MATCHING_CLIP"
        record = {"beat_type": section.get("beat_type"), "text": str(section.get("text", "")),
            "evidence_ids": evidence_ids, "mapped_clip_ids": mapped, "status": status}
        script_sections.append(record)
        claim_map.append({"claim_type": "SCRIPT_SECTION", "clip_id": mapped,
            "statement": record["text"], "evidence_ids": evidence_ids, "status": status})

    short_hooks = []
    for preferred_id in ("CALL-HOOK-BEEFING-ALONE", "CALL-DON-DESIGN-QUESTION", "LATER-RESPONSE-CLAIM"):
        item = next((row for row in clip_table if row["clip_id"] == preferred_id), None)
        if item:
            hook = item["evidence_quote"] or item["exact_transcript"]
            short_hooks.append({"quote": hook, "clip_id": preferred_id,
                "source_id": item["source_id"], "source_timecode": item["source_start_end"]["full_source_timecode"],
                "status": "EXACT_HASH_BOUND_TRANSCRIPT_HOOK; audio and context require human review"})
    while len(short_hooks) < 3:
        short_hooks.append({"quote": "No additional true hook is supported by the supplied clips.",
                            "clip_id": None, "status": "NOT_AVAILABLE"})

    risk_flags = [
        {"level": "HIGH", "risk": "The context card calls the exchange a calm denial followed by an interruption; this characterization is not mapped to a verified fact in the evidence pack.", "status": "HUMAN_REVIEW_REQUIRED", "clip_id": "CALL-CONTEXT-NARRATION"},
        {"level": "HIGH", "risk": "The later card asks whether the speaker directed New Gen hosts’ comments. The selected denial is source-attributed and concerns a separate allegation; underlying truth is not established.", "status": "HUMAN_REVIEW_REQUIRED", "clip_id": "LATER-RESPONSE-BRIDGE"},
        {"level": "HIGH", "risk": "Speaker identities and the visible/on-call relationship are not independently established. Do not label a visible reaction shot as the caller.", "status": "HUMAN_REVIEW_REQUIRED"},
        {"level": "HIGH", "risk": "Judge critique flags likely near-continuous third-party footage and a source watermark/logo in the long-form.", "status": "COPYRIGHT/REUSE HUMAN REVIEW REQUIRED"},
        {"level": "MEDIUM", "risk": "Dates describe source uploads, not necessarily when the underlying conversations or statements occurred.", "status": "KEEP UPLOAD DATE DISTINCT FROM EVENT DATE"},
        {"level": "MEDIUM", "risk": "Local transcript matches are not listening verification; audio quote fidelity, syllable cuts, pronunciation and lip-sync remain unchecked.", "status": "AUDIO REVIEW PENDING"},
        {"level": "MEDIUM", "risk": "No current trend/velocity evidence or external reaction/outcome research is supplied.", "status": "DO NOT CLAIM VIRALITY OR RESOLUTION"},
    ]
    if receipt_path:
        receipt_file, receipt = _read_json(storage, receipt_path)
        receipt_ref = {"path": str(receipt_file), "sha256": sha256_file(receipt_file),
            "status": receipt.get("status"), "rendered": [
                {key: item.get(key) for key in ("kind", "path", "sha256", "status", "decode_returncode", "probe", "audio_master")}
                for item in receipt.get("rendered", []) if isinstance(item, dict)]}
    else:
        receipt_ref = {"status": "NOT_PROVIDED"}

    try:
        from flow_check import check_flow
        if any(row['clip_id'] == 'CALL-EXTENDED-REPLY' for row in clip_table):
            # Match canonical post-render checks: mixed project kinds otherwise
            # select the portrait reference for the first landscape output.
            project_checks = []
            for project in edl.get('projects', []):
                result = check_flow({**edl, 'projects': [project]}, root=DEV_ROOT,
                                    data_root=storage.data_root)
                project_checks.append({'kind': project.get('kind'), 'status': result.get('status'),
                    'issues': result.get('issues', [])})
            flow_summary = {'status': 'PASS' if project_checks and all(
                row['status'] == 'PASS' for row in project_checks) else 'HOLD',
                'issues': [issue for row in project_checks for issue in row['issues']],
                'projects': project_checks, 'scope': 'Each rendered format checked against its own profile'}
        else:
            flow_result = check_flow(edl, root=DEV_ROOT, data_root=storage.data_root)
            flow_summary = {"status": flow_result.get("status"), "issues": flow_result.get("issues", [])}
    except Exception as exc:
        flow_summary = {"status": "UNAVAILABLE", "issues": [type(exc).__name__]}
    card_authoring_source = storage.input(DEV_ROOT / "tools" / "klippingsa_fresh_story_assets.py",
        allow_code_refs=True)

    asset_records = list({row["authored_visual_card"]["sha256"]: row["authored_visual_card"]
        for row in clip_table if row.get("authored_visual_card")}.values())
    asset_records = _snapshot_assets(version_dir, asset_records)
    pack = {"schema": "klippingsa.storypack.v1", "pack_version": version,
        "channel": "klippingsa", "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "editorial_status": "RESEARCH PACK DRAFT; EDITORIAL/JUDGE RELEASE NOT APPROVED",
        "inputs": {"manifest_path": str(manifest_file), "manifest_sha256": manifest_sha,
            "edl_path": str(edl_file), "edl_sha256": edl_sha, "render_receipt": receipt_ref,
            "judge_brief_path": str(judge_brief_path) if judge_brief_sha else None,
            "judge_brief_sha256": judge_brief_sha,
            "chief_audit_sha256": chief_audit_sha, "chief_claim_map_sha256": chief_map_sha},
        "story": {"topic_id": manifest.get("topic_id"), "title_from_manifest": manifest_script.get("title"),
            "suggested_title_drafts": {"short": "‘This guy is beefing alone’ — the Music Pulse call",
                "long": "The Music Pulse call and L-Tido’s later denial"},
            "script_source": manifest.get("script_source", "grounded_manifest_no_model_call")},
        "layers": {
            "L1_what_happened": "A call upload dated 3 Nov 2026 contains a question about defending Don Design. Selected L-Tido Podcast EP49 footage dated 11 Nov contains a denial about a separate allegation and a later statement of the speaker’s podcast position; the denial is not an answer to the call question. Upload dates do not establish when the statements occurred.",
            "L2_what_was_said_and_shown": "Clip table lists exact hash-bound transcript words, source-local and full-source timecodes, and source asset hashes. Transcript alignment is not listening verification or proof that the source upload is authentic/unaltered.",
            "L3_context": "The call contains earlier comments and a later answer-opening; the selected later denial addresses a different claim. The selected call clip ends before its full answer, and the pack does not establish that no answer or clarification exists elsewhere.",
            "L4_reaction_outcome": "No broader public, brand, institutional reaction or verified outcome is established by the supplied research. The final selected source clip records a speaker’s stated position; it is not a verified resolution."},
        "why_it_matters_now": "Current trend status, audience velocity and why this is timely now were not researched. Do not describe this as viral or trending without current evidence.",
        "hook_options": short_hooks, "timeline": timeline, "clip_table": clip_table,
        "claim_to_clip_map": claim_map, "script_sections": script_sections, "sources": source_records,
        "context_notes": {
            "receipts_and_prior_context": [row for row in clip_table if row["clip_id"] in {
                "CALL-EARLIER-DENIAL", "CALL-BEEF-CONTEXT", "CALL-LATER-ANSWER-OPENING"}],
            "later_separate_claim_and_denial": [row for row in clip_table if row["clip_id"] in {
                "LATER-RESPONSE-CONTEXT", "LATER-RESPONSE-CLAIM", "LATER-RESPONSE-DENIAL"}],
            "other_side_response": {"status": "NOT_ESTABLISHED_BY_SUPPLIED_SOURCES",
                "note": "The selected call excerpt ends before a full answer. The later denial concerns a separate claim; do not treat it as the other side’s answer to the Don Design question."}},
        "recommended_format_and_order": {"format": "Short and long-form; both remain editorial drafts",
            "long_order": [row["clip_id"] for row in clip_table if row["project"] == "long"],
            "short_order": [row["clip_id"] for row in clip_table if row["project"] == "short"],
            "note": "Keep the call question separate from the later allegation/denial; the answer-opening is not a full answer."},
        "automated_source_flow_gate": flow_summary,
        "card_copy_authoring_source": {"path": str(card_authoring_source),
            "sha256": sha256_file(card_authoring_source)},
        "source_attribution_notes": ["The source catalogue stores three YouTube URLs and local hash-bound downloads, but no channel/title/publish-date fields.",
            "The chief review records official-channel upload metadata for Music Pulse (3 Nov 2026) and L-Tido Podcast EP49 (11 Nov 2026); those are upload dates, not proof of when a statement occurred."],
        "asset_list": [{**asset, "safe_use_status": "RIGHTS_NOT_VERIFIED; source-image permission/reuse review required"}
            for asset in asset_records],
        "risk_flags": risk_flags,
        "open_questions": ["What exact official channel titles and URLs support the chief-recorded 3 Nov and 11 Nov upload dates?",
            "Who is speaking in each audio passage, and who is visible in each frame?",
            "Does the full call contain the answer to the Don Design question? The selected excerpt does not show it.",
            "What exactly is the separate New Gen allegation, and is there a direct response/clarification from the other side?",
            "Can the source footage’s edit history/authenticity and third-party reuse/credit be verified?",
            "What external reactions or outcomes occurred, if any?",
            "Can a reviewer listen to each quote, inspect word-level cuts/lip-sync, and assess the quiet Short interval?"],
        "style_references": style_refs, "judge_brief": {"status": "SNAPSHOTTED_REFERENCE_ONLY",
            "path": str(judge_brief_path) if judge_brief_sha else None, "sha256": judge_brief_sha,
            "snapshot": judge_brief_snapshot, "previous_critique": _critique_summary(),
            "chief_reconciliation": {"audit": chief_audit_snapshot,
                "claim_map": chief_map_snapshot, "scope": "FINAL005 technical/sample audit; not full semantic approval"}},
        "packaging": {"title_draft": "‘This guy is beefing alone’ — the Music Pulse call",
            "title_drafts": {"short": "‘This guy is beefing alone’ — the Music Pulse call",
                "long": "The Music Pulse call and L-Tido’s later denial"},
            "description_draft": "Selected excerpts from a call and a later podcast segment. The call includes a question about Don Design; a later excerpt contains a denial about a separate allegation and is not presented as an answer to that question. The source list below contains the available YouTube URLs. Dates, speaker identities, full context, source authenticity and reuse rights still require human verification. This edit does not independently determine the truth of either claim.",
            "thumbnail_status": "PENDING_REAL_FRAME_SELECTION_AND_HUMAN_REVIEW",
            "title_description_status": "DRAFT_NOT_JUDGE_APPROVED"},
        "release_gate": {"technical_checks_are_editorial_pass": False,
            "judge_status": "NOT_JUDGED_AFTER_CURRENT_REVISION",
            "previous_judge_verdicts": {"short": "REVISE", "long": "BLOCK"},
            "thumbnail_status": "PENDING", "publish_enabled": False,
            "paid_api_calls": False, "external_upload": False}}

    if not any(row['clip_id'] == 'CALL-LATER-ANSWER-OPENING' for row in clip_table):
        pack['layers']['L3_context'] = (
            'The call contains earlier comments and a question. The later answer-opening is omitted '
            'from this revision. The selected EP49 denial addresses a different claim and is not '
            'an answer to the Don Design question. The pack does not establish whether a full '
            'answer or clarification exists elsewhere.')
        pack['recommended_format_and_order']['note'] = (
            'Keep the call question separate from the later allegation/denial. '
            'The later call answer-opening is not included in this revision.')
    found_reply = [row for row in clip_table if row['clip_id'] == 'CALL-EXTENDED-REPLY']
    if found_reply:
        pack['layers']['L1_what_happened'] = (
            'A call upload dated 3 Nov 2026 contains a question about defending Don Design. '
            'A longer call excerpt supplies a substantive reply: the caller recalls asking people '
            'to wait for police investigation rather than name anyone. EP49 published 11 Nov '
            'contains a denial about a separate New Gen allegation and the speaker’s stated '
            'podcast position. These are attributed source accounts, not independent findings; '
            'publication dates do not establish recording dates.')
        pack['layers']['L3_context'] = (
            'This revision includes CALL-EXTENDED-REPLY from the longer X excerpt at '
            'source-local 76.04–96.86 seconds. Its ASR records a reply about an earlier '
            'conversation, police investigation and avoiding naming people. The reply was absent '
            'from the earlier selected 102-second excerpt; assertions that no reply was available '
            'describe the earlier research state only. The longer excerpt is not established as '
            'the full original call or podcast. The later EP49 denial concerns a separate New Gen '
            'claim and is not an answer to the Don Design question. Exact audio wording, speaker '
            'identity and underlying truth remain unverified by listening.')
        pack['context_notes']['receipts_and_prior_context'].extend(found_reply)
        pack['context_notes']['other_side_response'] = {
            'status': 'RELEVANT_REPLY_FOUND_AND_INCLUDED_ASR_BOUND_NOT_INDEPENDENTLY_VERIFIED',
            'clip_ids': ['CALL-EXTENDED-REPLY'],
            'source_url': found_reply[0]['source_url'],
            'source_local_seconds': [76.04, 96.86],
            'note': 'The caller’s relevant reply is included from a longer excerpt. This is not '
                    'a certified full conversation or an independent finding. EP49 addresses a different claim.'}
        pack['recommended_format_and_order']['note'] = (
            'Call question → newly found longer-excerpt reply → explicit separate-claim bridge '
            '→ EP49 allegation/denial and stated position. Preserve these distinctions.')
        pack['open_questions'] = [
            ('What comes before and after the longer call excerpt, and does the complete original '
             'program alter the interpretation of its included reply?')
            if question.startswith('Does the full call contain the answer') else question
            for question in pack['open_questions']]
    if any((s.get('visual_layout') or {}).get('supporting_video') for p in edl.get('projects', [])
           for s in p.get('segments', [])) or any(p.get('long_finish') for p in edl.get('projects', [])):
        pack['supporting_media'], pack['branding_assets'] = _supplementary_assets(storage, edl, version_dir)
    if supplied_packaging:
        pack['inputs']['packaging'] = {key: supplied_packaging[key]
            for key in ('source_path', 'snapshot_path', 'sha256', 'thumbnail')}
        pack['packaging'] = {
            'title_draft': supplied_packaging['long']['title'],
            'title_drafts': {kind: supplied_packaging[kind]['title'] for kind in ('long', 'short')},
            'description_draft': supplied_packaging['long']['description'],
            'description_drafts': {kind: supplied_packaging[kind]['description'] for kind in ('long', 'short')},
            'thumbnail_status': 'REAL_SOURCE_FRAME_THUMBNAIL_SNAPSHOTTED; JUDGE APPROVAL PENDING',
            'title_description_status': 'SUPPLIED_DRAFT_NOT_JUDGE_APPROVED',
            'supplied_snapshot': supplied_packaging}
        pack['story']['suggested_title_drafts'] = pack['packaging']['title_drafts']
        pack['release_gate']['thumbnail_status'] = pack['packaging']['thumbnail_status']

    # Write the pack and editor-friendly table without copying source media.
    pack_path = version_dir / "story_pack.json"
    with pack_path.open("xb") as handle:
        handle.write(json.dumps(pack, ensure_ascii=False, indent=2).encode("utf-8"))
    markdown_path = version_dir / "story_pack.md"
    with markdown_path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(_markdown(pack))
    csv_path = version_dir / "clip_table.csv"
    with csv_path.open("x", encoding="utf-8-sig", newline="") as handle:
        columns = ("project", "clip_id", "role", "source_id", "source_url", "source_local_timecode",
                   "full_source_timecode", "output_timecode", "exact_transcript", "script_or_narration_claim",
                   "evidence_quote", "quote_verification_basis", "quote_audio_verified", "verification_status")
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in clip_table:
            writer.writerow({"project": row["project"], "clip_id": row["clip_id"], "role": row["role"],
                "source_id": row["source_id"], "source_url": row["source_url"],
                "source_local_timecode": row["source_start_end"]["source_local_timecode"],
                "full_source_timecode": row["source_start_end"]["full_source_timecode"],
                "output_timecode": row["output_timecode"], "exact_transcript": row["exact_transcript"],
                "script_or_narration_claim": row["script_or_narration_claim"], "evidence_quote": row["evidence_quote"],
                "quote_verification_basis": row["quote_verification_basis"],
                "quote_audio_verified": row["quote_audio_verified"], "verification_status": row["verification_status"]})
    return {"status": "PASS", "pack_version": version, "output_dir": str(version_dir),
        "story_pack_path": str(pack_path), "markdown_path": str(markdown_path), "clip_table_path": str(csv_path),
        "manifest_sha256": manifest_sha, "edl_sha256": edl_sha,
        "clip_count": len(clip_table), "claim_map_count": len(claim_map),
        "publish_enabled": False, "external_upload": False,
        "editorial_release_approved": False,
        "thumbnail_status": pack['release_gate']['thumbnail_status']}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="Hash-bound story manifest under KlippingSA D: storage")
    parser.add_argument("--edl", required=True, help="Hash-bound EDL under KlippingSA D: storage")
    parser.add_argument("--receipt", help="Optional render/judge receipt under KlippingSA D: storage")
    parser.add_argument("--packaging", help="Optional hash-bound packaging JSON and thumbnail under KlippingSA D: storage")
    parser.add_argument("--output-root", help="Versioned StoryPack directory under KlippingSA D: storage")
    args = parser.parse_args()
    os.environ.update({"SA_BOT_NO_UPLOAD": "1", "SA_BOT_NO_PUBLISH": "1",
        "SA_VIRAL_BOT_DISABLE_UPLOADS": "1", "SA_VIRAL_BOT_NO_PUBLISH": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0"})
    try:
        result = export_storypack(args.manifest, args.edl, receipt_path=args.receipt,
                                  packaging_path=args.packaging, output_root=args.output_root)
    except Exception as exc:
        result = {"status": "HOLD", "error_type": type(exc).__name__,
            "error": str(exc)[:240], "publish_enabled": False, "external_upload": False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
