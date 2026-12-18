"""The FIT tools' one module that touches the disk: it reads the file the athlete named. Everything else here is
pure, and takes and returns values."""
import os

from trainingload.fittools import codec, info, validate
from trainingload.platform import unpack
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
