from types import SimpleNamespace
import pytest

from app import craft_alternatives as a, route_tree


def test_low_chance_is_not_a_rejection_and_failure_price_matters():
    result = a.one_roll(5,1,.002,3500,2)
    assert result["zero"] == pytest.approx(1)
    assert result["observed"] == pytest.approx(.002*3500+.998*2-1-5)
    unknown = a.one_roll(5,1,.25,12)
    assert unknown["required"] == 4
    assert unknown["retained"] == pytest.approx(.75)


def test_different_methods_and_conditional_weights():
    card = dict(base_ex=5, complete=False, equipment={"rune":dict(name="Test",effect="Life",
                cost=1,median=9,count=5)},routes=[dict(unit="transmute",cost=1,chance=.002,price=6000)])
    rows = a.compare(card)["rows"]
    assert [(r["unit"],r["conditional"]) for r in rows]==[("transmute",True),("rune",False)]
    assert rows[-1]["ev"]==3
    assert a.compare(card,seconds=0)["truncated"]
    replacement=dict(side="Suffix",plain_risk=a.one_roll(5,1,.5,20), complete=True)
    full = a.compare(dict(base_ex=5,replacements=[replacement]))
    assert [r["unit"] for r in full["rows"]]==["chaos"]


def test_branch_price_uses_future_costs_only():
    risk = a.scenarios(15,3,23,.5,max_cost=6)
    card=dict(simulator=dict(base=15,goals=[dict(label="Life")],
        tree=dict(risk=risk,steps=[dict(unit="transmute",cost=1,goal=0),dict(unit="aug",cost=5)])))
    option = a.compare(card)["rows"][0]
    assert option["firstCost"]==1 and option["ev"]==5 and option["exposure"]==21
    assert option["required"]==0


def test_time_limit_never_returns_a_partial_winning_branch():
    pool=SimpleNamespace(missing=0)
    assert route_tree.solve(pool,"normal",{}, {("magic",(0,)):(50,3)}, {},5,seconds=0)=={"reason":"timeout"}
