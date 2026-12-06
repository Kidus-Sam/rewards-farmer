# Configuration & Operations

## Environment Variables

Loaded from `.env` in the repository root (`constants.DOTENV_PATH`) when running `src/main.py` directly, or passed via shell / Docker Compose. See `.env.example`.

### Query Generation

| Variable | Default | Description |
| --- | --- | --- |
| `QUERY_SOURCE` | `llm` (Docker: `trends`) | `llm`, `trends`, or `hybrid`. `hybrid` uses the configured LLM only for Explore on Bing quests and keyless `trends` (with anti-repetition history) for daily required searches. |
| `LLM_PROVIDER` | `local` | `local` (or `ollama`), `gemini` (or `google`/`google-ai`/`aistudio`), or `openrouter` (or `open-router`). |
| `GEMINI_API_KEY` | unset | Required when `LLM_PROVIDER=gemini` (API key from Google AI Studio). |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID for Google AI Studio. |
| `GEMINI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai` | Gemini OpenAI-compatible API base URL. |
| `OPENROUTER_API_KEY` | unset | Required when `LLM_PROVIDER=openrouter`. |
| `OPENROUTER_MODEL` | `openrouter/free` | Model ID for OpenRouter. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter API base URL. |
| `OPENROUTER_HTTP_REFERER` | unset | Optional `HTTP-Referer` header for OpenRouter. |
| `OPENROUTER_TITLE` | unset | Optional `X-Title` header for OpenRouter. |
| `LOCAL_LLM_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible local endpoint base URL. |
| `LOCAL_LLM_MODEL` | `gemma3:4b` (in `llm_utils.py`) | Local model name. |
| `LOCAL_LLM_API_KEY` | unset | Optional Bearer token for local endpoint. |
| `UNLOAD_LOCAL_LLM_ON_EXIT` | `true` | Sends `keep_alive: 0` to Ollama after the run finishes to free RAM/GPU VRAM. |
| `LLM_REQUEST_TIMEOUT_SECONDS` | `60` | HTTP timeout for LLM chat completions. |

### Browser & Accounts

| Variable | Default | Description |
| --- | --- | --- |
| `REWARDS_ACCOUNTS` | unset (`default`) | Comma-separated profile directory names under `data-dir/`. |
| `USER_DATA_DIR` | `<repo>/data-dir` | Overrides root directory for browser profiles. |
| `REWARDS_HEADLESS` | `false` (Docker: `1`) | Truthy (`1`, `true`, `yes`) enables `--headless=new` with `1920,1080` window size and skips `Press Enter to exit...`. |
| `EDGE_BINARY` | unset | Explicit path to `msedge` executable. |
| `MSEDGEDRIVER_PATH` | unset | Explicit path to `msedgedriver` executable (bypasses Selenium Manager). |
| `REWARDS_DRIVER_LOG` | unset | Path to write verbose `msedgedriver` logs (`--verbose`). |
| `SEARCH_COOLDOWN_MIN_SECONDS` | `8.0` | Minimum wait (seconds) between Bing searches in Explore on Bing and daily search batches. |
| `SEARCH_COOLDOWN_MAX_SECONDS` | `12.0` | Maximum wait (seconds) between Bing searches in Explore on Bing and daily search batches. |
| `POINTS_PER_SEARCH` | `5` | Points earned per Bing search (used to calculate search batch size without overshooting). |
| `REWARDS_SKIP_TASKS` | unset | Optional comma-separated task names to skip immediately (e.g., `visual_search`). |

### Logging

| Variable | Default | Description |
| --- | --- | --- |
| `REWARDS_FARMER_LOG_LEVEL` | `INFO` | Logging level (`DEBUG` attaches full tracebacks to `[FAIL]` lines). |
| `REWARDS_FARMER_LOG_FILE` | unset | Optional UTF-8 log file path. |

### Windows Virtual Desktop (Windows-only)

| Variable | Default | Description |
| --- | --- | --- |
| `USE_VIRTUAL_DESKTOP` | `false` | Creates a new Windows Virtual Desktop (`Win+Ctrl+D`) before launching Edge. |
| `SWITCH_BACK_TO_MAIN_DESKTOP` | `true` | Switches back to the starting desktop after launching Edge. |
| `SWITCH_BACK_DELAY_SECONDS` | `1.5` | Delay before switching back so Edge's window attaches to the worker desktop. |
| `CLEANUP_VIRTUAL_DESKTOP` | `true` | Closes the worker desktop (`Win+Ctrl+F4`) on exit. |

### Testing

| Variable | Default | Description |
| --- | --- | --- |
| `REWARDS_BROWSER_TESTS` | unset | Set to `1` to opt into browser-launching tests if present. |

## Interactive Setup (`src/init-config.py`)

- `python src/init-config.py`: Walks through `QUERY_SOURCE`, LLM provider/keys, `nouns.txt`, `visual_search.jpg`, virtual desktop settings, logging, and accounts, writing `.env`.
- `python src/init-config.py --manage-accounts`: Add, remove, or interactively sign in to account profiles without reconfiguring everything.

## Docker & noVNC Sign-In

`Dockerfile` installs `microsoft-edge-stable`, the matching `msedgedriver` build, `xvfb`/`x11vnc`/`novnc`/`websockify` (for `signin.py` only), and minimal Python deps (`selenium`, `numpy`, `python-dotenv`).

1. Generate `visual_search.jpg` on the host (mounted read-only by `docker-compose.yml`):
   ```sh
   python src/random_image_for_visual_search.py
   ```
2. Sign in inside the container (required on Windows/macOS hosts because Chromium encrypts cookies with OS DPAPI/Keychain keys that Linux containers cannot unwrap):
   ```sh
   docker compose run --rm --service-ports signin
   # Or per account:
   REWARDS_ACCOUNTS=personal docker compose run --rm --service-ports signin
   ```
   Open `http://localhost:6080` (bound to `127.0.0.1` only), enter the one-time VNC password printed to stdout, sign in, and close the Edge window.
3. Run the bot:
   ```sh
   docker compose run --rm rewards-farmer
   ```
