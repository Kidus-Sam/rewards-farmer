# AGENTS.md

Guidance for AI coding agents working in `rewards-farmer`.

For deeper system documentation, see [`knowledgebase/README.md`](knowledgebase/README.md).

## Project Overview

`rewards-farmer` is a Python 3.12+ Selenium automation bot for Microsoft Rewards using Microsoft Edge (`msedgedriver`). It completes daily Rewards activities and Bing searches while emulating human mouse trajectories (Bézier curves + distortion + Fitts's law) and keystroke timings.

Key capabilities:
- **Query generation** (`src/rewards_farmer/queries/queries.py`): `llm` backend (OpenRouter, Google AI Studio `gemini`, or local OpenAI-compatible/Ollama endpoint via `src/rewards_farmer/queries/llm_utils.py`), keyless `trends` backend (Google Trends RSS, Wikipedia most-read, Bing autosuggest, and `nouns.txt` via `src/rewards_farmer/queries/query_sources.py` with anti-repetition history), or `hybrid` mode (LLM for Explore on Bing quests, `trends` for daily searches).
- **Multi-account support** (`src/rewards_farmer/browser/accounts.py`): comma-separated `REWARDS_ACCOUNTS`, each mapped to its own Edge `--user-data-dir` under `data-dir/`.
- **Docker + noVNC sign-in** (`Dockerfile`, `docker-compose.yml`, `src/rewards_farmer/cli/signin.py`): headless container runs (`QUERY_SOURCE=trends`, `REWARDS_HEADLESS=1`) and browser-based noVNC sign-in on `127.0.0.1:6080`.
- **Windows Virtual Desktop** (`src/rewards_farmer/browser/desktop_utils.py`): optional background execution on a dedicated Windows virtual desktop.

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
- `.agents/skills/` — Workspace skills (e.g., `debug-rewards-runs`).
- `.github/workflows/` — CI definitions: `unit-tests.yml` (Ubuntu: `ruff check .` + `unittest`) and `windows-tests.yml` (Windows `test_desktop_utils.py`).
- `data-dir/` — Gitignored Edge profile directory (or parent of per-account directories).
- `nouns.txt` — Seed wordlist for LLM/fallback search queries.
- `visual_search.jpg` — Gitignored image uploaded by the visual search task (generated via `src/random_image_for_visual_search.py` or `rewards-visual-image`).
- `.recent_queries.json` — Gitignored rolling history of recent `trends` search queries.

## Commands

### Verify Changes (Lint, Lockfile & Unit Tests)
```powershell
# Windows (.venv)
.\.venv\Scripts\poetry.exe check
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Poetry (cross-platform)
poetry check
poetry run ruff check .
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
   Core modules live under `src/rewards_farmer/` and use package-qualified imports (`from rewards_farmer.browser import accounts`, `from rewards_farmer.constants import REPO_ROOT`, including lazy imports such as `from rewards_farmer.cli import random_image_for_visual_search`). Top-level `src/*.py` files are thin compatibility shims that ensure `src/` is on `sys.path` and delegate to `rewards_farmer.cli.*`.

2. **Path resolution from `REPO_ROOT`**:
   `src/rewards_farmer/constants.py` resolves `REPO_ROOT`, `DEFAULT_ROOT_DATA_DIR`, and `DOTENV_PATH` from `__file__`, not the current working directory. Never assume `cwd` is the repo root, and never use `Path(__file__).parent...` inside submodules to locate repo-root files.

3. **Dynamic `.env` evaluation**:
   `src/rewards_farmer/cli/main.py` calls `dotenv.load_dotenv(DOTENV_PATH)` inside `entrypoint()` *after* top-level module imports. Never rely solely on import-time `os.environ` snapshots for `.env`-configurable settings; expose and call dynamic runtime getters (e.g., `browser.is_headless()`, `llm_utils._selected_provider()`, `rewards_tasks.get_points_per_search()`, `rewards_tasks.get_search_cooldown_bounds()`, `llm_utils.should_unload_local_model_on_exit()`).

4. **Lazy import of `llm_utils`, query quality & Ollama cleanup**:
   - `src/rewards_farmer/queries/queries.py` must import `llm_utils` only inside non-`trends` branches (including in `queries.cleanup()`). Do not import `llm_utils`, `requests`, or `ollama` at top level in `queries.py`, because `trends`-only environments (including the Docker image) do not install them.
   - Preserve `"reasoning_effort": "none"` in `llm_utils.get_llm_response()` and `_clean_llm_query()` sanitization (strips multi-line chatter, quotes/labels, and unwraps `bing.com/search?q=...` URLs).
   - Explore on Bing prompts (`DEFAULT_SYSTEM_PROMPT_FOR_SEARCH_QUEST`) and `QUEST_KEYWORD_PATTERNS` must use **specific, named real-world entities** (city, country, game, movie, brand), never generic categories.
   - `query_sources.related_queries()` persists recent queries to gitignored `.recent_queries.json` and caps topic stems (`MAX_PER_TOPIC_STEM`); unit tests calling it must pass a temporary `history_path` so they do not mutate repo state.
   - Local Ollama models are unloaded on exit in `main()`'s `finally:` block via `queries.cleanup()` -> `llm_utils.unload_local_model()` (`POST /api/generate` with `keep_alive: 0`).

5. **Semantic selectors, error classification & search pacing**:
   - `src/rewards_farmer/tasks/element_selectors.py` uses text/attribute-based selectors (`Labels`) instead of brittle positional XPaths, targets `#sb_form_q` first for Bing search, and `browser.py` forces `--accept-lang=en-US`.
   - `ElementNotReady` subclasses `NoSuchElementException` (present in DOM/page but not yet visible/hydrated); `ElementNeverAppeared` in `rewards_tasks.py` subclasses `TimeoutException` (never appeared during wait).
   - `task_failure_report(exc, progress)` distinguishes `[SKIP]` (absent before progress) from `[FAIL]` (hydration timeout, failure after `progress`, or unexpected exception). Preserve the `isinstance` check order!
   - Search batch sizing uses `math.ceil((max_pts - points_earned) / get_points_per_search())` (default `5`), never `// 3`.
   - Respect `SEARCH_COOLDOWN_MIN_SECONDS`/`MAX_SECONDS` between Bing searches, pause briefly before `Keys.ENTER` so Bing populates `pq`, and refresh `rewards.bing.com` before retrying incomplete Explore on Bing cards.

6. **Per-task, per-account & ghost-tab isolation**:
   - `RewardsTaskUtils.complete_all_tasks()` catches `Exception` (not `KeyboardInterrupt`) per task, then calls `restore_main_tab()` and `return_to_rewards_home()` if the task did not complete, returning a `RunSummary` (including bonus points and best-effort total points delta).
   - `TabUtils` (`src/rewards_farmer/browser/tab_utils.py`) treats any `ntp.msn.com/edge/ntp` URL as a ghost tab, caches ghost handles in `ghost_tabs`, restores `current_window` on `switch_to_other_tab()` timeout, and falls back to `_first_usable_handle()` so missing `exceptions` handles never close the last real tab.
   - `main.py` isolates each account in `accounts.configured()` so one account failing does not abort subsequent accounts.

7. **Account directory safety (`src/rewards_farmer/browser/accounts.py`)**:
   - `directory_name_is_valid()` rejects invalid characters, `.`/`..`, and trailing dots (Win32 strips trailing dots).
   - `_named()` verifies `os.path.realpath` containment under the root data directory to prevent symlink/junction traversal.

8. **Centralized logging (`src/rewards_farmer/log_utils.py`)**:
   - Modules call `logger = logging.getLogger(__name__)` at import time; `setup_logging()` is called once in `main.py`.
   - Use `log_utils.exception_summary(exc)` for single-line Selenium error summaries (strips `Session info:` and driver stacktraces).
   - Keep console/file encoding safe for non-ASCII Rewards card descriptions (`utf-8` file handler, `errors="replace"` on `sys.stdout`).

9. **Platform safety & packaging (`desktop_utils.py`, `pyproject.toml`, CI)**:
   - Virtual desktop registry/hotkey logic must remain a safe no-op on non-Windows platforms.
   - Whenever `pyproject.toml` dependencies or extras change, regenerate `poetry.lock` (`poetry lock`), verify `poetry check`, and keep CI extras in `.github/workflows/unit-tests.yml` aligned (`--extras "llm visual-search"`).

## Coding Conventions

- **Indentation**: Source files in `src/` and tests in `tests/` use tabs (`\t`). Match the surrounding file's indentation.
- **Comments & docstrings**: Existing comments and docstrings explain *why* invariants exist (e.g., Windows DPAPI, Win32 trailing dots, `ElementNotReady` vs `NoSuchElementException`). Preserve them and follow the same style for new code.
- **Tests**: Add unit tests in `tests/` using `unittest` and lightweight fakes (see `tests/fakes.py`) rather than requiring a live browser.
