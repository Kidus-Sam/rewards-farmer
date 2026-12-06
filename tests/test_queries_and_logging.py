import io
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from rewards_farmer import log_utils
from rewards_farmer.cli import init_config
from rewards_farmer.constants import DEFAULT_ROOT_DATA_DIR, DOTENV_PATH
from rewards_farmer.queries import queries, query_sources


class TestQueriesFacade(unittest.TestCase):
	def test_selected_source_defaults_and_validates(self):
		with mock.patch.dict(os.environ, {}, clear=False):
			os.environ.pop("QUERY_SOURCE", None)
			self.assertEqual(queries.selected_source(), queries.LLM)

		with mock.patch.dict(os.environ, {"QUERY_SOURCE": "  TRENDS  "}, clear=False):
			self.assertEqual(queries.selected_source(), queries.TRENDS)

		with mock.patch.dict(os.environ, {"QUERY_SOURCE": "hybrid"}, clear=False):
			self.assertEqual(queries.selected_source(), queries.HYBRID)

		with mock.patch.dict(os.environ, {"QUERY_SOURCE": "invalid"}, clear=False):
			self.assertEqual(queries.selected_source(), queries.LLM)

	def test_hybrid_mode_uses_llm_for_quests_and_trends_for_daily_searches(self):
		from rewards_farmer.queries import llm_utils

		with (
			mock.patch.dict(os.environ, {"QUERY_SOURCE": "hybrid"}, clear=False),
			mock.patch.object(llm_utils, "get_search_query_from_task_description", return_value="seattle weather") as llm_quest,
			mock.patch.object(query_sources, "related_queries", return_value=["q1", "q2"]) as trends_daily,
		):
			self.assertEqual(queries.search_query_for_task("Check the weather"), "seattle weather")
			self.assertEqual(queries.related_queries(2), ["q1", "q2"])

		llm_quest.assert_called_once_with("Check the weather")
		trends_daily.assert_called_once_with(2)

	def test_search_query_for_task_trends_fallback_when_no_searchable_words(self):
		with (
			mock.patch.dict(os.environ, {"QUERY_SOURCE": "trends"}, clear=False),
			mock.patch.object(query_sources, "query_from_task_description", return_value=None),
			self.assertLogs(queries.logger, level=logging.WARNING),
		):
			self.assertEqual(queries.search_query_for_task("Search on Bing"), "search on bing")

	def test_related_queries_trends_falls_back_to_wordlist(self):
		with (
			mock.patch.dict(os.environ, {"QUERY_SOURCE": "trends"}, clear=False),
			mock.patch.object(query_sources, "related_queries", return_value=[]),
			mock.patch.object(query_sources, "wordlist_queries", return_value=["apple", "banana"]),
			self.assertLogs(queries.logger, level=logging.WARNING),
		):
			self.assertEqual(queries.related_queries(2), ["apple", "banana"])


