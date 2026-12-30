import pytest
from app import wallet


@pytest.fixture
def journal(tmp_path,monkeypatch):
    monkeypatch.setattr(wallet.poe2brain,"DATA",tmp_path)
    def run(stamp, data=None, panel=None, **kwargs):
        req=wallet.Change(**kwargs) if kwargs else None
        return wallet.report("L",dict(data or {},chain_ids=["one","two"]),panel or {},{},req,now=stamp)
    return run


def test_prior_panel_and_already_charged_batched_cost(journal):
    panel=dict(history=[dict(name="exalted",value=100,observed=1,action="edit"),
                        dict(name="exalted",value=55,observed=2,action="dismiss")],
               balances={"exalted":90},at={"exalted":3})
    data=dict(craft_expenses=[dict(id="batch",at=4,ex=3,item="one",material="exalted",covered=True)],
              purchases=[dict(id="buy",at=4,ex=2,item="two",covered=True)])
    for stamp in [5,6]:
        r=journal(stamp,data,panel)
        assert r["total_ex"]==90 and r["spent"]["one"]==3
        assert [g["amount"] for g in r["gaps"]]==[5]


def test_missing_steps_and_purchase_correction(journal):
    journal(1,id="start",kind="balance",amount=100)
    journal(2,id="known",kind="craft",amount=3,item="one")
    panel=dict(balances={"Exalted Orb":90},at={"Exalted Orb":4})
    gap=journal(4,panel=panel)["gaps"][0]
    assert gap["amount"]==7
    data=dict(purchases=[dict(id="buy",at=3,ex=2,item="two")])
    assert journal(5,data,panel)["gaps"][0]["amount"]==5
    request=dict(id="share",kind="allocate",gap=gap["id"],revision=0)
    with pytest.raises(ValueError):
        journal(6,data,panel,**request,shares={"one":6})
    with pytest.raises(ValueError):
        journal(6,data,panel,**request,shares={"other":1})
    for now in [7,8]:
        r=journal(now,data,panel,**request,shares={"one":3,"two":2})
        assert r["total_ex"]==90 and r["spent"]=={"one":6,"two":2}
        assert len(r["events"])==4 and len(r["gaps"])==1
        assert r["gaps"][0]["remaining"]==0
    with pytest.raises(ValueError):
        journal(9,**dict(request,id="other"),shares={})
    r=journal(10,**dict(request,id="fix",revision=1),shares={"two":4})
    assert r["spent"]=={"one":3,"two":4} and r["gaps"][0]["remaining"]==1
    assert r["total_ex"]==90
    data["purchases"].append(dict(id="late",at=3,ex=2,item="one"))
    r=journal(11,data,panel)
    assert r["gaps"][0]["conflict"] and r["spent"]["two"] is None
    assert r["total_ex"]==90


def test_incoming_and_unpriced_gap(journal):
    journal(1,id="a",kind="balance",currency="regal",amount=20)
    journal(2,id="b",kind="income",currency="regal",amount=10)
    journal(3,id="c",kind="balance",currency="exalted",amount=100)
    gap=journal(4,id="d",kind="balance",currency="regal",amount=28)["gaps"][0]
    assert gap["income"]==10 and gap["amount"]==2
    r=journal(5,id="attr",kind="allocate",shares={"one":2},revision=0,gap=gap["id"])
    assert r["spent"]["one"] is None and r["allocation_rows"][0]["ex"] is None
    assert r["total_ex"]==100


def test_late_confirmed_step_requires_review_even_for_partial_split(journal):
    journal(1,id="a",kind="balance",amount=10)
    gap=journal(3,id="b",kind="balance",amount=5)["gaps"][0]
    journal(4,id="assign",kind="allocate",shares={"one":1},revision=0,gap=gap["id"])
    data=dict(craft_expenses=[dict(id="step",at=2,ex=1,material="exalted",item="one")])
    r=journal(5,data)
    assert r["gaps"][0]["conflict"] and r["spent"]["one"] is None
    r=journal(6,data,id="correct",kind="allocate",shares={},revision=1,gap=gap["id"])
    assert r["spent"]["one"]==1 and r["total_ex"]==5
