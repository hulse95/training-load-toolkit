"""Lenient number parsing for values read from files (CSV cells, XML text, exports)."""


def to_float(x, thousands=False):
    """float(x), or None for blank or unparseable input. thousands=True also accepts "1,234.5"."""
    if x is None or x == '':
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        if thousands and isinstance(x, str):
            try:
                return float(x.replace(',', ''))
            except ValueError:
                return None
        return None
