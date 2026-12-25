"""What a valid config.json is: every problem, reported together. Pure. config.py reads the file and calls validate()."""
import re
from datetime import datetime

from trainingload.platform import clock

GROUPS = ('bike', 'run', 'swim', 'low', 'other')
# threshold fields (the same list as domain/thresholds.FIELDS; a test keeps them in step). Paces are min:sec or seconds.
THRESHOLD_FIELDS = ('ftp_w', 'lthr', 'resting_hr', 'run_ftp_w', 'run_lthr', 'run_threshold_pace', 'swim_css')
ESTIMATED = ('ftp_w', 'run_ftp_w', 'resting_hr')   # domain.thresholds.ESTIMATED (platform imports nothing)
PACE_FIELDS = ('run_threshold_pace', 'swim_css')
PACE_EG = {'run_threshold_pace': '4:30', 'swim_css': '1:45'}
# what a dated threshold may be (a person, not a typo): watts, bpm, and paces in seconds (per km, per 100 m)
# domain.zone_methods' CHANNELS and METHODS (athlete imports platform only; a test keeps them the same): True needs max_hr
ZONE_CHANNELS = {'bike': ('power', 'hr'), 'run': ('speed', 'hr'), 'other': ('hr',)}
ZONE_METHODS = {'power': {'standard': False}, 'speed': {'standard': False, 'friel': False},
                'hr': {'standard': False, 'friel_run': False, 'coggan': False, 'max_hr': True, 'hr_reserve': True}}
RANGES = {'ftp_w': (50, 700), 'run_ftp_w': (50, 800), 'lthr': (90, 230), 'run_lthr': (90, 230), 'resting_hr': (25, 120),
          'run_threshold_pace': (120, 720), 'swim_css': (45, 300)}
READINESS_RULES = ('hrv_7d_min_ms', 'rhr_7d_max_bpm', 'rhr_single_day_max_bpm', 'tsb_min', 'sleep_7d_min_score',
                   'sleep_7d_max_shortfall_h')   # domain/readiness.py compares with these; other keys are left alone
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _pace(v):
    """A pace config value: positive seconds, or "m:ss" optionally followed by a unit ("4:30/km")."""
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return v > 0
    return bool(re.match(r'^\s*\d+:[0-5]\d(?:\.\d+)?\s*(?:/\s*\w+)?\s*$', str(v)))


def is_date(v):
    return bool(isinstance(v, str) and DATE.match(v) and _real_date(v))


def _real_date(v):
    """A date that exists (2026-02-31 matches the pattern, but no day has it)."""
    try:
        datetime.strptime(v, '%Y-%m-%d')
        return True
    except ValueError:
        return False


def pace_seconds(v):
    """A pace config value in seconds ("4:20", "4:20/km" or 260), or None."""
    if is_number(v):
        return float(v)
    m = re.match(r'^\s*(\d+):([0-5]\d(?:\.\d+)?)', str(v))
    return int(m.group(1)) * 60 + float(m.group(2)) if m else None


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class _Problems(list):
    """The problems found so far, with the checks most sections share."""

    def date(self, where, v, optional=False):
        if v in (None, '') and optional:
            return
        if not is_date(v):
            self.append(f'{where}: expected a date "YYYY-MM-DD", got {v!r}')

    def obj(self, where, v):
        if not isinstance(v, dict):
            self.append(f'{where}: expected an object')
            return False
        return True

    def in_range(self, where, field, v):
        """Believable: an FTP of 0 or -5 is a typo, and would wreck every score after it."""
        n = pace_seconds(v) if field in PACE_FIELDS else v if is_number(v) else None
        lo, hi = RANGES[field]
        if n is not None and not lo <= n <= hi:
            shown = (f'{lo // 60}:{lo % 60:02d} to {hi // 60}:{hi % 60:02d}' if field in PACE_FIELDS else f'{lo} to {hi}')
            self.append(f'{where}: {v} is outside {shown}')

    def items(self, where, v, entry=None):
        """[(index, entry)] of a list of objects; anything else is reported, not crashed on. entry: what one looks like."""
        if not isinstance(v, list):
            self.append(f'{where}: expected a list')
            return []
        if entry is None:
            self.extend(f'{where}[{i}]: expected an object' for i, x in enumerate(v) if not isinstance(x, dict))
            return [(i, x) for i, x in enumerate(v) if isinstance(x, dict)]
        return list(self._each(where, v, entry))

    def _each(self, where, v, entry):
        for i, x in enumerate(v):
            if isinstance(x, dict):
                yield i, x
            else:
                self.append(f'{where}[{i}]: expected {entry}')


