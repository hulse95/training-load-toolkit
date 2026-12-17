"""The terminal's grammar: marks, colour, sections, tables, checklists, a closing footer, a live status line with a
progress meter, and a yes/no prompt. Ported from Ultraroute's scripts/lib/term.mjs, progress.mjs and prompts.mjs, so
the two tools read the same way; formatting matches their shared fixtures (tests/test_term.py).

Everything degrades by itself: colour only on a terminal and without NO_COLOR; unicode marks and bars unless
NO_UNICODE, NO_COLOR or TERM=dumb; the live line only on a terminal (otherwise progress is a line now and then).
So an agent or a pipe gets plain, stable text, and --json output (stdout) never carries any of it.
"""
import json, math, os, sys, threading, time

from trainingload.platform.errors import ToolkitError

RESET = '\x1b[0m'
MARK = {'ok': '✓', 'warn': '!', 'fail': '✗', 'step': '▸', 'bullet': '•', 'add': '+', 'same': '=', 'info': '·'}
ASCII_MARK = {'ok': '+', 'warn': '!', 'fail': 'x', 'step': '>', 'bullet': '-', 'add': '+', 'same': '=', 'info': '.'}
MARK_COLOR = {'ok': '32', 'warn': '33', 'fail': '31', 'step': '36'}
FRAMES = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'


def _round(x):
    return math.floor(x + 0.5)   # JavaScript's Math.round, so outputs match term.mjs (Python rounds halves to even)


def _isatty(stream):
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def color_enabled(stream=None):
    return not os.environ.get('NO_COLOR') and _isatty(stream or sys.stdout)


def unicode_enabled():
    if os.environ.get('NO_UNICODE') or os.environ.get('TERM') == 'dumb' or os.environ.get('NO_COLOR'):
        return False
    try:   # an encoding without them (Windows' cp1252, say) gets the ASCII ones
        (''.join(MARK.values()) + FRAMES + '▕█░▏─').encode(getattr(sys.stdout, 'encoding', None) or 'utf-8')
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def paint(code, s, stream=None, color=None):
    on = color_enabled(stream) if color is None else color
    return f'\x1b[{code}m{s}{RESET}' if on else str(s)


def mark(level, stream=None, color=None):
    glyph = (MARK if unicode_enabled() else ASCII_MARK).get(level) or (MARK if unicode_enabled() else ASCII_MARK)['bullet']
    code = MARK_COLOR.get(level)
    return paint(code, glyph, stream, color) if code else glyph


# ---------------------------------------------------------------- formats (term.mjs, same fixtures)
def format_duration(sec, seconds=False):
    """15s, 2m 03s, 1h 05m (1h 05m 00s with seconds=True); '?' for nothing usable."""
    if sec is None or not math.isfinite(sec) or sec < 0:
        return '?'
    s = _round(sec)
    if s < 60:
        return f'{s}s'
    m = s // 60
    if m < 60:
        return f'{m}m {s % 60:02d}s'
    h = m // 60
    return f'{h}h {m % 60:02d}m {s % 60:02d}s' if seconds else f'{h}h {m % 60:02d}m'


def format_bytes(n):
    if n is None or not math.isfinite(n) or n < 0:
        return '?'
    for div, unit, dp in ((1024 ** 3, 'GB', 2), (1024 ** 2, 'MB', 0), (1024, 'KB', 0)):
        if n >= div:
            return f'{n / div:.{dp}f} {unit}'
    return f'{n:.0f} B'


def render_bar(pct, width=20, ascii=False):
    p = max(0, min(100, pct if isinstance(pct, (int, float)) and math.isfinite(pct) else 0))
    filled = _round(p / 100 * width)
    empty = max(0, width - filled)
    return f"[{'#' * filled}{'-' * empty}]" if ascii else f"▕{'█' * filled}{'░' * empty}▏"


def format_meter(label=None, pct=None, done=None, total=None, elapsed=None, eta=None, eta_rough=False, width=20,
                 ascii=None):
    """'stage 2/4 · ▕██████░░░░▏ 62% · ~24m 00s left · 1h 05m 03s elapsed'. No eta, no time-left segment: nothing
    to project from is never made up."""
    head = [label] if label else []
    fin = lambda v: isinstance(v, (int, float)) and math.isfinite(v)
    if not fin(pct) and fin(done) and fin(total) and total > 0:
        head.append(f'[{done}/{total}]')
    parts = [' '.join(head)] if head else []
    if fin(pct):
        use_ascii = (not unicode_enabled()) if ascii is None else ascii
        c = max(0, min(100, pct))
        parts.append(f'{render_bar(c, width, use_ascii)} {_round(c)}%')
    if fin(eta) and eta >= 0:
        parts.append(f"~{format_duration(eta)} left{' (rough)' if eta_rough else ''}")
    if fin(elapsed):
        parts.append(f'{format_duration(elapsed, seconds=True)} elapsed')
    return ' · '.join(parts)


