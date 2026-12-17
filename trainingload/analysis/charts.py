"""Static PNG charts for a run (matplotlib). Draws what compute.py produced; computes nothing new.

matplotlib is optional (ADR 0034): without it a run has no PNGs (the dashboard draws its own charts in the browser),
and summary.md and tl status say how to add them."""
import importlib.util, os, statistics
from datetime import date, timedelta

from trainingload.analysis.compute import DUR, LBL, d
from trainingload.domain.schema import GROUPS

GROUP_LABELS = {'bike': 'Cycling', 'run': 'Running', 'swim': 'Swimming', 'low': 'Light activity', 'other': 'Other'}
EF_TEXT = {   # sport group -> (points label, y-axis label, title)
    'bike': ('Steady rides ≥75 min', 'EF (NP ÷ avg HR)', 'Aerobic efficiency: watts per heartbeat'),
    'run': ('Steady flat runs ≥30 min', 'EF (m/min ÷ avg HR)', 'Running efficiency: metres per minute per heartbeat'),
}


INSTALL = 'python3 -m pip install matplotlib'


def available():
    return importlib.util.find_spec('matplotlib') is not None


BLUE, ORANGE, AQUA, RED, GREY, INK, INK2 = '#257de0', '#f47230', '#00b894', '#ec4646', '#c9c9c9', '#191919', '#666666'


def draw(res, cfg, ch_dir):
    """Write every chart for an analysis Result into ch_dir; nothing (False) without matplotlib."""
    if not available():
        return False
    c = _Canvas(res, cfg, ch_dir)
    start = d(cfg['chart_start'])
    if start > c.as_of:   # a past date analysed again: the half year before it
        start = c.as_of - timedelta(days=182)
    _pmc(c, start, 'pmc_recent.png', f'Performance Management Chart: {start:%b %Y} to {c.as_of:%d %b %Y}', True)
    _pmc(c, date(c.as_of.year - 7, 1, 1), 'pmc_long_term.png', 'Performance Management Chart: long term', False)
    _weekly_hours(c, start)
    for g, curves in res.pc.items():
        _power_curve(c, g, curves)
    for g, series in res.ef.items():
        _efficiency(c, g, series)
    _hrv(c)
    _resting_hr(c)


class _Canvas:
    """What every chart needs: matplotlib (imported only here), the result, and where the files go."""

    def __init__(self, res, cfg, folder):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.dates, matplotlib.pyplot, matplotlib.ticker
        self.plt, self.dates, self.ticker = matplotlib.pyplot, matplotlib.dates, matplotlib.ticker
        self.res, self.cfg, self.folder, self.as_of = res, cfg, folder, res.as_of
        self.plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GREY, 'axes.labelcolor': INK2, 'xtick.color': INK2,
                                  'ytick.color': INK2, 'axes.spines.top': False, 'axes.spines.right': False, 'axes.grid': True,
                                  'grid.color': '#eeeeee', 'grid.linewidth': 0.8, 'figure.dpi': 130})
        self.events = [(d(e['start']), d(e['end']), {'block': ORANGE, 'race': INK2}.get(e['kind'], RED)) for e in cfg['events']]

    def shade(self, ax, lo):
        for a, b, col in self.events:
            if b >= lo and a <= self.as_of:   # an event still to come isn't on these charts
                ax.axvspan(max(a, lo), min(b, self.as_of), color=col, alpha=0.07, lw=0)

    def save(self, fig, name):
        fig.tight_layout()
        fig.savefig(os.path.join(self.folder, name))
        self.plt.close(fig)


def _title(ax, text):
    ax.set_title(text, loc='left', fontsize=13, color=INK, fontweight='bold')


