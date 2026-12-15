"""KlippingSA's daily review batch and companion Short selection."""
from copy import deepcopy
from bisect import bisect_left
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path


def _contained(short, clip):
    return (
        short["source_id"] == clip["source_id"]
        and short["source_start"] >= clip["source_start"] - .002
        and short["source_end"] <= clip["source_end"] + .002
        and bool(set(short["evidence_ids"]) & set(clip["evidence_ids"]))
    )


def _non_overlapping_pair(candidates):
    by_start = sorted(candidates, key=lambda row: row[1])
    starts = [row[1] for row in by_start]
    best_from = list(by_start)
    for i in range(len(best_from) - 2, -1, -1):
        best_from[i] = min(best_from[i], best_from[i + 1])
    pairs = []
    for first in by_start:
        next_index = bisect_left(starts, first[2])
        if next_index < len(starts):
            second = best_from[next_index]
            pairs.append((first[0] + second[0], first, second))
    return list(min(pairs)[1:]) if pairs else []


def companion_shorts(manifest, rows_by_source, *, allow_shared_parent=False, duration_window=None):
    """Keep a reviewed Short if it belongs to the long cut, then take another beat."""
    from cut_scorer import sentence_completeness

    long_project = next(p for p in manifest["projects"] if p["kind"] == "long")
    clips = [s for s in long_project["segments"] if not s.get("narration_path")]
    shorts = []
    used = set()
    lower, upper = duration_window or ((12, 55) if allow_shared_parent else (0, 35))
    target = (lower + upper) / 2 if duration_window else (28 if allow_shared_parent else 18)
    def separate_passage(source_id, start, end):
        return all(
            prior["source_id"] != source_id or end <= prior["source_start"] or start >= prior["source_end"]
            for project in shorts for prior in project["segments"]
        )

    for project in manifest["projects"]:
        if project["kind"] != "short" or len(project["segments"]) != 1:
            continue
        clip = project["segments"][0]
        if duration_window and not lower <= clip["source_end"] - clip["source_start"] <= upper:
            continue
        parent = next((s for s in clips if _contained(clip, s)), None)
        if parent and (separate_passage(clip["source_id"], clip["source_start"], clip["source_end"])
                       if allow_shared_parent else parent["id"] not in used):
            shorts.append(project)
            used.add(parent["id"])
        if len(shorts) == 2:
            return [long_project, *shorts]

    # Prefer the opposing account and follow-up, so the two Shorts serve different beats.
    priorities = {"escalation": 0, "resolution": 1, "receipt": 2, "context": 3, "hook": 4}
    for parent in sorted(clips, key=lambda s: priorities.get(s["beat_type"], 5)):
        if parent["id"] in used and not allow_shared_parent:
            continue
        words = [w for w in rows_by_source[parent["source_id"]]
                 if w["start"] >= parent["source_start"] - .002
                 and w["end"] <= parent["source_end"] + .002]
        candidates = []
        for first, word in enumerate(words):
            if first and not words[first-1]["word"].strip().endswith((".", "?", "!")):
                continue
            for last in range(first, len(words)):
                length = words[last]["end"] - word["start"]
                if length > upper:
                    break
                if length <= 0 or length < lower or not words[last]["word"].strip().endswith((".", "?", "!")):
                    continue
                quote = " ".join(w["word"].strip() for w in words[first:last+1])
                if sentence_completeness(quote)[0] and (not allow_shared_parent or
                                                        separate_passage(parent["source_id"], word["start"], words[last]["end"])):
                    candidates.append((abs(length - target),
                                       word["start"], words[last]["end"], quote))
        if not candidates:
            continue
        windows = (_non_overlapping_pair(candidates) if allow_shared_parent and len(clips) == 1 and not shorts
                   else sorted(candidates))
        for _, start, end, quote in windows:
            clip = deepcopy(parent)
            evidence_quote = quote
            if duration_window:
                from sources.klippingsa_trace_short import _evidence_quote
                from sources.klippingsa_trending import topic_tokens

                evidence_quote = _evidence_quote(words, start, end, topic_tokens(parent.get("evidence_quote", "")))
                if not evidence_quote:
                    continue
            for key in ("visual_layout", "suppress_display_label", "cut_diagnostics", "cut_words",
                        "reviewed_camera_plan", "audio_edge_receipt", "render_source_start",
                        "render_source_end", "render_duration_seconds"):
                clip.pop(key, None)
            clip.update(source_start=start, source_end=end, sentence_start=start,
                        sentence_end=end, text=quote, evidence_quote=evidence_quote)
            if allow_shared_parent and not separate_passage(clip["source_id"], start, end):
                continue
            shorts.append({"kind": "short", "channel": "klippingsa", "segments": [clip],
                           "parent_story_id": manifest["topic_id"], "story_spine": long_project["story_spine"],
                           "parent_evidence_ids": clip["evidence_ids"]})
            used.add(parent["id"])
            if len(shorts) == 2:
                return [long_project, *shorts]
            if not allow_shared_parent:
                break
    raise ValueError("Two distinct, sentence-aligned passages are required from the long edit")


