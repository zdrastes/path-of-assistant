import pytest
from app import craft_chain as journal

BASE = dict(base="Ruby Ring",level=63,rarity="rare",name="Frost",mods=["+10 Life","+5 Mana"],sockets=0,implicit=[])
AUG = dict(BASE,mods=BASE["mods"]+["+20 Dexterity"])
OPTION = [dict(material="exalted",ex=1)]


@pytest.fixture
def run(tmp_path,monkeypatch):
    monkeypatch.setattr(journal.poe2brain,"DATA",tmp_path)
    monkeypatch.setattr(journal.receipt_model,"enrich",
                        lambda rows:[dict(r,sale_ex=r["amount"] if r["currency"]=="exalted" else None) for r in rows])
    def submit(now=10,data=None,league="L",allocations=None,**change):
        return journal.report(league,data or {},journal.Change(**change) if change else None,allocations,now=now)
    return submit


def sale(**kwargs):
    return {"sales":{"r":dict(dict(sold=22,league="L",base=BASE["base"],currency="exalted",amount=30),**kwargs)}}


def test_one_exact_change_replay_unchanged_and_unknown_purchase(run):
    run(action="start",id="a",source=BASE,options=OPTION,recommended="exalted")
    run(action="observe",id="same",chain="a",version=1,source=BASE,options=OPTION,recommended="exalted")
    assert not run()["craft_expenses"]
    for _ in range(2):
        r=run(12,{"wallet_gaps":[dict(id="g",start=10,at=11,currency="exalted",amount=1,shares={})]},action="observe",id="s1",chain="a",version=2,source=AUG)
        assert len(r["craft_expenses"])==1 and r["chains"][0]["steps"][0]["auto"]
    assert not run(13,league="B")["chains"]
    with pytest.raises(ValueError):
        run(13,action="confirm",id="again",chain="a",version=2,source=AUG,ex=1,material="exalted")
    c=run(23,sale(),action="sale",id="done",chain="a",version=3,receipt="r")["chains"][0]
    assert c["profit"] is None and c["purchase"] is None and c["cost"]==1


def test_separate_items_replacement_restart_and_totals(run):
    for key in ["a","b"]:
        run(action="start",id=key,source=BASE,options=OPTION,recommended="exalted",purchase=5,estimate=15)
    change=run(11,action="observe",id="s1",chain="a",version=1,source=AUG)
    assert not change["craft_expenses"]
    assert next(c for c in change["chains"] if c["id"]=="a")["pending"]["reason"]=="identity"
    run(12,action="confirm",id="s2",chain="a",version=2,material="manual",ex=3)
    after=dict(AUG,name="Thunder",mods=["+10 Life","+5 Mana","+15 Strength"])
    run(13,action="confirm",id="s3",chain="a",version=3,material="chaos",ex=4,source=after)
    run(23,sale(),action="sale",id="sold",receipt="r",chain="a",version=4)
    with pytest.raises(ValueError):
        run(24,sale(),action="sale",id="sold2",receipt="r",chain="b",version=1)
    result=run(25,sale(),allocations=[dict(item="a",ex=2,id="other",at=14)])
    a,b=sorted(result["chains"],key=lambda c:c["id"])
    assert a["cost"]==9 and a["profit"]==16 and a["gain"]==6
    assert a["source"]["name"]=="Thunder" and not b["steps"]
    assert sum(e["ex"] for e in result["craft_expenses"])==7
    assert len(result["purchases"])==2 and not result["receipts"]
    assert run(26,allocations=[dict(item="a",ex=None)])["chains"][0]["profit"] is None