def _pmc(c, lo, fname, label, annotate):
    """Fitness, fatigue and form since `lo`, with daily TSS."""
    sel = [p for p in c.res.pmc if p['date'] >= lo]
    x = [p['date'] for p in sel]
    fig, (a1, a2, a3) = c.plt.subplots(3, 1, figsize=(11, 7.6), sharex=True, gridspec_kw={'height_ratios': [3, 1.3, 1.1]})
    a1.plot(x, [p['ctl'] for p in sel], color=BLUE, lw=2, label='Fitness (CTL, 42d)')
    a1.plot(x, [p['atl'] for p in sel], color=ORANGE, lw=1.2, alpha=0.85, label='Fatigue (ATL, 7d)')
    a1.axhline(c.cfg['goal']['ctl'], color=INK2, lw=0.8, ls=':')
    a1.set_ylabel('TSS / day'); _title(a1, label); a1.legend(loc='upper left', frameon=False)
    top = max(p['atl'] for p in sel) * 1.05 or 1
    a1.set_ylim(0, top)
    if annotate:
        mks = [(d(mk['date']), mk['name']) for mk in c.cfg['markers'] if d(mk['date']) >= lo] + [(c.as_of, 'Today')]
        for i, (dd, txt) in enumerate(mks):
            if dd in c.res.by_date:
                v = c.res.by_date[dd]['ctl']
                a1.plot([dd], [v], 'o', color=BLUE, ms=6, mec='white', mew=1.5, zorder=5)
                a1.annotate(f'{txt}\nCTL {v:.0f}', (dd, v), textcoords='offset points',
                            xytext=(-40 if i % 2 == 0 else 6, -36 if i % 2 == 0 else 22), fontsize=9,
                            color=INK, fontweight='bold')
    tsb = [p['tsb'] for p in sel]
    a2.fill_between(x, tsb, 0, where=[t >= 0 for t in tsb], color=AQUA, alpha=0.5, lw=0)
    a2.fill_between(x, tsb, 0, where=[t < 0 for t in tsb], color=RED, alpha=0.45, lw=0)
    a2.axhline(0, color=GREY, lw=0.8); a2.set_ylabel('Form (TSB)')
    a3.bar(x, [p['tss'] for p in sel], width=1 if len(sel) < 400 else 2, color=INK2, alpha=0.7)
    a3.set_ylabel('Daily TSS'); a3.set_ylim(0, max(450, max(p['tss'] for p in sel) * 1.05))
    if annotate:
        for ax in (a1, a2, a3):
            c.shade(ax, lo)
    a3.xaxis.set_major_formatter(c.dates.DateFormatter('%b %y'))
    c.save(fig, fname)


def _weekly_hours(c, start):
    """Stacked by sport group; groups with no hours in the range are left out."""
    wk0 = start - timedelta(days=start.weekday())
    allw, w = [], wk0
    while w <= c.as_of:
        allw.append(w); w += timedelta(days=7)
    fig, ax = c.plt.subplots(figsize=(11, 3.6))
    bottom = [0.0] * len(allw)
    for g, col in zip(GROUPS, (BLUE, ORANGE, AQUA, GREY, '#8e7cc3')):
        hrs = [c.res.weekly[w]['h'][g] if w in c.res.weekly else 0 for w in allw]
        if any(hrs):
            ax.bar(allw, hrs, width=5, bottom=bottom, color=col, label=GROUP_LABELS[g], edgecolor='white', lw=0.6)
            bottom = [b + x for b, x in zip(bottom, hrs)]
    _title(ax, 'Weekly training hours by sport'); ax.legend(frameon=False, loc='upper left', ncol=5)
    ax.set_ylim(0, max(bottom + [0]) * 1.15 + 1); c.shade(ax, start)
    ax.xaxis.set_major_formatter(c.dates.DateFormatter('%b %y'))
    c.save(fig, 'weekly_hours.png')


def _power_curve(c, g, curves):
    """One sport: the first 3 windows and the last 28 days if present, in a fixed colour order."""
    fig, ax = c.plt.subplots(figsize=(8, 4.2))
    cols = [GREY, BLUE, ORANGE, AQUA]
    for (k, v), col in zip(curves.items(), cols):
        xx = [i for i, s in enumerate(DUR) if v[s]]
        yy = [v[s] for s in DUR if v[s]]
        if not yy:
            continue
        ax.plot(xx, yy, '-o', color=col, lw=2, ms=6, mec='white', mew=1.2, label=k)
        if col in (BLUE, ORANGE):
            for i, y in zip(xx, yy):
                ax.annotate(str(y), (i, y), textcoords='offset points', xytext=(0, 8 if col == BLUE else -14),
                            ha='center', fontsize=8.5, color=INK)
    ax.set_xticks(range(len(DUR))); ax.set_xticklabels([LBL[s] for s in DUR]); ax.set_yscale('log')
    ax.yaxis.set_minor_formatter(c.ticker.NullFormatter())
    ax.set_yticks([150, 200, 300, 500, 800, 1200]); ax.set_yticklabels(['150', '200', '300', '500', '800', '1200'])
    ax.set_ylabel('Best average power (W)')
    _title(ax, 'Power-duration curve' if g == 'bike' else f'{GROUP_LABELS[g]}: power-duration curve')
    if ax.get_legend_handles_labels()[0]:   # no power data from any source: no lines, so no legend
        ax.legend(frameon=False)
    c.save(fig, 'power_curve.png' if g == 'bike' else f'power_curve_{g}.png')


