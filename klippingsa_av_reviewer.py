"""Opt-in, bounded free-tier audiovisual critic for the existing review loop."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request

import klippingsa_gemini_pool
from klippingsa_daily_slots import remaining_timeout

_UNAVAILABLE_OBSERVATION_RE = re.compile(
    r"\b(?:false|no|none|unavailable|not observed|cannot|could not|couldn't|missing|silent only|unplayable)\b",
    re.I,
)


def _parse_seconds(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d+(?::\d{1,2}){1,2}(?:\.\d+)?", text):
            parts = [float(part) for part in text.split(":")]
            if len(parts) == 2:
                return parts[0] * 60.0 + parts[1]
            return parts[0] * 3600.0 + parts[1] * 60.0 + parts[2]
        if re.fullmatch(r"\d+(?:\.\d+)?s?", text):
            return float(text[:-1] if text.endswith("s") else text)
    return value


def _auto_resolve_commentary_freezes(normalized: dict, media: dict) -> dict:
    """Resolve measured freeze findings falling inside declared host commentary_card_spans."""
    if not isinstance(normalized, dict) or not isinstance(media, dict):
        return normalized
    brief = media.get("editorial_brief")
    spans_raw = brief.get("commentary_card_spans") if isinstance(brief, dict) else None
    if not isinstance(spans_raw, list) or not spans_raw:
        return normalized
    spans: list[tuple[float, float]] = []
    for sp in spans_raw:
        if isinstance(sp, dict):
            s_v, e_v = sp.get("start"), sp.get("end")
        elif isinstance(sp, (list, tuple)) and len(sp) >= 2:
            s_v, e_v = sp[0], sp[1]
        else:
            continue
        try:
            sf, ef = float(s_v), float(e_v)
            if math.isfinite(sf + ef) and ef > sf:
                spans.append((sf, ef))
        except (TypeError, ValueError):
            continue
    if not spans:
        return normalized
    existing = normalized.get("context_resolutions")
    res_list = [str(x) for x in existing] if isinstance(existing, list) else []
    seen = set(res_list)
    for f_row in media.get("findings") or []:
        if not isinstance(f_row, dict):
            continue
        fid = str(f_row.get("id") or "").strip()
        fkind = str(f_row.get("kind") or "").strip().lower()
        if not fid or (fkind != "freeze" and ":freeze:" not in fid.lower()):
            continue
        try:
            fs = float(f_row.get("start"))
            fe = float(f_row.get("end"))
        except (TypeError, ValueError):
            continue
        if any(fe >= cs - 0.5 and fs <= ce + 0.5 for cs, ce in spans):
            if fid not in seen:
                res_list.append(fid)
                seen.add(fid)
    if res_list:
        normalized["context_resolutions"] = res_list
    return normalized


def _normalize_response(raw_response, *, duration_seconds=None):
    if not isinstance(raw_response, dict):
        return raw_response
    normalized = dict(raw_response)
    if normalized.get("hard_gate_failures") is None and normalized.get("status") == "PASS":
        normalized["hard_gate_failures"] = []
    if isinstance(normalized.get("hard_gate_checks"), dict):
        coerced_checks = {}
        for c_key, c_val in normalized["hard_gate_checks"].items():
            if isinstance(c_val, str):
                up_val = c_val.strip().upper()
                coerced_checks[c_key] = up_val if up_val in ("PASS", "FAIL", "UNKNOWN") else c_val
            else:
                coerced_checks[c_key] = c_val
        normalized["hard_gate_checks"] = coerced_checks
    for obs_key, summary_key in (("video_observed", "video_summary"), ("audio_observed", "audio_summary")):
        raw_val = normalized.get(obs_key)
        if isinstance(raw_val, str):
            text = raw_val.strip()
            if text and not _UNAVAILABLE_OBSERVATION_RE.search(text):
                normalized.setdefault(summary_key, text)
                normalized[obs_key] = True
            else:
                normalized[obs_key] = False
    dur = None
    if isinstance(duration_seconds, (int, float)) and not isinstance(duration_seconds, bool):
        if math.isfinite(float(duration_seconds)) and float(duration_seconds) > 0:
            dur = float(duration_seconds)
    observations = normalized.get("observations")
    if isinstance(observations, list):
        copied = []
        for item in observations:
            if isinstance(item, dict):
                row = dict(item)
                if "start" in row:
                    row["start"] = _parse_seconds(row["start"])
                if "end" in row:
                    row["end"] = _parse_seconds(row["end"])
                s_val, e_val = row.get("start"), row.get("end")
                if (
                    isinstance(s_val, (int, float)) and not isinstance(s_val, bool)
                    and isinstance(e_val, (int, float)) and not isinstance(e_val, bool)
                    and math.isfinite(float(s_val)) and math.isfinite(float(e_val))
                ):
                    start_f, end_f = float(s_val), float(e_val)
                    if start_f > end_f:
                        start_f, end_f = end_f, start_f
                    if dur is not None:
                        if dur < end_f <= dur + 2.5:
                            end_f = round(dur, 2)
                        if start_f == end_f and 0.0 <= start_f <= dur:
                            end_f = min(round(dur, 2), round(start_f + 0.5, 2))
                            if start_f >= end_f:
                                start_f = max(0.0, round(end_f - 0.5, 2))
                    row["start"] = start_f
                    row["end"] = end_f
                copied.append(row)
            else:
                copied.append(item)
        normalized["observations"] = copied
    if isinstance(normalized.get("scores"), dict):
        coerced_scores = dict(normalized["scores"])
        for s_key, s_val in list(coerced_scores.items()):
            if isinstance(s_val, str):
                m_num = re.fullmatch(r"\s*(\d+(?:\.\d+)?)(?:\s*/\s*\d+(?:\.\d+)?)?\s*", s_val)
                if m_num:
                    num = float(m_num.group(1))
                    coerced_scores[s_key] = int(num) if num.is_integer() else num
        normalized["scores"] = coerced_scores
    return normalized


def _needs_harsh_integrity_retry(raw_response, *, duration_seconds, rubric_maxima, required_hard_checks=None):
    """Return a targeted correction hint when a Harsh multimodal response has null/invalid scores, timestamps, or hard_gate_checks."""
    norm = _normalize_response(raw_response, duration_seconds=duration_seconds)
    if not isinstance(norm, dict) or norm.get("video_observed") is not True or norm.get("audio_observed") is not True:
        return None
    missing_scores = []
    scores = norm.get("scores") if isinstance(norm.get("scores"), dict) else {}
    for key, maximum in (rubric_maxima or {}).items():
        val = scores.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or not (0 <= float(val) <= float(maximum)):
            missing_scores.append(f"{key}(0-{maximum})")
    bad_timestamps = []
    dur = float(duration_seconds) if isinstance(duration_seconds, (int, float)) and not isinstance(duration_seconds, bool) and float(duration_seconds) > 0 else None
    observations = norm.get("observations")
    if not isinstance(observations, list) or not observations:
        bad_timestamps.append("missing non-empty observations[]")
    else:
        for idx, obs in enumerate(observations):
            if not isinstance(obs, dict) or not str(obs.get("text") or "").strip():
                bad_timestamps.append(f"obs[{idx}] missing text")
                continue
            s_val, e_val = obs.get("start"), obs.get("end")
            if (
                isinstance(s_val, bool) or not isinstance(s_val, (int, float))
                or isinstance(e_val, bool) or not isinstance(e_val, (int, float))
                or not math.isfinite(float(s_val) + float(e_val))
                or not (0.0 <= float(s_val) < float(e_val) <= ((dur + 0.05) if dur is not None else float("inf")))
            ):
                bad_timestamps.append(f"obs[{idx}]({s_val}..{e_val})")
    missing_checks = []
    if required_hard_checks:
        checks = norm.get("hard_gate_checks") if isinstance(norm.get("hard_gate_checks"), dict) else {}
        for req_k in required_hard_checks:
            c_val = checks.get(req_k)
            if not isinstance(c_val, str) or c_val.strip().upper() not in ("PASS", "FAIL", "UNKNOWN"):
                missing_checks.append(str(req_k))
    hints = []
    if missing_scores:
        hints.append("Supply integer scores for ALL categories missing/invalid: " + ", ".join(missing_scores))
    if bad_timestamps:
        bounds = f"0.00 <= start < end <= {dur:.2f}" if dur is not None else "0.00 <= start < end"
        hints.append(f"Fix invalid observation timestamps ({', '.join(bad_timestamps[:3])}) so every observation has numeric floats within VIDEO 2 bounds ({bounds})")
    if missing_checks:
        hints.append(f'Include top-level JSON object "hard_gate_checks" with PASS/FAIL/UNKNOWN for ALL required keys: {", ".join(missing_checks)}')
    return "; ".join(hints) if hints else None


def _load_or_build_clipped_sa_benchmark_profile(benchmark_url: str, *, key: str, model: str, storage, deadline) -> dict | None:
    """Load cached Clipped SA calibration profile or have Pro watch the benchmark URL alone once."""
    if not benchmark_url:
        return None
    persist_root = str(os.environ.get('KLIPPINGSA_PERSIST_ROOT') or '').strip()
    cache_candidates = []
    if persist_root:
        cache_candidates.append(Path(persist_root) / 'state' / 'clipped_sa_benchmark_profile.json')
    repo_profile_path = Path(__file__).resolve().parent / 'styles' / 'klippingsa' / 'clipped_sa_benchmark_profile.json'
    cache_candidates.append(repo_profile_path)
    if getattr(storage, 'root', None) is not None:
        cache_candidates.append(Path(storage.root) / 'styles' / 'klippingsa' / 'clipped_sa_benchmark_profile.json')

    for cand in cache_candidates:
        try:
            if cand.is_file():
                obj = json.loads(cand.read_text(encoding='utf-8'))
                if (
                    isinstance(obj, dict)
                    and obj.get('benchmark_url') == benchmark_url
                    and obj.get('video_observed') is True
                    and obj.get('audio_observed') is True
                    and isinstance(obj.get('calibrated_rubric_anchor'), dict)
                ):
                    return obj
        except (OSError, ValueError, TypeError):
            continue

    if not key or not model:
        return None
    cal_prompt = (
        'Watch AND LISTEN completely to this real Clipped SA YouTube long-form benchmark episode. '
        'Return JSON only capturing its South African 16:9 viral podcast craftsmanship as an 84/100 calibration anchor '
        '(A:20 hook/tension, B:20 editing/rhythm, C:15 voice/host presence, D:15 story clarity, E:15 captions/overlays/thumbnail, F:10 audio/SFX mix, G:5 polish). '
        'Required JSON keys: video_observed (boolean), audio_observed (boolean), episode_summary (str), '
        'cold_open_craft (str), pacing_and_visual_rhythm (str), subtitle_and_overlay_craft (str), audio_design (str), '
        'calibrated_rubric_anchor (object with keys A..G ints summing around 84), '
        'what_beats_clipped_sa (list of concise strings), what_fails_below_clipped_sa (list of concise strings).'
    )
    gen_cfg = {
        'temperature': 0.1,
        'maxOutputTokens': 4096,
        'responseMimeType': 'application/json',
    }
    if '2.5-pro' in model.lower():
        gen_cfg['thinkingConfig'] = {'thinkingBudget': 4096}
    elif 'pro' in model.lower():
        gen_cfg['thinkingConfig'] = {'thinkingLevel': 'MEDIUM'}
    body_dict = {
        'contents': [{'parts': [{'text': cal_prompt}, {'fileData': {'fileUri': benchmark_url}}]}],
        'generationConfig': gen_cfg,
    }
    try:
        if klippingsa_gemini_pool.has_key_pool():
            raw, used_m, _used_k = klippingsa_gemini_pool.generate_content(
                body_dict,
                primary_key=key,
                timeout=remaining_timeout(deadline, 150),
            )
            model = used_m
        else:
            body = json.dumps(body_dict).encode('utf-8')
            req = urllib.request.Request(
                f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                data=body,
                headers={'Content-Type': 'application/json', 'x-goog-api-key': key},
            )
            with urllib.request.urlopen(req, timeout=remaining_timeout(deadline, 150)) as conn:
                raw = json.load(conn)
        content = ''.join(
            p.get('text', '')
            for c in raw.get('candidates', [])
            for p in c.get('content', {}).get('parts', [])
            if not p.get('thought')
        )
        parsed = json.loads(content)
        if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
            parsed = parsed[0]
        if (
            not isinstance(parsed, dict)
            or parsed.get('video_observed') is not True
            or parsed.get('audio_observed') is not True
            or not isinstance(parsed.get('calibrated_rubric_anchor'), dict)
        ):
            return None
        profile = {
            **parsed,
            'benchmark_url': benchmark_url,
            'model_used': model,
            'watched_at_utc': datetime.now(timezone.utc).isoformat(),
        }
        payload_txt = json.dumps(profile, ensure_ascii=False, indent=2)
        write_targets = [repo_profile_path]
        if persist_root:
            write_targets.append(Path(persist_root) / 'state' / 'clipped_sa_benchmark_profile.json')
        for out_p in write_targets:
            try:
                out_p.parent.mkdir(parents=True, exist_ok=True)
                tmp_p = out_p.with_suffix('.tmp')
                tmp_p.write_text(payload_txt, encoding='utf-8')
                tmp_p.replace(out_p)
            except OSError:
                continue
        return profile
    except (OSError, ValueError, TypeError, urllib.error.URLError, RuntimeError):
        return None


def reviewer(storage, *, channel, free_tier_authorized=False, free_transcript_fallback=False):
    if channel != 'klippingsa' or free_tier_authorized is not True:
        raise ValueError('Explicit KlippingSA free-tier review admission required')

    gemini_outage = None

    def inspect(media):
        nonlocal gemini_outage
        deadline = media.get('review_deadline')
        if media.get('channel') != channel:
            raise ValueError('Audiovisual review channel mismatch')
        video, audio = (storage.input(media[key]) for key in ('video_path', 'audio_path'))
        for path, key in ((video, 'video_sha256'), (audio, 'audio_sha256')):
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != media[key]:
                    raise ValueError('Actual review input changed')
        harsh_gate = os.environ.get('SA_BOT_KLIPPINGSA_HARSH_AV_GATE') == '1'
        is_long_media = media.get('kind') == 'long' and float(media.get('duration_seconds') or 0) > 120.0
        credentials = {}
        try:
            from dotenv import dotenv_values
            credentials = dotenv_values(storage.root / '.env')
        except Exception:
            credentials = {}
        paid_authorized = os.environ.get('SA_BOT_KLIPPINGSA_PAID_GEMINI') == '1'
        paid_key = str(os.environ.get('KLIPPINGSA_PAID_GEMINI_API_KEY') or credentials.get('KLIPPINGSA_PAID_GEMINI_API_KEY') or '').strip()
        pro_long_mode = bool(harsh_gate and is_long_media and paid_authorized and paid_key)
        proxy_name = (
            media['kind'] + '_' + media['video_sha256'] + '_pro720_audio_enabled_review_proxy.mp4'
            if pro_long_mode
            else media['kind'] + '_' + media['video_sha256'] + '_long480_audio_enabled_review_proxy.mp4'
            if (harsh_gate and is_long_media)
            else media['kind'] + '_' + media['video_sha256'] + '_hq720_audio_enabled_review_proxy.mp4'
            if harsh_gate
            else media['kind'] + '_' + media['video_sha256'] + '_audio_enabled_review_proxy.mp4'
        )
        proxy = audio.parent / proxy_name
        if not proxy.exists():
            if pro_long_mode:
                vf_spec = 'fps=3,scale=720:-2'
                crf_spec = '27'
                ab_spec = '64k'
            elif harsh_gate and is_long_media:
                vf_spec = 'fps=2,scale=480:-2'
                crf_spec = '31'
                ab_spec = '48k'
            elif harsh_gate:
                vf_spec = 'fps=8,scale=720:-2'
                crf_spec = '26'
                ab_spec = '64k'
            else:
                vf_spec = 'fps=8,scale=480:-2'
                crf_spec = '28'
                ab_spec = '64k'
            command = ['ffmpeg', '-nostdin', '-n', '-v', 'error', '-xerror', '-threads', '1',
                '-filter_threads', '1', '-i', str(video), '-vf', vf_spec,
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', crf_spec, '-threads', '1',
                '-c:a', 'aac', '-b:a', ab_spec, '-ac', '1', '-ar', '16000', str(proxy)]
            result = subprocess.run(command, capture_output=True, timeout=remaining_timeout(deadline, 180))
            if result.returncode:
                raise ValueError('Audio-enabled audiovisual proxy failed')
            max_proxy_bytes = 28_000_000 if pro_long_mode else 11_000_000
            if (harsh_gate or is_long_media) and proxy.stat().st_size > max_proxy_bytes:
                proxy.unlink(missing_ok=True)
                fb_vf = 'fps=2,scale=540:-2' if pro_long_mode else ('fps=2,scale=360:-2' if is_long_media else 'fps=8,scale=480:-2')
                fb_crf = '30' if pro_long_mode else ('33' if is_long_media else '28')
                fb_ab = '48k' if pro_long_mode else ('32k' if is_long_media else '64k')
                command_fb = ['ffmpeg', '-nostdin', '-n', '-v', 'error', '-xerror', '-threads', '1',
                    '-filter_threads', '1', '-i', str(video), '-vf', fb_vf,
                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', fb_crf, '-threads', '1',
                    '-c:a', 'aac', '-b:a', fb_ab, '-ac', '1', '-ar', '16000', str(proxy)]
                if subprocess.run(command_fb, capture_output=True, timeout=remaining_timeout(deadline, 180)).returncode:
                    raise ValueError('Audio-enabled audiovisual proxy failed')
        if not pro_long_mode and proxy.stat().st_size > 12_000_000:
            raise ValueError('Audiovisual review exceeds bounded inline budget')
        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
            '-of', 'json', str(proxy)], capture_output=True, timeout=remaining_timeout(deadline, 30))
        if probe.returncode:
            raise ValueError('Actual review proxy probe failed')
        observed_proxy = json.loads(probe.stdout)
        if (not any(s.get('codec_type') == 'audio' for s in observed_proxy.get('streams', []))
                or abs(float(observed_proxy['format']['duration']) - media['duration_seconds']) > .20):
            raise ValueError('Review proxy must preserve complete audio and video duration')
        pool_active = klippingsa_gemini_pool.has_key_pool(env_file=storage.root / '.env')
        free_key = os.environ.get('GEMINI_API_KEY') or credentials.get('GEMINI_API_KEY')
        key = paid_key if (paid_authorized and paid_key) else free_key
        if not key and pool_active:
            pool_keys = klippingsa_gemini_pool.get_api_keys(env_file=storage.root / '.env')
            key = pool_keys[0] if pool_keys else ''
        if not key:
            return {'status': 'HOLD', 'reason': 'FREE_MULTIMODAL_CREDENTIAL_UNAVAILABLE'}
        from klippingsa_model_policy import flash_models
        available = json.loads(storage.input('reports/provider_readiness.json').read_text(encoding='utf-8'))
        allowed = flash_models(available['flash_models_ge3'])
        preferred = (('gemini-3.1-pro-preview', 'gemini-2.5-pro', 'gemini-3-flash-preview', 'gemini-3.1-flash-lite-preview', 'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.1-flash-lite')
                     if pro_long_mode
                     else ('gemini-3-flash-preview', 'gemini-3.1-flash-lite-preview', 'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.1-flash-lite')
                     if (paid_authorized and paid_key)
                     else ('gemini-3.1-flash-lite', 'gemini-3-flash-preview'))
        choices = [m for m in preferred if (m in allowed or (pro_long_mode and m in ('gemini-3.1-pro-preview', 'gemini-2.5-pro')))]
        override_model = str(os.environ.get('SA_BOT_KLIPPINGSA_AV_REVIEW_MODEL') or '').strip()
        if harsh_gate and override_model and re.match(r'^gemini-(?:2\.5-pro|3(?:\.\d+)?|[4-9](?:\.\d+)?)', override_model, re.I):
            if (paid_authorized and paid_key) or override_model in allowed:
                choices = [override_model] + [m for m in choices if m != override_model]
        if not choices:
            return {'status': 'HOLD', 'reason': 'FLASH_GE3_MODEL_UNAVAILABLE'}
        benchmark_url = str(os.environ.get('SA_BOT_KLIPPINGSA_LONG_BENCHMARK_URL', 'https://www.youtube.com/watch?v=kOZtjpSYaJ0') or '').strip()
        benchmark_profile = (
            _load_or_build_clipped_sa_benchmark_profile(
                benchmark_url,
                key=key,
                model=choices[0],
                storage=storage,
                deadline=deadline,
            )
            if (harsh_gate and is_long_media and pro_long_mode and benchmark_url)
            else None
        )
        prompt = ('Watch AND LISTEN to this complete unpublished KlippingSA video. Return JSON only. '
            'This entertainment edit uses attributed source clips; allegations are not established facts. '
            'Inspect actual audio and pictures. Never approve from a script or pretend to hear unavailable audio. '
            'Return status PASS/HOLD, video_observed (boolean: true ONLY if actual video was observed, else false), '
            'audio_observed (boolean: true ONLY if actual audio was heard, else false), '
            'video_summary (short string), audio_summary (short string), observations '
            '[{start,end,text,severity,corrective_action,automatically_repairable}] '
            '(ALWAYS include at least 2 concrete timestamped observations verifying key moments of the actual video/audio even on a PASS, using severity "low" for verification/polish notes) '
            'where start and end are numeric float TOTAL SECONDS (e.g. 0.0, 3.5, 192.0 for 3m12s — NEVER MM:SS strings or MM.SS decimals like 3.12). '
            + f'Exact video duration is {float(media["duration_seconds"]):.2f}s; every observation MUST satisfy 0 <= start < end <= {float(media["duration_seconds"]):.2f}. '
            + 'Also return hard_gate_failures, scores (A through G), and context_resolutions (IDs of measured '
            'freeze/silence intervals when clearly intentional). For every entry in Deterministic intervals with '
            'needs_context=true (e.g., natural conversational pauses, profanity audio dips, or steady interview camera angles), '
            'inspect that timestamp and include its exact id string in context_resolutions whenever it is natural/acceptable '
            'rather than a broken render or dead-air bug. Whenever Deterministic intervals lists a needs_context=true id '
            '(e.g. "long:freeze:0" or "long:silence:0") that you observe is intentional or natural conversation rather than a '
            'broken render, copy its exact id string verbatim into context_resolutions. Unknown scores must be null. '
            'Identity cannot be confirmed without an owner/reference comparison; do not invent it. '
            'Do not use low-rate sampling to certify fine motion. Give real output timestamps. '
            'Rubric maxima: ' + json.dumps(media['rubric_maxima']) + '. Categories: '
            + json.dumps(media['rubric_labels']) + '. Deterministic intervals: ' + json.dumps(media['findings']))
        if harsh_gate:
            try:
                harsh_min = max(60, min(95, int(float(os.environ.get('SA_BOT_KLIPPINGSA_HARSH_AV_MIN_SCORE') or 80))))
            except (TypeError, ValueError):
                harsh_min = 80
            low_cutoff = max(55, harsh_min - 15)
            if is_long_media:
                target_label = 'THE ATTACHED KLIPPINGSA EPISODE' if benchmark_profile else 'VIDEO 2'
                thumb_label = 'THE ATTACHED THUMBNAIL' if benchmark_profile else 'VIDEO 2 THUMBNAIL'
                if benchmark_profile:
                    compact_profile = {
                        k: benchmark_profile.get(k)
                        for k in (
                            'episode_summary',
                            'cold_open_craft',
                            'pacing_and_visual_rhythm',
                            'subtitle_and_overlay_craft',
                            'audio_design',
                            'calibrated_rubric_anchor',
                            'what_beats_clipped_sa',
                            'what_fails_below_clipped_sa',
                        )
                        if benchmark_profile.get(k) is not None
                    }
                    prompt += (
                        f' CLIPPED SA WATCHED BENCHMARK CALIBRATION (directly watched & listened by '
                        f'{benchmark_profile.get("model_used")} from {benchmark_url}, anchored at 84/100): '
                        + json.dumps(compact_profile, ensure_ascii=False)
                        + f' HARSH CLIPPED SA LONG-FORM QUALITY BAR ({harsh_min}+): Grade {target_label} and {thumb_label} '
                          'strictly against that directly watched Clipped SA standard (remember KlippingSA uses its own original '
                          'dark-gold KLIPPING SA brand and 16:9 long-form uses natural conversational pacing rather than frantic Shorts cuts). '
                    )
                else:
                    prompt += (
                        f' HARSH CLIPPED SA LONG-FORM QUALITY BAR ({harsh_min}+): '
                        'STEP 1: Watch and listen to VIDEO 1 (the real Clipped SA benchmark) FIRST to calibrate the South African 16:9 standard '
                        '(podcast drama/conflict/revelations, tight cold-open tension, slick branded bumper motion, conversational pacing with periodic '
                        'visual rhythm changes and contextual inserts, clean outro, high-CTR dual-expression thumbnail with complete provocative quote). '
                        'Remember KlippingSA uses its own original dark-gold KLIPPING SA brand (never copy Clipped SA logos/assets) and 16:9 long-form '
                        'uses natural conversational pacing rather than frantic Shorts cuts. '
                        'STEP 2: Now ruthlessly grade VIDEO 2 (our KlippingSA episode) and VIDEO 2 THUMBNAIL against Video 1. '
                    )
                prompt += (
                    'For Category C (Voice identity and narration): KlippingSA long-form uses real South African hosts/guests with NO AI voiceover narration, '
                    'so grade Category C on host/guest vocal presence, mic clarity, and engaging conversational delivery (do NOT penalize Category C just for having no AI narrator). '
                    'For Category F (Sound and music, max 10): KlippingSA long-form uses clean studio conversation with a subtle cold-open bed and crisp bumper/insert SFX '
                    '(NOT continuous loud background music during dialogue), so grade Category F as an integer 0..10 on vocal clarity, loudness consistency, clean bumper/SFX sound design, and absence of hum/clipping. '
                    f'All observations timestamps MUST strictly reference {target_label} (0.00 to {float(media["duration_seconds"]):.2f}s)'
                    + ('' if benchmark_profile else ' — NEVER cite Video 1 (benchmark) timestamps')
                    + '. '
                    + f'Include {thumb_label} evaluation in video_summary (or inside an observation timestamped strictly within {target_label}, 0.00..{float(media["duration_seconds"]):.2f}s); NEVER emit null timestamps'
                    + ('. ' if benchmark_profile else ' or VIDEO 1 benchmark timestamps in observations. ')
                    + f'{harsh_min}+ means a real South African Clipped SA viewer would genuinely click the thumbnail and watch through; {low_cutoff}-{harsh_min - 1} means needs rework; <{low_cutoff} is weak. '
                    + (
                        f'BENCHMARK CALIBRATION: Treat the watched Clipped SA benchmark ({benchmark_url}) as 84/100 on this rubric (pass threshold = {harsh_min}). '
                        if benchmark_profile
                        else f'BENCHMARK CALIBRATION: Treat VIDEO 1 (the real Clipped SA benchmark kOZtjpSYaJ0) as 84/100 on this rubric (pass threshold = {harsh_min}). '
                    )
                    + f'When {target_label} has zero hard-gate failures, clean native 16:9 1080p studio/creator visuals, readable active-word subtitles, '
                    'smooth branded bumper/outro, and matches or beats the Clipped SA standard in viewer watchability, score it honestly in the 80-92 range '
                    'rather than applying an unanchored 70-point ceiling. '
                    'SCORE BELOW 70 AND RETURN status "HOLD" WHENEVER: (a) boring solo lifestyle vlog with no drama/conflict/debate, '
                    '(b) disconnected/repetitive cold open or buzzing hum audio, (c) generic static slide or robotic beep bumper, '
                    '(d) >30s dead static camera with zero visual rhythm changes or context cutouts, or (e) weak, dark, or broken sentence-fragment thumbnail quote. '
                    f'NON-NEGOTIABLE CLEAN BROADCAST FAIL GATES (RETURN status "HOLD" AND SCORE <= 45 IF ANY PRESENT IN {target_label}): '
                    '(1) Blurred or black 9:16 vertical pillarboxes inside the 16:9 frame or thumbnail; '
                    '(2) Third-party repost/clip-hub watermarks (e.g., "Sip & Relax", TikTok @handles, livestream HUDs) or promo ads ("ONLY 750 RAND" etc.) — note that the original podcast studio\'s own small corner logo matching the attributed source episode is normal studio branding, NOT a third-party watermark; '
                    '(3) Persistent non-dismissing fan comment/tweet boxes remaining on screen across scenes or covering faces/subtitles; '
                    '(4) Repeatedly mangled South African proper nouns in subtitles (e.g., "St. Bougie" instead of "Cyan Boujee"); '
                    '(5) Microscopic/unreadable overlay text on phone screens; '
                    '(6) Any copyrighted corporate streaming/TV network footage, movie/series scenes, or official trailers (Netflix, AfricaOnNetflix, Showmax, DStv, Mzansi Magic, SABC, official music videos) — severe copyright strike risk; '
                    '(7) Any spoken or visual creator product promotion, skincare/hair/wig/merch demonstration, sponsor read ("sponsored by", "use my code", "link in description", pitching their own product before discussing the drama), or unedited YouTuber channel intro ("Hey guys welcome back to my channel") — NEVER treat product demos or mid-roll sponsorships as intentional segments; ALWAYS return status "HOLD" and score <= 45! '
                    'When video_observed=true and audio_observed=true, you MUST supply an integer score for ALL 7 rubric categories A, B, C, D, E, F, and G (never return null for any category when you observed both video and audio). '
                    f'Return status "HOLD" whenever total score < {harsh_min} or any major/critical issue exists.')
                if isinstance(media.get("editorial_brief"), dict):
                    prompt += (
                        ' EDITORIAL INTENT BRIEF (WHAT THIS UPGRADE IS AIMING TO ACHIEVE): '
                        + json.dumps(media["editorial_brief"], ensure_ascii=False)
                        + f' Evaluate specifically whether {target_label} achieves those goals compared to Clipped SA: '
                          'sharpness (1080p vs blurry 360p), crisp readable active-word 16:9 subtitles, broadcast ORIGINAL SOURCE card with thumbnail, '
                          'genuine proof-verified bordered PiP receipts (NOTE: if verified_receipt_count or verified_cutout_count is 0, that is intentional because strict visual verification >=0.85 dropped unverified claims rather than inventing visuals — never penalize for honest omissions!), '
                          'clean white-outlined celebrity/guest cutouts, and restrained non-spammed bass drops. '
                          'If commentary_card_spans is listed in editorial_brief, those dark-gold host commentary cards (with animated progress bar and Lwazi voiceover) are intentional broadcast transitions — NEVER penalize them as single static shots or freeze glitches, and include any overlapping long:freeze:* IDs in context_resolutions. '
                          'Include concrete notes on these in your observations/summary.'
                    )
            else:
                prompt += (f' HARSH CLIPPED SA QUALITY BAR ({harsh_min}+): Grade strictly as a top South African podcast Shorts editor. '
                    f'{harsh_min}+ means ready for viral publication; {low_cutoff}-{harsh_min - 1} means needs rework; <{low_cutoff} is weak. Dock sharply for mid-thought starts, '
                    'missing cold-viewer context, low vocal energy, incomplete payoff, turned-away/back-of-head angles, table clutter, '
                    'awkward static holds >4s, captions clipped by bottom UI or misspelled ASR words/names. '
                    'DOCK BELOW 75 AND RETURN status "HOLD" WHENEVER: (a) subtitles or top hook text are microscopic, tiny serif bitmap fonts, or hard to read on mobile, '
                    '(b) source visuals are black-and-white, grayscale, or heavily halftone-filtered compilation footage, or '
                    '(c) the clip is a boring solo unboxing/product-promo monologue without authentic South African podcast drama, debate, or comedy. '
                    'When video_observed=true and audio_observed=true, you MUST supply an integer score for ALL 7 rubric categories A, B, C, D, E, F, and G. '
                    f'Return status "HOLD" whenever total score < {harsh_min} or any major/critical issue exists, with concrete corrective_action notes.')
        if media.get("required_hard_checks"):
            example_checks = {str(k): "PASS" for k in media["required_hard_checks"]}
            prompt += (' MANDATORY TOP-LEVEL JSON FIELD "hard_gate_checks": you MUST return a JSON object mapping EVERY key in '
                       + json.dumps(media["required_hard_checks"])
                       + ' to "PASS", "FAIL", or "UNKNOWN" (example format: "hard_gate_checks": '
                       + json.dumps(example_checks)
                       + '). NEVER omit "hard_gate_checks" or return null for it. Every PASS requires actual audio and video evidence. Report misleading edits, '
                         "misidentification, wrong captions or audio, privacy violations, and allegations presented "
                         "as fact in hard_gate_failures. Treat aesthetic observations as polish.")
        uploaded_review_file = None
        if not pool_active:
            if pro_long_mode and proxy.stat().st_size > 11_000_000:
                try:
                    p_bytes = proxy.read_bytes()
                    s_req = urllib.request.Request(
                        'https://generativelanguage.googleapis.com/upload/v1beta/files',
                        data=json.dumps({'file': {'display_name': proxy.name}}).encode('utf-8'),
                        headers={
                            'x-goog-api-key': key,
                            'X-Goog-Upload-Protocol': 'resumable',
                            'X-Goog-Upload-Command': 'start',
                            'X-Goog-Upload-Header-Content-Length': str(len(p_bytes)),
                            'X-Goog-Upload-Header-Content-Type': 'video/mp4',
                            'Content-Type': 'application/json',
                        },
                        method='POST',
                    )
                    with urllib.request.urlopen(s_req, timeout=45) as s_conn:
                        up_url = s_conn.headers.get('X-Goog-Upload-URL') or s_conn.headers.get('x-goog-upload-url')
                    if up_url:
                        u_req = urllib.request.Request(
                            up_url,
                            data=p_bytes,
                            headers={
                                'Content-Length': str(len(p_bytes)),
                                'X-Goog-Upload-Offset': '0',
                                'X-Goog-Upload-Command': 'upload, finalize',
                            },
                            method='POST',
                        )
                        with urllib.request.urlopen(u_req, timeout=remaining_timeout(deadline, 150)) as u_conn:
                            finfo = json.load(u_conn)
                        fobj = finfo.get('file') or finfo
                        fname = str(fobj.get('name') or '')
                        for _ in range(30):
                            if fobj.get('state') == 'ACTIVE':
                                uploaded_review_file = fobj
                                break
                            if fobj.get('state') == 'FAILED':
                                break
                            time.sleep(2.0)
                            p_req = urllib.request.Request(
                                f'https://generativelanguage.googleapis.com/v1beta/{fname}',
                                headers={'x-goog-api-key': key},
                            )
                            with urllib.request.urlopen(p_req, timeout=20) as p_conn:
                                fobj = json.load(p_conn)
                except Exception:
                    uploaded_review_file = None
            if uploaded_review_file and uploaded_review_file.get('uri'):
                video_part = {'fileData': {'mimeType': 'video/mp4', 'fileUri': str(uploaded_review_file['uri'])}}
            else:
                video_part = {'inlineData': {
                    'mimeType': 'video/mp4', 'data': base64.b64encode(proxy.read_bytes()).decode('ascii')}}
            if harsh_gate:
                video_part['videoMetadata'] = {'fps': 3 if pro_long_mode else (2 if is_long_media else 4)}
        else:
            video_part = {}
        thumb_parts = []
        raw_thumb = media.get('thumbnail_path')
        if raw_thumb:
            try:
                tpath = Path(str(raw_thumb))
                if tpath.is_file() and tpath.stat().st_size <= 2_500_000:
                    thumb_parts = [
                        {'text': ('THE ATTACHED THUMBNAIL (1280x720):' if benchmark_profile else 'VIDEO 2 THUMBNAIL (1280x720):')},
                        {'inlineData': {'mimeType': 'image/jpeg', 'data': base64.b64encode(tpath.read_bytes()).decode('ascii')}},
                    ]
            except OSError:
                thumb_parts = []
        bench_parts = (
            [{'text': 'VIDEO 1 (BENCHMARK — REAL CLIPPED SA EPISODE; WATCH & LISTEN FIRST):'}, {'fileData': {'fileUri': benchmark_url}}]
            if (harsh_gate and is_long_media and benchmark_url and benchmark_profile is None)
            else []
        )
        base_gen_cfg = {'temperature': .1, 'maxOutputTokens': 5000, 'responseMimeType': 'application/json'}
        def _build_body(model_name: str, use_benchmark: bool, retry_note: str = '', *, v_part: dict | None = None, strip_thinking: bool = False) -> bytes:
            b_parts = bench_parts if use_benchmark else []
            v_prefix = (
                [{'text': 'VIDEO 2 (KLIPPINGSA GENERATED LONG-FORM EPISODE TO GRADE):'}]
                if b_parts
                else ([{'text': 'ATTACHED KLIPPINGSA GENERATED LONG-FORM EPISODE TO GRADE:'}] if benchmark_profile else [])
            )
            parts = [{'text': prompt + retry_note}, *b_parts, *v_prefix, (v_part if v_part is not None else video_part), *thumb_parts]
            cfg = dict(base_gen_cfg)
            if harsh_gate:
                cfg['maxOutputTokens'] = 8192
                if not strip_thinking:
                    if '2.5-pro' in model_name.lower():
                        cfg['thinkingConfig'] = {'thinkingBudget': 4096}
                    elif 'pro' in model_name.lower():
                        cfg['thinkingConfig'] = {'thinkingLevel': 'MEDIUM'}
                    else:
                        cfg['thinkingConfig'] = {'thinkingLevel': 'LOW'}
            return json.dumps({'contents': [{'parts': parts}], 'generationConfig': cfg}).encode('utf-8')
        attempts, response, benchmark_used, selected_model = [], None, bool(benchmark_profile), None
        benchmark_mode = 'pro_watched_profile' if benchmark_profile else ('live_dual_video' if bench_parts else 'none')
        if pool_active:
            pool_models = [m for m in klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE if (m in allowed or "flash-lite" in m)]
            if not pool_models:
                pool_models = list(klippingsa_gemini_pool.DEFAULT_MODEL_CASCADE)
            if harsh_gate and override_model and re.match(r'^gemini-(?:2\.5-pro|3(?:\.\d+)?|[4-9](?:\.\d+)?)', override_model, re.I):
                if override_model in pool_models:
                    pool_models = [override_model] + [m for m in pool_models if m != override_model]
            uploaded_by_key: dict[str, dict] = {}
            needs_upload = bool(pro_long_mode and proxy.stat().st_size > 11_000_000)
            inline_b64: str | None = None
            last_code: int | None = None
            model = pool_models[0]
            try:
                for model in ([] if gemini_outage else pool_models):
                    pairs = klippingsa_gemini_pool.iter_active_pairs(
                        [model],
                        primary_key=key,
                        env_file=storage.root / '.env',
                    )
                    n_pool_keys = max(1, len(klippingsa_gemini_pool.get_api_keys(key, env_file=storage.root / '.env')))
                    for _m, cur_key, k_idx in pairs:
                        cur_vpart = None
                        if needs_upload:
                            if cur_key not in uploaded_by_key:
                                try:
                                    p_bytes = proxy.read_bytes()
                                    s_req = urllib.request.Request(
                                        'https://generativelanguage.googleapis.com/upload/v1beta/files',
                                        data=json.dumps({'file': {'display_name': proxy.name}}).encode('utf-8'),
                                        headers={
                                            'x-goog-api-key': cur_key,
                                            'X-Goog-Upload-Protocol': 'resumable',
                                            'X-Goog-Upload-Command': 'start',
                                            'X-Goog-Upload-Header-Content-Length': str(len(p_bytes)),
                                            'X-Goog-Upload-Header-Content-Type': 'video/mp4',
                                            'Content-Type': 'application/json',
                                        },
                                        method='POST',
                                    )
                                    with urllib.request.urlopen(s_req, timeout=45) as s_conn:
                                        up_url = s_conn.headers.get('X-Goog-Upload-URL') or s_conn.headers.get('x-goog-upload-url')
                                    if up_url:
                                        u_req = urllib.request.Request(
                                            up_url,
                                            data=p_bytes,
                                            headers={
                                                'Content-Length': str(len(p_bytes)),
                                                'X-Goog-Upload-Offset': '0',
                                                'X-Goog-Upload-Command': 'upload, finalize',
                                            },
                                            method='POST',
                                        )
                                        with urllib.request.urlopen(u_req, timeout=remaining_timeout(deadline, 150)) as u_conn:
                                            finfo = json.load(u_conn)
                                        fobj = finfo.get('file') or finfo
                                        fname = str(fobj.get('name') or '')
                                        for _ in range(30):
                                            if fobj.get('state') == 'ACTIVE':
                                                uploaded_by_key[cur_key] = fobj
                                                break
                                            if fobj.get('state') == 'FAILED':
                                                break
                                            time.sleep(2.0)
                                            p_req = urllib.request.Request(
                                                f'https://generativelanguage.googleapis.com/v1beta/{fname}',
                                                headers={'x-goog-api-key': cur_key},
                                            )
                                            with urllib.request.urlopen(p_req, timeout=20) as p_conn:
                                                fobj = json.load(p_conn)
                                except urllib.error.HTTPError as up_err:
                                    attempts.append({'model': model, 'key_idx': k_idx, 'status': 'UPLOAD_HTTP_' + str(up_err.code)})
                                    if up_err.code in (401, 402, 403):
                                        klippingsa_gemini_pool.mark_key_dead(cur_key)
                                        last_code = up_err.code
                                        continue
                                except Exception:
                                    pass
                            fobj_k = uploaded_by_key.get(cur_key)
                            if fobj_k and fobj_k.get('uri'):
                                cur_vpart = {'fileData': {'mimeType': 'video/mp4', 'fileUri': str(fobj_k['uri'])}}
                            elif proxy.stat().st_size > 12_000_000:
                                klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 300.0)
                                continue
                        if cur_vpart is None:
                            if inline_b64 is None:
                                inline_b64 = base64.b64encode(proxy.read_bytes()).decode('ascii')
                            cur_vpart = {'inlineData': {'mimeType': 'video/mp4', 'data': inline_b64}}
                        if harsh_gate:
                            cur_vpart['videoMetadata'] = {'fps': 3 if pro_long_mode else (2 if is_long_media else 4)}

                        use_bench = bool(bench_parts)
                        retry_note = ''
                        strip_thinking = False
                        req_timeout = (
                            min(remaining_timeout(deadline, 45), 35)
                            if model in ('gemini-3.8-flash', 'gemini-3.7-flash')
                            else remaining_timeout(deadline, 180 if pro_long_mode else 120)
                        )
                        for retry_idx in range(2):
                            request = urllib.request.Request(
                                f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                                data=_build_body(model, use_bench, retry_note, v_part=cur_vpart, strip_thinking=strip_thinking),
                                headers={'Content-Type': 'application/json', 'x-goog-api-key': cur_key},
                            )
                            try:
                                with urllib.request.urlopen(request, timeout=req_timeout) as connection:
                                    raw = json.load(connection)
                                content = ''.join(
                                    p.get('text', '')
                                    for c in raw.get('candidates', [])
                                    for p in c.get('content', {}).get('parts', [])
                                    if not p.get('thought')
                                )
                                parsed_json = json.loads(content)
                                if isinstance(parsed_json, list) and len(parsed_json) == 1 and isinstance(parsed_json[0], dict):
                                    parsed_json = parsed_json[0]
                                if not isinstance(parsed_json, dict):
                                    raise ValueError('Non-object JSON from multimodal reviewer')
                                if harsh_gate and retry_idx == 0 and remaining_timeout(deadline, 45) > 25:
                                    retry_hint = _needs_harsh_integrity_retry(
                                        parsed_json,
                                        duration_seconds=media.get('duration_seconds'),
                                        rubric_maxima=media.get('rubric_maxima') or {},
                                        required_hard_checks=media.get('required_hard_checks'),
                                    )
                                    if retry_hint:
                                        attempts.append({'model': model, 'key_idx': k_idx, 'status': 'INTEGRITY_RETRY', 'benchmark_used': bool(benchmark_profile or use_bench)})
                                        retry_note = f' RETRY CORRECTION: {retry_hint}'
                                        continue
                                response = parsed_json
                                selected_model = model
                                klippingsa_gemini_pool.advance_rr(model, n_pool_keys, used_index_1based=k_idx)
                                benchmark_used = bool(benchmark_profile or use_bench)
                                benchmark_mode = 'pro_watched_profile' if benchmark_profile else ('live_dual_video' if use_bench else 'none')
                                attempts.append({'model': model, 'key_idx': k_idx, 'status': 'RESPONSE', 'benchmark_used': benchmark_used, 'benchmark_mode': benchmark_mode})
                                break
                            except urllib.error.HTTPError as error:
                                last_code = error.code
                                attempts.append({'model': model, 'key_idx': k_idx, 'status': 'HTTP_' + str(error.code)})
                                if error.code == 400 and use_bench:
                                    use_bench = False
                                    continue
                                if error.code == 400 and not strip_thinking and harsh_gate:
                                    strip_thinking = True
                                    continue
                                if error.code in (401, 402, 403):
                                    klippingsa_gemini_pool.mark_key_dead(cur_key)
                                elif error.code == 404:
                                    klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 3600.0)
                                elif error.code in (429, 500, 502, 503, 504):
                                    klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 300.0)
                                break
                            except (OSError, ValueError) as error:
                                attempts.append({'model': model, 'key_idx': k_idx, 'status': type(error).__name__})
                                klippingsa_gemini_pool.mark_pair_cooldown(model, cur_key, 300.0)
                                break
                        if isinstance(response, dict):
                            break
                    if isinstance(response, dict):
                        break
                if not isinstance(response, dict) and free_transcript_fallback is True and last_code in (402, 429):
                    gemini_outage = last_code
            finally:
                for owner_key, fobj_k in uploaded_by_key.items():
                    fname_k = fobj_k.get('name') if isinstance(fobj_k, dict) else None
                    if not fname_k:
                        continue
                    try:
                        d_req = urllib.request.Request(
                            f'https://generativelanguage.googleapis.com/v1beta/{fname_k}',
                            headers={'x-goog-api-key': owner_key},
                            method='DELETE',
                        )
                        with urllib.request.urlopen(d_req, timeout=15):
                            pass
                    except Exception:
                        pass
                if uploaded_review_file and uploaded_review_file.get('name'):
                    try:
                        d_req = urllib.request.Request(
                            f"https://generativelanguage.googleapis.com/v1beta/{uploaded_review_file['name']}",
                            headers={'x-goog-api-key': key},
                            method='DELETE',
                        )
                        with urllib.request.urlopen(d_req, timeout=15):
                            pass
                    except Exception:
                        pass
        else:
            try:
                for model in ([] if gemini_outage else choices[:3]):
                    use_bench = bool(bench_parts)
                    retry_note = ''
                    outage_break = False
                    for retry_idx in range(2):
                        request = urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/'
                            + model + ':generateContent', data=_build_body(model, use_bench, retry_note),
                            headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
                        try:
                            with urllib.request.urlopen(request, timeout=remaining_timeout(deadline, 180 if pro_long_mode else 120)) as connection:
                                raw = json.load(connection)
                            content = ''.join(p.get('text', '') for c in raw.get('candidates', [])
                                for p in c.get('content', {}).get('parts', []) if not p.get('thought'))
                            parsed_json = json.loads(content)
                            if isinstance(parsed_json, list) and len(parsed_json) == 1 and isinstance(parsed_json[0], dict):
                                parsed_json = parsed_json[0]
                            if not isinstance(parsed_json, dict):
                                raise ValueError('Non-object JSON from multimodal reviewer')
                            if harsh_gate and retry_idx == 0 and remaining_timeout(deadline, 45) > 25:
                                retry_hint = _needs_harsh_integrity_retry(
                                    parsed_json,
                                    duration_seconds=media.get('duration_seconds'),
                                    rubric_maxima=media.get('rubric_maxima') or {},
                                    required_hard_checks=media.get('required_hard_checks'),
                                )
                                if retry_hint:
                                    attempts.append({'model': model, 'status': 'INTEGRITY_RETRY', 'benchmark_used': bool(benchmark_profile or use_bench)})
                                    retry_note = f' RETRY CORRECTION: {retry_hint}'
                                    continue
                            response = parsed_json
                            selected_model = model
                            benchmark_used = bool(benchmark_profile or use_bench)
                            benchmark_mode = 'pro_watched_profile' if benchmark_profile else ('live_dual_video' if use_bench else 'none')
                            attempts.append({'model': model, 'status': 'RESPONSE', 'benchmark_used': benchmark_used, 'benchmark_mode': benchmark_mode})
                            break
                        except urllib.error.HTTPError as error:
                            attempts.append({'model': model, 'status': 'HTTP_' + str(error.code)})
                            if error.code == 400 and use_bench:
                                use_bench = False
                                continue
                            if free_transcript_fallback is True and error.code in (402, 429):
                                gemini_outage = error.code
                            if error.code in (500, 502, 503, 504) and retry_idx == 0 and remaining_timeout(deadline, 30) > 20:
                                time.sleep(2.0)
                                continue
                            outage_break = error.code not in (404, 429, 500, 502, 503, 504)
                            break  # No billing upgrade, paid fallback, or unlimited retry.
                        except (OSError, ValueError) as error:
                            attempts.append({'model': model, 'status': type(error).__name__})
                            if retry_idx == 0 and remaining_timeout(deadline, 30) > 20:
                                time.sleep(2.0)
                                continue
                            break
                    if isinstance(response, dict) or gemini_outage or outage_break:
                        break
            finally:
                if uploaded_review_file and uploaded_review_file.get('name'):
                    try:
                        d_req = urllib.request.Request(
                            f"https://generativelanguage.googleapis.com/v1beta/{uploaded_review_file['name']}",
                            headers={'x-goog-api-key': key},
                            method='DELETE',
                        )
                        with urllib.request.urlopen(d_req, timeout=15):
                            pass
                    except Exception:
                        pass
        fallback = None
        if gemini_outage:
            groq_key = os.environ.get('GROQ_API_KEY') or credentials.get('GROQ_API_KEY')
            if not groq_key:
                fallback = {'status': 'UNAVAILABLE', 'attempts': [{'status': 'GROQ_CREDENTIAL_UNAVAILABLE'}]}
            else:
                from klippingsa_transcript_reviewer import screen
                from klippingsa_local_review_asr import transcribe_review_audio
                try:
                    fallback = screen(audio, groq_key, deadline=deadline, local_asr=lambda: transcribe_review_audio(
                        storage, audio, media['audio_sha256'], deadline=deadline))
                except (OSError, subprocess.SubprocessError) as error:
                    fallback = {'status': 'UNAVAILABLE', 'attempts': [{'status': type(error).__name__}]}
        record = {'channel': channel, 'video_sha256': media['video_sha256'],
            'audio_sha256': media['audio_sha256'], 'proxy_sha256': hashlib.sha256(proxy.read_bytes()).hexdigest(),
            'proxy_path': str(proxy), 'proxy_audio_enabled': True, 'model_used': selected_model,
            'benchmark_used': benchmark_used, 'benchmark_mode': benchmark_mode, 'attempts': attempts,
            'paid_usage_authorized': bool(paid_authorized and paid_key), 'response': response}
        if fallback is not None:
            record.update(primary_outage=f'HTTP_{gemini_outage}', transcript_fallback=fallback)
        (audio.parent / (media['kind'] + '_multimodal_provider.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
        if not isinstance(response, dict):
            if fallback is not None:
                reason = ('TRANSCRIPT_FALLBACK_RISK_NOT_CLEARED' if fallback['status'] in ('HOLD', 'UNCERTAIN')
                          else 'FREE_MULTIMODAL_PROVIDER_PAYMENT_REQUIRED' if gemini_outage == 402
                          else 'FREE_MULTIMODAL_PROVIDER_UNAVAILABLE')
                return {'status': 'HOLD', 'reason': reason, 'attempts': attempts, 'transcript_fallback': fallback,
                        'primary_outage': record['primary_outage']}
            return {'status': 'HOLD', 'reason': 'FREE_MULTIMODAL_PROVIDER_UNAVAILABLE', 'attempts': attempts}
        normalized = _normalize_response(response, duration_seconds=media.get('duration_seconds'))
        normalized = _auto_resolve_commentary_freezes(normalized, media)
        if harsh_gate and is_long_media and isinstance(normalized.get('observations'), list):
            try:
                max_dur = float(media.get('duration_seconds') or 0.0)
            except (TypeError, ValueError):
                max_dur = 0.0
            in_range, out_of_range = [], []
            for obs_row in normalized['observations']:
                if not isinstance(obs_row, dict):
                    out_of_range.append(obs_row)
                    continue
                try:
                    os_t = float(obs_row.get('start'))
                    oe_t = float(obs_row.get('end'))
                    txt_ok = bool(str(obs_row.get('text') or '').strip())
                    if math.isfinite(os_t + oe_t) and 0.0 <= os_t < oe_t <= max_dur + 0.05 and txt_ok:
                        in_range.append(obs_row)
                    else:
                        out_of_range.append(obs_row)
                except (TypeError, ValueError):
                    out_of_range.append(obs_row)
            if (
                out_of_range
                and len(in_range) >= 2
                and all(
                    isinstance(row, dict) and str(row.get('severity') or 'low').casefold() == 'low'
                    for row in out_of_range
                )
            ):
                normalized['observations'] = in_range
                print(f"[av_reviewer] pruned_stray_low_obs count={len(out_of_range)}", flush=True)
        if harsh_gate:
            leftover_warn = _needs_harsh_integrity_retry(
                normalized,
                duration_seconds=media.get('duration_seconds'),
                rubric_maxima=media.get('rubric_maxima') or {},
                required_hard_checks=media.get('required_hard_checks'),
            )
            if leftover_warn:
                print(f"[av_reviewer] integrity_warn model={model} {leftover_warn}", flush=True)
        final_model = selected_model or choices[0]
        return {**normalized, 'model': final_model, 'model_used': final_model, 'video_sha256': media['video_sha256'],
                'audio_sha256': media['audio_sha256'], 'basis': 'actual_audio_video',
                'proxy_sha256': record['proxy_sha256'], 'benchmark_used': benchmark_used,
                'benchmark_mode': benchmark_mode}

    return inspect
