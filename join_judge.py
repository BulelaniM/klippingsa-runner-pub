"""Optional rendered-join review using the existing google-genai SDK configuration.

The LLM receives only a short rendered video sample and scores quality. It never emits cut
positions. Re-snapping, retry actions and clip removal are decided by deterministic code.
"""
from __future__ import annotations
import json, re, subprocess, time
from pathlib import Path
from typing import Any

RUBRIC = """You are evaluating a rendered video edit join. Watch the supplied short sample (about 3 seconds before and after the join). Return ONLY JSON with this exact shape:
{"smoothness": 0, "completeness": 0, "energy": 0, "overall": 0, "issue": "none", "notes": "short factual explanation"}
Scores are integers from 0 to 100. Smoothness: no audio click, abrupt loudness jump, visual glitch or accidental black frame. Completeness: no chopped word, trailing syllable or thought made confusing by the join. Energy: the cut preserves laugh/reaction/intentional pause and does not feel sluggish. overall is your holistic quality score. issue must be one of: none, possible_audio_click, chopped_word, incomplete_thought, visual_glitch, abrupt_loudness, pacing_mismatch, uncertain. Do not suggest timestamps, do not invent context, and do not ask to add transitions that disguise a bad edit."""


def _run(cmd, timeout=120):
    return subprocess.run([str(x) for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def make_join_sample(rendered_video: str | Path, join_time: float, output: str | Path, *, ffmpeg="ffmpeg",
                     seconds_each_side=3.0) -> Path:
    path, out = Path(rendered_video), Path(output)
    out.parent.mkdir(parents=True, exist_ok=True); out.unlink(missing_ok=True)
    start = max(0.0, float(join_time) - float(seconds_each_side))
    dur = float(seconds_each_side) * 2
    r = _run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(path),
              "-t", f"{dur:.3f}", "-vf", "fps=24,scale='min(960,iw)':-2:force_original_aspect_ratio=decrease",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)], timeout=300)
    if r.returncode or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True); raise RuntimeError("could not create join review sample: " + (r.stderr or "")[-500:])
    return out


