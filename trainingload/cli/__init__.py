"""Composition root: parses arguments, wires paths + config into the use cases, prints results.
The only layer that prints or exits; every other layer returns values or raises ToolkitError."""
import os, sys

from trainingload.platform.errors import ToolkitError


def run(main, argv=None):
    """Call main(argv); a ToolkitError becomes its message (and details) on stderr and exit status 1.
    Everything this process creates (files, folders, charts, zips) is readable by its owner only: it is health data."""
    os.umask(0o077)
    # piped, Windows before Python 3.15 would use an encoding that lacks most letters
    encoding = dict(encoding='utf-8') if os.name == 'nt' and 'PYTHONIOENCODING' not in os.environ else {}
    if encoding and hasattr(sys.stdin, 'reconfigure'):
        sys.stdin.reconfigure(**encoding)
    for s in (sys.stdout, sys.stderr):   # a mark or a name this terminal's encoding lacks shows as ?, not a crash
        if hasattr(s, 'reconfigure'):
            s.reconfigure(errors='replace', **encoding)
    try:
        return main(argv)
    except ToolkitError as e:
        print(f'Error: {e}', file=sys.stderr)
        for line in e.details:
            print(f'  - {line}', file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):   # Ctrl-C, or Ctrl-D where something was asked
        print('\nStopped.', file=sys.stderr)
        sys.exit(130)
    except BrokenPipeError:   # output piped into something that stopped reading (e.g. | head): not an error
        sys.stderr.close()
        sys.exit(0)
