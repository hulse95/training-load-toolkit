"""config.json: the only module that reads it. Validated once, at the edge, with every problem reported together.

Keys starting with "_" are comments and are ignored. Unknown keys are kept (older or newer configs still load).
Optional keys get their defaults here, so the rest of the code never has to guess.

load() also reads events.csv (platform/events.py) and adds the merged list as cfg["calendar"]. cfg["events"] and
cfg["markers"] then become views of it (shaded spans and labelled dates), so code written for the old config keys
keeps working, now fed by events.csv as well. cfg["event_links"] is event_activities.csv (event id -> activity uid),
and cfg["event_link_problems"] what was wrong with it (reported, not fatal). cfg["activity_corrections"] is
activity_corrections.csv (ADR 0036), and cfg["activity_correction_problems"] what was wrong with it.
"""
import copy, json, os, re, shutil
from datetime import datetime

from trainingload.platform import activity_corrections, event_links, events as events_mod, files
from trainingload.platform.errors import ConfigError

GROUPS = ('bike', 'run', 'swim', 'low', 'other')
# threshold fields (the same list as domain/thresholds.FIELDS; a test keeps them in step). Paces are min:sec or seconds.
THRESHOLD_FIELDS = ('ftp_w', 'lthr', 'resting_hr', 'run_ftp_w', 'run_lthr', 'run_threshold_pace', 'swim_css')
ESTIMATED = ('ftp_w', 'run_ftp_w', 'resting_hr')   # domain.thresholds.ESTIMATED (platform imports nothing)
PACE_FIELDS = ('run_threshold_pace', 'swim_css')
PACE_EG = {'run_threshold_pace': '4:30', 'swim_css': '1:45'}
# what a dated threshold may be (a person, not a typo): watts, bpm, and paces in seconds (per km, per 100 m)
RANGES = {'ftp_w': (50, 700), 'run_ftp_w': (50, 800), 'lthr': (90, 230), 'run_lthr': (90, 230), 'resting_hr': (25, 120),
          'run_threshold_pace': (120, 720), 'swim_css': (45, 300)}
READINESS_RULES = ('hrv_7d_min_ms', 'rhr_7d_max_bpm', 'rhr_single_day_max_bpm', 'tsb_min', 'sleep_7d_min_score',
                   'sleep_7d_max_shortfall_h')   # domain/readiness.py compares with these; other keys are left alone
DEFAULTS = {
    'thresholds': {}, 'events': [], 'markers': [], 'readiness_rules': {}, 'dashboard_sleep_start': '',
    'tss_from_np': True, 'sport_groups': {}, 'source_priority': [], 'connectors': {},
    'fallback_sources': ['whoop'], 'assistant': {}, 'backup_warn_days': 30,
    'power_curve_windows': [{'name': 'All-time', 'start': '2000-01-01', 'end': None}, {'name': 'Last 28 days', 'days': 28}],
}
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if not k.startswith('_')}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def _pace(field, v):
    """A pace config value: positive seconds, or "m:ss" optionally followed by a unit ("4:30/km")."""
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return v > 0
    return bool(re.match(r'^\s*\d+:[0-5]\d(?:\.\d+)?\s*(?:/\s*\w+)?\s*$', str(v)))


def _real_date(v):
    """A date that exists (2026-02-31 matches the pattern, but no day has it)."""
    try:
        datetime.strptime(v, '%Y-%m-%d')
        return True
    except ValueError:
        return False


