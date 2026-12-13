"""Composition root: parses arguments, wires paths + config into the use cases, prints results.
The only layer that prints or exits; every other layer returns values or raises ToolkitError."""
import os, sys

from trainingload.platform.errors import ToolkitError


def run(main, argv=None):
    """Call main(argv); a ToolkitError becomes its message (and details) on stderr and exit status 1.
    Everything this process creates (files, folders, charts, zips) is readable by its owner only: it is health data."""
    os.umask(0o077)
    try:
        return main(argv)
    except ToolkitError as e:
        print(f'Error: {e}', file=sys.stderr)
        for line in e.details:
            print(f'  - {line}', file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print('\nStopped.', file=sys.stderr)
        sys.exit(130)
    except BrokenPipeError:   # output piped into something that stopped reading (e.g. | head): not an error
        sys.stderr.close()
        sys.exit(0)
