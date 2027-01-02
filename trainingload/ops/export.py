"""tl export: everything the toolkit holds about the athlete, in one zip they can read and take elsewhere (ADR 0045).

  README.html        what is inside and what each column means, for a person
  datapackage.json   the same for software (Data Package v2, datapackage.org)
  training/*.csv     what the analysis made of the data: one row per session, day, week, night
  sources/*.csv      every source's own record, before anything is merged or corrected
  your-files/        what the athlete wrote: events, corrections, settings, plans, notes
  samples/           second by second, one CSV per activity, with an index
  originals/         the files as they were imported (they can hold GPS tracks)

The contents follow the toolkit's own definitions, so an export grows with them: the run's tables (runs.TABLES), the
fields and daily datasets of domain/schema.py, the files backup.own_files lists, whatever channels the samples have.
domain/dictionary.py says what each table and column means. tests/test_export.py fails if something new is neither
exported nor listed here as left out, or has no description.

VERSION is the layout's: a table or column added is a minor version, one renamed, removed or redefined a major one.
"""
import csv, hashlib, html, io, itertools, json, os

from trainingload.athlete import alcohol, injuries, lab_tests
from trainingload.analysis import runs
from trainingload.domain import dictionary, measures
from trainingload.ingestion import backup, takeout
from trainingload.platform import clock, files
from trainingload.platform.errors import DataError

VERSION = '1.9.0'
PROFILE = 'https://datapackage.org/profiles/2.0/datapackage.json'
TABLE_PROFILE = 'https://datapackage.org/profiles/2.0/tableschema.json'

# the run's tables, by their name in an export
RUN_TABLES = {'activities': 'activities', 'daily': 'daily_load', 'weekly': 'weekly_summary', 'ef': 'aerobic_efficiency',
              'power_curve': 'power_curve', **{k: m.table for k, m in measures.DAILY.items()},
              'events': 'events', 'event_links': 'event_activities', 'checks': 'data_checks', 'zones': 'time_in_zones',
              'durability': 'durability', 'heat': 'heat_exposure'}
RUN_TABLES_LEFT_OUT = {'recent': 'the last rows of activities, with fields that are in sources/activities.csv'}
# every folder and file of Paths: where its contents go, or why they don't
PLACES = {
    'root': 'the toolkit itself', 'raw': 'originals/', 'extracts': 'originals/', 'master': 'sources/',
    'manifest': 'left out: how the toolkit files its imports; a backup has it',
    'inbox': 'left out: files not imported yet', 'runs': 'training/ (the latest analysis)', 'plans': 'your-files/',
    'serve_link': "left out: tl serve's link while it runs, with its key",
    'dashboard_copy': 'left out: made from the same data', 'config_file': 'your-files/',
    'config_file_before': 'your-files/ (if it is the one in use)', 'events_file': 'your-files/',
    'routes': 'your-files/ (not with --tables-only)', 'event_links_file': 'your-files/', 'activity_corrections_file': 'your-files/', 'data_reviews_file': 'your-files/',
    'availability_file': 'your-files/',
    'calendar_choices_file': 'your-files/', 'calendar_events_file': "left out: your calendar as last read; the calendar itself has it",
    'injuries_file': 'your-files/ (not with --tables-only)', 'lab_tests_file': 'your-files/ (not with --tables-only)', 'alcohol_file': 'your-files/ (not with --tables-only)',
    'dashboard_layout_file': 'your-files/', 'notes': 'your-files/',
    'documents': 'left out: files you put there yourself; copy the folder',
    'fit_files': 'left out: FIT files you put there to edit, and what the FIT tools wrote; copy the folder',
    'history': 'left out: earlier versions of what is in your-files/; a backup has them',
    'change_log': 'your-files/', 'changes_lock': 'left out: empty',
    'schedule_file': 'left out: when the daily refresh last ran',
}
KEYS = {   # table -> (its column, the table it points to, that table's column)
    'event_activities': ('event_id', 'events', 'id'), 'source_power_curves': ('uid', 'source_activities', 'uid'),
    'samples': ('uid', 'source_activities', 'uid'),
}
FOLDERS = (
    ('training', 'What the toolkit makes of your data: sessions with their training load, fitness day by day, weekly totals, sleep and recovery. Start here.'),
    ('sources', "Every source's own records, before anything is merged or corrected. Use these to check or redo the toolkit's work."),
    ('your-files', 'What you wrote yourself, as it is: events, corrections, settings, training plans, notes and the log of changes.'),
    ('samples', 'Second-by-second recordings, one CSV per activity. samples/index.csv lists them.'),
    ('originals', 'The files as they were imported, one folder per import. FIT, TCX and GPX files among them can be uploaded to most platforms.'),
)


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, bool) or v in ('True', 'False'):
        return str(v).lower()
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return ' '.join(map(str, v)) if isinstance(v, (list, tuple)) else v


