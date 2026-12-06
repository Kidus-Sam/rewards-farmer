---
name: debug-rewards-runs
description: >-
  Runbook for diagnosing failing Microsoft Rewards runs, Explore on Bing quest
  misses, selector breakage, headless/cooldown issues, and pre-merge verification
  in rewards-farmer. Use when the user shares failing run logs or asks to debug
  or verify the bot.
---

# Debug & Verify Rewards Farmer Runs

## 1. Collect Diagnostic Evidence

1. For selector issues (read-only, claims no points):
   ```powershell
   .\.venv\Scripts\python.exe src/check_selectors.py
   ```
2. For Explore on Bing, tab, or runtime failures, ask for or run with `DEBUG` logs:
   ```powershell
   $env:REWARDS_FARMER_LOG_LEVEL="DEBUG"; .\.venv\Scripts\python.exe src/main.py
   ```

## 2. Triage Checklist from DEBUG Logs

- **LLM returning URLs or extra text**: Inspect `Explore on Bing card ... -> searching '...'`. Verify `_clean_llm_query()` in `src/rewards_farmer/queries/llm_utils.py` unwraps `bing.com/search?q=...` and strips non-query lines.
- **Query too generic**: Bing Rewards Explore quests require specific named real-world entities (e.g., `"seattle weather forecast"`, `"flights to tokyo"`, `"elden ring gameplay"`), not generic phrases.
- **Search didn't submit or `pq=` empty**: Inspect `Explore on Bing search ... landed on <url>`. Confirm `#sb_form_q` was focused/cleared, a pre-Enter pause ran, and the URL contains `bing.com/search`.
- **Cooldown / headless throttling**: If valid Bing searches land cleanly yet cards stay incomplete (and work manually minutes later), check `SEARCH_COOLDOWN_MIN_SECONDS` / `MAX_SECONDS` and test once with `REWARDS_HEADLESS=false`.
- **Ghost tab spam or wrong tab focus**: Check for `ntp.msn.com/edge/ntp` handles in `src/rewards_farmer/browser/tab_utils.py` (`ghost_tabs` cache and `_first_usable_handle()`).
- **Local Ollama memory staying allocated**: Confirm `UNLOAD_LOCAL_LLM_ON_EXIT=true` and `Unloaded local LLM model ...` appears at run end.
- **`.env` setting seemingly ignored**: Check whether the env var was cached at import time instead of read dynamically after `dotenv.load_dotenv(DOTENV_PATH)` runs in `cli/main.py:entrypoint()`.

## 3. Verification Gate After Any Code Change

Run all three checks and confirm exit code 0:
```powershell
.\.venv\Scripts\poetry.exe check
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- If `pyproject.toml` was edited, run `.\.venv\Scripts\poetry.exe lock` first and verify CI extras in `.github/workflows/unit-tests.yml`.
- Never mutate the repo's `.recent_queries.json` from unit tests (pass a temporary `history_path`).
