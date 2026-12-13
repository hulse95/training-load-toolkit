"""Small file helpers shared by every layer that does I/O: atomic writes, hashing, CSV."""
import csv, hashlib, json, os


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def write_json(path, obj, indent=1):
    """Atomic: never leaves a half-written file."""
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=indent, sort_keys=False, default=str)
    os.replace(tmp, path)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline='') as f:
        return list(csv.DictReader(f))


def read_csv_header(path):
    """The column names of a CSV file ([] if it is empty)."""
    with open(path, newline='') as f:
        return next(csv.reader(f), [])


def write_csv(path, header, rows):
    """Atomic: a plan or run file is never left half-written."""
    tmp = path + '.tmp'
    with open(tmp, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    os.replace(tmp, path)


def write_dict_csv(path, columns, rows):
    """Atomic DictWriter: rows are dicts; missing keys are written as ''."""
    tmp = path + '.tmp'
    with open(tmp, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, '') for c in columns})
    os.replace(tmp, path)


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def read_text(path, default=None):
    if default is not None and not os.path.exists(path):
        return default
    with open(path) as f:
        return f.read()
