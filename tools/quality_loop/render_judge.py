#!/usr/bin/env python3
"""DEV-only 10s render validation, evidence packaging, independent judgment and best promotion.

Do not call this a complete visual-quality proof: motion and caption measurements must
be supplied by the native pipeline with SHA-256 binding. Gemini calls are opt-in.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib import request, error

DIMENSIONS = (
    "motion", "cards", "story_flow", "audio", "captions", "visual_variety", "contextual_broll"
)
ROOT_NAME = "sa_viral_bot_dev_planv2_gate_20261014_172223"
BRANCH = "qwen-runpod-dev"
PROJECT = "quality_loop"


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(argv: list[str], *, timeout: int = 180, allow_fail: bool = False):
    proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode and not allow_fail:
        raise RuntimeError(f"COMMAND_FAILED={argv[0]} exit={proc.returncode} stderr={proc.stderr[-700:]}")
    return proc


def git(root: Path, *args: str):
    return run(["git", "-C", str(root), *args]).stdout.strip()


def subpath(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath((os.path.normcase(str(path.resolve())),
                                   os.path.normcase(str(root.resolve())))) == os.path.normcase(str(root.resolve()))
    except ValueError:
        return False


def verify_root(root: Path):
    if root.name != ROOT_NAME or not root.is_dir():
        raise RuntimeError("DEV_ROOT_MISMATCH")
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise RuntimeError("GIT_ROOT_MISMATCH")
    if git(root, "branch", "--show-current") != BRANCH:
        raise RuntimeError("WRONG_BRANCH")
    if run(["git", "-C", str(root), "merge-base", "--is-ancestor", "9ec922e", "HEAD"], allow_fail=True).returncode:
        raise RuntimeError("BASELINE_ANCESTRY_MISSING")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("TRACKED_TREE_NOT_CLEAN")
    for executable in ("ffmpeg", "ffprobe", "git"):
        if not shutil.which(executable):
            raise RuntimeError("MISSING_EXECUTABLE=" + executable)


def safe_input(root: Path, file: Path):
    file = file.resolve(strict=True)
    if not subpath(file, root / "work") or file.suffix.lower() != ".mp4" or not file.is_file():
        raise RuntimeError("INVALID_DEV_WORK_MP4=" + str(file))
    return file


def probe(file: Path):
    p = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(file)])
    doc = json.loads(p.stdout)
    vids = [s for s in doc.get("streams", []) if s.get("codec_type") == "video"]
    auds = [s for s in doc.get("streams", []) if s.get("codec_type") == "audio"]
    if len(vids) != 1 or len(auds) < 1:
        raise RuntimeError("REQUIRED_VIDEO_AUDIO_STREAMS_MISSING")
    duration = float(doc["format"]["duration"])
    if duration < 9.8:
        raise RuntimeError(f"SOURCE_TOO_SHORT_FOR_10S={duration:.2f}")
    return {"duration": duration, "width": vids[0].get("width"), "height": vids[0].get("height"),
            "video_codec": vids[0].get("codec_name"), "audio_codec": auds[0].get("codec_name")}


def trim_ten_seconds(source: Path, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Re-encode both candidates identically to keep comparisons meaningful.
    run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
         "-i", str(source), "-t", "10", "-map", "0:v:0", "-map", "0:a:0",
         "-c:v", "libx264", "-preset", "fast", "-crf", "18",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
         "-movflags", "+faststart", str(dest)], timeout=200)
    p = probe(dest)
    if not (9.6 <= p["duration"] <= 10.5):
        raise RuntimeError("PREVIEW_DURATION_INVALID")
    return p


def make_sheet(video: Path, dest: Path):
    run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
         "-i", str(video), "-vf", "fps=1/2,scale=320:-2,tile=5x1:padding=4",
         "-frames:v", "1", str(dest)], timeout=90)
    if not dest.exists() or dest.stat().st_size < 100:
        raise RuntimeError("CONTACT_SHEET_MISSING")


def extract_loudness(video: Path):
    p = run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(video),
             "-vn", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
             "-f", "null", "-"], timeout=120)
    blocks = re.findall(r"\{\s*\"input_i\".*?\}", p.stderr, re.S)
    if not blocks:
        raise RuntimeError("LOUDNESS_PARSE_FAILED")
    dat = json.loads(blocks[-1])
    return {"integrated_lufs": float(dat["input_i"]), "true_peak_dbtp": float(dat["input_tp"])}


def detect_faults(video: Path):
    p = run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(video),
             "-vf", "blackdetect=d=0.25:pix_th=0.10,freezedetect=n=-45dB:d=1.0",
             "-an", "-f", "null", "-"], timeout=150)
    return {"black_events": len(re.findall(r"black_start:", p.stderr)),
            "freeze_events": len(re.findall(r"freeze_start:", p.stderr))}


def scene_cuts(video: Path):
    # FFmpeg's scene-score heuristic, not a claim of story-quality validation.
    p = run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(video),
             "-vf", r"select=gt(scene\,0.30),showinfo", "-an", "-f", "null", "-"], timeout=150)
    return len(re.findall(r"\bn:\s*\d+\s+pts:", p.stderr))


def load_evidence(path: Path | None, clip_hash: str):
    if path is None:
        return None, ["MOTION_AND_CAPTION_EVIDENCE_NOT_SUPPLIED"]
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("render_sha256", "").lower() != clip_hash:
        return None, ["EVIDENCE_SHA256_DOES_NOT_MATCH_RENDER"]
    if not isinstance(data.get("motion_jitter_px"), (float, int)) or not isinstance(data.get("caption_overflow_frames"), int) or not isinstance(data.get("midword_audio_cuts"), int):
        return None, ["MOTION_CAPTION_EVIDENCE_INCOMPLETE"]
    return data, []


def assess(metrics: dict, evidence: dict | None):
    faults = []
    if not (-15.0 <= metrics["integrated_lufs"] <= -13.0):
        faults.append("LOUDNESS_OUTSIDE_-14_PLUS_MINUS_1")
    if metrics["true_peak_dbtp"] > -1.5:
        faults.append("TRUE_PEAK_EXCEEDS_-1.5")
    if metrics["black_events"] or metrics["freeze_events"]:
        faults.append("BLACK_OR_FREEZE_EVENT")
    if metrics.get("scene_cuts", 0) > 3:
        faults.append("EXCESSIVE_SCENE_CUTS_FOR_10S")
    if evidence is None:
        faults.append("RENDER_BOUND_MOTION_CAPTION_EVIDENCE_UNVERIFIED")
    else:
        if evidence["motion_jitter_px"] > 0.08: faults.append("MOTION_JITTER_OVER_LIMIT")
        if evidence["caption_overflow_frames"] != 0: faults.append("CAPTION_OVERFLOW")
        if evidence["midword_audio_cuts"] != 0: faults.append("MIDWORD_CUT")
    return faults


def validate_judge(reply: dict, clip_hash: str):
    if str(reply.get("render_sha256", "")).lower() != clip_hash:
        raise ValueError("JUDGE_RENDER_HASH_MISMATCH")
    judge = str(reply.get("judge_model", "")).lower()
    if not judge or "qwen3.8" in judge:
        raise ValueError("JUDGE_NOT_INDEPENDENT")
    scores = reply.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(DIMENSIONS):
        raise ValueError("JUDGE_SCORE_DIMENSIONS_INVALID")
    values = {}
    for d in DIMENSIONS:
        item = scores[d]
        if not isinstance(item, dict) or type(item.get("score")) is not int or not 1 <= item["score"] <= 5:
            raise ValueError("INVALID_SCORE=" + d)
        ev = item.get("evidence")
        if not isinstance(ev, list) or not ev:
            raise ValueError("MISSING_JUDGE_EVIDENCE=" + d)
        for point in ev:
            if not isinstance(point, dict) or type(point.get("timestamp_s")) not in (int, float) or not 0 <= point["timestamp_s"] <= 10 or not isinstance(point.get("observation"), str) or not point["observation"].strip():
                raise ValueError("JUDGE_EVIDENCE_INVALID=" + d)
        values[d] = item["score"]
    return {"scores": values, "average": sum(values.values()) / len(values),
            "pass": min(values.values()) >= 4 and sum(values.values()) / len(values) >= 4.3}


def write_json(path: Path, obj):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def log(path: Path, event: str, **kv):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"utc": utc(), "event": event, **kv}) + "\n")


def make_request(session: Path, metrics: dict, clip_hash: str):
    prompt = ("Independent documentary quality review. The worker is Qwen3.8 27B; you MUST NOT claim to be that model. "
              "Assess only visual dimensions supported by the five-frame contact sheet and metrics; "
              "speech continuity or captions not provable from these inputs must be called unverified. "
              "Respond in JSON with judge_model, render_sha256, and scores for exactly seven dimensions "
              "motion,cards,story_flow,audio,captions,visual_variety,contextual_broll. "
              "Each score has integer score 1..5 and nonempty evidence [{timestamp_s,observation}]. "
              "Do not invent audible details or timings. If evidence is insufficient, return "
              "{\"status\":\"UNVERIFIED\",\"limitations\":[...]} and no scores. "
              f"Clip hash: {clip_hash}. Metrics: " + json.dumps(metrics, sort_keys=True))
    (session / "judge_request.md").write_text("# Independent review request\n\n" + prompt + "\n\nImage: contact_sheet.png\n", encoding="utf-8")
    return prompt


def parse_retry_delay(body: str, headers: dict):
    h = headers.get("Retry-After") or headers.get("retry-after")
    if h and re.fullmatch(r"\d+(\.\d+)?", str(h)):
        return min(90, max(1, float(h)))
    matches = re.search(r"(?:retry in\s*|retryDelay[\"']?\s*:\s*[\"']?)(\d+(?:\.\d+)?)\s*s", body, re.I)
    return min(90, max(1, float(matches.group(1)))) if matches else 60


def gemini_judge(prompt: str, sheet: Path):
    key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_MODEL", "")
    if not key or not model or not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise RuntimeError("GEMINI_KEY_OR_MODEL_NOT_CONFIGURED")
    data = {"contents": [{"role": "user", "parts": [
        {"text": prompt},
        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(sheet.read_bytes()).decode("ascii")}}
    ]}], "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1024, "responseMimeType": "application/json"}}
    req = request.Request("https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent",
                          data=json.dumps(data).encode(), method="POST",
                          headers={"Content-Type": "application/json", "x-goog-api-key": key})
    for attempt in range(2):
        try:
            with request.urlopen(req, timeout=60) as r:
                payload = json.load(r)
            text = "".join(p.get("text", "") for c in payload.get("candidates", []) for p in c.get("content", {}).get("parts", []))
            if not text: raise RuntimeError("GEMINI_EMPTY_JUDGE_RESPONSE")
            return json.loads(text)
        except error.HTTPError as ex:
            body = ex.read(3000).decode("utf-8", "replace")
            if ex.code == 429 and attempt == 0:
                time.sleep(parse_retry_delay(body, dict(ex.headers)) + 2)
                continue
            raise RuntimeError("GEMINI_HTTP_ERROR=" + str(ex.code)) from None
    raise RuntimeError("GEMINI_RETRY_EXHAUSTED")


def revert_verified_commit(root: Path, commit: str):
    # Only a commit at HEAD consisting of <= 2 tracked Python files is reversible.
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
        raise RuntimeError("REVERT_COMMIT_INVALID")
    head = git(root, "rev-parse", "HEAD")
    if not head.startswith(commit.lower()): raise RuntimeError("REVERT_COMMIT_NOT_HEAD")
    changed = git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
    if not 1 <= len(changed) <= 2 or any(not p.endswith(".py") or p.startswith(".") or ".." in p for p in changed):
        raise RuntimeError("REVERT_CHANGE_SCOPE_UNSAFE")
    run(["git", "-C", str(root), "-c", "user.name=SA Viral Bot QA", "-c", "user.email=local-qa@localhost.invalid", "revert", "--no-edit", "HEAD"], timeout=60)
    return git(root, "rev-parse", "--short", "HEAD")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dev-root", required=True, type=Path)
    p.add_argument("--candidate", required=True, type=Path)
    p.add_argument("--evidence", type=Path, help="Native metric proof JSON bound to preview SHA-256")
    p.add_argument("--judge-reply", type=Path, help="Human-delivered independent judge JSON")
    p.add_argument("--gemini", action="store_true", help="Explicit paid Gemini approval is required")
    p.add_argument("--paid-gemini-authorized", action="store_true")
    p.add_argument("--candidate-commit", default="")
    p.add_argument("--revert-rejected-commit", action="store_true")
    args = p.parse_args(argv)
    root = args.dev_root.resolve()
    verify_root(root)
    source = safe_input(root, args.candidate)
    for external in (args.evidence, args.judge_reply):
        if external is not None and (not subpath(external, root / "work") or external.suffix.lower() != ".json"):
            raise RuntimeError("EXTERNAL_EVIDENCE_PATH_REFUSED")
    output = root / "work" / "quality_loop" / "step4"
    output.mkdir(parents=True, exist_ok=True)
    ledger = output / "loop_log.jsonl"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    session = output / stamp
    if session.exists():
        session = output / (stamp + "_" + str(os.getpid()))
    session.mkdir()
    try:
        log(ledger, "BEGIN", candidate=str(source), commit=git(root, "rev-parse", "--short", "HEAD"))
        preview = session / "candidate_10s.mp4"
        profile = trim_ten_seconds(source, preview)
        digest = sha256(preview)
        make_sheet(preview, session / "contact_sheet.png")
        run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(preview), "-f", "null", "-"], timeout=140)
        metrics = {"render_sha256": digest, "profile": profile, **extract_loudness(preview), **detect_faults(preview), "scene_cuts": scene_cuts(preview)}
        evidence, evidence_errors = load_evidence(args.evidence, digest)
        faults = assess(metrics, evidence) + evidence_errors
        write_json(session / "metrics.json", {**metrics, "native_evidence": evidence, "faults": faults})
        prompt = make_request(session, metrics, digest)
        judge = None
        if args.judge_reply:
            judge = json.loads(args.judge_reply.read_text(encoding="utf-8-sig"))
        elif args.gemini:
            if not args.paid_gemini_authorized:
                raise RuntimeError("PAID_GEMINI_NOT_AUTHORIZED")
            judge = gemini_judge(prompt, session / "contact_sheet.png")
            write_json(session / "judge_reply.json", judge)
        verdict = None
        if judge is not None:
            try:
                verdict = validate_judge(judge, digest)
            except (ValueError, KeyError, TypeError) as ex:
                faults.append(str(ex))
        if verdict is None: faults.append("INDEPENDENT_JUDGE_UNVERIFIED")
        elif not verdict["pass"]: faults.append("JUDGE_BELOW_THRESHOLD")
        best_info = output / "best.json"
        old = json.loads(best_info.read_text(encoding="utf-8")) if best_info.exists() else None
        if old:
            previous = old["metrics"]
            if (metrics["profile"]["width"], metrics["profile"]["height"]) != (previous["profile"]["width"], previous["profile"]["height"]):
                faults.append("OUTPUT_DIMENSIONS_REGRESSION")
            if abs(metrics["integrated_lufs"] + 14) > abs(previous["integrated_lufs"] + 14) + 0.25:
                faults.append("LOUDNESS_REGRESSION")
            if metrics["black_events"] > previous["black_events"] or metrics["freeze_events"] > previous["freeze_events"]:
                faults.append("VIDEO_FAULT_REGRESSION")
            if metrics.get("scene_cuts", 0) > previous.get("scene_cuts", 0) + 2:
                faults.append("CUT_RATE_REGRESSION")
            if verdict:
                prev_scores = old["judge"]["scores"]
                if any(verdict["scores"][d] < prev_scores[d] for d in DIMENSIONS) or verdict["average"] <= old["judge"]["average"]:
                    faults.append("NO_OBJECTIVE_IMPROVEMENT_OR_REGRESSION")
        status = "ACCEPTED" if not faults else ("AWAITING_INDEPENDENT_EVIDENCE" if any("UNVERIFIED" in f or "NOT_SUPPLIED" in f for f in faults) and all("UNVERIFIED" in f or "NOT_SUPPLIED" in f for f in faults) else "REJECTED")
        if status == "ACCEPTED":
            best = output / "best_10s.mp4"
            staged = output / "best_10s.mp4.tmp"
            shutil.copy2(preview, staged)
            os.replace(staged, best)
            write_json(best_info, {"render_sha256": digest, "judge": verdict, "metrics": metrics, "source": str(source), "utc": utc()})
        reverted = None
        if status == "REJECTED" and args.revert_rejected_commit and args.candidate_commit:
            reverted = revert_verified_commit(root, args.candidate_commit)
        report = {"status": status, "render_sha256": digest, "source": str(source), "session": str(session),
                  "faults": sorted(set(faults)), "judge": verdict, "revert_commit": reverted,
                  "best": str(output / "best_10s.mp4") if status == "ACCEPTED" else None,
                  "note": "Missing independent or native evidence blocks promotion; no claims of full documentary quality."}
        write_json(session / "step4_report.json", report)
        (session / "step4_report.md").write_text("# Step 4 QA result\n\n" + json.dumps(report, indent=2) + "\n", encoding="utf-8")
        log(ledger, "FINISH", **{k: report[k] for k in ("status", "faults", "render_sha256", "revert_commit")})
        print("STEP4_STATUS=" + status)
        print("STEP4_REPORT=" + str(session / "step4_report.md"))
        print("BEST_PROMOTED=" + str(status == "ACCEPTED").upper())
        print("GEMINI_USED=" + str(bool(args.gemini)).upper())
        return 0 if status in ("ACCEPTED", "AWAITING_INDEPENDENT_EVIDENCE") else 2
    except Exception as ex:
        log(ledger, "ERROR", error=str(ex)[:500])
        print("STEP4_STATUS=ERROR", file=sys.stderr)
        print("STEP4_ERROR=" + str(ex)[:500], file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
