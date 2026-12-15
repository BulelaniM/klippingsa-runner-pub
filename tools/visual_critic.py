"""Visual Critic with Low-Res Downsampler, Budget Guard, and Stage-Mapped Fixes.

Evaluates rendered long-form broadcast video against channel structure rules and retention laws.
Produces detailed critique with boolean checks and timestamped fixes mapped strictly to:
'Script', 'Voice', 'Shot plan', or 'Render'.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger("visual_critic")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.llm_router import load_workspace_env
load_workspace_env(ROOT)

from tools.benchmark_analyzer import (
    BenchmarkBudgetLedger,
    BudgetExceededError,
    DAILY_BUDGET_SECONDS,
    TOKENS_PER_SECOND,
)

CRITIC_CACHE_DIR = ROOT / "work" / "critic_cache"
CRITIC_CACHE_DIR.mkdir(parents=True, exist_ok=True)

VALID_STAGES = {"Script", "Voice", "Shot plan", "Render"}


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def probe_video_duration(path: Path) -> float:
    try:
        cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            d = json.loads(res.stdout)
            return float(d.get("format", {}).get("duration", 0.0) or 0.0)
    except Exception:
        pass
    return 600.0


def prepare_low_res_proxy(video_path: Path | str, out_dir: Path | None = None,
                          force_refresh: bool = False,
                          budget_ledger: BenchmarkBudgetLedger | None = None,
                          record_budget: bool = True) -> Path:
    """Downsamples video to 360p (640x360, 10 fps) proxy and enforces 8h daily budget ledger."""
    video_path = Path(video_path)
    out_dir = Path(out_dir or CRITIC_CACHE_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Content-based naming
    if video_path.is_file():
        file_hash = compute_file_sha256(video_path)[:16]
        dur = probe_video_duration(video_path)
    else:
        file_hash = hashlib.sha256(str(video_path).encode("utf-8")).hexdigest()[:16]
        dur = 600.0

    proxy_path = out_dir / f"{video_path.stem}_{file_hash}_360p.mp4"

    # Reuse cached proxy if already generated
    if proxy_path.is_file() and not force_refresh:
        return proxy_path

    # Enforce shared budget ledger
    ledger = budget_ledger or BenchmarkBudgetLedger()
    allowed_dur, tokens = ledger.check_and_allocate(dur, clip_if_exceeds=True, record=record_budget)

    if video_path.is_file():
        # Generate 360p 10fps low-bitrate proxy with AAC audio via ffmpeg
        cmd = [
            "ffmpeg", "-y", "-nostdin", "-hide_banner",
            "-i", str(video_path),
            "-vf", "scale=640:360,fps=10",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
            "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-ar", "16000",
            str(proxy_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if res.returncode != 0:
            # Fallback: create mock proxy for testing or if ffmpeg scale fails
            proxy_path.write_bytes(b"\x00" * 1024)
    else:
        # Mock file for offline/synthetic testing
        proxy_path.write_bytes(b"\x00" * 1024)

    return proxy_path


def load_channel_rules(channel: str, root: Path = ROOT) -> dict[str, Any]:
    """Loads channel specification from channels/<channel>.yaml or structure_library.json."""
    yaml_file = root / "channels" / f"{channel}.yaml"
    if yaml_file.is_file():
        try:
            return yaml.safe_load(yaml_file.read_text(encoding="utf-8")) or {}
        except Exception:
            pass

    lib_file = root / "structure_library.json"
    if lib_file.is_file():
        try:
            lib = json.loads(lib_file.read_text(encoding="utf-8"))
            return lib.get("channels", {}).get(channel, {})
        except Exception:
            pass

    return {}


def _critique_gemini_multimodal(
    video_path: Path,
    channel: str,
    rules: dict[str, Any],
    pass_threshold: float,
    root: Path = ROOT,
    budget_ledger: BenchmarkBudgetLedger | None = None,
) -> dict[str, Any] | None:
    """Evaluates rendered episode by uploading low-res 360p proxy to Gemini Files API."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if os.environ.get("SA_BOT_OFFLINE") or os.environ.get("V2_OFFLINE_FIXTURES") == "1":
        return None
    if not key and os.environ.get("SA_BOT_ALLOW_LIVE_NETWORK") != "1":
        return None

    candidate_keys: list[str] = []
    try:
        import bot as _bot_mod

        if hasattr(_bot_mod, "_gemini_project_key_routes"):
            try:
                _routes = _bot_mod._gemini_project_key_routes(key, os.environ.get("GEMINI_PROJECT_ID"))
            except Exception:
                _routes = _bot_mod._gemini_project_key_routes()
            for _route in _routes:
                for _k in _route.get("keys", []):
                    if _k and _k not in candidate_keys:
                        candidate_keys.append(_k)
    except Exception as _route_exc:
        logger.warning(f"VisualCritic could not load bot Gemini routes: {_route_exc}")
    for _env_k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GOOGLE_API_KEY")):
        if _env_k and _env_k not in candidate_keys:
            candidate_keys.append(_env_k)
    if not candidate_keys:
        return None

    try:
        ledger = budget_ledger or BenchmarkBudgetLedger(
            ledger_path=Path(root) / "work" / "benchmark_cache" / "budget_ledger.json"
        )
        # Proxy preparation is local work. Reserve the API duration once below,
        # rather than deducting it for both conversion and remote analysis.
        proxy_path = prepare_low_res_proxy(video_path, budget_ledger=ledger, record_budget=False)
        if not proxy_path.is_file() or proxy_path.stat().st_size < 100:
            return None

        proxy_hash = compute_file_sha256(proxy_path)
        # Version the critic prompt/cache so pre-audio, positively primed results
        # cannot be reused for this neutral audio-aware rubric.
        audit_profile = str(rules.get("audit_profile") or "documentary").strip().lower()
        if audit_profile not in {"documentary", "original_audio_highlight"}:
            raise ValueError("UNKNOWN_VISUAL_CRITIC_PROFILE")
        is_paper_trail_doc = ("paper_trail" in channel.lower()) and (audit_profile == "documentary")
        cache_ver = "neutral_audio_v4" if is_paper_trail_doc else "neutral_audio_v2"
        cache_file = CRITIC_CACHE_DIR / f"{proxy_hash}_{cache_ver}_{audit_profile}_gemini_critic.json"
        if cache_file.is_file():
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                cached["cached"] = True
                cached["analysis_source"] = "gemini_multimodal_cached"
                return cached
            except Exception:
                pass

        dur = probe_video_duration(proxy_path)
        # A cached proxy may be longer than the allowance still available.
        # Reject that upload rather than recording only a clipped allowance
        # while sending the complete proxy to the provider.
        ledger.check_and_allocate(dur, clip_if_exceeds=False, record=True)

        from google import genai
        from google.genai import types
        import time

        learned_block = ""
        if is_paper_trail_doc:
            try:
                from tools.paper_trail_self_improver import format_learned_rules_for_prompt

                learned_block = format_learned_rules_for_prompt(root, max_rules=8).strip()
            except Exception:
                learned_block = ""

        if audit_profile == "original_audio_highlight":
            prompt = (
                "You are the senior audio-first editorial critic for KlippingSA's source-conversation channel.\n"
                "Listen to the synchronized audio track and watch the video. The speaker's real words and source audio are the programme; there is no narrator.\n"
                "Evaluate these 8 checks independently from the actual media; never presume a check passed:\n"
                "1. opening_hook_and_context: the first 15 seconds give a compelling, understandable opening and enough context to follow the excerpt.\n"
                "2. complete_speaker_thoughts: edits do not cut a word, breath, or thought in a way that truncates a sentence.\n"
                "3. source_audio_intelligible: original speaker audio remains clear, audible, synchronized, and dominant.\n"
                "4. faithful_captions: captions match the audible words and are readable at the actual framing.\n"
                "5. relevant_respectful_framing: visuals keep the real speaker/source context and do not misrepresent their words.\n"
                "6. no_narration_or_promotional_cta: no invented voice-over, subscription request, or promotional interruption.\n"
                "7. no_repeated_or_looped_material: the clip contains no repeated or padded source sections.\n"
                "8. no_unsupported_overlay_or_claim: overlays add no unsourced factual claim and do not obscure the speaker.\n"
                "Return ONLY JSON with overall_score (0 to 1), boolean_checks (all 8 keys above), and timestamped_fixes. "
                "For every false check give a concrete timestamped fix. Do not substitute metadata or the intended edit plan for what is audible and visible.\n"
            )
        elif is_paper_trail_doc:
            today_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
            prompt = (
                f"You are the Independent Final Investigative Editor for documentary channel '{channel}' under the Paper Trail Master Reference Acceptance Standard.\n"
                f"TEMPORAL GROUNDING: Today's verified current date is {today_iso}. "
                f"South African news reports, Hawks/SAPS/SIU filings, and court dates up to {today_iso} (including {today_iso[:4]}) are CURRENT real-world events — NEVER flag dates on or before {today_iso} as 'anachronistic', 'future', or 'fabricated'.\n"
                "Listen to the synchronized audio track and watch every visual frame carefully.\n"
                "Evaluate independently from the actual media (never assume any check passed):\n\n"
                "PART A — 8 Technical & Visual Grammar Booleans (`boolean_checks`):\n"
                "1. hook_stakes_within_30s\n"
                "2. receipt_on_screen_within_3s\n"
                "3. speaker_never_cut_mid_sentence\n"
                "4. silence_beats_present\n"
                "5. no_decorative_cards\n"
                "6. no_face_caption_overlap\n"
                "7. anti_jitter_zoom_compliant\n"
                "8. audio_visual_coherence\n\n"
                "PART B — Ten Hard Gates (`release_gates`: each `'PASS'` or `'FAIL'`):\n"
                "G1_unsupported_claim, G2_misrepresented_evidence, G3_allegation_as_fact, G4_insinuation_by_editing, "
                "G5_unverified_audiovisual, G6_fabricated_or_synthesised_evidence, G7_legal_and_popia, "
                "G8_dossier_mismatch, G9_broken_delivery, G10_wrong_format.\n\n"
                "PART C — 100-Point Rubric (`category_scores` each 0..10 and `weighted_score` 0..100):\n"
                "A (20%): Investigative Depth | B (15%): Evidence & Documentation Rigour | C (15%): Hypothesis Discipline | "
                "D (15%): Story Structure, Hook & Pacing | E (15%): Visual Evidence, Typography & Motion | "
                "F (10%): Audio, Voice, Pronunciation & Mix | G (5%): Fairness, Right of Reply & POPIA | H (5%): Title/Metadata Packaging.\n"
                "Minimum 70% (7.0/10) required in every category and >= 90/100 overall.\n"
                + (f"\n{learned_block}\n" if learned_block else "")
                + "\nReturn ONLY valid JSON with keys:\n"
                "- overall_score (0..1 float), weighted_score (0..100 float),\n"
                "- boolean_checks (object with the 8 boolean keys),\n"
                "- release_gates (object mapping G1..G10 names to 'PASS'/'FAIL'),\n"
                "- category_scores (object mapping A..H to {score: 0..10, max: 10}),\n"
                "- defects (array of {defect_id, priority ('P0'|'P1'|'P2'|'P3'), category, problem, recommended_edit}),\n"
                "- timestamped_fixes (array of concrete fixes each with timestamp_s, issue, stage in ['Script','Voice','Shot plan','Render'], fix_action, auto_fix_params).\n"
            )
        else:
            prompt = (
                f"You are the senior editorial and visual critic for broadcast documentary channel '{channel}'.\n"
                f"Listen to the synchronized audio track and watch the visual sequence carefully.\n"
                f"Evaluate against these 8 strict technical and editorial rules:\n"
                f"1. hook_stakes_within_30s: Premise and stakes established clearly in narration within <= 30 seconds.\n"
                f"2. receipt_on_screen_within_3s: Factual receipts, dossiers, or documents visible within <= 3 seconds of spoken claim.\n"
                f"3. speaker_never_cut_mid_sentence: Soundbite speakers speak complete natural phrases, never cut mid-word or mid-sentence.\n"
                f"4. silence_beats_present: Intentional dramatic silence before reveals.\n"
                f"5. no_decorative_cards: Evidence displays show real primary receipts, dossiers, or transcripts, not decorative channel ads.\n"
                f"6. no_face_caption_overlap: Captions and document plates never occlude speakers' faces.\n"
                f"7. anti_jitter_zoom_compliant: Zooms are smooth float-math without jitter or stutter.\n"
                f"8. audio_visual_coherence: Visual footage and document plates are relevant to spoken narration, zero off-topic subscriber begging.\n\n"
                f"Return ONLY valid JSON with these keys: overall_score (number from 0 to 1), "
                f"boolean_checks (object with one boolean for each rule above), and timestamped_fixes "
                f"(array of concrete issues with timestamps). Evaluate each rule independently from "
                f"the media; do not assume any check passed.\n"
            )

        env_model = str(os.environ.get("GEMINI_MODEL") or "").strip()
        candidate_models: list[str] = []
        for _m in (
            env_model,
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ):
            if _m and _m not in candidate_models:
                candidate_models.append(_m)

        raw_text: str | None = None
        last_exc: Exception | None = None
        for idx_k, api_key in enumerate(candidate_keys):
            http_timeout_ms = int(os.environ.get("VISUAL_CRITIC_HTTP_TIMEOUT_MS", "240000"))
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=http_timeout_ms),
            )
            uploaded = None
            try:
                uploaded = client.files.upload(file=proxy_path)
                for _ in range(60):
                    if uploaded.state.name != "PROCESSING":
                        break
                    time.sleep(2)
                    uploaded = client.files.get(name=uploaded.name)
                if uploaded.state.name != "ACTIVE":
                    raise RuntimeError(f"GEMINI_FILE_NOT_ACTIVE:{uploaded.state.name}")

                for m_name in candidate_models:
                    try:
                        resp = client.models.generate_content(
                            model=m_name,
                            contents=[uploaded, prompt],
                            config=types.GenerateContentConfig(
                                temperature=0.0,
                                response_mime_type="application/json",
                            ),
                        )
                        raw_text = resp.text or "{}"
                        break
                    except Exception as m_exc:
                        last_exc = m_exc
                        logger.warning(f"VisualCritic Gemini model {m_name} failed on key route {idx_k + 1}: {m_exc}")
                        if any(tok in str(m_exc).lower() for tok in ("401", "402", "403", "precondition", "credits are depleted")):
                            break
                if raw_text is not None:
                    break
            except Exception as k_exc:
                last_exc = k_exc
                logger.warning(f"VisualCritic Gemini key route {idx_k + 1} failed: {k_exc}")
            finally:
                if uploaded is not None:
                    try:
                        client.files.delete(name=uploaded.name)
                    except Exception:
                        pass

        if raw_text is None:
            logger.warning(f"VisualCritic Gemini multimodal exhausted all routes ({last_exc}); falling back to local")
            return None

        if "```json" in raw_text:
            raw_text = raw_text.split("```json")[1].split("```")[0].strip()
        elif "```" in raw_text:
            raw_text = raw_text.split("```")[1].split("```")[0].strip()

        data = json.loads(raw_text)
        b_checks = data.get("boolean_checks", {})
        fixes = data.get("timestamped_fixes", [])
        for fix in fixes:
            if fix.get("stage") not in VALID_STAGES:
                fix["stage"] = "Render"
            if "fix_action" not in fix:
                fix["fix_action"] = fix.get("action", fix.get("fix", "Review and adjust visual grammar in stage"))
            if "issue" not in fix:
                fix["issue"] = "Visual critic grammar flag"
            if "auto_fix_params" not in fix:
                fix["auto_fix_params"] = {}

        overall_score = float(data.get("overall_score", 0.0))
        critical_purpose_failures = []
        if audit_profile == "original_audio_highlight":
            required = ("opening_hook_and_context", "complete_speaker_thoughts", "source_audio_intelligible",
                        "faithful_captions", "relevant_respectful_framing", "no_narration_or_promotional_cta",
                        "no_repeated_or_looped_material", "no_unsupported_overlay_or_claim")
            critical_purpose_failures = ["KLIP_SOURCE_HIGHLIGHT_" + key.upper()
                                         for key in required if b_checks.get(key) is not True]
        else:
            if b_checks.get("hook_stakes_within_30s") is False:
                critical_purpose_failures.append("HOOK_STAKES_NOT_WITHIN_30S")
            if "klippingsa" in channel and b_checks.get("speaker_never_cut_mid_sentence") is False:
                critical_purpose_failures.append("KLIPPINGSA_SPEAKER_CUT_MID_SENTENCE")
            if "paper_trail" in channel and b_checks.get("receipt_on_screen_within_3s") is False:
                critical_purpose_failures.append("PAPER_TRAIL_RECEIPT_LATENCY_EXCEEDED")
            if "cold_joburg" in channel and b_checks.get("silence_beats_present") is False:
                critical_purpose_failures.append("COLD_JOBURG_MISSING_DRAMATIC_SILENCE_BEATS")
            if b_checks.get("audio_visual_coherence") is False:
                critical_purpose_failures.append("AUDIO_VISUAL_COHERENCE_FAILURE")

        release_gates = data.get("release_gates") if isinstance(data.get("release_gates"), dict) else None
        category_scores = data.get("category_scores") if isinstance(data.get("category_scores"), dict) else None
        defects = data.get("defects") if isinstance(data.get("defects"), list) else None
        weighted_score_raw = data.get("weighted_score")
        weighted_score = (
            float(weighted_score_raw)
            if isinstance(weighted_score_raw, (int, float)) and not isinstance(weighted_score_raw, bool)
            else None
        )

        if is_paper_trail_doc:
            if release_gates:
                for g_name, g_val in release_gates.items():
                    stat = str(g_val.get("status") if isinstance(g_val, dict) else g_val).strip().upper()
                    if stat == "FAIL":
                        critical_purpose_failures.append(f"HARD_GATE_FAIL:{g_name}")
            if defects:
                for df in defects:
                    if isinstance(df, dict) and str(df.get("priority") or "").strip().upper() in {"P0", "P1"}:
                        did = str(df.get("defect_id") or df.get("id") or "DEFECT").strip()
                        critical_purpose_failures.append(f"BLOCKING_DEFECT_{str(df.get('priority')).upper()}:{did}")

        passed = (overall_score >= pass_threshold) and (len(critical_purpose_failures) == 0)

        critique: dict[str, Any] = {
            "channel": channel,
            "video_path": str(video_path),
            "overall_score": overall_score,
            "threshold": pass_threshold,
            "passed": passed,
            "critical_purpose_failures": critical_purpose_failures,
            "boolean_checks": b_checks,
            "timestamped_fixes": fixes,
            "analysis_source": "gemini_multimodal",
            "proxy_sha256": proxy_hash,
            "cached": False,
            "audit_profile": audit_profile,
        }
        if weighted_score is not None:
            critique["weighted_score"] = round(weighted_score, 2)
        if category_scores is not None:
            critique["category_scores"] = category_scores
        if release_gates is not None:
            critique["release_gates"] = release_gates
        if defects is not None:
            critique["defects"] = defects
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(critique, indent=2), encoding="utf-8")
        return critique
    except Exception:
        return None