def _parse_response(value: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", str(value or "").strip(), flags=re.M)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("Gemini join judge returned no JSON object")
    data = json.loads(m.group(0))
    out = {}
    for key in ("smoothness", "completeness", "energy", "overall"):
        n = int(data.get(key, 0))
        out[key] = max(0, min(100, n))
    valid_issues = {"none", "possible_audio_click", "chopped_word", "incomplete_thought", "visual_glitch",
                    "abrupt_loudness", "pacing_mismatch", "uncertain"}
    out["issue"] = str(data.get("issue", "uncertain"))
    if out["issue"] not in valid_issues:
        out["issue"] = "uncertain"
    out["notes"] = str(data.get("notes", ""))[:500]
    return out


def judge_join_sample(sample: str | Path, *, api_key: str, project_id: str, model: str, timeout_seconds=90,
                      poll_interval=2.0, max_poll_seconds=30.0) -> dict[str, Any]:
    """Upload one short sample via google-genai Files API, request JSON scores, then delete the file.

    API usage is isolated here and dynamically imported. This runtime may not have google-genai
    installed; in that case callers receive a clear optional-dependency error and can keep code-based QA.
    """
    if not str(api_key or "").strip():
        raise RuntimeError("Gemini join review is enabled but gemini_api_key is empty")
    try:
        from gemini_request_scheduler import (
            current_request_budget, create_scheduled_genai_client,
            request_budget_scope, request_context, validate_project_id,
        )
        project_id = validate_project_id(project_id)
        from google import genai  # type: ignore
    except ImportError as exc:
        raise RuntimeError("google-genai is not installed; install the project's Gemini dependency") from exc
    budget = current_request_budget(default_max_requests=18,
                                    default_elapsed_s=max(10.0, float(max_poll_seconds) + 10.0))
    client = create_scheduled_genai_client(
        api_key=api_key, project_id=project_id, route_number=1, total_routes=1,
        timeout_ms=int(max(1.0, float(timeout_seconds)) * 1000),
    )
    uploaded = None
    with request_budget_scope(budget):
        try:
            uploaded = client.files.upload(file=str(sample))
            name = getattr(uploaded, "name", None)
            if not name:
                raise RuntimeError("Gemini Files upload returned no file name")
            started = time.time()
            ready = False
            # Follow Google's documented file processing lifecycle; do not score a PROCESSING file.
            while time.time() - started < max_poll_seconds:
                state = getattr(uploaded, "state", None)
                state_name = str(getattr(state, "name", state) or "").upper()
                if "ACTIVE" in state_name or state_name in {"READY", "FILESTATE.ACTIVE"}:
                    ready = True
                    break
                if "FAILED" in state_name:
                    raise RuntimeError("Gemini video file processing failed")
                uploaded = client.files.get(name=name)
                time.sleep(max(0.5, float(poll_interval)))
            if not ready:
                state = getattr(uploaded, "state", None)
                state_name = str(getattr(state, "name", state) or "unknown").upper()
                if "ACTIVE" not in state_name and state_name not in {"READY", "FILESTATE.ACTIVE"}:
                    raise TimeoutError(f"Gemini video file did not become ACTIVE within {max_poll_seconds:.0f}s")
            prompt = RUBRIC + "\n\nThis sample centres on a join. Score only what is visible and audible; if the exact join is unclear, lower confidence in notes rather than guessing."
            with request_context(model, "generation"):
                interaction = client.interactions.create(
                    model=model,
                    input=[
                        {"type": "video", "uri": getattr(uploaded, "uri", ""),
                         "mime_type": getattr(uploaded, "mime_type", "video/mp4")},
                        {"type": "text", "text": prompt},
                    ],
                )
            response_text = getattr(interaction, "output_text", "") or getattr(interaction, "text", "")
            return _parse_response(response_text)
        finally:
            name = getattr(uploaded, "name", None) if uploaded is not None else None
            if name:
                try:
                    client.files.delete(name=name)
                except Exception:
                    pass
            close = getattr(client, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass


def review_rendered_joins(rendered_video: str | Path, joins: list[dict[str, Any]], *, api_key: str, model: str,
                          project_id: str, sample_dir: str | Path, ffmpeg="ffmpeg", max_reviews=12) -> list[dict[str, Any]]:
    """Review the most important joins first. Returns a result for each reviewed join; never chooses times."""
    from gemini_request_scheduler import current_request_budget, request_budget_scope
    results = []
    # Review lowest code-score joins first to constrain upload/API cost and target likely defects.
    candidates = sorted(joins, key=lambda j: float(j.get("code_score", 100)))[:max(0, int(max_reviews))]
    budget = current_request_budget(
        default_max_requests=max(1, 18 * len(candidates)),
        default_elapsed_s=max(60.0, 32.0 * len(candidates)),
    )
    with request_budget_scope(budget):
        for join in candidates:
            sample = Path(sample_dir) / f"join_{int(float(join.get('time', 0))*1000):010d}.mp4"
            try:
                make_join_sample(rendered_video, float(join["time"]), sample, ffmpeg=ffmpeg,
                                 seconds_each_side=float(join.get("seconds_each_side", 3.0)))
                score = judge_join_sample(sample, api_key=api_key, project_id=project_id, model=model)
                score.update({"join_id": join.get("join_id"), "time": float(join["time"]),
                              "code_score": join.get("code_score"), "review_status": "reviewed"})
                results.append(score)
            except Exception as exc:
                from gemini_request_scheduler import sanitize_diagnostic
                safe_error = sanitize_diagnostic(exc, secret_values=[api_key, project_id])
                results.append({"join_id": join.get("join_id"), "time": float(join.get("time", 0)),
                                "code_score": join.get("code_score"), "review_status": "unavailable",
                                "issue": "uncertain", "notes": f"Gemini review unavailable: {type(exc).__name__}: {safe_error[:220]}"})
            finally:
                sample.unlink(missing_ok=True)
    return results
