"""A laboratory's report read into a lab test's fields (ADR 0097). Reads only: the report isn't kept, nor is any of its text
but the lines the results are from, which go back to whoever asked, to check them by. Saving is lab.add, with its preview."""
from trainingload.athlete import lab_tests
from trainingload.domain import lab_report
from trainingload.platform import ocr
from trainingload.platform.errors import DataError

MAX_FILES = 10
MAX_BYTES = 30 << 20


def read(reports):
    """reports: [(bytes, name)], one PDF or some photos of the pages. {sport: the one it says, or None, bike, run: {values, lines,
    notes}}. A PDF's own text counts before what is recognised in its picture, which fills in what that lacks."""
    if not reports:
        raise DataError('Choose the report first: a PDF, or photos of its pages.')
    if len(reports) > MAX_FILES:
        raise DataError(f'At most {MAX_FILES} files at once.')
    ways: list = [[], []]
    for data, name in reports:
        if len(data) > MAX_BYTES:
            raise DataError(f'{name} is over {MAX_BYTES >> 20} MB. Try only the pages with the results.')
        got = ocr.read(data, name)
        ways[0] += got[0] if got else []
        ways[1] += got[-1] if got else []
    if not any(ways):
        raise DataError('No text could be read in it. A sharper photo, straight on and in good light, may do better.')
    out = {sport: _merged([lab_report.parse(w, sport) for w in ways], sport) for sport in lab_tests.SPORTS}
    return dict(sport=lab_report.sport_of(ways[0]) or lab_report.sport_of(ways[1]), **out)


def _merged(ways, sport):
    first, second = ways
    values, lines = {**second['values'], **first['values']}, {**second['lines'], **first['lines']}
    notes = list(dict.fromkeys(first['notes'] + [n for n in second['notes'] if not first['values']]))
    # what can't be right together was misread somewhere: leave out what check() names, rather than offer it
    for _ in values:
        bad = {p.split(':')[0] for p in lab_tests.check(dict(lab_tests.tidy(values), sport=sport, date=values.get('date') or '2000-01-01')) if ':' in p}
        bad &= set(values)
        if not bad:
            break
        notes.append(f"Left out, as it doesn't fit the rest: {', '.join(sorted(f'{k} {values[k]}' for k in bad))}.")
        values, lines = ({k: v for k, v in x.items() if k not in bad} for x in (values, lines))
    return dict(values=values, lines=lines, notes=notes)
