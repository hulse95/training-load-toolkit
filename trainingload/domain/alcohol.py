"""What the alcohol log says beside a recovery signal that is off (ADR 0116). Pure. It explains and never scores: nothing here
changes a signal, the verdict, the load or the plan."""
from datetime import timedelta

SIGNALS = ('HRV 7-day', 'Resting HR 7-day', 'Sleep 7-day')   # readiness.assess's keys for what a night shows; form (TSB) is not one
DAYS = 7   # what those signals average


def beside(signals, log, as_of):
    """A line for the day's readiness, or None: only when a recovery signal is amber or red and alcohol is logged on a day
    that bears on its average. A day's drinking shows in the night after it, dated the next morning, so the mornings up to
    as_of follow the DAYS days before as_of."""
    if not any(s['key'] in SIGNALS and s['level'] in ('warning', 'serious') for s in signals):
        return None
    first, last = str(as_of - timedelta(days=DAYS)), str(as_of - timedelta(days=1))
    n = sum(first <= e['date'] <= last for e in log)
    if not n:
        return None
    return (f'You logged alcohol on {n} of the {DAYS} days before today'
            + '. It can affect HRV, resting HR and sleep, so it may be part of this. The verdict is the same either way.')
