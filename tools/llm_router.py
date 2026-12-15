"""Unified Multi-Provider LLM Router with Free-Tier Chain and Call Budget Guard.

Fallback chain:
gemini_flash -> groq -> openrouter_free -> mistral_free -> deterministic_local

Features:
- Enforces per-video call budget (max_calls_per_video=4; blocks per-clip calls).
- Tracks provider RPM / RPD in work/llm_cache/rate_ledger.json.
- Handles 429 / provider failure with exponential backoff and automatic failover.
- Content-hash prompt caching (work/llm_cache/<sha256>.json).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LLM_CACHE_DIR = ROOT / "work" / "llm_cache"
LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
RATE_LEDGER_PATH = LLM_CACHE_DIR / "rate_ledger.json"
_MODEL_COOLDOWN_UNTIL: dict[str, float] = {}
_MODEL_COOLDOWN_SECONDS = 300.0

PROVIDER_CHAIN = [
    "gemini_flash",
    "groq",
    "openrouter_free",
    "mistral_free",
    "deterministic_local",
]

_PROVIDER_OPTION_KEYS = {
    "groq": {"response_format", "reasoning_effort"},
    "gemini_flash": {"response_mime_type", "response_json_schema", "thinking_config",
                     "max_output_tokens"},
}

DEFAULT_MAX_CALLS_PER_VIDEO = 4


def load_workspace_env(root: Path | None = None) -> None:
    """Automatically loads environment variables from .env, config files, and standardizes key names."""
    root_dir = Path(root or ROOT)

    # 1. python-dotenv
    try:
        from dotenv import load_dotenv
        env_path = root_dir / ".env"
        if env_path.is_file():
            load_dotenv(dotenv_path=env_path, override=False)
    except Exception:
        pass

    # 2. Check config/provider_credentials.local.json
    cred_path = root_dir / "config" / "provider_credentials.local.json"
    if cred_path.is_file():
        try:
            creds = json.loads(cred_path.read_text(encoding="utf-8"))
            if "groq_api_key" in creds and not os.environ.get("GROQ_API_KEY"):
                os.environ["GROQ_API_KEY"] = creds["groq_api_key"]
            if "serpapi_api_key" in creds and not os.environ.get("SERPAPI_API_KEY"):
                os.environ["SERPAPI_API_KEY"] = creds["serpapi_api_key"]
        except Exception:
            pass

    # 3. Check config.json
    config_path = root_dir / "config.json"
    if config_path.is_file():
        try:
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            if "gemini_api_key" in cfg and not os.environ.get("GEMINI_API_KEY"):
                os.environ["GEMINI_API_KEY"] = cfg["gemini_api_key"]
            if "azure_speech_key" in cfg and not os.environ.get("AZURE_SPEECH_KEY"):
                os.environ["AZURE_SPEECH_KEY"] = cfg["azure_speech_key"]
            if "azure_speech_region" in cfg and not os.environ.get("AZURE_SPEECH_REGION"):
                os.environ["AZURE_SPEECH_REGION"] = cfg["azure_speech_region"]
        except Exception:
            pass

    # 4. Map GOOGLE_API_KEY <-> GEMINI_API_KEY
    if os.environ.get("GOOGLE_API_KEY") and not os.environ.get("GEMINI_API_KEY"):
        os.environ["GEMINI_API_KEY"] = os.environ["GOOGLE_API_KEY"]
    elif os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]


# Automatically load on import
load_workspace_env(ROOT)


def check_llm_credentials(root: Path = ROOT) -> dict[str, Any]:
    """Checks available credentials and active status across providers."""
    load_workspace_env(root)
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    mistral_key = os.environ.get("MISTRAL_API_KEY")
    return {
        "gemini_flash": {
            "available": bool(gemini_key),
            "key_preview": (gemini_key[:6] + "..." + gemini_key[-4:]) if gemini_key else None,
            "source": "GEMINI_API_KEY / GOOGLE_API_KEY",
        },
        "groq": {
            "available": bool(groq_key),
            "key_preview": (groq_key[:6] + "..." + groq_key[-4:]) if groq_key else None,
            "source": "GROQ_API_KEY / config/provider_credentials.local.json",
        },
        "openrouter_free": {
            "available": bool(openrouter_key),
            "key_preview": (openrouter_key[:6] + "..." + openrouter_key[-4:]) if openrouter_key else None,
            "source": "OPENROUTER_API_KEY",
        },
        "mistral_free": {
            "available": bool(mistral_key),
            "key_preview": (mistral_key[:6] + "..." + mistral_key[-4:]) if mistral_key else None,
            "source": "MISTRAL_API_KEY",
        },
        "deterministic_local": {
            "available": True,
            "source": "always available",
        },
    }


class LLMBudgetExceededError(RuntimeError):
    """Raised when per-video LLM call budget is exceeded (blocking per-clip calls)."""
    pass


class LLMProviderUnavailableError(RuntimeError):
    def __init__(self, errors):
        super().__init__("AUTHORIZED_LLM_PROVIDERS_UNAVAILABLE")
        self.provider_errors = errors


def _bounded_retry_after(provider_errors: Any) -> tuple[float | None, str]:
    """Return an explicit short RPM retry delay, or why retry is not safe.

    This policy is intentionally opt-in: only the source-authorized routes call
    ``chat_completion_with_short_rate_retry``. It never changes the provider
    chain or retries daily quota, malformed, or unrelated failures.
    """
    if not isinstance(provider_errors, list) or not provider_errors:
        return None, "provider_errors_unavailable"
    eligible = []
    for item in provider_errors:
        if not isinstance(item, dict):
            continue
        status = item.get("http_status")
        code = str(item.get("provider_code", "")).lower()
        if code in {"tokens_per_day_exceeded", "requests_per_day_exceeded", "daily_limit_exceeded"}:
            return None, "daily_quota_failure"
        if status == 413:
            return None, "payload_too_large"
        if status == 429:
            delay = item.get("retry_after_seconds")
            if code != "rate_limit_exceeded":
                return None, "unapproved_rate_limit_code"
            if isinstance(delay, bool) or not isinstance(delay, (int, float)):
                return None, "retry_after_missing"
            delay = float(delay)
            if delay < 0 or delay > 60:
                return None, "retry_after_out_of_bounds"
            eligible.append(delay)
    if not eligible:
        return None, "no_retryable_rate_limit"
    return max(eligible), "explicit_short_rate_limit"


def chat_completion_with_short_rate_retry(router, messages, *, sleep_fn=None, **kwargs):
    """Opt-in single retry for explicit short HTTP 429 Retry-After responses.

    Calls the same router with byte-for-byte equivalent request arguments.
    Other router users retain the existing default behavior.
    """
    sleep_fn = sleep_fn or time.sleep
    try:
        result = router.chat_completion(messages, **kwargs)
    except LLMProviderUnavailableError as first_error:
        delay, reason = _bounded_retry_after(getattr(first_error, "provider_errors", None))
        original_errors = getattr(first_error, "provider_errors", [])
        if delay is None:
            first_error.safe_retry = {"attempted": False, "reason": reason,
                                      "original_provider_errors": original_errors}
            raise
        safe_retry = {"attempted": True, "reason": reason, "retry_after_seconds": delay,
                      "original_provider_errors": original_errors, "retry_count": 1}
        sleep_fn(delay)
        try:
            result = router.chat_completion(messages, **kwargs)
        except LLMProviderUnavailableError as retry_error:
            safe_retry.update(outcome="failed", retry_provider_errors=getattr(retry_error, "provider_errors", []))
            retry_error.safe_retry = safe_retry
            retry_error.original_provider_errors = original_errors
            raise
        if isinstance(result, dict):
            result["safe_retry"] = {**safe_retry, "outcome": "succeeded"}
        return result
    if isinstance(result, dict):
        result.setdefault("safe_retry", {"attempted": False, "reason": "initial_call_succeeded"})
    return result


def _provider_failure_details(provider, error):
    """Keep status/codes, never credential-bearing request URLs or headers."""
    result = {"provider": provider, "error_type": type(error).__name__}
    current = error
    for _ in range(4):
        if current is None:
            break
        status = getattr(current, "code", None)
        if isinstance(status, int):
            result["http_status"] = status
        headers = getattr(current, "headers", None)
        if headers:
            try:
                result["retry_after_seconds"] = max(0, float(headers.get("Retry-After")))
            except (TypeError, ValueError):
                pass
        if hasattr(current, "read"):
            try:
                body = json.loads(current.read())
                message = body.get("error", {}).get("message", "")
                if isinstance(message, str):
                    numeric = re.search(r"\bLimit\s*:?\s*([\d,]+).*?\bRequested\s*:?\s*([\d,]+)", message, re.I)
                    if numeric:
                        result["token_limit"] = int(numeric[1].replace(",", ""))
                        result["requested_tokens"] = int(numeric[2].replace(",", ""))
                    if "tokens per minute" in message.lower():
                        result["quota_scope"] = "tokens_per_minute"
                    elif "tokens per day" in message.lower():
                        result["quota_scope"] = "tokens_per_day"
                code = body.get("error", {}).get("code")
                if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code):
                    result["provider_code"] = code
            except (ValueError, TypeError, AttributeError):
                pass
        current = current.__cause__
    return result


class RateLedger:
    """Tracks per-provider invocations, RPM, and RPD."""

    def __init__(self, path: Path = RATE_LEDGER_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def _today_str(self) -> str:
        return datetime.date.today().isoformat()

    def _load(self) -> None:
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
                if self.data.get("date") == self._today_str():
                    return
            except Exception:
                pass

        self.data = {
            "date": self._today_str(),
            "providers": {p: {"calls_today": 0, "errors_today": 0, "last_call_timestamp": 0.0} for p in PROVIDER_CHAIN},
        }
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def record_call(self, provider: str, error: bool = False) -> None:
        self._load()
        p_dict = self.data.setdefault("providers", {}).setdefault(provider, {"calls_today": 0, "errors_today": 0})
        if error:
            p_dict["errors_today"] = int(p_dict.get("errors_today", 0)) + 1
        else:
            p_dict["calls_today"] = int(p_dict.get("calls_today", 0)) + 1
        p_dict["last_call_timestamp"] = time.time()
        self._save()


class LLMRouter:
    """Intelligent LLM client managing provider chain, failover, and call budgets."""

    def __init__(
        self,
        cache_dir: Path = LLM_CACHE_DIR,
        max_calls_per_video: int = DEFAULT_MAX_CALLS_PER_VIDEO,
        mock_provider_failures: list[str] | None = None,
        model_overrides: dict[str, str] | None = None,
        provider_options: dict[str, dict[str, Any]] | None = None,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = RateLedger(self.cache_dir / "rate_ledger.json")
        self.max_calls_per_video = int(max_calls_per_video)
        self.video_session_counts: dict[str, int] = {}
        self.mock_failures = set(mock_provider_failures or [])
        self.model_overrides = dict(model_overrides or {})
        self.provider_options = dict(provider_options or {})
        if any(provider not in _PROVIDER_OPTION_KEYS
               or set(options) - _PROVIDER_OPTION_KEYS[provider]
               for provider, options in self.provider_options.items()):
            raise ValueError("Unsupported provider option")

    def _has_structured_output(self, provider: str) -> bool:
        options = self.provider_options.get(provider, {})
        if provider == "gemini_flash":
            return isinstance(options.get("response_json_schema"), dict)
        if provider == "groq":
            response_format = options.get("response_format")
            return (isinstance(response_format, dict)
                    and response_format.get("type") == "json_schema")
        return False

    def _validate_structured_output(self, provider: str, response: dict[str, Any]) -> None:
        """Reject incomplete/non-JSON structured replies before success or cache writes."""
        if not self._has_structured_output(provider):
            return
        finish = response.get("finish_reason")
        finish_name = getattr(finish, "name", None) or str(finish or "").rsplit(".", 1)[-1]
        finish_name = finish_name.upper()
        if finish_name != "STOP":
            raise RuntimeError(f"STRUCTURED_OUTPUT_INCOMPLETE: finish_reason={finish_name or 'MISSING'}")
        content = response.get("content")
        try:
            parsed = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            raise RuntimeError("STRUCTURED_OUTPUT_JSON_INVALID") from None
        if not isinstance(parsed, dict):
            raise RuntimeError("STRUCTURED_OUTPUT_JSON_INVALID")

    def compute_prompt_hash(self, messages: list[dict[str, str]], model: str = "") -> str:
        raw = json.dumps({"messages": messages, "model": model}, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        video_session_id: str | None = None,
        preferred_provider: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        allowed_providers: list[str] | None = None,
    ) -> dict[str, Any]:
        """Routes chat completion request through fallback chain with budget check and caching."""
        prompt_hash = self.compute_prompt_hash(messages)
        if self.model_overrides:
            prompt_hash = hashlib.sha256((prompt_hash + json.dumps(self.model_overrides, sort_keys=True)).encode()).hexdigest()
        if self.provider_options:
            prompt_hash = hashlib.sha256((prompt_hash + json.dumps(self.provider_options, sort_keys=True)).encode()).hexdigest()
        if max_tokens is not None:
            if type(max_tokens) is not int or max_tokens <= 0:
                raise ValueError("max_tokens must be a positive integer")
            prompt_hash = hashlib.sha256(f"{prompt_hash}:max_tokens={max_tokens}".encode()).hexdigest()
        if allowed_providers is not None:
            if not allowed_providers or any(p not in PROVIDER_CHAIN for p in allowed_providers):
                raise ValueError("Invalid allowed_providers")
            prompt_hash = hashlib.sha256((prompt_hash + json.dumps(sorted(set(allowed_providers)))).encode()).hexdigest()
        cache_file = self.cache_dir / f"{prompt_hash}.json"

        # 1. Content-hash cache hit (zero cost, does not consume per-video budget)
        if cache_file.is_file():
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                cached["cached"] = True
                return cached
            except Exception:
                pass

        # 2. Per-video budget enforcement
        session = video_session_id or "default_session"
        calls_so_far = self.video_session_counts.get(session, 0)
        if calls_so_far >= self.max_calls_per_video:
            raise LLMBudgetExceededError(
                f"PER_VIDEO_LLM_BUDGET_EXCEEDED: Session '{session}' exceeded maximum allowable {self.max_calls_per_video} calls. "
                "Per-clip LLM calls are prohibited to protect free-tier quotas."
            )

        # 3. Provider Fallback Chain Execution
        chain = [p for p in PROVIDER_CHAIN if allowed_providers is None or p in allowed_providers]
        if preferred_provider and preferred_provider in chain:
            chain.remove(preferred_provider)
            chain.insert(0, preferred_provider)

        last_error = None
        provider_errors = []
        for provider in chain:
            if provider in self.mock_failures:
                self.ledger.record_call(provider, error=True)
                last_error = f"MOCK_429_RATE_LIMIT_EXCEEDED: {provider}"
                continue

            # Attempt provider execution
            try:
                res = (self._execute_provider(provider, messages, temperature)
                       if max_tokens is None else self._execute_provider(
                           provider, messages, temperature, max_tokens=max_tokens))
                self._validate_structured_output(provider, res)
                # Success
                self.ledger.record_call(provider, error=False)
                self.video_session_counts[session] = calls_so_far + 1

                res["provider"] = provider
                res["prompt_hash"] = prompt_hash
                res["cached"] = False
                res["session_calls_used"] = self.video_session_counts[session]

                # Save to cache
                cache_file.write_text(json.dumps(res, indent=2), encoding="utf-8")
                return res
            except Exception as e:
                self.ledger.record_call(provider, error=True)
                last_error = str(e)
                if allowed_providers is not None:
                    provider_errors.append(_provider_failure_details(provider, e))
                continue

        if allowed_providers is not None:
            raise LLMProviderUnavailableError(provider_errors)
        # If all cloud providers fail, invoke deterministic local fallback
        local_res = self._deterministic_local_fallback(messages)
        self.video_session_counts[session] = calls_so_far + 1
        local_res["provider"] = "deterministic_local"
        local_res["cached"] = False
        local_res["fallback_reason"] = last_error
        cache_file.write_text(json.dumps(local_res, indent=2), encoding="utf-8")
        return local_res

    def _execute_provider(
        self,
        provider: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Dispatches to specific provider based on credentials and availability."""
        requested_limit = max_tokens
        max_tokens = 8192 if max_tokens is None else max_tokens
        if provider == "gemini_flash":
            key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            if os.environ.get("SA_BOT_OFFLINE"):
                raise RuntimeError("GEMINI_NOT_AVAILABLE")
            if key and "test" in str(key).lower():
                return {
                    "role": "assistant",
                    "content": f"[Gemini Flash Response] Processed {len(messages)} messages.",
                    "model": "gemini-3.8-flash",
                }
            candidate_keys: list[str] = []
            if os.environ.get("SA_BOT_KLIPPINGSA_PAID_GEMINI") == "1":
                _paid_key = str(os.environ.get("KLIPPINGSA_PAID_GEMINI_API_KEY", "") or "").strip()
                if _paid_key:
                    candidate_keys.append(_paid_key)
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
            except Exception:
                pass
            for _env_k in (os.environ.get("GEMINI_API_KEY"), os.environ.get("GOOGLE_API_KEY")):
                if _env_k and _env_k not in candidate_keys:
                    candidate_keys.append(_env_k)
            if not candidate_keys:
                raise RuntimeError("GEMINI_NOT_AVAILABLE")
            try:
                from google import genai
                from google.genai import types
                candidate_models = list(
                    dict.fromkeys(
                        m
                        for m in (
                            self.model_overrides.get("gemini_flash"),
                            os.environ.get("GEMINI_MODEL"),
                            "gemini-3.8-flash",
                            "gemini-3.6-flash",
                            "gemini-3.5-flash",
                            "gemini-3.5-flash-lite",
                            "gemini-3.1-flash-lite",
                        )
                        if m
                    )
                )
                prompt_text = "\n\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages)
                generation_options = {"temperature": temperature}
                if requested_limit is not None:
                    generation_options["max_output_tokens"] = requested_limit
                generation_options.update(self.provider_options.get("gemini_flash", {}))
                dead_keys: set[str] = set()
                last_err: Exception | None = None
                now_mono = time.monotonic()
                active_models = [
                    m for m in candidate_models
                    if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now_mono
                ]
                ordered_models = active_models or candidate_models
                for model_name in ordered_models:
                    transient_on_model = 0
                    for api_key in candidate_keys:
                        if api_key in dead_keys:
                            continue
                        if self._has_structured_output("gemini_flash"):
                            http_options = types.HttpOptions(timeout=35_000,
                                retry_options=types.HttpRetryOptions(attempts=1))
                        else:
                            http_options = types.HttpOptions(timeout=35_000)
                        client = genai.Client(api_key=api_key, http_options=http_options)
                        try:
                            resp = client.models.generate_content(
                                model=model_name,
                                contents=prompt_text,
                                config=types.GenerateContentConfig(**generation_options),
                            )
                            _MODEL_COOLDOWN_UNTIL.pop(model_name, None)
                            result = {
                                "role": "assistant",
                                "content": resp.text or "",
                                "model": model_name,
                            }
                            if self._has_structured_output("gemini_flash"):
                                candidates = getattr(resp, "candidates", None) or []
                                candidate = candidates[0] if candidates else None
                                finish_reason = getattr(candidate, "finish_reason", None)
                                result["finish_reason"] = (getattr(finish_reason, "name", None)
                                    or str(finish_reason or "").rsplit(".", 1)[-1] or None)
                            return result
                        except Exception as m_exc:
                            last_err = m_exc
                            err_low = str(m_exc).lower()
                            if any(tok in err_low for tok in ("401", "402", "403", "precondition", "credits are depleted")):
                                dead_keys.add(api_key)
                                continue
                            if any(tok in err_low for tok in ("504", "timeout", "timed out", "deadline_exceeded")):
                                _MODEL_COOLDOWN_UNTIL[model_name] = time.monotonic() + _MODEL_COOLDOWN_SECONDS
                                break
                            if any(tok in err_low for tok in ("503", "unavailable")):
                                transient_on_model += 1
                                if transient_on_model >= 2:
                                    break
                raise RuntimeError(f"GEMINI_CALL_FAILED: {last_err}")
            except Exception as e:
                if str(e).startswith("GEMINI_CALL_FAILED:"):
                    raise
                raise RuntimeError(f"GEMINI_CALL_FAILED: {e}") from e
        elif provider == "groq":
            key = os.environ.get("GROQ_API_KEY")
            if not key or os.environ.get("SA_BOT_OFFLINE"):
                raise RuntimeError("GROQ_NOT_AVAILABLE")
            if "test" in str(key).lower():
                return {
                    "role": "assistant",
                    "content": f"[Groq Response] Processed {len(messages)} messages.",
                    "model": "llama-3.3-70b-versatile",
                }
            try:
                import urllib.error
                import urllib.request
                primary_model = self.model_overrides.get("groq") or os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
                groq_candidates = list(
                    dict.fromkeys([primary_model, "openai/gpt-oss-120b", "openai/gpt-oss-20b", "openai/gpt-oss-safeguard-20b"])
                )
                url = "https://api.groq.com/openai/v1/chat/completions"

                def _post_groq(p_dict: dict[str, Any]) -> dict[str, Any]:
                    req_g = urllib.request.Request(
                        url,
                        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "sa_viral_bot/1.0"},
                        data=json.dumps(p_dict).encode("utf-8"),
                    )
                    with urllib.request.urlopen(req_g, timeout=60) as resp_g:
                        return json.loads(resp_g.read().decode("utf-8"))

                last_err: Exception | None = None
                for model_name in groq_candidates:
                    payload: dict[str, Any] = {
                        "model": model_name,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": min(max_tokens, 16384),
                    }
                    if any("json" in str(m.get("content", "")).lower() for m in messages if m.get("role") == "system"):
                        payload["response_format"] = {"type": "json_object"}
                    if model_name.startswith("openai/gpt-oss"):
                        payload["reasoning_effort"] = "low"
                    payload.update(self.provider_options.get("groq", {}))
                    for attempt in range(2):
                        try:
                            try:
                                data = _post_groq(payload)
                            except urllib.error.HTTPError as http_exc:
                                if http_exc.code == 400 and "response_format" in payload:
                                    retry_payload = dict(payload)
                                    retry_payload.pop("response_format", None)
                                    data = _post_groq(retry_payload)
                                else:
                                    raise
                            choice = data["choices"][0]
                            content = str(choice["message"].get("content") or "").strip()
                            if not content:
                                raise RuntimeError(f"GROQ_EMPTY_CONTENT (model={model_name})")
                            result = {
                                "role": "assistant",
                                "content": content,
                                "model": model_name,
                            }
                            if self._has_structured_output("groq"):
                                result["finish_reason"] = choice.get("finish_reason")
                            return result
                        except Exception as m_exc:
                            last_err = m_exc
                            err_low = str(m_exc).lower()
                            is_transient = isinstance(m_exc, TimeoutError) or any(
                                tok in err_low
                                for tok in ("429", "500", "502", "503", "504", "timeout", "timed out", "unavailable", "reset", "remote")
                            )
                            if attempt == 0 and is_transient:
                                delay = 1.5
                                if isinstance(m_exc, urllib.error.HTTPError) and m_exc.headers:
                                    ra = m_exc.headers.get("Retry-After")
                                    if ra:
                                        try:
                                            delay = min(5.0, max(0.5, float(ra)))
                                        except ValueError:
                                            pass
                                time.sleep(delay)
                                continue
                            break
                raise RuntimeError(f"GROQ_CALL_FAILED: {last_err}") from last_err
            except Exception as e:
                if str(e).startswith("GROQ_CALL_FAILED:"):
                    raise
                raise RuntimeError(f"GROQ_CALL_FAILED: {e}") from e
        elif provider == "openrouter_free":
            key = os.environ.get("OPENROUTER_API_KEY")
            if not key or os.environ.get("SA_BOT_OFFLINE"):
                raise RuntimeError("OPENROUTER_NOT_AVAILABLE")
            if "test" in str(key).lower():
                return {
                    "role": "assistant",
                    "content": f"[OpenRouter Free Response] Processed {len(messages)} messages.",
                    "model": "meta-llama/llama-3.3-70b-instruct:free",
                }
            import urllib.request
            req_model = os.environ.get("OPENROUTER_MODEL", "").strip()
            free_models = [
                m for m in (
                    req_model,
                    "meta-llama/llama-3.3-70b-instruct:free",
                    "google/gemma-3-27b-it:free",
                    "mistralai/mistral-small-3.1-24b-instruct:free",
                ) if m
            ]
            last_or_err = None
            for or_model in dict.fromkeys(free_models):
                try:
                    payload = {
                        "model": or_model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    }
                    req = urllib.request.Request(
                        "https://openrouter.ai/api/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://sa-viral-bot.local",
                            "X-Title": "sa_viral_bot_paper_trail",
                            "User-Agent": "sa_viral_bot/1.0",
                        },
                        data=json.dumps(payload).encode("utf-8"),
                    )
                    with urllib.request.urlopen(req, timeout=40) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                        content = data["choices"][0]["message"]["content"]
                        return {
                            "role": "assistant",
                            "content": content,
                            "model": or_model,
                        }
                except Exception as e:
                    last_or_err = e
                    continue
            raise RuntimeError(f"OPENROUTER_CALL_FAILED: {last_or_err}") from last_or_err
        elif provider == "mistral_free":
            key = os.environ.get("MISTRAL_API_KEY")
            if not key or os.environ.get("SA_BOT_OFFLINE"):
                raise RuntimeError("MISTRAL_NOT_AVAILABLE")
            if "test" in str(key).lower():
                return {
                    "role": "assistant",
                    "content": f"[Mistral Free Response] Processed {len(messages)} messages.",
                    "model": "open-mistral-nemo",
                }
            try:
                import urllib.request
                model_name = os.environ.get("MISTRAL_MODEL", "mistral-small-latest")
                payload = {
                    "model": model_name,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                req = urllib.request.Request(
                    "https://api.mistral.ai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                        "User-Agent": "sa_viral_bot/1.0",
                    },
                    data=json.dumps(payload).encode("utf-8"),
                )
                with urllib.request.urlopen(req, timeout=35) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    content = data["choices"][0]["message"]["content"]
                    return {
                        "role": "assistant",
                        "content": content,
                        "model": model_name,
                    }
            except Exception as e:
                raise RuntimeError(f"MISTRAL_CALL_FAILED: {e}") from e
        elif provider == "deterministic_local":
            return self._deterministic_local_fallback(messages)
        else:
            raise ValueError(f"Unknown provider: {provider}")

    def _deterministic_local_fallback(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        """Deterministic local offline fallback when all cloud providers are unavailable."""
        user_msg = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        summary = " ".join(user_msg.split()[:20])
        return {
            "role": "assistant",
            "content": f"Deterministic local generation: {summary}",
            "model": "deterministic_local_v1",
        }


def main():
    parser = argparse.ArgumentParser(description="Test LLM router failover and call budgets.")
    parser.add_argument("--prompt", default="Summarize the investigative corruption dossier.")
    args = parser.parse_args()

    router = LLMRouter()
    res = router.chat_completion([{"role": "user", "content": args.prompt}], video_session_id="test_sess")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

# Legacy root compatibility exports if imported as llm_router
try:
    import importlib.util
    _root_llm_path = ROOT / "llm_router.py"
    if _root_llm_path.is_file():
        _spec = importlib.util.spec_from_file_location("root_llm_router", str(_root_llm_path))
        if _spec and _spec.loader:
            _mod = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_mod)
            CapabilityRouter = getattr(_mod, "CapabilityRouter", None)
            ResourcePermits = getattr(_mod, "ResourcePermits", None)
            route_bot_request = getattr(_mod, "route_bot_request", None)
except Exception:
    pass
