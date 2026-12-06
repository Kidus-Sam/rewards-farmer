"""Compatibility shim for running `python src/random_image_for_visual_search.py`."""

import os
import sys

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SRC_DIR not in sys.path:
	sys.path.insert(0, _SRC_DIR)

from rewards_farmer.cli.random_image_for_visual_search import entrypoint  # noqa: E402

if __name__ == "__main__":
	sys.exit(entrypoint())
