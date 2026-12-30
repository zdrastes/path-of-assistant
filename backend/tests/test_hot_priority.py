import asyncio
import threading

import pytest

from app import hot_priority as priority, panel_worker, trade_queue


def test_timeout_counts_but_cancelled_request_does_not(monkeypatch):
    monkeypatch.setitem(priority._phases,"network",[])
    async def fail(error):
        raise error
    for error in (TimeoutError,asyncio.CancelledError):
        with pytest.raises(error):
            asyncio.run(priority.measured("network",fail(error())))
    assert not priority.samples()["network"]
    from app.appraisal_timings import _metric
    result=priority.runtime(_metric)["network"]
    assert result["count"]==result["failed"]==1


def test_native_latest_and_ocr_skips_foreground_or_stale(monkeypatch):
    q = priority.Latest()
    for i in range(1000):
        q.put(i)
    assert q.qsize()==1 and q.get_nowait()==999
    reader = object.__new__(panel_worker.LatestFrame)
    sent = []
    reader.read = lambda image, label: {"layout":"stash"}
    reader.channel = sent.append
    monkeypatch.setattr(priority,"_until",0)
    priority.foreground()
    reader.process({},None,"test","stash",lambda:True)
    assert not sent
    monkeypatch.setattr(priority,"_until",0)
    valid = iter([True,False])
    reader.process({},None,"test","stash",lambda:next(valid))
    assert not sent
    reader.process({},None,"test","stash",lambda:True)
    assert len(sent)==1


def test_one_running_pob_one_latest_and_duplicate_reader():
    async def run():
        events = []
        gate = threading.Event()
        ready = threading.Event()
        def calculate(xml,item):
            events.append(item)
            ready.set()
            assert gate.wait(3)
            return {"item":item}
        launch = lambda key:asyncio.create_task(priority.compare(calculate,"hero",key))
        first = launch("first")
        assert await asyncio.to_thread(ready.wait,1)
        requests = [launch(i) for i in range(70)]
        duplicate = launch(69)
        await asyncio.sleep(0)
        assert len(priority._lanes[asyncio.get_running_loop()][0])==2
        gate.set()
        result = await asyncio.gather(first,*requests,duplicate)
        assert events==["first",69] and result[1:-2]==[None]*69
        assert result[-1]==result[-2]=={"item":69} and result[-1] is not result[-2]
        assert not priority._lanes
    asyncio.run(run())


def test_failed_operation_does_not_break_next_or_count_as_success():
    async def run():
        before = priority.samples()["pob"]
        with pytest.raises(OSError):
            await priority.compare(lambda *_: (_ for _ in ()).throw(OSError()),"hero","failure")
        assert before==priority.samples()["pob"]
        assert await priority.compare(lambda *_:42,"hero","next")==42
        assert not priority._lanes
    asyncio.run(run())


def test_full_trade_queue_sheds_background_and_reuses_result(monkeypatch):
    async def run():
        gate = asyncio.Event()
        calls = []
        async def send(key):
            calls.append(key)
            await gate.wait()
            return {"price":key}
        def request(key):
            return asyncio.create_task(trade_queue.shared({"key":key},None,None,None,lambda:send(key)))
        first = request("first")
        while not calls:
            await asyncio.sleep(0)
        token = trade_queue.background.set(True)
        bg = request("low")
        trade_queue.background.reset(token)
        high = request("high")
        second = request("high")
        overload = request("over")
        await asyncio.sleep(0)
        gate.set()
        a,b,c,d,e = await asyncio.gather(first,bg,high,second,overload)
        assert calls==["first","high"]
        assert b["error"]==e["error"]=="rate_limited"
        assert a["price"]=="first" and c==d=={"price":"high"}
        assert not trade_queue._queues
    monkeypatch.setattr(trade_queue,"MAX_JOBS",2)
    asyncio.run(run())
