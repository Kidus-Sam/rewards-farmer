# Architecture & Module Map

## High-Level Execution Flow

```mermaid
flowchart TD
    A["src/main.py"] --> B["log_utils.setup_logging()"]
    B --> C["accounts.configured()"]
    C --> D["For each Account"]
    D --> E["desktop_utils.prepare_desktop_before_launch()"]
    E --> F["browser.start_driver(account)"]
    F --> G["desktop_utils.switch_back_after_launch()"]
    G --> H["RewardsTaskUtils(driver).complete_all_tasks()"]
    H --> I["driver.quit()"]
    I --> J["desktop_utils.cleanup_virtual_desktop()"]
```

## Core Runtime Modules (`src/`)

| Module | Responsibility |
| --- | --- |
| `main.py` | CLI entrypoint. Loads `.env`, configures logging, resets virtual desktop state, iterates `accounts.configured()` with per-account exception isolation, handles `HEADLESS` exit prompt, and cleans up virtual desktop. |
| `constants.py` | Resolves `REPO_ROOT`, `DEFAULT_ROOT_DATA_DIR` (`data-dir/`), and `DOTENV_PATH` (`.env`) relative to `__file__` so the bot can be launched from any working directory. |
| `accounts.py` | Parses `REWARDS_ACCOUNTS` into `Account(name, user_data_dir, profile_name)` instances, deduplicating case-insensitively and validating directory names against traversal and Win32 trailing-dot normalization. |
| `browser.py` | Builds `EdgeOptions` (`--user-data-dir`, `--profile-directory`, `--accept-lang=en-US`, anti-automation flags, optional `--headless=new` + `1920,1080`) and `EdgeService`, and maps `WebDriverException` / `NoSuchDriverException` to human-readable diagnostics. |
| `rewards_tasks.py` | Orchestrates the 6 daily Rewards tasks via `RewardsTaskUtils`, spoofs desktop Rewards headers via CDP, tracks `self.progress`, classifies outcomes (`[OK]` / `[SKIP]` / `[FAIL]`), and recovers tabs/URLs after failures. |
| `element_selectors.py` | Semantic, text-based (`Labels`) Selenium selectors for the Rewards dashboard and activity panels, handling responsive duplicate containers and distinguishing missing vs hydrating elements. |
| `tab_utils.py` | Manages window handles, injects JS visibility/focus spoofing (`ensure_focus`), switches tabs while skipping Edge New Tab ghost tabs (`GHOST_TAB_URLS`), and closes stray tabs. |
| `queries.py` | Facade selecting between `llm` (`llm_utils.py`, lazy-imported) and `trends` (`query_sources.py`) backends based on `QUERY_SOURCE`. |
| `query_sources.py` | Keyless stdlib-only query generator using Google Trends RSS, Wikipedia featured/most-read API, Bing autosuggest (`osjson.aspx`), and `nouns.txt` fallback. |
| `llm_utils.py` | OpenAI-compatible chat completions client for OpenRouter or local endpoints (e.g., Ollama), generating single-task queries and multi-turn search chains from `nouns.txt`. |
| `mouse_trajectory.py` | Cubic Bézier path generation with random distortion zones, Fitts's law duration, viewport scrolling, and Selenium `ActionBuilder` pointer movement. |
| `mimic_typing.py` | `KeyboardUtils.send_keys` using a 3-interval probabilistic pause distribution between keystrokes. |
| `desktop_utils.py` | Windows-only virtual desktop management via `winreg` and `user32` (`Win+Ctrl+D`, `Win+Ctrl+Left/Right`, `Win+Ctrl+F4`). Safe no-op on non-Windows. |
| `log_utils.py` | Configures root logger, suppresses noisy HTTP/Selenium loggers (`httpx`, `httpcore`, `urllib3`, `selenium`), enforces UTF-8 / `errors="replace"`, and formats single-line exception summaries. |

## Setup, Diagnostic & Developer Tools (`src/`)

| Script | Purpose |
| --- | --- |
| `init-config.py` | Interactive setup wizard for `.env`, `nouns.txt`, `visual_search.jpg`, and account profiles (`--manage-accounts`). |
| `signin.py` | Container-only manual sign-in helper: starts `Xvfb`, `x11vnc`, `websockify`/noVNC on `127.0.0.1:6080` with a one-time password, and launches Edge to `https://rewards.bing.com`. |
| `check_selectors.py` | Read-only diagnostic tool that launches Edge and reports `OK` / `ABSENT` / `FAILED` for every selector in `ElementSelectionUtils`. |
| `random_image_for_visual_search.py` | Downloads a random image from Wikipedia to `visual_search.jpg` in the repo root for the visual search task. |
| `fitts_law.py` | Interactive Tkinter calibration tool to measure Fitts's law constants (`a`, `b`) from target-click trials. |
| `recordpress.py` | Records keyboard press/release timings (for tuning `mimic_typing.py`). |
| `analyze_keypresses.py` | Analyzes recorded keypress intervals. |
| `visualize_trajectory.py` | Visualizes generated mouse trajectories using `matplotlib` / `pygame-ce`. |
| `visualize_bezier_distortions.py` | Visualizes Bézier distortion zones and deviations. |

## Multi-Account Isolation

- When `REWARDS_ACCOUNTS` is unset or empty, `accounts.configured()` returns `[Account(name="default", user_data_dir=DEFAULT_ROOT_DATA_DIR, profile_name="Default")]`.
- When `REWARDS_ACCOUNTS=personal,spare`, each account gets `data-dir/<name>` as its `--user-data-dir` (or under `USER_DATA_DIR` if set).
- `accounts.directory_name_is_valid()` enforces `^[A-Za-z0-9._-]+$`, rejects `.` and `..`, and rejects trailing `.` (because Win32 strips trailing dots, which would alias `"work."` to `"work"`).
- `accounts._named()` checks `os.path.realpath` containment so symlinks or junctions cannot escape the root data directory.
- In `main.py`, each account runs inside a `try ... except Exception` block so a startup or runtime failure logs `[FAIL]` and proceeds to the next account.
