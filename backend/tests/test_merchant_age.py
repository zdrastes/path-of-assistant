from types import SimpleNamespace
import pytest
from app import merchant_age as age

T = 1800000000
LEAGUE = "Test League"


def ledger():
    offer = dict(name="Test Signet",base="Iron Ring",seen=T,indexed=T-age.AGE,league=LEAGUE)
    return dict(paired=True,stash=dict(at=T,league=LEAGUE,periods=["ref:1"],total=1,partial=False),
                offers={"ref:1":offer},sales={})


def scan():
    return dict(seen=T, grid=[".##","..."],items=[
        dict(x=1,y=0,w=2,h=1,base="Iron Ring",match="matched",offer_id="ref:1")])


def report(d, panel=None, now=T):
    return age.report(d,LEAGUE,panel,now)


def test_as_of_exact_boundary_never_guesses_game_position():
    d=ledger()
    assert report(d,scan())["items"] == [dict(name="Test Signet",base="Iron Ring",since=T-age.AGE,box=None)]
    d["offers"]["ref:1"]["indexed"] += 60
    assert report(d,scan(),T+60)["items"] == [] # 47h59 at the last snapshot

@pytest.mark.parametrize("reason",["unpaired","wrong-league","old","future","unknown-quality","no-snapshot","no-periods"])
def test_unconfirmed_is_not_zero(reason):
    d=ledger()
    if reason=="unpaired": d["paired"]=False
    if reason=="wrong-league": d["stash"]["league"]="Standard"
    if reason=="old": d["stash"]["at"]-=age.LISTING_TTL+1
    if reason=="future": d["stash"]["at"]+=1
    if reason=="unknown-quality": d["stash"].pop("partial")
    if reason=="no-snapshot": d.pop("stash")
    if reason=="no-periods": d["stash"].pop("periods")
    assert report(d,scan()) is None


@pytest.mark.parametrize("reason", ["sold","missing","relisted","not-seen","no-time","zero-time","old-gap"])
def test_suppresses_noncurrent_ages(reason):
    d=ledger(); o=d["offers"]["ref:1"]
    if reason=="sold": d["sales"]["ref:receipt"]=dict(league=LEAGUE,sold=T-1)
    if reason=="missing": o["missing"]=True
    if reason=="relisted":
        d["offers"]["ref:2"]={**o,"indexed":T-3600,"first_seen":T-900000}
        d["stash"]["periods"].append("ref:2"); d["stash"]["total"]=2
    if reason=="not-seen": o["seen"]-=1
    if reason=="no-time": o.pop("indexed")
    if reason=="zero-time": o["indexed"]=0
    if reason=="old-gap": o["gap"]=True
    assert not report(d,scan())["items"]


@pytest.mark.parametrize("reason",["stale-map","previous-snapshot","uncertain-cell","no-base","no-identity","overlap","ambiguous","no-grid"])
def test_unlocated_item_remains_in_list(reason):
    p=scan(); box=p["items"][0]; now=T
    if reason=="stale-map": now+=121
    if reason=="previous-snapshot": p["seen"]-=1
    if reason=="uncertain-cell": p["grid"]=[".#?","..."]
    if reason=="no-base": box["base"]=None
    if reason=="no-identity": box["offer_id"]="unrelated:1"
    if reason=="overlap": p["items"].append({**box,"match":"unknown"})
    if reason=="ambiguous": box["match"]="ambiguous"
    if reason=="no-grid": p=None
    assert report(ledger(),p,now)["items"][0]["box"] is None



def test_partial_126_total_100_received_8_old_and_no_guessed_positions():
    d=ledger()
    d["stash"].update(partial=True,total=126,periods=[f"ref{i}:1" for i in range(100)])
    d["offers"]={f"ref{i}:1":dict(league=LEAGUE,name=f"Test {i}",base="Iron Ring",seen=T,
                                indexed=T-age.AGE-(i*60) if i<8 else T-age.AGE+60)
                 for i in range(100)}
    p=scan();p["items"][0]["offer_id"]="ref0:1"
    result=report(d,p)
    assert result["partial"] and result["observed"]==100 and result["total"]==126
    assert len(result["items"])==8 and all(row["box"] is None for row in result["items"])
    assert result["map_expires"]==0  # an unseen offer could share this base
    d["sales"]["ref0:receipt"]=dict(league=LEAGUE,sold=T)
    d["offers"]["ref1:1"]["missing"]=True
    d["offers"]["ref2:2"]=dict(d["offers"]["ref2:1"],indexed=T-3600)
    d["offers"]["ref3:1"]["seen"]=T-1
    d["offers"]["ref4:1"].update(gap=True,continuous_since=T-60)
    # A missing row on a partial page isn't a removal: no history/status changes here.
    assert len(report(d,p)["items"])==3
    assert d["offers"]["ref3:1"]["seen"]==T-1
    assert age.report(d,"Other league",p,T) is None


def test_partial_empty_is_not_global_empty_and_inconsistent_total_blocks_grid():
    d=ledger()
    d["stash"]["total"]=2
    result=report(d,scan())
    assert result["partial"] and result["items"][0]["box"] is None
    d["stash"].update(partial=True,periods=[])
    result=report(d,scan())
    assert result["partial"] and result["observed"]==0 and not result["items"]


def test_new_continuous_period_after_disappearance(tmp_path,monkeypatch):
    from app import merchant
    store=merchant.MerchantStore(tmp_path/"ledger.json")
    key="test";store.write({"link":merchant.digest(key)})
    row=dict(id="id1",name="Rare",base="Iron Ring",amount=9,currency="chaos",indexed=T-4*86400)
    def sync(stamp,rows):
        monkeypatch.setattr(merchant,"time",SimpleNamespace(time=lambda:stamp))
        store.sync(key,merchant.Batch(account="a"*64,league=LEAGUE,listings=rows,listings_checked=True,listing_total=len(rows),sales=[]))
        return report(store.load(),now=stamp)
    assert len(sync(T,[row])["items"])==1
    assert not sync(T+1,[])["items"]
    assert not sync(T+2,[row])["items"]
    assert not sync(T+2+age.AGE-1,[row])["items"]
    assert sync(T+2+age.AGE,[row])["items"][0]["since"]==T+2


def test_actual_overlay_api_never_exposes_cached_position_and_removes_sale(monkeypatch,tmp_path):
    import json
    from fastapi.testclient import TestClient
    from app import main,panel_state
    d=ledger()
    monkeypatch.setattr(main,"_panel_context",lambda req:("test-48h",LEAGUE,d))
    monkeypatch.setattr(main,"time",SimpleNamespace(time=lambda:T))
    monkeypatch.setattr(panel_state.poe2brain,"DATA",tmp_path)
    (tmp_path/"panels-test-48h.json").write_text(json.dumps(dict(version=1,merchant=scan())))
    c=TestClient(main.app,base_url="http://127.0.0.1:8765")
    a=c.get("/api/panels").json()["aging"]
    assert a["items"][0]["box"] is None and a["map_expires"]==0
    d["sales"]["ref:receipt"]=dict(league=LEAGUE,sold=T)
    assert c.get("/api/panels").json()["aging"]["items"]==[]
    assert "aging" not in c.get("/api/panels?brief=true").json()
    assert "aging" not in json.loads((tmp_path/"panels-test-48h.json").read_text())
