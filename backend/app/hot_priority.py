"""Small, process-local admission controls. No item or hero data goes to telemetry."""
import asyncio
from collections import deque
from copy import deepcopy
import queue
import threading
import time

_until = 0.0
_lock = threading.Lock()
_phases = {k:deque(maxlen=256) for k in ("local","network","ai","pob")}


def foreground():
    global _until
    with _lock:
        _until = max(_until, time.monotonic() + .35)


def idle_for(seconds):
    return time.monotonic() >= _until + seconds


def foreground_busy():
    return time.monotonic() < _until


async def wait_for_idle():
    while foreground_busy():
        await asyncio.sleep(.05)


class Latest(queue.Queue):
    """Single waiting slot. A producer never waits behind a slow consumer."""
    def __init__(self):
        super().__init__(maxsize=1)

    def put(self, item, block=True, timeout=None):
        with self.not_full:
            if self._qsize():
                self._get()
                self.unfinished_tasks -= 1
            self._put(item)
            self.unfinished_tasks += 1
            self.not_empty.notify()


async def measured(stage, operation):
    start = time.perf_counter()
    # Lazy factories avoid an unawaited inner coroutine if an AI task is
    # cancelled before its very first turn on the event loop.
    cancelled=False
    failed=False
    try:
        return await (operation() if callable(operation) else operation)
    except asyncio.CancelledError:
        cancelled=True
        raise
    except Exception:
        failed=True
        raise
    finally:
        if not cancelled:
            with _lock:
                _phases[stage].append((round(1000*(time.perf_counter()-start),2),failed))


def samples():
    with _lock:
        return {k:[ms for ms,failed in rows if not failed] for k,rows in _phases.items()}


def runtime(metric):
    with _lock:
        rows={key:list(values) for key,values in _phases.items()}
    return {k:dict(metric([ms for ms,_ in v]),failed=sum(error for _,error in v)) for k,v in rows.items()}


# Only the overlay's most recent comparison can still be displayed. Never
# enqueue all stale calls in the default executor waiting on the same PoB lock.
_lanes = {}


async def _run(scope, jobs):
    try:
        while jobs:
            key = next(iter(jobs))
            future, fn = jobs[key]
            try:
                result = await measured("pob", asyncio.to_thread(fn, *key))
                future.set_result(result)
            except Exception as exc:
                future.set_exception(exc)
                future.exception()
            finally:
                if not future.done():
                    future.cancel()
                jobs.pop(key)
    finally:
        _lanes.pop(scope,None)
        for future,_ in jobs.values():
            future.cancel()


async def compare(fn, xml, item):
    loop = asyncio.get_running_loop()
    if loop not in _lanes:
        jobs = {}
        _lanes[loop] = jobs, loop.create_task(_run(loop,jobs))
    jobs,_ = _lanes[loop]
    key = (xml,item)
    if len(jobs)==2 and next(reversed(jobs))!=key:
        # Complete the superseded caller, whose comparison ticket is stale.
        _,(old,_) = jobs.popitem()
        old.set_result(None)
    if key not in jobs:
        jobs[key] = (loop.create_future(),fn)
    return deepcopy(await asyncio.shield(jobs[key][0]))
