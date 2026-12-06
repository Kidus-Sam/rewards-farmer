from dataclasses import dataclass, field
import logging
import math
import os
import random
import time
from typing import Callable

from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from rewards_farmer import log_utils
from rewards_farmer.browser import tab_utils
from rewards_farmer.constants import REPO_ROOT
from rewards_farmer.emulation import mimic_typing, mouse_trajectory
from rewards_farmer.queries import queries
from rewards_farmer.tasks import element_selectors

import quest_steps
import run_record

VISUAL_SEARCH_IMAGE_PATH = os.path.join(REPO_ROOT, "visual_search.jpg")

TASKS = (
	("daily_set", "Bing daily set", "complete_bing_daily_set"),
	("explore_on_bing", "Explore on Bing", "complete_explore_on_bing_tasks"),
	("visual_search", "Visual search", "complete_visual_search"),
	("misc_cards", "Misc cards", "complete_misc_cards"),
	("quests", "Quests", "complete_quests"),
	("searches", "Required searches", "complete_required_searches"),
	("bonus", "Bonus points", "claim_bonus_points"),
)
TASK_IDS = tuple(task_id for task_id, _, _ in TASKS)
REWARDS_HOME_URL = "https://rewards.bing.com/"

DEFAULT_SEARCH_COOLDOWN_MIN_SECONDS = 8.0
DEFAULT_SEARCH_COOLDOWN_MAX_SECONDS = 12.0
DEFAULT_POINTS_PER_SEARCH = 5

logger = logging.getLogger(__name__)


def get_points_per_search() -> int:
	"""Return points earned per Bing search (default 5, override with POINTS_PER_SEARCH)."""
	raw = os.environ.get("POINTS_PER_SEARCH", "").strip()
	if not raw:
		return DEFAULT_POINTS_PER_SEARCH
	try:
		value = int(raw)
	except ValueError:
		logger.warning("Invalid POINTS_PER_SEARCH=%r; using %s.", raw, DEFAULT_POINTS_PER_SEARCH)
		return DEFAULT_POINTS_PER_SEARCH
	if value <= 0:
		logger.warning("Invalid POINTS_PER_SEARCH=%r; using %s.", raw, DEFAULT_POINTS_PER_SEARCH)
		return DEFAULT_POINTS_PER_SEARCH
	return value


def _parse_non_negative_float(env_var: str, default: float) -> float:
	raw = os.environ.get(env_var, "").strip()
	if not raw:
		return default
	try:
		value = float(raw)
	except ValueError:
		logger.warning("Invalid %s=%r; using %.1f seconds.", env_var, raw, default)
		return default
	if not math.isfinite(value) or value < 0:
		logger.warning("Invalid %s=%r; using %.1f seconds.", env_var, raw, default)
		return default
	return value


def get_search_cooldown_bounds() -> tuple[float, float]:
	"""Return (min_seconds, max_seconds) to wait between Bing searches."""
	min_s = _parse_non_negative_float("SEARCH_COOLDOWN_MIN_SECONDS", DEFAULT_SEARCH_COOLDOWN_MIN_SECONDS)
	max_s = _parse_non_negative_float("SEARCH_COOLDOWN_MAX_SECONDS", DEFAULT_SEARCH_COOLDOWN_MAX_SECONDS)
	if min_s > max_s:
		return max_s, min_s
	return min_s, max_s


def get_skipped_tasks() -> set[str]:
	"""Return normalized task keys configured to skip via REWARDS_SKIP_TASKS."""
	raw = os.environ.get("REWARDS_SKIP_TASKS", "").strip()
	if not raw:
		return set()
	return {
		part.strip().lower().replace("-", "_").replace(" ", "_")
		for part in raw.split(",")
		if part.strip()
	}


class ElementNeverAppeared(TimeoutException):
	"""A wait expired without the element ever being in the page.

	WebDriverWait reports only that the wait ran out, so a section this market
	does not ship and a section that was on screen and slow arrived as the same
	TimeoutException. Reporting both as "not available in this UI variant" was
	wrong for the second one, which is what #52 describes.

	Subclassed from TimeoutException so the handlers that already wait on a
	control being absent, claim_bonus_points and complete_bing_daily_set, keep
	working unchanged.
	"""


