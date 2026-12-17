"""Lenient number parsing for values read from files (CSV cells, XML text, exports)."""
import re

GROUPED = re.compile(r'[+-]?\d{1,3}(,\d{3})+(\.\d+)?')           # 1,234.5 (and 1,234: a comma before three digits groups)
DECIMAL_COMMA = re.compile(r'[+-]?(\d+|\d{1,3}(\.\d{3})+),\d+')   # 12,5 and 1.234,5


def to_float(x, thousands=False):
    """float(x), or None for blank or unparseable input. thousands=True also accepts "1,234.5", and a decimal comma
    ("12,5") where the comma can't be a thousands separator."""
    if x is None or x == '':
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        pass
    if not (thousands and isinstance(x, str)):
        return None
    t = x.strip()
    if DECIMAL_COMMA.fullmatch(t) and not GROUPED.fullmatch(t):
        t = t.replace('.', '').replace(',', '.')
    try:
        return float(t.replace(',', ''))
    except ValueError:
        return None
