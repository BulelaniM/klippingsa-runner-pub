"""Automated Official Gemini Video+Audio Documentary Reviewer for The Paper Trail (DEV only).

Uploads the actual frozen candidate MP4 to the Gemini Files API alongside the thumbnail,
evidence bundle, visual provenance manifest, and authoritative master reference, then
runs the un-softened PAPER_TRAIL_GEMINI_REVIEW_PROMPT.md through EpisodeLoop validation.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

try:
    from tools.paper_trail_research_db import DEV_ROOT, assert_not_prod_path
    from tools.paper_trail_review_loop import EpisodeLoop, extract_review_json
except ImportError:
    from paper_trail_research_db import DEV_ROOT, assert_not_prod_path  # type: ignore[no-redef]
    from paper_trail_review_loop import EpisodeLoop, extract_review_json  # type: ignore[no-redef]


DEFAULT_REVIEW_MODELS: tuple[str, ...] = (
    "gemini-3.1-pro-preview",
    "gemini-2.5-pro",
    "gemini-3.8-flash",
)


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _load_gemini_api_key(dev_root: Path) -> str:
    """Resolve Gemini API key from env or DEV .env without printing or logging secrets."""
    for env_k in ("KLIPPINGSA_PAID_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = str(os.environ.get(env_k) or "").strip()
        if val:
            return val
    env_file = Path(dev_root) / ".env"
    if env_file.is_file():
        env_map: dict[str, str] = {}
        for ln in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            env_map[k.strip()] = v.strip().strip('"').strip("'")
        for env_k in ("KLIPPINGSA_PAID_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            if env_map.get(env_k):
                return env_map[env_k]
    raise RuntimeError("GEMINI_REVIEW_API_KEY_UNAVAILABLE")


def _response_text(resp: Any) -> str:
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip():
        return txt.strip()
    parts: list[str] = []
    for cand in getattr(resp, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for part in getattr(content, "parts", None) or []:
            t = getattr(part, "text", None)
            if isinstance(t, str) and t and not getattr(part, "thought", False):
                parts.append(t)
    return "\n".join(parts).strip()


def _wait_uploaded_file_active(client: Any, uploaded: Any, *, timeout_s: float = 300.0) -> Any:
    """Poll Gemini Files API until uploaded video reaches ACTIVE state."""
    deadline = time.monotonic() + float(timeout_s)
    cur = uploaded
    while True:
        state_obj = getattr(cur, "state", None)
        state_name = str(getattr(state_obj, "name", state_obj) or "").upper()
        if state_name == "ACTIVE":
            return cur
        if "FAILED" in state_name or "ERROR" in state_name:
            raise RuntimeError(f"GEMINI_FILE_PROCESSING_FAILED: {state_name}")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"GEMINI_FILE_ACTIVE_TIMEOUT: last_state={state_name or 'UNKNOWN'}")
        time.sleep(5.0)
        cur = client.files.get(name=cur.name)


_SIMULATED_REVIEW_MARKERS: tuple[str, ...] = (
    "direct video playback simulated",
    "playback simulated",
    "evaluated via storyboard",
    "via storyboard receipt",
    "scores compressed per instructions",
    "center-weighted scoring compression",
    "compressed toward the median",
    "mathematically compressed",
    "compressed per system instructions",
    "lower raw total",
    "score compression",
)


def _is_simulated_review(raw_text: str) -> tuple[bool, str]:
    """Detect responses where Gemini simulated video playback or compressed scores artificially."""
    try:
        parsed = extract_review_json(raw_text)
    except Exception:
        return False, ""
    if not isinstance(parsed, dict):
        return False, ""
    cov = parsed.get("coverage") if isinstance(parsed.get("coverage"), dict) else {}
    if cov.get("full_video_reviewed") is False:
        return True, "coverage.full_video_reviewed=false"
    if cov.get("full_audio_reviewed") is False:
        return True, "coverage.full_audio_reviewed=false"
    lim = parsed.get("limitations")
    lim_s = " ".join(str(x) for x in lim) if isinstance(lim, list) else str(lim or "")
    blob = " ".join(
        [
            lim_s,
            str(cov.get("notes") or ""),
            str(parsed.get("summary") or ""),
            str(raw_text or ""),
        ]
    ).lower()
    for marker in _SIMULATED_REVIEW_MARKERS:
        if marker in blob:
            return True, marker

    # Catch artificial median compression even without an explicit disclaimer note:
    # APPROVE_EDITORIALLY while compressing every A-H score to <= 6.5 and total < 68.0.
    if str(parsed.get("verdict") or "").strip().upper() == "APPROVE_EDITORIALLY":
        cats = parsed.get("category_scores")
        if isinstance(cats, dict):
            scores: list[float] = []
            for key in ("A", "B", "C", "D", "E", "F", "G", "H"):
                entry = cats.get(key)
                if entry is None:
                    prefix = f"{key.lower()}_"
                    for ck, cv in cats.items():
                        if str(ck).lower() == key.lower() or str(ck).lower().startswith(prefix):
                            entry = cv
                            break
                val = (
                    (entry.get("score") if entry.get("score") is not None else entry.get("score_10"))
                    if isinstance(entry, dict)
                    else entry
                )
                if not isinstance(val, bool) and isinstance(val, (int, float)):
                    scores.append(float(val))
            try:
                weighted = float(parsed.get("weighted_score") or 0.0)
            except (TypeError, ValueError):
                weighted = 0.0
            if len(scores) == 8 and max(scores) <= 6.5 and weighted < 68.0:
                return True, "median_score_compression_contradiction"
    return False, ""


def _extract_usage_metadata(resp: Any) -> dict[str, int]:
    """Safely extract token usage counts from a Gemini generate_content response."""
    um = getattr(resp, "usage_metadata", None)
    if um is None:
        return {}
    out: dict[str, int] = {}
    for k in ("prompt_token_count", "candidates_token_count", "total_token_count"):
        val = getattr(um, k, None) if not isinstance(um, dict) else um.get(k)
        if val is not None:
            try:
                out[k] = int(val)
            except (TypeError, ValueError):
                pass
    return out


def review_episode_with_gemini_api(
    episode_dir: Path | str,
    *,
    episode_id: str,
    dev_root: Path | str = DEV_ROOT,
    models: tuple[str, ...] = DEFAULT_REVIEW_MODELS,
    topic: str = "",
    central_question: str = "",
) -> dict[str, Any]:
    """Run full video+audio Gemini API review and persist validated receipt JSON."""
    from google import genai
    from google.genai import types

    root = assert_not_prod_path(Path(dev_root).resolve())
    ep_path = assert_not_prod_path(Path(episode_dir).resolve())
    mp4_path = ep_path / "episode_v3_draft.mp4"
    if not mp4_path.is_file():
        raise FileNotFoundError(f"Candidate MP4 missing: {mp4_path}")

    sb_path = ep_path / "storyboard_v3_draft.json"
    dos_path = ep_path / "dossier.json"
    story_txt_path = ep_path / "paper_trail_story.txt"
    qa_path = ep_path / "qa_report.json"
    thumb_path = ep_path / "thumbnail_v3.jpg"
    ev_path = ep_path / "evidence_bundle.md"
    vk_path = ep_path / "visual_asset_manifest.json"
    master_path = root / "config" / "paper_trail_review" / "drive_master_1crOIuMK.md"

    dos: dict[str, Any] = {}
    if dos_path.is_file():
        try:
            dos = json.loads(dos_path.read_text(encoding="utf-8"))
        except Exception:
            dos = {}

    eff_topic = str(topic or dos.get("title") or dos.get("topic") or ep_path.name).strip()
    eff_question = str(central_question or dos.get("question") or f"What do primary public records show in {eff_topic}?").strip()
    attachments = [
        fn
        for fn, p in (
            ("candidate.mp4", mp4_path),
            ("thumbnail_v3.jpg", thumb_path),
            ("evidence_bundle.md", ev_path),
            ("visual_asset_manifest.json", vk_path),
        )
        if p.is_file()
    ]

    api_key = _load_gemini_api_key(root)
    client = genai.Client(api_key=api_key)

    loop = EpisodeLoop(root, episode_id)
    try:
        loop.load_master(master_path if master_path.is_file() else None)
        cand = loop.freeze_candidate(mp4_path)
        rnd = int(cand["round"])
        round_dir = Path(cand["path"]).parent
        pre = loop.preflight(
            rnd,
            storyboard_path=sb_path if sb_path.is_file() else None,
            dossier_path=dos_path if dos_path.is_file() else None,
            story_txt_path=story_txt_path if story_txt_path.is_file() else None,
            qa_report_path=qa_path if qa_path.is_file() else None,
        )
        prompt_path = loop.build_prompt(
            rnd,
            topic=eff_topic,
            central_question=eff_question,
            attachments=attachments,
            browser_model=f"{models[0]} (API Video+Audio)",
        )
        prompt_text = prompt_path.read_text(encoding="utf-8")

        contents: list[Any] = []
        uploaded_video = None
        try:
            uploaded_video = client.files.upload(file=str(cand["path"]))
            uploaded_video = _wait_uploaded_file_active(client, uploaded_video)
            contents.append(uploaded_video)

            if thumb_path.is_file():
                contents.append(
                    types.Part.from_bytes(
                        data=thumb_path.read_bytes(),
                        mime_type="image/jpeg",
                    )
                )
            if master_path.is_file():
                contents.append(
                    "## MASTER REFERENCE (drive_master_1crOIuMK.md)\n\n"
                    + master_path.read_text(encoding="utf-8", errors="replace")[:16000]
                )
            if ev_path.is_file():
                contents.append(
                    "## EVIDENCE BUNDLE (evidence_bundle.md)\n\n"
                    + ev_path.read_text(encoding="utf-8", errors="replace")[:28000]
                )
            if vk_path.is_file():
                contents.append(
                    "## VISUAL ASSET MANIFEST (visual_asset_manifest.json)\n\n"
                    + vk_path.read_text(encoding="utf-8", errors="replace")[:12000]
                )
            if qa_path.is_file():
                try:
                    _qa_obj = json.loads(qa_path.read_text(encoding="utf-8", errors="replace"))
                    _qa_compact = {
                        "voice_engine": _qa_obj.get("voice_engine"),
                        "voice_rate": _qa_obj.get("voice_rate"),
                        "verified_chatterbox_beats": _qa_obj.get("verified_chatterbox_beats"),
                        "reference_sha256": _qa_obj.get("reference_sha256"),
                        "width": _qa_obj.get("width"),
                        "height": _qa_obj.get("height"),
                        "fps": _qa_obj.get("fps"),
                        "duration_s": _qa_obj.get("duration_s"),
                        "clips_meta": ((_qa_obj.get("research_meta") or {}).get("clips_meta") or [])[:6],
                    }
                    contents.append(
                        "## TECHNICAL QA & CLIP RECEIPT (qa_report.json)\n\n"
                        + json.dumps(_qa_compact, indent=2, ensure_ascii=False)[:10000]
                    )
                except Exception:
                    pass
            _transport_note = (
                "## API MULTIMODAL TRANSPORT NOTE\n"
                "The complete candidate MP4 with full audio track is attached directly as the first Files API "
                "video+audio part in this request (candidate.mp4). Watch the full video and listen to the full audio "
                "from 00:00 to the end, citing specific observed MM:SS timestamps for your category evidence, defects, "
                "and prior_defects verification. Do not simulate playback or evaluate solely from metadata receipts.\n"
                "JSON schema scale requirement: every category_scores['A'] through category_scores['H'].score MUST "
                "be scored on a 0.0 to 10.0 scale (e.g., 8.5 out of 10 — NEVER raw weighted points out of 15 or 20), "
                "while weighted_score is the 0-100 weighted total calculated from those 0-10 scores. "
                "Do not apply any artificial median or center-weighted score compression; score every category A through H "
                "truthfully across the full 0.0 to 10.0 scale matching your qualitative findings and release gates.\n\n"
            )
            contents.append(_transport_note + prompt_text)

            raw_text = ""
            used_model = ""
            usage_meta: dict[str, int] = {}
            attempts: list[dict[str, str]] = []
            for m_idx, model_name in enumerate(models):
                temps = (0.1, 0.25) if m_idx == 0 else (0.15,)
                for temp_v in temps:
                    try:
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=contents,
                            config=types.GenerateContentConfig(
                                temperature=temp_v,
                                max_output_tokens=16384,
                            ),
                        )
                        cand_text = _response_text(resp)
                        if not cand_text:
                            raise RuntimeError("EMPTY_MODEL_RESPONSE")
                        sim_flag, sim_reason = _is_simulated_review(cand_text)
                        if sim_flag:
                            attempts.append(
                                {
                                    "model": model_name,
                                    "status": f"SIMULATED_PLAYBACK_REJECTED (temp={temp_v}): {sim_reason}",
                                }
                            )
                            continue
                        raw_text = cand_text
                        used_model = model_name
                        usage_meta = _extract_usage_metadata(resp)
                        attempts.append({"model": model_name, "status": "SUCCESS"})
                        break
                    except Exception as exc:
                        attempts.append({"model": model_name, "status": f"{type(exc).__name__}: {str(exc)[:180]}"})
                        break
                if raw_text and used_model:
                    break

            if not raw_text or not used_model:
                raise RuntimeError(f"ALL_GEMINI_REVIEW_MODELS_FAILED: {attempts}")
        finally:
            if uploaded_video is not None and getattr(uploaded_video, "name", None):
                try:
                    client.files.delete(name=uploaded_video.name)
                except Exception:
                    pass

        (round_dir / "gemini_response_raw.md").write_text(raw_text, encoding="utf-8")
        model_label = f"{used_model} (API Video+Audio)"
        loop.record_upload_receipt(
            rnd,
            {
                "uploaded_filename": "candidate.mp4",
                "model_label": model_label,
                "conversation_url": f"gemini-files-api://{used_model}/{cand['sha256'][:12]}",
                "attachment_confirmed": True,
                "uploaded_at": _utc_now(),
                "attempts": attempts,
                "usage_metadata": usage_meta,
            },
        )
        validation = loop.ingest_review(rnd, raw_text)

        parsed_review: dict[str, Any] = {}
        try:
            parsed_review = extract_review_json(raw_text)
        except Exception:
            parsed_review = {}

        receipt = {
            "episode_id": episode_id,
            "round": rnd,
            "round_dir": str(round_dir),
            "model_used": model_label,
            "attempts": attempts,
            "usage_metadata": usage_meta,
            "video_sha256": cand["sha256"],
            "duration_s": pre.get("duration_s"),
            "weighted_score": float(validation.get("computed_score") or parsed_review.get("weighted_score") or 0.0),
            "verdict": str(parsed_review.get("verdict") or validation.get("decision") or ""),
            "decision": validation.get("decision"),
            "approved": bool(validation.get("approved")),
            "category_scores": parsed_review.get("category_scores") or {},
            "release_gates": parsed_review.get("release_gates") or {},
            "defects": parsed_review.get("defects") or [],
            "repair_batch": parsed_review.get("repair_batch") or {},
            "floors_failed": validation.get("floors_failed") or [],
            "gates_failed": validation.get("gates_failed") or [],
            "pre_release_passed": pre.get("pre_release_passed"),
            "pre_release_failed_gates": pre.get("pre_release_failed_gates") or [],
            "blocking_defects": validation.get("blocking_defects") or [],
            "problems": validation.get("problems") or [],
            "summary": parsed_review.get("summary") or "",
            "reviewed_at_utc": _utc_now(),
        }
        (ep_path / "gemini_review_receipt.json").write_text(
            json.dumps(receipt, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return receipt
    finally:
        loop.release()


def _build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Submit rendered Paper Trail MP4 to official Gemini Files API for review.")
    p.add_argument("--episode-dir", required=True, help="Directory containing episode_v3_draft.mp4")
    p.add_argument("--episode-id", required=True, help="Unique EpisodeLoop ID under work/paper_trail_review_loop/")
    p.add_argument("--dev-root", default=str(DEV_ROOT), help="DEV repository root (never PROD)")
    p.add_argument("--model", action="append", default=[], help="Preferred Gemini model name (repeatable)")
    return p


if __name__ == "__main__":
    args = _build_cli().parse_args()
    models = tuple(args.model) if args.model else DEFAULT_REVIEW_MODELS
    res = review_episode_with_gemini_api(
        args.episode_dir,
        episode_id=args.episode_id,
        dev_root=args.dev_root,
        models=models,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