def run_daily(root, storage, runner):
    """Take the next topic profile from D: and record one completed batch per SAST day."""
    from msvcrt import locking, LK_NBLCK

    folder = storage.output("reports/klippingsa_daily")
    folder.mkdir(parents=True, exist_ok=True)
    queue = storage.output("profiles/daily_queue")
    queue.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone(timedelta(hours=2))).date().isoformat()
    receipt = folder / (today + ".json")
    with (folder / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            locking(lock.fileno(), LK_NBLCK, 1)
        except OSError:
            return {"status": "BUSY", "channel": "klippingsa"}
        if receipt.is_file():
            return json.loads(receipt.read_text(encoding="utf-8"))
        used = {json.loads(p.read_text(encoding="utf-8"))["queue_id"]
                for p in folder.glob("????-??-??.json")}
        attempts = []
        for path in sorted(queue.glob("*.json")):
            if path.stem in used:
                continue
            try:
                cfg = json.loads(storage.input(path).read_text(encoding="utf-8-sig"))
                if cfg.get("channel") != "klippingsa":
                    continue
                cfg.update(enabled=True, shorts_per_topic=2, minimum_long_seconds=None,
                           drama_clip_led=True, publish_enabled=False, upload_enabled=False,
                           require_hd_sources=True)
                if os.environ.get("SA_BOT_KLIPPINGSA_AUDIO_DIPS") == "1":
                    cfg["source_dialogue_audio_dips"] = True
                if os.environ.get("SA_BOT_KLIPPINGSA_COLD_OPEN") == "1":
                    cfg["source_dialogue_cold_open"] = True
                result = runner(root, config=cfg)
            except (OSError, ValueError, RuntimeError) as exc:
                attempts.append({"queue_id": path.stem, "status": "HOLD", "issues": [str(exc)]})
                continue
            result["queue_id"] = path.stem
            kinds = sorted(m["kind"] for m in result.get("rendered", []))
            if kinds == ["long", "short", "short"]:
                temporary = receipt.with_suffix(".tmp")
                temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
                temporary.replace(receipt)
                return result
            attempts.append(result)
        if attempts:
            return {"status": "HOLD", "channel": "klippingsa", "attempts": attempts}
        return {"status": "WAITING_FOR_TOPIC", "channel": "klippingsa", "queue": str(queue)}


def stage_cutoff_bank(root, *, now=None):
    """Record the exact approved reserve Short available at the 20:00 SAST cutoff."""
    from klippingsa_daily_slots import CHANNEL_ID, JOB_ID, SAST, VIDEO_ID, load_schedule, write_checkpoint
    from klippingsa_short_release import approved_short_bank
    from klippingsa_story_paths import Storage

    current = now or datetime.now(SAST)
    if current.tzinfo is None:
        raise ValueError("Bank cutoff clock requires a timezone")
    current = current.astimezone(SAST)
    day = current.date().isoformat()
    cutoff, _ = load_schedule(root)
    if current.time() < cutoff:
        return {"status": "WAITING_FOR_BANK_CUTOFF", "date": day}
    storage = Storage(root)
    path = storage.output(f"reports/klippingsa_daily/bank-{day}.json")
    pending = []
    invalid_journals = []
    published_today = False
    for journal in sorted(storage.output("reports/story_release").glob("*.json")):
        if not JOB_ID.fullmatch(journal.stem):
            continue
        try:
            row = json.loads(journal.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            invalid_journals.append(str(journal))
            continue
        if (not isinstance(row, dict) or row.get("channel_id") != CHANNEL_ID or row.get("media_sha256") != journal.stem
                or not VIDEO_ID.fullmatch(str(row.get("video_id", "")))):
            continue
        if row.get("status") == "VERIFIED_PUBLIC":
            try:
                public_at = datetime.fromisoformat(row.get("public_at", ""))
                if public_at.tzinfo is not None and public_at.astimezone(SAST).date().isoformat() == day:
                    published_today = True
            except (TypeError, ValueError):
                continue
        elif row.get("status") in {"VERIFIED_PRIVATE", "PUBLICATION_INTENT_RECONCILE",
                                    "SCHEDULE_INTENT_RECONCILE", "SCHEDULED_PRIVATE"}:
            try:
                last_updated = datetime.fromtimestamp(journal.stat().st_mtime, SAST)
            except OSError:
                invalid_journals.append(str(journal))
                continue
            if last_updated.date() == current.date():
                pending.append({"video_id": row["video_id"], "journal_path": str(journal), "status": row["status"]})
    result = {"date": day, "channel": "klippingsa", "tier": "T4_BANK", "upload_enabled": False}
    if invalid_journals:
        result["unreadable_journals"] = invalid_journals
    if published_today:
        result["status"] = "DAILY_SHORT_ALREADY_PUBLIC"
    elif pending:
        result.update(status="DAILY_SHORT_RECONCILIATION_REQUIRED", pending=pending)
    else:
        bank = approved_short_bank(root)
        result["reserve_available"] = bank["approved_shorts"]
        result["rejection_counts"] = bank.get("rejection_counts", {})
        selected = bank["packages"][0] if bank["packages"] else None
        result.update(status="BANK_PACKAGE_READY" if selected else "BANK_EMPTY", package=selected)
        if selected:
            result["judge"] = {"status": "PASS", "basis": selected["review_basis"]}
    write_checkpoint(path, result)
    return result


def run_fresh_with_receipt(root, *, discover, execute, now=None):
    """Persist each fresh run and its discovery checkpoint on channel storage."""
    import subprocess
    from time import monotonic
    from uuid import uuid4

    from klippingsa_daily_slots import SAST, write_checkpoint
    from klippingsa_run_metrics import review_metrics
    from klippingsa_story_paths import Storage

    started_at = now or datetime.now(SAST)
    if started_at.tzinfo is None:
        raise ValueError("Fresh run clock requires a timezone")
    started_at = started_at.astimezone(SAST)
    day = started_at.date().isoformat()
    run_id = f"{started_at:%H%M%S}-{uuid4().hex[:10]}"
    storage = Storage(root)
    daily = storage.output(f"runs/{day}")
    path = daily / run_id / "receipt.json"
    receipt = {"channel": "klippingsa", "date": day, "run_id": run_id,
               "started_at": started_at.isoformat(), "status": "DISCOVERING", "stage_timings_sec": {}}
    write_checkpoint(path, receipt)
    discovery = {}
    stage = "discovery"
    start = monotonic()
    try:
        discovery = discover()
        observed = discovery.get("stage_timings_sec") or {}
        receipt["stage_timings_sec"].update(observed or {stage: round(monotonic() - start, 3)})
        receipt.update(status="EVALUATING_CANDIDATES", discovery_status=discovery.get("status"),
                       candidates_discovered=len(discovery.get("candidate_pool") or []),
                       comparisons=discovery.get("comparisons", []), comparison_path=discovery.get("comparison_path"))
        write_checkpoint(path, receipt)
        stage = "candidate_execution"
        start = monotonic()
        result = execute(discovery)
    except (ImportError, OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result = {"status": "FRESH_RUN_FAILED", "failure_stage": stage, "failure_type": type(exc).__name__}
    if stage not in receipt["stage_timings_sec"]:
        receipt["stage_timings_sec"][stage] = round(monotonic() - start, 3)
    attempts = result.get("topic_attempts", [])
    downgrade_reasons = []
    polish_tickets = []
    for attempt in attempts:
        review = attempt.get("short_review") or {}
        polish_tickets.extend(review.get("soft_tickets_logged") or [])
        if attempt.get("title") == result.get("selected_topic"):
            continue
        codes = [finding["code"] for finding in review.get("findings", []) if finding.get("code")]
        reason = ((attempt.get("publication") or {}).get("reason") or review.get("deterministic_fallback")
                  or review.get("reason") or review.get("status"))
        if codes or reason:
            downgrade_reasons.append({"candidate": attempt.get("title"), "findings": codes, "reason": reason})
    receipt.update(status=result["status"], candidates_discovered=len(discovery.get("candidate_pool") or []),
                   candidates_built=attempts, winning_candidate=result.get("selected_topic"),
                   downgrade_reasons=downgrade_reasons, soft_tickets_logged=polish_tickets)
    receipt.update(review_metrics(storage, attempts, result.get("publication")))
    for key in ("failure_stage", "failure_type", "publication", "rendered", "tier_used"):
        if key in result:
            receipt[key] = result[key]
    write_checkpoint(path, receipt)
    write_checkpoint(daily / "receipt.json", receipt)
    return {**result, "daily_run_receipt": str(path)}
