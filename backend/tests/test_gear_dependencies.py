from xml.etree import ElementTree as ET

import pytest

from app import linked_items as li, upgrade_routes as routes


XML = """<Root><Build level="65"/><Items><Item id="3">Rare
Shield</Item><Slot name="Weapon 2" itemId="3"/></Items></Root>"""


class FixtureEngine:
    def compare_item(self,xml,text):
        return dict(slots=[dict(slot="Ring 1" if text=="ring" else "Weapon 1")])

    def equip_item(self,xml,text,slot):
        root=ET.fromstring(xml)
        items=root.find("Items")
        if slot=="Weapon 1":
            items.find("Slot[@name='Weapon 2']").set("itemId","0")
        ET.SubElement(items,"Slot",name=slot,itemId=text)
        return dict(xml=ET.tostring(root,encoding="unicode"),requiredLevel=70 if text=="high" else 60)

    def attacks(self,xml):
        items={s.get("itemId") for s in ET.fromstring(xml).findall("Items/Slot")}
        has_ring="ring" in items
        has_mace="mace" in items
        raw=dict(Str=140 if has_ring else 110,ReqStr=130 if has_mace else 100,
                 TotalEHP=120 if has_ring else 100,ColdResist=80 if has_ring else 60)
        dps=0 if "invalid" in items else 150 if has_mace else 100
        if "reserved" in items:
            raw["SpiritUnreserved"]=-15
        row=dict(main=True,id="attack",name="Strike",index=1,stats=dict(CombinedDPS=dps),supports={})
        return dict(raw=raw,attacks=[row],weaponSet=1)


def test_linked_price_and_first_step_reason(monkeypatch):
    engine=FixtureEngine()
    monkeypatch.setattr(li,"worker",engine)
    monkeypatch.setattr(routes,"extra",engine)
    before,paths=routes.trials.__wrapped__(XML,(("mace",False),("ring",False)))
    assert set(paths)=={(1,),(1,0)}
    assert paths.blocked[0]==dict(reason="requirements",short={"Str":20})
    result=routes.rank(before,paths,[dict(cost=c,resale=10,fit=None) for c in (60,30)],90,False)
    assert len(result["routes"])==3
    r=result["routes"][0]
    assert r["order"]==(1,0) and r["lost"]=="Shield" and r["cost"]==90
    assert r["steps"][1]["requires"]==[1] and r["steps"][1]["total"]==90
    assert r["weaknesses"]=={"ColdResist":15}
    assert engine.attacks(XML)["raw"]["Str"]==110 and "mace" not in XML


@pytest.mark.parametrize(("item","short"),[("high",{"Level":5}),("reserved",{"SpiritUnreserved":15}),("invalid",{})])
def test_invalid_attack_is_unavailable_not_zero(item,short):
    result=li.sequence(XML,[("Weapon 1",item)],65,FixtureEngine())
    assert not result["ready"]
    assert result["steps"][0]["short"]==short
    assert result["steps"][0]["dps"] is None


def test_replaced_skill_with_same_label_no_dps_delta():
    before=dict(dps=100,skill="Strike",stats=dict(TotalEHP=100))
    after=dict(before,dps=200,changed=True)
    result=routes.rank(before,{(0,):[after]},[dict(cost=5,resale=0,fit=10)],100,True)
    assert "order" not in result["routes"][1]
    assert result["routes"][-1]["scores"]["damage"] is None
    assert result["recommended"] is None
