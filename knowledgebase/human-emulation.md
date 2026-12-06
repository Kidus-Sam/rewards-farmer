# Human Emulation & Calibration

## Mouse Trajectory (`src/mouse_trajectory.py`)

`MouseUtils` moves the virtual pointer using Selenium `ActionBuilder` (`pointer_action.move_to_location`) in viewport coordinates:

1. **Path generation**:
   - `get_bezier_path(start, end)` builds a cubic Bézier curve (`p0`, `p1`, `p2`, `p3`) with random intermediate control-point offsets (`DEFAULT_INTERMEDIATE_RADIUS_INTERVAL = (20, 40)`).
   - `get_distorted_bezier_path(...)` overlays random micro-deviation zones (`DEFAULT_DISTORTION_ZONE_TIME_LENGTH = 0.05`, `DEFAULT_DISTORTION_FREQUENCY = 0.15`, `DEFAULT_DEVIATION_INTERVAL = (1, 5)`) that smoothly ramp out and back to the curve.
2. **Timing**:
   - Movement duration is computed from Fitts's law (`MT = a + b * log2(2D / W)`), with step timing adjusted along the path.
3. **Viewport handling**:
   - Target elements are scrolled into view when needed, and coordinates are constrained to the browser viewport.
   - In headless mode (`REWARDS_HEADLESS=1`), `browser.py` sets `--window-size=1920,1080` so viewport coordinate math has a full-size canvas.

## Typing Emulation (`src/mimic_typing.py`)

`KeyboardUtils.send_keys(keys)` builds a single `ActionChains(driver, duration=0)` sequence inserting a randomized `pause(...)` after each keystroke drawn from three weighted intervals:

| Interval (seconds) | Weight |
| --- | --- |
| `(0.0, 0.1)` | `0.377` |
| `(0.1, 0.2)` | `0.5492` |
| `(0.2, 0.4)` | `~0.0738` |

## Calibration & Visualization Scripts (`src/`)

These scripts are developer tools (not imported by `main.py` or installed in the Docker image):

- `src/fitts_law.py` — Full-screen Tkinter target-clicking experiment (Windows `user32` cursor/screen APIs) that fits `MT = a + b * ID`.
- `src/recordpress.py` & `src/analyze_keypresses.py` — Record and analyze human keystroke intervals.
- `src/visualize_trajectory.py` & `src/visualize_bezier_distortions.py` — Plot generated Bézier paths and distortion zones with `matplotlib` / `pygame-ce`.
