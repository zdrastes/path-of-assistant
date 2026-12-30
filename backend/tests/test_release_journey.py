"""Synthetic journey on a disposable install. No real account, prices or game actions."""
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app import craft_chain, item_parser, main, merchant, poe2brain, updater, wallet
from app.sale_history import SaleHistory


def put(root,name,value):
    path=root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(value)
    return path


def test_failed_upgrade_restores_previous_install(tmp_path,monkeypatch):
    root,stage,backup=[tmp_path/p for p in ("old","stage","backup")]
    db=root/"backend/data/sessions.db"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE profile(hero,guide,chat)")
        con.execute("INSERT INTO profile VALUES ('titan','guide','chat')")
    con.close()
    local=["backend/data/sessions.db","backend/data/craft_weights.local.json",
           "backend/data/sale_history.merchant.json","backend/data/trade_price_state.craft.training.sqlite3",
           "backend/data/wallet.sqlite3","backend/data/craft_chains.sqlite3","backend/data/overlay_prefs.json"]
    for name in local:
        if not (root/name).exists():
            put(root,name,b"private")
        put(stage,name,b"must not replace")
    for name in ["backend/app/main.py","merchant-extension/manifest.json","merchant-extension/worker.js"]:
        put(root,name,b"old")
        put(stage,name,b"new")
    put(root,"frontend/out/previous.js",b"old")
    put(stage,"frontend/out/index.html",b"new")
    put(root,"game/Path of Assistant - Adaptive.filter",b"custom")
    def files():
        return {p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
    before=files()
    replace=updater.os.replace
    def fail(src,dst):
        if dst.name=="manifest.json":
            assert (root/"merchant-extension/worker.js").read_bytes()==b"new"
            raise PermissionError("test lock")
        replace(src,dst)
    with monkeypatch.context() as patch:
        patch.setattr(updater.os,"replace",fail)
        with pytest.raises(RuntimeError,match="undone"):
            updater._replace_files(stage,backup,root)
    assert files()==before
    updater._replace_files(stage,tmp_path/"second",root)
    for name in local:
        assert (root/name).read_bytes()==before[type(root)(name)]


@pytest.mark.parametrize("price,net",[(9,6),(1,-2)])
def test_sale_journey_and_replay(tmp_path,monkeypatch,price,net):
    monkeypatch.setattr(poe2brain,"DATA",tmp_path)
    monkeypatch.setattr(merchant,"store",merchant.MerchantStore(tmp_path/"merchant.json"))
    now=int(time.time())-10
    league="Standard"
    candidate=item_parser.parse_single_item("Item Class: Rings\nRarity: Normal\nIron Ring\n--------\nItem Level: 65")
    old={"at":now-500,"sale":{"market":{"plans":{"market":{"amount":1.5,"currency":"exalted"}}}}}
    history=SaleHistory(put(tmp_path,"history.json",json.dumps([old]).encode()))
    history.append(now-400,candidate,None,{"decision":"list","market":{"plans":{"market":{"amount":1,"currency":"exalted"}}}})
    assert history.read()[1]["sale"]["market"]["plans"]["market"]["amount"]==2
    assert json.loads(history.path.read_text())[1]==old
    source=dict(base="Iron Ring",level=65,rarity="normal",mods=[])
    def record(at,**kw):
        return craft_chain.report(league,merchant.store.load(),craft_chain.Change(**kw) if kw else None,now=at)
    record(now-300,action="start",id="drop",source=source,purchase=0,estimate=1)
    after=dict(source,rarity="magic",mods=["+65 to maximum Life"])
    record(now-250,action="observe",id="seen",source=after,chain="drop",version=1)
    record(now-240,action="confirm",id="cost",chain="drop",version=2,ex=3,material="manual")
    c=TestClient(main.app,base_url="http://127.0.0.1:8765")
    url="/api/overlay/merchant"
    h={"Origin":merchant.ORIGIN,"X-Poa-Link":c.post(url+"/connect").json()["key"]}
    item=dict(id="test_drop",name="Healthy Iron Ring",base="Iron Ring",amount=price,currency="exalted")
    def sync(offers,sales):
        data=dict(account="b"*64,league=league,listings=offers,sales=sales)
        assert c.post(url+"/sync",headers=h,json=data).status_code==200
    sync([dict(item,indexed=now-200)],[])
    assert record(now)["outcomes"]["net"] is None
    for _ in range(2):
        sync([],[dict(item,sold=now)])
    sale=record(now)["receipts"][0]
    record(now+1,action="sale",id="closed",chain="drop",receipt=sale["id"],version=3)
    book=record(now+2)
    assert book["outcomes"]["net"]==net and book["chains"][0]["gain"]==net-1
    data=dict(merchant.store.load(),craft_expenses=book["craft_expenses"])
    for _ in range(2):
        assert wallet.report(league,data,{},{},now=now+3)["total_ex"]==net
    stale=craft_chain.report(league,{},now=now+4)
    assert stale["outcomes"]["net"] is None
    assert stale["chains"][0]["review"]=="receipt" and stale["chains"][0]["profit"] is None