def pace_seconds(v):
    """A pace config value in seconds ("4:20", "4:20/km" or 260), or None."""
    if _num(v):
        return float(v)
    m = re.match(r'^\s*(\d+):([0-5]\d(?:\.\d+)?)', str(v))
    return int(m.group(1)) * 60 + float(m.group(2)) if m else None


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(cfg):
    """Returns the list of problems (empty = valid). cfg is the stripped config."""
    p = []

    def date(where, v, optional=False):
        if v in (None, '') and optional:
            return
        if not (isinstance(v, str) and DATE.match(v) and _real_date(v)):
            p.append(f'{where}: expected a date "YYYY-MM-DD", got {v!r}')

    def obj(where, v):
        if not isinstance(v, dict):
            p.append(f'{where}: expected an object')
            return False
        return True

    def in_range(where, field, v):   # believable: an FTP of 0 or -5 is a typo, and would wreck every score after it
        n = pace_seconds(v) if field in PACE_FIELDS else v if _num(v) else None
        lo, hi = RANGES[field]
        if n is not None and not lo <= n <= hi:
            shown = (f'{lo // 60}:{lo % 60:02d} to {hi // 60}:{hi % 60:02d}' if field in PACE_FIELDS else f'{lo} to {hi}')
            p.append(f'{where}: {v} is outside {shown}')

    for key in ('baseline_window', 'goal', 'chart_start'):
        if key not in cfg:
            p.append(f'{key}: required (see scripts/config.example.json)')
    if obj('baseline_window', cfg.get('baseline_window', {})):
        bw = cfg.get('baseline_window', {})
        if 'baseline_window' in cfg:
            if not bw.get('name'):
                p.append('baseline_window.name: required')
            date('baseline_window.start', bw.get('start'))
            date('baseline_window.end', bw.get('end'))
    if obj('goal', cfg.get('goal', {})) and 'goal' in cfg:
        g = cfg['goal']
        if not g.get('name'):
            p.append('goal.name: required')
        if not _num(g.get('ctl')):
            p.append('goal.ctl: required number')
        if g.get('ftp_w') is not None and not _num(g['ftp_w']):
            p.append('goal.ftp_w: expected a number or null')
    if 'chart_start' in cfg:
        date('chart_start', cfg['chart_start'])
    if cfg.get('timezone') not in (None, '') and not _zone_ok(cfg['timezone']):
        p.append(f'timezone: expected a time zone name such as "Europe/London", got {cfg["timezone"]!r}')
    th = cfg.get('thresholds', {})
    if obj('thresholds', th):
        for k in ('lthr', 'resting_hr', 'ftp_override_w', 'run_ftp_w', 'run_lthr'):
            if th.get(k) is not None and not _num(th[k]):
                p.append(f'thresholds.{k}: expected a number or null')
        for k in ('lthr', 'run_lthr'):   # heart-rate TSS scales by LTHR - resting HR: it must be a real range
            if _num(th.get(k)) and _num(th.get('resting_hr')) and th[k] <= th['resting_hr'] + 10:
                p.append(f'thresholds.{k} ({th[k]}) must be well above thresholds.resting_hr ({th["resting_hr"]})')
        for k in PACE_FIELDS:
            if th.get(k) is not None and not _pace(k, th[k]):
                p.append(f'thresholds.{k}: expected a pace like "{PACE_EG[k]}" (min:sec), seconds, or null')
        for k in THRESHOLD_FIELDS:   # the fixed values
            key = 'ftp_override_w' if k == 'ftp_w' else k
            in_range(f'thresholds.{key}', k, th.get(key))
        fh = th.get('ftp_history') or []
        if not isinstance(fh, list):
            p.append('thresholds.ftp_history: expected a list')
            fh = []
        for i, e in enumerate(fh):
            if not isinstance(e, dict):
                p.append(f'thresholds.ftp_history[{i}]: expected {{"from": date, "ftp_w": number}}')
                continue
            date(f'thresholds.ftp_history[{i}].from', e.get('from'))
            if not _num(e.get('ftp_w')):
                p.append(f'thresholds.ftp_history[{i}].ftp_w: expected a number')
            in_range(f'thresholds.ftp_history[{i}].ftp_w', 'ftp_w', e.get('ftp_w'))
        hist = th.get('history') or []
        if not isinstance(hist, list):
            p.append('thresholds.history: expected a list')
            hist = []
        for i, e in enumerate(hist):
            if not isinstance(e, dict):
                p.append(f'thresholds.history[{i}]: expected {{"from": date, "ftp_w"/"lthr"/...: value}}')
                continue
            date(f'thresholds.history[{i}].from', e.get('from'))
            vals = [k for k in THRESHOLD_FIELDS if k in e]
            if not vals:
                p.append(f'thresholds.history[{i}]: needs at least one of {", ".join(THRESHOLD_FIELDS)}')
            p.extend(f'thresholds.history[{i}].{k}: expected a number' for k in vals if k not in PACE_FIELDS and not _num(e[k]))
            p.extend(f'thresholds.history[{i}].{k}: expected a pace like "{PACE_EG[k]}"' for k in vals
                     if k in PACE_FIELDS and not _pace(k, e[k]))
            for k in vals:
                in_range(f'thresholds.history[{i}].{k}', k, e[k])
            rest = e.get('resting_hr') if _num(e.get('resting_hr')) else th.get('resting_hr')
            for k in ('lthr', 'run_lthr'):   # as above: heart-rate TSS needs LTHR well above resting HR
                if _num(e.get(k)) and _num(rest) and e[k] <= rest + 10:
                    p.append(f'thresholds.history[{i}].{k} ({e[k]}) must be well above resting HR ({rest})')
        est = th.get('estimate') or []
        if not (isinstance(est, list) and all(x in ESTIMATED for x in est)):
            p.append('thresholds.estimate: expected a list of ' + ', '.join(f'"{x}"' for x in ESTIMATED))
        cmp_ = th.get('compare') or []
        if not (isinstance(cmp_, list) and all(x in ESTIMATED for x in cmp_)):
            p.append('thresholds.compare: expected a list of ' + ', '.join(f'"{x}"' for x in ESTIMATED))
        elif isinstance(est, list) and set(est) & set(cmp_):
            p.append(f'thresholds.compare: {sorted(set(est) & set(cmp_))} also in thresholds.estimate; '
                     'list a field in one: estimate (used) or compare (shown beside the source only)')
        win = th.get('estimate_window_days') or {}
        if not (isinstance(win, dict) and all(k in ('ftp_w', 'run_ftp_w') and isinstance(v, int)
                                              and not isinstance(v, bool) and 14 <= v <= 730 for k, v in win.items())):
            p.append('thresholds.estimate_window_days: expected {"ftp_w"/"run_ftp_w": days, 14 to 730}')
        how = th.get('estimate_method') or {}
        if not (isinstance(how, dict) and all(k in ('ftp_w', 'run_ftp_w') and v in ('riegel', 'cp', '20min') for k, v in how.items())):
            p.append('thresholds.estimate_method: expected {"ftp_w"/"run_ftp_w": "riegel", "cp" or "20min"}')
    def items(key):   # a list of objects; anything else is reported, not crashed on
        v = cfg.get(key)
        if not isinstance(v, list):
            p.append(f'{key}: expected a list')
            return []
        bad = [i for i, x in enumerate(v) if not isinstance(x, dict)]
        p.extend(f'{key}[{i}]: expected an object' for i in bad)
        return [(i, x) for i, x in enumerate(v) if isinstance(x, dict)]

    for i, e in items('events'):
        date(f'events[{i}].start', e.get('start'))
        date(f'events[{i}].end', e.get('end'))
        if e.get('kind') not in ('block', 'medical'):
            p.append(f'events[{i}].kind: "block" or "medical", got {e.get("kind")!r}')
    for i, m in items('markers'):
        date(f'markers[{i}].date', m.get('date'))
        if not m.get('name'):
            p.append(f'markers[{i}].name: required')
    for i, w in items('power_curve_windows'):
        if not w.get('name'):
            p.append(f'power_curve_windows[{i}].name: required')
        if 'days' in w:
            if not (isinstance(w['days'], int) and w['days'] > 0):
                p.append(f'power_curve_windows[{i}].days: expected a positive whole number')
        else:
            date(f'power_curve_windows[{i}].start', w.get('start'))
            date(f'power_curve_windows[{i}].end', w.get('end'), optional=True)
    if not isinstance(cfg.get('tss_from_np'), bool):
        p.append('tss_from_np: expected true or false')
    sg = cfg.get('sport_groups')
    if obj('sport_groups', sg):
        bad = {k: v for k, v in sg.items() if v not in GROUPS}
        if bad:
            p.append(f'sport_groups: groups must be one of {list(GROUPS)}, got {bad}')
    sp = cfg.get('source_priority')
    if not (isinstance(sp, list) or (isinstance(sp, dict) and all(isinstance(v, list) for v in sp.values()))):
        p.append('source_priority: expected a list of source keys, or {"default": [...], "<dataset>": [...]}')
    fb = cfg.get('fallback_sources')
    if not (isinstance(fb, list) and all(isinstance(k, str) for k in fb)):
        p.append('fallback_sources: expected a list of source keys, e.g. ["whoop"] (or [] for none)')
    rules = cfg.get('readiness_rules')
    if obj('readiness_rules', rules):
        p.extend(f'readiness_rules.{k}: expected a number, got {rules[k]!r} (leave it out for no rule)'
                 for k in READINESS_RULES if k in rules and not _num(rules[k]))
    if cfg.get('dashboard_sleep_start'):
        date('dashboard_sleep_start', cfg['dashboard_sleep_start'])
    con = cfg.get('connectors')
    if obj('connectors', con):   # which connectors exist is checked by the CLI; here only the shape
        r = con.get('refresh')
        if r is not None and not (isinstance(r, list) and all(isinstance(k, str) for k in r)):
            p.append('connectors.refresh: expected a list of connector keys, e.g. ["inbox", "garmin"]')
        for k, v in con.items():
            if k != 'refresh' and not isinstance(v, dict):
                p.append(f'connectors.{k}: expected an object of settings')
    ai = cfg.get('assistant')   # ADR 0042
    if obj('assistant', ai) and not isinstance(ai.get('may_apply', False), bool):
        p.append('assistant.may_apply: expected true or false')
    bd = cfg.get('backup_warn_days')   # ADR 0044
    if not (isinstance(bd, int) and not isinstance(bd, bool) and bd >= 0):
        p.append('backup_warn_days: expected a whole number of days (0 = never warn)')
    st = cfg.get('strength')   # ADR 0035: maxes, as kg per exercise from a date; which exercises: plan/strength.py
    if st is not None and obj('strength', st):
        sh = st.get('history') or []
        if not isinstance(sh, list):
            p.append('strength.history: expected a list')
            sh = []
        for i, e in enumerate(sh):
            if not isinstance(e, dict):
                p.append(f'strength.history[{i}]: expected {{"from": date, "<exercise>": kg}}')
                continue
            date(f'strength.history[{i}].from', e.get('from'))
            for k, v in e.items():
                if k != 'from' and not (_num(v) and 0 < v <= 500):
                    p.append(f'strength.history[{i}].{k}: expected kg, more than 0 and at most 500, got {v!r}')
    return p


