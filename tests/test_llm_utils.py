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

	def test_openrouter_requires_api_key(self):
		with mock.patch.dict(os.environ, {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": ""}, clear=False):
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
				"weather forecast today",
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
