"""Persistent KlippingSA release slots. One writer owns a tick and its checkpoints."""
from collections import deque
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4


SAST = timezone(timedelta(hours=2), "SAST")
SLOTS = {"long": "long", "short_1": "short", "short_2": "short"}
RESERVE_TARGET = {"long": 2, "short": 5}
CHANNEL_ID = "UCJLbAuOveOzeMdN5Zq94SYg"
JOB_ID = re.compile(r"[0-9a-f]{64}")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
STAGE_LIMITS = {"discovery": 600, "acquisition": 900, "enrichment": 600, "assembly": 900, "review": 900}


def load_schedule(root):
    import yaml

    path = Path(root) / "config/schedule.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(data, dict) or data.get("timezone", "Africa/Johannesburg") != "Africa/Johannesburg":
        raise ValueError("KlippingSA schedule must use Africa/Johannesburg")
    cutoff = time.fromisoformat(data.get("bank_cutoff", "20:00"))
    if cutoff.tzinfo is not None:
        raise ValueError("Bank cutoff must be a SAST wall-clock time")
    limits = {**STAGE_LIMITS, **data.get("stage_seconds", {})}
    if set(limits) != set(STAGE_LIMITS) or any(type(limit) is not int or not 0 < limit <= STAGE_LIMITS[stage]
                                             for stage, limit in limits.items()):
        raise ValueError("Stage deadlines must be positive integers within the daily limits")
    return cutoff, limits


def remaining_timeout(deadline, cap):
    if deadline is None:
        return cap
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError("KlippingSA stage deadline expired")
    return min(cap, left)