def task_failure_report(exc: BaseException, progress: str | None = None) -> tuple[str, str]:
	"""The tag and the reason a failed task is reported with.

	Absence and an expired wait need different next steps. A section this market
	does not ship is nothing to act on, so it stays a [SKIP]. A section that was
	on the page and never became usable may have left points behind, so it is
	reported as a failure instead of being folded into the same sentence.

	progress is what the task had already done when it stopped. A task that got
	that far was on the page, so an element missing after that point is not
	absence either. It is a failure with work left over, and the reason starts
	with how far it got.

	Ordered from the most specific case outwards, not by exception hierarchy:
	ElementNeverAppeared is a TimeoutException and ElementNotReady is a
	NoSuchElementException, so each has to be tested before the class it
	refines.
	"""
	name = type(exc).__name__

	# No cause means nothing matched at all, which is only absence when the
	# task had not got anywhere yet.
	if isinstance(exc, ElementNeverAppeared):
		cause = None
	elif isinstance(exc, (element_selectors.ElementNotReady, TimeoutException)):
		cause = f"on the page but not ready in time ({name})"
	elif isinstance(exc, NoSuchElementException):
		cause = None
	else:
		cause = f"{name}: {log_utils.exception_summary(exc)}"

	if progress is None:
		if cause is None:
			if isinstance(exc, element_selectors.VisualSearchUnavailable):
				return "SKIP", f"not available in this UI variant: {exc.reason}"
			return "SKIP", f"not available in this UI variant ({name})"

		return "FAIL", cause

	if cause is None:
		cause = f"the next element never appeared ({name})"

	return "FAIL", f"{progress}, then {cause}"


@dataclass
class RunSummary:
	"""Structured outcome summary for one account's task run."""

	ok: int = 0
	skip: int = 0
	fail: int = 0
	search_points_before: tuple[int, int] | None = None
	search_points_after: tuple[int, int] | None = None
	bonus_points_claimed: int = 0
	total_points_before: int | None = None
	total_points_after: int | None = None
	outcomes: list[tuple[str, str, str | None]] = field(default_factory=list)

	@property
	def search_points_delta(self) -> int | None:
		if self.search_points_before is None or self.search_points_after is None:
			return None
		return max(0, self.search_points_after[0] - self.search_points_before[0])

	@property
	def total_points_delta(self) -> int | None:
		if self.total_points_before is None or self.total_points_after is None:
			return None
		return self.total_points_after - self.total_points_before

	@property
	def points_earned(self) -> int | None:
		"""Total points earned in this run (including bonus points)."""
		if self.total_points_delta is not None:
			return self.total_points_delta
		if self.search_points_delta is not None or self.bonus_points_claimed > 0:
			return (self.search_points_delta or 0) + self.bonus_points_claimed
		return None


