# Rewards Farmer Knowledgebase

Technical documentation for the `rewards-farmer` codebase.

## Contents

1. [Architecture & Module Map](architecture.md) — Execution flow, module responsibilities, multi-account isolation, and tab/recovery lifecycle.
2. [Selectors & Rewards Tasks](selectors-and-tasks.md) — Daily task pipeline, semantic selectors, `ElementNotReady` / `ElementNeverAppeared` classification, and `check_selectors.py`.
3. [Human Emulation & Calibration](human-emulation.md) — Bézier mouse trajectories, distortion zones, Fitts's law timing, keystroke intervals, and visualization/recording scripts.
4. [Configuration & Operations](configuration-and-operations.md) — Environment variables, query backends (`llm` vs `trends`), `init-config.py`, Docker/noVNC sign-in, logging, and Windows Virtual Desktop.
5. [Testing & CI](testing.md) — `unittest` suite, `tests/fakes.py`, and GitHub Actions workflows.
