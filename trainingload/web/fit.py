"""The FIT tools under tl serve (ADR 0051, phase 4): the page sends a file the athlete picked, as base64 in JSON, and
gets back what the tool found or would do; on save, the new file too, which the browser downloads. Nothing is
written here, and nothing in the data folder changes: a file goes into the toolkit only through tl ingest.

  POST /api/fit/tools    {}                                            the tools and their choices, for the form
  POST /api/fit/info     {files: [{name, data}]}                       what the file holds, and what is wrong with it
  POST /api/fit/edit     {files, tool, options: {...}, apply}          a preview; with apply, the new file as well
  POST /api/fit/convert  {files, format, apply}                        the same, as TCX, GPX or CSV
  POST /api/fit/compare  {files, align: {name: s}, begin, end}         2 to 4 devices' recordings of one ride (ADR 0055)

files: the file first, then any join or merge takes. A reply's result has name (what to save it as) and, with apply,
data (base64)."""
import base64, binascii, os

from trainingload.fittools import compare, profile as P, service, tools
from trainingload.fittools.edits import combine, shift, strip
from trainingload.platform.errors import DataError

MAX_FILE = 32 << 20      # one file from the page; a bigger one is for tl fit, which reads it from the disk
MAX_FILES = 8            # join: the file and seven more
MAX_BODY = 72 << 20      # base64 makes 3 bytes 4; with room for the rest of the JSON
OPS = ('fit/tools', 'fit/info', 'fit/edit', 'fit/convert', 'fit/compare')


def taken(q):
    """[(bytes, name)] of the files the page sent."""
    given = q.get('files')
    if not isinstance(given, list) or not given:
        raise DataError('Choose a file first.')
    if len(given) > MAX_FILES:
        raise DataError(f'At most {MAX_FILES} files at once.')
    out = []
    for x in given:
        if not isinstance(x, dict) or not isinstance(x.get('data'), str):
            raise DataError('Each file is {name, data}, its data in base64.', code='invalid_data')
        name = os.path.basename(str(x.get('name') or 'activity.fit').replace('\\', '/'))[:120] or 'activity.fit'
        try:
            data = base64.b64decode(x['data'], validate=True)
        except (binascii.Error, ValueError):
            raise DataError(f'{name}: not base64.', code='invalid_data') from None
        if len(data) > MAX_FILE:
            raise DataError(f'{name} is {len(data) >> 20} MB: the dashboard takes files up to {MAX_FILE >> 20} MB. '
                            f'tl fit in a terminal takes larger ones.')
        out.append((data, name))
    return out


def _done(r, data, name, apply):
    r = dict(r, name=name, applied=bool(apply))
    if apply:
        r['data'] = base64.b64encode(data).decode('ascii')
    return r


def _seconds(v, what):
    if v in (None, ''):
        return None
    try:
        return shift.seconds(str(v).strip().lstrip('+'))
    except DataError:
        raise DataError(f'{what}: a time after the start, like +10m or 1h5m.', code='invalid_data') from None


def _compare(files, q):
    align = q.get('align') or {}
    if not isinstance(align, dict):
        raise DataError('align is {file name: seconds}.', code='invalid_data')
    offsets = {str(k): _seconds(v, f'The offset of {k}') for k, v in align.items() if v not in (None, '')}
    return service.compare(files, offsets, _seconds(q.get('begin'), 'From'), _seconds(q.get('end'), 'To'))


def catalogue():
    return dict(tools={k: v[0] for k, v in tools.TOOLS.items()}, takes_files=sorted(tools.TAKES_FILES),
                sports=sorted(P.SPORTS), strip=list(strip.WHAT), take=list(combine.TAKE), formats=list(service.FORMATS),
                max_file=MAX_FILE, max_files=MAX_FILES, compare_max=compare.MAX_FILES)


def run(name, q):
    """The result of one request (a DataError for one the tools refuse)."""
    if name == 'fit/tools':
        return catalogue()
    files = taken(q)
    (data, fname), others = files[0], files[1:]
    apply = q.get('apply', False)
    if not isinstance(apply, bool):
        raise DataError('apply is true or false.', code='invalid_data')
    if name == 'fit/info':
        return dict(name=fname, **service.inspect(data, fname))
    if name == 'fit/compare':
        return _compare(files, q)
    if name == 'fit/convert':
        if others:
            raise DataError('Convert takes one file.')
        to = str(q.get('format') or '')
        r, out = service.convert(data, fname, to)
        return _done(r, out, service.converted_name(fname, to), apply)
    tool = str(q.get('tool') or '')
    opts = q.get('options') or {}
    if not isinstance(opts, dict):
        raise DataError('options is an object.', code='invalid_data')
    if others and tool not in tools.TAKES_FILES:
        raise DataError(f'{tool} works on one file.')
    r, out = service.edit(data, fname, tool, tools.options(tool, opts), others)
    return _done(r, out, service.edited_name(fname, tool), apply)