def _csv(columns, rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator='\n')
    w.writerow(columns)
    w.writerows([_cell(r.get(c)) for c in columns] for r in rows)
    return out.getvalue().encode('utf-8')


class _Package:
    """The zip being written, and what it holds so far."""

    def __init__(self, z):
        self.z, self.resources, self.counts, self.sizes = z, [], {}, {}

    def add(self, name, data):
        self.z.writestr(name, data)
        folder = name.split('/')[0] if '/' in name else ''
        self.counts[folder] = self.counts.get(folder, 0) + 1
        self.sizes[folder] = self.sizes.get(folder, 0) + len(data)

    def table(self, table, path, columns, rows):
        data = _csv(columns, rows)
        self.add(path, data)
        title, about, key = dictionary.TABLES.get(table, (table, '', []))
        s = {'$schema': TABLE_PROFILE, 'fields': [dictionary.field(table, c) for c in columns], 'missingValues': ['']}
        if key:
            s['primaryKey'] = key
        if table in KEYS:
            mine, other, theirs = KEYS[table]
            s['foreignKeys'] = [dict(fields=[mine], reference=dict(resource=other, fields=[theirs]))]
        self.resources.append(dict(name=table, title=title, description=about, path=path, format='csv', mediatype='text/csv',
                                   encoding='utf-8', bytes=len(data), hash='sha256:' + hashlib.sha256(data).hexdigest(),
                                   rows=len(rows), schema=s))


def _samples(pkg, paths, progress):
    index = []
    for uid, channels in takeout.samples(paths, progress):
        cols = list(channels)
        lines = (','.join(_sample(v) for v in row) for row in itertools.zip_longest(*channels.values()))
        path = f"samples/{uid.replace(':', '_')}.csv"
        pkg.add(path, (','.join(cols) + '\n' + '\n'.join(lines) + '\n').encode('utf-8'))
        index.append(dict(uid=uid, file=path, rows=max(map(len, channels.values())), columns=cols))
    pkg.table('samples', 'samples/index.csv', ['uid', 'file', 'rows', 'columns'], sorted(index, key=lambda r: r['uid']))


def _sample(v):
    return '' if v is None else str(v).lower() if isinstance(v, bool) else str(v)


def export(paths, dest_dir, tables_only=False, now=None, progress=None):
    """Write <dest_dir>/training-data_<date>_<time>.zip. tables_only leaves out samples/ and originals/. Returns
    {path, bytes, version, as_of, tables: {name: rows}, files: {folder: count}, locations}."""
    dest_dir = backup.destination(paths, dest_dir)
    now = now or clock.now()
    target = os.path.join(dest_dir, f"training-data_{now.strftime('%Y-%m-%d_%H%M%S')}.zip")
    with takeout.held(paths):
        try:
            run = runs.latest(paths)
        except DataError:   # nothing analysed yet: the sources' records are still theirs to take
            run = None
        own, sources = backup.own_files(paths), takeout.tables(paths)
        if not (own or run or any(rows for _, rows in sources.values())):
            raise DataError('Nothing to export yet.', code='not_found')
        with files.private_zip(target) as z:
            pkg = _Package(z)
            for name, table in RUN_TABLES.items() if run else ():
                if run.has(name):
                    pkg.table(table, f'training/{table}.csv', run.header(name), run.rows(name))
            for table, (columns, rows) in sources.items():
                pkg.table(table, f"sources/{table.removeprefix('source_')}.csv", columns, rows)
            for p, name in own:
                if tables_only and (p in (injuries.file_path(paths), lab_tests.file_path(paths), alcohol.file_path(paths)) or p.startswith(paths.routes + os.sep)):   # the copy to share (ADR 0087, 0096, 0113, 0116)
                    continue
                pkg.add('your-files/' + name.replace(os.sep, '/'), files.read_bytes(p))
            if not tables_only:
                _samples(pkg, paths, progress)
                for name, read in takeout.originals(paths):
                    pkg.add('originals/' + name, read())
            about = dict(made=now.isoformat(timespec='seconds'), as_of=run.as_of if run else None, tables_only=tables_only)
            pkg.add('datapackage.json', json.dumps(_descriptor(pkg, now, about), ensure_ascii=False, indent=1).encode('utf-8'))
            pkg.add('README.html', _readme(pkg, about).encode('utf-8'))
    return dict(path=target, bytes=os.path.getsize(target), version=VERSION, as_of=about['as_of'],
                tables={r['name']: r['rows'] for r in pkg.resources}, files={k: n for k, n in pkg.counts.items() if k},
                originals=not tables_only)