def _zone_ok(name):
    if not isinstance(name, str) or not name.strip():
        return False
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(name)
        return True
    except (ValueError, KeyError, OSError, ImportError):   # unknown name, or no time zone data on this system
        return False


def timezone(paths):
    """config.json -> timezone if it is set and valid, else None (this computer's own zone). Never raises: a bad value
    is reported by load_config, and the clock falls back meanwhile."""
    try:
        raw_cfg = files.read_json(paths.config_file)
    except (OSError, ValueError):
        return None
    name = raw_cfg.get('timezone') if isinstance(raw_cfg, dict) else None
    return name if name and _zone_ok(name) else None


def load_config(paths):
    """config.json alone, validated, with defaults filled. Raises ConfigError listing every problem."""
    if not os.path.exists(paths.config_file):
        raise ConfigError('No scripts/config.json. Copy scripts/config.example.json to scripts/config.json and edit it '
                          '(see RUNBOOK.md).')
    try:
        raw = files.read_json(paths.config_file)
    except ValueError as e:
        raise ConfigError(f'scripts/config.json is not valid JSON: {e}')
    if not isinstance(raw, dict):
        raise ConfigError('scripts/config.json must be a JSON object (see scripts/config.example.json).')
    cfg = {**DEFAULTS, **_strip(raw)}
    problems = validate(cfg)
    if problems:
        raise ConfigError(f'scripts/config.json has {len(problems)} problem(s):', problems)
    return cfg