class TestQuerySourcesFeeds(unittest.TestCase):
	def test_trending_queries_parses_cdata_and_plain_titles(self):
		rss = (
			"<rss><channel><title>Daily Search Trends</title>"
			"<item><title><![CDATA[World Cup 2026!]]></title></item>"
			"<item><title>Solar Eclipse?</title></item>"
			"</channel></rss>"
		)
		with mock.patch.object(query_sources, "_fetch", return_value=rss):
			self.assertEqual(query_sources.trending_queries(), ["world cup 2026", "solar eclipse"])

	def test_wikipedia_topics_filters_chrome_and_handles_invalid_json(self):
		payload = (
			'{"mostread": {"articles": ['
			'{"titles": {"normalized": "Main Page"}},'
			'{"titles": {"normalized": "Special:Search"}},'
			'{"titles": {"normalized": "Wikipedia:About"}},'
			'{"titles": {"normalized": "Portal:Science"}},'
			'{"titles": {"normalized": "James Webb Space Telescope"}}'
			"]}}"
		)
		with mock.patch.object(query_sources, "_fetch", return_value=payload):
			self.assertEqual(query_sources.wikipedia_topics(), ["james webb space telescope"])

		with mock.patch.object(query_sources, "_fetch", return_value="{bad json"):
			self.assertEqual(query_sources.wikipedia_topics(), [])

	def test_suggestions_handles_empty_error_and_valid_opensearch(self):
		self.assertEqual(query_sources.suggestions("   "), [])

		with mock.patch.object(query_sources, "_fetch", return_value=None):
			self.assertEqual(query_sources.suggestions("coffee"), [])

		with mock.patch.object(query_sources, "_fetch", return_value="{bad json"):
			self.assertEqual(query_sources.suggestions("coffee"), [])

		with mock.patch.object(query_sources, "_fetch", return_value='["coffee", ["coffee shops", "coffee maker"]]'):
			self.assertEqual(query_sources.suggestions("coffee"), ["coffee shops", "coffee maker"])

	def test_related_queries_deduplicates_persists_history_and_caps_topic_stems(self):
		with tempfile.TemporaryDirectory() as tmpdir:
			history_file = os.path.join(tmpdir, "recent.json")
			with (
				mock.patch.object(
					query_sources,
					"trending_queries",
					return_value=["python tutorial", "python download", "python docs", "python ide", "solar eclipse"],
				),
				mock.patch.object(query_sources, "wikipedia_topics", return_value=["robotics", "astronomy"]),
				mock.patch.object(query_sources, "wordlist_queries", return_value=["guitar", "mountain", "coffee"]),
				mock.patch.object(
					query_sources,
					"suggestions",
					side_effect=lambda term: [f"{term} guide", f"{term} tips", f"{term} news"],
				),
			):
				round1 = query_sources.related_queries(5, history_path=history_file)
				round2 = query_sources.related_queries(5, history_path=history_file)

		self.assertEqual(len(round1), 5)
		self.assertEqual(len(set(round1)), 5)
		# At most MAX_PER_TOPIC_STEM queries starting with "python" in one batch.
		python_in_round1 = [q for q in round1 if q.startswith("python")]
		self.assertLessEqual(len(python_in_round1), query_sources.MAX_PER_TOPIC_STEM)
		# Round 2 must not repeat anything already searched in Round 1.
		self.assertTrue(set(round1).isdisjoint(set(round2)), f"Overlap: {set(round1) & set(round2)}")


class TestLogUtils(unittest.TestCase):
	def test_exception_summary_strips_session_info_stacktrace_and_truncates(self):
		self.assertEqual(log_utils.exception_summary(RuntimeError("")), "")

		exc = RuntimeError(
			"no such element: Unable to locate element (Session info: MicrosoftEdge=158.0)\nStacktrace:\n\tline1"
		)
		self.assertEqual(log_utils.exception_summary(exc), "no such element: Unable to locate element")

		long_exc = RuntimeError("x" * (log_utils.MAX_SUMMARY_LENGTH + 50))
		summary = log_utils.exception_summary(long_exc)
		self.assertEqual(len(summary), log_utils.MAX_SUMMARY_LENGTH)
		self.assertTrue(summary.endswith("..."))

	def test_resolve_level_handles_int_valid_string_and_invalid_string(self):
		self.assertEqual(log_utils._resolve_level(logging.DEBUG), logging.DEBUG)
		self.assertEqual(log_utils._resolve_level(" warning "), logging.WARNING)

		with self.assertLogs(log_utils.logger.name if hasattr(log_utils, "logger") else "rewards_farmer.log_utils", level=logging.WARNING):
			self.assertEqual(log_utils._resolve_level("NO_SUCH_LEVEL"), logging.INFO)


class TestInitConfigRepoPaths(unittest.TestCase):
	def test_main_uses_repo_root_dotenv_path(self):
		seen_defaults = []

		def fake_path_input(prompt, default, create="none"):
			seen_defaults.append(default)
			return default

		with (
			mock.patch.object(init_config, "path_input", side_effect=fake_path_input),
			mock.patch.object(init_config, "boolean_with_default", return_value=False),
			mock.patch("sys.stdout", new=io.StringIO()),
		):
			init_config.main()

		self.assertEqual(seen_defaults, [Path(DOTENV_PATH)])

	def test_configure_multi_account_uses_repo_root_data_dir(self):
		seen_defaults = []

		def fake_path_input(prompt, default, create="none"):
			seen_defaults.append(default)
			return default

		output = io.StringIO()
		with (
			mock.patch.object(init_config, "path_input", side_effect=fake_path_input),
			mock.patch("builtins.input", side_effect=["1", "default", "no"]),
			mock.patch("sys.stdout", new=io.StringIO()),
		):
			init_config.configure_multi_account(output)

		self.assertEqual(seen_defaults, [Path(DEFAULT_ROOT_DATA_DIR)])
