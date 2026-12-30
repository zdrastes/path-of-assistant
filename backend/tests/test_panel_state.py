import threading
from types import SimpleNamespace
import pytest
from app import panel_state as ps
from app.panel_worker import LatestFrame


@pytest.fixture
def scan(tmp_path):
    ps._recent.clear()
    def submit(t=1,n=None,action="stash",scope="hero",version=None,sales=None,**kwargs):
        data={"sales":sales or {}}
        state=ps.apply(scope,"league",data,folder=tmp_path)
        if n is None and not kwargs:
            return state
        change=ps.Change(scope=scope,version=state["version"] if version is None else version,
                         action=action,balances={"Exalted Orb":n} if n is not None else {},**kwargs)
        return ps.apply(scope,"league",data,change,now=t,folder=tmp_path)
    return submit


def test_stability_and_correction(scan):
    assert not scan(1,180)["balances"]
    assert scan(2,180)["balances"]=={"Exalted Orb":180}
    scan(3,18)
    assert not scan(4,180)["pending"]
    scan(5,18)
    assert scan(6,18)["pending"]=={"Exalted Orb":18}
    assert scan(7,18)["balances"]=={"Exalted Orb":180}
    scan(8,18,"dismiss")
    scan(9,18)
    state=scan(10,18)
    assert not state["pending"] and state["disputed"]=={"Exalted Orb":18}
    assert scan(11,181,"edit")["balances"]=={"Exalted Orb":181}
    scan(12,rejected=2)
    assert scan(13,rejected=2)["balances"]=={"Exalted Orb":181}
    assert not scan(scope="other")["balances"]
    with pytest.raises(ValueError):
        scan(14,1,"edit",version=0)


def test_same_league_confirmed_income(scan):
    scan(1,10,"edit")
    sales={"one":dict(currency="exalted",amount=2,sold=2,league="league"),
           "two":dict(currency="exalted",amount=2,sold=2,league="other")}
    scan(3,12,sales=sales)
    assert scan(4,12,sales=sales)["balances"]=={"Exalted Orb":12}
    scan(5,14,sales=sales)
    assert scan(6,14,sales=sales)["pending"]=={"Exalted Orb":14}


def test_unchanged_balance_consumes_old_income(scan):
    scan(1,100,"edit")
    scan(2,100)
    scan(3,100)
    sales={"one":dict(currency="exalted",amount=10,sold=4,league="league")}
    scan(5,100,sales=sales)
    scan(6,110,sales=sales)
    assert scan(7,110,sales=sales)["pending"]=={"Exalted Orb":110}


def test_grid_replaced_and_streams_isolated(scan):
    def send(t,g,stream="a"):
        return scan(t,action="merchant",grid=g,stream=stream)
    grid=["..#","..#","..#"]
    send(1,grid)
    assert "merchant" not in send(2,grid,"b")
    assert send(3,grid,"b")["merchant"]["fits"]
    assert scan()["merchant"]["historical"] is True
    send(4,[".#.",".#.",".#."])
    assert not send(5,[".#.",".#.",".#."])["merchant"]["fits"]


def test_latest_only_and_focus_guard():
    stop,started,release,done=[threading.Event() for _ in range(4)]
    frames=[]
    results=[]
    def read(frame,label):
        frames.append(frame)
        started.set()
        release.wait(3)
        return {"balances":{"Exalted Orb":frame}}
    def channel(payload=None):
        if payload is None:
            return dict(version=0,scope="test")
        results.append(payload)
        done.set()
    worker=LatestFrame(stop,channel,read)
    probe=SimpleNamespace(_epoch=1,status=lambda:"stash")
    window=SimpleNamespace(target=lambda:42)
    def push(i):
        window.capture=lambda *args,**kwargs:i
        worker.offer(window,42,"stash",probe._epoch,probe)
    try:
        push(1)
        assert started.wait(3)
        probe._epoch=2
        push(2)
        push(3)
        release.set()
        assert done.wait(3)
        assert frames==[1,3]
        assert [r["balances"] for r in results]==[{"Exalted Orb":3}]
    finally:
        stop.set()
        release.set()
        worker.thread.join(2)
