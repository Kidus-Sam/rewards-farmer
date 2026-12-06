import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import keyboard as kb
import pygetwindow as pygw
from matplotlib import pyplot as plt
from selenium import webdriver

from rewards_farmer.browser import accounts

keypress_times: list[float] = []

def key_event_handler(event: kb.KeyboardEvent):
	if event.event_type == kb.KEY_DOWN:
		timestamp = event.time

		window = pygw.getActiveWindow()

		if window and "Edge" in window.title:
			keypress_times.append(timestamp)

kb.hook(key_event_handler)

acc = accounts.get_default_account()

options = webdriver.EdgeOptions()

options.add_experimental_option("excludeSwitches", ["enable-automation"])
options.add_experimental_option('useAutomationExtension', False)
options.add_argument("--disable-blink-features=AutomationControlled")
options.add_argument(f"--user-data-dir={acc.user_data_dir}")
options.add_argument(f"--profile-directory={acc.profile_name}")

driver = webdriver.Edge(options=options)

driver.get("https://rewards.bing.com/")

input("Press Enter to exit...")

press_time_differences = [t2 - t1 for t1, t2 in zip(keypress_times[:-1], keypress_times[1:])]

plt.hist(press_time_differences)
plt.savefig("keypress_times.png")

open("keypress_times.txt", "w").writelines(str(diff)+'\n' for diff in press_time_differences)

driver.quit()