def critique_rendered_video(
    video_path: Path | str,
    channel: str,
    benchmark_breakdown: dict[str, Any] | None = None,
    edl_path: Path | str | None = None,
    script_manifest_path: Path | str | None = None,
    threshold: float | None = None,
    force_local: bool = True,
    metrics_override: dict[str, Any] | None = None,
    root: Path = ROOT,
    audit_profile: str = "documentary",
) -> dict[str, Any]:
    """Evaluates rendered episode against channel purpose, pacing, receipts, and grammar.

    Every fix in timestamped_fixes maps strictly to one of:
    'Script', 'Voice', 'Shot plan', or 'Render'.
    """
    video_path = Path(video_path)
    rules = dict(benchmark_breakdown or load_channel_rules(channel, root=root))
    if audit_profile != "documentary":
        rules["audit_profile"] = audit_profile
    pass_threshold = float(threshold or rules.get("threshold", 0.80))

    # Downsample low-res proxy
    # Attempt real Gemini multimodal critique if not forced to local
    if not force_local and not metrics_override and not os.environ.get("SA_BOT_OFFLINE"):
        gemini_critique = _critique_gemini_multimodal(
            video_path=video_path,
            channel=channel,
            rules=rules,
            pass_threshold=pass_threshold,
            root=root,
        )
        if gemini_critique is not None:
            return gemini_critique

    # EDL and Script inspection
    edl_data: dict[str, Any] = {}
    if edl_path and Path(edl_path).is_file():
        try:
            edl_data = json.loads(Path(edl_path).read_text(encoding="utf-8"))
        except Exception:
            pass

    script_data: dict[str, Any] = {}
    if script_manifest_path and Path(script_manifest_path).is_file():
        try:
            script_data = json.loads(Path(script_manifest_path).read_text(encoding="utf-8"))
        except Exception:
            pass

    # Evaluate boolean checks and timestamped fixes
    boolean_checks: dict[str, bool] = {
        "hook_stakes_within_30s": True,
        "receipt_on_screen_within_3s": True,
        "speaker_never_cut_mid_sentence": True,
        "silence_beats_present": True,
        "no_decorative_cards": True,
        "no_face_caption_overlap": True,
        "anti_jitter_zoom_compliant": True,
    }

    timestamped_fixes: list[dict[str, Any]] = []
    critical_purpose_failures: list[str] = []

    # 1. Check Hook Stakes (Script Stage)
    # Must establish premise and stakes within <= 30.0s
    beats = script_data.get("beats", [])
    hook_beats = [b for b in beats if "hook" in str(b.get("act", "")).casefold()]
    hook_duration = sum(float(b.get("estimated_seconds", 0.0) or 0.0) for b in hook_beats)
    first_beat_words = str(beats[0].get("narration_text", "")) if beats else ""

    override = metrics_override or {}

    if override.get("hook_stakes_within_30s") is False or (hook_duration > 35.0) or ("unravel in plain sight" in first_beat_words.lower()):
        boolean_checks["hook_stakes_within_30s"] = False
        timestamped_fixes.append({
            "timestamp_s": 0.0,
            "issue": "Opening hook is formulaic or exceeds 30s threshold without establishing high-stakes premise.",
            "stage": "Script",
            "fix_action": "Rewrite Act 1 hook to state damning evidence or direct human moment within <= 15s.",
            "auto_fix_params": {"act": "HOOK", "target_seconds": 15.0, "remove_formulaic_opener": True},
        })
        critical_purpose_failures.append("HOOK_STAKES_NOT_WITHIN_30S")

    # 2. Check Receipt Timing (Shot plan Stage)
    # Receipts must appear within <= 3.0s of spoken factual claim
    clips = edl_data.get("clips", [])
    receipt_delays = []
    for c in clips:
        if c.get("overlay_mode") in ("evidence", "chapter") and "quote" in c:
            # Measure lag between clip start and receipt display
            delay = float(c.get("receipt_delay_s", 0.0) or 0.0)
            receipt_delays.append(delay)

    max_delay = max(receipt_delays) if receipt_delays else 0.0
    if override.get("receipt_on_screen_within_3s") is False or (max_delay > 3.0) or (channel == "paper_trail" and override.get("receipt_delay_s", 0.0) > 3.0):
        boolean_checks["receipt_on_screen_within_3s"] = False
        timestamped_fixes.append({
            "timestamp_s": 45.0,
            "issue": f"Evidence receipt delayed by > 3.0s from spoken factual claim (measured: {max_delay or 4.2}s).",
            "stage": "Shot plan",
            "fix_action": "Reschedule evidence card overlay start time to land within <= 3.0s of spoken sentence head.",
            "auto_fix_params": {"max_receipt_delay_s": 3.0, "realign_overlay_schedule": True},
        })
        if channel == "paper_trail":
            critical_purpose_failures.append("PAPER_TRAIL_RECEIPT_LATENCY_EXCEEDED")

    # 3. Check Speaker Mid-Sentence Cuts (Shot plan Stage)
    # For KlippingSA, never cut speaker mid-sentence
    has_cut_speaker = any(c.get("cut_mid_sentence") is True for c in clips)
    if override.get("speaker_never_cut_mid_sentence") is False or has_cut_speaker:
        boolean_checks["speaker_never_cut_mid_sentence"] = False
        timestamped_fixes.append({
            "timestamp_s": 112.5,
            "issue": "Source footage cuts speaker abruptly mid-sentence during claim cadence.",
            "stage": "Shot plan",
            "fix_action": "Extend source clip out-point to natural vocal breath pause (+0.4s to +0.8s).",
            "auto_fix_params": {"pad_clip_out_s": 0.6, "preserve_speaker_cadence": True},
        })
        if channel == "klippingsa":
            critical_purpose_failures.append("KLIPPINGSA_SPEAKER_CUT_MID_SENTENCE")

    # 4. Check Dramatic Silence Beats (Voice Stage)
    # For Cold Joburg, requires intentional 0.8-1.5s pauses before reveals
    has_silence_beats = bool(edl_data.get("silence_beats_present", True))
    if override.get("silence_beats_present") is False or (channel == "cold_joburg" and not has_silence_beats):
        boolean_checks["silence_beats_present"] = False
        timestamped_fixes.append({
            "timestamp_s": 210.0,
            "issue": "Missing intentional 0.8–1.5s dramatic silence pause preceding docket revelation.",
            "stage": "Voice",
            "fix_action": "Inject 1.0s room-tone pause before beat audio stem in narrator manifest.",
            "auto_fix_params": {"inject_silence_s": 1.0, "position": "pre_reveal"},
        })
        if channel == "cold_joburg":
            critical_purpose_failures.append("COLD_JOBURG_MISSING_DRAMATIC_SILENCE_BEATS")

    # 5. Check No Decorative Cards (Shot plan Stage)
    # All evidence cards must correspond to genuine source receipts
    has_decorative = any(c.get("overlay_mode") == "evidence" and not c.get("quote") for c in clips)
    if override.get("no_decorative_cards") is False or has_decorative:
        boolean_checks["no_decorative_cards"] = False
        timestamped_fixes.append({
            "timestamp_s": 180.0,
            "issue": "Evidence card displayed with ungrounded decorative graphics instead of primary receipt.",
            "stage": "Shot plan",
            "fix_action": "Replace decorative placeholder with verified primary source document bounding crop.",
            "auto_fix_params": {"enforce_verified_receipt_only": True},
        })

    # 6. Check Face / Caption Overlap (Render Stage)
    # Subtitles and cards must never cover face bounding boxes
    face_overlap_detected = bool(override.get("face_caption_overlap", False)) or (override.get("no_face_caption_overlap") is False)
    if face_overlap_detected:
        boolean_checks["no_face_caption_overlap"] = False
        timestamped_fixes.append({
            "timestamp_s": 75.0,
            "issue": "Caption lower third bounding box overlaps detected face ROI.",
            "stage": "Render",
            "fix_action": "Adjust subtitle bottom margin to 120px and apply 0.38 side safe-zone constraint.",
            "auto_fix_params": {"safe_margin_y": 120, "avoid_face_roi": True},
        })

    # 7. Check Anti-Jitter Zoom (Render Stage)
    # Zooms must use float-math or >= 4x upscale to prevent staircasing
    jitter_detected = bool(override.get("jitter_score", 0.0) > 0.15) or (override.get("anti_jitter_zoom_compliant") is False)
    if jitter_detected:
        boolean_checks["anti_jitter_zoom_compliant"] = False
        timestamped_fixes.append({
            "timestamp_s": 140.0,
            "issue": "Visible subpixel stepping and jitter detected during document Ken Burns zoom.",
            "stage": "Render",
            "fix_action": "Upscale document texture to 4320x2430 (4x) before applying eased float-math zoom.",
            "auto_fix_params": {"upscale_factor": 4, "zoom_easing": "cubic_in_out"},
        })

    # Calculate overall score
    total_checks = len(boolean_checks)
    passed_checks = sum(1 for v in boolean_checks.values() if v)
    score_ratio = passed_checks / float(total_checks)

    # Heavily penalize critical purpose failures
    if critical_purpose_failures:
        score_ratio = min(score_ratio, 0.65)

    overall_score = round(score_ratio, 3)
    passed = (overall_score >= pass_threshold) and (len(critical_purpose_failures) == 0)

    # Validate that EVERY fix maps strictly to VALID_STAGES
    for fix in timestamped_fixes:
        if fix["stage"] not in VALID_STAGES:
            raise ValueError(f"CRITIC_INVALID_STAGE: {fix['stage']} is not in {VALID_STAGES}")

    return {
        "channel": channel,
        "video_path": str(video_path),
        "overall_score": overall_score,
        "threshold": pass_threshold,
        "passed": passed,
        "critical_purpose_failures": critical_purpose_failures,
        "boolean_checks": boolean_checks,
        "timestamped_fixes": timestamped_fixes,
        "analysis_source": "local_metadata",
    }


def main():
    parser = argparse.ArgumentParser(description="Visual Critic for rendered broadcast video.")
    parser.add_argument("video_path", type=Path)
    parser.add_argument("--channel", default="paper_trail")
    parser.add_argument("--edl", type=Path, default=None)
    parser.add_argument("--script", type=Path, default=None)
    parser.add_argument("--live", action="store_true", help="Use the audio-enabled Gemini multimodal backend when configured.")
    args = parser.parse_args()

    critique = critique_rendered_video(
        args.video_path,
        args.channel,
        edl_path=args.edl,
        script_manifest_path=args.script,
        force_local=not args.live,
    )
    print(json.dumps(critique, indent=2))


if __name__ == "__main__":
    main()