def validate(cfg):
    """Returns the list of problems (empty = valid). cfg is the stripped config."""
    p = _Problems()
    for check in (_required, _goal, _days, _thresholds, _legacy_events, _power_curve_windows, _scoring_and_sources,
                  _readiness_and_sleep, _connectors, _assistant_and_backup, _strength, _zones):
        check(p, cfg)
    return list(p)


def _required(p, cfg):
    p.extend(f'{key}: required (see examples/config.example.json)' for key in ('baseline_window', 'goal')
             if key not in cfg)
    bw = cfg.get('baseline_window', {})
    if p.obj('baseline_window', bw) and 'baseline_window' in cfg:
        if not bw.get('name'):
            p.append('baseline_window.name: required')
        p.date('baseline_window.start', bw.get('start'))
        p.date('baseline_window.end', bw.get('end'))


def _goal(p, cfg):
    g = cfg.get('goal', {})
    if not p.obj('goal', g) or 'goal' not in cfg:
        return
    if not g.get('name'):
        p.append('goal.name: required')
    if not is_number(g.get('ctl')):
        p.append('goal.ctl: required number')
    if g.get('ftp_w') is not None and not is_number(g['ftp_w']):
        p.append('goal.ftp_w: expected a number or null')
    if g.get('weight_kg') is not None and not (is_number(g['weight_kg']) and 30 <= g['weight_kg'] <= 200):
        p.append('goal.weight_kg: expected a weight in kg (30 to 200) or null')
    tp = cfg.get('test_protocol')
    if tp is not None and not (isinstance(tp, dict) and all(k in ('bike',) and v in ('ramp', '20min') for k, v in tp.items())):
        p.append('test_protocol: expected {"bike": "ramp"} or {"bike": "20min"}')


def _days(p, cfg):
    if cfg.get('timezone') not in (None, '') and not clock.zone_ok(cfg['timezone']):
        p.append(f'timezone: expected a time zone name such as "Europe/London", got {cfg["timezone"]!r}')


def _thresholds(p, cfg):
    th = cfg.get('thresholds', {})
    if p.obj('thresholds', th):
        _fixed_thresholds(p, th)
        _ftp_history(p, th)
        _threshold_history(p, th)
        _threshold_estimates(p, th)


def _above_resting(p, where, th, rest, rest_text):
    """Heart-rate TSS scales by LTHR - resting HR: it must be a real range."""
    for k in ('lthr', 'run_lthr'):
        if is_number(th.get(k)) and is_number(rest) and th[k] <= rest + 10:
            p.append(f'{where}.{k} ({th[k]}) must be well above {rest_text} ({rest})')


def _fixed_thresholds(p, th):
    for k in ('lthr', 'resting_hr', 'ftp_override_w', 'run_ftp_w', 'run_lthr'):
        if th.get(k) is not None and not is_number(th[k]):
            p.append(f'thresholds.{k}: expected a number or null')
    _above_resting(p, 'thresholds', th, th.get('resting_hr'), 'thresholds.resting_hr')
    for k in PACE_FIELDS:
        if th.get(k) is not None and not _pace(th[k]):
            p.append(f'thresholds.{k}: expected a pace like "{PACE_EG[k]}" (min:sec), seconds, or null')
    for k in THRESHOLD_FIELDS:
        key = 'ftp_override_w' if k == 'ftp_w' else k
        p.in_range(f'thresholds.{key}', k, th.get(key))


def _ftp_history(p, th):
    for i, e in p.items('thresholds.ftp_history', th.get('ftp_history') or [], '{"from": date, "ftp_w": number}'):
        where = f'thresholds.ftp_history[{i}]'
        p.date(f'{where}.from', e.get('from'))
        if not is_number(e.get('ftp_w')):
            p.append(f'{where}.ftp_w: expected a number')
        p.in_range(f'{where}.ftp_w', 'ftp_w', e.get('ftp_w'))


def _threshold_history(p, th):
    seen = {}
    for i, e in p.items('thresholds.history', th.get('history') or [], '{"from": date, "ftp_w"/"lthr"/...: value}'):
        where = f'thresholds.history[{i}]'
        p.date(f'{where}.from', e.get('from'))
        if isinstance(e.get('from'), str) and e['from'] in seen:   # the analysis would use one and tl thresholds set change the other
            p.append(f"{where}.from: {e['from']} is also thresholds.history[{seen[e['from']]}]'s; put their values in one")
        if isinstance(e.get('from'), str):   # a list or object there is a bad date, said above, not a crash
            seen.setdefault(e['from'], i)
        fields = [k for k in THRESHOLD_FIELDS if k in e]
        if not fields:
            p.append(f'{where}: needs at least one of {", ".join(THRESHOLD_FIELDS)}')
        temp = e.get('temporary', [])
        if not isinstance(temp, list) or any(k not in fields for k in temp):
            p.append(f'{where}.temporary: expected a list of fields this entry has, e.g. ["ftp_w"]')
        p.extend(f'{where}.{k}: expected a number' for k in fields if k not in PACE_FIELDS and not is_number(e[k]))
        p.extend(f'{where}.{k}: expected a pace like "{PACE_EG[k]}"' for k in fields if k in PACE_FIELDS and not _pace(e[k]))
        for k in fields:
            p.in_range(f'{where}.{k}', k, e[k])
        _above_resting(p, where, e, e.get('resting_hr') if is_number(e.get('resting_hr')) else th.get('resting_hr'), 'resting HR')


