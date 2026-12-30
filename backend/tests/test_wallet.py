import pytest
from app import wallet


@pytest.fixture
def run(tmp_path,monkeypatch):
    monkeypatch.setattr(wallet.poe2brain,"DATA",tmp_path)
    monkeypatch.setattr("app.receipt_model.enrich",
        lambda rows:[dict(r,sale_ex=r["amount"] if r["currency"]=="exalted" else None) for r in rows])
    def submit(now=10, *, data=None, rates=None, panel=None, league="L", **kwargs):
        change = wallet.Change(**kwargs) if kwargs else None
        return wallet.report(league,data or {},panel or {},rates or {},change,now=now)
    return submit


def sale(at=11):
    return {"sales":{"1":{"league":"L","sold":at,"currency":"exalted","amount":35}},
            "offers":{"never":{"league":"L","amount":10000,"currency":"exalted"}}}


def test_balance_replay_costs_and_league(run):
    run(id="a",kind="balance",amount=150)
    run(12,data=sale(),id="b",kind="purchase",amount=12)
    feed = {**sale(),"craft_expenses":[dict(id="craft1",at=13,ex=18,item="sword")]}
    for stamp in (14,15):
        r = run(stamp,data=feed,id="b",kind="purchase",amount=12)
        assert r["total_ex"]==r["lower_ex"]==155
        assert r["spent"]=={"sword":18}
        assert len(r["events"])==4
        assert r["events"][2]["received"]==12
    assert run(16,data=sale(),league="B")["total_ex"]==0
    with pytest.raises(ValueError):
        run(17,id="b",kind="purchase",amount=11)


def test_late_receipt_and_only_covered_currency(run):
    panel = dict(league="L",balances={"Exalted Orb":180},at={"Exalted Orb":12},
                 pending={"Exalted Orb":18})
    run(10,id="a",kind="balance",currency="divine",amount=3)
    run(13,panel=panel)
    r=run(14,panel=panel,data=sale(),id="prefs",kind="settings",reserve=10,goal=42)
    assert r["total_ex"]==180 and r["lower_ex"]==18
    assert r["unknown"]==["divine"] and r["partial"]
    assert r["events"][1]["covered"] and r["events"][1]["received"]==14
    assert r["reserve"]==10 and r["goal"]==42
    assert run(15,panel=panel,id="fix",kind="balance",amount=170)["lower_ex"]==170


def test_new_conflict_after_manual_balance(run):
    run(10,id="a",kind="balance",amount=180)
    assert run(12,panel={"pending":{"Exalted Orb":18},"stash":{"seen":11}})["lower_ex"]==18


def test_craft_material_is_not_spent_twice_or_erased_by_unrelated_snapshot(run):
    run(10,id="a",kind="balance",amount=10,currency="regal")
    data={"craft_expenses":[dict(id="step",at=11,ex=.4,material="regal",item="ring")]}
    r=run(12,data=data,rates={"regal":.5},id="b",kind="balance",amount=100)
    assert r["lower_ex"]==104.5 and r["spent"]=={"ring":.4}


def test_detailed_receipt_replaces_page_credit(run):
    from app.merchant import reconcile_sales
    data=sale()
    data["sales"]["1"].update(name="Rare Ring",visible=True)
    run(12,data=data)
    data["sales"]["2"]=dict(data["sales"]["1"],name="Rare",base="Ring",visible=False)
    reconcile_sales(data["sales"])
    assert run(13,data=data)["total_ex"]==35
    assert len(run(14,data=data)["events"])==1


def test_exchange_and_rate_freeze(run):
    run(id="a",kind="balance",amount=20)
    r=run(11,id="b",kind="exchange",amount=10,to_currency="regal",to_amount=20,rates={"regal":.5})
    assert r["total_ex"]==20
    assert [e["kind"] for e in r["events"]].count("exchange")==2
    r=run(12,rates={"regal":2},data={**sale(),"sales":{"r":dict(league="L",sold=11,currency="regal",amount=1)}})
    assert r["total_ex"]==52
    assert next(e["ex"] for e in r["events"] if e["id"]=="credit:b")==10
    assert next(e["ex"] for e in r["events"] if e["kind"]=="sale") is None


def test_unknown_craft_never_free(run):
    run(id="a",kind="balance",amount=100)
    r=run(11,id="c",kind="craft",amount=1,currency="unknown",item="key")
    assert r["lower_ex"]==0 and r["spent"]["key"] is None
    assert run(12,rates={"unknown":12})["spent"]["key"] is None
    assert run(12,rates={"unknown":12})["lower_ex"]==88


def test_future_fx_and_same_second_manual_debit(run):
    from app.sale_market import RateBook
    rates=RateBook({"regal":2},{"regal":11})
    run(10,id="a",kind="balance",amount=6,currency="regal",rates=rates)
    r=run(10,id="b",kind="purchase",amount=2,currency="regal",rates=rates)
    assert r["balances"][0]["amount"]==4 and r["unknown"]==["regal"]
    r=run(12,rates=rates)
    assert r["total_ex"]==8 and r["events"][0]["rate"] is None
