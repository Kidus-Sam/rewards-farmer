"""Compatibility shim for running `python src/main.py`."""

import os
import sys

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SRC_DIR not in sys.path:
	sys.path.insert(0, _SRC_DIR)

from rewards_farmer.cli.main import entrypoint, main, run_account  # noqa: E402, F401

if __name__ == "__main__":
	sys.exit(entrypoint())