def _threshold_estimates(p, th):
    listed = {}
    for key in ('estimate', 'compare'):
        v = th.get(key) or []
        if isinstance(v, list) and all(x in ESTIMATED for x in v):
            listed[key] = set(v)
        else:
            p.append(f'thresholds.{key}: expected a list of ' + ', '.join(f'"{x}"' for x in ESTIMATED))
    both = sorted(listed.get('estimate', set()) & listed.get('compare', set()))
    if both:
        p.append(f'thresholds.compare: {both} also in thresholds.estimate; '
                 'list a field in one: estimate (used) or compare (shown beside the source only)')
    win = th.get('estimate_window_days') or {}
    if not (isinstance(win, dict) and all(k in ('ftp_w', 'run_ftp_w') and isinstance(v, int)
                                          and not isinstance(v, bool) and 14 <= v <= 730 for k, v in win.items())):
        p.append('thresholds.estimate_window_days: expected {"ftp_w"/"run_ftp_w": days, 14 to 730}')
    how = th.get('estimate_method') or {}
    if not (isinstance(how, dict) and all(k in ('ftp_w', 'run_ftp_w') and v in ('riegel', 'cp', '20min') for k, v in how.items())):
        p.append('thresholds.estimate_method: expected {"ftp_w"/"run_ftp_w": "riegel", "cp" or "20min"}')


def _legacy_events(p, cfg):
    """Events and markers from before events.csv (ADR 0014)."""
    for i, e in p.items('events', cfg.get('events')):
        p.date(f'events[{i}].start', e.get('start'))
        p.date(f'events[{i}].end', e.get('end'))
        if e.get('kind') not in ('block', 'medical'):
            p.append(f'events[{i}].kind: "block" or "medical", got {e.get("kind")!r}')
    for i, m in p.items('markers', cfg.get('markers')):
        p.date(f'markers[{i}].date', m.get('date'))
        if not m.get('name'):
            p.append(f'markers[{i}].name: required')


def _power_curve_windows(p, cfg):
    for i, w in p.items('power_curve_windows', cfg.get('power_curve_windows')):
        where = f'power_curve_windows[{i}]'
        if not w.get('name'):
            p.append(f'{where}.name: required')
        if 'days' not in w:
            p.date(f'{where}.start', w.get('start'))
            p.date(f'{where}.end', w.get('end'), optional=True)
        elif not (isinstance(w['days'], int) and w['days'] > 0):
            p.append(f'{where}.days: expected a positive whole number')


def _scoring_and_sources(p, cfg):
    if not isinstance(cfg.get('tss_from_np'), bool):
        p.append('tss_from_np: expected true or false')
    sg = cfg.get('sport_groups')
    if p.obj('sport_groups', sg):
        bad = {k: v for k, v in sg.items() if v not in GROUPS}
        if bad:
            p.append(f'sport_groups: groups must be one of {list(GROUPS)}, got {bad}')
    sp = cfg.get('source_priority')
    if not (isinstance(sp, list) or (isinstance(sp, dict) and all(isinstance(v, list) for v in sp.values()))):
        p.append('source_priority: expected a list of source keys, or {"default": [...], "<dataset>": [...]}')
    fb = cfg.get('fallback_sources')
    if not (isinstance(fb, list) and all(isinstance(k, str) for k in fb)):
        p.append('fallback_sources: expected a list of source keys, e.g. ["whoop"] (or [] for none)')
    pp = cfg.get('power_preference')
    if pp is not None and not (isinstance(pp, list) and all(isinstance(k, str) and k.strip() for k in pp)):
        p.append('power_preference: expected a list of device names, e.g. ["Edge 840"] (ADR 0054)')
    names = cfg.get('power_meter_names')
    if names is not None and p.obj('power_meter_names', names):
        for k, v in names.items():
            if not re.fullmatch(r'[0-9a-fA-F]{4}', k) or not isinstance(v, str) or not v.strip():
                p.append(f'power_meter_names.{k}: expected a meter\'s id and your name for it, e.g. {{"a3f9": "P2M gravel bike"}} '
                         "(the activity log's Meter ID column, ADR 0059)")
    pc = cfg.get('power_calibration')
    if pc is not None and p.obj('power_calibration', pc):
        for dev, entries in pc.items():
            ok = isinstance(entries, list) and all(
                isinstance(e, dict) and isinstance(e.get('from'), str) and bool(DATE.match(e['from'])) and _real_date(e['from']) and isinstance(e.get('scale'), (int, float))
                and not isinstance(e.get('scale'), bool) and 0.8 <= e['scale'] <= 1.25 for e in entries)
            if not ok:
                p.append(f'power_calibration.{dev}: expected a list of {{"from": "YYYY-MM-DD", "scale": 0.8 to 1.25}} '
                         '(tl power calibrate writes it; ADR 0054)')


