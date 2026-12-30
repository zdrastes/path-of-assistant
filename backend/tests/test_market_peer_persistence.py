from collections import OrderedDict
import asyncio
import hashlib
import sqlite3
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from app import craft_cache, listing_reference, market_backfill as b, market_library as lib, market_watch, market_sources
from app.tools import trade_price
from tests.test_trade import DATA
from tests.test_trade_price import SEARCH_HEADERS, FETCH_HEADERS


def test_completed_trade_search_persists_even_when_merchant_analysis_fails(tmp_path, monkeypatch):
    now = time.time()
    league = "Conquerors of Wraeclast"
    own = hashlib.sha256((league+"\nowner-item").encode()).hexdigest()
    account = hashlib.sha256(b"poa-merchant:my-account").hexdigest()
    profile = dict(base="iron ring", rarity="normal", corrupted=False, level=70, rolls={"sockets":1})
    key = own+":1"
    data = dict(paired=True, account=account, link="same-link",
                stash=dict(at=now, league=league, periods=[key]),
                offers={key:dict(league=league,indexed=now-20,profile=profile)})
    analysis = dict(stamp=now,league=league,reviews={key:dict(reference=dict(source="rarity"))})

    def failed_capture(_):
        raise sqlite3.OperationalError("synthetic analytics failure")

    store = SimpleNamespace(lock=threading.Lock(),path=tmp_path/"ledger",monitor=dict(current=True,status="page",received=now),
                            analysis=analysis,load=lambda:data,capture=failed_capture)
    (tmp_path/"market-backfill.enabled").touch()
    monkeypatch.setattr(craft_cache,"_path",lambda:tmp_path/"peers.db")
    monkeypatch.setattr(market_sources,"cached",lambda _:{"regal":2})
    monkeypatch.setattr(market_watch,"_windows",OrderedDict())
    monkeypatch.setattr(b.hot_priority,"_until",0)
    monkeypatch.setattr(trade_price,"price_check_enabled",lambda:True)
    guard=trade_price.RateGuard(state_path=tmp_path/"guard.json")
    monkeypatch.setattr(trade_price,"GUARD",guard)

    def offer(item_id,seller,amount,**metadata):
        return dict(id="listing-"+item_id,item=dict(id=item_id,baseType="Iron Ring",rarity="Normal",
                     ilvl=70,sockets=[{}],**metadata),listing=dict(price=dict(currency="regal",amount=amount),
                     account=dict(name=seller)))
    offers=[offer("one","seller-1",1),offer("two","seller-2","2"),offer("three","seller-3",3),
            offer("duplicate","seller-1",99),offer("owner-item","seller-4",100),
            offer("unrecorded-owner-item","my-account",100),
            offer("corrupt","seller-5",100,corrupted=True),
            offer("mismatch","seller-6",100,frameType=2)]
    calls=[]
    def handler(req):
        calls.append(req.method)
        if req.method=="POST":
            return httpx.Response(200,headers=SEARCH_HEADERS,json=dict(id="Q1",total=1149,result=[v["id"] for v in offers]))
        return httpx.Response(200,headers=FETCH_HEADERS,json={"result":offers})
    original=trade_price.price_check
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async def wrapped(spec):
                assert b.trade_queue.background.get()
                return await original(spec,client=client,guard=guard,data=DATA)
            monkeypatch.setattr(trade_price,"price_check",wrapped)
            with pytest.raises(sqlite3.OperationalError):
                await b.tick(store)
            await b.tick(store) # persistent budget prevents a second request
    asyncio.run(run())
    assert calls == ["POST","GET"]
    peers=lib.read(league,time.time())
    assert sorted(x[2] for x in peers)==[2,4,6]
    ref=listing_reference.Index(league,time.time(),[],{}).lookup(dict(profile=profile,indexed=now-20))
    assert ref["source"]=="similar" and ref["n"]==3 and ref["price"]==4
    with sqlite3.connect(craft_cache._path()) as db:
        assert db.execute("SELECT COUNT(*) FROM offline_peers").fetchone()==(1,)
        assert db.execute("SELECT COUNT(*) FROM offline_peer_asks").fetchone()==(1,)
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('quotes','samples','learning_rows')").fetchone()==(0,)
    raw=craft_cache._path().read_bytes()
    assert b"seller-" not in raw and b"owner-item" not in raw and b"my-account" not in raw
    assert account.encode() not in raw and own.encode() not in raw


