"""tl check: data that imported cleanly but looks wrong (ADR 0044), and marking a finding as fine."""
from trainingload.cli import term
from trainingload.cli.term import emit_json
from trainingload.ops import checks, pending
from trainingload.platform import clock
from trainingload.platform.errors import DataError

SHOWN = 5   # in tl refresh; tl check shows them all


def cmd_check(p, a, host):
    today = clock.today(p)
    if a.action == 'list':
        if a.ids:
            raise DataError(f'tl check ok {a.ids[0]} marks a finding as fine; tl check alone lists them.')
        r = checks.open_findings(p, everything=a.all, today=today)
        if a.json:
            return emit_json(dict(ok=True, **r))
        if not r['findings']:
            host.say(f"Nothing looks wrong in {r['run']}" + (f" since {r['since']}." if r['since'] else '.'))
        for f in r['findings']:
            host.say(f"  {f['message']}\n      {f['id']}")
        if r['findings']:
            host.say('If one is right: tl check ok <id> [--note why]. If not: tl activities correct <uid> (sport, load), tl activities rescore <uid> ... (rides on '
                     'a wrong FTP), or '
                     'tl data forget <uid> (leave it out).')
        if r['older']:
            host.say(f"{r['older']} older finding(s): tl check --all")
        if r['reviewed']:
            host.say(f"{r['reviewed']} marked as fine (data_reviews.csv)")
        return None
    op = (lambda apply: checks.review(p, a.ids, note=a.note or '', apply=apply, today=today)) if a.action == 'ok' else \
        (lambda apply: checks.reopen(p, a.ids, apply=apply))
    r = op(bool(a.apply))
    if not r['applied'] and not a.json and term.interactive():
        host.say(r['summary'])
        if not term.confirm('Apply?'):
            return host.say('Nothing written.')
        seen = pending.fingerprint(r)   # only what was shown: not a finding changed while the question was up
        r = pending.write_if(p, op, lambda now: pending.fingerprint(now) == seen)
        if not r['applied']:
            host.say(r['note'])
    host.say(r['summary'])
    if not r['applied']:
        host.say('Nothing written. To apply, run it again with --apply.')
    if a.json:
        emit_json(dict(ok=True, **r))


def after_refresh(p, ui):
    """The open findings after a refresh, in a few lines. Returns them for --json."""
    r = checks.open_findings(p, today=clock.today(p))
    if r['findings']:
        ui.section('Data check')
        for f in r['findings'][:SHOWN]:
            ui.warn(f['message'])
        more = len(r['findings']) - SHOWN
        ui.info((f'and {more} more. ' if more > 0 else '') + 'tl check lists them with ids; tl check ok <id> marks one as fine.')
    return r['findings']