def _descriptor(pkg, now, about):
    return {'$schema': PROFILE, 'name': 'training-data', 'title': 'Training data export', 'version': VERSION,
            'created': now.astimezone().isoformat(timespec='seconds'),
            'description': 'Everything the training-load toolkit holds about one athlete. README.html describes it for people.'
                           + (f" The tables in training/ are from the analysis of {about['as_of']}." if about['as_of'] else ''),
            'resources': pkg.resources}


def _size(n):
    return f'{n / 1e6:.1f} MB' if n >= 1e5 else f'{max(1, round(n / 1e3))} kB'


def _readme(pkg, about):
    e = html.escape
    out = [f"<h1>Your training data</h1><p>Exported {e(about['made'].replace('T', ' at '))}"
           + (f", from the analysis of {e(about['as_of'])}" if about['as_of'] else '') + f'. Format version {VERSION}.</p>',
           '<p class="note"><strong>This is personal health data, and it is not encrypted.</strong> '
           + ('Activity names can say where you were, and <code>your-files/</code> has your notes, events (illness and injury too) and settings; your injury list, lab tests, alcohol log and races’ routes are left out. ' if about['tables_only'] else
              'The files in <code>originals/</code> can hold GPS tracks, which show where you live. ')
           + 'Share it only with people you trust with that.</p>',
           '<h2>What is inside</h2><table class="in"><tr><th>Folder</th><th>Files</th><th>Size</th><th></th></tr>']
    for folder, text in FOLDERS:
        if pkg.counts.get(folder):
            out.append(f'<tr><td><code>{folder}/</code></td><td>{pkg.counts[folder]:,}</td><td>{_size(pkg.sizes[folder])}</td><td>{e(text)}</td></tr>')
    out.append('</table>')
    if about['tables_only']:
        out.append('<p>This is the tables-only export: the second-by-second samples and the original files were left out.</p>')
    out.append('<h2>Using it</h2><ul><li>The CSV files open in Excel, Numbers or Google Sheets. They are UTF-8; if accented letters look '
               'wrong in Excel, use Data, then From Text/CSV.</li><li>An empty cell means nothing was recorded. It never means zero.</li>'
               '<li><code>datapackage.json</code> describes every table for software and AI assistants, in the open Data Package format.</li>'
               '<li>To move to another platform, upload the FIT, TCX and GPX files in <code>originals/</code>, if there are any.</li>'
               '<li>Activities you told the toolkit to forget are in <code>originals/</code> only.</li>'
               '<li>To restore the toolkit itself, use a backup (<code>tl data backup</code>), not this file.</li></ul>'
               '<h2>The tables</h2>')
    for r in pkg.resources:
        rows = ''.join(f"<tr><td><code>{e(f['name'])}</code></td><td>{e(f.get('unit', ''))}</td><td>{e(f.get('description', ''))}</td></tr>"
                       for f in r['schema']['fields'])
        out.append(f"<details><summary><code>{e(r['path'])}</code> {e(r['title'])} ({r['rows']:,} rows)</summary><p>{e(r['description'])}</p>"
                   f'<table><tr><th>Column</th><th>Unit</th><th>What it is</th></tr>{rows}</table></details>')
    if 'samples' in pkg.counts:
        names = [*dict.fromkeys(takeout.CHANNELS.values()), 'power_estimated_w']
        rows = ''.join(f"<tr><td><code>{e(f['name'])}</code></td><td>{e(f.get('unit', ''))}</td><td>{e(f.get('description', ''))}</td></tr>"
                       for f in (dictionary.field('samples', n) for n in names))
        out.append('<details><summary><code>samples/*.csv</code> Columns of the sample files</summary><p>Each file has the columns its '
                   f'activity recorded.</p><table><tr><th>Column</th><th>Unit</th><th>What it is</th></tr>{rows}</table></details>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            '<title>Your training data</title><style>:root{color-scheme:light dark}body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;'
            'margin:2rem auto;padding:0 1rem}table{border-collapse:collapse;margin:.5rem 0}td,th{text-align:left;vertical-align:top;'
            'padding:.25rem .75rem .25rem 0;border-bottom:1px solid #8884}summary{cursor:pointer;padding:.3rem 0}'
            '.in td:nth-child(-n+3){white-space:nowrap}.note{border-left:4px solid #d80;padding-left:.75rem}</style></head><body>' + ''.join(out) + '</body></html>\n')