def _readiness_and_sleep(p, cfg):
    rules = cfg.get('readiness_rules')
    if p.obj('readiness_rules', rules):
        p.extend(f'readiness_rules.{k}: expected a number, got {rules[k]!r} (leave it out for no rule)'
                 for k in READINESS_RULES if k in rules and not is_number(rules[k]))
    if cfg.get('dashboard_sleep_start'):
        p.date('dashboard_sleep_start', cfg['dashboard_sleep_start'])


def _connectors(p, cfg):
    """Only the shape: which connectors exist is checked by the CLI."""
    con = cfg.get('connectors')
    if not p.obj('connectors', con):
        return
    r = con.get('refresh')
    if r is not None and not (isinstance(r, list) and all(isinstance(k, str) for k in r)):
        p.append('connectors.refresh: expected a list of connector keys, e.g. ["inbox", "garmin"]')
    p.extend(f'connectors.{k}: expected an object of settings' for k, v in con.items()
             if k != 'refresh' and not isinstance(v, dict))


def _assistant_and_backup(p, cfg):
    ai = cfg.get('assistant')   # ADR 0042
    if p.obj('assistant', ai):
        p.extend(f'assistant.{k}: expected true or false' for k in ('may_apply', 'read_documents')   # ADR 0049
                 if not isinstance(ai.get(k, False), bool))
    bd = cfg.get('backup_warn_days')   # ADR 0044
    if not (isinstance(bd, int) and not isinstance(bd, bool) and bd >= 0):
        p.append('backup_warn_days: expected a whole number of days (0 = never warn)')


def _zones(p, cfg):
    """How the zones are set (ADR 0095)."""
    z = cfg.get('zones')
    if z is None or not p.obj('zones', z):
        return
    for sport, by in z.items():
        if sport not in ZONE_CHANNELS:
            p.append(f"zones.{sport}: not one of {', '.join(ZONE_CHANNELS)}")
        elif p.obj(f'zones.{sport}', by):
            for ch, c in by.items():
                where = f'zones.{sport}.{ch}'
                if ch not in ZONE_CHANNELS[sport]:
                    p.append(f"{where}: not one of {', '.join(ZONE_CHANNELS[sport])}")
                elif p.obj(where, c):
                    _zone_choice(p, where, ch, c)


def _zone_choice(p, where, channel, c):
    method, tops = c.get('method'), c.get('tops')
    if method == 'own':
        have = [t for t in tops if t is not None] if isinstance(tops, list) and len(tops) == 5 else []
        if not (len(have) == 5 or (len(have) == 4 and tops[4] is None)) or not all(is_number(t) and t > 0 for t in have) \
                or any(b <= a for a, b in zip(have, have[1:])):
            p.append(f'{where}.tops: expected the tops of zones 1 to 5 as rising shares of the threshold (the fifth may be null)')
    elif not isinstance(method, str) or method not in ZONE_METHODS[channel]:
        p.append(f"{where}.method: expected one of {', '.join([*ZONE_METHODS[channel], 'own'])}")
    elif ZONE_METHODS[channel][method] and not (is_number(c.get('max_hr')) and 100 <= c['max_hr'] <= 240):
        p.append(f'{where}.max_hr: this method needs a maximum heart rate, 100 to 240')


def _strength(p, cfg):
    """Maxes, as kg per exercise from a date (ADR 0035); which exercises: plan/strength.py."""
    st = cfg.get('strength')
    if st is None or not p.obj('strength', st):
        return
    for i, e in p.items('strength.history', st.get('history') or [], '{"from": date, "<exercise>": kg}'):
        p.date(f'strength.history[{i}].from', e.get('from'))
        p.extend(f'strength.history[{i}].{k}: expected kg, more than 0 and at most 500, got {v!r}' for k, v in e.items()
                 if k != 'from' and not (is_number(v) and 0 < v <= 500))
