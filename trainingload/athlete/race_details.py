"""What a race's own columns in events.csv hold (ADR 0113): its website, start time and start place. Pure: text in, values and problems
out; events.py reads and writes the file."""
import re

COLUMNS = ('website', 'start_time', 'place')


def tidy(e):
    """An event's details as they are kept: (changed values, problems)."""
    out, problems = {}, []
    site = e.get('website') or ''
    if site:
        site = site if '://' in site else 'https://' + site
        if not re.fullmatch(r'https?://[^\s/?#"<>\\]+\.[^\s"<>\\]+', site, re.I):   # it becomes a link on the page: nothing else may
            problems.append(f'website: an address such as https://example.org, got {e["website"]!r}')
        out['website'] = site
    at = e.get('start_time') or ''
    if at:
        if not re.fullmatch(r'([01]?\d|2[0-3]):[0-5]\d', at):
            problems.append(f'start_time: a time of day such as 08:00, got {at!r}')
        out['start_time'] = at.zfill(5)
    return out, problems
