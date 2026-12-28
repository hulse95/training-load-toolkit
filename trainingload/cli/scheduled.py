"""What the Windows Task Scheduler starts each day: python -m trainingload.cli.scheduled <data folder> <log>. It is tl schedule run,
for a program with no environment of its own and no window to say anything in (cli/schedulers.py)."""
import os, sys

from trainingload.platform import files


def main(argv):
    root, log = argv
    os.environ['TRAININGLOAD_ROOT'] = root
    with files.open_log(log) as out:
        sys.stdout = sys.stderr = out
        from trainingload.cli import run, tl   # after the log is there, so a broken import is said in it
        run(tl.main, ['schedule', 'run'])


if __name__ == '__main__':
    main(sys.argv[1:])
