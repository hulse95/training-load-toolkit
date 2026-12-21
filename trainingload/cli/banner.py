"""The menu's welcome screen: TRAINING LOAD in pixel letters with a drop shadow, in a frame.
256-colour codes (the Mac's Terminal has them); without colour the same blocks, without Unicode a line of text.
Returns lines; prints nothing."""
from trainingload.cli import term

FONT = {   # 6 rows; '#' a pixel
    'T': ['#####', '..#..', '..#..', '..#..', '..#..', '..#..'],
    'R': ['####.', '#...#', '####.', '#.#..', '#..#.', '#...#'],
    'A': ['.###.', '#...#', '#...#', '#####', '#...#', '#...#'],
    'I': ['###', '.#.', '.#.', '.#.', '.#.', '###'],
    'N': ['#...#', '##..#', '#.#.#', '#..##', '#...#', '#...#'],
    'G': ['.###.', '#....', '#.###', '#...#', '#...#', '.###.'],
    'L': ['#....', '#....', '#....', '#....', '#....', '#####'],
    'O': ['.###.', '#...#', '#...#', '#...#', '#...#', '.###.'],
    'D': ['####.', '#...#', '#...#', '#...#', '#...#', '####.'],
    ' ': ['..', '..', '..', '..', '..', '..'],
}
LETTERS = (159, 123, 117, 81, 75, 39)   # light cyan to blue, top to bottom
SHADOW = 23
FRAME = 244
TITLE = 'TRAINING LOAD'


def word(text):
    """The pixel rows of text, with one column between letters."""
    rows = [''] * 6
    for i, ch in enumerate(text):
        for r in range(6):
            rows[r] += ('.' if i else '') + FONT[ch][r]
    return rows


def letters(text, paint):
    """The word's lines: each pixel a full block, coloured by row, over a shadow one cell down and right."""
    px = word(text)
    h, w = len(px), len(px[0])
    on = lambda r, c: 0 <= r < h and 0 <= c < w and px[r][c] == '#'
    out = []
    for r in range(h + 1):
        line = ''
        for c in range(w + 1):
            line += paint(LETTERS[r], '█') if on(r, c) else paint(SHADOW, '█') if on(r - 1, c - 1) else ' '
        out.append(line)
    return out


def banner(version, width=76, color=None):
    """The welcome screen's lines, each `width` wide; a plain title where there is no Unicode or no room."""
    big_w = len(word(TITLE)[0]) + 1
    if not term.unicode_enabled() or width < big_w + 4:
        return [f'Training load toolkit {version}']
    color = term.color_enabled() if color is None else color
    fg = lambda n, s: f'\x1b[38;5;{n}m{s}\x1b[0m' if color else s
    inner = width - 4
    left = (inner - big_w) // 2
    pad = lambda text, shown: '  ' + text + ' ' * (inner - shown) + '  '
    tag = f'TOOLKIT  {version}'
    lines = [pad(fg(255, 'Welcome to your'), 15),
             *('  ' + ' ' * left + row + ' ' * (inner - big_w - left) + '  ' for row in letters(TITLE, fg)),
             '  ' + ' ' * (inner - len(tag) - left) + fg(255, tag) + ' ' * left + '  ']
    edge = lambda l, r: fg(FRAME, l + '─') + ' ' * (width - 4) + fg(FRAME, '─' + r)
    return [edge('┌', '┐'), *lines, edge('└', '┘')]
