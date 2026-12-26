"""config.json: the only module that reads it. Validated once, at the edge, with every problem reported together.

Keys starting with "_" are comments and are ignored. Unknown keys are kept (older or newer configs still load).
Optional keys get their defaults here, so the rest of the code never has to guess.

load() also reads events.csv (athlete/events.py) and adds the merged list as cfg["calendar"]. cfg["events"] and
cfg["markers"] then become views of it (shaded spans and labelled dates), so code written for the old config keys
keeps working, now fed by events.csv as well. cfg["event_links"] is event_activities.csv (event id -> activity uid),
and cfg["event_link_problems"] what was wrong with it (reported, not fatal). cfg["activity_corrections"] is
activity_corrections.csv (ADR 0036), and cfg["activity_correction_problems"] what was wrong with it.
"""
import copy, json, os

from trainingload.athlete import activity_corrections, config_checks, event_links, events as events_mod
from trainingload.platform import files
from trainingload.platform.errors import ConfigError

DEFAULTS = {
    'thresholds': {}, 'events': [], 'markers': [], 'readiness_rules': {}, 'dashboard_sleep_start': '',
    'tss_from_np': True, 'sport_groups': {}, 'source_priority': [], 'connectors': {},
    'fallback_sources': ['whoop'], 'assistant': {}, 'backup_warn_days': 30,
    'power_curve_windows': [{'name': 'All-time', 'start': '2000-01-01', 'end': None}, {'name': 'Last 28 days', 'days': 28}],
}


def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if not k.startswith('_')}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def load_config(paths):
    """config.json alone, validated, with defaults filled. Raises ConfigError listing every problem."""
    if not os.path.exists(paths.config_file):
        raise ConfigError(f'No config.json yet: run tl setup, or copy examples/config.example.json to {paths.config_file} and edit it '
                          '(see docs/RUNBOOK.md).')
    try:
        raw = files.read_json(paths.config_file)
    except ValueError as e:
        raise ConfigError(f'config.json is not valid JSON: {e}')
    if not isinstance(raw, dict):
        raise ConfigError('config.json must be a JSON object (see examples/config.example.json).')
    cfg = {**DEFAULTS, **_strip(raw)}
    problems = config_checks.validate(cfg)
    if problems:
        raise ConfigError(f'config.json has {len(problems)} problem(s):', problems)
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


def assistant_may_read_documents(paths):
    """Whether an AI assistant may open the files in documents/ (ADR 0049): as strict as assistant_may_apply."""
    return (load_optional(paths).get('assistant') or {}).get('read_documents') is True


def backup_warn_days(paths):
    """tl status warns when the last tl data backup is this many days old (0: never)."""
    return load_optional(paths).get('backup_warn_days', DEFAULTS['backup_warn_days'])


def raw_text_sha256(paths):
    return files.sha256(paths.config_file)


def snapshot(paths, dest):
    """Copy the config file as-is into a run folder (provenance)."""
    files.copy(paths.config_file, dest)


def file_path(paths):
    """Where config.json lives (for backup); only this module reads it."""
    return paths.config_file


def exists(paths):
    return os.path.exists(paths.config_file)


def unused_file(paths):
    """The scripts/config.json that a config.json beside it replaces, or None: an edit there would do nothing."""
    old = paths.config_file_before
    return old if paths.config_file != old and os.path.exists(old) else None


# ---------------------------------------------------------------- writing (tl thresholds set; ADR 0028)
def raw(paths):
    """config.json as written, comments included (for an edit)."""
    try:
        cfg = files.read_json(paths.config_file)
    except ValueError as e:
        raise ConfigError(f'config.json is not valid JSON: {e}')
    if not isinstance(cfg, dict):
        raise ConfigError('config.json must be a JSON object (see examples/config.example.json).')
    return cfg


def threshold_history(paths):
    """The dated thresholds the athlete wrote (thresholds.history), or [] without them or a readable config."""
    try:
        hist = (raw(paths).get('thresholds') or {}).get('history')
    except (OSError, ConfigError, AttributeError):
        return []
    return hist if isinstance(hist, list) else []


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
    problems = config_checks.validate({**DEFAULTS, **_strip(new)})
    return new, before, (dict(entry) if len(entry) > 1 else None), problems


def prepare_threshold(paths, start, values, temporary=False):
    """The config with thresholds.history holding `values` from `start` (a date): an entry already dated `start` is
    updated (a value of None removes that field), else one is added in date order. Returns (new raw config, entry
    before, entry after, problems). temporary: they stand in until a test (the entry's "temporary" names them,
    ADR 0099). Writes nothing."""
    new = copy.deepcopy(raw(paths))
    th = new.setdefault('thresholds', {})
    if not isinstance(th, dict):
        return new, None, None, ['thresholds: expected an object']
    hist = th.setdefault('history', [])
    if not isinstance(hist, list):
        return new, None, None, ['thresholds.history: expected a list']
    bad = [k for k in values if k not in config_checks.THRESHOLD_FIELDS]
    if bad:
        return new, None, None, [f"{', '.join(bad)}: not a threshold field ({', '.join(config_checks.THRESHOLD_FIELDS)})"]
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
    kept = entry.pop('temporary', None)
    names = [k for k in (kept if isinstance(kept, list) else []) if k in entry and k not in values]
    names += [k for k, v in values.items() if temporary and v is not None]
    if names:
        entry['temporary'] = names
    if len(entry) == 1:   # nothing left but the date
        hist.remove(entry)
    problems = config_checks.validate({**DEFAULTS, **_strip(new)})
    return new, before, (dict(entry) if len(entry) > 1 else None), problems


def temporary_since(cfg):
    """{field: the day its latest temporary value starts} (thresholds.history, ADR 0099)."""
    out: dict = {}
    for e in cfg['thresholds'].get('history') or []:
        for f in e.get('temporary') or []:
            out[f] = max(out.get(f, ''), e['from'])
    return out


def with_thresholds(cfg, new):
    """A loaded config (load()) with the thresholds of a raw one not written yet, to see what they would do."""
    return {**cfg, 'thresholds': _strip(new).get('thresholds') or {}}


def problems_of(new):
    """What config_checks finds wrong with a raw config about to be written (comments stripped, defaults filled)."""
    return config_checks.validate({**DEFAULTS, **_strip(new)})


def write_raw(paths, cfg):
    """Write config.json (keeping the previous file as config.json.bak). Layout: objects one key a line, short lists
    and objects on one line, as the example config is written."""
    if os.path.exists(paths.config_file):
        files.copy(paths.config_file, paths.config_file + '.bak')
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