def _efficiency(c, g, series):
    """One sport over 18 months: rides split by setting, indoors and out (ADR 0039)."""
    lo = c.as_of - timedelta(days=540)
    recent = c.as_of - timedelta(days=28)
    e = [(x, v, s) for x, v, s in series if x >= lo]
    groups = [s for s in ('outdoor', 'indoor', '') if any(r[2] == s for r in e)]   # rides by setting (ADR 0039)
    split = len(groups) > 1
    what, axis, headline = EF_TEXT[g]
    fig, ax = c.plt.subplots(figsize=(11, 3.6))
    by = c.res.metrics['ef'][g].get('by_setting') or {}
    for s in groups or ['']:
        old, new = [r for r in e if r[2] == s and r[0] <= recent], [r for r in e if r[2] == s and r[0] > recent]
        color = AQUA if split and s == 'indoor' else BLUE
        ax.plot([r[0] for r in old], [r[1] for r in old], 'o', color=color, ms=5, alpha=0.75,
                label=s.capitalize() if split else what)
        ax.plot([r[0] for r in new], [r[1] for r in new], 'o', color=color if split else ORANGE, ms=8, mec='white',
                mew=1.2, label=None if split else 'Last 28 days')
        med = by[s]['baseline_median'] if s in by else statistics.median(c.res.ef_base[g]) if c.res.ef_base[g] else None
        if med is not None:
            ax.axhline(med, color=color, lw=1, ls='--')
            ax.text(e[0][0] if e else lo, med + 0.03, f"  {c.cfg['baseline_window']['name']} median{' ' + s if split else ''} {med:.2f}",
                    fontsize=9, color=INK2)
    ax.set_ylabel(axis); _title(ax, headline)
    ax.legend(frameon=False, loc='upper left', bbox_to_anchor=(0.62, 1.16), ncol=2); c.shade(ax, lo)
    ax.xaxis.set_major_formatter(c.dates.DateFormatter('%b %y'))
    c.save(fig, 'efficiency_factor.png' if g == 'bike' else f'efficiency_factor_{g}.png')


def _hrv(c):
    """The last 180 days."""
    h = [x for x in c.res.hrv if x[0] >= c.as_of - timedelta(days=180)]
    if not h:
        return
    fig, ax = c.plt.subplots(figsize=(11, 3.4))
    ax.fill_between([x[0] for x in h], [x[3] or 0 for x in h], [x[4] or 0 for x in h], color=AQUA, alpha=0.15,
                    lw=0, label='Baseline band (source)')
    ax.plot([x[0] for x in h if x[1]], [x[1] for x in h if x[1]], 'o', color=GREY, ms=3.5, label='Nightly HRV')
    ax.plot([x[0] for x in h if x[2]], [x[2] for x in h if x[2]], color=BLUE, lw=2, label='7-day average')
    ax.set_ylabel('HRV (ms)'); _title(ax, 'Overnight HRV: recovery status')
    ax.legend(frameon=False, loc='lower left', ncol=3); c.shade(ax, h[0][0])
    ax.xaxis.set_major_formatter(c.dates.DateFormatter('%d %b'))
    c.save(fig, 'hrv.png')


def _resting_hr(c):
    """The last 365 days: daily dots, a 7-day rolling mean, and the baseline window's mean to compare with."""
    if not c.res.rhr:
        return
    lo = c.as_of - timedelta(days=364)
    r = [(dd, v) for dd, v in c.res.rhr if dd >= lo]
    roll = []
    for dd, _ in r:
        win = [v for d2, v in r if dd - timedelta(days=6) <= d2 <= dd]
        roll.append((dd, statistics.mean(win)))
    fig, ax = c.plt.subplots(figsize=(11, 3.4))
    ax.plot([x[0] for x in r], [x[1] for x in r], 'o', color=GREY, ms=3, label='Daily resting HR')
    ax.plot([x[0] for x in roll], [x[1] for x in roll], color=BLUE, lw=2, label='7-day average')
    bw = c.cfg['baseline_window']
    bv = [v for dd, v in c.res.rhr if d(bw['start']) <= dd <= d(bw['end'])]
    if bv:
        ax.axhline(statistics.mean(bv), color=BLUE, lw=1, ls='--')
        ax.text(lo, statistics.mean(bv) - 1.2, f"  {bw['name']} avg {statistics.mean(bv):.1f}", fontsize=9,
                color=INK2, va='top')
    ax.set_ylabel('bpm'); _title(ax, 'Resting heart rate (lower = fitter / better recovered)')
    ax.legend(frameon=False, loc='upper left', ncol=2); c.shade(ax, lo)
    ax.xaxis.set_major_formatter(c.dates.DateFormatter('%b %y'))
    c.save(fig, 'resting_hr.png')
