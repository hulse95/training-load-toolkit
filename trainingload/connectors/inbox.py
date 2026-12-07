"""The inbox: a folder for anything you, a script or an AI agent want ingested.

Drop a Strava account export, FIT/TCX/GPX files, Strava API JSON, or a canonical bundle (SCHEMA.md) into
"01_Raw fitness files/inbox/". The next `tl refresh` or `tl pull inbox` ingests each file and removes it from the
inbox (a read-only copy goes into extracts/). Files that fail stay in the inbox with the reason reported.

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
SUMMARY = 'any supported file dropped into 01_Raw fitness files/inbox/ (Strava export, FIT/TCX/GPX, JSON bundles)'
SKIP = ('.crdownload', '.part', '.download', '.tmp')   # downloads still in progress


def folder(ctx):
    return os.path.expanduser(ctx.settings.get('folder') or ctx.paths.inbox)


def pull(ctx):
    d = folder(ctx)
    os.makedirs(d, exist_ok=True)
    found = [os.path.join(d, n) for n in os.listdir(d)
             if not n.startswith('.') and not n.lower().endswith(SKIP) and os.path.isfile(os.path.join(d, n))]
    return [Pulled(p, remove_after_ingest=True) for p in sorted(found, key=lambda p: (os.path.getmtime(p), p))]   # oldest first
