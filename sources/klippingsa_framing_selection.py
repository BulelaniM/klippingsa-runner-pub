"""Bounded framing preflight over research-ranked, sentence-safe passages."""
import hashlib
import json
import os
import subprocess

from newsroom.common import digest, write_json


class _TimedWordEdges(list):
    """Keep the planner's historical edge-list API and carry full timing identity."""
    def __init__(self, edges, timing_sha256):
        super().__init__(edges)
        self.timing_sha256 = timing_sha256


def select_framed_choices(choices, storage, transcript_rows, planner, *, limit=4, require_companion=False):
    selected, plans, attempts, tested = [], {}, [], []
    for choice in choices:
        _, source, start, end, _ = choice
        key = (source["media_sha256"], start, end)
        if key in plans:
            continue
        # Test materially different passages instead of four near-identical trims.
        if any(sha == key[0] and abs(a - start) < 8 and abs(b - end) < 8 for sha, a, b in tested):
            continue
        if len(tested) >= limit:
            break
        tested.append(key)
        payload = json.loads(storage.input(source["transcript_path"]).read_text(encoding="utf-8"))
        rows = transcript_rows(payload)
        timing = [[float(w["start"]), float(w["end"])] for w in rows
                  if start <= float(w["start"]) <= float(w["end"]) <= end]
        timing_sha = hashlib.sha256(json.dumps(timing, separators=(",", ":")).encode()).hexdigest()
        edges = _TimedWordEdges([row[1] for row in timing], timing_sha)
        proof = storage.output("research/story_trace/framing_candidates/" + digest(list(key))[:24] + ".json")
        failure = None
        reused_observations = False
        plan = None
        if proof.is_file() and os.environ.get("SA_BOT_KLIPPINGSA_ACTIVE_SPEAKER_FRAMING") != "1":
            from .klippingsa_source_fit_preview import plan_preview
            plan = plan_preview(storage.input(source["path"]), start, end, key[0], proof)
            reused_observations = plan is not None
        if plan is None:
            try:
                plan = planner(storage.input(source["path"]), start, end, edges, key[0], proof, scene_aware=True)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                plan = None
                failure = type(exc).__name__
                write_json(proof, {"status": "HOLD", "source_sha256": key[0], "reason": failure})
        if plan is None and failure is None:
            from .klippingsa_source_fit_preview import plan_preview
            plan = plan_preview(storage.input(source["path"]), start, end, key[0], proof)
        attempts.append({"source_sha256": key[0], "start": start, "end": end,
                         "status": "PREVIEW_ONLY" if plan and plan.get("av_hold") else "PASS" if plan else "HOLD", "receipt": str(proof),
                         "reused_observations_for_preview": reused_observations,
                         **({"failure": failure} if failure else {})})
        if plan:
            selected.append(choice)
            plans[key] = plan
            if not require_companion or any(
                    other[1]["media_sha256"] == source["media_sha256"]
                    and (0 <= start - other[3] <= 12 or 0 <= other[2] - end <= 12)
                    for other in selected[:-1]):
                break
    report = storage.output("research/story_trace/framing_candidates/" + digest(tested)[:24] + ".selection.json")
    companion_found = any(a[1]["media_sha256"] == b[1]["media_sha256"]
                          and (0 <= a[2] - b[3] <= 12 or 0 <= b[2] - a[3] <= 12)
                          for index, a in enumerate(selected) for b in selected[index + 1:])
    complete = bool(selected) and (not require_companion or companion_found)
    write_json(report, {"attempts": attempts, "limit": limit, "manual_coordinates": False,
                        "companion_required": require_companion,
                        "companion_found": companion_found,
                        "status": "PASS" if complete else "HOLD"})
    return selected, plans, report