def load(paths):
    """The validated config with defaults filled, and its events (cfg["calendar"]). Raises ConfigError listing every
    problem in config.json, or else in events.csv."""
    cfg = load_config(paths)
    calendar = events_mod.load(paths, cfg)
    corrections, problems = activity_corrections.read(paths)
    return {**with_calendar(cfg, calendar, *event_links.load_links(paths, calendar)),
            'activity_corrections': corrections, 'activity_correction_problems': problems}


def with_calendar(cfg, calendar, links=(), link_problems=()):
    """cfg with its events: the full list, the old keys' views of it, and the event-activity links."""
    return {**cfg, 'calendar': calendar, 'legacy_events': events_mod.from_config(cfg),
            'events': events_mod.spans(calendar), 'markers': events_mod.markers(calendar),
            'event_links': list(links), 'event_link_problems': list(link_problems)}


def load_optional(paths):
    """The config if present and valid, else {} (for display-only uses such as status output)."""
    try:
        return load(paths)
    except ConfigError:
        pass
    try:   # a problem in events.csv shouldn't hide the rest of the config (tl status reports it separately)
        cfg = load_config(paths)
        return with_calendar(cfg, events_mod.from_config(cfg))
    except ConfigError:
        return {}


def assistant_may_apply(paths):
    """Whether an AI assistant may write a change itself (ADR 0042): only if config.json says so, and says it validly."""
    return (load_optional(paths).get('assistant') or {}).get('may_apply') is True


def backup_warn_days(paths):
    """tl status warns when the last tl data backup is this many days old (0: never)."""
    return load_optional(paths).get('backup_warn_days', DEFAULTS['backup_warn_days'])


def raw_text_sha256(paths):
    return files.sha256(paths.config_file)


def snapshot(paths, dest):
    """Copy the config file as-is into a run folder (provenance)."""
    shutil.copy2(paths.config_file, dest)


def file_path(paths):
    """Where config.json lives (for backup); only this module reads it."""
    return paths.config_file


