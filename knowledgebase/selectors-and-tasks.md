# Selectors & Rewards Tasks

## Daily Task Pipeline (`src/rewards_tasks.py`)

`RewardsTaskUtils.__init__` enables CDP `Network` and sets desktop Rewards headers (`User-Agent` ending in `MSRewards/Desktop/1.1.0` and `X-Rewards-Source: msrewards-desktop`), navigates to `https://rewards.bing.com/`, records `self.main_window`, and checks `verify_signed_in_state()`.

`RewardsTaskUtils.complete_all_tasks()` runs six steps sequentially, resetting `self.progress = None` before each:

1. **Bing daily set** (`complete_bing_daily_set`)
2. **Explore on Bing** (`complete_explore_on_bing_tasks`)
3. **Visual search** (`complete_visual_search`, uploads `VISUAL_SEARCH_IMAGE_PATH` = `<repo>/visual_search.jpg`)
4. **Misc cards** (`complete_misc_cards`)
5. **Required searches** (`complete_required_searches`)
6. **Bonus points** (`claim_bonus_points`)

After each step:
- `restore_main_tab()` closes all tabs except `self.main_window` (or `handles[0]` if `main_window` is gone), skipping Edge New Tab ghost tabs (`GHOST_TAB_URLS` in `tab_utils.py`).
- If the step did not complete (`[SKIP]` or `[FAIL]`), `return_to_rewards_home()` navigates back to `https://rewards.bing.com/` if not already there.

## Outcome Classification (`[OK]`, `[SKIP]`, `[FAIL]`)

Because Rewards UI varies by market and deploy, tasks distinguish **feature absence** from **hydration timeout / partial-progress failure**:

| Exception / State | Meaning | Outcome |
| --- | --- | --- |
| `ElementNeverAppeared` (subclass of `TimeoutException`) with `progress is None` | `wait_for_element` expired and the getter raised `NoSuchElementException` (not `ElementNotReady`) on its last attempt | `[SKIP]` — not available in this UI variant |
| `NoSuchElementException` (not `ElementNotReady`) with `progress is None` | Element absent immediately | `[SKIP]` — not available in this UI variant |
| `ElementNotReady` (subclass of `NoSuchElementException`) or `TimeoutException` | Element was in the page but did not become visible/usable in time | `[FAIL]` — on the page but not ready in time |
| Any exception when `progress is not None` | Task had already started (e.g., opened a panel) before failing | `[FAIL]` — `<progress>, then ...` |
| Any other exception | Unexpected error (e.g., `WebDriverException`, `RuntimeError`) | `[FAIL]` — `<TypeName>: <summary>` |

> **Important**: In `task_failure_report()`, `ElementNeverAppeared` must be checked *before* `TimeoutException`, and `ElementNotReady` must be checked *before* `NoSuchElementException`.

## Semantic Selectors (`src/element_selectors.py`)

The Rewards page is server-rendered React whose DOM structure varies by market (e.g., non-US markets may render an extra `exploreonbing` section) and emits duplicate responsive containers where the first match in document order may be hidden and empty.

Key patterns in `ElementSelectionUtils`:
- **Language-locked labels (`Labels`)**: Selectors match visible English text (case-insensitive substring or exact match) such as `"points breakdown"`, `"ready to claim"`, `"claim"`, `"daily set streak"`, `"completed"`, `"visual search streak"`, `"search now"`, and `"activate streak"`. To support this, `browser.py` passes `--accept-lang=en-US`.
- **Responsive container lookup (`_container_by_id`)**: Finds all elements by ID. If none exist, raises `NoSuchElementException`. If matches exist but none are both `is_displayed()` and contain `<a>` tags, raises `ElementNotReady` so `WebDriverWait` keeps polling.

## Diagnosing Selector Issues

Run the read-only selector checker to inspect what resolves on a given account/market without claiming points:

```powershell
python src/check_selectors.py
```

It prints environment info (`browserVersion`, `msedgedriverVersion`, `selenium`, `python`, `<html lang>`) and marks each selector as `OK`, `ABSENT` (normal for optional/market-specific sections), or `FAILED`.
