"""Build a self-contained HTML dashboard for one analysis run.

Usage
  python3 scripts/dashboard.py                              # latest run in "02_Fitness analysis"
  python3 scripts/dashboard.py "02_Fitness analysis/2026_12_06 analysis (2)"

Writes <run>/dashboard.html and copies it to Dashboard.html (always the latest build).
Called automatically at the end of analyse.py. Reads only the run folder plus the newest plan folder
dated on or before the run's as-of date; all data is embedded, so the page works offline.
"""
import argparse

from trainingload.analysis.runs import latest_run
from trainingload.dashboard import build
from trainingload.platform import paths as paths_mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('run', nargs='?', help='analysis run folder (default: the latest)')
    a = ap.parse_args(argv)
    p = paths_mod.default()
    print(build.build(p, a.run or latest_run(p)))


if __name__ == "__main__":
    from trainingload.cli import run
    run(main)
