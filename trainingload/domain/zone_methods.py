"""How the zones' limits are set, per sport and by power, pace or heart rate (ADR 0095). Pure.

Every method gives the tops of zones 1 to 5 as fractions of the anchor (FTP, threshold speed, LTHR), the form zones.py works
in; the plan and the analysis keep their six zones, so a method moves the limits between them and nothing else. A top of
None: the zones above it aren't used (a method with five zones). What was chosen is config.json -> zones:
{"run": {"hr": {"method": "max_hr", "max_hr": 190}}, "bike": {"power": {"method": "own", "tops": [0.55, 0.75, 0.9, 1.05, 1.2]}}}.
Nothing there: the standard ones."""
from trainingload.domain.zones import BOUNDS, ZONE_NAMES, ZONES

CHANNELS = {'bike': ('power', 'hr'), 'run': ('speed', 'hr'), 'other': ('hr',)}   # what each sport's zones can be judged by
ANCHORS = {'power': 'ftp_w', 'speed': 'run_threshold_pace', 'hr': 'lthr'}
# Published tables, as their authors print them. Friel's 5a and 5b are zone 5 here, 5c is zone 6
METHODS: dict = {
    'power': {'standard': dict(name='Coggan, % of FTP')},
    'speed': {'standard': dict(name='Standard, % of threshold pace'),
              'friel': dict(name='Friel, % of threshold pace', tops=(0.78, 0.88, 0.95, 1.01, 1.11))},
    'hr': {'standard': dict(name='Friel for cycling, % of threshold heart rate'),
           'friel_run': dict(name='Friel for running, % of threshold heart rate', tops=(0.85, 0.90, 0.95, 1.00, 1.06)),
           'coggan': dict(name='Coggan, % of threshold heart rate (five zones)', tops=(0.68, 0.83, 0.94, 1.05, None)),
           'max_hr': dict(name='% of maximum heart rate (five zones, Garmin’s usual ones)', of='max', tops=(0.60, 0.70, 0.80, 0.90, None)),
           'hr_reserve': dict(name='% of heart rate reserve (Karvonen, five zones at 60, 70, 80 and 90%)', of='reserve', tops=(0.60, 0.70, 0.80, 0.90, None))},
}
OWN = 'own'
OWN_NAME = 'My own limits'


def group(sport):
    return sport if sport in ('bike', 'run') else 'other'


def chosen(zones_cfg, sport, channel):
    """The athlete's choice for a sport and channel: {method, ...}, or the standard."""
    return ((zones_cfg or {}).get(group(sport)) or {}).get(channel) or {'method': 'standard'}


def tops(zones_cfg, sport, channel, lthr=None, resting=None):
    """The tops of zones 1 to 5 as fractions of the anchor on a day with this LTHR and resting HR, or None for the
    standard ones (also where a method needs a value that isn't known)."""
    c = chosen(zones_cfg, sport, channel)
    if c['method'] == OWN:
        return list(c['tops'])
    m = METHODS[channel].get(c['method']) or {}
    of, high = m.get('of'), c.get('max_hr')
    if not of:
        return list(m['tops']) if m.get('tops') else None
    if not (lthr and high) or (of == 'reserve' and not resting):
        return None
    low = resting if of == 'reserve' else 0
    return [None if t is None else (low + t * (high - low)) / lthr for t in m['tops']]


def limits(zones_cfg, th):
    """{sport: {channel: tops}} of what isn't standard, with the thresholds in force: how the plan gets them (thresholds ->
    zone_limits)."""
    out: dict = {}
    for sport, channels in CHANNELS.items():
        for ch in channels:
            t = tops(zones_cfg, sport, ch, _lthr(sport, th), th.get('resting_hr'))
            if t:
                out.setdefault(sport, {})[ch] = [x if x is None else round(x, 4) for x in t]
    return out


def _lthr(sport, th):
    return (th.get('run_lthr') if sport == 'run' else None) or th.get('lthr')


def tables(zones_cfg, th):
    """[dict(sport, channel, method, name, max_hr, anchor, tops)] for each sport and channel with a threshold: tops in watts,
    seconds per km or bpm (None: the zones above aren't used)."""
    out = []
    for sport, channels in CHANNELS.items():
        for ch in channels:
            anchor = _lthr(sport, th) if ch == 'hr' else th.get(ANCHORS[ch])
            if not anchor:
                continue
            c = chosen(zones_cfg, sport, ch)
            t = tops(zones_cfg, sport, ch, _lthr(sport, th), th.get('resting_hr')) or standard(ch)
            out.append(dict(sport=sport, channel=ch, method=c['method'], max_hr=c.get('max_hr'), anchor=anchor, tops=[in_units(ch, anchor, x) for x in t],
                            name=OWN_NAME if c['method'] == OWN else METHODS[ch][c['method']]['name']))
    return out


def standard(channel):
    return [BOUNDS[channel][z][1] for z in ZONES[:-1]]


def in_units(channel, anchor, top):
    if top is None:
        return None
    return round(anchor / top) if channel == 'speed' else round(anchor * top)


def own(channel, anchor, values):
    """The fractions of 4 or 5 limits given in watts, seconds per km or bpm, lowest zone first. With 4, a five-zone set, the
    fifth is where the standard has it by power or pace, and by heart rate there is no zone 6. ValueError: why not."""
    if len(values) not in (4, 5):
        raise ValueError('Give the tops of zones 1 to 5 (or 1 to 4, for five zones)')
    got: list = [round(anchor / v if channel == 'speed' else v / anchor, 4) for v in values]
    if any(b <= a for a, b in zip(got, got[1:])):
        raise ValueError('Each limit must be harder than the one before it' + (' (a faster pace)' if channel == 'speed' else ''))
    if not (0.3 <= got[0] and got[-1] <= 2.5):
        raise ValueError('These limits are too far from your threshold to be right')
    if len(got) == 4:
        got.append(None if channel == 'hr' else round(max(standard(channel)[4], got[3] * 1.08), 4))
    return got


def rows(before, after):
    """[dict(zone, name, before: [lo, hi], after: [lo, hi])] of two tops lists in units."""
    return [dict(zone=z, name=ZONE_NAMES[z], before=_edge(before, i), after=_edge(after, i)) for i, z in enumerate(ZONES)]


def _edge(t, i):
    lo = t[i - 1] if i else None
    if i and lo is None:
        return None   # not used
    return [lo, t[i] if i < len(t) else None]