def test_repeated_fingerprint_uses_latest_independent_asks_and_old_writer_compatible(tmp_path,monkeypatch):
    file=tmp_path/"old.db"
    monkeypatch.setattr(craft_cache,"_path",lambda:file)
    with sqlite3.connect(file) as db:
        db.execute("""CREATE TABLE offline_peers(league TEXT,rarity TEXT,base TEXT,level INT,rolls TEXT,at REAL,ex REAL,
                   PRIMARY KEY(league,rarity,base,level,rolls))""")
        db.execute("INSERT INTO offline_peers VALUES('L','normal','other',70,'{}',95,9)")
    assert [r[2] for r in lib.read("L",100)]==[9]
    def row(i,amount):
        return dict(ref=f"private{i}",seller=f"seller{i}",currency="exalted",amount=amount,base="Boots",rarity="normal",
                    level=70,rolls={},equipment={},sockets=1)
    first=[row(1,1),row(2,2),row(3,3),row(4,4)]
    monkeypatch.setattr(market_watch,"recent",lambda *_:[("url",100,first)])
    for _ in range(2):
        assert lib.remember({},"L",101,{"exalted":1},observation=("url",100))==4
    assert sorted(x[2] for x in lib.read("L",101))==[1,2,3,4,9]
    later=[row(1,5),row(2,6)]
    monkeypatch.setattr(market_watch,"recent",lambda *_:[("url",105,later),("url",100,first)])
    assert lib.remember({},"L",106,{"exalted":1},observation=("url",105))==2
    assert sorted(x[2] for x in lib.read("L",106))==[5,6,9]
    with sqlite3.connect(file) as db:
        # Exact pre-fix writer still works: seven columns, no destructive migration.
        db.execute("INSERT INTO offline_peers VALUES('L','normal','boots',70,?,107,11) ON CONFLICT DO UPDATE SET at=excluded.at,ex=excluded.ex", ('{"sockets": 1}',))
    assert sorted(x[2] for x in lib.read("L",108))==[9,11]
    assert not lib.read("other-league",108)


def test_wrong_or_missing_window_never_creates_reference_db(tmp_path,monkeypatch):
    monkeypatch.setattr(craft_cache,"_path",lambda:tmp_path/"no.db")
    sample=[dict(ref="a",seller="b",currency="exalted",amount=7,base="Boots",rarity="normal",level=70,
                 rolls={},equipment={},sockets=0)]
    monkeypatch.setattr(market_watch,"recent",lambda *_:[("old",100,sample)])
    assert lib.remember({},"L",102,{"exalted":1},observation=("new",101))==0
    assert not craft_cache._path().exists()


def test_explicit_rarity_and_proven_price_boundary():
    for item,label in (({"frameType":0},"normal"),({"frameType":"1"},"magic"),({"rarity":"Rare"},"rare"),
                       ({"rarity":"Normal","frameType":2},None),({"rarity":"Normal","frameType":3},None),
                       ({},None),({"rarity":"Unique"},None)):
        assert market_watch._rarity(item)==label

def test_one_malformed_peer_does_not_drop_completed_window(monkeypatch):
    monkeypatch.setattr(market_watch,"_windows",OrderedDict())
    good=dict(item=dict(id="good",rarity="Normal",baseType="Boots",ilvl=70,sockets=[]),
              listing=dict(price=dict(currency="regal",amount="2"),account=dict(name="seller")))
    bad=dict(item=dict(id="bad",rarity="Normal",baseType="Boots",ilvl=70,sockets=[],
                       implicitMods=[{"description":None}]),
             listing=dict(price=dict(currency="regal",amount=1),account=dict(name="bad-seller")))
    unknown_sockets=dict(item=dict(id="unknown",rarity="Normal",baseType="Boots",ilvl=70),
                         listing=dict(price=dict(currency="regal",amount=1),account=dict(name="unknown")))
    market_watch.capture(dict(league="L",url="url"),[bad,unknown_sockets,good],3,False,100)
    offers=market_watch.recent("L",100)[0][2]
    assert len(offers)==1 and offers[0]["amount"]==2
