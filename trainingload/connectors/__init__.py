"""Connectors: fetch raw data from a service into files, which ingest then converts with an adapter.

  connector (here)            fetches   Garmin Connect, an inbox folder; later e.g. Strava's API or an MCP server
  adapter (trainingload.sources)  converts  a raw file -> canonical bundle
  ingest (trainingload.ingestion) files     the bundle as an immutable extract and merges it into the master

Adding a connector: one module in this package, registered in CONNECTORS below. It defines
  KEY      the source key (also the key under config.json -> connectors)
  NAME     a display name
  KIND     one of base.KINDS: browser | folder | api | mcp (base.UNATTENDED: the kinds that need nobody there)
  SUMMARY  one line on what it pulls
  CLOUD    True only if a hosted service for other people could use it too; anything else means one person's
           own use, on their own computer (ADR 0048)
  TERMS    what the service's terms mean for using it, in a sentence or two
  pull(ctx: base.Context) -> [base.Pulled]   fetch, write files, return them; raise ToolkitError on a problem
  ready() -> (bool, what to do)              optional: whether it's set up (an api connector's credentials);
                                             tl refresh skips one that isn't, unless it was asked for by name
  tranches(settings) -> bool                 optional: long downloads come a tranche per pull (Pulled.more,
                                             left, wait_s, stopped); tl pull <key> --backfill repeats them,
                                             with ctx.backfill set, waiting out rate limits in between
The CLI supplies ctx: the pull window (since dates), the connector's settings from config.json, a Host for any
interaction (messages, clipboard, opening a page, waiting for a download), and ctx.state, the connector's own memory
between pulls (saved only after a successful ingest). See docs/SCHEMA.md -> Adding a connector.

Rules (docs/adr/0006-connectors.md)
  - Never print or read input: use ctx.host.
  - Never write credentials to disk. An API or MCP connector that needs a token keeps it in the OS keychain.
  - Write raw data as the service returns it, in a format an adapter reads; don't convert here.
"""
from trainingload.connectors import garmin, google_calendar, inbox, strava
from trainingload.connectors.base import KINDS, UNATTENDED, Context, Pulled  # noqa: F401  (the contract, for connector authors)
from trainingload.platform.errors import ToolkitError

CONNECTORS = {m.KEY: m for m in (inbox, strava, garmin, google_calendar)}   # refresh order when none is configured: quick ones first
DEFAULT_REFRESH = ('inbox', 'strava', 'garmin', 'google-calendar')   # by default, one with ready() that isn't set up is skipped, and a browser one never used (ADR 0104)


def kind(key, settings=None):
    """How this connector pulls now (a kind in base.KINDS): Garmin is 'api' with a key connected, else 'browser'."""
    m = get(key)
    return m.kind(settings) if hasattr(m, 'kind') else m.KIND


def unattended(key, settings=None):
    """Whether a pull can run with nobody there (scheduled, or on a server), or needs the athlete at their computer."""
    return kind(key, settings) in UNATTENDED


def for_cloud():
    """The connectors a hosted service may offer. One that doesn't say so isn't among them."""
    return [k for k, m in CONNECTORS.items() if getattr(m, 'CLOUD', False) is True]


def get(key):
    if key not in CONNECTORS:
        raise ToolkitError(f'No connector "{key}". Available: {", ".join(CONNECTORS)} (tl sources lists them).', code='not_found')
    return CONNECTORS[key]