class RewardsTaskUtils:
	def __init__(self, driver: webdriver.Edge):
		self.driver = driver

		# Set headers to spoof the rewards app for the rewards only quests
		self.driver.execute_cdp_cmd("Network.enable", {})

		headers = {
			"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36 Edg/151.0.0.0 MSRewards/Desktop/1.1.0",
			"X-Rewards-Source": "msrewards-desktop",
		}

		self.driver.execute_cdp_cmd("Network.setExtraHTTPHeaders", {"headers": headers})

		self.driver.get(REWARDS_HOME_URL)

		self.tab_utils = tab_utils.TabUtils(driver)
		self.tab_utils.ensure_focus()

		# The tab the tasks work in. Recorded rather than looked up later,
		# because "the current tab" stops meaning this one the moment a task
		# opens a card in a new one.
		self.main_window = driver.current_window_handle

		# How far the running task got, for the report if it stops part way.
		# complete_all_tasks clears it before each task.
		self.progress: str | None = None
		self._search_points_before: tuple[int, int] | None = None
		self._search_points_after: tuple[int, int] | None = None
		self._bonus_points_claimed: int = 0

		self.mouse = mouse_trajectory.MouseUtils(driver)
		self.keyboard = mimic_typing.KeyboardUtils(driver)
		self.elements = element_selectors.ElementSelectionUtils(driver)
		self.dismiss_cookie_consent()
		self.verify_signed_in_state()

	def verify_signed_in_state(self):
		try:
			time.sleep(2)
			url = self.driver.current_url.lower()
			if "login.live.com" in url or "account.microsoft.com" in url or "signup" in url:
				logger.warning("Microsoft Rewards is NOT signed in on rewards.bing.com for this profile!")
				logger.warning("Please sign in once on rewards.bing.com in this Edge profile window.")
		except Exception:
			pass

	def dismiss_cookie_consent(self, timeout: int = 3) -> bool:
		"""Accept the cookie consent prompt if one shows up. Never raises.

		The prompt is saved per profile once answered, so this is usually a
		no-op. Returns whether a prompt was dismissed.
		"""
		try:
			button = WebDriverWait(self.driver, timeout).until(
				lambda _: self._consent_button_or_none()
			)
		except TimeoutException:
			return False

		try:
			self.move_to_and_click(button)
		except Exception:
			pass

		time.sleep(1)

		# A real pointer click on a modal's button can land on the backdrop.
		# Scripted only here, where nothing is being earned.
		if self._consent_button_or_none() is not None:
			try:
				self.driver.execute_script("arguments[0].click();", button)
			except Exception:
				pass

			time.sleep(1)

		dismissed = self._consent_button_or_none() is None

		if dismissed:
			logger.info("Accepted the cookie consent prompt on %s", self.driver.current_url)
		else:
			logger.warning("Could not dismiss the cookie consent prompt on %s", self.driver.current_url)

		return dismissed

	def _consent_button_or_none(self):
		try:
			return self.elements.get_cookie_consent_accept_button()
		except Exception:
			return None

	def find_element(self, xpath: str):
		return self.driver.find_element(By.XPATH, xpath)

	def wait_for_element(self, element_getter: Callable[[], WebElement | list[WebElement]], timeout: int = 10) -> WebElement | list[WebElement]:
		# Keep the last reason the getter gave. Without it a wait that expires
		# cannot say whether the element was missing the whole time or was on
		# the page and not ready, and those are reported differently.
		last_error: BaseException | None = None

		def condition(_: webdriver.Edge):
			nonlocal last_error

			try:
				element_or_elements = element_getter()
			except (element_selectors.UnexpectedVisualSearchPanel, element_selectors.VisualSearchUnavailable):
				# Identified absence/wrong panel is not a late-arriving control.
				raise
			except Exception as exc:
				# Exception rather than a bare except, so Ctrl+C during a
				# getter ends the run instead of being retried away.
				last_error = exc

				return False

			last_error = None

			return element_or_elements

		try:
			return WebDriverWait(self.driver, timeout).until(condition)
		except TimeoutException:
			# A falsy return means the getter found something and rejected it,
			# and ElementNotReady means it was there but still rendering. Only
			# a plain NoSuchElementException every time means it was never
			# there at all.
			never_there = (
				isinstance(last_error, NoSuchElementException)
				and not isinstance(last_error, element_selectors.ElementNotReady)
			)

			if not never_there:
				raise

			raise ElementNeverAppeared(
				f"nothing matched during the {timeout}s wait: {log_utils.exception_summary(last_error)}"
			) from last_error

	def switch_to_earn_page(self):
		self.move_to_and_click(self.elements.get_earn_tab())

	def switch_to_dashboard(self):
		self.move_to_and_click(self.elements.get_dashboard_tab())

	def move_to_and_click(self, elem_or_getter: WebElement | Callable[[], WebElement], retries: int = 3):
		if callable(elem_or_getter):
			for attempt in range(retries):
				try:
					target_elem = elem_or_getter()
					self.mouse.move_to_element(target_elem)
					self.mouse.human_like_click()
					return
				except StaleElementReferenceException as exc:
					if attempt == retries - 1:
						raise exc
					logger.warning("StaleElementReferenceException during click attempt %d/%d, retrying...", attempt + 1, retries)
					time.sleep(0.5)
		else:
			self.mouse.move_to_element(elem_or_getter)
			self.mouse.human_like_click()

	def wait_for_then_click(self, element_getter: Callable[[], WebElement], timeout: int = 10):
		self.wait_for_element(element_getter, timeout)
		self.move_to_and_click(element_getter)

	def complete_bing_daily_set(self, expected_activities: int = 3):
		self.switch_to_earn_page()

		self.wait_for_then_click(self.elements.get_open_daily_set_button)
		self.progress = "opened the panel"

		# The panel hydrates progressively, so the first non-empty snapshot can
		# hold fewer than 3 activities. wait_for_element returns on the first
		# truthy result, so a 1-element list satisfied it and indexing [1] and
		# [2] then raised IndexError, taking the whole task down. Wait for the
		# full set instead, and if it never fills, work with what is there.
		def full_activity_list():
			activities = self.elements.get_daily_set_elements()

			return activities if len(activities) >= expected_activities else False

		try:
			daily_set_links = self.wait_for_element(full_activity_list, timeout=30)
		except TimeoutException:
			daily_set_links = self.elements.get_daily_set_elements()

			logger.warning(
				"Daily set panel only shows %s of %s activities",
				len(daily_set_links), expected_activities
			)

		main_tab = self.driver.current_window_handle
		opened = 0

		# Re-read the panel per index immediately before interaction: clicking an activity can re-render it and
		# stale the captured references.
		for index in range(len(daily_set_links)):
			def get_activity_elem(idx=index):
				return self.elements.get_daily_set_element_by_index(idx)

			try:
				self.move_to_and_click(get_activity_elem)
			except Exception as exc:
				logger.warning("Failed to click daily set activity %d: %s", index + 1, exc)
				continue

			opened += 1
			self.progress = f"opened {opened} of {len(daily_set_links)} activities"

			time.sleep(random.uniform(2, 3))
			self.tab_utils.close_all_other_tabs(exceptions=[main_tab])

		self.tab_utils.close_all_other_tabs(exceptions=[main_tab])

	def _explore_on_bing_cards(self):
		# Asked once first, so an account without the section moves on at once
		# instead of sitting out a wait. Only a section that is there and still
		# rendering gets the wait.
		try:
			return self.elements.get_explore_on_bing_elements()
		except element_selectors.ElementNotReady:
			return self.wait_for_element(self.elements.get_explore_on_bing_elements)

	def _sleep_search_cooldown(self):
		min_s, max_s = get_search_cooldown_bounds()
		delay = random.uniform(min_s, max_s)
		logger.debug("Waiting %.1fs for search cooldown...", delay)
		time.sleep(delay)

	def _run_explore_card_search(self, card, query: str):
		self.move_to_and_click(card)
		self.tab_utils.switch_to_other_tab()

		search_bar = self.wait_for_element(self.elements.get_bing_search_bar)
		# Click and clear the search bar directly if available rather than relying on auto-focus.
		if hasattr(search_bar, "click"):
			try:
				search_bar.click()
			except Exception:
				pass
		if hasattr(search_bar, "clear"):
			try:
				search_bar.clear()
			except Exception:
				pass

		# Type the query first, pause briefly so Bing's input/autosuggest handlers
		# populate `pq`, then submit with Enter.
		self.keyboard.send_keys(query)
		time.sleep(random.uniform(0.6, 1.2))
		self.keyboard.send_keys(Keys.ENTER)

		# Wait for Bing Rewards' search cooldown and quest telemetry before closing the tab.
		self._sleep_search_cooldown()

		current_url = getattr(self.driver, "current_url", "") or ""
		if isinstance(current_url, str) and "bing.com/search" not in current_url.lower() and hasattr(search_bar, "submit"):
			try:
				search_bar.submit()
				time.sleep(random.uniform(3.0, 4.0))
				current_url = getattr(self.driver, "current_url", "") or ""
			except Exception:
				pass

		logger.debug("Explore on Bing search %r landed on %s", query, current_url)

		self.tab_utils.switch_to_other_tab()
		self.tab_utils.close_all_other_tabs()

	def complete_explore_on_bing_tasks(self):
		self.switch_to_earn_page()

		explore_on_bing_links = self._explore_on_bing_cards()

		if not explore_on_bing_links:
			# Raise rather than return, so complete_all_tasks reports this as
			# [SKIP]. Returning quietly made it print [OK] for a task that never
			# ran, which is exactly the kind of false success a scheduled run
			# must not produce.
			raise NoSuchElementException("no Explore on Bing section in this UI variant")

		total = len(explore_on_bing_links)
		self.progress = f"searched 0 of {total} cards"
		first_pass_queries: dict[int, str] = {}

		for number in range(1, total + 1):
			# Read again before every card. Coming back from the search tab
			# re-renders the section, so a reference taken before the first
			# search went stale: "searched 2 of 3 cards, then
			# StaleElementReferenceException" (#102).
			cards = self._explore_on_bing_cards()

			if number > len(cards):
				break

			card = cards[number - 1]
			desc = self.elements.extract_card_descriptions(card)
			query = queries.search_query_for_task(desc)
			first_pass_queries[number] = query
			logger.info("Explore on Bing card %s/%s [desc=%r] -> searching %r", number, total, desc, query)
			self._run_explore_card_search(card, query)

			self.progress = f"searched {number} of {total} cards"

		time.sleep(random.uniform(1, 2)) # allow card statuses to update

		# If any card still looks incomplete, refresh the Rewards page once so we
		# are not reading stale pre-search DOM state before deciding to retry.
		cards = self._explore_on_bing_cards()
		if any(not self.elements.card_is_complete(card) for card in cards) and hasattr(self.driver, "refresh"):
			try:
				self.driver.refresh()
				time.sleep(random.uniform(2, 3))
			except Exception:
				pass

		for number in range(1, total + 1):
			cards = self._explore_on_bing_cards()
			if number > len(cards):
				break
			card = cards[number - 1]
			if self.elements.card_is_complete(card):
				continue

			desc = self.elements.extract_card_descriptions(card)
			prev_query = first_pass_queries.get(number, "")
			matched = queries.query_sources.match_quest_keyword_query(desc)
			retry_query = matched if (matched and matched != prev_query) else queries.query_sources.direct_keywords_from_description(desc)
			if retry_query and retry_query != prev_query:
				logger.info("Retrying incomplete Explore on Bing card [desc=%r] with %r", desc, retry_query)
				self._run_explore_card_search(card, retry_query)
				time.sleep(random.uniform(1, 2))
				if hasattr(self.driver, "refresh"):
					try:
						self.driver.refresh()
						time.sleep(random.uniform(2, 3))
					except Exception:
						pass
				cards = self._explore_on_bing_cards()
				if number <= len(cards) and self.elements.card_is_complete(cards[number - 1]):
					continue

			logger.warning(
				"Explore on Bing Card [desc=%r] is not complete after searching. Please check manually.",
				desc,
			)

	def complete_visual_search(self):
		self.switch_to_earn_page()

		if not os.path.exists(VISUAL_SEARCH_IMAGE_PATH):
			logger.info("visual_search.jpg not found. Generating visual search image...")
			from rewards_farmer.cli import random_image_for_visual_search
			random_image_for_visual_search.get_random_image()

		try:
			self.elements.get_open_visual_search_sidebar()
		except (element_selectors.ElementNotReady, StaleElementReferenceException):
			# An absent tile in a rendered row is definitive; an empty row is not.
			self.wait_for_element(self.elements.get_open_visual_search_sidebar)
		if self.elements.visual_search_tile_done_today():
			logger.info("Visual search is already done for today")
			return
		self.move_to_and_click(self.elements.get_open_visual_search_sidebar)
		self.progress = "opened the sidebar"

		# Once today's visual search is done the panel has no link left to
		# wait for. Without this every later run that day waited it out and
		# reported a task with nothing left to do as failed.
		done = object()

		def link_or_done():
			try:
				return self.elements.get_search_now_link_from_visual_search_sidebar()
			except NoSuchElementException:
				if self.elements.visual_search_done_today():
					return done

				raise

		try:
			result = self.wait_for_element(link_or_done)
		except TimeoutException:
			self._log_visual_search_sidebar()
			raise

		if result is done:
			logger.info("Visual search is already done for today")

			return

		# Do not download an image for an unavailable or already completed task.
		if not os.path.exists(VISUAL_SEARCH_IMAGE_PATH):
			logger.info("visual_search.jpg not found. Generating visual search image...")
			import random_image_for_visual_search
			random_image_for_visual_search.get_random_image()

		self.move_to_and_click(self.elements.get_search_now_link_from_visual_search_sidebar)

		self.tab_utils.switch_to_other_tab()
		self.progress = "opened the visual search page"

		self.dismiss_cookie_consent()

		self.wait_for_then_click(self.elements.get_visual_search_button)

		file_input = self.wait_for_element(self.elements.get_visual_search_file_input)

		landing_url = self.driver.current_url

		file_input.send_keys(VISUAL_SEARCH_IMAGE_PATH)
		self.progress = "uploaded the image"

		# send_keys succeeds even when an overlay ate the click and the image
		# went nowhere. An accepted upload navigates away from the landing page.
		def left_landing_page(_):
			return self.driver.current_url != landing_url

		try:
			WebDriverWait(self.driver, 20).until(left_landing_page)
		except TimeoutException:
			logger.warning(
				"Visual search: Bing did not move off %s after the upload, so the "
				"image was probably not accepted. Please check manually.",
				landing_url
			)
		else:
			time.sleep(random.uniform(3, 5))

		self.tab_utils.switch_to_other_tab()
		self.tab_utils.close_all_other_tabs()

	def _log_visual_search_sidebar(self):
		# "Opened the sidebar" only means the click returned. When the next
		# wait fails (#138), distinguish a missing panel from an unrecognised
		# action. Read controls only, never the page text, URLs or account data.
		try:
			sections = [
				section for section in self.driver.find_elements(By.TAG_NAME, "section")
				if (section.get_dom_attribute("id") or "").startswith("react-aria")
			]
			visible = [section for section in sections if section.is_displayed()]
			if not visible:
				logger.warning(
					"Visual search: no visible react-aria sidebar after the opener click "
					"(%s matching section(s)); action wait expired", len(sections)
				)
				return

			logger.warning(
				"Visual search: %s visible react-aria sidebar(s); "
				"no Search now/Activate streak or done marker matched during the wait", len(visible)
			)
			for index, section in enumerate(visible):
				controls = []
				for control in section.find_elements(By.CSS_SELECTOR, 'a, button, [role="link"]')[:12]:
					try:
						if not control.is_displayed():
							continue
						label = " ".join((control.text or "").split())[:60]
						role = " ".join((control.get_dom_attribute("role") or "-").split())[:24]
						disabled = " ".join((control.get_dom_attribute("aria-disabled") or "-").split())[:8]
						controls.append(f"{control.tag_name} role={role} aria-disabled={disabled} label={label!r}")
					except StaleElementReferenceException:
						continue
				logger.warning("Visual search: sidebar[%s] controls: %s", index, "; ".join(controls) or "<none>")
		except Exception as exc:
			# A disappearing panel or dead driver must not replace the task's
			# original timeout with a failure of the diagnostic itself.
			logger.warning("Visual search: sidebar diagnostics unavailable (%s)", type(exc).__name__)

	def complete_misc_cards(self):
		self.switch_to_earn_page()
		main_tab = self.driver.current_window_handle

		misc_cards: list[WebElement] = self.wait_for_element(self.elements.get_all_misc_cards)

		opened = 0
		self.progress = "opened 0 cards"

		for index in range(len(misc_cards)):
			cards = self.elements.get_all_misc_cards()
			if index >= len(cards):
				break
			card = cards[index]

			try:
				self.mouse.wheel_scroll_element_into_view(card)

				if not self.elements.card_is_complete(card) and self.elements.get_card_point_value(card) > 0:
					self.move_to_and_click(card)

					opened += 1
					self.progress = f"opened {opened} {'card' if opened == 1 else 'cards'}"

					time.sleep(random.uniform(1, 2))
					self.tab_utils.close_all_other_tabs(exceptions=[main_tab])
			except Exception as exc:
				logger.warning("Misc Card [%d] interaction failed: %s", index, exc)
				continue

		for card in self.elements.get_all_misc_cards():
			if not self.elements.card_is_complete(card) and self.elements.get_card_point_value(card) > 0:
				logger.warning(
					"Misc Card [desc=%r] is not complete after clicking. Please check manually.",
					self.elements.extract_card_descriptions(card)
				)

		self.tab_utils.close_all_other_tabs(exceptions=[main_tab])

		self.mouse.wheel_scroll_to_top()

	def complete_required_searches(self, max_rounds: int = 6):
		# Points per search are not fixed. Some markets award 3 rather than 5,
		# the daily maximum itself changes (observed 15, 30 and 60 on the same
		# account within one day, with the counter resetting), and daily set and
		# card searches count towards the same quota. A single up front division
		# therefore leaves points on the table and still reports success.
		# Measure, search, measure again.
		points_earned, max_pts = self.read_search_points()
		self._search_points_before = (points_earned, max_pts)
		self._search_points_after = (points_earned, max_pts)

		logger.info("Search points before: %s/%s", points_earned, max_pts)

		sent = 0
		self._searches_sent = 0
		self.progress = "sent 0 searches"

		points_per_search = get_points_per_search()

		for round_number in range(1, max_rounds + 1):
			if points_earned >= max_pts:
				break

			# Use the higher/configured rate (default 5 pts/search) so 5-pt
			# markets never overshoot with wasted searches or LLM calls, while
			# 3-pt markets still converge cleanly across rounds.
			searches = max(1, math.ceil((max_pts - points_earned) / points_per_search))

			previous = points_earned
			try:
				batch = self.run_search_batch(searches, already_sent=sent)
				points_earned, max_pts = self.read_search_points()
			except (NoSuchElementException, TimeoutException) as exc:
				if self._searches_sent == 0:
					raise
				batch = self._searches_sent - sent
				# The last query can fill the quota before its clear button or the
				# returning earn page is ready. Only a fresh reading can prove that.
				logger.warning(
					"Search result could not be verified after %s %s (%s), reloading once",
					self._searches_sent, "search" if self._searches_sent == 1 else "searches", type(exc).__name__
				)
				try:
					self.driver.get("https://rewards.bing.com/earn")
					self.tab_utils.ensure_focus()
					points_earned, max_pts = self.read_search_points()
				except Exception:
					raise exc
				if points_earned < max_pts:
					raise
			sent += batch
			self._search_points_after = (points_earned, max_pts)

			logger.info(
				"Round %s: %s searches -> %s/%s",
				round_number, batch, points_earned, max_pts
			)

			if points_earned <= previous:
				logger.warning("Round produced no points, stopping instead of searching pointlessly.")
				break

		if points_earned < max_pts:
			logger.warning("Search quota not filled: %s/%s", points_earned, max_pts)
		else:
			logger.info("Search quota complete: %s/%s", points_earned, max_pts)

	def complete_quests(self, max_steps: int = 8):
		"""Work through the punch cards in the quests section.

		Cards can start with activation before their Bing activities unlock.
		They unlock one step at a time, which is why each card's page is loaded
		again after every activity instead of collecting its links up front.
		"""
		self.switch_to_earn_page()

		quest_urls = []

		for link in self.elements.get_quest_links():
			href = link.get_dom_attribute("href") or ""

			if href.startswith("/"):
				href = "https://rewards.bing.com" + href

			if href and href not in quest_urls:
				quest_urls.append(href)

		if not quest_urls:
			raise NoSuchElementException("no quests in this UI variant")

		logger.info("%s quest(s) found", len(quest_urls))

		self.progress = f"worked through 0 of {len(quest_urls)} quests"

		for number, url in enumerate(quest_urls, start=1):
			self.complete_single_quest(url, max_steps)
			self.progress = f"worked through {number} of {len(quest_urls)} quests"

	def complete_single_quest(self, url: str, max_steps: int) -> int:
		"""Click the unlocked activities of one punch card, returning how many."""
		completed = 0
		clicked = set()
		def activity_key(activity):
			href = activity.get_dom_attribute("href") or ""
			# Only the admitted activation control can be on the Rewards host.
			# New tracking parameters must not make that same start step new.
			return ("quest start",) if "rewards.bing.com" in href else ((activity.text or "").strip(), href)

		for _ in range(max_steps):
			self.driver.get(url)
			self.tab_utils.ensure_focus()

			try:
				self.wait_for_element(self.elements.get_quest_activity_links)
			except TimeoutException:
				break

			# Some cards keep an activity clickable after the click, for example
			# one whose punches come from searching on separate days rather than
			# from the link. Without this the loop clicked the same link once
			# per round until max_steps ran out.
			activities = [
				activity for activity in self.elements.get_quest_activity_links()
				if activity_key(activity) not in clicked
			]

			if not activities:
				break

			activity = activities[0]
			label = (activity.text or "").strip()
			href = activity.get_dom_attribute("href") or ""
			clicked.add(activity_key(activity))

			self.move_to_and_click(activity)
			quest_steps.record_click(url, href, label)
			time.sleep(random.uniform(2, 4))
			self.tab_utils.close_all_other_tabs()

			completed += 1
			logger.info("Quest activity done: %r", label[:40])

			time.sleep(random.uniform(1, 2))

		card = url.rsplit("/", 1)[-1]

		if completed:
			logger.info("%s activity/activities completed on %s", completed, card)
		else:
			logger.info("Nothing left to click on %s", card)

		return completed

	def read_search_points(self):
		"""Open the points breakdown, read the Bing search row, close it again."""
		self.switch_to_earn_page()

		# 30s rather than the default 10s: this runs after the earlier tasks have
		# navigated away, so the earn page re-renders from scratch first and the
		# breakdown button regularly needs longer than 10s to appear. Timing out
		# here skipped the entire search task while points were still available.
		self.wait_for_then_click(self.elements.get_points_breakdown_button, timeout=30)

		# Wait for the search row, not for the panel's close button. The close
		# button is incidental to reading the number, and waiting on it first
		# meant a panel that rendered its content but not its button killed the
		# whole search task while the number was already on screen.
		points_earned, max_pts = self.wait_for_element(
			self.elements.get_points_earned_from_searches_on_points_breakdown,
			timeout=30
		)

		# Closing is best effort, the panel does not block the next navigation.
		try:
			self.move_to_and_click(self.elements.get_generic_sidebar_close_button())
		except Exception:
			pass

		return points_earned, max_pts

	def run_search_batch(self, count: int, already_sent: int = 0) -> int:
		"""Search up to count queries and return how many actually went out.

		The trends source can come back with fewer queries than asked for, so
		the caller cannot assume count.
		"""
		self._searches_sent = already_sent
		self.driver.get("https://www.bing.com/")
		self.tab_utils.ensure_focus()

		self.dismiss_cookie_consent()

		search_bar = self.wait_for_element(self.elements.get_bing_search_bar)
		if hasattr(search_bar, "click"):
			try:
				search_bar.click()
			except Exception:
				pass

		sent_here = 0

		for i, query in enumerate(
			queries.related_queries(count)
		):
			# Re-find and focus the input after each navigation. Bing can omit its
			# clear button, and results pages do not keep the input auto-focused.
			search_box = self.wait_for_element(self.elements.get_bing_search_bar)
			search_box.send_keys(Keys.CONTROL, "a", Keys.NULL)
			self.keyboard.send_keys(f"{query} -noai")
			time.sleep(random.uniform(0.6, 1.2))
			self.keyboard.send_keys(Keys.ENTER)
			sent_here = i + 1
			sent = already_sent + sent_here
			self._searches_sent = sent
			self.progress = f"sent {sent} {'search' if sent == 1 else 'searches'}"

			self._sleep_search_cooldown()

		self.driver.get(REWARDS_HOME_URL)
		self.tab_utils.ensure_focus()

		return sent_here

	def restore_main_tab(self):
		"""Close the stray tabs, keeping the one the tasks work in.

		close_all_other_tabs with no arguments keeps whatever tab is focused
		right now. After a task that died on a Bing tab that is the Bing tab, so
		the cleanup closed the Rewards tab and kept the search results. Naming
		the tab to keep is the difference between tidying up and destroying the
		only tab the next task can use.

		If the main tab is gone, whatever is left is better than nothing: the
		page fix below still has to run either way.
		"""
		try:
			handles = self.driver.window_handles

			if not handles:
				return

			keep = self.main_window if self.main_window in handles else handles[0]

			self.tab_utils.close_all_other_tabs(exceptions=[keep])
		except Exception as exc:
			logger.warning(
				"Could not tidy the open tabs: %s", log_utils.exception_summary(exc)
			)

	def return_to_rewards_home(self):
		"""Put the browser back on the Rewards home page.

		Only called when a task did not finish. Navigating after every task
		would reload the page six times a run for no reason, and the tasks that
		succeed already leave the browser somewhere their successor can work
		from.
		"""
		try:
			if self.driver.current_url.startswith(REWARDS_HOME_URL):
				return

			self.driver.get(REWARDS_HOME_URL)
			self.tab_utils.ensure_focus()
		except Exception as exc:
			# Recovery is best effort. If even this fails the next task will
			# report its own [SKIP], which is no worse than before.
			logger.warning(
				"Could not return to the Rewards home page: %s",
				log_utils.exception_summary(exc)
			)

	def claim_bonus_points(self):
		self.switch_to_dashboard()

		self.wait_for_then_click(self.elements.get_bonus_button_on_dashboard)
		self.progress = "opened the bonus panel"

		try:
			sidebar_bonus = self.elements.get_bonus_points_from_sidebar()
		except Exception:
			sidebar_bonus = None

		before_balance = self.read_total_points()

		try:
			self.wait_for_then_click(self.elements.get_claim_bonus_points_button)
		except TimeoutException:
			logger.warning("Could not find the 'Claim Bonus Points' button. There are likely no bonus points to claim at this time.")
			return

		after_balance = self.read_total_points()
		if before_balance is not None and after_balance is not None and after_balance > before_balance:
			self._bonus_points_claimed = after_balance - before_balance
		elif sidebar_bonus is not None:
			self._bonus_points_claimed = sidebar_bonus

		if self._bonus_points_claimed > 0:
			logger.info("Claimed %s bonus points.", self._bonus_points_claimed)

	def read_total_points(self) -> int | None:
		"""Best-effort read of the total Rewards points balance; returns None if unavailable."""
		try:
			return self.elements.get_total_points_balance()
		except Exception:
			return None

	def complete_all_tasks(self, *, only=None) -> RunSummary:
		# Each task is run independently. The Rewards UI differs by market and
		# changes between deploys, so a task the current variant does not ship
		# must not take the remaining ones down with it.
		self._search_points_before = None
		self._search_points_after = None
		self._bonus_points_claimed = 0
		skipped_tasks = get_skipped_tasks()
		summary = RunSummary(total_points_before=self.read_total_points())

		for task_id, name, method in TASKS:
			if only is not None and task_id not in only:
				continue
			task_key = name.lower().replace(" ", "_")
			if task_id in skipped_tasks or task_key in skipped_tasks:
				logger.info("[SKIP] %s: skipped via REWARDS_SKIP_TASKS", name)
				summary.skip += 1
				summary.outcomes.append((name, "SKIP", "skipped via REWARDS_SKIP_TASKS"))
				continue
			began = time.monotonic()
			run_record.emit("task_start", task=task_id, name=name)
			outcome, reason = "ok", None
			# The tags stay in the message rather than being folded into the
			# level, they are the per-task outcome summary and reading a run
			# means scanning for them.
			completed = False

			# Cleared per task, so how far one task got cannot turn the next
			# one's absence into a failure.
			self.progress = None

			try:
				getattr(self, method)()
				logger.info("[OK] %s", name)
				summary.ok += 1
				summary.outcomes.append((name, "OK", None))
				completed = True
			except Exception as exc:
				tag, reason = task_failure_report(exc, self.progress)
				outcome = "skip" if tag == "SKIP" else "fail"
				if tag == "SKIP":
					summary.skip += 1
				else:
					summary.fail += 1
				summary.outcomes.append((name, tag, reason))

				logger.log(
					logging.WARNING if tag == "SKIP" else logging.ERROR,
					"[%s] %s: %s", tag, name, reason,
					exc_info=logger.isEnabledFor(logging.DEBUG)
				)

			# Leave a clean tab state behind for the next task. Both halves of
			# this matter, and they are separate failures: the right tab has to
			# survive, and it has to be showing the right page.
			self.restore_main_tab()

			if not completed:
				self.return_to_rewards_home()
			run_record.emit("task_end", task=task_id, name=name, outcome=outcome, detail=reason,
				progress=self.progress, duration_ms=round((time.monotonic() - began) * 1000))

		summary.search_points_before = self._search_points_before
		summary.search_points_after = self._search_points_after
		summary.bonus_points_claimed = self._bonus_points_claimed
		summary.total_points_after = self.read_total_points()

		return summary
