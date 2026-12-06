# Testing & CI

## Running Tests Locally

All unit tests use Python's standard `unittest` framework and run without a live browser or network access (using fakes and mocks).

```powershell
# Using the local virtual environment (Windows)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Using Poetry
poetry run python -m unittest discover -s tests -v
```

To run a specific test module:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_desktop_utils.py" -v
```

## CI Workflows (`.github/workflows/`)

- **`unit-tests.yml`**: Runs on `ubuntu-latest` with Python 3.12 and Poetry:
  `poetry run ruff check .`
  `poetry run python -m unittest discover -s tests -v`
- **`windows-tests.yml`**: Runs on `windows-latest` with Python 3.12, Poetry, `USE_VIRTUAL_DESKTOP=false`, and `SWITCH_BACK_TO_MAIN_DESKTOP=false`:
  `poetry run python -m unittest discover -s tests -p "test_desktop_utils.py" -v`

## Test Suite Map (`tests/`)

| File | Coverage |
| --- | --- |
| `fakes.py` | Shared test doubles (`FakeDriver`, etc.) for Selenium WebDriver interactions. |
| `test_desktop_utils.py` | Virtual desktop config parsing, platform safety no-ops on non-Windows, multi-hop registry navigation, hotkey error handling, and `main.run_account` desktop lifecycle hooks. |
| `test_edge_startup.py` | `browser.build_options`, `browser.build_service`, `browser.explain`, and `browser.start_driver` error diagnostics. |
| `test_element_selectors.py` | Semantic selector resolution, responsive duplicate container filtering (`_container_by_id`), `ElementNotReady` vs `NoSuchElementException`. |
| `test_init_config.py` | `init-config.py` prompt helpers and configuration generation. |
| `test_llm_utils.py` | Dynamic `LLM_PROVIDER` switching, OpenRouter/local headers, and missing-key/unsupported-provider errors. |
| `test_mouse_trajectory.py` | Bézier curve math, distortion zones, and `MouseUtils` coordinate/movement behavior. |
| `test_multi_account.py` | `accounts.configured()`, directory name validation, Win32 trailing-dot rejection, `realpath` containment, deduplication, and multi-account `main.py` isolation. |
| `test_run_summary.py` | `RunSummary` counts/points delta, `get_total_points_balance()`, and `cli.main._format_summary()`. |
| `test_signin.py` | `signin.py` single-account enforcement, port/process readiness helpers, and VNC/noVNC lifecycle. |
| `test_task_outcomes.py` | `task_failure_report()`, `ElementNeverAppeared` vs `ElementNotReady` vs `TimeoutException`, `self.progress` tracking, and `complete_all_tasks()` loop behavior. |
| `test_task_recovery.py` | `restore_main_tab()` and `return_to_rewards_home()` behavior after task failures or skips. |
