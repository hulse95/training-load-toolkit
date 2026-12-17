"""tl export: the athlete's data in one zip, to read or to take elsewhere (ADR 0045)."""
from trainingload.cli import term
from trainingload.cli.term import emit_json
from trainingload.ops import export


def cmd_export(p, a, host):
    ui = term.reporter_for(host)
    with ui.progress('exporting') as prog:
        r = export.export(p, a.folder, tables_only=a.tables_only, progress=prog)
    if a.json:
        return emit_json(dict(ok=True, **r))
    ui.ok(f"Exported to {r['path']} ({r['bytes'] / 1e6:.1f} MB)")
    ui.info(f"{len(r['tables'])} tables, " + ', '.join(f'{n:,} files in {k}/' for k, n in r['files'].items() if k not in ('training', 'sources')))
    ui.info('Open README.html inside it to see what everything is.')
    ui.warn('It is health data and is not encrypted.' + (' The original files can hold GPS tracks, including where you live: use '
            '--tables-only for a copy to share.' if r['originals'] else ' It still has your notes, events (illness and injury too) and settings in your-files/: read them before you share it.'))
    return None
