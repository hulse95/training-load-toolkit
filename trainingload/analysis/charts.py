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


def draw(res, cfg, ch_dir):
    """Write every chart for an analysis Result into ch_dir; nothing (False) without matplotlib."""
    if not available():
        return False
    CH, AS_OF, pmc, P, weekly, pc, ef, ef_base, hrv, rhr = (ch_dir, res.as_of, res.pmc, res.by_date, res.weekly, res.pc,
                                                            res.ef, res.ef_base, res.hrv, res.rhr)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt, matplotlib.dates as mdates, matplotlib.ticker as mticker
    BLUE, ORANGE, AQUA, RED, GREY, INK, INK2 = '#257de0', '#f47230', '#00b894', '#ec4646', '#c9c9c9', '#191919', '#666666'
    plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GREY, 'axes.labelcolor': INK2, 'xtick.color': INK2,
                         'ytick.color': INK2, 'axes.spines.top': False, 'axes.spines.right': False, 'axes.grid': True,
                         'grid.color': '#eeeeee', 'grid.linewidth': 0.8, 'figure.dpi': 130})
    EV = [(d(e['start']), d(e['end']), {'block': ORANGE, 'race': INK2}.get(e['kind'], RED)) for e in cfg['events']]

    def shade(ax, lo):
        for a, b, c in EV:
            if b >= lo and a <= AS_OF:   # an event still to come isn't on these charts
                ax.axvspan(max(a, lo), min(b, AS_OF), color=c, alpha=0.07, lw=0)

    def title(ax, t): ax.set_title(t, loc='left', fontsize=13, color=INK, fontweight='bold')

    def pmc_chart(lo, fname, label, annotate):
        sel = [p for p in pmc if p['date'] >= lo]
        x = [p['date'] for p in sel]
        fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(11, 7.6), sharex=True, gridspec_kw={'height_ratios': [3, 1.3, 1.1]})
        a1.plot(x, [p['ctl'] for p in sel], color=BLUE, lw=2, label='Fitness (CTL, 42d)')
        a1.plot(x, [p['atl'] for p in sel], color=ORANGE, lw=1.2, alpha=0.85, label='Fatigue (ATL, 7d)')
        a1.axhline(cfg['goal']['ctl'], color=INK2, lw=0.8, ls=':')
        a1.set_ylabel('TSS / day'); title(a1, label); a1.legend(loc='upper left', frameon=False)
        top = max(p['atl'] for p in sel) * 1.05 or 1
        a1.set_ylim(0, top)
        if annotate:
            mks = [(d(mk['date']), mk['name']) for mk in cfg['markers'] if d(mk['date']) >= lo] + [(AS_OF, 'Today')]
            for i, (dd, txt) in enumerate(mks):
                if dd in P:
                    v = P[dd]['ctl']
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
                shade(ax, lo)
        a3.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, fname)); plt.close(fig)

    cs = d(cfg['chart_start'])
    if cs > AS_OF:   # a past date analysed again: the half year before it
        cs = AS_OF - timedelta(days=182)
    pmc_chart(cs, 'pmc_recent.png', f'Performance Management Chart: {cs:%b %Y} to {AS_OF:%d %b %Y}', True)
    pmc_chart(date(AS_OF.year - 7, 1, 1), 'pmc_long_term.png', 'Performance Management Chart: long term', False)

    # weekly hours, stacked by sport group (groups with no hours in the range are left out)
    wk0 = cs - timedelta(days=cs.weekday())
    allw, w = [], wk0
    while w <= AS_OF:
        allw.append(w); w += timedelta(days=7)
    fig, ax = plt.subplots(figsize=(11, 3.6))
    bottom = [0.0] * len(allw)
    for g, col in zip(GROUPS, (BLUE, ORANGE, AQUA, GREY, '#8e7cc3')):
        hrs = [weekly[w]['h'][g] if w in weekly else 0 for w in allw]
        if any(hrs):
            ax.bar(allw, hrs, width=5, bottom=bottom, color=col, label=GROUP_LABELS[g], edgecolor='white', lw=0.6)
            bottom = [b + x for b, x in zip(bottom, hrs)]
    title(ax, 'Weekly training hours by sport'); ax.legend(frameon=False, loc='upper left', ncol=5)
    ax.set_ylim(0, max(bottom + [0]) * 1.15 + 1); shade(ax, cs)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
    fig.tight_layout(); fig.savefig(os.path.join(CH, 'weekly_hours.png')); plt.close(fig)

    # power curves, one chart per sport with power (first 3 windows + last28 if present; fixed colour order)
    for g, curves in pc.items():
        fig, ax = plt.subplots(figsize=(8, 4.2))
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
        ax.yaxis.set_minor_formatter(mticker.NullFormatter())
        ax.set_yticks([150, 200, 300, 500, 800, 1200]); ax.set_yticklabels(['150', '200', '300', '500', '800', '1200'])
        ax.set_ylabel('Best average power (W)')
        title(ax, 'Power-duration curve' if g == 'bike' else f'{GROUP_LABELS[g]}: power-duration curve')
        if ax.get_legend_handles_labels()[0]:   # no power data from any source: no lines, so no legend
            ax.legend(frameon=False)
        fig.tight_layout(); fig.savefig(os.path.join(CH, 'power_curve.png' if g == 'bike' else f'power_curve_{g}.png'))
        plt.close(fig)

    # EF, one chart per sport (bike: efficiency_factor.png, as before)
    lo = AS_OF - timedelta(days=540)
    recent = AS_OF - timedelta(days=28)
    for g, series in ef.items():
        e = [(x, v, s) for x, v, s in series if x >= lo]
        groups = [s for s in ('outdoor', 'indoor', '') if any(r[2] == s for r in e)]   # rides by setting (ADR 0039)
        split = len(groups) > 1
        what, axis, headline = EF_TEXT[g]
        fig, ax = plt.subplots(figsize=(11, 3.6))
        by = res.metrics['ef'][g].get('by_setting') or {}
        for s in groups or ['']:
            old, new = [r for r in e if r[2] == s and r[0] <= recent], [r for r in e if r[2] == s and r[0] > recent]
            color = AQUA if split and s == 'indoor' else BLUE
            ax.plot([r[0] for r in old], [r[1] for r in old], 'o', color=color, ms=5, alpha=0.75,
                    label=s.capitalize() if split else what)
            ax.plot([r[0] for r in new], [r[1] for r in new], 'o', color=color if split else ORANGE, ms=8, mec='white',
                    mew=1.2, label=None if split else 'Last 28 days')
            med = by[s]['baseline_median'] if s in by else statistics.median(ef_base[g]) if ef_base[g] else None
            if med is not None:
                ax.axhline(med, color=color, lw=1, ls='--')
                ax.text(e[0][0] if e else lo, med + 0.03, f"  {cfg['baseline_window']['name']} median{' ' + s if split else ''} {med:.2f}",
                        fontsize=9, color=INK2)
        ax.set_ylabel(axis); title(ax, headline)
        ax.legend(frameon=False, loc='upper left', bbox_to_anchor=(0.62, 1.16), ncol=2); shade(ax, lo)
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
        fig.tight_layout()
        fig.savefig(os.path.join(CH, 'efficiency_factor.png' if g == 'bike' else f'efficiency_factor_{g}.png'))
        plt.close(fig)

    # HRV
    h = [x for x in hrv if x[0] >= AS_OF - timedelta(days=180)]
    if h:
        fig, ax = plt.subplots(figsize=(11, 3.4))
        ax.fill_between([x[0] for x in h], [x[3] or 0 for x in h], [x[4] or 0 for x in h], color=AQUA, alpha=0.15,
                        lw=0, label='Baseline band (source)')
        ax.plot([x[0] for x in h if x[1]], [x[1] for x in h if x[1]], 'o', color=GREY, ms=3.5, label='Nightly HRV')
        ax.plot([x[0] for x in h if x[2]], [x[2] for x in h if x[2]], color=BLUE, lw=2, label='7-day average')
        ax.set_ylabel('HRV (ms)'); title(ax, 'Overnight HRV: recovery status')
        ax.legend(frameon=False, loc='lower left', ncol=3); shade(ax, h[0][0])
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%d %b'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, 'hrv.png')); plt.close(fig)

    # resting HR: last 365 days, daily dots + 7-day rolling mean, baseline-window mean as reference
    if rhr:
        lo = AS_OF - timedelta(days=364)
        r = [(dd, v) for dd, v in rhr if dd >= lo]
        roll = []
        for dd, _ in r:
            win = [v for d2, v in r if dd - timedelta(days=6) <= d2 <= dd]
            roll.append((dd, statistics.mean(win)))
        fig, ax = plt.subplots(figsize=(11, 3.4))
        ax.plot([x[0] for x in r], [x[1] for x in r], 'o', color=GREY, ms=3, label='Daily resting HR')
        ax.plot([x[0] for x in roll], [x[1] for x in roll], color=BLUE, lw=2, label='7-day average')
        bw = cfg['baseline_window']
        bv = [v for dd, v in rhr if d(bw['start']) <= dd <= d(bw['end'])]
        if bv:
            ax.axhline(statistics.mean(bv), color=BLUE, lw=1, ls='--')
            ax.text(lo, statistics.mean(bv) - 1.2, f"  {bw['name']} avg {statistics.mean(bv):.1f}", fontsize=9,
                    color=INK2, va='top')
        ax.set_ylabel('bpm'); title(ax, 'Resting heart rate (lower = fitter / better recovered)')
        ax.legend(frameon=False, loc='upper left', ncol=2); shade(ax, lo)
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %y'))
        fig.tight_layout(); fig.savefig(os.path.join(CH, 'resting_hr.png')); plt.close(fig)
