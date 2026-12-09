"""Independent, CPU-bound work in worker processes, results in input order.

Reading a large export (thousands of FIT files) or converting many extracts is pure Python, so threads don't help
(the GIL); processes do. Results come back in the order of the inputs, so whatever is built from them is the same
as a serial run. Below `min_items`, with one worker, or inside a worker already (a pool can't start a pool), the
work runs here, serially, through `local` if given (e.g. one that reuses an open file).

TRAININGLOAD_WORKERS sets the number of processes (1: always serial). Default: the CPUs, at most MAX_WORKERS.
fn must be a module-level function and items picklable: workers are started fresh (spawn), as on macOS and Windows.
"""
import multiprocessing, os
from concurrent.futures import ProcessPoolExecutor

MAX_WORKERS = 8


def workers():
    v = os.environ.get('TRAININGLOAD_WORKERS', '').strip()
    if v.isdigit():
        return max(1, int(v))
    return max(1, min(os.cpu_count() or 1, MAX_WORKERS))


def in_worker():
    return multiprocessing.parent_process() is not None


def runs_in_parallel(n_items, min_items):
    return n_items >= min_items and workers() > 1 and not in_worker()


def map_ordered(fn, items, min_items=2, chunksize=1, local=None):
    """Yield fn(item) for each item, in order. Stopping early cancels the work not yet started."""
    items = list(items)
    if not runs_in_parallel(len(items), min_items):
        f = local or fn
        for x in items:
            yield f(x)
        return
    ex = ProcessPoolExecutor(max_workers=min(workers(), len(items)), mp_context=multiprocessing.get_context('spawn'))
    try:
        yield from ex.map(fn, items, chunksize=chunksize)
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
