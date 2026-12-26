"""The inbox: a folder for anything you, a script or an AI agent want ingested.

Drop an account export (Garmin, Strava, TrainingPeaks, WHOOP or Apple Health: the zip, or the folder it unzips to), FIT/TCX/GPX files, Strava API JSON, or a
canonical bundle (docs/SCHEMA.md) into "raw/inbox/". The next `tl refresh` or `tl pull inbox` ingests
each and removes it from the inbox (a read-only copy goes into extracts/; of a Strava export, only its activities).
Other folders (an 'old' or 'processed' folder of your own) are left alone.
Something already ingested is removed too, since extracts/ holds it. Anything that fails stays in the inbox with
the reason reported.

This is also the bridge for MCP connectors used by an agent: the agent saves what it pulled (e.g. Strava API JSON
from a Strava connector) into the inbox, and the toolkit takes it from there.

Settings (config.json -> connectors.inbox, optional)
  folder   a different folder to use as the inbox
"""
import os

from trainingload.connectors.base import Pulled

KEY = 'inbox'
NAME = 'Inbox folder'
KIND = 'folder'
CLOUD = True
TERMS = 'Files you exported yourself: no service\'s API is involved.'
SUMMARY = 'any supported file dropped into raw/inbox/ (Garmin, Strava, TrainingPeaks, WHOOP or Apple Health export, FIT/TCX/GPX, JSON bundles)'
SKIP = ('.crdownload', '.part', '.download', '.tmp')   # downloads still in progress
EXPORT_MARKERS = ('activities.csv', 'physiological_cycles.csv', 'export.xml', 'DI_CONNECT')   # an unzipped Strava / WHOOP / Apple Health / Garmin export


def folder(ctx):
    return os.path.expanduser(ctx.settings.get('folder') or ctx.paths.inbox)


def pull(ctx):
    d = folder(ctx)
    os.makedirs(d, exist_ok=True)
    found = [os.path.join(d, n) for n in os.listdir(d) if not n.startswith('.') and not n.lower().endswith(SKIP)]
    # files, and folders that are an unzipped Garmin, Strava, WHOOP or Apple Health export; any other folder is the user's
    found = [p for p in found if os.path.isfile(p) or any(os.path.exists(os.path.join(p, f)) for f in EXPORT_MARKERS)]
    return [Pulled(p, remove_after_ingest=True) for p in sorted(found, key=lambda p: (os.path.getmtime(p), p))]   # oldest first
