"""What a laboratory's report says, from its text (ADR 0097). Pure.

Reports have no common form, so this looks for the few results lab_tests.csv keeps, by the names labs give them, and leaves
out what it isn't sure of: a number counts only with its unit, under a column that names it, or alone where only one thing
could be meant. Each result comes with the line it was read from, for the athlete to check. Nothing else of the text is returned."""
import re, unicodedata
from datetime import date

MONTHS = {m: i for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
NUMBER = r'\d+(?:\.\d+)?'
PACE = r'\d{1,2}:[0-5]\d'
# what a column or a row is of; the first that matches a place counts. None: known, and not kept
KINDS = [(None, r'%\s*(?:of\s*)?(?:vo2\s*(?:max|peak)?|hr\s*(?:max|peak)?|ftp|max\w*|threshold)|(?:vo2|hr|power|ftp|max)\s*\(?%\)?|w(?:atts?)?\s*/\s*kg|lactate\s*\(?(?:mmol(?:/l)?)?\)?(?!\s*threshold)|mmol(?:/l)?|\brpe\b|\bborg\b|\brer\b|\bkcal(?:/h)?\b|\bcadence\b|\brpm\b|\bduration\b|\bstage\b|\bfat\b|\bcarb\w*'),
         ('vo2', r'vo2(?:\s*(?:max|peak))?(?:\s*\(?ml[^)\s]*\)?)?'),
         ('hr', r'heart\s*rate(?:\s*\(?(?:bpm|b/min)\)?)?|\bpulse\b|\bhr\b(?:\s*\(?(?:bpm|b/min)\)?)?|\bbpm\b'),
         ('pace', r'\bpace\b(?:\s*\(?(?:min)?\s*/\s*km\)?)?|\bmin\s*/\s*km\b'),
         ('speed', r'\b(?:speed|velocity)\b(?:\s*\(?km\s*/?\s*h\)?)?|\bkm\s*/\s*h\b|\bkph\b'),
         ('power', r'\b(?:power|watts?|workload|load)\b(?:\s*\(?w(?:atts?)?\)?)?|(?<![a-z/])\(?w\)?(?![a-z/])')]
# a threshold with its number after it: "Lactate threshold 1", "VT 2". Looked for first, and its number is no result
NUMBERED = r'\b(?:(?:lactate|ventilatory|metabolic|aerobic|anaerobic)\s*)?threshold\s*(?:no\.?\s*)?([12]|i{1,2})(?![\d.]|:\d|-\d|\s*(?:w\b|bpm|km|min|mmol|%))'
LEVELS = [('lt2', r'\b(?:lt\s*2|vt\s*2|lt\s*ii|vt\s*ii|ant|iat|rcp|mlss|obla)\b|anaerobic\s*(?:threshold|lactate)|respiratory\s*compensation|(?:second|2nd)\s*(?:\w+\s*)?threshold|maximal\s*lactate\s*steady'),
          ('lt1', r'\b(?:lt\s*1|vt\s*1|lt\s*i|vt\s*i|aet)\b|(?<!an)aerobic\s*threshold|(?:first|1st)\s*(?:\w+\s*)?threshold'),
          ('lt2', r'\blactate\s*threshold\b'),
          ('max', r'\b(?:max(?:imum|imal)?|peak)\b(?!\s*(?:lactate|speed|power))')]
UNITS = [('drop', r'\s*(?:%|w\s*/\s*kg|watts?\s*/\s*kg|mmol|l\s*/\s*min|rpm|kcal|years?\b|yrs?\b|cm\b|mg\b|g/)'), ('power', r'\s*(?:w|watts?)\b(?!\s*/)'), ('hr', r'\s*(?:bpm|b/min|beats)'),
         ('speed', r'\s*(?:km\s*/\s*h|kph)'), ('pace', r'\s*(?:min)?\s*/\s*km'), ('vo2', r'\s*ml\b')]
SPORT_WORDS = {'bike': r'\b(?:cycl\w*|bike|bicycle|ergometer|watts?|ftp|w/kg)\b', 'run': r'\b(?:run\w*|treadmill|min\s*/\s*km|pace|km\s*/\s*h)\b'}
GUESSED = r'220|predicted|estimated|age.based'   # a maximum heart rate worked out, not measured
MOST_LINES, MOST_CHARS = 3000, 400   # far more than a report has
RANGE = {'power': (30, 700), 'hr': (60, 240), 'vo2': (15, 100), 'pace': (120, 1200)}


def plain(line):
    """A line to look in: accents and small figures made plain (V̇O₂ is vo2), decimal commas points, dashes hyphens."""
    s = ''.join(c for c in unicodedata.normalize('NFKD', line) if not unicodedata.combining(c)).lower()
    s = re.sub(r'[‐‑‒–—−]', '-', s)
    s = re.sub(r'(?<=\d),(?=\d{1,2}\b)', '.', s)
    s = re.sub(r'(?<=\d)[\'’](?=\d\d\b)', ':', s)   # 4'35
    return re.sub(r'\bv\s*o\s*2(?=\D|$)|\bvo2(?=max|peak)|\bv02', 'vo2', s)


def kinds_in(s):
    """[(where, kind)] of the columns a line names, in order."""
    taken: list = []
    for kind, pattern in KINDS:
        for m in re.finditer(pattern, s):
            if not any(m.start() < b and a < m.end() for a, b, _ in taken):
                taken.append((m.start(), m.end(), kind))
    out: list = []
    for a, b, k in sorted(taken, key=lambda x: x[0]):   # "Power (W)" read as two is one
        if not (out and out[-1][2] == k and k and a - out[-1][1] < 3):
            out.append((a, b, k))
    return [(a, k) for a, _, k in out]


def levels_in(s):
    taken: list = [(m.start(), m.end(), 'lt1' if m[1] in ('1', 'i') else 'lt2') for m in re.finditer(NUMBERED, s)]
    for level, pattern in LEVELS:
        for m in re.finditer(pattern, s):
            if not any(m.start() < b and a < m.end() for a, b, _ in taken):
                taken.append((m.start(), m.end(), level))
    return sorted(taken)


def numbers(s, start=0):
    """[(value, kind or None)] of the numbers in a line, by their units. A pace is in seconds per km; a speed becomes one."""
    out: list = []
    for m in re.finditer(rf'(?<![\d.:/a-z])(?:{PACE}(?!:)|{NUMBER})(?![\d:])', s[start:]):
        raw, after = m[0], s[start + m.end():]
        unit = next((k for k, pattern in UNITS if re.match(pattern, after)), None)
        if ':' in raw:
            minutes, seconds = raw.split(':')
            out.append((int(minutes) * 60 + int(seconds), 'drop' if unit == 'drop' else 'pace'))
        elif unit == 'pace':
            out.append((0, 'drop'))
        else:
            out.append(_speed(float(raw)) if unit == 'speed' else (float(raw), unit))
    return out


def _speed(v):
    return (round(3600 / v), 'pace') if v else (0, 'drop')


def under(cells, columns):
    """The numbers of a row, those without a unit named by their column where the two line up one to one."""
    if len(cells) != len(columns):
        return cells
    out = []
    for (v, k), col in zip(cells, columns):
        if k is None and col == 'speed':
            out.append(_speed(v))
        else:
            out.append((v, k or col or 'drop'))
    return out


def fits(kind, v):
    lo, hi = RANGE[kind]
    return lo <= v <= hi


class _Found:
    def __init__(self, sport):
        self.effort = 'pace' if sport == 'run' else 'power'
        self.values: dict = {}
        self.lines: dict = {}

    def put(self, field, v, line):
        if v and field not in self.values:   # a report's summary comes first
            self.values[field], self.lines[field] = v, ' '.join(line.split())[:120]

    def level(self, level, kind, v, line):
        if kind not in RANGE or not fits(kind, v):
            return
        if level == 'max':
            field = {'hr': 'max_hr', 'vo2': 'vo2max'}.get(kind)
            if not field or (kind == 'hr' and v < 100):
                return
        elif kind == 'hr':
            field = level + '_hr'
        elif kind == self.effort:
            field = level
        else:
            return
        self.put(field, self.text(kind, v), line)

    def text(self, kind, v):
        return f'{round(v) // 60}:{round(v) % 60:02d}' if kind == 'pace' else f'{v:g}' if kind == 'vo2' else str(round(v))


def parse(lines, sport):
    """{values: {field: text}, lines: {field: the line it is from}, notes: [what the athlete should know]} for a sport, 'bike' or
    'run'. Fields as athlete/lab_tests.py has them."""
    lines = [ln[:MOST_CHARS] for ln in lines if ln.strip()][:MOST_LINES]
    text, f = [plain(ln) for ln in lines], _Found(sport)
    notes: list = []
    _single(lines, text, f, sport)
    _thresholds(lines, text, f)
    _date(lines, text, f, notes)
    _zones(lines, text, f, notes)
    return dict(values=f.values, lines=f.lines, notes=notes)


def sport_of(lines):
    """'bike' or 'run' if the text says only one, else None."""
    s = ' '.join(plain(ln) for ln in lines)
    said = [k for k, pattern in SPORT_WORDS.items() if re.search(pattern, s)]
    return said[0] if len(said) == 1 else None


def _after(s, pattern, lo, hi, kinds, following=''):
    """The first number in range after a name (or at the start of the next line, if this one has none)."""
    m = re.search(pattern, s)
    if not m:
        return None
    got = numbers(s, m.end()) or (numbers(following) if re.match(r'\s*[\d:]', following) else [])
    return next((v for v, k in got if k in kinds and lo <= v <= hi), None)


def _single(lines, text, f, sport):
    for i, s in enumerate(text):
        nxt = text[i + 1] if i + 1 < len(text) else ''
        if len(kinds_in(s)) < 3:
            v = _after(s, r'(?<!%)(?<!% )(?<!% of )vo2\s*(?:max|peak)', 15, 100, (None, 'vo2'), nxt)
            f.put('vo2max', v and f'{v:g}', lines[i])
        v = _after(s, r'\b(?:hr|heart\s*rate|pulse)\s*(?:max|peak)\w*|\b(?:max\w*|peak)\s*(?:hr|heart\s*rate|pulse)\b', 100, 240, (None, 'hr'), nxt)
        if v and '%' not in s and not re.search(GUESSED, s):
            f.put('max_hr', str(round(v)), lines[i])
        m = re.search(rf'(?<!fat )(?<!free )(?<!lean )(?<!target )(?<!ideal )(?<!bike )(?<!muscle )\b(?:weight|body\s*mass)\b[^\d%/]{{0,20}}({NUMBER})\s*(kg|lbs?|pounds)?(?!\s*[%/])', s)
        if m:
            kg = float(m[1]) * (0.45359 if (m[2] or 'kg') != 'kg' else 1)
            f.put('weight_kg', f'{round(kg, 1):g}' if 30 <= kg <= 250 else None, lines[i])
        if sport == 'bike':
            v = _after(s, r'\bftp\b|functional\s*threshold\s*power', 50, 700, (None, 'power'), nxt)
            f.put('threshold', v and '%' not in s and str(round(v)), lines[i])
        else:
            v = _after(s, r'\bthreshold\s*pace\b', 120, 1200, ('pace',), nxt)
            f.put('threshold', v and f.text('pace', v), lines[i])


def _thresholds(lines, text, f):
    """The two thresholds and the maximum, however the table lies: a row each, a column each, or a heading with lines under it."""
    columns: list = []
    across: list = []
    heading = None
    for i, s in enumerate(text):
        levels, kinds, cells = levels_in(s), kinds_in(s), numbers(re.sub(rf'{NUMBERED}|\b(?:lt|vt)\s*[12]\b|vo2|\b(?:1st|2nd)\b', ' ', s))
        named = [x for _, _, x in levels]
        if re.match(r'\s*(?:zone|z)\s*\d', s):
            columns, across, heading = [], [], None
        elif not cells:
            if len(set(named)) >= 2:   # LT1  LT2  Max
                across, columns, heading = named, [], None
            elif len(named) == 1 and named[0] != 'max':
                heading, across = (named[0], i), []
                columns = [k for _, k in kinds] or columns
            elif len(kinds) >= 2:
                columns, across, heading = [k for _, k in kinds], [], None
        elif named and named[0] == 'max' and re.search(GUESSED, s):
            continue
        elif named and len(set(named)) == 1:
            got = under(cells, columns)
            loose = [k for _, k in kinds if k]
            if len(got) == 1 and got[0][1] is None and len(loose) == 1:   # "Power at LT2: 240"
                got = [_speed(got[0][0]) if loose[0] == 'speed' else (got[0][0], loose[0])]
            for v, k in got:
                f.level(named[0], k, v, lines[i])
            heading = None
        elif not named and kinds and across and len(cells) == len(across):
            for level, (v, k) in zip(across, cells):   # Power (W)  190  240  310
                if k is None and kinds[0][1] == 'speed':
                    v, k = _speed(v)
                f.level(level, k or kinds[0][1], v, lines[i])
        elif not named and heading and i - heading[1] <= 6:
            loose = [k for _, k in kinds]
            for v, k in under(cells, loose if len(loose) == len(cells) else columns):
                f.level(heading[0], k, v, f'{lines[heading[1]]}: {lines[i]}')


def _date(lines, text, f, notes):
    found = []
    for i, s in enumerate(text):
        if re.search(r'birth|\bdob\b|\bborn\b|\bnext\b|\bre-?test|follow.?up', s):
            continue
        split = re.search(rf'\b(?:{"|".join(MONTHS)})[a-z]*\.?$|\bdate\s*:?$', s) and i + 1 < len(text)   # over two lines
        for d, unsure in _dates(f'{s} {text[i + 1]}' if split else s):
            found.append((0 if re.search(r'\b(?:test|assess|visit|session|exam)\w*', s) else 1, i, d, unsure))
    if found:
        _, i, d, unsure = min(found, key=lambda x: x[:2])
        f.put('date', d, lines[i])
        if unsure:
            notes.append(f'The date could be read two ways (day first, or month first): this is the day first. Check it: {d}.')


def _dates(s):
    month = r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?'
    for y, m, d in re.findall(r'\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b', s):
        yield from _real(y, m, d)
    for d, name, y in re.findall(rf'\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s*)?{month}\s*,?\s*(20\d\d)\b', s):
        yield from _real(y, MONTHS[name], d)
    for name, d, y in re.findall(rf'\b{month}\s*(\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*(20\d\d)\b', s):
        yield from _real(y, MONTHS[name], d)
    for a, b, y in re.findall(r'\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d\d)\b', s):
        if int(b) > 12:
            yield from _real(y, a, b)
        else:
            yield from _real(y, b, a, int(a) <= 12 and a != b)


def _real(y, m, d, unsure=False):
    try:
        yield str(date(int(y), int(m), int(d))), unsure
    except ValueError:
        return


def _zones(lines, text, f, notes):
    """The tops of the zones, by power or pace and by heart rate, from a line for each zone."""
    columns: list = []
    zones: dict = {}
    for i, s in enumerate(_labelled(text)):
        if max(zones, default=0) == 4:   # recognition reads the 5 of "Z5" as an s
            s = re.sub(r'^(\s*z)s\b', r'\g<1>5', s)
        m = re.match(r'\s*(?:zone|z)\s*([1-9])\b(?!\s*[-:]?\s*\d{4})', s)
        if not m and zones:   # recognition reads the Z of "Z4" as a 7 or a 2: only the next zone's line, with a range, is taken for one
            m = re.match(rf'\s*[72]({max(zones) + 1})\b(?=\s+\D*\d)', s)
            m = m if m and ranges(s[m.end():]) else None
        if not m:
            kinds = [k for _, k in kinds_in(s)]
            if len(kinds) >= 1 and not numbers(s.replace('vo2', ' ')):
                columns = kinds
            continue
        n = int(m[1])
        if n in zones:
            continue
        got = ranges(s[m.end():]) or _pairs(numbers(s, m.end()), columns)
        cols = list(dict.fromkeys(columns)) if len(got) != len(columns) else columns
        kept = [(k or (col if col else 'drop'), lo, hi) for (k, lo, hi), col in zip(got, cols)] if len(got) == len(cols) else got
        zones[n] = (i, [(('pace', *_paces(lo, hi)) if k == 'speed' else (k, lo, hi)) for k, lo, hi in kept])
    for field, kind in (('zones', f.effort), ('zones_hr', 'hr')):
        mine = {n: next(((lo, hi) for k, lo, hi in cells if k == kind), None) for n, (_, cells) in zones.items()}
        mine = {n: v for n, v in mine.items() if v}
        if not mine:
            continue
        if kind == f.effort and max(mine) < max(zones):   # heart rate often has no top zone; the rest should
            notes.append(f'Zone {max(zones)} had no limits that could be read: check its zones against the report.')
        last, name = max(mine), 'heart rate zones' if kind == 'hr' else 'zones'
        # where one ends the next begins; its own end only where the next has no beginning
        tops = [(mine.get(n + 1) or (None, None))[0] or (mine.get(n) or (None, None))[1] for n in range(1, last)]
        if sorted(mine) != list(range(1, last + 1)) or not all(tops) or not all(fits(kind, t) for t in tops):
            notes.append(f"Its {name} couldn't all be read: fill them in from the report.")
        elif last not in (5, 6, 7):
            notes.append(f'It has {last} {name}: this app takes five or six, so they are left out.')
        else:
            if last == 7:
                notes.append(f'It has seven {name}: the last two are taken as one, zone 6.')
            f.put(field, ' '.join(f.text(kind, t) for t in tops[:5]), lines[zones[1][0]])


def _labelled(text):
    """The lines with "z1 ", "z2 "... put before those of zones whose names weren't recognised (Windows misses a short word on its
    own). Only where the ranges leave no doubt: five or six lines on end, the first open at its easy end, each starting where the one
    before stops, the last open at its hard end."""
    if any(re.match(r'\s*(?:zone|z)\s*[1-9]\b', s) for s in text):
        return text
    none = ('drop', None, None)
    one = [r[0] if len(r) == 1 else none for r in map(ranges, text)]
    for i, first in enumerate(one):
        if first[0] == 'drop' or first[1] is not None:
            continue
        n = i + 1
        while n < len(one) and one[n][0] == first[0] and one[n - 1][2] is not None and one[n][1] == one[n - 1][2]:
            n += 1
        if n - i in (5, 6) and one[n - 1][2] is None:
            return [f'z{k - i + 1} {s}' if i <= k < n else s for k, s in enumerate(text)]
    return text


def _pairs(cells, columns):
    """A zone's lowest and highest in columns of their own: 100  125  90  140 under Lower HR, Upper HR, Lower power, Upper power."""
    kinds = [k for k in dict.fromkeys(columns) if k]
    if not kinds or len(cells) != 2 * len(kinds) or len(columns) not in (len(kinds), 2 * len(kinds)) or any(k == 'drop' for _, k in cells):
        return []
    if len(columns) == 2 * len(kinds) and any(columns[i] != columns[i + 1] for i in range(0, len(columns), 2)):
        return []
    out = []
    for i, kind in enumerate(kinds):
        a, b = cells[2 * i][0], cells[2 * i + 1][0]
        out.append((kind, *((b, a) if (a > b) != (kind == 'pace') else (a, b))))
    return out


def _paces(lo, hi):
    """A range of speeds in km/h as one of paces, easier first."""
    return (round(3600 / lo) if lo else None, round(3600 / hi) if hi else None)


def ranges(s):
    """[(kind or None, easier end or None, harder end or None)] of the ranges in a zone's line: '< 150 W', '150-200', '> 270', '5:20 - 4:50'."""
    one = rf'(?:{PACE}|{NUMBER})'
    unit = r'(?:\s*(?:w|watts?|bpm|b/min|km\s*/\s*h|kph|min\s*/\s*km|/\s*km)(?![a-z]))?'
    out: list = []
    for m in re.finditer(rf'(?P<a>{one}){unit}\s*(?:-|to\b)\s*(?P<b>{one})(?P<ab>\s*%|{unit})|(?P<sign>[<>≤≥]=?|\bunder|\bbelow|\bup\s*to|\bover|\babove|\bslower\s*than|\bfaster\s*than)\s*(?P<c>{one})(?P<cu>\s*%|{unit})|(?P<d>{one})(?P<du>{unit})\s*\+(?P<dv>{unit})', s):
        tail = m['ab'] if m['a'] else m['cu'] if m['c'] else m['du'] or m['dv']
        if '%' in (tail or ''):
            out.append(('drop', None, None))
            continue
        kind = next((k for k, pattern in UNITS if k != 'drop' and tail and re.match(pattern, tail)), None)
        val = lambda t: int(t.split(':')[0]) * 60 + int(t.split(':')[1]) if ':' in t else float(t)
        first = m['a'] or m['c'] or m['d']
        if ':' in first:
            kind = 'pace'
        if m['a']:
            a, b = val(m['a']), val(m['b'])
            if (a > b) != (kind == 'pace'):
                a, b = b, a
            out.append((kind, a, b))
            continue
        v, sign = val(first), m['sign'] or '>'
        slower = sign in ('<', '<=', '≤', '≤=', 'under', 'below') or sign.startswith(('up', 'slower'))
        if kind == 'pace' and sign[0] in '<>≤≥ubao':   # "> 5:20" is a slower pace, "< 4:00" a faster one
            slower = not slower
        out.append((kind, None, v) if slower else (kind, v, None))
    return out
