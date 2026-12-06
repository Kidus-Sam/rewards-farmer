import logging
import os
import sys
import unittest
from unittest import mock

from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from fakes import FakeDriver, FakeElement
from rewards_farmer.cli import main as cli_main
from rewards_farmer.tasks import element_selectors, rewards_tasks


class _StaleElement:
	@property
	def text(self):
		raise StaleElementReferenceException("stale")


class TestRunSummaryAndBalance(unittest.TestCase):
	def test_get_total_points_balance_parses_comma_separated_number(self):
		driver = FakeDriver(
			children={(By.ID, "balanceToolTipDiv"): [FakeElement(text="12,345\nAvailable points")]}
		)
		selectors = element_selectors.ElementSelectionUtils(driver)

		self.assertEqual(selectors.get_total_points_balance(), 12345)

	def test_get_total_points_balance_falls_back_to_aria_label(self):
		driver = FakeDriver(
			children={
				(By.CSS_SELECTOR, "[aria-label*='Available points' i]"): [
					FakeElement(text="", attributes={"aria-label": "Available points: 14,520"})
				]
			}
		)
		selectors = element_selectors.ElementSelectionUtils(driver)

		self.assertEqual(selectors.get_total_points_balance(), 14520)

	def test_get_total_points_balance_skips_stale_and_non_numeric_elements(self):
		driver = FakeDriver(
			children={
				(By.ID, "balanceToolTipDiv"): [_StaleElement(), FakeElement(text="Available points")],
				(By.CSS_SELECTOR, ".pointsValue"): [FakeElement(text="9,876")],
			}
		)
		selectors = element_selectors.ElementSelectionUtils(driver)

		self.assertEqual(selectors.get_total_points_balance(), 9876)

	def test_get_total_points_balance_raises_when_absent(self):
		driver = FakeDriver()
		selectors = element_selectors.ElementSelectionUtils(driver)

		with self.assertRaises(NoSuchElementException):
			selectors.get_total_points_balance()

	def test_get_bonus_points_from_sidebar_edge_cases(self):
		selectors = element_selectors.ElementSelectionUtils(FakeDriver())

		cases = [
			("Ready to claim\n50 points\nClaim", 50),
			("Monthly bonus +1,250 pts", 1250),
			("Claim +25 now", 25),
			("No numbers here", None),
			("   ", None),
		]
		for text, expected in cases:
			with mock.patch.object(selectors, "get_sidebar_section", return_value=FakeElement(text=text)):
				self.assertEqual(selectors.get_bonus_points_from_sidebar(), expected)

	def test_claim_bonus_points_tracks_balance_delta(self):
		driver = mock.MagicMock(current_url=rewards_tasks.REWARDS_HOME_URL)
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		with (
			mock.patch.object(utils, "switch_to_dashboard"),
			mock.patch.object(utils, "wait_for_then_click"),
			mock.patch.object(utils.elements, "get_bonus_points_from_sidebar", return_value=15),
			mock.patch.object(utils, "read_total_points", side_effect=[1000, 1025]),
		):
			utils.claim_bonus_points()

		self.assertEqual(utils._bonus_points_claimed, 25)

	def test_claim_bonus_points_falls_back_to_sidebar_when_balance_unchanged(self):
		driver = mock.MagicMock(current_url=rewards_tasks.REWARDS_HOME_URL)
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		with (
			mock.patch.object(utils, "switch_to_dashboard"),
			mock.patch.object(utils, "wait_for_then_click"),
			mock.patch.object(utils.elements, "get_bonus_points_from_sidebar", return_value=15),
			mock.patch.object(utils, "read_total_points", side_effect=[None, None]),
		):
			utils.claim_bonus_points()

		self.assertEqual(utils._bonus_points_claimed, 15)

	def test_claim_bonus_points_does_not_credit_when_claim_button_times_out(self):
		driver = mock.MagicMock(current_url=rewards_tasks.REWARDS_HOME_URL)
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		def click_side_effect(getter, timeout=10):
			if getter == utils.elements.get_claim_bonus_points_button:
				raise TimeoutException("no claim button")

		with (
			mock.patch.object(utils, "switch_to_dashboard"),
			mock.patch.object(utils, "wait_for_then_click", side_effect=click_side_effect),
			mock.patch.object(utils.elements, "get_bonus_points_from_sidebar", return_value=50),
			mock.patch.object(utils, "read_total_points", return_value=1000),
			self.assertLogs(rewards_tasks.logger, level=logging.WARNING),
		):
			utils.claim_bonus_points()

		self.assertEqual(utils._bonus_points_claimed, 0)

	def test_complete_all_tasks_returns_summary_counts_and_points(self):
		driver = mock.MagicMock(current_url=rewards_tasks.REWARDS_HOME_URL)
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		def fake_bonus():
			utils._bonus_points_claimed = 15

		with (
			mock.patch.object(utils, "read_total_points", side_effect=[1000, 1060]),
			mock.patch.object(utils, "complete_bing_daily_set"),
			mock.patch.object(utils, "complete_explore_on_bing_tasks", side_effect=NoSuchElementException("absent")),
			mock.patch.object(utils, "complete_visual_search", side_effect=RuntimeError("boom")),
			mock.patch.object(utils, "complete_misc_cards"),
			mock.patch.object(utils, "complete_quests"),
			mock.patch.object(utils, "complete_required_searches"),
			mock.patch.object(utils, "claim_bonus_points", side_effect=fake_bonus),
			mock.patch.object(utils, "restore_main_tab"),
			mock.patch.object(utils, "return_to_rewards_home"),
		):
			summary = utils.complete_all_tasks()

		self.assertEqual(summary.ok, 5)
		self.assertEqual(summary.skip, 1)
		self.assertEqual(summary.fail, 1)
		self.assertEqual(summary.bonus_points_claimed, 15)
		self.assertEqual(summary.total_points_before, 1000)
		self.assertEqual(summary.total_points_after, 1060)
		self.assertEqual(summary.total_points_delta, 60)
		self.assertEqual(summary.points_earned, 60)

	def test_complete_all_tasks_respects_rewards_skip_tasks_env(self):
		driver = mock.MagicMock(current_url=rewards_tasks.REWARDS_HOME_URL)
		with mock.patch.object(rewards_tasks.RewardsTaskUtils, "verify_signed_in_state"):
			utils = rewards_tasks.RewardsTaskUtils(driver)

		with (
			mock.patch.dict(os.environ, {"REWARDS_SKIP_TASKS": "visual_search, bonus-points"}, clear=False),
			mock.patch.object(utils, "read_total_points", return_value=None),
			mock.patch.object(utils, "complete_bing_daily_set") as daily_mock,
			mock.patch.object(utils, "complete_explore_on_bing_tasks"),
			mock.patch.object(utils, "complete_visual_search") as visual_mock,
			mock.patch.object(utils, "complete_misc_cards"),
			mock.patch.object(utils, "complete_quests"),
			mock.patch.object(utils, "complete_required_searches"),
			mock.patch.object(utils, "claim_bonus_points") as bonus_mock,
			mock.patch.object(utils, "restore_main_tab"),
			mock.patch.object(utils, "return_to_rewards_home"),
		):
			summary = utils.complete_all_tasks()

		daily_mock.assert_called_once()
		visual_mock.assert_not_called()
		bonus_mock.assert_not_called()
		self.assertEqual(summary.ok, 5)
		self.assertEqual(summary.skip, 2)
		self.assertEqual(summary.fail, 0)

	def test_points_earned_falls_back_to_searches_plus_bonus_when_balance_missing(self):
		summary = rewards_tasks.RunSummary(
			search_points_before=(0, 15),
			search_points_after=(15, 15),
			bonus_points_claimed=20,
		)
		self.assertEqual(summary.points_earned, 35)

	def test_format_summary_edge_cases(self):
		summary = rewards_tasks.RunSummary(
			ok=5,
			skip=1,
			fail=0,
			search_points_before=(0, 15),
			search_points_after=(15, 15),
			bonus_points_claimed=10,
			total_points_before=1000,
			total_points_after=1060,
		)
		formatted = cli_main._format_summary(summary)
		self.assertIn("OK=5 | SKIP=1 | FAIL=0", formatted)
		self.assertIn("searches=0/15->15/15", formatted)
		self.assertIn("bonus=+10", formatted)
		self.assertIn("points=1000->1060 (+60)", formatted)

		self.assertIn("points=1050", cli_main._format_summary(rewards_tasks.RunSummary(total_points_after=1050)))
		self.assertIn("points_before=1000", cli_main._format_summary(rewards_tasks.RunSummary(total_points_before=1000)))
		self.assertIn(
			"earned=+15",
			cli_main._format_summary(
				rewards_tasks.RunSummary(search_points_before=(0, 15), search_points_after=(15, 15))
			),
		)

	def test_log_session_summary_aggregates_and_handles_empty_or_unavailable(self):
		# Empty summaries list should not log anything.
		with self.assertNoLogs(cli_main.logger, level=logging.INFO):
			cli_main._log_session_summary([])

		with self.assertLogs(cli_main.logger, level=logging.INFO) as captured:
			cli_main._log_session_summary([("default", rewards_tasks.RunSummary())])
		self.assertTrue(any("total_earned=unavailable" in line for line in captured.output), captured.output)

		summaries = [
			(
				"personal",
				rewards_tasks.RunSummary(total_points_before=1000, total_points_after=1060, bonus_points_claimed=10),
			),
			(
				"spare",
				rewards_tasks.RunSummary(
					search_points_before=(0, 15),
					search_points_after=(15, 15),
					bonus_points_claimed=20,
				),
			),
		]
		with self.assertLogs(cli_main.logger, level=logging.INFO) as captured:
			cli_main._log_session_summary(summaries)

		self.assertTrue(
			any("total_earned=+95 (includes +30 bonus points)" in line for line in captured.output),
			captured.output,
		)
