# AGENTS.md

Guidance for AI coding agents working in `rewards-farmer`.

For deeper system documentation, see [`knowledgebase/README.md`](knowledgebase/README.md).

## Project Overview

`rewards-farmer` is a Python 3.12+ Selenium automation bot for Microsoft Rewards using Microsoft Edge (`msedgedriver`). It completes daily Rewards activities and Bing searches while emulating human mouse trajectories (Bézier curves + distortion + Fitts's law) and keystroke timings.

Key capabilities:
- **Query generation** (`src/queries.py`): `llm` backend (OpenRouter or local OpenAI-compatible/Ollama endpoint via `src/llm_utils.py`) or keyless `trends` backend (Google Trends RSS, Wikipedia most-read, Bing autosuggest, falling back to `nouns.txt` via `src/query_sources.py`).
- **Multi-account support** (`src/accounts.py`): comma-separated `REWARDS_ACCOUNTS`, each mapped to its own Edge `--user-data-dir` under `data-dir/`.
- **Docker + noVNC sign-in** (`Dockerfile`, `docker-compose.yml`, `src/signin.py`): headless container runs (`QUERY_SOURCE=trends`, `REWARDS_HEADLESS=1`) and browser-based noVNC sign-in on `127.0.0.1:6080`.
- **Windows Virtual Desktop** (`src/desktop_utils.py`): optional background execution on a dedicated Windows virtual desktop.

## Repository Layout

- `src/rewards_farmer/` — Core Python package organized by domain:
  - `browser/` (`accounts.py`, `browser.py`, `tab_utils.py`, `desktop_utils.py`)
  - `tasks/` (`rewards_tasks.py`, `element_selectors.py`)
  - `emulation/` (`mouse_trajectory.py`, `mimic_typing.py`)
  - `queries/` (`queries.py`, `query_sources.py`, `llm_utils.py`)
  - `cli/` (`main.py`, `init_config.py`, `check_selectors.py`, `signin.py`, `random_image_for_visual_search.py`)
  - `constants.py`, `log_utils.py`, `__main__.py`
- `src/*.py` — Thin backwards-compatibility shims (`main.py`, `init-config.py`, `check_selectors.py`, `signin.py`, `random_image_for_visual_search.py`) so `python src/main.py` etc. keep working.
- `tools/` — Standalone developer calibration & visualization scripts (`fitts_law.py`, `recordpress.py`, `analyze_keypresses.py`, `visualize_trajectory.py`, `visualize_bezier_distortions.py`).
- `tests/` — `unittest` suite (`test_*.py`) and shared test doubles (`tests/fakes.py`).
- `knowledgebase/` — Detailed architecture, selector, emulation, configuration, and testing documentation.
- `.github/workflows/` — CI definitions: `unit-tests.yml` (Ubuntu: `ruff check .` + `unittest`) and `windows-tests.yml` (Windows `test_desktop_utils.py`).
- `data-dir/` — Gitignored Edge profile directory (or parent of per-account directories).
- `nouns.txt` — Seed wordlist for LLM/fallback search queries.
- `visual_search.jpg` — Gitignored image uploaded by the visual search task (generated via `src/random_image_for_visual_search.py` or `rewards-visual-image`).

## Commands

### Run Unit Tests
Use the Poetry environment or local `.venv`:

```powershell
# Windows (.venv)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Poetry (cross-platform)
poetry run python -m unittest discover -s tests -v
```

Run a single test file (e.g., Windows desktop utils):
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_desktop_utils.py" -v
```

### Run the Bot & Utilities
```powershell
python src/main.py
python src/init-config.py
python src/init-config.py --manage-accounts
python src/check_selectors.py
python src/random_image_for_visual_search.py
```

## Architecture & Key Invariants

1. **Package imports inside `src/rewards_farmer/`**:
   Core modules live under `src/rewards_farmer/` and use package-qualified imports (`from rewards_farmer.browser import accounts`, `from rewards_farmer.constants import REPO_ROOT`). Top-level `src/*.py` files are thin compatibility shims that ensure `src/` is on `sys.path` and delegate to `rewards_farmer.cli.*`.

2. **Path resolution from `REPO_ROOT`**:
   `src/constants.py` resolves `REPO_ROOT`, `DEFAULT_ROOT_DATA_DIR`, and `DOTENV_PATH` from `__file__`, not the current working directory. Never assume `cwd` is the repo root.

3. **Lazy import of `llm_utils`**:
   `src/queries.py` imports `llm_utils` only inside the `llm` branch. Do not import `llm_utils` (or `ollama`/`requests`) at module top-level in `queries.py`, because `trends`-only environments (including the Docker image) do not install `requests` or `ollama`.

4. **Semantic selectors & error classification**:
   - `src/element_selectors.py` uses text/attribute-based selectors (`Labels`) instead of brittle positional XPaths, and forces `--accept-lang=en-US` in `src/browser.py`.
   - `ElementNotReady` subclasses `NoSuchElementException` (present in DOM/page but not yet visible/hydrated).
   - `ElementNeverAppeared` in `src/rewards_tasks.py` subclasses `TimeoutException` (never appeared during wait).
   - `task_failure_report(exc, progress)` distinguishes `[SKIP]` (absent in this market/UI variant before any progress) from `[FAIL]` (timed out while hydrating, failed after `progress` was recorded, or unexpected exception). Preserve the `isinstance` check order!

5. **Per-task & per-account isolation**:
   - `RewardsTaskUtils.complete_all_tasks()` catches `Exception` (not `KeyboardInterrupt`) per task, then calls `restore_main_tab()` (preserving `self.main_window` and ignoring `GHOST_TAB_URLS`) and `return_to_rewards_home()` if the task did not complete.
   - `main.py` isolates each account in `accounts.configured()` so one account failing to start or crashing mid-run does not abort subsequent accounts.

6. **Account directory safety (`src/accounts.py`)**:
   - `directory_name_is_valid()` rejects invalid characters, `.`/`..`, and trailing dots (Win32 strips trailing dots).
   - `_named()` verifies `os.path.realpath` containment under the root data directory to prevent symlink/junction traversal.

7. **Centralized logging (`src/log_utils.py`)**:
   - Modules call `logger = logging.getLogger(__name__)` at import time; `setup_logging()` is called once in `main.py`.
   - Use `log_utils.exception_summary(exc)` for single-line Selenium error summaries (strips `Session info:` and driver stacktraces).
   - Keep console/file encoding safe for non-ASCII Rewards card descriptions (`utf-8` file handler, `errors="replace"` on `sys.stdout`).

8. **Platform safety (`src/desktop_utils.py`)**:
   - Virtual desktop registry/hotkey logic must remain a safe no-op on non-Windows platforms so CI on `ubuntu-latest` and Docker containers are unaffected.

## Coding Conventions

- **Indentation**: Source files in `src/` use tabs (`\t`). Match the surrounding file's indentation.
- **Comments & docstrings**: Existing comments and docstrings explain *why* invariants exist (e.g., Windows DPAPI, Win32 trailing dots, `ElementNotReady` vs `NoSuchElementException`). Preserve them and follow the same style for new code.
- **Tests**: Add unit tests in `tests/` using `unittest` and lightweight fakes (see `tests/fakes.py`) rather than requiring a live browser.
