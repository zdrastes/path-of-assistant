from app import session_actions as sa, linked_items as li, resale, market_watch, main

NOW=1800000000
A=dict(ref="1",seller="s",level=60,amount=1,currency="exalted",base="Ring",name="R",
       equipment={},mods=[],implicit=[],quality=[],traits=[],rolls={},sockets=0,rarity="normal")
PROFILE=dict(base="ring",rarity="normal",rolls={},groups=dict(explicit=[],implicit=[]))
B=[dict(A,ref=str(i),seller=str(i),amount=5) for i in range(2,5)]


def ideas(rows,recipes=(),profile=PROFILE,price=5):
    return list(sa.bargains([("url",NOW,rows)],set(),{"exalted":1},recipes,
                            {"ring":[(price,True,profile)]*2},NOW))


def test_opportunities():
    assert ideas([A,*B])[0]["profit"]==3.5
    assert not ideas([dict(A,implicit=["Immune to Curses"]),*B])
    assert not ideas([dict(A,seller="2"),*B])
    assert not ideas([A,*B,B[0]],profile=dict(PROFILE,corrupted=True))
    assert not ideas([A,*B[:2],B[0]])
    assert not ideas([dict(A,amount=4.8),*B])
    assert not ideas([dict(A,quality=[10]),*B])


def test_upgrade_accounts_for_misses_and_materials():
    recipe=dict(cost=1,at=NOW,base="Ring",rarity="normal",level=60,mods=[],units=["transmute"],
                implicit=[],sockets=0,outcome=["magic","life",10,20],target="life",chance=.5,hit=10,miss=2)
    profile=dict(PROFILE,rarity="magic",rolls={"life":15},groups=dict(explicit=["life"]))
    assert ideas([A,*B],[recipe],profile,10)[0]["profit"]==3.4
    for change in (dict(cost=5),dict(implicit=["extra"]),dict(chance=.01,miss=0)):
        assert not ideas([A,*B],[dict(recipe,**change)],profile,10)


def test_snapshot_and_league(monkeypatch):
    monkeypatch.setattr(sa.market_sources,"cached",lambda *_:{})
    monkeypatch.setattr(sa.market_journal,"expenses",lambda *_:[(NOW,"ring",2,"aug")])
    monkeypatch.setattr(sa.market_journal,"recipes",lambda *_:[])
    data=dict(paired=True,stash=dict(periods=["id","id"],at=NOW,league="L"),
              offers={"id":dict(seen=NOW,base="Ring",indexed=NOW)},sales={})
    analysis=dict(league="L",stamp=NOW,reviews={"id":dict(action="raise",at=NOW,amount=3)})
    assert len(sa.dashboard(data,analysis,"L",NOW)["actions"])==1
    assert not sa.dashboard(data,analysis,"L",NOW+1900)["actions"]
    assert not sa.dashboard(data,analysis,"Z",NOW)["actions"]
    assert not sa.dashboard(data,analysis,"L",NOW+1,[dict(base="Ring",at=NOW+1,sale=dict(market=dict(league="L")))])["actions"]
    data.update(offers={},sales={"id":dict(sold=NOW,currency="exalted",amount=5,league="L")})
    report=sa.dashboard(data,analysis,"L",NOW)
    assert not report["actions"] and report["income"]==5 and report["expenses"]==2


def test_repriced_waits_for_new_market():
    row=dict(prices=[dict(at=NOW-90000),dict(at=NOW-60)],indexed=NOW-90000,seen=NOW,
             profile=dict(PROFILE,corrupted=False),amount=5,currency="exalted")
    assert resale.review(row,[],[],{"exalted":1},NOW,dict(ex=1,at=NOW,source="x"))["cooldown"]


def test_weapon_set_and_unavailable_attack(monkeypatch):
    assert li.summary(dict(raw={},attacks=[]))["dps"] is None
    assert main._hero_revision({"id":"a"},"one")!=main._hero_revision({"id":"a"},"two")
    xml='<Root><Build level="65"/><Items weaponSet="1"/></Root>'
    monkeypatch.setattr(li.worker,"attacks",lambda _:dict(raw={},weaponSet=3,attacks=[]))
    monkeypatch.setattr(li.worker,"compare_item",lambda _,t:dict(slots=[dict(slot=t)]))
    monkeypatch.setattr(li,"sequence",lambda _,steps,level:dict(steps=steps))
    result=li._compare.__wrapped__(xml,("Ring 1","Weapon 1 Set 3"),False)
    assert result["weapon_set"]==3 and result["orders"][0]["steps"]==result["orders"][1]["steps"][::-1]


def test_removed_first_item_invalidates_set(monkeypatch):
    def equip(xml,text,slot):
        return dict(xml=f'<Root><Items><Slot name="{slot}" itemId="1"/></Items></Root>')
    monkeypatch.setattr(li.worker,"equip_item",equip)
    monkeypatch.setattr(li.worker,"attacks",lambda _:dict(raw={},attacks=[]))
    assert li.sequence("",[("Ring 1","a"),("Belt","b")],60)["failed"]=="Belt"


def test_capture_without_identifiers(monkeypatch):
    from collections import OrderedDict
    monkeypatch.setattr(market_watch,"_windows",OrderedDict())
    item=dict(id="id",frameType=2,baseType="Ring",explicitMods=[{"description":"+20 to Strength"}])
    market_watch.capture(dict(league="L",url="url"),[dict(item=item,listing=dict(
        price=dict(currency="exalted",amount=2),account=dict(name="seller#5678")))],1,False,NOW)
    row=market_watch.recent("L",NOW)[0][2][0]
    assert row["mods"]==["+20 to Strength"] and "seller#5678" not in repr(row)
    assert not market_watch.recent("L",NOW+901)
