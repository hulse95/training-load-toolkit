"""What needs attention in the stored data and the pulls that fill it, for ops/health.py to report (ADR 0010).

Each function returns [{level: warn|info, about, message, fix}] from the connector run logs and the manifest, and
changes nothing."""
from trainingload.domain import measures
from trainingload.ingestion import lifecycle, service
from trainingload.store import connector_state, extracts, layout

EXPORTS = {'strava_export': 'Strava export', 'whoop_export': 'WHOOP export', 'apple_health_export': 'Apple Health export',
           'garmin_export': 'Garmin export', 'trainingpeaks_export': 'TrainingPeaks export'}   # ADR 0016


def item(level, about, message, fix=''):
    return dict(level=level, about=about, message=message, fix=fix)


def data_format(p):
    todo = layout.pending(p)
    return [item('warn', 'data', f'the data folder needs {len(todo)} format change(s) for this version of the toolkit',
                 'tl data backup <folder>, then tl data migrate')] if todo else []


def lost_extracts(p, man):
    """Extracts the manifest has lost (ADR 0070)."""
    n = len(extracts.unlisted(p, man))
    return [item('warn', 'data', f'{n} extract(s) in extracts/ are missing from the manifest, so what they hold may not be counted',
                 'tl data recover')] if n else []


def last_pull(p, key):
    """How the connector's last pull went."""
    log = connector_state.runs(p, key)
    if not log:
        return []
    last, out = log[-1], []
    when = last['at'][:16].replace('T', ' ')
    if not last.get('ok'):
        out.append(item('warn', key, f"last pull failed ({when}): {last.get('error') or 'unknown error'}", f'tl pull {key}'))
    elif last.get('skipped'):
        out.append(item('warn', key, f"last pull skipped {len(last['skipped'])} file(s) it couldn't ingest: "
                        + ', '.join(last['skipped'][:3]), 'fix or remove them, then tl refresh (the reason was shown at the time)'))
    elif last.get('stopped'):
        out.append(item('warn', key, f"last pull ({when}) stopped early: {last['stopped']}", f'tl pull {key} --backfill'))
    elif last.get('notes') and not last.get('more'):
        out.append(item('warn', key, f"last pull ({when}): {'; '.join(last['notes'])}", f'tl pull {key}'))
    if last.get('ok') and last.get('more'):
        left = f" ({last['left']} still to fetch)" if last.get('left') else ''
        out.append(item('info', key, f'history is being fetched in tranches{left}: each pull takes one',
                        f'tl pull {key} --backfill (all of it now, in tranches)'))
    return out


def old_names(man):
    old = [e['id'] for e in man['extracts'] if not extracts.CURRENT_ID.fullmatch(e['id'])]
    return [item('info', 'data', f'{len(old)} extract(s) still have an older folder name (e.g. {old[0]})',
                 'tl data relabel (renames them to YYYY-MM-DD-HH-MM_<source>_<method>; the old names keep working)')] if old else []


def to_trim(man):
    """Extracts that hold more than the toolkit reads, or that a newer one replaces."""
    out = [item('info', 'data', f"Export {x['id']} ({x['mb']:.0f} MB) is superseded by the newer full export "
                f"{x['by']}, which holds all its history", f"tl data retire {x['id']}")
           for x in lifecycle.superseded_exports(man)]
    garmin = lifecycle.with_locations(man)
    if garmin:
        out.append(item('info', 'data', f"{len(garmin)} Garmin extract{'s' if len(garmin) > 1 else ''} from before v0.10.2 may hold "
                        'where each activity started and ended (coordinates and place names the toolkit never reads); trimming '
                        'takes them out and changes no data (ADR 0030)', 'tl data trim --garmin'))
    for e in extracts.active(man):
        if e.get('adapter') in EXPORTS and not e.get('trimmed'):
            out.append(item('info', 'data', f"{EXPORTS[e['adapter']]} {e['id']} is stored whole ({(e.get('bytes') or 0) / 1e6:.0f} MB, with "
                            'messages, contacts and photos the toolkit never reads)', f"tl data trim {e['id']}"))
    return out


def incomplete(man):
    """Data a source's pulls didn't get: in the latest one, or an earlier one's that is still missing."""
    out = []
    newest = {service.source_of(e): e for e in extracts.active(man)}
    for s, e in newest.items():
        if e.get('partial') or e.get('failed_windows'):
            n = len(e.get('failed_windows') or [])
            out.append(item('warn', s, f"latest extract {e['id']} is incomplete" + (f' ({n} date windows failed)' if n else ' (partial pull)'),
                            f'tl pull {s}' + (' --full' if e.get('mode') == 'full' else '')))
            continue
        for k, g in service.gaps(man, s).items():   # the next pull asks again, a few times
            given_up = g['tries'] >= service.GAP_TRIES
            out.append(item('warn', s, f"{k} {'from ' + g['since'] if g['since'] else 'of your full history'} failed to download and "
                            f"{'is' if k in measures.DAILY else 'are'} still missing"
                            + (f" after {g['tries']} more tries" if given_up else '; the next pull asks again'),
                            f'tl pull {s}' + (' --full' if given_up else '')))
    return out


def left_out(p, man, any_data):
    """What the analysis doesn't count, or may be counting though it was deleted at its source."""
    out = []
    gone = len(lifecycle.deleted_at_source(p)) if any_data else 0
    if gone:
        out.append(item('info', 'data', f'{gone} activities are no longer at their source (probably deleted there)',
                        'tl data deleted, then tl data forget --deleted if they should not count'))
    retired, forgotten = sum(1 for e in man['extracts'] if e.get('retired')), len(extracts.tombstones(man))
    if retired or forgotten:
        out.append(item('info', 'data', f'{retired} retired extract(s), {forgotten} forgotten activit{"y" if forgotten == 1 else "ies"} '
                        'are left out of the analysis', 'tl data status lists them'))
    return out


def manifest(p):
    return extracts.load_manifest(p)


def active_ids(p):
    """The extracts that count now."""
    return [e['id'] for e in extracts.active(extracts.load_manifest(p))]
