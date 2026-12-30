from app import upgrade_routes as routes, linked_items, loot
import pytest


def test_peak_budget_excludes_future_sales():
    before=dict(dps=100,skill="A",stats={"TotalEHP":100})
    after=dict(dps=150,skill="A",stats={"TotalEHP":120})
    items=[dict(cost=50,resale=20,fit=10),dict(cost=60,resale=0,fit=20)]
    paths={(0,1):[before,after]}
    result=routes.rank(before,paths,items,100,True)
    assert len(result["routes"])==4 and not result["recommended"]
    for row in result["routes"]:
        assert not row["affordable"] and row["cost"]==110 and row["first"]==0 and row["resale"]==20
    result=routes.rank(before,paths,items,110,False)
    assert len(result["routes"])==3 and result["recommended"]=="balance"
    assert result["routes"][0]["per_ex"]==pytest.approx(35/110)
    paths[(0,)]=[dict(after,dps=120)]
    assert routes.rank(before,paths,items,100,False)["routes"][0]["order"]==(0,)


def test_only_active_weapon_set_and_supported_items(monkeypatch):
    state=dict(raw={},attacks=[],weaponSet=2)
    monkeypatch.setattr(linked_items.worker,"attacks",lambda _:state)
    monkeypatch.setattr(linked_items.worker,"compare_item",lambda xml,text:dict(
        slots=[dict(slot="Weapon 1"),dict(slot="Weapon 1 Swap")],
        unsupported=["mod"] if text=="partial" else []))
    monkeypatch.setattr(linked_items,"sequence",lambda xml,steps,level,memo:dict(
        steps=[dict(slot=s,short={},dps=10) for s,t in steps]))
    _,paths=routes.trials('<Root><Build level="10"/></Root>',(("partial",False),("valid",False)))
    assert list(paths)==[(1,)] and paths[(1,)][0]["slot"]=="Weapon 1 Swap"
    routes.trials.cache_clear()


def test_reservations():
    for key in ["SpiritUnreserved","LifeUnreserved","ManaUnreserved"]:
        assert linked_items.summary(dict(raw={key:-10},attacks=[]))["short"]=={key:10}


def test_filter_scopes_and_sets(tmp_path,monkeypatch):
    monkeypatch.setattr(routes.poe2brain,"DATA",tmp_path)
    monkeypatch.setattr(routes.poe2brain,"bases",lambda:{"Iron Ring","Wand"})
    slot=routes.paper("Weapon 1 Swap")
    assert slot=="mainHandSwap" and routes.paper("Weapon 2 Set 3")=="offHandSet3"
    routes.save("hero","test",{slot:"Wand"})
    build=dict(variants=[dict(items=[dict(slot="mainHand",base_type="Wand")])])
    assert routes.active("hero","test",build)==["Wand"]
    assert not routes.active("hero","other",build)
    assert not routes.active("other","test",build)
    build["variants"][0]["swap_items"]=[dict(slot=slot,base_type="Wand")]
    assert not routes.active("hero","test",build)
    with pytest.raises(ValueError):
        routes.save("hero","test",{slot:"Wand\\nHide"})
    routes.save("hero","test",{})
    assert not routes.active("hero","test",{})
