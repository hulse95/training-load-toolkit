"""Unpacking compressed input with a limit (ADR 0042): a small file can be made to expand to many gigabytes, so
nothing from outside is decompressed without one. A file over the limit is refused like a damaged one."""
import gzip, io

MAX_FILE = 256 << 20      # one activity file or CSV: a day of per-second samples is a few MB
MAX_BUNDLE = 2 << 30      # a connector's JSON bundle, which can hold years of samples


class TooLarge(OSError, ValueError):
    """More than the limit once unpacked."""


def _capped(stream, name, limit):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise TooLarge(f'{name} is over {limit >> 20} MB once unpacked; not read')
    return data


def gunzip(data, name='file', limit=MAX_FILE):
    """gzip.decompress, up to limit bytes."""
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        return _capped(f, name, limit)


def gunzip_file(path, name='file', limit=MAX_BUNDLE):
    """The unpacked bytes of a .gz file, up to limit."""
    with gzip.open(path, 'rb') as f:
        return _capped(f, name, limit)


def member(z, name, limit=MAX_FILE):
    """One file of an open zip, up to limit. The size the zip claims isn't trusted: what comes out is counted."""
    with z.open(name) as f:
        return _capped(f, name, limit)
