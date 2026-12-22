"""Changes proposed and waiting for the athlete's yes, for every front-end (ADR 0034).

propose() runs an operation without writing and, if it would change something, keeps it under an id: the request
with its dates written out, a fingerprint of the preview, its summary and changes, who proposed it (the CLI, tl
serve, an assistant, a scheduled run) and until when. apply() runs it again, still without writing, and writes only if the preview is unchanged;
otherwise it returns the new preview under a new id, so nothing different from what the athlete saw is ever written.
Any front-end can apply what another proposed: an assistant's proposal from last night, approved from the terminal
in the morning. One that can't be written (the file is busy, say) keeps waiting.

Kept in .tl-pending.json in the project folder for TTL_H hours (a plan change is about specific days, so an old one
is more likely wrong than useful), at most KEEP at once.
"""
import hashlib, json, os, secrets
from datetime import datetime

from trainingload.ops import BUSY, commands
from trainingload.platform import changelog, clock, files, lock
from trainingload.platform.errors import DataError

TTL_H = 36
KEEP = 50


class Pending:
    def __init__(self, paths, now=None):
        self.paths = paths
        self.path = os.path.join(paths.root, '.tl-pending.json')
        self.now = now or (lambda: clock.now().timestamp())

    # ---------------------------------------------------------------- the store
    def _load(self):
        data = files.read_json(self.path) if os.path.exists(self.path) else {}
        now = self.now()
        return {k: v for k, v in (data or {}).items() if isinstance(v, dict) and v.get('until', 0) > now}

    def _held(self):   # two processes (an MCP server, tl, tl serve) adding or taking at once take turns
        return lock.held(self.path + '.lock', busy='The pending changes are busy ({who}); try again.')

    def _add(self, op, args, preview):
        with self._held():
            data, now = self._load(), self.now()
            cid = 'ch-' + secrets.token_hex(4)
            data[cid] = dict(op=op, args=args, preview=fingerprint(preview), summary=preview['summary'],
                             changes=preview['changes'], warnings=preview.get('warnings') or [],
                             via=changelog.front_end(), at=now, until=now + TTL_H * 3600)
            for k in sorted(data, key=lambda k: data[k]['at'])[:-KEEP]:
                del data[k]
            files.write_json(self.path, data)
        return cid

    def _take(self, cid):
        with self._held():
            data = self._load()
            p = data.pop(cid, None)
            files.write_json(self.path, data)
        return p

    # ---------------------------------------------------------------- what front-ends call
    def propose(self, op, args, today):
        """Preview op(args); keep it if it would change something. The preview, with change_id and until if kept."""
        args = commands.settled(op, args, today)
        r = commands.call(self.paths, op, dict(args, apply=False), today)
        out = dict(r)
        if r['changes']:
            out['change_id'] = self._add(op, args, r)
            out['until'] = _when(self.now() + TTL_H * 3600)
        return out

    def apply(self, cid, today):
        """Write a kept change if its preview still holds; else the new preview (and a new id), writing nothing."""
        with lock.held(self.paths.changes_lock, wait=lock.WAIT_S, busy=BUSY):   # nothing changes between the check and the write
            return self._apply(cid, today)

    def _apply(self, cid, today):
        kept = self._load().get(cid)
        if not kept:
            raise DataError(f'No pending change {cid!r} (unknown, already applied or discarded, or older than '
                            f'{TTL_H} hours): propose it again.', code='not_found')
        r = apply_previewed(self.paths, kept['op'], kept['args'], lambda now: fingerprint(now) == kept['preview'], today)
        self._take(cid)   # only now: a change that failed is still waiting
        if not r['applied'] and r['changes']:
            r['change_id'] = self._add(kept['op'], kept['args'], r)
        return r

    def discard(self, cid):
        if not self._take(cid):
            raise DataError(f'No pending change {cid!r}.', code='not_found')

    def list(self):
        """What is waiting, oldest first: id, op, summary, changes, warnings, who proposed it, when, until when."""
        data = self._load()
        return [dict(id=k, op=v['op'], summary=v['summary'], changes=v.get('changes') or [],
                     warnings=v.get('warnings') or [], via=v.get('via'), proposed=_when(v['at']), until=_when(v['until']))
                for k, v in sorted(data.items(), key=lambda kv: kv[1]['at'])]


def apply_previewed(paths, op, args, same, today):
    """Write op(args) if its preview now is the one the athlete saw (same(preview)); else return the new preview."""
    return write_if(paths, lambda apply: commands.call(paths, op, dict(args, apply=apply), today), same)


def write_if(paths, run, same):
    """run(apply) -> an ops result: write it if its preview now passes same(preview); else return that preview."""
    with lock.held(paths.changes_lock, wait=lock.WAIT_S, busy=BUSY):   # nothing changes between the check and the write
        now = run(False)
        if not same(now):
            return dict(now, applied=False, note='The data changed since the preview, so nothing was written. This is '
                                                 'the new preview.')
        return run(True)


def preview_key(r):
    """A short stand-in for a preview's fingerprint, for a page to send back when it applies."""
    return hashlib.sha256(fingerprint(r).encode('utf-8', 'surrogateescape')).hexdigest()


def fingerprint(r):
    """What makes two previews the same change: what it says and changes, what it warns of, and what else it does
    (a plan that a new one ends; the sessions and plans your time rebuilds; the days an undo puts back)."""
    return json.dumps(dict(summary=r['summary'], changes=r['changes'], warnings=r.get('warnings') or [],
                           **{k: r[k] for k in SIDE_EFFECTS if r.get(k)}), sort_keys=True, default=str)


SIDE_EFFECTS = ('ends', 'archives', 'plans', 'sessions', 'your_time')


def _when(ts):
    return datetime.fromtimestamp(ts).isoformat(timespec='minutes')
