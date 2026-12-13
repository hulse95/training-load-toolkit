#!/usr/bin/env python3
"""Entry point: python3 scripts/tl.py --help. The code lives in trainingload/cli/tl.py (see docs/ARCHITECTURE.md)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the repo root, for "trainingload"
from trainingload.cli import run, tl  # noqa: E402 - after the path is set above

if __name__ == '__main__':
    run(tl.main)
