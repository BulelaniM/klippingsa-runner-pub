"""Central model-first, multi-key Gemini REST cascade with fast circuit breakers."""
from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

DEFAULT_MODEL_CASCADE: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-flash",
)
WORKING_FREE_MODELS: tuple[str, ...] = (
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-flash",
)
_FAST_PREVIEW_MODELS = frozenset({
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
})
_DEFAULT_DOTENV_PATH = Path(__file__).resolve().parent / ".env"

_LOCK = threading.Lock()
_DEAD_KEYS: set[str] = set()
_NO_SEARCH_GROUNDING_KEYS: set[str] = set()
_COOLDOWN_MODEL_KEY: dict[tuple[str, str], float] = {}
_MODEL_RR_OFFSET: dict[str, int] = {}


def reset_runtime_state() -> None:
    """Clear in-process dead-key bans, cooldowns, and round-robin offsets."""
    with _LOCK:
        _DEAD_KEYS.clear()
        _NO_SEARCH_GROUNDING_KEYS.clear()
        _COOLDOWN_MODEL_KEY.clear()
        _MODEL_RR_OFFSET.clear()


def _split_key_tokens(raw: str | None) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    for part in re.split(r"[\s,;]+", str(raw).strip()):
        cleaned = part.strip().strip('"').strip("'")
        if cleaned:
            out.append(cleaned)
    return out


def _read_dotenv_map(env_file: Path | str | None = None) -> dict[str, str]:
    if os.environ.get("KLIPPINGSA_DISABLE_DOTENV_POOL") == "1":
        return {}
    if env_file is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    target = Path(env_file) if env_file is not None else _DEFAULT_DOTENV_PATH
    if not target.is_file():
        return {}
    try:
        from dotenv import dotenv_values

        raw_map = dotenv_values(target)
        return {str(k): str(v) for k, v in raw_map.items() if k and v is not None}
    except Exception:
        parsed: dict[str, str] = {}
        try:
            for line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                parsed[k.strip()] = v.strip().strip('"').strip("'")
        except OSError:
            pass
        return parsed


def _env_or_dotenv(name: str, dotenv_map: dict[str, str]) -> str:
    if name in os.environ:
        return str(os.environ.get(name) or "").strip()
    return str(dotenv_map.get(name) or "").strip()


def get_api_keys(
    primary_key: str | None = None,
    *,
    env_file: Path | str | None = None,
) -> list[str]:
    """Return deduplicated Gemini API keys in priority order without logging values."""
    dotenv_map = _read_dotenv_map(env_file)
    candidates: list[str] = []
    if primary_key:
        candidates.extend(_split_key_tokens(primary_key))
    for name in ("KLIPPINGSA_PAID_GEMINI_API_KEY", "GEMINI_API_KEY", "KLIPPINGSA_GEMINI_KEY_POOL"):
        candidates.extend(_split_key_tokens(_env_or_dotenv(name, dotenv_map)))

    deduped: list[str] = []
    seen: set[str] = set()
    for token in candidates:
        if token not in seen:
            seen.add(token)
            deduped.append(token)
    return deduped


def has_key_pool(*, env_file: Path | str | None = None) -> bool:
    """Return True only when KLIPPINGSA_GEMINI_KEY_POOL has >= 1 key and >= 2 total keys exist."""
    if os.environ.get("KLIPPINGSA_DISABLE_DOTENV_POOL") == "1" and "KLIPPINGSA_GEMINI_KEY_POOL" not in os.environ:
        return False
    dotenv_map = _read_dotenv_map(env_file)
    raw_pool = _env_or_dotenv("KLIPPINGSA_GEMINI_KEY_POOL", dotenv_map)
    pool_keys = _split_key_tokens(raw_pool)
    if not pool_keys:
        return False
    return len(get_api_keys(env_file=env_file)) >= 2


def mark_key_dead(key: str) -> None:
    """Ban an API key for the remainder of this process (e.g., 401/402/403)."""
    if not key:
        return
    with _LOCK:
        _DEAD_KEYS.add(key)


