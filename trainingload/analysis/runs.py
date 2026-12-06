"""Finding analysis run folders (the output contract the dashboard and plan builder read)."""
import os

from trainingload.platform import files
from trainingload.platform.errors import DataError


def latest_run(paths):
    runs = [os.path.join(paths.runs, r) for r in os.listdir(paths.runs)] if os.path.isdir(paths.runs) else []
    runs = [r for r in runs if os.path.exists(os.path.join(r, 'run_meta.json'))]
    if not runs:
        raise DataError('No analysis runs yet: run scripts/analyse.py first.')
    return max(runs, key=lambda r: files.read_json(os.path.join(r, 'run_meta.json'))['run_at'])
