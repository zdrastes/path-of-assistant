"""One in-flight search per set of filters, inside the existing trade budget."""
import asyncio
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import json

background = ContextVar("background_trade", default=False)
_active = ContextVar("active_trade", default=None)
_queues = {}


@dataclass
class Job:
    future: asyncio.Future
    run: object
    low: bool
    readers: int = 0


def abandoned():
    job = _active.get()
    return job is not None and not job.readers


async def _drain(scope, jobs):
    try:
        while jobs:
            key = min(jobs, key=lambda k: jobs[k].low)
            job = jobs[key]
            token = _active.set(job)
            try:
                if job.readers:
                    job.future.set_result(await job.run())
                else:
                    job.future.cancel()
            except Exception as exc:
                job.future.set_exception(exc)
                job.future.exception()  # All consumers may have left while waiting on HTTP.
            finally:
                _active.reset(token)
                jobs.pop(key)
    finally:
        _queues.pop(scope, None)
        for job in jobs.values():
            job.future.cancel()


async def shared(spec, guard, client, data, run):
    loop = asyncio.get_running_loop()
    scope = (loop, id(guard))
    normalized = dict(spec)
    for field in ("stats", "required_stats"):
        if isinstance(spec.get(field), list):
            normalized[field] = sorted(spec[field], key=lambda v: json.dumps(v, sort_keys=True, default=str))
    key = (id(client), id(data), json.dumps(normalized, sort_keys=True, default=str))
    jobs = _queues.setdefault(scope, {})
    if not jobs:
        # Keep a strong reference to the worker until the last queued request finishes.
        worker = loop.create_task(_drain(scope, jobs))
        _workers.add(worker)
        worker.add_done_callback(_workers.discard)
    if key not in jobs:
        jobs[key] = Job(loop.create_future(), run, background.get())
    job = jobs[key]
    job.low &= background.get()
    job.readers += 1
    try:
        return deepcopy(await asyncio.shield(job.future))
    finally:
        job.readers -= 1


_workers = set()
