"""The page tl fit compare --report writes (ADR 0055): one HTML file, readable offline, with the result of a device
comparison in it and the same charts and tables the dashboard shows under tl serve (page/js/fitcompare.js). It has
no position and no serial number, as the result hasn't."""
import html, json, os

JS = os.path.join(os.path.dirname(__file__), 'page', 'js', 'fitcompare.js')
CSS = """
:root { color-scheme: light dark; --fg: #1d2330; --muted: #5b6474; --bg: #fff; --line: #d9dde5; --band: rgba(42,111,219,.15); }
@media (prefers-color-scheme: dark) { :root { --fg: #e7eaf0; --muted: #9aa3b2; --bg: #14171d; --line: #333a46; } }
body { font: 15px/1.45 system-ui, -apple-system, Segoe UI, sans-serif; color: var(--fg); background: var(--bg); margin: 0 auto; max-width: 1100px; padding: 24px; }
h1 { font-size: 1.4rem; margin: 0 0 4px; } h3 { margin: 22px 0 8px; font-size: 1.05rem; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; } th, td { padding: 4px 8px; border-bottom: 1px solid var(--line); text-align: left; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; } .scroll { overflow-x: auto; }
.btn { font: inherit; padding: 3px 10px; border: 1px solid var(--line); border-radius: 6px; background: transparent; color: inherit; cursor: pointer; }
.fc-muted, .muted { color: var(--muted); } .fc-files { list-style: none; padding: 0; margin: 8px 0; } .fc-files li { margin: 2px 0; } .fc-notes { margin: 4px 0 10px; padding-left: 18px; color: var(--muted); }
.fc-key { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; vertical-align: middle; }
.fc-tools { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin: 10px 0; }
.fc-fig { margin: 10px 0 4px; } .fc-fig figcaption { font-size: .9rem; margin-bottom: 2px; }
.fc-svg { width: 100%; height: auto; display: block; touch-action: none; cursor: crosshair; user-select: none; }
.fc-line { fill: none; stroke-width: 1.4; } .fc-grid { stroke: var(--line); } .fc-tick { fill: var(--muted); font-size: 11px; }
.fc-cursor { stroke: var(--muted); stroke-dasharray: 3 3; } .fc-band { fill: var(--band); } .fc-read { font-size: .82rem; min-height: 1.2em; }
"""


def page(result):
    """The HTML of the report for a compare result."""
    with open(JS, encoding='utf-8') as fh:
        js = fh.read()
    data = json.dumps(result, ensure_ascii=False).replace('<', '\\u003c')   # every <: no name can end or bend the script
    title = 'Devices compared: ' + ', '.join(f['device'] for f in result['files'])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><h1>{html.escape(title)}</h1>
<p class="muted">Written by tl fit compare on this computer from your own files. No position or serial number is in it.</p>
<main id="fc"></main>
<script>const FC_RESULT = {data};</script>
<script>{js}
document.getElementById('fc').append(...fcView(FC_RESULT));</script>
</body></html>
"""
