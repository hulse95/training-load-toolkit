#!/usr/bin/env python3
"""Former name of scripts/ingest.py, kept so existing habits and docs keep working. Same commands."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from trainingload.cli import ingest, run  # noqa: E402 - after the path is set above

if __name__ == '__main__':
    run(ingest.main)
