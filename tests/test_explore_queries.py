import logging
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from rewards_farmer.queries import llm_utils, query_sources
from rewards_farmer.tasks import rewards_tasks


class TestExploreQuestKeywords(unittest.TestCase):
	def test_known_quest_intent_patterns_return_concrete_queries(self):
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing to check the weather"),
			"seattle weather forecast",
		)
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing for the lyrics of your favorite song"),
			"bohemian rhapsody lyrics",
		)
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing to find local restaurants +10 points"),
			"italian restaurants in austin",
		)
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing to explore videogames"),
			"elden ring gameplay",
		)
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing to plan your next trip"),
			"things to do in barcelona",
		)
		self.assertEqual(
			query_sources.query_from_task_description("Search on Bing for flight deals"),
			"flights to tokyo",
		)

	def test_direct_keywords_strips_instruction_words_and_numbers(self):
		self.assertEqual(
			query_sources.direct_keywords_from_description("Explore on Bing: compare checking accounts 10 pts"),
			"compare checking accounts",
		)
		self.assertIsNone(query_sources.direct_keywords_from_description("Search on Bing for your favorite options 10"))
		self.assertIsNone(query_sources.query_from_task_description(""))

	def test_autosuggest_must_preserve_at_least_one_seed_token(self):
		with mock.patch.object(query_sources, "suggestions", return_value=["unrelated trending topic"]):
			self.assertEqual(
				query_sources.query_from_task_description("Search on Bing for vintage guitars"),
				"vintage guitars",
			)

		with mock.patch.object(query_sources, "suggestions", return_value=["vintage guitars for sale"]):
			self.assertEqual(
				query_sources.query_from_task_description("Search on Bing for vintage guitars"),
				"vintage guitars for sale",
			)

		with mock.patch.object(query_sources, "suggestions", return_value=[]):
			self.assertEqual(
				query_sources.query_from_task_description("Search on Bing for <b>vintage guitars</b>!"),
				"vintage guitars",
			)

	def test_clean_llm_query_edge_cases(self):
		raw = 'Query: "weather forecast today"\nLet me know if you need another.'
		self.assertEqual(llm_utils._clean_llm_query(raw), "weather forecast today")
		self.assertEqual(
			llm_utils._clean_llm_query("https://www.bing.com/search?q=restaurants near me"),
			"restaurants near me",
		)
		self.assertEqual(
			llm_utils._clean_llm_query("https://www.bing.com/search?q=flower+delivery%20near%20me"),
			"flower delivery near me",
		)
		# Non-search URL on line 1 is skipped in favor of a valid query on line 2.
		self.assertEqual(
			llm_utils._clean_llm_query("https://example.com/no-query\n- `best coffee shops`"),
			"best coffee shops",
		)
		self.assertEqual(llm_utils._clean_llm_query("https://example.com/only-url"), "")
		self.assertEqual(llm_utils._clean_llm_query("   \n\t  "), "")

	def test_search_cooldown_bounds_defaults_and_edge_cases(self):
		with mock.patch.dict(os.environ, {}, clear=False):
			os.environ.pop("SEARCH_COOLDOWN_MIN_SECONDS", None)
			os.environ.pop("SEARCH_COOLDOWN_MAX_SECONDS", None)
			self.assertEqual(rewards_tasks.get_search_cooldown_bounds(), (8.0, 12.0))

		with mock.patch.dict(
			os.environ,
			{"SEARCH_COOLDOWN_MIN_SECONDS": "15", "SEARCH_COOLDOWN_MAX_SECONDS": "20"},
			clear=False,
		):
			self.assertEqual(rewards_tasks.get_search_cooldown_bounds(), (15.0, 20.0))

		with mock.patch.dict(
			os.environ,
			{"SEARCH_COOLDOWN_MIN_SECONDS": "20", "SEARCH_COOLDOWN_MAX_SECONDS": "10"},
			clear=False,
		):
			self.assertEqual(rewards_tasks.get_search_cooldown_bounds(), (10.0, 20.0))

		with mock.patch.dict(
			os.environ,
			{"SEARCH_COOLDOWN_MIN_SECONDS": "0", "SEARCH_COOLDOWN_MAX_SECONDS": "0"},
			clear=False,
		):
			self.assertEqual(rewards_tasks.get_search_cooldown_bounds(), (0.0, 0.0))

		for bad in ("abc", "-5", "nan", "inf", "-inf"):
			with mock.patch.dict(
				os.environ,
				{"SEARCH_COOLDOWN_MIN_SECONDS": bad, "SEARCH_COOLDOWN_MAX_SECONDS": bad},
				clear=False,
			):
				with self.assertLogs(rewards_tasks.logger, level=logging.WARNING):
					self.assertEqual(rewards_tasks.get_search_cooldown_bounds(), (8.0, 12.0))

	def test_explore_search_submits_fallback_only_when_not_on_results_page(self):
		driver = mock.MagicMock(current_url="https://www.bing.com/?form=ML2")
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		search_bar = mock.MagicMock()
		utils.tab_utils = types.SimpleNamespace(switch_to_other_tab=lambda: None, close_all_other_tabs=lambda: None)
		utils.keyboard = types.SimpleNamespace(send_keys=lambda keys: None)
		utils.move_to_and_click = lambda target: None
		utils.wait_for_element = lambda getter: search_bar

		with mock.patch.object(rewards_tasks.time, "sleep"):
			utils._run_explore_card_search("card", "restaurants near me")

		search_bar.click.assert_called_once()
		search_bar.clear.assert_called_once()
		search_bar.submit.assert_called_once()

		search_bar.reset_mock()
		driver.current_url = "https://www.bing.com/search?q=restaurants+near+me"
		with mock.patch.object(rewards_tasks.time, "sleep"):
			utils._run_explore_card_search("card", "restaurants near me")
		search_bar.submit.assert_not_called()

	def test_points_per_search_defaults_to_5_and_respects_env(self):
		with mock.patch.dict(os.environ, {}, clear=False):
			os.environ.pop("POINTS_PER_SEARCH", None)
			self.assertEqual(rewards_tasks.get_points_per_search(), 5)

		with mock.patch.dict(os.environ, {"POINTS_PER_SEARCH": "3"}, clear=False):
			self.assertEqual(rewards_tasks.get_points_per_search(), 3)

		for bad in ("0", "-5", "abc"):
			with mock.patch.dict(os.environ, {"POINTS_PER_SEARCH": bad}, clear=False):
				with self.assertLogs(rewards_tasks.logger, level=logging.WARNING):
					self.assertEqual(rewards_tasks.get_points_per_search(), 5)