def is_key_dead(key: str) -> bool:
    """Return True if key has been banned in this process (e.g., HTTP 401/402/403)."""
    if not key:
        return True
    with _LOCK:
        return key in _DEAD_KEYS


def get_active_api_keys(
    primary_key: str | None = None,
    *,
    env_file: Path | str | None = None,
) -> list[str]:
    """Return configured keys excluding any keys banned in-process (e.g., 402 depleted)."""
    keys = get_api_keys(primary_key, env_file=env_file)
    with _LOCK:
        return [k for k in keys if k not in _DEAD_KEYS]


def mark_pair_cooldown(model: str, key: str, seconds: float = 300.0) -> None:
    """Temporarily cool down a (model, key) pair after rate-limit or transient errors."""
    if not model or not key:
        return
    until = time.monotonic() + max(1.0, float(seconds))
    with _LOCK:
        prev = _COOLDOWN_MODEL_KEY.get((model, key), 0.0)
        if until > prev:
            _COOLDOWN_MODEL_KEY[(model, key)] = until


def advance_rr(model: str, n_keys: int, *, used_index_1based: int | None = None) -> None:
    """Rotate starting offset for the given model so healthy keys share load."""
    if n_keys <= 1:
        return
    with _LOCK:
        if used_index_1based is not None:
            _MODEL_RR_OFFSET[model] = int(used_index_1based) % n_keys
        else:
            _MODEL_RR_OFFSET[model] = (_MODEL_RR_OFFSET.get(model, 0) + 1) % n_keys


def is_pair_active(model: str, key: str) -> bool:
    """Return True iff key is not banned and (model, key) cooldown has expired."""
    now = time.monotonic()
    with _LOCK:
        if key in _DEAD_KEYS:
            return False
        return _COOLDOWN_MODEL_KEY.get((model, key), 0.0) <= now


def iter_active_pairs(
    models: Sequence[str] | None = None,
    primary_key: str | None = None,
    *,
    env_file: Path | str | None = None,
) -> list[tuple[str, str, int]]:
    """Return (model, key, key_index_1based) ordered model-first across healthy rotated keys."""
    keys = get_api_keys(primary_key, env_file=env_file)
    if not keys:
        return []
    cascade = tuple(models) if models else DEFAULT_MODEL_CASCADE
    now = time.monotonic()
    n_keys = len(keys)

    pairs: list[tuple[str, str, int]] = []
    with _LOCK:
        for model in cascade:
            offset = _MODEL_RR_OFFSET.get(model, 0) % n_keys
            for shift in range(n_keys):
                idx0 = (offset + shift) % n_keys
                key = keys[idx0]
                if key in _DEAD_KEYS:
                    continue
                until = _COOLDOWN_MODEL_KEY.get((model, key), 0.0)
                if until > now:
                    continue
                pairs.append((model, key, idx0 + 1))
    return pairs


def extract_text(raw: dict[str, Any]) -> str:
    """Extract concatenated non-thought text parts from a Gemini generateContent JSON response."""
    chunks: list[str] = []
    for cand in raw.get("candidates") or []:
        content = cand.get("content") or {}
        for part in content.get("parts") or []:
            if not part.get("thought") and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "".join(chunks).strip()


