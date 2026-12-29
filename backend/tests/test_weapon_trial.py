import asyncio
from xml.etree import ElementTree as ET

from app import main, weapon_trial as wt
from app.item_compare import character_impact_from_pob
from app.overlay_state import OverlayHub


SLOT = "Weapon 1 Swap"
ORIGINAL = """<PathOfBuilding><Build mainSocketGroup="1"/><Items activeItemSet="1">
<Item id="2">Rarity: Rare
Shield</Item><ItemSet id="1"><Slot name="Weapon 2 Swap" itemId="2"/></ItemSet></Items></PathOfBuilding>"""
SWAPPED = """<PathOfBuilding><Build mainSocketGroup="1"/><Items/><Skills activeSkillSet="1"><SkillSet id="1">
<Skill><Gem skillId="slam"/></Skill>
<Skill slot="Weapon 1 Swap" source="Default Attack"><Gem skillId="two"/></Skill>
<Skill removed="true" removedSource="Default Attack" removedSkillId="one" removedSlot="Weapon 1 Swap">
<Gem skillId="fast" nameSpec="Fast"/><Gem skillId="bad" nameSpec="Wrong"/>
</Skill></SkillSet></Skills></PathOfBuilding>"""


def attack(key, dps, main):
    return dict(id=key, index=2, slot=SLOT, name="Mace Strike", source="Default Attack", main=main,
                stats=dict(CombinedDPS=dps, Str=134, ReqStr=134), supports={"fast":True})


def test_change_weapon_keeps_only_applied_supports_and_tracks_shield(monkeypatch):
    old = attack("one",1821,True)
    old["supports"]["bad"] = True
    new = attack("two",870,False)
    before = dict(attacks=[old])
    after = dict(attacks=[new],raw=dict(Str=108, ReqStr=134))
    monkeypatch.setattr(wt.engine,"equip_item",lambda *_:dict(xml=SWAPPED))
    monkeypatch.setattr(wt.engine,"attacks",lambda _:after)
    result, report = wt._trial(ORIGINAL,"test",SLOT,before)
    assert report["lost_offhand"] == "Shield" and report["supports"] == ["Fast"]
    assert report["rejected"] == ["Wrong"]
    assert report["rows"] == [dict(name="Mace Strike",before=1821,after=870)]
    tree = ET.fromstring(result["xml"])
    assert tree.find("Build").get("mainSocketGroup") == "2"
    assert [g.get("skillId") for g in wt._groups(tree)[1].findall("Gem")] == ["two","fast"]
    assert tree.find(".//Skill[@removed='true']/Gem").get("skillId") == "bad"
    calc = dict(ok=True,base=dict(CombinedDPS=1821),slots=[dict(slot=SLOT,stats=dict(CombinedDPS=0))],
                dps_stat="CombinedDPS")
    impact = character_impact_from_pob(wt.merge(calc,SLOT,(result,report)), "mainHand")
    assert impact["dps_after"] == 870 and impact["attributes_short"]["Str"]["has"] == 108
    assert calc["slots"][0]["stats"]["CombinedDPS"] == 0
    assert new["stats"]["Str"] == 134


def test_no_matching_attack_or_wrong_set_never_invents_zero():
    data = dict(verdict="downgrade", deltas=dict(character=dict(dps_before=100,dps_after=0,dps_pct=-100)))
    main._hide_invalid_attack(data)
    assert data["verdict"] == "sidegrade" and data["deltas"]["character"]["dps_after"] is None
    assert not wt.main_slot(dict(slots=[dict(slot=SLOT)]),"Weapon 1")
    assert not wt.main_slot(dict(slots=[dict(slot="Weapon 2")]),"Weapon 2")
    old = attack("one",100,True)
    assert wt._transfer(ET.fromstring(SWAPPED),"Weapon 1",old) is None


def test_stale_trial_does_not_replace_a_new_card(monkeypatch,tmp_path):
    hub = OverlayHub(tmp_path/"prefs.json")
    monkeypatch.setattr(main,"overlay_hub",hub)
    hub.record_comparison("first",dict(weapon_pending=True))
    key = hub.latest_comparison_meta["comparison_id"]
    hub.record_comparison("second",dict(weapon_pending=True))
    monkeypatch.setattr(wt,"trial",lambda *_: (_ for _ in ()).throw(AssertionError()))
    asyncio.run(main._weapon_refresh(None, None, "", "", {}, SLOT, key))
    assert hub.latest_comparison_raw == "second" and hub.latest_comparison["weapon_pending"]


def test_model_vote_never_changes_market_or_demand(monkeypatch):
    async def advisor(*args):
        return dict(ai=True,decision="skip",buyer_fit="weak",market={"plans":{}},explanation="Weak.")
    monkeypatch.setattr(main,"ai_advice",advisor)
    reply = asyncio.run(main._sale_advice({}, {}, {}, {}))
    assert reply["_vote"] == "skip" and "market" not in reply and "decision" not in reply
    from app.item_sale import sale_snapshot
    raw = dict(decision="list", market=dict(plans=dict(market=dict(amount=1,currency="regal"))),
               _signals=dict(sample=10,compared=9,behind=0,ahead=8,old=0,dated=10,unit="regal",rates={},
                             tiers=dict(market=dict(price=1,cheaper=0,stronger=0,at_or_below=1))))
    a = sale_snapshot(dict(raw,**reply),pending=False)
    b = sale_snapshot(dict(raw,ai=True,buyer_fit="broad",_vote="list"),pending=False)
    assert a["market"] == b["market"] and a["outlook"] == b["outlook"]
    assert a["destination"] == "check" and b["destination"] == "market"
