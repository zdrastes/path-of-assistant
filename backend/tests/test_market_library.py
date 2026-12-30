import asyncio

import httpx
import pytest

from app import market_library as lib, market_sources as feeds, listing_reference as ref


def test_catalogue_retries_missing_page_and_continues(monkeypatch):
    visits, saved = [], []
    monkeypatch.setattr(feeds, "save", saved.extend)

    async def get(url, category, page, **kwargs):
        visits.append((category, page))
        if category == "armour" and page == 2 and visits.count((category, page)) == 1:
            raise httpx.ReadTimeout("timeout")
        if category == "weapon":
            raise httpx.RemoteProtocolError("disconnected")
        return dict(CurrentPage=page, Pages=3 if category=="armour" else 1,
                    Items=[dict(Name=f"{category}{page}", Type="Helmet", CurrentPrice=2)])

    asyncio.run(feeds._catalogue("test/", "L", lambda: True, get, 0))
    assert visits.count(("weapon",1)) == visits.count(("armour",2)) == 2
    assert visits.count(("armour",3)) == 1
    assert {row[2] for row in saved} >= {"armour2", "armour3", "flask1"}


def test_catalogue_stops_on_limit():
    requests = []
    async def get(url, **kw):
        requests.append(url)
        raise httpx.HTTPStatusError("limit",request=httpx.Request("GET","https://example.test"),
                                    response=httpx.Response(429))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(feeds._catalogue("test/", "L", lambda:True, get, 0))
    assert len(requests) <= 2


def test_passive_library_is_anonymous_deduplicated_and_league_bound(tmp_path, monkeypatch):
    path = tmp_path/"samples.db"
    monkeypatch.setattr(lib.craft_cache, "_path", lambda:path)
    def row(i):
        return dict(ref=f"private{i}",seller=f"seller{i}",currency="exalted",amount=i,rarity="normal",
                    base="Boots",level=60+i,sockets=1,rolls={},equipment={})
    offers = [row(i) for i in range(1,5)] + [dict(row(5),seller="seller2")]
    monkeypatch.setattr(lib.market_watch,"recent",lambda *_:[("private-url",99,offers)])
    for _ in range(2):
        lib.remember(dict(offers={"private1:99":{}}),"L",100,{"exalted":1})
    assert len(lib.read("L",100))==3
    assert not lib.read("B",100) and not lib.read("L",100+31*lib.DAY)
    assert b"private" not in path.read_bytes() and b"seller" not in path.read_bytes()
    index=ref.Index("L",100,[],{})
    p=dict(base="boots",level=61,rarity="normal",corrupted=False,rolls=dict(sockets=1))
    assert index.lookup(dict(profile=p,indexed=90))["price"]==3
    assert not index.lookup(dict(profile=dict(p,level=80),indexed=90))


def test_latest_unique_uses_exact_name_base_and_league(tmp_path,monkeypatch):
    monkeypatch.setattr(lib.craft_cache,"_path",lambda:tmp_path/"sample.db")
    monkeypatch.setattr(feeds.time,"time",lambda:100)
    feeds.save([("L","unique","name","base",10,8,None),("L","unique","name","base",20,2,None),
                ("L","unique","name","base",110,1,None),("L","unique","name","other",30,5,None)])
    assert ref.special_cache("L",100)["unique","base","name"]==(20,"scout",[2])
