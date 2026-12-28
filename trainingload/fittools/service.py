"""The FIT tools on bytes, for any front-end: tl fit (through run.py, which reads and writes the files) and the tl
serve dashboard, where the browser sends a file and saves what comes back. Nothing here touches the disk. Pure.

Each call takes a file's bytes and its name (for messages, and .gz). An edit or a conversion returns (result, the new
bytes): the result says what changed and is the same whichever front-end asked."""
from trainingload.fittools import codec, compare as compare_mod, from_gpx, info, tools, validate
from trainingload.fittools.formats import csv as csv_format, gpx, tcx
from trainingload.platform import unpack
from trainingload.platform.errors import DataError
from trainingload.platform.fit import FitError

FORMATS = dict(tcx=tcx.write, gpx=gpx.write, csv=csv_format.write)
TRACK_WARNING = ('It has your GPS track: anyone you give it to can see where you went, and where the ride started '
                 'and ended. tl fit strip --what gps first takes it out.')


def unpacked(data, name):
    """The bytes of a .fit or .gpx file, or of one in a .gz, within the size any activity file is allowed (platform.unpack)."""
    if len(data) > unpack.MAX_FILE:
        raise DataError(f'{name} is {len(data) >> 20} MB, more than any activity file ({unpack.MAX_FILE >> 20} MB).')
    if name.lower().endswith('.gz'):
        try:
            return unpack.gunzip(data, name)
        except (OSError, EOFError) as e:
            raise DataError(f'{name}: not a gzip file that can be read ({e}).') from e
    return data


def decode(data, name):
    """(FitFile, its size in bytes). A file that isn't FIT at all is a DataError."""
    data = unpacked(data, name)
    try:
        return codec.decode(data), len(data)
    except FitError as e:
        raise DataError(f'{name}: {e}.') from e


def inspect(data, name):
    f, size = decode(data, name)
    return info.summary(f, size)


def check(data, name):
    f, _ = decode(data, name)
    found = validate.check(f)
    return dict(valid=not validate.errors(found), findings=found)


def edit(data, name, tool, options, others=()):
    """(result, new bytes): result {changes, warnings, before, after, bytes}. others: (bytes, name) of the files join
    and merge take as well. The new file is checked first: one the edit made worse than the original (or than any of
    them) is refused."""
    f, _ = decode(data, name)
    more = [decode(d, n)[0] for d, n in others]
    result = tools.apply(f, tool, options, more)
    out = codec.encode(result.file)
    again = codec.decode(out)
    had = {x['code'] for g in (f, *more) for x in validate.errors(validate.check(g))}
    new_errors = {x['code'] for x in validate.errors(validate.check(again))} - had
    if new_errors:
        raise DataError(f"The edited file would have problems the original hasn't ({', '.join(sorted(new_errors))}): "
                        'nothing written.')
    return dict(changes=result.changes, warnings=result.warnings, before=info.brief(f), after=info.brief(again),
                bytes=len(out)), out


def compare(given, offsets=None, begin=None, end=None, laps_from=None):
    """One session's recordings from several devices, compared (ADR 0055): given [(bytes, name)], the reference
    first. Reads only."""
    return compare_mod.compare([(decode(d, n)[0], n) for d, n in given], offsets, begin, end, laps_from)


def convert(data, name, to):
    """(result, new bytes): result {format, points, laps, warnings, bytes, ...}. A file with errors is refused."""
    if to not in FORMATS:
        raise DataError(f"Convert to {', '.join(FORMATS)}: not {to!r}.")
    f, _ = decode(data, name)
    found = validate.errors(validate.check(f))
    if found:
        codes = ', '.join(sorted({x['code'] for x in found}))
        raise DataError(f'The file has problems ({codes}): tl fit repair first, then convert what it writes.')
    out, meta = FORMATS[to](f)
    warnings = [TRACK_WARNING] if meta.pop('track') else []
    if meta.get('left_out'):
        warnings.append(f"{meta['left_out']:,} record(s) without a position are left out: GPX can't hold them.")
    return dict(**meta, warnings=warnings, bytes=len(out)), out


def make(data, name, options):
    """(result, new bytes): a GPX file (or .gpx.gz) as a FIT activity (from_gpx). The new file is checked first."""
    f, meta = from_gpx.convert(unpacked(data, name), options)
    out = codec.encode(f)
    found = validate.errors(validate.check(codec.decode(out)))
    if found:
        raise DataError(f"The FIT file would have problems ({'; '.join(x['message'] for x in found)}): nothing written.")
    return dict(meta, warnings=[*meta['warnings'], TRACK_WARNING], bytes=len(out)), out


def stem(name):
    """name without .fit or .fit.gz (or .gpx): the start of every name written beside it."""
    for ext in ('.fit.gz', '.FIT.gz', '.fit', '.FIT', '.gpx.gz', '.GPX.gz', '.gpx', '.GPX'):
        if name.endswith(ext):
            return name[:-len(ext)]
    return name


def edited_name(name, tool):
    return f'{stem(name)}.{tool}.fit'


def converted_name(name, to):
    return f'{stem(name)}.{to}'
