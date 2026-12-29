from app import resale, receipt_model as rm
from app import sale_ensemble as se

P=dict(base="iron ring",rarity="rare",unique="",corrupted=False,
       rolls={"+# to maximum life":90,"+#% to cold resistance":23})
DAY=86400
NOW=1800000000

def offer(**kw):
    return {**dict(profile=P,league="L",amount=6,currency="exalted",seen=NOW,
                   indexed=NOW-2*DAY, level=60),**kw}


def test_current_review_is_not_a_past_quote():
    row=offer()
    group=[(NOW-i,P,3) for i in range(1,6)]
    review=resale.review(row,group,[],{"exalted":1,"regal":.9},NOW)
    assert review["action"]=="lower" and review["amount"]==3
    assert review["checkpoints"]==[24,48] and review["cheaper"]==5
    assert review["at"]==NOW and "anchor" not in row
    assert resale.review(offer(seen=NOW-DAY),group,[],{"exalted":1},NOW)["action"]=="stale"
    assert resale.review(offer(indexed=NOW-50),group,[],{"exalted":1},NOW)["action"]=="keep"
    assert resale.review(offer(),[],[],{"exalted":1},NOW)["action"]=="review"
    assert resale.review(offer(amount=1),group,[],{"exalted":1},NOW)["action"]=="raise"
    assert not resale.review(offer(),[(NOW+5,P,1)]*6,[],{"exalted":1},NOW).get("market")


def test_no_misleading_delist_and_no_guessing_craft():
    other=dict(P,rolls={**P["rolls"],"+# to maximum life":91})
    low=[(NOW-i,other,1) for i in range(1,6)]
    old=offer(amount=1,indexed=NOW-8*DAY)
    rates={"exalted":1,"regal":1}
    assert resale.review(old,low,[],rates,NOW)["action"]=="remove"
    assert resale.review(old,[],[],rates,NOW)["action"]=="review"
    assert resale.review(offer(),low,[dict(base="Iron Ring",level=60,rarity="rare",
        margin=5,mods=[],units=["exalted"])],rates,NOW)["action"]!="craft"


def test_family_support_never_promotes_a_bad_or_unseen_group():
    x=[(.1,.4,1)]*4
    rings="rare/Rings"
    assert rm.family_weight(rings,{rings:x,"rare/Amulets":x},False)>0
    assert not rm.family_weight(rings,{rings:x,"unique/Amulets":x},False)
    assert not rm.family_weight(rings,{rings:[(.6,.4,1)]*2,"rare/Amulets":x*4},False)
    assert not rm.family_weight(rings,{rings:x,"rare/Amulets":x},True)


def test_confirmed_craft_uses_single_unambiguous_sale():
    receipt=offer(sold=NOW,sale_ex=9,indexed=NOW-100,elapsed=100)
    attempt=dict(base="iron ring",at=NOW-3*DAY,level=60,rarity="rare",rolls=P["rolls"],
                 material="regal",ex=1,baseline=3)
    result=resale.crafted([attempt],[receipt])
    assert result[0]["profit"]==5 and result[0]["hours"]<1
    assert not resale.crafted([attempt],[receipt,receipt])
    assert not resale.crafted([dict(attempt,at=NOW-50)],[receipt])
    assert not resale.crafted([attempt,attempt],[receipt])
    assert not resale.crafted([attempt],[dict(receipt,level=61)])
    assert not resale.crafted([attempt],[dict(receipt,sale_ex=None)])

def test_confirmed_expense_is_idempotent_and_scoped(tmp_path,monkeypatch):
    from app import craft_cache,market_journal
    from app.main import CraftExpense
    from time import time
    monkeypatch.setattr(craft_cache,"_path",lambda:tmp_path/"local.db")
    entry=CraftExpense(id="attempt-12345",league="L",base="Iron Ring",material="regal",ex=1,
                       output=dict(rolls={},rarity="rare",level=60,baseline=3,
                                   mods=["+90 to maximum Life","+23% to Cold Resistance"]))
    for _ in range(2):
        market_journal.expenses("L",entry)
    steps=market_journal.craft_steps("L",time())
    assert len(steps)==1 and steps[0]["rolls"]==P["rolls"] and steps[0]["baseline"]==3
    assert not market_journal.craft_steps("Other",time())


def test_post_listing_checks_are_not_training_anchors(tmp_path,monkeypatch):
    from app import merchant,price_training,market_sources,market_journal
    from time import time
    now=int(time())
    row=offer(seen=now,indexed=now-2*DAY)
    data=dict(league="L",paired=True,stash=dict(periods=["k"],at=now,league="L",partial=False),
              offers=dict(k=row),sales={})
    store=merchant.MerchantStore(tmp_path/"ledger.json")
    store.write(data)
    monkeypatch.setattr(merchant.overlay_hub.sale_history,"read",lambda:[])
    monkeypatch.setattr(price_training,"collect",lambda *_:{("Rings","rare"):[
        (now-i,"Iron Ring",P["rolls"],3) for i in range(1,6)]})
    monkeypatch.setattr(market_sources,"cached",lambda *_:{})
    monkeypatch.setattr(market_journal,"recipes",lambda *_:[])
    monkeypatch.setattr(market_journal,"craft_steps",lambda *_:[])
    store.capture("L")
    store.capture("L")
    item=store.load()["offers"]["k"]
    assert not item.get("anchor") and len(item["checks"])==1
    assert item["checks"][0]["stage"]==48 and store.analysis["reviews"]["k"]["action"]=="lower"
