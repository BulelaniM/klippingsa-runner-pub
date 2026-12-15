"""Regression tests for model fallback when Gemini returns HTTP 503."""
from __future__ import annotations

import types as pytypes
import unittest
from unittest.mock import Mock, patch

import bot


class FakeModels:
    def __init__(self):
        self.attempted = []

    def generate_content(self, model, contents, config):
        from gemini_request_scheduler import current_request_budget
        current_request_budget().consume()
        self.attempted.append(model)
        if model == "gemini-3.6-flash":
            raise RuntimeError("503 UNAVAILABLE simulated high demand")
        return pytypes.SimpleNamespace(text="fallback response")


class GeminiFallback503Tests(unittest.TestCase):
    def test_503_bounded_retry_then_advances_without_daily_quota_classification(self):
        from gemini_request_scheduler import GeminiRequestBudget, request_budget_scope
        chain = [
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ]
        cooldowns = {
            "gemini-3.8-flash": bot.time.time() + 3600,
            "gemini-3.7-flash": bot.time.time() + 3600,
        }
        fake_models = FakeModels()
        fake_client = pytypes.SimpleNamespace(models=fake_models, close=Mock())
        scheduler = Mock()
        budget = GeminiRequestBudget(3, 5)
        state = {'model_cooldown': cooldowns}
        routes = [{'project': 'synthetic-project', 'keys': ['synthetic-key']}]

        # Mock the current scheduling boundary rather than replacing the google
        # package with an incomplete historical SDK. Never read real key routes,
        # write cooldown state, acquire shared lanes, or make network requests.
        with patch('gemini_request_scheduler.create_scheduled_genai_client', return_value=fake_client), \
             patch('gemini_request_scheduler.get_shared_scheduler', return_value=scheduler), \
             patch('gemini_request_scheduler.backoff_delay', return_value=.01), \
             patch.object(bot, 'GEMINI_CASCADE_MODEL_ORDER', tuple(chain)), \
             patch.object(bot, '_gemini_project_key_routes', return_value=routes), \
             patch.object(bot, '_gemini_project_model_cooling', return_value=False), \
             patch.object(bot, '_mark_gemini_project_model_cooldown') as mark_mock, \
             patch.object(bot, 'mark_model') as global_mark, \
             patch.object(bot, 'state', return_value=state), \
             patch.dict(bot.CFG, {'auto_models': True, 'gemini_api_key': 'synthetic-only',
                                  'gemini_project_id': 'synthetic-project'}), \
             patch.object(bot, 'log'), \
             patch.object(bot.time, 'sleep') as sleep_mock, request_budget_scope(budget):
            result = bot.ask("test prompt", retries=1)

        self.assertEqual(result, "fallback response")
        self.assertEqual(fake_models.attempted,
                         ["gemini-3.6-flash", "gemini-3.6-flash", "gemini-3.5-flash"])
        self.assertEqual(budget.operations, 3)
        self.assertEqual(mark_mock.call_count, 2)
        for call in mark_mock.call_args_list:
            self.assertEqual(call.args[:2], ('synthetic-project', 'gemini-3.6-flash'))
            self.assertEqual(call.args[3], 'TRANSIENT_PROVIDER_FAILURE')
            self.assertGreater(call.args[2], bot.time.time() - 1)
        global_mark.assert_not_called()
        scheduler.import_model_cooldown.assert_any_call('gemini-3.8-flash', cooldowns['gemini-3.8-flash'])
        self.assertEqual(sleep_mock.call_count, 2)
        self.assertTrue(all(call.args == (.01,) for call in sleep_mock.call_args_list))

    def test_model_report_labels_503_cooldown_as_temporary_unavailability(self):
        chain = ["gemini-3.6-flash", "gemini-3.5-flash"]
        until = bot.time.time() + 60
        state = {
            "model_cooldown": {"gemini-3.6-flash": until},
            "model_cooldown_reason": {"gemini-3.6-flash": "busy"},
        }
        with patch.object(bot, "model_chain", return_value=chain), \
             patch.object(bot, "state", return_value=state):
            report = bot.gemini_models_report()
        self.assertIn("temporarily unavailable (503)", report[0])
        self.assertTrue(report[1] == "gemini-3.5-flash")

    def test_cascade_order_starts_with_38_36_35_31(self):
        self.assertEqual(
            bot.GEMINI_CASCADE_MODEL_ORDER,
            (
                "gemini-3.8-flash",
                "gemini-3.6-flash",
                "gemini-3.5-flash",
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
            ),
        )

    def test_402_on_route1_skips_to_route2_and_cools_route1(self):
        from gemini_request_scheduler import GeminiRequestBudget, request_budget_scope

        calls = []

        def make_client(api_key, project_id, **kwargs):
            def generate_content(model, contents, config):
                from gemini_request_scheduler import current_request_budget
                current_request_budget().consume()
                calls.append((project_id, api_key, model))
                if project_id == "proj-one":
                    err = RuntimeError("402 RESOURCE_EXHAUSTED prepayment credits are depleted")
                    err.status_code = 402
                    raise err
                return pytypes.SimpleNamespace(text='{"ok": true}')

            return pytypes.SimpleNamespace(
                models=pytypes.SimpleNamespace(generate_content=generate_content),
                close=Mock(),
            )

        routes = [
            {"project": "proj-one", "keys": ["synthetic-k1"]},
            {"project": "proj-two", "keys": ["synthetic-k2"]},
        ]
        scheduler = Mock()
        budget = GeminiRequestBudget(5, 10)
        with patch("gemini_request_scheduler.create_scheduled_genai_client", side_effect=make_client), \
             patch("gemini_request_scheduler.get_shared_scheduler", return_value=scheduler), \
             patch.object(bot, "_gemini_project_key_routes", return_value=routes), \
             patch.object(bot, "_gemini_project_model_cooling", return_value=False), \
             patch.object(bot, "_mark_gemini_project_model_cooldown") as mark_mock, \
             patch.object(bot, "state", return_value={"model_cooldown": {}}), \
             patch.dict(bot.CFG, {"auto_models": True, "model": "gemini-3.8-flash",
                                  "gemini_api_key": "synthetic-k1", "gemini_project_id": "proj-one"}), \
             patch.object(bot, "log"), \
             request_budget_scope(budget):
            out = bot.ask("test prompt", retries=1)

        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(calls, [("proj-one", "synthetic-k1", "gemini-3.8-flash"),
                                 ("proj-two", "synthetic-k2", "gemini-3.8-flash")])
        cooled = [(c.args[0], c.args[1]) for c in mark_mock.call_args_list]
        self.assertIn(("proj-one", "gemini-3.8-flash"), cooled)
        self.assertIn(("proj-one", "gemini-3.1-flash-lite"), cooled)

    def test_503_across_two_routes_advances_to_next_model_without_burning_remaining_routes(self):
        from gemini_request_scheduler import GeminiRequestBudget, request_budget_scope

        calls = []

        def make_client(api_key, project_id, **kwargs):
            def generate_content(model, contents, config):
                from gemini_request_scheduler import current_request_budget
                current_request_budget().consume()
                calls.append((project_id, model))
                if model == "gemini-3.8-flash":
                    raise RuntimeError("503 UNAVAILABLE simulated high demand")
                return pytypes.SimpleNamespace(text="ok-36")

            return pytypes.SimpleNamespace(
                models=pytypes.SimpleNamespace(generate_content=generate_content),
                close=Mock(),
            )

        routes = [
            {"project": f"proj-{i:02d}", "keys": [f"synthetic-k{i}"]}
            for i in range(1, 6)
        ]
        scheduler = Mock()
        budget = GeminiRequestBudget(10, 10)
        with patch("gemini_request_scheduler.create_scheduled_genai_client", side_effect=make_client), \
             patch("gemini_request_scheduler.get_shared_scheduler", return_value=scheduler), \
             patch("gemini_request_scheduler.backoff_delay", return_value=0.0), \
             patch.object(bot, "_gemini_project_key_routes", return_value=routes), \
             patch.object(bot, "_gemini_project_model_cooling", return_value=False), \
             patch.object(bot, "_mark_gemini_project_model_cooldown"), \
             patch.object(bot, "mark_model") as mark_model_mock, \
             patch.object(bot, "state", return_value={"model_cooldown": {}}), \
             patch.dict(bot.CFG, {"auto_models": True, "model": "gemini-3.8-flash",
                                  "gemini_api_key": "synthetic-k1", "gemini_project_id": "proj-01"}), \
             patch.object(bot, "log"), \
             patch.object(bot.time, "sleep"), \
             request_budget_scope(budget):
            out = bot.ask("test prompt", retries=0)

        self.assertEqual(out, "ok-36")
        self.assertEqual(
            calls,
            [("proj-01", "gemini-3.8-flash"), ("proj-02", "gemini-3.8-flash"), ("proj-01", "gemini-3.6-flash")],
        )
        mark_model_mock.assert_called_once()
        self.assertEqual(mark_model_mock.call_args.args[0], "gemini-3.8-flash")

    def test_groq_transient_timeout_retries_and_safeguard_fallback(self):
        import json
        import os
        import urllib.request
        from io import BytesIO
        from tools.llm_router import LLMRouter
        import v2_bravos_engine.adapters as ad

        attempted_models = []

        class _FakeResp:
            def __init__(self, body_dict):
                self._raw = json.dumps(body_dict).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=0):
            body = json.loads(req.data.decode("utf-8"))
            model = body["model"]
            attempted_models.append(model)
            if model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b"):
                raise TimeoutError("simulated read timeout")
            return _FakeResp({"choices": [{"message": {"content": 'Here is JSON:\n{"ok": true,}'}}]})

        router = LLMRouter(max_calls_per_video=10)
        with patch.dict(os.environ, {"GROQ_API_KEY": "synthetic-live-groq-key", "SA_BOT_OFFLINE": ""}, clear=False), \
             patch("urllib.request.urlopen", side_effect=fake_urlopen), \
             patch("tools.llm_router.time.sleep"):
            out = router._execute_provider(
                "groq",
                [{"role": "system", "content": "json"}, {"role": "user", "content": "hi"}],
                temperature=0.0,
                max_tokens=512,
            )
        self.assertEqual(out["model"], "openai/gpt-oss-safeguard-20b")
        self.assertEqual(
            attempted_models,
            [
                "openai/gpt-oss-120b",
                "openai/gpt-oss-120b",
                "openai/gpt-oss-20b",
                "openai/gpt-oss-20b",
                "openai/gpt-oss-safeguard-20b",
            ],
        )
        self.assertEqual(ad._extract_json_dict(out["content"]), {"ok": True})
        self.assertEqual(
            ad._extract_json_dict('{"beats": [{"id": "b1"}],}\n\n{"note": "extra"}'),
            {"beats": [{"id": "b1"}]},
        )

    def test_compact_prompt_for_groq_preserves_focus_facts_and_source_text(self):
        import json
        import v2_bravos_engine.adapters as ad

        facts_blob = json.dumps(
            [{"id": f"f{i:02d}", "text": f"SIU verified fact item {i} involving R76.5 million Eskom order.", "source_ref": "SIU"} for i in range(18)],
            indent=2,
        )
        prompt = (
            "Write Chapter 2 documentary beats.\n"
            + ("RULE_PAD " * 300)
            + "\nExact JSON Beat Schema (follow these exact keys):\n"
            + ("SCHEMA_EXAMPLE " * 350)
            + "\nChapter Focus: Trace Eskom trust flows without fabricating entities.\n"
            + "\nSource text:\n"
            + ("SOURCE_EVIDENCE_SENTENCE " * 450)
            + "\n\nRelevant verified facts:\n"
            + facts_blob
        )
        self.assertGreater(len(prompt), 18000)
        compacted = ad._compact_prompt_for_groq(prompt, max_chars=14500)
        self.assertLessEqual(len(compacted), 14500)
        self.assertIn("Chapter Focus: Trace Eskom trust flows without fabricating entities.", compacted)
        self.assertIn("SIU verified fact item 17", compacted)
        src_start = compacted.index("\nSource text:\n") + len("\nSource text:\n")
        src_end = compacted.index("\n...[truncated for provider limit]...")
        self.assertGreaterEqual(src_end - src_start, 3500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
