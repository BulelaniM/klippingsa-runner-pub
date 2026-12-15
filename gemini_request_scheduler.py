"""Process-shared request scheduling and safe error classification for Gemini.

The scheduler is installed as an httpx transport, so each SDK HTTP operation is
queued and accounted for at the network boundary. SQLite provides a lock and
queue shared by threads and separate processes using this development root.
"""

from __future__ import annotations

import contextvars
import datetime as _dt
import email.utils
import hashlib
import json
import logging
import os
import pathlib
import random
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Mapping


class GeminiRequestBudgetExceeded(RuntimeError):
    """Raised before an outbound HTTP operation would exceed its run budget."""


class GeminiQueueFull(RuntimeError):
    """Raised when bounded scheduler capacity is exhausted."""


class GeminiQueueTimeout(TimeoutError):
    """Raised when a request cannot obtain a scheduler slot in time."""


@dataclass(frozen=True)
class GeminiFailure:
    status: int | None
    provider_code: str
    category: str
    retryable: bool
    scope: str
    retry_after_s: float | None
    safe_summary: str


class GeminiRequestBudget:
    """Thread-safe HTTP-operation and elapsed-time budget for one logical run."""

    def __init__(self, max_requests: int = 6, max_elapsed_s: float = 90.0,
                 *, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_requests = max(0, int(max_requests))
        self.max_elapsed_s = max(0.01, float(max_elapsed_s))
        self._clock = clock
        self._started = clock()
        self._operations = 0
        self._lock = threading.Lock()

    @property
    def operations(self) -> int:
        with self._lock:
            return self._operations

    @property
    def remaining_operations(self) -> int:
        with self._lock:
            return max(0, self.max_requests - self._operations)

    @property
    def remaining_s(self) -> float:
        return max(0.0, self.max_elapsed_s - (self._clock() - self._started))

    def consume(self) -> int:
        with self._lock:
            if self._clock() - self._started >= self.max_elapsed_s:
                raise GeminiRequestBudgetExceeded("Gemini elapsed-time request budget exhausted")
            if self._operations >= self.max_requests:
                raise GeminiRequestBudgetExceeded("Gemini HTTP-operation budget exhausted")
            self._operations += 1
            return self._operations


_CURRENT_BUDGET: contextvars.ContextVar[GeminiRequestBudget | None] = contextvars.ContextVar(
    "gemini_request_budget", default=None
)
_CURRENT_REQUEST: contextvars.ContextVar[tuple[str | None, str | None] | None] = contextvars.ContextVar(
    "gemini_request_metadata", default=None
)


@contextmanager
def request_budget_scope(budget: GeminiRequestBudget):
    token = _CURRENT_BUDGET.set(budget)
    try:
        yield budget
    finally:
        _CURRENT_BUDGET.reset(token)


@contextmanager
def request_context(model: str | None, request_type: str):
    token = _CURRENT_REQUEST.set((str(model) if model else None, str(request_type)))
    try:
        yield
    finally:
        _CURRENT_REQUEST.reset(token)


def current_request_budget(default_max_requests: int = 6,
                           default_elapsed_s: float = 90.0) -> GeminiRequestBudget:
    current = _CURRENT_BUDGET.get()
    if current is not None:
        return current
    env_max = os.environ.get("SA_VIRAL_BOT_GEMINI_MAX_HTTP_OPERATIONS", "").strip()
    env_elapsed = os.environ.get("SA_VIRAL_BOT_GEMINI_BUDGET_SECONDS", "").strip()
    try:
        default_max_requests = int(env_max) if env_max else default_max_requests
    except ValueError:
        pass
    try:
        default_elapsed_s = float(env_elapsed) if env_elapsed else default_elapsed_s
    except ValueError:
        pass
    return GeminiRequestBudget(default_max_requests, default_elapsed_s)


def stable_route_id(project_id: str | None) -> str:
    """Return a stable, non-reversible scheduler key; never persist a project ID."""
    value = str(project_id or "unknown-project").strip().casefold() or "unknown-project"
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()


def validate_project_id(project_id: str | None) -> str:
    """Validate non-secret Google project metadata without including it in errors."""
    value = str(project_id or "").strip()
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", value):
        raise ValueError("GEMINI_PROJECT_ID_MISSING_OR_INVALID")
    return value


def _safe_provider_code(value: Any) -> str:
    text = str(value or "").strip()
    return text[:80] if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", text) else "UNKNOWN"


def _retry_after_header(headers: Mapping[str, Any] | None, now: float) -> float | None:
    if not headers:
        return None
    raw = next((str(v) for k, v in headers.items() if str(k).casefold() == "retry-after"), "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=_dt.timezone.utc)
            return max(0.0, when.timestamp() - now)
        except Exception:
            return None


def _delay_value(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    text = str(value or "").strip().casefold()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s)?", text)
    if not match:
        return None
    amount = float(match.group(1))
    return amount / 1000.0 if match.group(2) == "ms" else amount


def _structured_retry_after(value: Any) -> float | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold() in {"retrydelay", "retry_after", "retryafter"}:
                parsed = _delay_value(child)
                if parsed is not None:
                    return parsed
        for child in value.values():
            found = _structured_retry_after(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _structured_retry_after(child)
            if found is not None:
                return found
    return None


def _error_fields(body: bytes | str | None) -> tuple[str, str, str, float | None]:
    if isinstance(body, bytes):
        text = body[:1_000_000].decode("utf-8", "replace")
    else:
        text = str(body or "")[:1_000_000]
    try:
        data = json.loads(text)
    except Exception:
        data = {}
    err = data.get("error", data) if isinstance(data, dict) else {}
    if not isinstance(err, dict):
        err = {}
    provider_code = _safe_provider_code(err.get("status") or err.get("reason") or err.get("code"))
    detail_parts: list[str] = []
    message = err.get("message")
    if isinstance(message, str):
        detail_parts.append(message[:500])
    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key).casefold() in {"reason", "status", "quotaid", "quotametric", "domain", "code"}:
                    if isinstance(child, (str, int)):
                        detail_parts.append(str(child)[:120])
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
    collect(err.get("details", []))
    detail = " ".join(detail_parts).casefold()
    return provider_code, detail, text, _structured_retry_after(err)


def _safe_summary(status: int | None, category: str, provider_code: str) -> str:
    status_text = f"HTTP {status}" if status is not None else "NETWORK"
    code = provider_code if provider_code != "UNKNOWN" else ""
    return f"{status_text} {category}" + (f" ({code})" if code else "")


def classify_http_response(status: int, headers: Mapping[str, Any] | None = None,
                            body: bytes | str | None = None, *, model: str | None = None,
                            now: float | None = None) -> GeminiFailure:
    now = time.time() if now is None else float(now)
    provider_code, detail, _, structured_delay = _error_fields(body)
    detail = (provider_code + " " + detail).casefold()
    retry_after = _retry_after_header(headers, now)
    if retry_after is None:
        retry_after = structured_delay
    status = int(status)
    if 200 <= status < 300:
        return GeminiFailure(status, "NONE", "SUCCESS", False, "none", None, _safe_summary(status, "SUCCESS", "NONE"))
    if status == 400:
        failed_precondition = "failed_precondition" in detail or "billing" in detail or "precondition" in detail
        category = "PRECONDITION_OR_BILLING" if failed_precondition else "INVALID_REQUEST"
        retryable = False
        scope = "none"
    elif status == 401:
        category, retryable, scope = "AUTHENTICATION_FAILURE", False, "none"
    elif status == 402:
        category, retryable, scope = "PAYMENT_OR_CREDITS_REQUIRED", False, "none"
    elif status == 403:
        category, retryable, scope = "PERMISSION_OR_BILLING_RESTRICTION", False, "none"
    elif status == 404:
        model_missing = "model_not_found" in detail or "model not found" in detail
        category = "MODEL_UNAVAILABLE" if model_missing else "RESOURCE_NOT_FOUND"
        retryable, scope = False, "model" if model_missing else "none"
    elif status == 429:
        # A generic QUOTA_EXCEEDED/RESOURCE_EXHAUSTED response does not establish
        # that a daily allowance is exhausted. Require an explicit daily marker.
        daily = any(token in detail for token in (
            "daily", "per_day", "perday", "requestsperday", "requests_per_day", "rpd"
        ))
        short = any(token in detail for token in (
            "rate_limit_exceeded", "too_many_requests", "per_minute", "perminute",
            "per_second", "requestsperminute", "requests_per_minute", "rpm", "tpm"
        ))
        if daily:
            category, retryable = "PROJECT_MODEL_DAILY_QUOTA", False
        elif short:
            category, retryable = "SHORT_WINDOW_RATE_LIMIT", True
        else:
            category, retryable = "QUOTA_OR_RATE_LIMIT_UNKNOWN", True
        scope = "project_model"
        if retry_after is None:
            retry_after = 60.0
    elif status in (408, 425) or 500 <= status <= 599:
        category, retryable, scope = ("TRANSIENT_PROVIDER_FAILURE", True, "project_model")
    else:
        category, retryable, scope = "HTTP_ERROR_OTHER", False, "none"
    safe = _safe_summary(status, category, provider_code)
    return GeminiFailure(status, provider_code, category, retryable, scope, retry_after, safe)


def classify_exception(exc: BaseException, *, model: str | None = None,
                       now: float | None = None) -> GeminiFailure:
    now = time.time() if now is None else float(now)
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) if response is not None else None
    if status is None:
        status = getattr(exc, "status_code", None)
    if status is None:
        code = getattr(exc, "code", None)
        if isinstance(code, int):
            status = code
    headers = getattr(response, "headers", None) if response is not None else None
    body: bytes | str | None = None
    if response is not None:
        try:
            body = response.content
        except Exception:
            try:
                body = response.text
            except Exception:
                body = None
    message = str(exc)
    if status is None:
        m = re.search(r"\b(400|401|402|403|404|408|425|429|5\d\d)\b", message)
        if m:
            status = int(m.group(1))
    if status is not None:
        if body is None:
            body = message
        return classify_http_response(int(status), headers, body, model=model, now=now)
    low = (type(exc).__name__ + " " + message).casefold()
    if any(x in low for x in ("timeout", "timed out", "deadline_exceeded")):
        category = "NETWORK_TIMEOUT"
    elif isinstance(exc, (ConnectionError, OSError)) or any(x in low for x in ("remoteprotocolerror", "server disconnected", "connection reset", "connection aborted", "connecterror", "networkerror", "network_failure", "temporarily unavailable")):
        category = "NETWORK_FAILURE"
    else:
        category = "CLIENT_OR_TRANSPORT_FAILURE"
    return GeminiFailure(None, "NONE", category, category != "CLIENT_OR_TRANSPORT_FAILURE",
                         "project_model", None, _safe_summary(None, category, "NONE"))


def backoff_delay(attempt: int, *, base_s: float = 1.0, max_s: float = 30.0,
                  jitter_fraction: float = 0.25,
                  random_value: Callable[[], float] = random.random) -> float:
    exponent = max(0, int(attempt))
    nominal = min(max(0.0, float(max_s)), max(0.0, float(base_s)) * (2 ** exponent))
    jitter = max(0.0, min(1.0, float(jitter_fraction)))
    return nominal + nominal * jitter * random_value()


def next_quota_reset(now: float | None = None) -> float:
    now = time.time() if now is None else float(now)
    try:
        from zoneinfo import ZoneInfo
        current = _dt.datetime.fromtimestamp(now, ZoneInfo("America/Los_Angeles"))
    except Exception:
        current = _dt.datetime.fromtimestamp(now, _dt.timezone(_dt.timedelta(hours=-8)))
    return (current + _dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


@dataclass(frozen=True)
class _Lease:
    request_id: str
    route_id: str
    model: str
    request_type: str
    queued_at: float
    started_at: float


class GeminiRequestScheduler:
    """Fair SQLite queue shared by all Gemini clients in this development root."""

    def __init__(self, db_path: str | os.PathLike[str] | None = None, *, mode: str = "production",
                 max_in_flight: int | None = None, min_interval_s: float | None = None,
                 per_project_in_flight: int = 1, per_model_in_flight: int | None = None,
                 queue_limit: int = 64, queue_timeout_s: float = 120.0,
                 lease_timeout_s: float = 300.0, poll_interval_s: float = 0.025,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.mode = str(mode).casefold()
        diagnostic = self.mode == "diagnostic"
        self.max_in_flight = max(1, int(max_in_flight if max_in_flight is not None else (1 if diagnostic else 4)))
        self.min_interval_s = max(0.0, float(min_interval_s if min_interval_s is not None else (3.0 if diagnostic else 0.25)))
        self.per_project_in_flight = max(1, int(per_project_in_flight))
        self.per_model_in_flight = max(1, int(per_model_in_flight if per_model_in_flight is not None else (1 if diagnostic else 2)))
        self.queue_limit = max(1, int(queue_limit))
        self.queue_timeout_s = max(0.1, float(queue_timeout_s))
        self.lease_timeout_s = max(1.0, float(lease_timeout_s))
        self.poll_interval_s = max(0.001, float(poll_interval_s))
        self.clock = clock
        self.sleep = sleep
        if db_path is None:
            configured = os.environ.get("SA_VIRAL_BOT_GEMINI_SCHEDULER_DB", "").strip()
            if configured:
                db_path = configured
            else:
                db_path = pathlib.Path(__file__).resolve().parent / "logs" / "gemini_request_scheduler.sqlite3"
        self.db_path = pathlib.Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "GeminiRequestScheduler":
        mode = os.environ.get("SA_VIRAL_BOT_GEMINI_SCHEDULER_MODE", "production").strip().casefold()
        def integer(name: str, default: int) -> int:
            try: return int(os.environ.get(name, default))
            except (TypeError, ValueError): return default
        def number(name: str, default: float) -> float:
            try: return float(os.environ.get(name, default))
            except (TypeError, ValueError): return default
        diagnostic = mode == "diagnostic"
        return cls(
            mode=mode,
            max_in_flight=integer("SA_VIRAL_BOT_GEMINI_MAX_IN_FLIGHT", 1 if diagnostic else 4),
            min_interval_s=number("SA_VIRAL_BOT_GEMINI_MIN_INTERVAL_SECONDS", 3.0 if diagnostic else 0.25),
            per_project_in_flight=integer("SA_VIRAL_BOT_GEMINI_PER_PROJECT_IN_FLIGHT", 1),
            per_model_in_flight=integer("SA_VIRAL_BOT_GEMINI_PER_MODEL_IN_FLIGHT", 1 if diagnostic else 2),
            queue_limit=integer("SA_VIRAL_BOT_GEMINI_QUEUE_LIMIT", 64),
            queue_timeout_s=number("SA_VIRAL_BOT_GEMINI_QUEUE_TIMEOUT_SECONDS", 120.0),
        )

    def _connect(self) -> sqlite3.Connection:
        class ClosingConnection(sqlite3.Connection):
            def __exit__(self, exc_type, exc_value, traceback):
                try:
                    return super().__exit__(exc_type, exc_value, traceback)
                finally:
                    self.close()
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None,
                               factory=ClosingConnection)
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS scheduler_global (
                    id INTEGER PRIMARY KEY CHECK (id=1),
                    last_start REAL NOT NULL DEFAULT 0,
                    global_cooldown REAL NOT NULL DEFAULT 0,
                    failure_window_start REAL NOT NULL DEFAULT 0,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    service_seq INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO scheduler_global(id) VALUES (1);
                CREATE TABLE IF NOT EXISTS request_queue (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL UNIQUE,
                    owner TEXT NOT NULL,
                    route_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    request_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    enqueued_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    lease_until REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS request_queue_status_seq ON request_queue(status, seq);
                CREATE TABLE IF NOT EXISTS route_state (
                    route_id TEXT PRIMARY KEY,
                    cooldown_until REAL NOT NULL DEFAULT 0,
                    last_served_seq INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS model_state (
                    model TEXT PRIMARY KEY,
                    cooldown_until REAL NOT NULL DEFAULT 0,
                    last_served_seq INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS route_model_state (
                    route_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    last_start REAL NOT NULL DEFAULT 0,
                    cooldown_until REAL NOT NULL DEFAULT 0,
                    failure_window_start REAL NOT NULL DEFAULT 0,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    last_served_seq INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(route_id, model)
                );
            """)

    @staticmethod
    def _state(conn: sqlite3.Connection, table: str, key_col: str, key: str) -> tuple[Any, ...] | None:
        return conn.execute(f"SELECT * FROM {table} WHERE {key_col}=?", (key,)).fetchone()

    def cooldown_until(self, route_id: str, model: str, check_global: bool = True) -> float:
        with self._connect() as conn:
            now = self.clock()
            route = self._state(conn, "route_state", "route_id", route_id)
            route_cd = float(route[1]) if route else 0.0
            mod = self._state(conn, "model_state", "model", model)
            model_cd = float(mod[1]) if mod else 0.0
            pair = conn.execute("SELECT cooldown_until FROM route_model_state WHERE route_id=? AND model=?", (route_id, model)).fetchone()
            pair_cd = float(pair[0]) if pair else 0.0
            glob = conn.execute("SELECT global_cooldown FROM scheduler_global WHERE id=1").fetchone() if check_global else None
            return max(now, route_cd, model_cd, float(glob[0]) if glob else 0.0, pair_cd)

    def import_project_model_cooldown(self, project_id: str, model: str, until: float) -> None:
        route_id = stable_route_id(project_id)
        until = float(until)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO route_model_state(route_id,model) VALUES (?,?)", (route_id, str(model)))
            conn.execute("UPDATE route_model_state SET cooldown_until=MAX(cooldown_until,?) WHERE route_id=? AND model=?",
                         (until, route_id, str(model)))
            conn.commit()

    def import_model_cooldown(self, model: str, until: float) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO model_state(model) VALUES (?)", (str(model),))
            conn.execute("UPDATE model_state SET cooldown_until=MAX(cooldown_until,?) WHERE model=?", (float(until), str(model)))
            conn.commit()

    def acquire(self, route_id: str, model: str, request_type: str, *,
                queue_timeout_s: float | None = None) -> _Lease:
        route_id = str(route_id)
        model = str(model or "unknown-model")
        request_type = str(request_type or "generation")
        timeout = self.queue_timeout_s if queue_timeout_s is None else min(self.queue_timeout_s, max(0.01, float(queue_timeout_s)))
        started_wait = time.monotonic()
        deadline = started_wait + timeout
        request_id = uuid.uuid4().hex
        owner = f"{os.getpid()}:{threading.get_ident()}:{uuid.uuid4().hex[:8]}"
        now = self.clock()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM request_queue WHERE status='queued' AND expires_at<?", (now,))
            conn.execute("DELETE FROM request_queue WHERE status='active' AND lease_until<?", (now,))
            size = conn.execute("SELECT COUNT(*) FROM request_queue").fetchone()[0]
            if size >= self.queue_limit:
                conn.rollback()
                raise GeminiQueueFull("Gemini scheduler queue is full")
            conn.execute("INSERT INTO request_queue(request_id,owner,route_id,model,request_type,status,enqueued_at,expires_at) VALUES (?,?,?,?,?,'queued',?,?)",
                         (request_id, owner, route_id, model, request_type, now, now + timeout))
            conn.commit()

        while True:
            now = self.clock()
            if time.monotonic() >= deadline:
                with self._connect() as conn:
                    conn.execute("DELETE FROM request_queue WHERE request_id=? AND owner=?", (request_id, owner))
                raise GeminiQueueTimeout("Gemini scheduler queue wait exceeded its budget")
            wait_s = self.poll_interval_s
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM request_queue WHERE status='queued' AND expires_at<?", (now,))
                conn.execute("DELETE FROM request_queue WHERE status='active' AND lease_until<?", (now,))
                current = conn.execute("SELECT status,route_id,model,request_type,enqueued_at FROM request_queue WHERE request_id=? AND owner=?",
                                       (request_id, owner)).fetchone()
                if current is None:
                    conn.rollback()
                    raise GeminiQueueTimeout("Gemini scheduler request expired in queue")
                global_row = conn.execute("SELECT last_start,global_cooldown,service_seq FROM scheduler_global WHERE id=1").fetchone()
                active_count = conn.execute("SELECT COUNT(*) FROM request_queue WHERE status='active'").fetchone()[0]
                next_allowed = float(global_row[0]) + self.min_interval_s
                global_cooldown = float(global_row[1])
                if active_count >= self.max_in_flight:
                    wait_s = self.poll_interval_s
                elif global_cooldown > now:
                    wait_s = min(self.poll_interval_s, max(0.001, global_cooldown - now))
                elif next_allowed > now:
                    wait_s = min(self.poll_interval_s, max(0.001, next_allowed - now))
                else:
                    queued = conn.execute("SELECT seq,request_id,owner,route_id,model,request_type,enqueued_at FROM request_queue WHERE status='queued' ORDER BY seq").fetchall()
                    eligible: list[tuple[tuple[int,int,int,int], tuple[Any, ...]]] = []
                    earliest_cooldown = None
                    for row in queued:
                        seq, qid, qowner, qroute, qmodel, qtype, qenqueued = row
                        rstate = self._state(conn, "route_state", "route_id", qroute)
                        mstate = self._state(conn, "model_state", "model", qmodel)
                        pstate = conn.execute("SELECT cooldown_until,last_served_seq FROM route_model_state WHERE route_id=? AND model=?", (qroute,qmodel)).fetchone()
                        route_cd = float(rstate[1]) if rstate else 0.0
                        model_cd = float(mstate[1]) if mstate else 0.0
                        pair_cd = float(pstate[0]) if pstate else 0.0
                        cooldown = max(route_cd, model_cd, pair_cd)
                        if cooldown > now:
                            earliest_cooldown = cooldown if earliest_cooldown is None else min(earliest_cooldown, cooldown)
                            continue
                        active_route = conn.execute("SELECT COUNT(*) FROM request_queue WHERE status='active' AND route_id=?", (qroute,)).fetchone()[0]
                        active_model = conn.execute("SELECT COUNT(*) FROM request_queue WHERE status='active' AND model=?", (qmodel,)).fetchone()[0]
                        active_pair = conn.execute("SELECT COUNT(*) FROM request_queue WHERE status='active' AND route_id=? AND model=?", (qroute,qmodel)).fetchone()[0]
                        if active_route >= self.per_project_in_flight or active_model >= self.per_model_in_flight or active_pair >= 1:
                            continue
                        route_turn = int(rstate[2]) if rstate else 0
                        model_turn = int(mstate[2]) if mstate else 0
                        pair_turn = int(pstate[1]) if pstate else 0
                        eligible.append(((route_turn, model_turn, pair_turn, int(seq)), row))
                    if eligible:
                        _, chosen = min(eligible, key=lambda item: item[0])
                        seq, qid, qowner, qroute, qmodel, qtype, qenqueued = chosen
                        if qid == request_id and qowner == owner:
                            new_seq = int(global_row[2]) + 1
                            lease_until = now + self.lease_timeout_s
                            conn.execute("UPDATE request_queue SET status='active',lease_until=? WHERE request_id=? AND owner=?",
                                         (lease_until, request_id, owner))
                            conn.execute("UPDATE scheduler_global SET last_start=?,service_seq=? WHERE id=1", (now,new_seq))
                            conn.execute("INSERT OR IGNORE INTO route_state(route_id) VALUES (?)", (route_id,))
                            conn.execute("UPDATE route_state SET last_served_seq=? WHERE route_id=?", (new_seq,route_id))
                            conn.execute("INSERT OR IGNORE INTO model_state(model) VALUES (?)", (model,))
                            conn.execute("UPDATE model_state SET last_served_seq=? WHERE model=?", (new_seq,model))
                            conn.execute("INSERT OR IGNORE INTO route_model_state(route_id,model) VALUES (?,?)", (route_id,model))
                            conn.execute("UPDATE route_model_state SET last_start=?,last_served_seq=? WHERE route_id=? AND model=?", (now,new_seq,route_id,model))
                            conn.commit()
                            return _Lease(request_id, route_id, model, request_type, float(qenqueued), now)
                        # Another request is ahead under the fair route/model order.
                        wait_s = min(self.poll_interval_s, 0.01)
                    elif earliest_cooldown is not None:
                        wait_s = min(self.poll_interval_s, max(0.001, earliest_cooldown - now))
                    conn.commit()
            self.sleep(max(0.001, min(wait_s, max(0.001, deadline - time.monotonic()))))

    def release(self, lease: _Lease, failure: GeminiFailure,
                *, now: float | None = None) -> float:
        now = self.clock() if now is None else float(now)
        retry_delay = failure.retry_after_s
        if failure.status == 429 and retry_delay is None:
            retry_delay = 60.0
        if (failure.status is not None and 500 <= failure.status <= 599) or failure.category.startswith("NETWORK_"):
            retry_delay = retry_delay if retry_delay is not None else 1.0
        retry_delay = max(0.0, float(retry_delay)) if retry_delay is not None else 0.0
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM request_queue WHERE request_id=?", (lease.request_id,))
            conn.execute("INSERT OR IGNORE INTO route_model_state(route_id,model) VALUES (?,?)", (lease.route_id,lease.model))
            if failure.status is not None and 200 <= failure.status < 300:
                conn.execute("UPDATE route_model_state SET failure_count=0,failure_window_start=0,cooldown_until=0 WHERE route_id=? AND model=?",
                             (lease.route_id,lease.model))
                conn.execute("UPDATE scheduler_global SET failure_count=0,failure_window_start=0,global_cooldown=0 WHERE id=1")
            elif failure.status == 429:
                if failure.category == "PROJECT_MODEL_DAILY_QUOTA":
                    retry_delay = max(retry_delay, next_quota_reset(now) - now)
                until = now + retry_delay
                conn.execute("UPDATE route_model_state SET cooldown_until=MAX(cooldown_until,?),failure_count=failure_count+1 WHERE route_id=? AND model=?",
                             (until,lease.route_id,lease.model))
            elif failure.retryable:
                row = conn.execute("SELECT failure_window_start,failure_count FROM route_model_state WHERE route_id=? AND model=?",
                                   (lease.route_id,lease.model)).fetchone()
                window_start, count = (float(row[0]), int(row[1])) if row else (0.0,0)
                if now - window_start > 120.0:
                    window_start, count = now, 0
                count += 1
                if count >= 3:
                    retry_delay = max(retry_delay, min(120.0, 30.0 * (2 ** (count - 3))))
                conn.execute("UPDATE route_model_state SET failure_window_start=?,failure_count=?,cooldown_until=MAX(cooldown_until,?) WHERE route_id=? AND model=?",
                             (window_start,count,now+retry_delay,lease.route_id,lease.model))
                if failure.status is not None and 500 <= failure.status <= 599:
                    grow = conn.execute("SELECT failure_window_start,failure_count FROM scheduler_global WHERE id=1").fetchone()
                    gstart,gcount=float(grow[0]),int(grow[1])
                    if now - gstart > 120.0:
                        gstart,gcount=now,0
                    gcount += 1
                    global_cd = now + (2.0 if gcount >= 3 else 0.0)
                    conn.execute("UPDATE scheduler_global SET failure_window_start=?,failure_count=?,global_cooldown=MAX(global_cooldown,?) WHERE id=1",
                                 (gstart,gcount,global_cd))
            conn.commit()
        return retry_delay


_SCHEDULERS: dict[tuple[str, str], GeminiRequestScheduler] = {}
_SCHEDULER_LOCK = threading.Lock()


def get_shared_scheduler() -> GeminiRequestScheduler:
    mode = os.environ.get("SA_VIRAL_BOT_GEMINI_SCHEDULER_MODE", "production").strip().casefold()
    db = os.environ.get("SA_VIRAL_BOT_GEMINI_SCHEDULER_DB", "").strip()
    default_db = str(pathlib.Path(__file__).resolve().parent / "logs" / "gemini_request_scheduler.sqlite3")
    key = (str(pathlib.Path(db).resolve()) if db else default_db, mode)
    with _SCHEDULER_LOCK:
        scheduler = _SCHEDULERS.get(key)
        if scheduler is None:
            scheduler = GeminiRequestScheduler.from_environment()
            _SCHEDULERS[key] = scheduler
        return scheduler


def sanitize_diagnostic(value: Any, *, secret_values: tuple[str, ...] | list[str] = ()) -> str:
    text = str(value or "")
    for secret in secret_values:
        secret = str(secret or "")
        if len(secret) >= 4:
            text = re.sub(re.escape(secret), "[REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)AIza[0-9A-Za-z_-]{20,}|AQ\.[A-Za-z0-9_-]{20,}", "[REDACTED_API_KEY]", text)
    text = re.sub(r"(?i)(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(x-goog-api-key\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)((?:api[_-]?key|credential[_-]?blob|secret[_-]?blob)\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(project[_ -]?id\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", text)
    return text[:1200]


def _emit(event_sink: Callable[[str], Any] | None, event: str) -> None:
    if callable(event_sink):
        try:
            event_sink(event)
            return
        except Exception:
            pass
    logging.getLogger("gemini.request_scheduler").info("%s", event)


def _route_label(route_number: int | str | None, total_routes: int | None) -> str:
    if route_number is None:
        return "route unknown"
    if total_routes and str(total_routes).isdigit():
        return f"route {route_number}/{total_routes}"
    return f"route {route_number}"


def _request_metadata(request: Any) -> tuple[str, str]:
    path = str(getattr(getattr(request, "url", None), "path", ""))
    model = "unknown-model"
    match = re.search(r"/models/([^/:]+)", path)
    if match:
        model = match.group(1)
    low = path.casefold()
    if "generatecontent" in low or "generate_content" in low:
        kind = "generation"
    elif "/models" in low:
        kind = "model_enumeration"
    elif "/upload" in low:
        kind = "file_upload"
    elif "/files" in low:
        kind = "file_operation"
    else:
        kind = "gemini_http"
    contextual = _CURRENT_REQUEST.get()
    if contextual:
        model = contextual[0] or model
        kind = contextual[1] or kind
    if kind in {"grounded_search", "google_search"}:
        kind = "grounded_search"
    return model, kind


class ScheduledHTTPTransport:
    """Sync httpx transport that acquires a cross-process lease per HTTP request."""

    def __init__(self, scheduler: GeminiRequestScheduler, route_id: str, *,
                 route_number: int | str | None = None, total_routes: int | None = None,
                 event_sink: Callable[[str], Any] | None = None, inner: Any = None,
                 project_id_for_redaction: str | None = None) -> None:
        import httpx
        self._httpx = httpx
        self.scheduler = scheduler
        self.route_id = route_id
        self.route_label = _route_label(route_number, total_routes)
        self.event_sink = event_sink
        self.project_id_for_redaction = str(project_id_for_redaction or "")
        self.inner = inner if inner is not None else httpx.HTTPTransport(retries=0)

    def handle_request(self, request: Any) -> Any:
        model, request_type = _request_metadata(request)
        from quota_runtime import gemini_admission
        admission=None
        _request_phase='scheduler'  # SA_GEMINI_PREHTTP_ADMISSION_DIAGNOSTICS_20261103
        budget = _CURRENT_BUDGET.get()
        if budget is None:
            budget = current_request_budget(default_max_requests=1)
        if budget.remaining_operations <= 0 or budget.remaining_s <= 0:
            raise GeminiRequestBudgetExceeded('Gemini request budget exhausted before queueing')
        queue_wait_start = time.monotonic()
        lease = self.scheduler.acquire(self.route_id, model, request_type,
                                       queue_timeout_s=budget.remaining_s)
        queue_wait = time.monotonic() - queue_wait_start
        started = time.monotonic()
        try:
            budget.consume()
            _request_phase='admission'
            admission=gemini_admission(self.project_id_for_redaction,model,request_type,request.content)
            _request_phase='network'
            response = self.inner.handle_request(request)
            try:
                response.read()
            except Exception:
                pass
            failure = classify_http_response(int(response.status_code), response.headers,
                                             getattr(response, "content", b""), model=model)
            _request_phase='response_accounting'
            if admission:admission.finish(response)
            retry_delay = self.scheduler.release(lease, failure)
            elapsed = time.monotonic() - started
            event = (f"gemini_request route={self.route_label} model={model} type={request_type} "
                     f"queue_ms={queue_wait*1000:.1f} duration_ms={elapsed*1000:.1f} "
                     f"http={response.status_code} class={failure.category} "
                     f"retry_delay_ms={retry_delay*1000:.0f}")
            _emit(self.event_sink, sanitize_diagnostic(event, secret_values=[self.project_id_for_redaction]))
            return response
        except BaseException as exc:
            if admission:admission.uncertain()
            if not isinstance(exc, GeminiRequestBudgetExceeded):
                # Local pre-HTTP holds must not be reported as network failures
                # or cause cooldowns for an otherwise healthy Gemini project.
                if _request_phase=='admission':
                    from shared_quota import Deferred as _QuotaDeferred
                    _category=('LOCAL_ADMISSION_HOLD' if isinstance(exc,_QuotaDeferred)
                               else 'LOCAL_ADMISSION_EXCEPTION')
                    failure=GeminiFailure(None,'NONE',_category,False,'none',None,_category)
                else:
                    failure = classify_exception(exc, model=model)
                retry_delay = self.scheduler.release(lease, failure)
                elapsed = time.monotonic() - started
                event = (f"gemini_request route={self.route_label} model={model} type={request_type} "
                         f"queue_ms={queue_wait*1000:.1f} duration_ms={elapsed*1000:.1f} "
                         f"http=NONE class={failure.category} phase={_request_phase} "
                         f"exception_type={type(exc).__name__} "
                         f"cause_type={type(exc.__cause__).__name__ if exc.__cause__ else 'NONE'} "
                         f"retry_delay_ms={retry_delay*1000:.0f}")
                _emit(self.event_sink, sanitize_diagnostic(event, secret_values=[self.project_id_for_redaction]))
            else:
                self.scheduler.release(lease, GeminiFailure(None,"NONE","BUDGET_EXHAUSTED",False,"none",None,
                                                             "Gemini HTTP-operation budget exhausted"))
            raise

    def close(self) -> None:
        close = getattr(self.inner, "close", None)
        if callable(close):
            close()


class ScheduledAsyncHTTPTransport:
    """Async counterpart so future SDK async calls share the same SQLite queue."""

    def __init__(self, scheduler: GeminiRequestScheduler, route_id: str, *,
                 route_number: int | str | None = None, total_routes: int | None = None,
                 event_sink: Callable[[str], Any] | None = None, inner: Any = None,
                 project_id_for_redaction: str | None = None) -> None:
        import httpx
        self._httpx = httpx
        self.scheduler = scheduler
        self.route_id = route_id
        self.route_label = _route_label(route_number, total_routes)
        self.event_sink = event_sink
        self.project_id_for_redaction = str(project_id_for_redaction or "")
        self.inner = inner if inner is not None else httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request: Any) -> Any:
        import asyncio
        model, request_type = _request_metadata(request)
        from quota_runtime import gemini_admission
        admission=None
        _request_phase='scheduler'  # SA_GEMINI_PREHTTP_ADMISSION_DIAGNOSTICS_20261103
        budget = _CURRENT_BUDGET.get()
        if budget is None:
            budget = current_request_budget(default_max_requests=1)
        if budget.remaining_operations <= 0 or budget.remaining_s <= 0:
            raise GeminiRequestBudgetExceeded('Gemini request budget exhausted before queueing')
        queue_wait_start = time.monotonic()
        lease = await asyncio.to_thread(self.scheduler.acquire, self.route_id, model, request_type,
                                        queue_timeout_s=budget.remaining_s)
        queue_wait = time.monotonic() - queue_wait_start
        started = time.monotonic()
        try:
            budget.consume()
            _request_phase='admission'
            admission=gemini_admission(self.project_id_for_redaction,model,request_type,request.content)
            _request_phase='network'
            response = await self.inner.handle_async_request(request)
            try:
                await response.aread()
            except Exception:
                pass
            failure = classify_http_response(int(response.status_code), response.headers,
                                             getattr(response, "content", b""), model=model)
            _request_phase='response_accounting'
            if admission:admission.finish(response)
            retry_delay = await asyncio.to_thread(self.scheduler.release, lease, failure)
            elapsed = time.monotonic() - started
            event = (f"gemini_request route={self.route_label} model={model} type={request_type} "
                     f"queue_ms={queue_wait*1000:.1f} duration_ms={elapsed*1000:.1f} "
                     f"http={response.status_code} class={failure.category} retry_delay_ms={retry_delay*1000:.0f}")
            _emit(self.event_sink, sanitize_diagnostic(event, secret_values=[self.project_id_for_redaction]))
            return response
        except BaseException as exc:
            if admission:admission.uncertain()
            if not isinstance(exc, GeminiRequestBudgetExceeded):
                # Local pre-HTTP holds must not be reported as network failures
                # or cause cooldowns for an otherwise healthy Gemini project.
                if _request_phase=='admission':
                    from shared_quota import Deferred as _QuotaDeferred
                    _category=('LOCAL_ADMISSION_HOLD' if isinstance(exc,_QuotaDeferred)
                               else 'LOCAL_ADMISSION_EXCEPTION')
                    failure=GeminiFailure(None,'NONE',_category,False,'none',None,_category)
                else:
                    failure = classify_exception(exc, model=model)
                retry_delay = await asyncio.to_thread(self.scheduler.release, lease, failure)
                elapsed = time.monotonic() - started
                event = (f"gemini_request route={self.route_label} model={model} type={request_type} "
                         f"queue_ms={queue_wait*1000:.1f} duration_ms={elapsed*1000:.1f} "
                         f"http=NONE class={failure.category} phase={_request_phase} "
                         f"exception_type={type(exc).__name__} "
                         f"cause_type={type(exc.__cause__).__name__ if exc.__cause__ else 'NONE'} "
                         f"retry_delay_ms={retry_delay*1000:.0f}")
                _emit(self.event_sink, sanitize_diagnostic(event, secret_values=[self.project_id_for_redaction]))
            else:
                await asyncio.to_thread(self.scheduler.release, lease,
                                        GeminiFailure(None,"NONE","BUDGET_EXHAUSTED",False,"none",None,
                                                      "Gemini HTTP-operation budget exhausted"))
            raise

    async def aclose(self) -> None:
        close = getattr(self.inner, "aclose", None)
        if callable(close):
            await close()


def create_scheduled_genai_client(api_key: str | None = None, *, project_id: str | None = None,
                                  route_number: int | str | None = None, total_routes: int | None = None,
                                  scheduler: GeminiRequestScheduler | None = None,
                                  event_sink: Callable[[str], Any] | None = None,
                                  timeout_ms: int = 30_000, inner_transport: Any = None) -> Any:
    """Create a google-genai client with SDK retries disabled and scheduled transports."""
    from google import genai
    from google.genai import types
    import httpx

    scheduler = scheduler or get_shared_scheduler()
    project_id = validate_project_id(project_id)
    route_id = stable_route_id(project_id)
    sync_inner = inner_transport if inner_transport is not None else httpx.HTTPTransport(retries=0)
    async_inner = httpx.AsyncHTTPTransport(retries=0)
    sync_transport = ScheduledHTTPTransport(
        scheduler, route_id, route_number=route_number, total_routes=total_routes,
        event_sink=event_sink, inner=sync_inner, project_id_for_redaction=project_id,
    )
    async_transport = ScheduledAsyncHTTPTransport(
        scheduler, route_id, route_number=route_number, total_routes=total_routes,
        event_sink=event_sink, inner=async_inner, project_id_for_redaction=project_id,
    )
    retry = types.HttpRetryOptions(attempts=1, initial_delay=1.0, max_delay=1.0,
                                   exp_base=2.0, jitter=0.0)
    options = types.HttpOptions(
        timeout=int(timeout_ms), retry_options=retry,
        client_args={"transport": sync_transport},
        async_client_args={"transport": async_transport},
    )
    return genai.Client(api_key=api_key, http_options=options)


__all__ = [
    "GeminiFailure", "GeminiQueueFull", "GeminiQueueTimeout", "GeminiRequestBudget",
    "GeminiRequestBudgetExceeded", "GeminiRequestScheduler", "ScheduledAsyncHTTPTransport",
    "ScheduledHTTPTransport", "backoff_delay", "classify_exception", "classify_http_response",
    "create_scheduled_genai_client", "current_request_budget", "get_shared_scheduler",
    "next_quota_reset", "request_budget_scope", "request_context", "sanitize_diagnostic",
    "stable_route_id", "validate_project_id",
]
