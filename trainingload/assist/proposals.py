"""Proposed changes, waiting for the athlete's yes (ADR 0029).

A propose_* tool runs the operation without writing and keeps what it would do under a change_id; apply_change runs
it again, still without writing, and writes only if the preview is unchanged (otherwise it returns the new preview
and a new id, so nothing different from what the athlete saw is ever applied). Proposals live in a small JSON file in
the project folder, so any process (an MCP server, tl tools call) can apply one another made, and expire after
TTL_MIN minutes.
"""
import json
import os
import secrets
import time

from trainingload.platform import lock

TTL_MIN = 30
KEEP = 50


class Proposals:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock

    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(data, f, indent=1, default=str)
        os.replace(tmp, self.path)

    def _held(self):   # two processes (an MCP server, tl tools call) adding or taking at once take turns
        return lock.held(self.path + '.lock', busy='The proposals are busy ({who}); try again.')

    def add(self, op, args, preview):
        with self._held():
            return self._add(op, args, preview)

    def _add(self, op, args, preview):
        now = self.clock()
        data = {k: v for k, v in self._load().items() if now - v['at'] < TTL_MIN * 60}
        cid = 'ch-' + secrets.token_hex(4)
        data[cid] = dict(op=op, args=args, preview=_fingerprint(preview), summary=preview['summary'], at=now)
        for k in sorted(data, key=lambda k: data[k]['at'])[:-KEEP]:
            del data[k]
        self._save(data)
        return cid

    def take(self, cid):
        """The proposal, removed from the store; None if unknown or expired."""
        with self._held():
            data = self._load()
            p = data.pop(cid, None)
            self._save(data)
        if p and self.clock() - p['at'] >= TTL_MIN * 60:
            return None
        return p


def _fingerprint(r):
    """What makes two previews the same change."""
    return json.dumps(dict(summary=r['summary'], changes=r['changes']), sort_keys=True, default=str)


def same(preview, kept):
    return _fingerprint(preview) == kept['preview']
