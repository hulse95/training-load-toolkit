#!/usr/bin/env python3
"""Entry point: python3 scripts/fittools.py --help. The FIT file tools on their own (ADR 0051); the code lives in
trainingload/cli/fit.py and trainingload/fittools/."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the repo root, for "trainingload"
from trainingload.cli import fit, run  # noqa: E402 - after the path is set above

if __name__ == '__main__':
    run(fit.main)