def _strip_thinking_config(payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    gen_cfg = payload.get("generationConfig")
    if not isinstance(gen_cfg, dict) or "thinkingConfig" not in gen_cfg:
        return payload, False
    cloned = dict(payload)
    cloned_cfg = dict(gen_cfg)
    cloned_cfg.pop("thinkingConfig", None)
    cloned["generationConfig"] = cloned_cfg
    return cloned, True


def _strip_response_json_schema(payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    gen_cfg = payload.get("generationConfig")
    if not isinstance(gen_cfg, dict) or "responseJsonSchema" not in gen_cfg:
        return payload, False
    cloned = dict(payload)
    cloned_cfg = dict(gen_cfg)
    cloned_cfg.pop("responseJsonSchema", None)
    cloned["generationConfig"] = cloned_cfg
    return cloned, True


def _has_google_search_tool(payload: dict[str, Any]) -> bool:
    return any(isinstance(t, dict) and "google_search" in t for t in (payload.get("tools") or []))


def _read_http_error_body(exc: urllib.error.HTTPError, max_bytes: int = 4096) -> str:
    """Safely read bounded HTTPError body for local quota classification (never logged)."""
    try:
        raw = exc.read(max_bytes)
        if isinstance(raw, bytes):
            return raw.decode("utf-8", errors="ignore")
        return str(raw or "")
    except Exception:
        return ""


def _is_dead_key_error(code: int, body: str) -> bool:
    if code in (401, 402, 403):
        return True
    if code == 400 and body:
        low = body.casefold()
        return any(
            tok in low
            for tok in (
                "api_key_invalid",
                "api key not valid",
                "api key expired",
                "prepayment credit",
                "billing_disabled",
            )
        )
    return False


def _parse_duration_token_seconds(raw: str) -> float:
    """Parse durations like '13h6m21.6s', '42s', or '120' into seconds."""
    text = str(raw or "").strip().lower()
    if not text:
        return 0.0
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    total = 0.0
    matched = False
    for val_s, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", text):
        matched = True
        val = float(val_s)
        if unit == "h":
            total += val * 3600.0
        elif unit == "m":
            total += val * 60.0
        else:
            total += val
    return total if matched else 0.0


def _parse_429_cooldown_seconds(
    exc: urllib.error.HTTPError,
    body: str,
    *,
    default: float = 60.0,
) -> float:
    """Compute smart cooldown seconds from Retry-After header and Google QuotaFailure body."""
    parsed_s = 0.0
    headers = getattr(exc, "headers", None)
    if headers is not None:
        ra = headers.get("Retry-After") if hasattr(headers, "get") else None
        if ra:
            parsed_s = max(parsed_s, _parse_duration_token_seconds(str(ra)))

    if body:
        m_retry = re.search(r"retry\s+in\s+([0-9hms.\s]+?)(?:\.|\n|$)", body, re.IGNORECASE)
        if m_retry:
            parsed_s = max(parsed_s, _parse_duration_token_seconds(m_retry.group(1)))
        m_delay = re.search(r'"retryDelay"\s*:\s*"([^"]+)"', body)
        if m_delay:
            parsed_s = max(parsed_s, _parse_duration_token_seconds(m_delay.group(1)))

        low = body.casefold()
        is_daily_or_zero = (
            "per day" in low
            or "perday" in low
            or "free_tier_requests" in low
            or "limit: 0" in low
            or '"limit":0' in low
        )
        if is_daily_or_zero:
            base = parsed_s if parsed_s > 0.0 else 1800.0
            return min(max(base, 1800.0), 14400.0)

    if parsed_s > 0.0:
        return min(max(parsed_s + 1.0, 5.0), 600.0)
    return float(default)


def generate_content(
    payload: dict[str, Any],
    *,
    primary_key: str | None = None,
    models: Sequence[str] | None = None,
    timeout: float = 35.0,
    retry_without_thinking_on_400: bool = True,
    env_file: Path | str | None = None,
) -> tuple[dict[str, Any], str, str]:
    """Call Gemini generateContent across (model-first x key-rotation) cascade.

    Returns (raw_json_dict, model_used, key_used). Never includes raw API keys in errors/logs.
    """
    keys = get_api_keys(primary_key, env_file=env_file)
    if not keys:
        raise RuntimeError("GEMINI_KEY_POOL_EMPTY: no Gemini API keys configured")

    pairs = iter_active_pairs(models, primary_key, env_file=env_file)
    if not pairs:
        cascade_chk = tuple(models) if models else DEFAULT_MODEL_CASCADE
        soonest_until: float | None = None
        now_chk = time.monotonic()
        with _LOCK:
            for m_chk in cascade_chk:
                for k_chk in keys:
                    if k_chk in _DEAD_KEYS:
                        continue
                    u_chk = float(_COOLDOWN_MODEL_KEY.get((m_chk, k_chk), 0.0) or 0.0)
                    if u_chk > now_chk and (soonest_until is None or u_chk < soonest_until):
                        soonest_until = u_chk
        if soonest_until is not None:
            soonest_wait = soonest_until - now_chk
            if 0.0 < soonest_wait <= 25.0:
                time.sleep(min(soonest_wait + 0.25, 15.0))
                pairs = iter_active_pairs(models, primary_key, env_file=env_file)
    if not pairs:
        raise RuntimeError("GEMINI_KEY_POOL_EXHAUSTED: all configured keys are dead or cooling down")

    body_bytes = json.dumps(payload).encode("utf-8")
    large_payload = len(body_bytes) > 500_000
    uses_search_tool = _has_google_search_tool(payload)
    n_keys = len(keys)
    attempts_summary: list[str] = []

    for model, key, k_idx in pairs:
        if not is_pair_active(model, key):
            continue
        if uses_search_tool:
            with _LOCK:
                if key in _NO_SEARCH_GROUNDING_KEYS:
                    continue
        req_timeout = float(timeout)
        if model in _FAST_PREVIEW_MODELS:
            req_timeout = min(req_timeout, 25.0 if large_payload else 7.0)

        cur_payload = payload
        current_bytes = body_bytes
        stripped_thinking = False
        stripped_schema = False
        while True:
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=current_bytes,
                headers={"Content-Type": "application/json", "x-goog-api-key": key},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                    raw = json.load(resp)
                advance_rr(model, n_keys, used_index_1based=k_idx)
                return raw, model, key
            except urllib.error.HTTPError as exc:
                code = int(getattr(exc, "code", 0) or 0)
                err_body = _read_http_error_body(exc) if code in (400, 401, 402, 403, 429) else ""
                if _is_dead_key_error(code, err_body):
                    mark_key_dead(key)
                    attempts_summary.append(f"{model}@k{k_idx}:HTTP_{code}")
                    break
                if uses_search_tool and code in (400, 429):
                    with _LOCK:
                        _NO_SEARCH_GROUNDING_KEYS.add(key)
                    attempts_summary.append(f"{model}@k{k_idx}:HTTP_{code}_NO_SEARCH_GROUNDING")
                    break
                if code == 400 and retry_without_thinking_on_400 and not stripped_thinking:
                    stripped_payload, changed = _strip_thinking_config(cur_payload)
                    if changed:
                        stripped_thinking = True
                        cur_payload = stripped_payload
                        current_bytes = json.dumps(cur_payload).encode("utf-8")
                        attempts_summary.append(f"{model}@k{k_idx}:HTTP_400_STRIP_THINKING")
                        continue
                if code == 400 and not stripped_schema:
                    stripped_payload, changed = _strip_response_json_schema(cur_payload)
                    if changed:
                        stripped_schema = True
                        cur_payload = stripped_payload
                        current_bytes = json.dumps(cur_payload).encode("utf-8")
                        attempts_summary.append(f"{model}@k{k_idx}:HTTP_400_STRIP_SCHEMA")
                        continue
                if code == 404:
                    mark_pair_cooldown(model, key, 3600.0)
                    attempts_summary.append(f"{model}@k{k_idx}:HTTP_404")
                    break
                if code == 429:
                    cooldown_s = _parse_429_cooldown_seconds(exc, err_body, default=60.0)
                    mark_pair_cooldown(model, key, cooldown_s)
                    attempts_summary.append(f"{model}@k{k_idx}:HTTP_429")
                    break
                if code in (500, 502, 503, 504):
                    mark_pair_cooldown(model, key, 12.0)
                    attempts_summary.append(f"{model}@k{k_idx}:HTTP_{code}")
                    break
                attempts_summary.append(f"{model}@k{k_idx}:HTTP_{code}")
                break
            except (TimeoutError, socket.timeout, urllib.error.URLError, OSError, ValueError) as exc:
                mark_pair_cooldown(model, key, 20.0)
                attempts_summary.append(f"{model}@k{k_idx}:{type(exc).__name__}")
                break

    summary = ", ".join(attempts_summary[:24])
    if len(attempts_summary) > 24:
        summary += f", ... (+{len(attempts_summary) - 24} more)"
    raise RuntimeError(f"GEMINI_POOL_ALL_FAILED: {summary}")
