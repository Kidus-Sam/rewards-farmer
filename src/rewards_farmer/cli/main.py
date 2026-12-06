import logging
import os
import sys

import dotenv

from rewards_farmer import log_utils
from rewards_farmer.browser import accounts, browser, desktop_utils
from rewards_farmer.constants import DOTENV_PATH
from rewards_farmer.queries import queries
from rewards_farmer.tasks import rewards_tasks

HEADLESS = browser.HEADLESS

logger = logging.getLogger(__name__)

_session_summaries: list[tuple[str, rewards_tasks.RunSummary]] = []


def _format_summary(summary: rewards_tasks.RunSummary) -> str:
	parts = [f"OK={summary.ok}", f"SKIP={summary.skip}", f"FAIL={summary.fail}"]

	if summary.search_points_before is not None and summary.search_points_after is not None:
		b_earned, b_max = summary.search_points_before
		a_earned, a_max = summary.search_points_after
		parts.append(f"searches={b_earned}/{b_max}->{a_earned}/{a_max}")

	if summary.bonus_points_claimed > 0:
		parts.append(f"bonus=+{summary.bonus_points_claimed}")

	if summary.total_points_before is not None and summary.total_points_after is not None:
		delta = summary.total_points_delta
		sign = "+" if delta is not None and delta >= 0 else ""
		parts.append(f"points={summary.total_points_before}->{summary.total_points_after} ({sign}{delta})")
	elif summary.points_earned is not None:
		parts.append(f"earned=+{summary.points_earned}")
	elif summary.total_points_after is not None:
		parts.append(f"points={summary.total_points_after}")
	elif summary.total_points_before is not None:
		parts.append(f"points_before={summary.total_points_before}")

	return " | ".join(parts)


def _log_session_summary(summaries: list[tuple[str, rewards_tasks.RunSummary]]) -> None:
	if not summaries:
		return

	earned_values = [s.points_earned for _, s in summaries if s.points_earned is not None]
	total_bonus = sum(s.bonus_points_claimed for _, s in summaries)

	if earned_values:
		total_earned = sum(earned_values)
		sign = "+" if total_earned >= 0 else ""
		bonus_sign = "+" if total_bonus >= 0 else ""
		logger.info(
			"Session summary: total_earned=%s%s (includes %s%s bonus points)",
			sign,
			total_earned,
			bonus_sign,
			total_bonus,
		)
	else:
		logger.info(
			"Session summary: total_earned=unavailable (bonus=+%s)",
			total_bonus,
		)


def run_account(account: accounts.Account) -> bool:
	"""Work one account. Returns whether the browser started."""
	try:
		if not desktop_utils.prepare_desktop_before_launch():
			return False
		driver = browser.start_driver(account)
	finally:
		desktop_utils.switch_back_after_launch()

	if driver is None:
		return False

	try:
		rewards = rewards_tasks.RewardsTaskUtils(driver)
		summary = rewards.complete_all_tasks()
		if isinstance(summary, rewards_tasks.RunSummary):
			_session_summaries.append((account.name, summary))
			logger.info("Summary [%s]: %s", account.name, _format_summary(summary))
	finally:
		try:
			driver.quit()
		except Exception as exc:
			# quit() raises when the browser is already gone. Letting it out
			# here would replace whatever actually went wrong with the tidy-up's
			# own error, and the process it is meant to end is dead anyway.
			logger.warning(
				"%s: the driver did not shut down cleanly: %s",
				account.name,
				log_utils.exception_summary(exc),
			)

	return True


def main() -> int:
	log_utils.setup_logging()
	desktop_utils.reset_virtual_desktop_state()

	if desktop_utils.is_virtual_desktop_enabled() and not desktop_utils.is_windows():
		logger.warning("USE_VIRTUAL_DESKTOP is enabled, but virtual desktops are only supported on Windows.")

	try:
		configured = accounts.configured()
	except ValueError as exc:
		logger.error("[FAIL] %s", exc)

		return 2

	started = 0
	_session_summaries.clear()

	try:
		for account in configured:
			if len(configured) > 1:
				logger.info("=== account: %s ===", account.name)

			# One account must not be able to end the batch. complete_all_tasks
			# already contains a task that fails, and run_account names the profile
			# that is already open, but everything else - a driver that will not
			# start for some other reason, the browser dying mid-run, a page that
			# never loads - reached here and took the remaining accounts with it.
			# KeyboardInterrupt is deliberately not caught: Ctrl-C means stop.
			try:
				if run_account(account):
					started += 1
			except Exception as exc:
				logger.error(
					"[FAIL] %s: %s: %s",
					account.name,
					type(exc).__name__,
					log_utils.exception_summary(exc),
					exc_info=logger.isEnabledFor(logging.DEBUG),
				)
	finally:
		queries.cleanup()

	if len(configured) > 1:
		logger.info("%s/%s accounts ran", started, len(configured))

	_log_session_summary(_session_summaries)

	# Nothing is watching a container, and stdin is not a terminal there.
	if not (HEADLESS or browser.is_headless()):
		input("Press Enter to exit...")

	desktop_utils.cleanup_virtual_desktop()

	return 0 if started else 1


def entrypoint() -> int:
	if os.path.isfile(DOTENV_PATH):
		dotenv.load_dotenv(DOTENV_PATH)
	return main()


if __name__ == "__main__":
	sys.exit(entrypoint())
