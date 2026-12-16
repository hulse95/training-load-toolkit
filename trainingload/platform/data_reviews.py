"""data_reviews.csv: findings of the data checks the athlete has looked at and calls fine (ADR 0044). The only module
that reads or writes it. One row per finding id (domain/checks.py), with a note (why) and when; delete a row, or
tl check reopen <id>, to have it raised again."""
import csv, io, os

from trainingload.platform import files
from trainingload.platform.errors import ConfigError

COLUMNS = ['id', 'note', 'at']


def file_path(paths):
    return paths.data_reviews_file


def read(paths):
    """{finding id: {id, note, at}}, {} without the file."""
    path = paths.data_reviews_file
    if not os.path.exists(path):
        return {}
    with open(path, newline='', encoding='utf-8-sig') as f:   # a spreadsheet may add a byte-order mark
        rd = csv.DictReader(io.StringIO(f.read()))
    if 'id' not in (rd.fieldnames or ()):
        raise ConfigError(f"data_reviews.csv: the first line must name the columns ({','.join(COLUMNS)})")
    return {r['id']: {c: r.get(c) or '' for c in COLUMNS} for r in rd if r.get('id')}


def write(paths, reviews):
    files.write_csv(paths.data_reviews_file, COLUMNS, [[r[c] for c in COLUMNS] for _, r in sorted(reviews.items())],
                    encoding='utf-8-sig')
