import logging
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from rewards_farmer.queries import llm_utils


class TestLLMUtilsProviderConfig(unittest.TestCase):
	def test_provider_is_read_dynamically_from_env(self):
		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "local"}, clear=False):
			self.assertEqual(llm_utils._get_llm_base_url(), "http://localhost:11434/v1")
			self.assertEqual(llm_utils._get_llm_model(), "gemma3:4b")

		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "ollama"}, clear=False):
			self.assertEqual(llm_utils._get_llm_base_url(), "http://localhost:11434/v1")

		with mock.patch.dict(
			os.environ,
			{
				"LLM_PROVIDER": "open-router",
				"OPENROUTER_API_KEY": "secret-key",
				"OPENROUTER_MODEL": "openai/gpt-4o-mini",
				"OPENROUTER_TITLE": "rewards-farmer",
			},
			clear=False,
		):
			self.assertEqual(llm_utils._get_llm_base_url(), "https://openrouter.ai/api/v1")
			self.assertEqual(llm_utils._get_llm_model(), "openai/gpt-4o-mini")
			headers = llm_utils._get_llm_headers()
			self.assertEqual(headers["Authorization"], "Bearer secret-key")
			self.assertEqual(headers["X-Title"], "rewards-farmer")

		with mock.patch.dict(
			os.environ,
			{
				"LLM_PROVIDER": "gemini",
				"GEMINI_API_KEY": "ai-studio-key",
			},
			clear=False,
		):
			os.environ.pop("GEMINI_MODEL", None)
			os.environ.pop("GEMINI_BASE_URL", None)
			self.assertEqual(
				llm_utils._get_llm_base_url(),
				"https://generativelanguage.googleapis.com/v1beta/openai",
			)
			self.assertEqual(llm_utils._get_llm_model(), "gemini-2.5-flash")
			headers = llm_utils._get_llm_headers()
			self.assertEqual(headers["Authorization"], "Bearer ai-studio-key")

		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "aistudio", "GEMINI_API_KEY": "k"}, clear=False):
			self.assertEqual(
				llm_utils._get_llm_base_url(),
				"https://generativelanguage.googleapis.com/v1beta/openai",
			)

	def test_openrouter_and_gemini_require_api_key(self):
		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": ""}, clear=False):
			with self.assertRaises(RuntimeError):
				llm_utils._get_llm_headers()

		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": ""}, clear=False):
			with self.assertRaises(RuntimeError):
				llm_utils._get_llm_headers()

	def test_unsupported_provider_raises_value_error(self):
		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "unknown"}, clear=False):
			with self.assertRaises(ValueError):
				llm_utils._get_llm_base_url()

	def test_get_nonempty_llm_response_retries_and_raises_after_limit(self):
		with (
			mock.patch.object(llm_utils, "get_llm_response", side_effect=["", "   ", "valid query"]),
			self.assertLogs(llm_utils.logger, level=logging.WARNING),
		):
			self.assertEqual(llm_utils.get_nonempty_llm_response([]), "valid query")

		with (
			mock.patch.object(llm_utils, "get_llm_response", return_value="   "),
			self.assertLogs(llm_utils.logger, level=logging.WARNING),
			self.assertRaises(RuntimeError),
		):
			llm_utils.get_nonempty_llm_response([])

	def test_task_query_falls_back_when_llm_fails_or_returns_only_url(self):
		with (
			mock.patch.object(llm_utils, "get_nonempty_llm_response", side_effect=RuntimeError("offline")),
			self.assertLogs(llm_utils.logger, level=logging.WARNING),
		):
			self.assertEqual(
				llm_utils.get_search_query_from_task_description("Search on Bing to check the weather"),
				"seattle weather forecast",
			)
			self.assertEqual(
				llm_utils.get_search_query_from_task_description("Search on Bing for vintage guitars"),
				"vintage guitars",
			)

		with mock.patch.object(llm_utils, "get_nonempty_llm_response", return_value="https://example.com/no-q"):
			self.assertEqual(
				llm_utils.get_search_query_from_task_description("Search on Bing for vintage guitars"),
				"vintage guitars",
			)

	def test_related_queries_switches_to_fallback_mid_stream(self):
		with (
			mock.patch.object(
				llm_utils,
				"get_nonempty_llm_response",
				side_effect=["first query", RuntimeError("timeout")],
			),
			mock.patch.object(llm_utils, "get_random_noun", side_effect=["alpha", "beta", "gamma", "delta"]),
			self.assertLogs(llm_utils.logger, level=logging.WARNING),
		):
			results = list(llm_utils.get_related_search_queries("coffee", num_queries=3))

		self.assertEqual(results, ["first query", "coffee alpha beta", "coffee gamma delta"])

	def test_get_llm_response_retries_without_reasoning_effort_on_400(self):
		bad_resp = mock.MagicMock(status_code=400)
		ok_resp = mock.MagicMock(status_code=200)
		ok_resp.json.return_value = {"choices": [{"message": {"content": "seattle weather"}}]}

		with (
			mock.patch.dict(os.environ, {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "k"}, clear=False),
			mock.patch.object(llm_utils.requests, "post", side_effect=[bad_resp, ok_resp]) as post_mock,
		):
			result = llm_utils.get_llm_response([{"role": "user", "content": "weather"}])

		self.assertEqual(result, "seattle weather")
		self.assertEqual(post_mock.call_count, 2)
		self.assertIn("reasoning_effort", post_mock.call_args_list[0].kwargs["json"])
		self.assertNotIn("reasoning_effort", post_mock.call_args_list[1].kwargs["json"])

	def test_related_queries_sanitizes_llm_output(self):
		with mock.patch.object(
			llm_utils,
			"get_nonempty_llm_response",
			side_effect=['Query: "espresso beans"\nExtra chatter', "https://www.bing.com/search?q=latte art"],
		):
			results = list(llm_utils.get_related_search_queries("coffee", num_queries=2))

		self.assertEqual(results, ["espresso beans", "latte art"])

	def test_unload_local_model_posts_keep_alive_zero_to_ollama(self):
		fake_resp = mock.MagicMock()
		fake_resp.json.return_value = {"choices": [{"message": {"content": "hello world"}}]}

		with (
			mock.patch.dict(
				os.environ,
				{
					"LLM_PROVIDER": "local",
					"LOCAL_LLM_BASE_URL": "http://localhost:11434/v1",
					"LOCAL_LLM_MODEL": "gemma4:e4b",
					"UNLOAD_LOCAL_LLM_ON_EXIT": "true",
				},
				clear=False,
			),
			mock.patch.object(llm_utils.requests, "post", return_value=fake_resp) as post_mock,
		):
			llm_utils._local_model_used = False
			# No-op if the local model was never called.
			self.assertFalse(llm_utils.unload_local_model())
			post_mock.assert_not_called()

			# Calling the local model marks it used; unload sends keep_alive=0 to /api/generate.
			llm_utils.get_llm_response([{"role": "user", "content": "hi"}])
			with self.assertLogs(llm_utils.logger, level=logging.INFO):
				self.assertTrue(llm_utils.unload_local_model())

		self.assertEqual(post_mock.call_args_list[-1].args[0], "http://localhost:11434/api/generate")
		self.assertEqual(
			post_mock.call_args_list[-1].kwargs["json"],
			{"model": "gemma4:e4b", "keep_alive": 0},
		)

	def test_unload_local_model_skips_when_disabled_or_cloud_provider(self):
		llm_utils._local_model_used = True
		with (
			mock.patch.dict(os.environ, {"LLM_PROVIDER": "local", "UNLOAD_LOCAL_LLM_ON_EXIT": "false"}, clear=False),
			mock.patch.object(llm_utils.requests, "post") as post_mock,
		):
			self.assertFalse(llm_utils.unload_local_model())
			post_mock.assert_not_called()

		with (
			mock.patch.dict(os.environ, {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k", "UNLOAD_LOCAL_LLM_ON_EXIT": "true"}, clear=False),
			mock.patch.object(llm_utils.requests, "post") as post_mock,
		):
			self.assertFalse(llm_utils.unload_local_model())
			post_mock.assert_not_called()

		llm_utils._local_model_used = False
