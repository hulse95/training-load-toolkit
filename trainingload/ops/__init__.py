"""The operations layer (ADR 0028): every change to the athlete's files, for any front-end (the CLI now; a local web
app and an MCP server later).

Each operation takes plain values and returns a plain dict, never prints or prompts, and is proposed before it is
applied: called without apply=True it validates and says what it would do, writing nothing. Its result:

  op         the operation, e.g. "events.add"
  summary    one line saying what it does (or did)
  changes    what changes: before and after, per item
  warnings   things to know before applying (a key session next to another, a session in a trip's limits)
  applied    whether it was written
  written    the files written (a plan revision folder among them)
  follow_up  what the front-end runs next: "analyse" (the analysis reads events and thresholds) or "dashboard"

Problems that stop an operation raise DataError or ConfigError with every problem listed (platform/errors).
"""


def result(op, summary, changes=(), warnings=(), applied=False, written=(), follow_up=(), **extra):
    return dict(op=op, summary=summary, changes=list(changes), warnings=list(warnings), applied=applied,
                written=list(written), follow_up=list(follow_up) if applied else [], **extra)
