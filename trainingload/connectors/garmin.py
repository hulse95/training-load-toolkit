"""Garmin Connect: through the Garmin Personal API when you have connected a key, else browser-assisted.

API (ADR 0018): `tl connect garmin` once keeps your personal API key in the OS keychain; each pull then fetches
without a browser (connectors.garmin_api). Keys expire (30 days to a year); tl status warns before.

Browser: the pull runs in your own signed-in Garmin Connect tab and the toolkit never handles a password, token or
cookie. This connector fills in garmin_pull.js with the dates to request, copies it to the clipboard, opens Garmin
Connect, and waits for the bundle the script downloads.

Both write the same bundle layout, and activities keep the same uids (garmin:<activity id>) either way.

Settings (config.json -> connectors.garmin, all optional)
  method      auto (default: the API when a key is connected, else the browser), api or browser
  tranche     API only: per-second samples (FIT files) fetched in an everyday pull, new activities first, then older
              ones (default 50); tl pull garmin --backfill takes backfill_tranche (400) at a time until all are done
  downloads   the folder your browser saves downloads to (default ~/Downloads)
  timeout_min minutes to wait for the download (default 15; a first full-history pull takes a few minutes)
"""
import os, time

from trainingload.connectors import garmin_api
from trainingload.connectors.base import Pulled
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError

KEY = 'garmin'
NAME = 'Garmin Connect'
KIND = 'browser'   # without a key; kind() says which applies now
CLOUD = False   # a hosted service needs Garmin's business programme, which would be a connector of its own
TERMS = 'A personal key, or your own signed-in browser: for your own data and tools only.'
SUMMARY = ('activities, HRV, resting HR, sleep, weigh-ins and thresholds: from the Garmin Personal API (tl connect garmin '
           'once), else from your signed-in Garmin Connect tab')
KEY_PAGE = garmin_api.KEY_PAGE
METHODS = ('auto', 'api', 'browser')
URL = 'https://connect.garmin.com/'   # the site root: Garmin moves its app paths (/modern/ now redirects)
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'garmin_pull.js')
PLACEHOLDERS = {'__SINCE__': 'since', '__HRV_SINCE__': 'hrv_since', '__RHR_SINCE__': 'rhr_since',
                '__SLEEP_SINCE__': 'sleep_since', '__WEIGHT_SINCE__': 'weight_since'}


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


def method(settings):
    """'api' or 'browser': how the next pull runs."""
    m = (settings or {}).get('method') or 'auto'
    if m not in METHODS:
        raise DataError(f'config.json -> connectors.garmin.method is {m!r}; use one of {", ".join(METHODS)}.')
    if m == 'auto':
        return 'api' if garmin_api.has_key() else 'browser'
    if m == 'api' and not garmin_api.has_key():
        raise DataError('connectors.garmin.method is "api" but no key is connected: run `tl connect garmin` '
                        'in your own terminal.', code='needs_connect')
    return m


def tranches(settings=None):
    """Whether pulls come in tranches (tl pull garmin --backfill): only through the API."""
    return method(settings) == 'api'


def kind(settings=None):
    return 'api' if method(settings) == 'api' else KIND


# ---------------------------------------------------------------- tl connect garmin (an API key, not OAuth)
CONNECT_KEY = True   # tl connect asks for a key (connect_key), not an app's ID and secret
EXPIRY_CHOICES = garmin_api.EXPIRY_CHOICES
connect_key = garmin_api.connect_key
disconnect = garmin_api.disconnect
check = garmin_api.check
attention = garmin_api.attention
has_key = garmin_api.has_key
expires_on = garmin_api.expires_on
access_token = garmin_api.access_token


def pull(ctx):
    if method(ctx.settings) == 'api':
        ctx.host.say('Garmin Connect: pulling through the Personal API.')
        size = (int(ctx.settings.get('backfill_tranche', garmin_api.BACKFILL_TRANCHE)) if ctx.backfill
                else int(ctx.settings.get('tranche', garmin_api.TRANCHE)))
        r = garmin_api.pull(ctx.window, ctx.state, today=clock.today(ctx.paths), tranche=size, backfill=ctx.backfill)
        return [Pulled(r['path'], adapter='garmin_api', remove_after_ingest=True, note=r['note'], more=r['more'],
                       left=r['left'] or None, wait_s=r['wait_s'], stopped=r['stopped'])]
    return pull_browser(ctx)


def pull_browser(ctx):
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
                        'the console, see docs/RUNBOOK.md -> Troubleshooting.')
    partial = path.endswith('_PARTIAL.json')
    return [Pulled(path, adapter=KEY, remove_after_ingest=True,
                   note='partial pull: some data failed to download; ingest keeps what arrived, re-pull later' if partial else '')]
