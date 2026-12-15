from __future__ import annotations

import concurrent.futures
import multiprocessing
import pathlib
import tempfile
import threading
import time
import unittest

import httpx

from gemini_request_scheduler import (
    GeminiFailure,
    GeminiQueueFull,
    GeminiRequestBudget,
    GeminiRequestBudgetExceeded,
    GeminiRequestScheduler,
    backoff_delay,
    classify_exception,
    classify_http_response,
    create_scheduled_genai_client,
    request_budget_scope,
    request_context,
    sanitize_diagnostic,
    stable_route_id,
    validate_project_id,
)


def _process_schedule(db_path: str, route_label: str, out_queue) -> None:
    scheduler = GeminiRequestScheduler(
        db_path, mode="production", max_in_flight=2, min_interval_s=0.01,
        per_project_in_flight=1, per_model_in_flight=2,
        queue_limit=32, queue_timeout_s=10, lease_timeout_s=10,
    )
    route_id = stable_route_id(route_label)
    for _ in range(4):
        lease = scheduler.acquire(route_id, "gemini-3.8-flash", "generation", queue_timeout_s=10)
        start = time.time()
        time.sleep(0.012)
        end = time.time()
        scheduler.release(lease, GeminiFailure(200, "NONE", "SUCCESS", False, "none", None, "HTTP 200 SUCCESS"))
        out_queue.put((route_label, start, end))


class SchedulerClassificationTests(unittest.TestCase):
    def test_http_error_classes(self):
        cases = [
            (400, {"status": "INVALID_ARGUMENT", "message": "bad"}, "INVALID_REQUEST", False),
            (400, {"status": "FAILED_PRECONDITION", "message": "billing disabled"}, "PRECONDITION_OR_BILLING", False),
            (401, {"status": "UNAUTHENTICATED"}, "AUTHENTICATION_FAILURE", False),
            (403, {"status": "PERMISSION_DENIED"}, "PERMISSION_OR_BILLING_RESTRICTION", False),
            (404, {"status": "MODEL_NOT_FOUND"}, "MODEL_UNAVAILABLE", False),
            (429, {"status": "TOO_MANY_REQUESTS", "message": "per minute"}, "SHORT_WINDOW_RATE_LIMIT", True),
            (429, {"status": "QUOTA_EXCEEDED", "message": "daily quota"}, "PROJECT_MODEL_DAILY_QUOTA", False),
            (429, {"status": "QUOTA_EXCEEDED", "message": "quota exceeded"}, "QUOTA_OR_RATE_LIMIT_UNKNOWN", True),
            (429, {"status": "RESOURCE_EXHAUSTED", "message": "resource exhausted"}, "QUOTA_OR_RATE_LIMIT_UNKNOWN", True),
            (500, {"status": "INTERNAL"}, "TRANSIENT_PROVIDER_FAILURE", True),
            (503, {"status": "UNAVAILABLE"}, "TRANSIENT_PROVIDER_FAILURE", True),
        ]
        for status, error, category, retryable in cases:
            with self.subTest(status=status, category=category):
                import json
                result = classify_http_response(status, {}, json.dumps({"error": error}).encode())
                self.assertEqual(result.category, category)
                self.assertEqual(result.retryable, retryable)
                self.assertNotIn(error.get("message", "never-present"), result.safe_summary)

    def test_project_id_validation_is_secret_free_and_fail_closed(self):
        self.assertEqual(validate_project_id("synthetic-project"), "synthetic-project")
        for invalid in (None, "", "AIza" + "x" * 30, "UPPERCASE", "bad project"):
            with self.subTest(invalid_kind="missing_or_invalid"):
                with self.assertRaisesRegex(ValueError, "^GEMINI_PROJECT_ID_MISSING_OR_INVALID$"):
                    validate_project_id(invalid)

    def test_retry_after_header_and_structured_google_retry_info(self):
        import json
        header = classify_http_response(429, {"Retry-After": "7"}, b"{}")
        self.assertEqual(header.retry_after_s, 7.0)
        body = json.dumps({"error": {"status": "RESOURCE_EXHAUSTED", "details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "2.5s"}
        ]}}).encode()
        structured = classify_http_response(429, {}, body)
        self.assertEqual(structured.retry_after_s, 2.5)

    def test_retry_backoff_is_bounded_and_jittered(self):
        self.assertEqual(backoff_delay(0, base_s=2, max_s=10, jitter_fraction=0.25, random_value=lambda: 0), 2)
        self.assertEqual(backoff_delay(2, base_s=2, max_s=10, jitter_fraction=0.25, random_value=lambda: 1), 10)
        self.assertEqual(backoff_delay(8, base_s=2, max_s=10, jitter_fraction=0, random_value=lambda: 0.5), 10)

    def test_network_timeouts_and_failures(self):
        timeout = classify_exception(httpx.ReadTimeout("synthetic timeout"))
        network = classify_exception(httpx.RemoteProtocolError("synthetic disconnect"))
        self.assertEqual(timeout.category, "NETWORK_TIMEOUT")
        self.assertTrue(timeout.retryable)
        self.assertEqual(network.category, "NETWORK_FAILURE")
        self.assertTrue(network.retryable)

    def test_sanitizer_removes_credentials_ids_headers_blobs_and_payloads(self):
        project_id = "synthetic-private-project"
        text = (
            "api_key=AIza" + "A" * 35 + " project_id=" + project_id
            + " Authorization: Bearer header-secret x-goog-api-key: header-key"
            + " CredentialBlob=secret-blob response_payload=private-payload"
        )
        safe = sanitize_diagnostic(text, secret_values=[project_id, "private-payload"])
        for token in ("AIza", project_id, "header-secret", "header-key", "secret-blob", "private-payload"):
            self.assertNotIn(token, safe)
        self.assertIn("[REDACTED]", safe)

    def test_request_budget_is_shared_and_bounded(self):
        budget = GeminiRequestBudget(max_requests=2, max_elapsed_s=5)
        self.assertEqual(budget.consume(), 1)
        self.assertEqual(budget.consume(), 2)
        with self.assertRaises(GeminiRequestBudgetExceeded):
            budget.consume()


