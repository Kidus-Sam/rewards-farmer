import logging
import time
from selenium.common.exceptions import WebDriverException, JavascriptException, NoSuchWindowException
from selenium import webdriver

logger = logging.getLogger(__name__)

GHOST_TAB_URLS = (
	"https://ntp.msn.com/edge/ntp?locale=en-US&title=New%20tab&fre=1&dsp=1&sp=Bing&feed_dis=always&en_widget_reg=false&prerender=1&PC=U531", # has fre
	"https://ntp.msn.com/edge/ntp?locale=en-US&title=New%20tab&dsp=1&sp=Bing&feed_dis=always&en_widget_reg=false&prerender=1&PC=U531" # no fre
)


def is_ghost_tab_url(url: str | None) -> bool:
	if not url:
		return False
	lowered = url.lower()
	return url in GHOST_TAB_URLS or "ntp.msn.com/edge/ntp" in lowered


class TabUtils:
	def __init__(self, driver: webdriver.Edge):
		self.driver = driver
		self.problematic_tabs: set[str] = set()
		self.ghost_tabs: set[str] = set()

	def _is_ignored_tab(self, handle: str) -> bool:
		return handle in self.problematic_tabs or handle in self.ghost_tabs

	def _record_ghost_tab(self, handle: str, url: str) -> None:
		if handle not in self.ghost_tabs:
			self.ghost_tabs.add(handle)
			logger.debug("Ignoring ghost tab with handle %s and URL %s.", handle, url)

	def _first_usable_handle(self, handles: list[str]) -> str | None:
		for handle in handles:
			if not self._is_ignored_tab(handle):
				return handle
		return handles[0] if handles else None

	def ensure_focus(self):
		try:
			self.driver.execute_script("""
Object.defineProperty(document, 'hidden', { get: () => false });
Object.defineProperty(document, 'visibilityState', { get: () => 'visible' });
Document.prototype.hasFocus = function() { return true; };
window.hasFocus = function() { return true; };
document.dispatchEvent(new Event('visibilitychange'));
""")
		except JavascriptException: pass # it's probably a property redef exc

	def switch_to_other_tab(self, timeout: float = 3.0):
		current_window = self.driver.current_window_handle
		deadline = time.monotonic() + timeout
		switched_to_ghost = False

		while True:
			for handle in self.driver.window_handles:
				if handle == current_window or self._is_ignored_tab(handle):
					continue

				self.driver.switch_to.window(handle)

				if is_ghost_tab_url(self.driver.current_url):
					self._record_ghost_tab(handle, self.driver.current_url)
					switched_to_ghost = True
					continue

				self.ensure_focus()
				return

			if time.monotonic() >= deadline:
				# Never leave the driver stranded on a ghost tab if no real tab appeared.
				if switched_to_ghost and current_window in self.driver.window_handles:
					self.driver.switch_to.window(current_window)
				return
			time.sleep(0.2)

	def close_all_other_tabs(self, exceptions: list[str] = None):
		handles = list(self.driver.window_handles)
		if exceptions is None:
			try:
				exceptions = [self.driver.current_window_handle]
			except WebDriverException:
				fallback = self._first_usable_handle(handles)
				exceptions = [fallback] if fallback else []
		elif not any(h in handles for h in exceptions):
			# Never close every real tab if the requested exception handle is already gone.
			fallback = self._first_usable_handle(handles)
			exceptions = [fallback] if fallback else []

		switch_back_to = exceptions[0] if exceptions else None

		for handle in list(self.driver.window_handles):
			if handle not in exceptions and not self._is_ignored_tab(handle):
				tab_url = None
				try:
					self.driver.switch_to.window(handle)

					if is_ghost_tab_url(self.driver.current_url):
						self._record_ghost_tab(handle, self.driver.current_url)
						continue

					tab_url = self.driver.current_url

					self.driver.close()
					# Routine bookkeeping, one line per tab. At info it drowned
					# the task summary: 19 of the 33 records in a full run were
					# these. The warning below stays at warning, a tab that will
					# not close is a real problem.
					logger.debug("Closed tab with handle %s and URL %s.", handle, tab_url)

				except (WebDriverException, NoSuchWindowException):
					logger.warning("Could not close tab with handle %s and URL %s.", handle, tab_url)
					self.problematic_tabs.add(handle)

		handles = list(self.driver.window_handles)
		if switch_back_to and switch_back_to in handles:
			try:
				self.driver.switch_to.window(switch_back_to)
			except WebDriverException:
				fallback = self._first_usable_handle(handles)
				if fallback:
					self.driver.switch_to.window(fallback)
		else:
			fallback = self._first_usable_handle(handles)
			if fallback:
				self.driver.switch_to.window(fallback)

		self.ensure_focus()
