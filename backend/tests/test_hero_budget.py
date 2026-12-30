import pytest
from app import hero_budget as hero, wallet

REV="a"*16
BUILD=dict(variants=[dict(weapon_set=1,items=[])])
RING=dict(slot="leftRing",base="Iron Ring",cost=30,source="buy",priority=False)
MACE=dict(slot="mainHand",base="Mace",cost=60,source="buy",requires=[0])


@pytest.fixture
def journal(tmp_path,monkeypatch):
    monkeypatch.setattr(hero.poe2brain,"DATA",tmp_path)
    monkeypatch.setattr(hero.poe2brain,"bases",lambda:{"Mace","Iron Ring"})
    wallet.report("L",{}, {},{},wallet.Change(id="opening",kind="balance",amount=200),now=1)
    def read(build=BUILD):
        return wallet.report("L",dict(hero_context=hero.context("a","L",build)),{},{})
    return read


def save(steps,**kwargs):
    return hero.selected("a","L",REV,BUILD,hero.Plan(steps=steps,revision=REV,mode="balance",league="L",**kwargs))


def test_purchase_commits_once_with_reserve(journal):
    plan=save([RING,MACE])
    w=journal()
    assert w["reserve"]==90 and (w["lower_ex"]-w["reserve"])*.2==22
    assert w["route_reserve"][0]["needs"]==["Mace"]
    assert hero.targets("a","L",BUILD)==["Iron Ring","Mace"]
    new=save(plan["steps"],token=plan["token"],pay=0)
    assert new["steps"][0]["paid"]
    with pytest.raises(ValueError):
        save(plan["steps"],token=plan["token"],pay=0)
    w=journal()
    assert w["reserve"]==60 and w["lower_ex"]==170
    assert hero.targets("a","L",BUILD)==["Mace"]
    new=save([RING,MACE],token=new["token"])
    assert new["steps"][0]["paid"] and journal()["reserve"]==60
    save(new["steps"],token=new["token"],pay=1)
    assert journal()["lower_ex"]==110 and journal()["reserve"]==0


def test_dependency_union_and_weapon_scope(journal):
    p=save([RING,MACE,dict(slot="rightRing",base="Iron Ring",source="buy",cost=15,requires=[0])])
    assert journal()["reserve"]==105
    other=dict(variants=[dict(weapon_set=2)])
    assert journal(other)["reserve"]==0
    assert not hero.selected("a","L",REV,other)
    assert not hero.selected("b","L",REV,BUILD)
    assert not hero.selected("a","Q",REV,BUILD)
    worn=dict(variants=[dict(weapon_set=1,items=[dict(slot="leftRing",base_type="Iron Ring")])])
    assert journal(worn)["reserve"]==105
    assert hero.selected("a","L","b"*16,worn)["steps"][0]["matches_base"]
    p["steps"][1]["cost"]=45
    save(p["steps"],token=p["token"])
    assert journal()["reserve"]==90
    with pytest.raises(ValueError):
        save([RING,RING],token=hero.selected("a","L",REV,BUILD)["token"])
