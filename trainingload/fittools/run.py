"""The FIT tools' one module that touches the disk: it reads the file the athlete named and, for an edit, writes a
new file beside it (never over it, platform.files.write_new). Everything else here is pure."""
import os

from trainingload.fittools import service
from trainingload.platform import files, unpack
from trainingload.platform.errors import DataError

FORMATS = service.FORMATS
TRACK_WARNING = service.TRACK_WARNING


def load(path):
    """The bytes of a .fit file (or .fit.gz, .gpx), within the size any activity file is allowed (platform.unpack)."""
    if not os.path.isfile(path):
        raise DataError(f'No file at {path}.', code='not_found')
    size = os.path.getsize(path)
    if size > unpack.MAX_FILE:
        raise DataError(f'{os.path.basename(path)} is {size >> 20} MB, more than any activity file '
                        f'({unpack.MAX_FILE >> 20} MB).')
    with open(path, 'rb') as fh:
        return fh.read()


def read(path):
    """(FitFile, its size in bytes). A file that isn't FIT at all is a DataError."""
    return service.decode(load(path), os.path.basename(path))


def inspect(path):
    return dict(file=path, **service.inspect(load(path), os.path.basename(path)))


def check(path):
    return dict(file=path, **service.check(load(path), os.path.basename(path)))


def compare_files(paths, offsets=None, begin=None, end=None, laps_from=None):
    """The files at paths (the reference first), compared; offsets and laps_from by file name."""
    return service.compare([(load(p), os.path.basename(p)) for p in paths], offsets, begin, end, laps_from)


def write_report(path, text):
    """The compare report as a new file: never over one."""
    _free(path)
    files.write_new(path, text.encode('utf-8'))


def output_path(path, tool, output=None):
    """Where an edit goes: output, or <name>.<tool>.fit beside the file. Never the file itself."""
    out = output or service.edited_name(path, tool)
    if os.path.exists(out) and os.path.samefile(out, path):
        raise DataError('The output would replace the file itself: the tools always write a new file.')
    _free(out)
    return out


def _free(out):
    if os.path.exists(out):
        raise DataError(f'{out} already exists: give another name with -o.')
    if not os.path.isdir(os.path.dirname(os.path.abspath(out))):
        raise DataError(f'There is no folder {os.path.dirname(os.path.abspath(out))} to write {os.path.basename(out)} in.')


def edit_file(path, tool, options, output=None, apply=False, others=()):
    """Preview (apply False) or write an edit: {file, output, applied, changes, warnings, before, after}. others:
    the paths join and merge take as well. The new file is checked before it is written (service.edit)."""
    more = [(load(o), os.path.basename(o)) for o in others]
    r, data = service.edit(load(path), os.path.basename(path), tool, options, more)
    out = output_path(path, tool, output)
    if apply:
        files.write_new(out, data)
    return dict(file=path, output=out, applied=bool(apply), **r, **(dict(others=list(others)) if others else {}))


def convert_file(path, to, output=None, apply=False):
    """Preview (apply False) or write the file as another format: {file, output, applied, format, points, laps,
    track, warnings, bytes}. Beside it as <name>.<format>, or output; never over a file."""
    r, data = service.convert(load(path), os.path.basename(path), to)
    out = output or service.converted_name(path, to)
    _free(out)
    if apply:
        files.write_new(out, data)
    return dict(file=path, output=out, applied=bool(apply), **r)


def gpx_file(path, options, output=None, apply=False):
    """Preview (apply False) or write a GPX file as a FIT activity (service.make): <name>.fit beside it, or output;
    never over a file."""
    r, data = service.make(load(path), os.path.basename(path), options)
    out = output or service.stem(path) + '.fit'
    _free(out)
    if apply:
        files.write_new(out, data)
    return dict(file=path, output=out, applied=bool(apply), **r)