class SchedulerConcurrencyTests(unittest.TestCase):
    def _scheduler(self, path: pathlib.Path, **kwargs):
        # SQLite fsync and Windows scheduling can exceed ten seconds under the
        # owner's concurrent workloads. Keep all concurrency/pacing assertions;
        # give the test workload time to reach its synchronization points.
        return GeminiRequestScheduler(path, poll_interval_s=0.003, queue_timeout_s=30,
                                      lease_timeout_s=30, **kwargs)

    def test_diagnostic_thread_stress_is_single_flight_and_paced(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = self._scheduler(pathlib.Path(td) / "scheduler.sqlite3", mode="diagnostic",
                                        max_in_flight=1, min_interval_s=0.01,
                                        per_project_in_flight=1, per_model_in_flight=1,
                                        queue_limit=64)
            lock = threading.Lock()
            active = 0
            peak = 0
            starts = []

            def work(i):
                nonlocal active, peak
                route = stable_route_id(f"project-{i % 4}")
                lease = scheduler.acquire(route, f"gemini-3.{i % 3}-flash", "generation")
                start = time.time()
                with lock:
                    active += 1
                    peak = max(peak, active)
                    starts.append(start)
                time.sleep(0.008)
                with lock:
                    active -= 1
                scheduler.release(lease, GeminiFailure(200, "NONE", "SUCCESS", False, "none", None, "HTTP 200 SUCCESS"))

            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                list(pool.map(work, range(24)))
            self.assertEqual(peak, 1)
            print(f"OBSERVED_MAX_IN_FLIGHT_DIAGNOSTIC={peak}", flush=True)
            self.assertEqual(len(starts), 24)
            self.assertGreaterEqual(min(b - a for a, b in zip(sorted(starts), sorted(starts)[1:])), 0.009)

    def test_production_concurrency_limits_project_and_model_separately(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = self._scheduler(pathlib.Path(td) / "scheduler.sqlite3", mode="production",
                                        max_in_flight=4, min_interval_s=0,
                                        per_project_in_flight=1, per_model_in_flight=2,
                                        queue_limit=64)
            lock = threading.Lock()
            active = 0
            peak = 0
            first_two_admitted = threading.Barrier(2)

            def work(i):
                nonlocal active, peak
                route = stable_route_id(f"project-{i % 4}")
                model = "gemini-3.8-flash" if i % 3 else "gemini-3.7-flash"
                lease = scheduler.acquire(route, model, "generation")
                with lock:
                    active += 1
                    peak = max(peak, active)
                try:
                    if i < 2:
                        try:
                            first_two_admitted.wait(timeout=10.0)
                        except threading.BrokenBarrierError as exc:
                            raise AssertionError("scheduler did not admit two distinct project/model requests concurrently") from exc
                    else:
                        time.sleep(0.01)
                finally:
                    with lock:
                        active -= 1
                    scheduler.release(lease, GeminiFailure(200, "NONE", "SUCCESS", False, "none", None, "HTTP 200 SUCCESS"))

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                list(pool.map(work, range(20)))
            self.assertLessEqual(peak, 4)
            self.assertGreaterEqual(peak, 2)
            print(f"OBSERVED_MAX_IN_FLIGHT_PRODUCTION_THREADS={peak}", flush=True)

    def test_fair_round_robin_serves_other_project_before_same_project_backlog(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = self._scheduler(pathlib.Path(td) / "scheduler.sqlite3", mode="production",
                                        max_in_flight=1, min_interval_s=0,
                                        per_project_in_flight=1, per_model_in_flight=1,
                                        queue_limit=16)
            route_a, route_b = stable_route_id("project-a"), stable_route_id("project-b")
            first = scheduler.acquire(route_a, "model-a", "generation")
            order = []
            lock = threading.Lock()

            def queued(route, label):
                lease = scheduler.acquire(route, "model-a", "generation")
                with lock:
                    order.append(label)
                time.sleep(0.005)
                scheduler.release(lease, GeminiFailure(200,"NONE","SUCCESS",False,"none",None,"HTTP 200 SUCCESS"))

            threads = [threading.Thread(target=queued, args=(route_a,"a1")),
                       threading.Thread(target=queued, args=(route_a,"a2")),
                       threading.Thread(target=queued, args=(route_b,"b1"))]
            for thread in threads: thread.start()
            deadline = time.time() + 3
            while time.time() < deadline:
                with scheduler._connect() as conn:
                    count = conn.execute("SELECT COUNT(*) FROM request_queue WHERE status='queued'").fetchone()[0]
                if count == 3: break
                time.sleep(0.005)
            scheduler.release(first, GeminiFailure(200,"NONE","SUCCESS",False,"none",None,"HTTP 200 SUCCESS"))
            for thread in threads: thread.join(5)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(order[0], "b1")

    def test_bounded_queue_rejects_overflow(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = self._scheduler(pathlib.Path(td) / "scheduler.sqlite3", mode="production",
                                        max_in_flight=1, min_interval_s=0,
                                        per_project_in_flight=1, per_model_in_flight=1,
                                        queue_limit=1)
            held = scheduler.acquire(stable_route_id("project-a"), "model-a", "generation")
            error = []
            def enqueue():
                try:
                    scheduler.acquire(stable_route_id("project-b"), "model-b", "generation", queue_timeout_s=0.1)
                except Exception as exc:
                    error.append(exc)
            thread = threading.Thread(target=enqueue)
            thread.start(); thread.join(2)
            scheduler.release(held, GeminiFailure(200,"NONE","SUCCESS",False,"none",None,"HTTP 200 SUCCESS"))
            self.assertTrue(error)
            self.assertIsInstance(error[0], GeminiQueueFull)

    def test_sqlite_scheduler_is_shared_between_processes(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "shared.sqlite3"
            GeminiRequestScheduler(db, mode="production", max_in_flight=2, min_interval_s=0.01,
                                   per_project_in_flight=1, per_model_in_flight=2,
                                   queue_limit=32, lease_timeout_s=10)
            ctx = multiprocessing.get_context("spawn")
            output = ctx.Queue()
            processes = [ctx.Process(target=_process_schedule, args=(str(db), f"route-{i}", output)) for i in range(2)]
            for process in processes: process.start()
            events = [output.get(timeout=15) for _ in range(8)]
            for process in processes: process.join(15)
            self.assertTrue(all(process.exitcode == 0 for process in processes))
            self.assertEqual(len(events), 8)
            points = sorted([(start, 1) for _,start,_ in events] + [(end, -1) for _,_,end in events])
            active = peak = 0
            for _, delta in points:
                active += delta
                peak = max(peak, active)
            self.assertLessEqual(peak, 2)
            print(f"OBSERVED_MAX_IN_FLIGHT_CROSS_PROCESS={peak}", flush=True)
            starts = sorted(start for _,start,_ in events)
            self.assertGreaterEqual(min(b-a for a,b in zip(starts, starts[1:])), 0.009)

    def test_cooldown_and_circuit_breaker_are_persisted(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = self._scheduler(pathlib.Path(td) / "scheduler.sqlite3", mode="production",
                                        max_in_flight=1, min_interval_s=0, per_project_in_flight=1,
                                        per_model_in_flight=1)
            route = stable_route_id("project-a")
            lease = scheduler.acquire(route, "model-a", "generation")
            failure = classify_http_response(429, {}, b'{"error":{"status":"TOO_MANY_REQUESTS"}}')
            delay = scheduler.release(lease, failure)
            self.assertGreaterEqual(delay, 60)
            self.assertGreater(scheduler.cooldown_until(route, "model-a"), time.time())
            for _ in range(3):
                lease = scheduler.acquire(route, "model-b", "generation")
                scheduler.release(lease, GeminiFailure(503,"UNAVAILABLE","TRANSIENT_PROVIDER_FAILURE",True,"project_model",0.01,"HTTP 503 TRANSIENT_PROVIDER_FAILURE"))
            with scheduler._connect() as conn:
                global_cd = conn.execute("SELECT global_cooldown FROM scheduler_global WHERE id=1").fetchone()[0]
            self.assertGreater(global_cd, time.time())


class ScheduledSDKTests(unittest.TestCase):
    def test_sdk_429_is_one_scheduled_http_operation_with_retry_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = GeminiRequestScheduler(pathlib.Path(td) / "sdk.sqlite3", mode="diagnostic",
                                               max_in_flight=1, min_interval_s=0,
                                               per_project_in_flight=1, per_model_in_flight=1)
            requests = []
            events = []
            def handler(request):
                requests.append(request)
                return httpx.Response(429, json={"error":{"code":429,"status":"RESOURCE_EXHAUSTED","message":"synthetic only"}}, request=request)
            client = create_scheduled_genai_client(
                "synthetic-only", project_id="synthetic-project", route_number=1, total_routes=1,
                scheduler=scheduler, event_sink=events.append, inner_transport=httpx.MockTransport(handler),
            )
            try:
                with request_budget_scope(GeminiRequestBudget(3, 5)), request_context("gemini-3.8-flash", "generation"):
                    with self.assertRaises(Exception):
                        client.models.generate_content(model="gemini-3.8-flash", contents="synthetic")
            finally:
                client.close()
            self.assertEqual(len(requests), 1)
            self.assertEqual(len(events), 1)
            self.assertIn("http=429", events[0])
            self.assertIn("class=QUOTA_OR_RATE_LIMIT_UNKNOWN", events[0])
            self.assertNotIn("synthetic-project", events[0])
            self.assertNotIn("synthetic only", events[0])

    def test_normal_and_grounded_requests_use_shared_transport_limit(self):
        with tempfile.TemporaryDirectory() as td:
            scheduler = GeminiRequestScheduler(pathlib.Path(td) / "shared.sqlite3", mode="diagnostic",
                                               max_in_flight=1, min_interval_s=0,
                                               per_project_in_flight=1, per_model_in_flight=1)
            lock=threading.Lock(); active=0; peak=0; requests=[]
            def handler(request):
                nonlocal active,peak
                with lock:
                    active+=1; peak=max(peak,active); requests.append(request)
                time.sleep(0.01)
                with lock: active-=1
                return httpx.Response(200,json={"candidates":[{"content":{"parts":[{"text":"ok"}]},"finishReason":"STOP"}]},request=request)
            fake=httpx.MockTransport(handler)
            a=create_scheduled_genai_client("fake",project_id="project-a",route_number=1,total_routes=2,scheduler=scheduler,inner_transport=fake)
            b=create_scheduled_genai_client("fake",project_id="project-b",route_number=2,total_routes=2,scheduler=scheduler,inner_transport=fake)
            def call(client,kind):
                with request_budget_scope(GeminiRequestBudget(1,5)), request_context("gemini-3.8-flash",kind):
                    client.models.generate_content(model="gemini-3.8-flash",contents="synthetic")
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    f1=pool.submit(call,a,"generation")
                    f2=pool.submit(call,b,"grounded_search")
                    f1.result(timeout=5); f2.result(timeout=5)
            finally:
                a.close(); b.close()
            self.assertEqual(len(requests),2)
            self.assertEqual(peak,1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