def rule(width=None, max_width=78):
    n = max(8, min(max_width, width if width else 78))
    return ('─' if unicode_enabled() else '-') * n


def should_emit(last_pct, pct, last_at, now, live):
    """progress.mjs: a live line redraws at most every 0.2 s; a log gets a line per 10% or every 3 s."""
    dt = now - (last_at if last_at is not None else -math.inf)
    if live:
        return dt >= 0.2
    return pct - (last_pct if last_pct is not None else -math.inf) >= 10 or dt >= 3


# ---------------------------------------------------------------- the live status line (progress.mjs)
class StatusLine:
    """One line at the bottom that redraws in place (a spinner and render()'s text), on a terminal only. Lines
    printed meanwhile go above it (print_above)."""

    def __init__(self, stream, live=None):
        self.stream = stream
        self.live = (_isatty(stream) and not os.environ.get('NO_COLOR')) if live is None else live
        self._render, self._thread, self._stop, self._frame, self._drawn = None, None, threading.Event(), 0, False
        self._lock = threading.Lock()

    def _width(self):
        try:
            return os.get_terminal_size(self.stream.fileno()).columns - 1
        except (OSError, AttributeError, ValueError):
            return 79

    def _clear(self):
        if self.live and self._drawn:
            self.stream.write('\r\x1b[2K')
            self._drawn = False

    def _draw(self):
        if self.live and self._render:
            line = f'{FRAMES[self._frame % len(FRAMES)] if unicode_enabled() else "-"} {self._render() or "starting…"}'
            self.stream.write(line[:self._width()])
            self.stream.flush()
            self._drawn = True

    def start(self, render):
        self._render = render
        if not self.live or self._thread:
            return
        self._stop.clear()

        def loop():
            while not self._stop.wait(0.2):
                with self._lock:
                    self._frame += 1
                    self._clear()
                    self._draw()
        with self._lock:
            self._draw()
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def print_above(self, fn):
        if not self.live or not self._render:
            fn()
            return
        with self._lock:
            self._clear()
            fn()
            self._draw()

    def stop(self):
        if self._thread:
            self._stop.set()
            self._thread.join()
            self._thread = None
        with self._lock:
            self._clear()
            self._render = None
        if self.live:
            self.stream.flush()


# ---------------------------------------------------------------- the reporter (createReporter)
class Reporter:
    """Everything tl says goes through one of these. write(line) is the sink (a stream's, or a test host's say);
    stream is only asked whether it is a terminal."""

    def __init__(self, stream=None, write=None, color=None):
        self.stream = stream or sys.stdout
        self.color = color_enabled(self.stream) if color is None else color
        self._write = write or (lambda line: (self.stream.write(line + '\n'), self.stream.flush()))
        self.status = None

    def _emit(self, line):
        if self.status:
            self.status.print_above(lambda: self._write(line))
        else:
            self._write(line)

    def _p(self, code, s):
        return paint(code, s, color=self.color)

    def mark(self, level):
        return mark(level, color=self.color)

    # plain lines
    def say(self, msg=''):
        self._emit(str(msg))

    def detail(self, msg, indent=2):
        self._emit(f"{' ' * indent}{msg}" if msg else '')

    # marked events
    def info(self, msg):
        self._emit(f"{self.mark('info')} {msg}")

    def ok(self, msg):
        self._emit(f"{self.mark('ok')} {msg}")

    def warn(self, msg):
        self._emit(f"{self.mark('warn')} {msg}")

    def fail(self, msg):
        self._emit(f"{self.mark('fail')} {msg}")

    def step(self, msg):
        self._emit(f"{self.mark('step')} {msg}")

    # structure
    def section(self, title):
        self._emit('')
        self._emit(self._p('1', title))

    def rule(self):
        self._emit(self._p('2', rule()))

    def facts(self, pairs, indent=2):
        rows = [(str(k), v) for k, v in pairs if v not in (None, '')]
        w = max((len(k) for k, _ in rows), default=0)
        for k, v in rows:
            self._emit(f"{' ' * indent}{self._p('2', k.ljust(w))}  {v}")

    def table(self, rows, head=None, align=(), indent=2):
        allr = ([head] if head else []) + [list(r) for r in rows]
        if not allr:
            return
        cols = max(len(r) for r in allr)
        widths = [max(len(str(r[c]) if c < len(r) and r[c] is not None else '') for r in allr) for c in range(cols)]
        right = lambda c: c < len(align) and align[c] == 'right'

        def render(r):
            cells = [str(r[c]) if c < len(r) and r[c] is not None else '' for c in range(cols)]
            return (' ' * indent + '  '.join(x.rjust(widths[c]) if right(c) else x.ljust(widths[c])
                                             for c, x in enumerate(cells))).rstrip()
        if head:
            self._emit(self._p('1', render(head)))
            self._emit(' ' * indent + self._p('2', '  '.join(('─' if unicode_enabled() else '-') * n for n in widths)))
        for r in rows:
            self._emit(render(r))

    def checklist(self, items):
        """items: dicts with name, detail, level (ok|warn|fail|info) and an optional fix shown under it."""
        w = max((len(i.get('name') or '') for i in items), default=0)
        for i in items:
            self._emit(f"  {self.mark(i.get('level', 'info'))} {(i.get('name') or '').ljust(w)}  {i.get('detail') or ''}".rstrip())
            if i.get('fix'):
                self._emit(f"      {self.mark('step')} {i['fix']}")

    def footer(self, headline, level='ok', facts=(), next=None):
        """The closing block: a rule, the outcome, then the facts that matter and what to do next."""
        self.rule()
        self._emit(f"{self.mark(level)} {self._p('1', headline)}")
        self.facts(list(facts) + ([('next', next)] if next else []))

    # long work
    def progress(self, label, total=None):
        """A callable progress(done[, total]) for a long job: a live meter with time left on a terminal, else a line
        per 10% (or 3 s). Call .done() when finished. Usable as a context manager."""
        return Progress(self, label, total)

    def waiting(self, label, timeout=None):
        """A live 'label · 2m 08s elapsed' line while blocking on something outside (a download)."""
        return Progress(self, label, None, timeout=timeout)


