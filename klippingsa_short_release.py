"""Deliver one reviewed source-audio Short to the authorized KlippingSA channel."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
from zoneinfo import ZoneInfo

from channel_policy import YouTubeQuotaLedger, verify_destination
from klippingsa_daily_slots import write_checkpoint
from klippingsa_drama_research import require_hd_video
from klippingsa_live_policy import authorize_klippingsa
from klippingsa_story_paths import Storage
from newsroom.common import file_sha
from rights_guardian import require_permitted


LOCKS = ('SA_BOT_NO_UPLOAD', 'SA_BOT_NO_PUBLISH', 'SA_VIRAL_BOT_DISABLE_UPLOADS',
         'SA_VIRAL_BOT_NO_UPLOAD', 'SA_VIRAL_BOT_NO_PUBLISH')


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _failure_code(exc):
    return str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[A-Z0-9_]+", str(exc)) else type(exc).__name__


def _semantic_boundary_av_hold(receipt, edl):
    if (receipt.get("av_hold") is True or receipt.get("boundary_basis") == "SEMANTIC_INFERENCE"
            or receipt.get("semantic_boundary_review_receipt")):
        return True
    for row in receipt.get("semantic_boundary_projects", []) or []:
        if isinstance(row, dict) and (row.get("av_hold") is True
                or row.get("boundary_basis") == "SEMANTIC_INFERENCE"):
            return True
    for output in receipt.get("rendered", []) or []:
        if isinstance(output, dict) and (output.get("av_hold") is True
                or output.get("boundary_basis") == "SEMANTIC_INFERENCE"):
            return True
    return any(isinstance(project, dict) and (
        project.get("av_hold") is True or project.get("boundary_basis") == "SEMANTIC_INFERENCE"
        or bool(project.get("semantic_boundary_review")))
        for project in edl.get("projects", []) or [])


def _release_artifacts(storage, receipt_path, *, allow_low_risk=False, soft_style=False):
    from klippingsa_quality_loop import REVIEWER_OUTAGES, receipt_flow

    receipt_path = storage.input(receipt_path)
    receipt = _read(receipt_path)
    edl_path = storage.input(receipt_path.parent / "edl.json")
    edl = _read(edl_path)
    if (receipt.get("framing_mode") == "SOURCE_FIT_PREVIEW" or any(
            p.get("framing_mode") == "SOURCE_FIT_PREVIEW" or
            (p.get("reviewed_camera_plan") or {}).get("framing_mode") == "SOURCE_FIT_PREVIEW"
            for p in edl.get("projects", []) if isinstance(p, dict))):
        raise ValueError("SOURCE_FIT_PREVIEW_AV_REVIEW_REQUIRED")
    if _semantic_boundary_av_hold(receipt, edl):
        raise ValueError("SEMANTIC_BOUNDARY_AV_REVIEW_REQUIRED")
    outputs = receipt.get("rendered", [])
    if (receipt.get("status") not in {"PASS", "HOLD"} or receipt.get("channel") != "klippingsa"
            or receipt.get("independent_source_audio") is not True
            or [item.get("kind") for item in outputs] != ["short"]):
        raise ValueError("INDEPENDENT_SHORT_TECHNICAL_PASS_REQUIRED")
    flow = receipt.get("post_render_flow_and_style") or []
    if len(flow) != 1 or flow[0].get("kind") != "short" or not receipt_flow(receipt, soft_style=soft_style)[0]:
        raise ValueError("SHORT_FLOW_AND_STYLE_PASS_REQUIRED")

    row = outputs[0]
    media = storage.input(row["path"])
    media_hash = file_sha(media)
    if media_hash != row["sha256"] or media.parent != receipt_path.parent:
        raise ValueError("SHORT_RENDER_CHANGED_OR_UNSCOPED")
    receipt_hash = file_sha(receipt_path)
    checkpoint = storage.output(f"reports/quality_loop/{receipt_hash[:20]}/checkpoint.json")
    state = _read(checkpoint) if checkpoint.is_file() else {}
    passes = state.get("passes") or []
    if (state.get("channel") != "klippingsa" or state.get("initial_receipt_sha256") != receipt_hash or not passes):
        raise ValueError("SHORT_ACTUAL_AV_PASS_REQUIRED")
    review = passes[-1]
    observed = review.get("media") or []
    if (review.get("receipt_sha256") != receipt_hash
            or len(observed) != 1 or observed[0].get("video_sha256") != media_hash):
        raise ValueError("SHORT_ACTUAL_AV_PASS_REQUIRED")
    audio = observed[0]
    av = audio.get("multimodal_review") or {}
    response = av.get("response") or {}
    approved_av = (review.get("status") == "PASS" and review.get("release_approved") is True
                   and review.get("findings") == [])
    findings = review.get("findings") or []
    low_risk = (allow_low_risk and review.get("status") == "HOLD" and len(findings) == 1
                and findings[0].get("code") == av.get("reason") and av.get("reason") in REVIEWER_OUTAGES
                and audio.get("findings") == [] and audio.get("decode_returncode") == 0)
    if not approved_av and not low_risk:
        raise ValueError("SHORT_ACTUAL_AV_PASS_REQUIRED")
    if approved_av and (av.get("status") != "PASS" or response.get("audio_observed") is not True
            or response.get("video_observed") is not True or response.get("basis") != "actual_audio_video"
            or response.get("video_sha256") != media_hash or response.get("audio_sha256") != audio.get("audio_sha256")):
        raise ValueError("SHORT_AV_ARTIFACT_BINDING_REQUIRED")
    if file_sha(storage.input(audio["audio_path"])) != audio["audio_sha256"]:
        raise ValueError("SHORT_AV_ARTIFACT_BINDING_REQUIRED")

    projects = edl.get("projects", [])
    if len(projects) != 1 or projects[0].get("channel") != "klippingsa" or projects[0].get("kind") != "short":
        raise ValueError("SHORT_PROJECT_CHANNEL_MISMATCH")
    if storage.input(projects[0]["output"]) != media:
        raise ValueError("SHORT_PROJECT_OUTPUT_CHANGED")
    segments = projects[0].get("segments", [])
    if len(segments) != 1 or segments[0].get("narration_path"):
        raise ValueError("INTACT_SOURCE_AUDIO_REQUIRED")
    clip = segments[0]
    source = next(item for item in edl["sources"] if item["source_id"] == clip["source_id"])
    story = receipt.get("story_intelligence") or {}
    source_proof = next((item for item in story.get("sources", []) if item.get("source_id") == source["source_id"]), {})
    passage = next((item for item in story.get("evidence", []) if item.get("clip_id") == clip["id"]), {})
    if (source_proof.get("url") != source["original_url"] or source_proof.get("sha256") != source["sha256"]
            or passage.get("source_id") != source["source_id"] or passage.get("source_seconds") != [clip["source_start"], clip["source_end"]]):
        raise ValueError("SHORT_SOURCE_REVIEW_SCOPE_MISMATCH")
    source_path = storage.input(source["path"])
    if file_sha(source_path) != source["sha256"] or source["sha256"] != clip["source_sha256"]:
        raise ValueError("SHORT_SOURCE_CHANGED")
    require_hd_video(source_path)
    require_hd_video(media)
    transcript = source["transcript"]
    if transcript["source_sha256"] != source["sha256"] or file_sha(storage.input(transcript["path"])) != transcript["sha256"]:
        raise ValueError("SHORT_SOURCE_TRANSCRIPT_CHANGED")
    rights = require_permitted({
        "source_page": source["original_url"], "sha256": source["sha256"],
        "attribution": clip["evidence_attribution"], "editorial_channel": "klippingsa",
    }, edl["topic_id"], root=storage.root)
    if low_risk:
        entry_path = storage.input(f"private/low_risk_short_clearances/{media_hash}.json")
        if not entry_path.is_file():
            raise ValueError("LOW_RISK_CLEARANCE_REQUIRED")
        clearance = _read(entry_path)
        required = {
            "channel": "klippingsa", "source_url": source["original_url"], "source_sha256": source["sha256"],
            "video_sha256": media_hash, "edl_sha256": file_sha(edl_path), "caption_accuracy_verified": True,
            "identity_and_privacy_verified": True, "no_allegations_or_misleading_context": True,
            "confirmed_low_risk": True,
        }
        if any(clearance.get(key) != value for key, value in required.items()):
            raise ValueError("LOW_RISK_CLEARANCE_SCOPE_MISMATCH")
        rights = {**rights, "review_basis": "LOW_RISK_DETERMINISTIC", "clearance_sha256": file_sha(entry_path)}
    return media, media_hash, source, clip, rights


def approved_short_bank(root):
    """Inventory untouched, hash-bound Shorts with a completed release review."""
    from klippingsa_daily_slots import RESERVE_TARGET

    storage = Storage(root)
    ready = {}
    rejections = Counter()
    for receipt in sorted(storage.output("renders").glob("*/receipt.json")):
        try:
            row = _read(receipt)
            if not isinstance(row, dict):
                raise ValueError("INVALID_RENDER_RECEIPT")
            outputs = row.get("rendered", [])
            if not isinstance(outputs, list) or any(not isinstance(output, dict) for output in outputs):
                raise ValueError("INVALID_RENDER_RECEIPT")
            if len(outputs) != 1 or outputs[0].get("kind") != "short":
                rejections["NOT_STANDALONE_SHORT"] += 1
                continue
            claimed = storage.output(f"reports/story_release/{outputs[0]['sha256']}.json")
            if claimed.is_file():
                rejections["ALREADY_CLAIMED"] += 1
                continue
            _, sha, source, _, proof = _release_artifacts(
                storage, receipt, soft_style=os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1",
                allow_low_risk=os.environ.get("SA_BOT_KLIPPINGSA_LOW_RISK_FALLBACK") == "1")
        except (OSError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError) as exc:
            rejections[_failure_code(exc)] += 1
            continue
        ready[sha] = {"job_id": sha, "kind": "short", "reserve": True,
                      "receipt_path": str(receipt), "source_url": source["original_url"],
                      "review_basis": proof.get("review_basis", "AUDIOVISUAL_REVIEW")}
    target = RESERVE_TARGET["short"]
    return {"status": "BANK_READY" if len(ready) >= target else "BANK_BELOW_TARGET",
            "approved_shorts": len(ready), "target": target, "packages": list(ready.values()),
            "rejection_counts": dict(sorted(rejections.items()))}


def publish_reviewed_short(root, receipt_path, *, title=None, explicit_release=False, story_context=None, publish_at=None):
    """Use the same private uploader and quota ledger as the native controller."""
    storage = Storage(root)
    if any(os.environ.get(key) == "1" for key in LOCKS):
        return {"status": "LIVE_EXECUTION_LOCKED"}
    from operator_controls import read as controls_for
    controls = controls_for(storage.root)
    if controls["paused"] or not controls["channels"].get("klippingsa"):
        return {"status": "PAUSED_BY_OPERATOR"}
    if controls["auto_publish"] is not True and explicit_release is not True:
        return {"status": "AUTOMATIC_PUBLICATION_PAUSED"}
    authorization = authorize_klippingsa(storage.root, operation="public_promote", format_type="short")
    authorize_klippingsa(storage.root, operation="private_upload", format_type="short")
    expected = authorization["youtube_channel_id"]
    from public_publication import SCOPE, _publication_policy
    policy = _publication_policy(storage.root, klippingsa_dossier="reviewed_source_short")
    if policy.get("owner_authorized_public") is not True or policy.get("channels") != {"klippingsa": expected}:
        return {"status": "PUBLICATION_DISABLED"}
    channel = _read(storage.root / "config/autonomous_production.json")["channels"]["klippingsa"]
    if channel.get("enabled") is not True or "short" not in channel.get("formats", []):
        return {"status": "CHANNEL_FORMAT_NOT_ENABLED"}
    try:
        media, sha, source, clip, rights = _release_artifacts(
            storage, receipt_path, allow_low_risk=os.environ.get("SA_BOT_KLIPPINGSA_LOW_RISK_FALLBACK") == "1",
            soft_style=os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") == "1")
    except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
        return {"status": "SHORT_RELEASE_HELD", "reason": _failure_code(exc)}
    journal = storage.output(f"reports/story_release/{sha}.json")
    record = _read(journal) if journal.is_file() else {}
    from klippingsa_published_history import PublishedHistory

    source_offset = float(source.get("source_time_offset") or 0)
    source_window = (source_offset + float(clip["source_start"]), source_offset + float(clip["source_end"]))
    source_key = source["original_url"]
    history = PublishedHistory(storage.output("reports/published_history.sqlite3"))
    if not record.get("video_id") and history.overlapping_video(source_key, *source_window):
        return {"status": "SHORT_RELEASE_HELD", "reason": "PUBLISHED_SOURCE_WINDOW_OVERLAP"}
    hold = storage.input(receipt_path).parent / "HOLD"
    if hold.exists() and not record.get("scheduled_publish_at"):
        return {"status": "SHORT_RELEASE_HELD", "reason": "RUN_HOLD_FLAG"}
    scheduled = record.get("scheduled_publish_at")
    if scheduled is None and publish_at is not None:
        if (not isinstance(publish_at, datetime) or publish_at.utcoffset() is None
                or publish_at <= datetime.now(timezone.utc) + timedelta(minutes=1)):
            return {"status": "SHORT_RELEASE_HELD", "reason": "PUBLISH_SLOT_NOT_IN_FUTURE"}
        scheduled = publish_at.astimezone(timezone.utc).isoformat(timespec="seconds")
    token = storage.root / "config/oauth/klippingsa/token.local.json"
    if SCOPE not in _read(token).get("scopes", []):
        return {"status": "NEEDS_PUBLICATION_OAUTH"}
    from sources.youtube_intake import service
    from upload import upload, verify_uploaded_private

    yt, identity = service(storage.root, channel="klippingsa")
    quota = YouTubeQuotaLedger(storage.root / "work/research/youtube_quota.sqlite3", identity["project_id"])
    verify_destination(yt, expected, quota_ledger=quota)
    video_id = record.get("video_id")
    if not video_id:
        caption = clip["evidence_attribution"]
        approved_title = str(title or f"{caption} | KlippingSA").strip()[:100]
        video_id = upload(yt, media, approved_title,
                          f"Source: {caption}\n{source['original_url']}\n\nKlippingSA #Shorts", ["KlippingSA"],
                          intended_channel_id=expected, quota_ledger=quota,
                          durable_job={"root": storage.root, "job_id": "klippingsa-short-" + sha,
                                       "channel": "klippingsa", "format": "short"})
        verify_uploaded_private(yt, video_id, expected, quota)
        record = {"status": "VERIFIED_PRIVATE", "video_id": video_id, "channel_id": expected,
                  "media_sha256": sha, "rights_basis": rights["allowed_use"]}
        if rights.get("review_basis"):
            record.update(review_basis=rights["review_basis"], clearance_sha256=rights["clearance_sha256"])
        write_checkpoint(journal, record)
    if record.get("channel_id") != expected or record.get("media_sha256") != sha:
        raise ValueError("SHORT_RELEASE_JOURNAL_SCOPE_MISMATCH")

    def status():
        quota.reserve("videos.list", channel_id=expected)
        rows = yt.videos().list(part="snippet,status", id=video_id).execute().get("items", [])
        if len(rows) != 1 or rows[0].get("id") != video_id or rows[0]["snippet"]["channelId"] != expected:
            raise ValueError("SHORT_LIVE_VIDEO_DESTINATION_MISMATCH")
        return rows[0]["status"]

    before = status()
    if before["privacyStatus"] != "public":
        if record["status"] in {"VERIFIED_PUBLIC", "PUBLICATION_INTENT_RECONCILE"}:
            return {**record, "status": "PUBLICATION_REQUIRES_RECONCILIATION"}
        if scheduled and before["privacyStatus"] == "private":
            current = {k: v for k, v in before.items()
                       if k in {"license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"}}
            if hold.exists():
                if before.get("publishAt"):
                    quota.reserve("videos.update", channel_id=expected)
                    yt.videos().update(part="status", body={"id": video_id,
                        "status": {**current, "privacyStatus": "private"}}).execute()
                    after = status()
                    if after["privacyStatus"] != "private" or after.get("publishAt"):
                        return {**record, "status": "PUBLICATION_REQUIRES_RECONCILIATION"}
                held = {**record, "status": "SCHEDULE_HELD", "scheduled_publish_at": scheduled}
                write_checkpoint(journal, held)
                return held
            if before.get("publishAt") or record.get("status") in {"SCHEDULE_INTENT_RECONCILE", "SCHEDULED_PRIVATE"}:
                observed = before.get("publishAt")
                if observed and datetime.fromisoformat(observed.replace("Z", "+00:00")) == datetime.fromisoformat(scheduled):
                    confirmed = {**record, "status": "SCHEDULED_PRIVATE", "scheduled_publish_at": scheduled}
                    write_checkpoint(journal, confirmed)
                    return confirmed
                return {**record, "status": "PUBLICATION_REQUIRES_RECONCILIATION"}
            if before.get("uploadStatus") == "processed":
                if datetime.fromisoformat(scheduled) <= datetime.now(timezone.utc) + timedelta(minutes=1):
                    return {**record, "status": "PUBLISH_SLOT_NOT_IN_FUTURE"}
                quota.reserve("videos.update", channel_id=expected)
                intent = {**record, "status": "SCHEDULE_INTENT_RECONCILE", "scheduled_publish_at": scheduled}
                write_checkpoint(journal, intent)
                yt.videos().update(part="status", body={"id": video_id, "status": {
                    **current, "privacyStatus": "private", "publishAt": scheduled}}).execute()
                observed = status().get("publishAt")
                if observed and datetime.fromisoformat(observed.replace("Z", "+00:00")) == datetime.fromisoformat(scheduled):
                    confirmed = {**intent, "status": "SCHEDULED_PRIVATE"}
                    write_checkpoint(journal, confirmed)
                    return confirmed
                return {**intent, "status": "PUBLICATION_REQUIRES_RECONCILIATION"}
            if before.get("uploadStatus") not in {"failed", "rejected", "deleted"}:
                waiting = {**record, "scheduled_publish_at": scheduled}
                write_checkpoint(journal, waiting)
                return {**waiting, "status": "WAITING_FOR_YOUTUBE_PROCESSING"}
        if before.get("publishAt"):
            return {**record, "status": "OWNER_VISIBILITY_CHANGE_HELD"}
        if hold.exists():
            return {**record, "status": "SHORT_RELEASE_HELD", "reason": "RUN_HOLD_FLAG"}
        if before.get("uploadStatus") in {"failed", "rejected", "deleted"}:
            return {**record, "status": "YOUTUBE_PROCESSING_FAILED", "upload_status": before["uploadStatus"]}
        if before.get("uploadStatus") != "processed":
            return {**record, "status": "WAITING_FOR_YOUTUBE_PROCESSING"}
        if before["privacyStatus"] != "private":
            return {**record, "status": "OWNER_VISIBILITY_CHANGE_HELD"}
        quota.reserve("videos.update", channel_id=expected)
        write_checkpoint(journal, {**record, "status": "PUBLICATION_INTENT_RECONCILE"})
        current = {k: v for k, v in before.items()
                   if k in {"license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"}}
        yt.videos().update(part="status", body={"id": video_id, "status": {**current, "privacyStatus": "public"}}).execute()
    if status()["privacyStatus"] != "public":
        return {**record, "status": "PUBLICATION_REQUIRES_RECONCILIATION"}
    result = {**record, "status": "VERIFIED_PUBLIC", "url": f"https://www.youtube.com/watch?v={video_id}",
              "source_url": source["original_url"], "source_id": source["source_id"], "source_window": list(source_window),
              "public_at": record.get("public_at") or datetime.now(ZoneInfo("Africa/Johannesburg")).isoformat(),
              "authorization_sha256": authorization["authorization_sha256"]}
    if story_context:
        result["story_anchor"] = story_context["search_anchor"]
        result["story_source_urls"] = sorted({row["source_url"] for row in story_context["timeline"]})
    write_checkpoint(journal, result)
    history.record_public(result, source_id=source_key, start=source_window[0], end=source_window[1])
    return result