# ---------------------------------------------------------------- writing (tl thresholds set; ADR 0028)
def raw(paths):
    """config.json as written, comments included (for an edit)."""
    try:
        cfg = files.read_json(paths.config_file)
    except ValueError as e:
        raise ConfigError(f'scripts/config.json is not valid JSON: {e}')
    if not isinstance(cfg, dict):
        raise ConfigError('scripts/config.json must be a JSON object (see scripts/config.example.json).')
    return cfg


def strength_history(paths):
    """The athlete's strength maxes (ADR 0035): config.json -> strength.history, [{"from": "YYYY-MM-DD",
    "<exercise>": kg, ...}] ([] without them or a config)."""
    try:
        cfg = raw(paths) if os.path.exists(paths.config_file) else {}
    except ConfigError:
        return []
    hist = (cfg.get('strength') or {}).get('history') if isinstance(cfg.get('strength'), dict) else None
    return [e for e in hist if isinstance(e, dict)] if isinstance(hist, list) else []


def prepare_strength(paths, start, values):
    """The config with strength.history holding `values` ({exercise: kg, or None to remove}) from `start`, as
    prepare_threshold does for thresholds. Returns (new raw config, entry before, entry after, problems)."""
    new = copy.deepcopy(raw(paths))
    st = new.setdefault('strength', {})
    if not isinstance(st, dict):
        return new, None, None, ['strength: expected an object']
    hist = st.setdefault('history', [])
    if not isinstance(hist, list):
        return new, None, None, ['strength.history: expected a list']
    entry = next((e for e in hist if isinstance(e, dict) and e.get('from') == start), None)
    before = dict(entry) if entry else None
    if entry is None:
        entry = {'from': start}
        hist.append(entry)
        hist.sort(key=lambda e: str(e.get('from') if isinstance(e, dict) else ''))
    for k, v in values.items():
        if v is None:
            entry.pop(k, None)
        else:
            entry[k] = v
    if len(entry) == 1:
        hist.remove(entry)
    problems = validate({**DEFAULTS, **_strip(new)})
    return new, before, (dict(entry) if len(entry) > 1 else None), problems


def prepare_threshold(paths, start, values):
    """The config with thresholds.history holding `values` from `start` (a date): an entry already dated `start` is
    updated (a value of None removes that field), else one is added in date order. Returns (new raw config, entry
    before, entry after, problems). Writes nothing."""
    new = copy.deepcopy(raw(paths))
    th = new.setdefault('thresholds', {})
    if not isinstance(th, dict):
        return new, None, None, ['thresholds: expected an object']
    hist = th.setdefault('history', [])
    if not isinstance(hist, list):
        return new, None, None, ['thresholds.history: expected a list']
    bad = [k for k in values if k not in THRESHOLD_FIELDS]
    if bad:
        return new, None, None, [f"{', '.join(bad)}: not a threshold field ({', '.join(THRESHOLD_FIELDS)})"]
    entry = next((e for e in hist if isinstance(e, dict) and e.get('from') == start), None)
    before = dict(entry) if entry else None
    if entry is None:
        entry = {'from': start}
        hist.append(entry)
        hist.sort(key=lambda e: str(e.get('from') if isinstance(e, dict) else ''))
    for k, v in values.items():
        if v is None:
            entry.pop(k, None)
        else:
            entry[k] = v
    if len(entry) == 1:   # nothing left but the date
        hist.remove(entry)
    problems = validate({**DEFAULTS, **_strip(new)})
    return new, before, (dict(entry) if len(entry) > 1 else None), problems


def write_raw(paths, cfg):
    """Write config.json (keeping the previous file as config.json.bak). Layout: objects one key a line, short lists
    and objects on one line, as the example config is written."""
    if os.path.exists(paths.config_file):
        shutil.copy2(paths.config_file, paths.config_file + '.bak')
    files.write_text(paths.config_file, _dump(cfg) + '\n')


def _dump(v, indent=0, width=110):
    one = json.dumps(v, ensure_ascii=False)
    if not isinstance(v, (dict, list)) or not v or (len(one) + indent <= width and (isinstance(v, list) or indent > 0)
                                                    and not any(isinstance(x, (dict, list)) and x and len(json.dumps(x)) > 60
                                                                for x in (v.values() if isinstance(v, dict) else v))):
        return one
    pad = ' ' * (indent + 2)
    if isinstance(v, dict):
        items = [f'{pad}{json.dumps(k, ensure_ascii=False)}: {_dump(x, indent + 2, width)}' for k, x in v.items()]
        return '{\n' + ',\n'.join(items) + '\n' + ' ' * indent + '}'
    return '[\n' + ',\n'.join(pad + _dump(x, indent + 2, width) for x in v) + '\n' + ' ' * indent + ']'