@pytest.mark.parametrize("source,options",[
    (dict(AUG,name="Different"),OPTION),
    (dict(AUG,sockets=1),OPTION),
    (dict(BASE,mods=["+10 Life","+12 Energy Shield"]),[dict(material="chaos",ex=.2)]),
    (dict(AUG,mods=AUG["mods"]+["+20 Strength"]),OPTION),
    (AUG,OPTION+[dict(material="greater-exalted-orb",ex=3)]),
    (AUG,[dict(material="exalted",ex=None)]),
])
def test_uncertain_changes_never_charge(run,source,options):
    run(action="start",id="a",source=BASE,options=options,recommended="exalted")
    result=run(11,action="observe",id="step",chain="a",version=1,source=source)
    assert result["chains"][0]["pending"] and not result["craft_expenses"]
    run(12,action="dismiss",id="no",chain="a",version=2)
    assert not run(13)["chains"][0]["pending"]


def test_chain_api_scope_replay_and_confirmation(run,monkeypatch):
    from app import main
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main,"_panel_context",lambda req:("hero","L",{}))
    monkeypatch.setattr(main.panel_state,"apply",lambda *args:{})
    monkeypatch.setattr(main.market_journal,"wallet_costs",lambda league:[])
    monkeypatch.setattr(main,"price_check_enabled",lambda:False)
    client=TestClient(main.app,base_url="http://127.0.0.1:8766")
    url="/api/chains?scope=hero"
    body=dict(id="a",action="start",source=BASE,purchase=0,estimate=15,options=OPTION)
    assert client.post(url,json=body,headers={"Origin":"https://example.com"}).status_code==403
    assert client.post("/api/chains?scope=old",json=body).status_code==409
    for _ in range(2):
        assert len(client.post(url,json=body).json()["chains"])==1
    assert client.post(url,json=dict(id="b",chain="a",version=1,action="observe",source=AUG)).json()["chains"][0]["pending"]
    saved=client.post(url,json=dict(id="c",chain="a",version=2,action="confirm",material="exalted",ex=3))
    assert saved.json()["chains"][0]["cost"]==3
    assert client.get("/api/chains").json()==saved.json()


def test_recommended_orb_is_not_payment(run):
    run(action="start",id="a",source=BASE,options=OPTION,recommended="exalted")
    r=run(12,action="observe",id="s1",chain="a",version=1,source=AUG)
    assert r["chains"][0]["pending"] and not r["craft_expenses"]


def test_automatic_sale_requires_unique_proof_and_ignores_old_or_wrong_item(run):
    groups={"explicit":AUG["mods"]}
    sig=journal.signature(groups,0)
    run(action="start",id="a",source=dict(AUG,signature=sig),purchase=0)
    row=sale(level=63,indexed=11,profile=dict(groups=groups,base="ruby ring",rarity="rare"))
    assert not run(23,sale(level=63,indexed=9))["chains"][0]["sale"]
    assert not run(23,{"sales":{"first":row["sales"]["r"],"second":row["sales"]["r"]}})["chains"][0]["sale"]
    assert run(23,row)["chains"][0]["profit"]==30


def test_runes_and_pending_version_are_preserved_until_user_decides(run):
    run(action="start",id="a",source=dict(BASE,runes=[]),estimate=4)
    run(11,action="observe",id="pending",chain="a",version=1,
        source=dict(BASE,runes=["+20 Strength"]),estimate=8)
    with pytest.raises(ValueError,match="pending"):
        run(12,action="observe",id="wrong",chain="a",version=2,source=AUG)
    result=run(13,action="confirm",id="ok",chain="a",version=2,material="manual+regal",ex=1)
    step=result["chains"][0]["steps"][0]
    assert step["before_ex"]==4 and step["after_ex"]==8 and step["after"]["runes"]==["+20 Strength"]
    assert result["craft_expenses"]==[dict(id="ok",at=11,item="a",material="manual",ex=1,covered=False)]


def test_unresolved_sibling_prevents_false_auto_sale(run):
    groups={"explicit":AUG["mods"]}
    src=dict(AUG,signature=journal.signature(groups,0))
    run(action="start",id="a",source=src)
    run(action="start",id="b",source=BASE)
    run(11,action="observe",id="other",chain="b",version=1,source=src)
    row=sale(level=63,indexed=13,profile=dict(groups=groups,base="ruby ring",rarity="rare"))
    assert not any(c["sale"] for c in run(23,row)["chains"])
