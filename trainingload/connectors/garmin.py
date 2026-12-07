"""Garmin Connect, browser-assisted.

Garmin has no personal-data API, so the pull runs in your own signed-in Garmin Connect tab and the toolkit never
handles a password, token or cookie. This connector fills in garmin_pull.js with the dates to request, copies it to
the clipboard, opens Garmin Connect, and waits for the bundle the script downloads.

Settings (config.json -> connectors.garmin, all optional)
  downloads   the folder your browser saves downloads to (default ~/Downloads)
  timeout_min minutes to wait for the download (default 15; a first full-history pull takes a few minutes)
"""
import os, time

from trainingload.connectors.base import Pulled
from trainingload.platform import files
from trainingload.platform.errors import DataError

KEY = 'garmin'
NAME = 'Garmin Connect'
KIND = 'browser'
SUMMARY = 'activities, HRV, resting HR, sleep and thresholds from your signed-in Garmin Connect tab'
URL = 'https://connect.garmin.com/'   # the site root: Garmin moves its app paths (/modern/ now redirects)
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'garmin_pull.js')
PLACEHOLDERS = {'__SINCE__': 'since', '__HRV_SINCE__': 'hrv_since', '__RHR_SINCE__': 'rhr_since',
                '__SLEEP_SINCE__': 'sleep_since'}


def script(window):
    """garmin_pull.js with the window's dates filled in. A missing `since` (first pull) leaves the placeholder,
    which the script reads as "full history"."""
    js = files.read_text(SCRIPT)
    for ph, key in PLACEHOLDERS.items():
        if window.get(key):
            js = js.replace(ph, window[key])
    return js


def downloads(settings):
    return os.path.expanduser(settings.get('downloads') or '~/Downloads')


def pull(ctx):
    w, host = ctx.window, ctx.host
    folder = downloads(ctx.settings)
    if not os.path.isdir(folder):
        raise DataError(f'Downloads folder not found: {folder}. Set config.json -> connectors.garmin.downloads.')
    what = 'your full history (this takes a few minutes)' if w.get('mode') == 'full' else f"everything since {w['since']}"
    copied = host.copy(script(w))
    host.open_url(URL)
    host.say(f'Garmin Connect pull: {what}.')
    host.say('  1. In the Garmin Connect tab that just opened, make sure you are signed in.')
    host.say('  2. Open the browser console:')
    host.say('       Chrome, Edge, Brave: Cmd-Opt-J (Mac) or Ctrl-Shift-J (Windows/Linux)')
    host.say('       Firefox: Cmd-Opt-K (Mac) or Ctrl-Shift-K (Windows/Linux)')
    host.say('       Safari: turn on Settings > Advanced > "Show features for web developers" once, then Cmd-Opt-C')
    if copied:
        host.say('  3. Paste the script (it is on your clipboard) and press Enter. If the browser asks, type')
        host.say('     "allow pasting" first, then paste again.')
    else:
        host.say('  3. Run `tl pull garmin --print-script`, paste its output into the console and press Enter')
        host.say('     (an agent runs it in the signed-in tab instead).')
    host.say(f'Waiting for garmin_bundle_*.json in {folder} (Ctrl-C to stop). If your browser asks where to save')
    host.say('downloads, save it there.')
    started = time.time()
    path = host.wait_for_file(folder, 'garmin_bundle_*.json', after=started - 5,
                              timeout=float(ctx.settings.get('timeout_min') or 15) * 60)
    if not path:
        raise DataError('No Garmin bundle arrived. Run `tl pull garmin` again; if the script reported an error in '
                        'the console, see RUNBOOK.md -> Troubleshooting.')
    partial = path.endswith('_PARTIAL.json')
    return [Pulled(path, adapter=KEY, remove_after_ingest=True,
                   note='partial pull: some data failed to download; ingest keeps what arrived, re-pull later' if partial else '')]
