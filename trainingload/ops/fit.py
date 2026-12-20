"""The FIT tools on files the athlete puts in fit/ in the data folder (ADR 0051, phase 4), by name, for a front-end
that can't hand over a file itself: an assistant proposes an edit, and the athlete approves it like any other change
(tl changes apply, or the tl serve dashboard). Approved, the new file is written beside the original in fit/, never
over a file; nothing else in the data folder changes, and nothing is ingested (tl ingest does that).

A name comes from a model, so it can be anything: only a .fit or .fit.gz file that really is inside fit/ is opened,
never a hidden one or a link (platform.files.inside). What comes back has no coordinates and no serial numbers.

A preview names the files' contents (a short hash of each) in its changes, so a change approved later writes only if
the files are still the ones previewed."""
import hashlib, os
from datetime import date

from trainingload.fittools import service, tools
from trainingload.ops import changes, result
from trainingload.platform import files, unpack
from trainingload.platform.errors import DataError

EXTENSIONS = ('.fit', '.fit.gz')
# for a front-end's form or tool schema: each tool, what it does and the options it takes; the formats
TOOLS = {k: (what, sorted(o for o in takes if o != 'others')) for k, (what, takes) in tools.TOOLS.items()}
TAKES_FILES = sorted(tools.TAKES_FILES)
FORMATS = list(service.FORMATS)
MAX_LIST = 200
MAX_OTHERS = 7
MAX_COMPARE = 4


def _path(paths, name, what='file'):
    p = files.inside(paths.fit_files, name)
    if p is None or not name.lower().endswith(EXTENSIONS) or os.path.islink(p) or not os.path.isfile(p):
        raise DataError(f'No FIT {what} {name!r} in fit/: list_fit_files gives the names. The athlete puts files in the '
                        'fit folder of their data folder.', code='not_found')
    return p


def _read(paths, name):
    p = _path(paths, name)
    if os.path.getsize(p) > unpack.MAX_FILE:
        raise DataError(f'{name} is over {unpack.MAX_FILE >> 20} MB, more than any activity file.')
    data = files.read_bytes(p)
    return data, os.path.basename(p)


def _hash(data):
    return hashlib.sha256(data).hexdigest()[:16]


def listing(paths):
    """{files: [{name, kb, modified}], more}: the FIT files in fit/ and its sub-folders."""
    top = os.path.realpath(paths.fit_files)
    out = []
    for here, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not os.path.islink(os.path.join(here, d)))
        for n in sorted(names):
            p = os.path.join(here, n)
            if n.startswith('.') or os.path.islink(p) or not n.lower().endswith(EXTENSIONS):
                continue
            st = os.stat(p)
            out.append(dict(name=os.path.relpath(p, top).replace(os.sep, '/'), kb=round(st.st_size / 1000, 1),
                            modified=date.fromtimestamp(st.st_mtime).isoformat()))
    out.sort(key=lambda x: x['name'])
    res = dict(files=out[:MAX_LIST], more=max(0, len(out) - MAX_LIST))
    return res if out else dict(res, note='No FIT files yet. The athlete makes a folder called fit in their data folder '
                                          '(the folder with config.json) and puts .fit or .fit.gz files in it.')


def info(paths, name):
    """What the file holds (devices, sessions, laps, the data its records have) and what is wrong with it."""
    data, base = _read(paths, name)
    return dict(file=name, **service.inspect(data, base))


def _beside(paths, name, new_base):
    """new_base beside name in fit/: its name there, and its path. Refused if a file is there already."""
    rel = '/'.join([*name.replace('\\', '/').split('/')[:-1], new_base])
    out = os.path.join(paths.fit_files, *rel.split('/'))
    if os.path.exists(out):
        raise DataError(f'{rel} is in fit/ already: the athlete renames or moves it first. The FIT tools never '
                        'write over a file.')
    return rel, out


def _write(out, data, apply):
    if apply:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        files.write_new(out, data)


def compare(paths, names, begin_s=None, end_s=None):
    """Two to four files of one ride from different devices, compared (ADR 0055): reads only. The chart's series
    are left out (tl fit compare --report draws them); the rest is as tl fit compare --json gives it."""
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names) or not 2 <= len(names) <= MAX_COMPARE:
        raise DataError(f'Compare takes 2 to {MAX_COMPARE} files from list_fit_files, the reference first.')
    r = service.compare([_read(paths, n) for n in names], None, begin_s, end_s)
    return dict(ok=True, **{k: v for k, v in r.items() if k != 'chart'})


@changes
def edit(paths, name, tool, options, others=(), apply=False):
    """Preview (or, with apply, write) tool on name: options as a form gives them (tools.options), others the names
    of the files join and merge take as well."""
    if len(others) > MAX_OTHERS:
        raise DataError(f'At most {MAX_OTHERS} files besides the first.')
    if others and tool not in tools.TAKES_FILES:
        raise DataError(f'{tool} works on one file; only {" and ".join(sorted(tools.TAKES_FILES))} take others.')
    data, base = _read(paths, name)
    more = [_read(paths, o) for o in others]
    r, new = service.edit(data, base, tool, tools.options(tool, options), more)
    rel, out = _beside(paths, name, service.edited_name(base, tool))
    _write(out, new, apply)
    read = [dict(file=n, sha256=_hash(d)) for n, d in zip((name, *others), (data, *(d for d, _ in more)))]
    return result('fit.edit', f"{'Wrote' if apply else 'Write'} {rel} ({tool} of {name}"
                  + (f" with {', '.join(others)}" if others else '') + f"): {'; '.join(r['changes']) or 'no change'}.",
                  changes=[dict(read=read, wrote=rel, tool=tool, options=options, edits=r['changes'])],
                  warnings=r['warnings'], applied=apply, written=[out] if apply else [], follow_up=[],
                  before=r['before'], after=r['after'], bytes=r['bytes'])


@changes
def convert(paths, name, to, apply=False):
    """Preview (or, with apply, write) name as TCX, GPX or CSV beside it in fit/."""
    data, base = _read(paths, name)
    r, new = service.convert(data, base, to)
    rel, out = _beside(paths, name, service.converted_name(base, to))
    _write(out, new, apply)
    meta = {k: v for k, v in r.items() if k not in ('warnings', 'bytes')}
    return result('fit.convert', f"{'Wrote' if apply else 'Write'} {rel} ({name} as {to.upper()}: "
                  f"{r['points']:,} point(s)" + (f", {r['laps']} lap(s)" if r.get('laps') else '') + ').',
                  changes=[dict(read=[dict(file=name, sha256=_hash(data))], wrote=rel, **meta)],
                  warnings=r['warnings'], applied=apply, written=[out] if apply else [], follow_up=[],
                  bytes=r['bytes'])
