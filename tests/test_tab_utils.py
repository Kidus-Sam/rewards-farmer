import logging
import os
import sys
import unittest

from selenium.common.exceptions import JavascriptException, NoSuchWindowException, WebDriverException

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from rewards_farmer.browser import tab_utils


class _FakeSwitchTo:
	def __init__(self, driver):
		self._driver = driver

	def window(self, handle):
		self._driver.switched_to.append(handle)
		self._driver.current_window_handle = handle


class _FakeTabDriver:
	def __init__(self, tabs: dict[str, str], current: str):
		self.tabs = dict(tabs)
		self.current_window_handle = current
		self.switched_to: list[str] = []
		self.closed: list[str] = []
		self.switch_to = _FakeSwitchTo(self)
		self.close_error_handles: set[str] = set()
		self.raise_on_execute_script = False

	@property
	def window_handles(self):
		return list(self.tabs.keys())

	@property
	def current_url(self):
		return self.tabs[self.current_window_handle]

	def close(self):
		if self.current_window_handle in self.close_error_handles:
			raise NoSuchWindowException("window already closed")
		self.closed.append(self.current_window_handle)
		self.tabs.pop(self.current_window_handle, None)

	def execute_script(self, script):
		if self.raise_on_execute_script:
			raise JavascriptException("cannot redefine property")
		return None


class TestTabUtilsGhostTabs(unittest.TestCase):
	GHOST_URL = (
		"https://ntp.msn.com/edge/ntp?locale=en-US&title=New%20tab"
		"&dsp=1&sp=Bing&feed_dis=always&en_widget_reg=false&prerender=1&PC=NMTS"
	)

	def test_is_ghost_tab_url_edge_cases(self):
		self.assertFalse(tab_utils.is_ghost_tab_url(None))
		self.assertFalse(tab_utils.is_ghost_tab_url(""))
		self.assertFalse(tab_utils.is_ghost_tab_url("https://www.bing.com/search?q=test"))
		self.assertTrue(tab_utils.is_ghost_tab_url(self.GHOST_URL))
		self.assertTrue(tab_utils.is_ghost_tab_url("HTTPS://NTP.MSN.COM/EDGE/NTP?PC=XYZ"))

	def test_ghost_tab_is_cached_and_never_revisited(self):
		driver = _FakeTabDriver(
			tabs={"main": "https://rewards.bing.com/", "ghost": self.GHOST_URL, "bing": "https://www.bing.com/"},
			current="main",
		)
		tabs = tab_utils.TabUtils(driver)

		tabs.close_all_other_tabs(exceptions=["main"])
		self.assertIn("ghost", tabs.ghost_tabs)
		self.assertEqual(driver.closed, ["bing"])
		self.assertEqual(driver.current_window_handle, "main")

		driver.switched_to.clear()
		driver.tabs["bing2"] = "https://www.bing.com/search?q=test"
		tabs.switch_to_other_tab(timeout=0.0)
		self.assertEqual(driver.current_window_handle, "bing2")
		self.assertNotIn("ghost", driver.switched_to)

	def test_switch_to_other_tab_restores_current_window_if_only_ghost_exists(self):
		driver = _FakeTabDriver(
			tabs={"main": "https://rewards.bing.com/", "ghost": self.GHOST_URL},
			current="main",
		)
		tabs = tab_utils.TabUtils(driver)

		tabs.switch_to_other_tab(timeout=0.0)
		self.assertIn("ghost", tabs.ghost_tabs)
		self.assertEqual(driver.current_window_handle, "main")

	def test_close_all_other_tabs_avoids_ghost_tab_on_fallback(self):
		driver = _FakeTabDriver(
			tabs={"ghost": self.GHOST_URL, "main": "https://rewards.bing.com/"},
			current="main",
		)
		tabs = tab_utils.TabUtils(driver)
		tabs.ghost_tabs.add("ghost")

		# Passing a missing handle forces fallback selection, which must skip "ghost".
		tabs.close_all_other_tabs(exceptions=["gone"])
		self.assertEqual(driver.current_window_handle, "main")

	def test_close_error_marks_tab_problematic_and_skips_later(self):
		driver = _FakeTabDriver(
			tabs={"main": "https://rewards.bing.com/", "stuck": "https://www.bing.com/"},
			current="main",
		)
		driver.close_error_handles.add("stuck")
		tabs = tab_utils.TabUtils(driver)

		with self.assertLogs(tab_utils.logger, level=logging.WARNING):
			tabs.close_all_other_tabs(exceptions=["main"])

		self.assertIn("stuck", tabs.problematic_tabs)
		driver.switched_to.clear()
		tabs.close_all_other_tabs(exceptions=["main"])
		self.assertNotIn("stuck", driver.switched_to)

	def test_ensure_focus_ignores_property_redefinition_js_error(self):
		driver = _FakeTabDriver(tabs={"main": "https://rewards.bing.com/"}, current="main")
		driver.raise_on_execute_script = True
		tabs = tab_utils.TabUtils(driver)

		# Should not raise JavascriptException.
		tabs.ensure_focus()

	def test_close_all_other_tabs_handles_missing_current_window_handle(self):
		class _BrokenCurrentDriver(_FakeTabDriver):
			@property
			def current_window_handle(self):
				raise WebDriverException("no such window")

			@current_window_handle.setter
			def current_window_handle(self, value):
				self._last = value

		driver = _BrokenCurrentDriver(
			tabs={"ghost": self.GHOST_URL, "main": "https://rewards.bing.com/"},
			current="main",
		)
		tabs = tab_utils.TabUtils(driver)
		tabs.ghost_tabs.add("ghost")

		tabs.close_all_other_tabs()
		self.assertEqual(driver._last, "main")
