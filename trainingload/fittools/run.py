"""The FIT tools' one module that touches the disk: it reads the file the athlete named and, for an edit, writes a
new file beside it (never over it, platform.files.write_new). Everything else here is pure."""
import os

from trainingload.fittools import codec, info, tools, validate
from trainingload.fittools.formats import csv as csv_format, gpx, tcx
from trainingload.platform import files, unpack
from trainingload.platform.errors import DataError
from trainingload.platform.fit import FitError


def load(path):
    """The bytes of a .fit file (or .fit.gz), within the size any activity file is allowed (platform.unpack)."""
    if not os.path.isfile(path):
        raise DataError(f'No file at {path}.', code='not_found')
    size = os.path.getsize(path)
    if size > unpack.MAX_FILE:
        raise DataError(f'{os.path.basename(path)} is {size >> 20} MB, more than any activity file '
                        f'({unpack.MAX_FILE >> 20} MB).')
    with open(path, 'rb') as fh:
        data = fh.read()
    if path.lower().endswith('.gz'):
        data = unpack.gunzip(data, os.path.basename(path))
    return data


def read(path):
    """(FitFile, its size in bytes). A file that isn't FIT at all is a DataError."""
    data = load(path)
    try:
        return codec.decode(data), len(data)
    except FitError as e:
        raise DataError(f'{os.path.basename(path)}: {e}.') from e


def inspect(path):
    f, size = read(path)
    return dict(file=path, **info.summary(f, size))


def check(path):
    f, _ = read(path)
    found = validate.check(f)
    return dict(file=path, valid=not validate.errors(found), findings=found)


def output_path(path, tool, output=None):
    """Where an edit goes: output, or <name>.<tool>.fit beside the file. Never the file itself."""
    out = output or _beside(path, tool)
    if os.path.exists(out) and os.path.samefile(out, path):
        raise DataError('The output would replace the file itself: the tools always write a new file.')
    if os.path.exists(out):
        raise DataError(f'{out} already exists: give another name with -o.')
    if not os.path.isdir(os.path.dirname(os.path.abspath(out))):
        raise DataError(f'There is no folder {os.path.dirname(os.path.abspath(out))} to write {os.path.basename(out)} in.')
    return out


def _beside(path, tool):
    return f'{_stem(path)}.{tool}.fit'


def _stem(path):
    """path without .fit or .fit.gz: the start of every name written beside it."""
    for ext in ('.fit.gz', '.FIT.gz', '.fit', '.FIT'):
        if path.endswith(ext):
            return path[:-len(ext)]
    return path


def edit_file(path, tool, options, output=None, apply=False, others=()):
    """Preview (apply False) or write an edit: {file, output, applied, changes, warnings, before, after}. others:
    the paths join and merge take as well. The new file is checked before it is written: one the edit made worse
    than the original (or than any of them) is refused."""
    f, _ = read(path)
    more = [read(o)[0] for o in others]
    result = tools.apply(f, tool, options, more)
    data = codec.encode(result.file)
    again = codec.decode(data)
    had = {x['code'] for g in (f, *more) for x in validate.errors(validate.check(g))}
    new_errors = {x['code'] for x in validate.errors(validate.check(again))} - had
    if new_errors:
        raise DataError(f"The edited file would have problems the original hasn't ({', '.join(sorted(new_errors))}): "
                        'nothing written.')
    out = output_path(path, tool, output)
    if apply:
        files.write_new(out, data)
    return dict(file=path, output=out, applied=bool(apply), changes=result.changes, warnings=result.warnings,
                before=info.brief(f), after=info.brief(again), bytes=len(data),
                **(dict(others=list(others)) if others else {}))


FORMATS = dict(tcx=tcx.write, gpx=gpx.write, csv=csv_format.write)
TRACK_WARNING = ('It has your GPS track: anyone you give it to can see where you went, and where the ride started '
                 'and ended. tl fit strip --what gps first takes it out.')


def convert_file(path, to, output=None, apply=False):
    """Preview (apply False) or write the file as another format: {file, output, applied, format, points, laps,
    track, warnings, bytes}. Beside it as <name>.<format>, or output; never over a file."""
    if to not in FORMATS:
        raise DataError(f"Convert to {', '.join(FORMATS)}: not {to!r}.")
    f, _ = read(path)
    if validate.errors(validate.check(f)):
        found = ', '.join(sorted({x['code'] for x in validate.errors(validate.check(f))}))
        raise DataError(f'The file has problems ({found}): tl fit repair first, then convert what it writes.')
    data, meta = FORMATS[to](f)
    out = output or f'{_stem(path)}.{to}'
    if os.path.exists(out):
        raise DataError(f'{out} already exists: give another name with -o.')
    if not os.path.isdir(os.path.dirname(os.path.abspath(out))):
        raise DataError(f'There is no folder {os.path.dirname(os.path.abspath(out))} to write {os.path.basename(out)} in.')
    if apply:
        files.write_new(out, data)
    warnings = [TRACK_WARNING] if meta.pop('track') else []
    if meta.get('left_out'):
        warnings.append(f"{meta['left_out']:,} record(s) without a position are left out: GPX can't hold them.")
    return dict(file=path, output=out, applied=bool(apply), **meta, warnings=warnings, bytes=len(data))
