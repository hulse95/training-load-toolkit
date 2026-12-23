"""The connector contract: what a connector gets (Context) and what it returns (Pulled).

A connector fetches raw data from one service and hands back files. It never converts data (that's an adapter's
job, trainingload.sources) and never talks to the user directly: everything the user sees or does goes through
the Host the CLI provides. That keeps connectors testable with a fake host, and keeps all output in the CLI.
"""
from dataclasses import dataclass, field
from typing import Optional, Protocol

KINDS = {
    'browser': 'runs in your signed-in browser tab; you paste one script',
    'folder': 'picks up files you (or an agent) drop into a folder',
    'api': "calls the service's API directly",
    'mcp': 'calls an MCP server directly',
}
# kinds that can run with nobody there (on a schedule, or on a server): a browser pull needs the athlete's own signed-in
# browser on their own computer (ADR 0032)
UNATTENDED = {'folder', 'api', 'mcp'}


class Host(Protocol):
    """The CLI's side of a pull. Every method may be a no-op in a host that can't do it (e.g. no clipboard)."""

    def say(self, message: str) -> None:
        """Tell the user something."""

    def copy(self, text: str) -> bool:
        """Put text on the clipboard; False if there's no clipboard."""

    def open_url(self, url: str) -> bool:
        """Open a page in the user's browser; False if it couldn't."""

    def wait_for_file(self, folder: str, pattern: str, after: float, timeout: float) -> Optional[str]:
        """Block until a complete file matching the glob pattern, modified after the epoch time `after`, appears in
        folder. Returns its path, or None on timeout or when the user cancels."""


@dataclass
class Context:
    paths: object           # trainingload.platform.paths.Paths
    window: dict            # what to request: ingestion.service.window() for this source (since dates, mode)
    settings: dict          # config.json -> connectors.<key>, already validated as an object
    host: Host
    state: dict = field(default_factory=dict)
    backfill: bool = False  # tl pull <key> --backfill: take a large tranche of history (an api connector's choice)
    # the connector's own memory between pulls (a sync cursor, the last id seen), loaded by the CLI. Update it in
    # place; it is saved only once everything this pull returned has been ingested. JSON values only, and never
    # credentials (refused): tokens belong in the OS keychain. ADR 0010.


@dataclass
class Pulled:
    """One file a connector produced, ready for ingest. An empty path: no file, only tranche status (a rate limit
    hit before anything was fetched)."""
    path: str
    adapter: Optional[str] = None   # force an adapter (trainingload.sources key); None = detect from the file
    remove_after_ingest: bool = True   # the file is a throwaway download/inbox item; extracts/ keeps a copy
    note: str = ''                  # shown to the user, e.g. "partial pull"
    # tranches (an api connector's long downloads, a batch per pull; tl pull <key> --backfill repeats them):
    more: bool = False              # history still to fetch after this tranche
    left: Optional[int] = None      # how much, when known
    wait_s: Optional[float] = None  # the service asked to wait this long before the next tranche (rate limit)
    calendar: Optional[dict] = None   # a calendar's events, for the athlete to choose from: nothing to ingest (ADR 0076)
    stopped: str = ''               # why this pull ended early; what it fetched is still in the file