def write_checkpoint(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".checkpoint-{uuid4().hex[:16]}.tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _receipt_day(receipt, slot):
    if not isinstance(receipt, dict) or (
        receipt.get("visibility") != "public"
        or receipt.get("channel_id") != CHANNEL_ID
        or receipt.get("job_id") != slot["job_id"]
        or receipt.get("kind") != slot["kind"]
        or not VIDEO_ID.fullmatch(str(receipt.get("video_id", "")))
    ):
        return None
    try:
        published = datetime.fromisoformat(receipt["public_at"])
        return published.astimezone(SAST).date().isoformat() if published.tzinfo is not None else None
    except (KeyError, ValueError, TypeError):
        return None


def tick(state_path, *, discover, render, lookup, publish=None, now=None,
         cutoff=time(20), checkpoint=lambda: None):
    """Advance today's jobs; after a publish attempt only reconcile that exact job."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Daily slot clock requires a timezone")
    today = current.astimezone(SAST)
    date = today.date().isoformat()
    state_path = Path(state_path)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"days": {}}
    if today.time() < time(12):
        return {"status": "WAITING_FOR_NOON", "date": date}

    def save():
        write_checkpoint(state_path, state)
        checkpoint()

    slots = state["days"].setdefault(
        date, {name: {"kind": kind, "state": "open", "date": date} for name, kind in SLOTS.items()}
    )
    previous = [(name, slot) for key, day in state["days"].items() if key < date
                for name, slot in day.items() if slot["state"] == "publishing"]
    blocked = set()
    for name, slot in previous:
        receipt = lookup(slot["job_id"])
        public_day = _receipt_day(receipt, slot)
        if public_day and slot["date"] <= public_day <= date:
            slot.update(state="public", receipt=receipt)
            if public_day == date and slots[name]["state"] == "open":
                slots[name].update(state="public", job_id=slot["job_id"], receipt=receipt)
            save()
        else:
            blocked.add(name)

    if all(slot["state"] == "public" for slot in slots.values()):
        return {"status": "DAY_COMPLETE", "date": date, "slots": slots, "minimum_short_public": True}

    candidates = None
    reserve_count = None

    def available():
        used = {entry["job_id"] for day in state["days"].values() for entry in day.values()
                if "job_id" in entry and (entry["state"] in {"publishing", "public"} or day is slots)}
        used.update(state.get("rejected", {}))
        return [job for job in discover() if isinstance(job, dict) and
                JOB_ID.fullmatch(str(job.get("job_id", ""))) and job.get("kind") in RESERVE_TARGET
                and job["job_id"] not in used]

    pending_slots = deque((name, 0) for name in slots)
    while pending_slots:
        name, failed_this_tick = pending_slots.popleft()
        slot = slots[name]
        if name in blocked:
            continue
        at_cutoff = today.time() >= cutoff
        replaceable = slot["state"] == "claimed" or (
            slot["state"] == "ready" and slot["render"].get("status") != "QA_PASSED"
        )
        if slot["state"] == "open" or (at_cutoff and replaceable and not slot.get("reserve")):
            if candidates is None:
                candidates = available()
                reserve_count = {kind: sum(job["kind"] == kind and job.get("reserve") is True
                                           for job in candidates) for kind in RESERVE_TARGET}
            # At the cutoff prefer already verified reserve masters.
            other_short_covers_minimum = any(
                other is not slot and other["kind"] == "short" and
                (other["state"] in {"publishing", "public"} or
                 (other["state"] == "ready" and other["render"].get("status") == "QA_PASSED"))
                for other in slots.values()
            )
            pool = [job for job in candidates if job["kind"] == slot["kind"]
                    and (at_cutoff or job.get("reserve") is not True)
                    and not (job.get("reserve") is True and slot["kind"] == "short" and other_short_covers_minimum)
                    and (slot["state"] == "open" or job.get("reserve") is True)]
            if pool:
                candidate = min(pool, key=lambda job: job.get("reserve") is not True)
                if replaceable:
                    slot.setdefault("fallbacks", []).append({
                        "job_id": slot["job_id"], "reason": "BANK_CUTOFF",
                        "previous_reason": slot.get("last_failure") or "PACKAGE_NOT_RELEASE_READY",
                    })
                    slot.pop("render", None)
                candidates = [job for job in candidates if job["job_id"] != candidate["job_id"]]
                slot.update(state="claimed", job_id=candidate["job_id"], reserve=candidate.get("reserve") is True,
                            tier="T4_BANK" if candidate.get("reserve") is True else candidate.get("tier", "FRESH"))
                save()
            elif slot["state"] == "open":
                continue
        if slot["state"] == "claimed":
            result = render(slot["job_id"], slot["kind"])
            if result["status"] == "FAILED_FINAL":
                job_id = slot.pop("job_id")
                state.setdefault("rejected", {})[job_id] = result.get("reason")
                slot.setdefault("fallbacks", []).append({
                    "job_id": job_id, "reason": "BANK_PACKAGE_FAILED" if slot.get("reserve") else "CANDIDATE_FAILED_FINAL",
                    "previous_reason": result.get("reason"),
                })
                slot.update(state="open", last_failure=result.get("reason"))
                save()
                if failed_this_tick < 2:
                    pending_slots.appendleft((name, failed_this_tick + 1))
                continue
            if result["status"] not in {"QA_PASSED", "REVIEW_READY"}:
                if result.get("reason"):
                    slot["last_failure"] = result["reason"]
                    save()
                continue
            slot.update(state="ready", render=result)
            save()
        if slot["state"] == "ready" and slot["render"]["status"] == "QA_PASSED" and publish is not None:
            # Store the intent before handing off to the uploader. Never issue
            # another upload following an ambiguous failure or process loss.
            slot["state"] = "publishing"
            save()
            try:
                publish(slot["job_id"], slot["kind"], slot["render"])
            except OSError as exc:
                slot["publish_error"] = type(exc).__name__
                save()
        if slot["state"] == "publishing":
            receipt = lookup(slot["job_id"])
            if _receipt_day(receipt, slot) == date:
                slot.update(state="public", receipt=receipt)
                save()
    status = "DAY_COMPLETE" if all(slot["state"] == "public" for slot in slots.values()) else "SLOTS_PENDING"
    return {"status": status, "date": date, "slots": slots,
            "minimum_short_public": any(slot["kind"] == "short" and slot["state"] == "public" for slot in slots.values()),
            "awaiting_previous_readback": sorted(blocked), "reserve_available": reserve_count,
            "reserve_target": RESERVE_TARGET}