class Progress:
    QUIET_S = 2.0   # without a terminal, progress lines start only once a job has run this long
    def __init__(self, rep, label, total, timeout=None):
        self.rep, self.label, self.total, self.timeout = rep, label, total, timeout
        self.done_n, self.t0, self._last = 0, time.monotonic(), (None, None)
        self.line = None
        if rep.status is None:   # one live line at a time; a nested job reports through its parent's
            line = StatusLine(rep.stream)
            if line.live:
                self.line, rep.status = line, line
                line.start(self.render)

    def render(self):
        el = time.monotonic() - self.t0
        if self.total:
            pct = 100 * self.done_n / self.total
            eta = el / self.done_n * (self.total - self.done_n) if self.done_n and el > 2 else None
            return format_meter(f'{self.label} [{self.done_n}/{self.total}]', pct=pct, eta=eta, elapsed=el)
        if self.timeout:
            return format_meter(self.label, elapsed=el) + f' (up to {format_duration(self.timeout)})'
        return format_meter(self.label, elapsed=el)

    def __call__(self, done, total=None, label=None):
        self.done_n, self.total, self.label = done, total or self.total, label or self.label
        if self.line or not self.total:
            return
        pct, now = 100 * done / self.total, time.monotonic()
        if now - self.t0 < self.QUIET_S:   # a quick job says nothing until it's done
            return
        if should_emit(self._last[0], pct, self._last[1], now, False) and done < self.total:
            self._last = (pct, now)
            self.rep.detail(self.render())

    def done(self):
        if self.line:
            self.line.stop()
            self.rep.status = None
            self.line = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.done()


def reporter_for(host):
    """The host's Reporter, or one that writes through host.say (test hosts, other front ends): same text, no
    colour, no live line."""
    rep = getattr(host, 'reporter', None)
    return rep if isinstance(rep, Reporter) else Reporter(stream=_NoTTY(), write=host.say, color=False)


class _NoTTY:
    def isatty(self):
        return False


# ---------------------------------------------------------------- prompts (prompts.mjs)
def interactive():
    """Someone at a terminal to ask (stdin and stdout both a TTY): agents and scripts are not."""
    return _isatty(sys.stdin) and _isatty(sys.stdout)


def confirm(question, default=False, stream=None, read=input):
    """Ask yes/no on a terminal. Without one there is nobody to ask: raises, so a script passes an explicit flag."""
    if not _isatty(sys.stdin):
        raise RuntimeError('no terminal to ask on')
    try:
        raw = read(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except EOFError:   # Ctrl-D: no answer is not a yes
        return False
    return default if raw == '' else raw in ('y', 'yes')


def emit_json(obj):
    """The one machine-readable result of a --json command, on stdout."""
    print(json.dumps(obj, indent=1, default=str))


def emit_failure(e, **extra):
    """The same for a command that failed, once: the error is marked, so tl's main doesn't report it again."""
    if getattr(e, 'reported', False):
        return
    said = e.as_dict() if isinstance(e, ToolkitError) else dict(error=f'{type(e).__name__}: {e}', code='internal', details=[])
    emit_json(dict(ok=False, **extra, **said))
    e.reported = True
