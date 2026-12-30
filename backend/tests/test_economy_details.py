from app import economy_details as ed, resale


def test_frozen_quote_rate():
    sale=dict(league="A",sold=100,amount=2,currency="regal")
    rates={"regal":.25}
    entry=dict(at=5,sale=dict(outlook=dict(rates=rates),market=dict(plans=dict(market=dict(amount=1,currency="exalted")))))
    def row():
        return ed.audit([sale],[(entry,"matched")],"A",0,200)[0]
    assert row()["error"]==100
    rates.clear()
    assert row()["reason"]=="no_rate" and "error" not in row()
    assert not ed.audit([sale],[(entry,"matched")],"B",0,200)


def test_realized_profit_requires_unique_full_match(monkeypatch):
    mods=["+20 to maximum Life","+15 to Strength"]
    rolls=resale.normalized(mods)
    step=dict(base="iron ring",at=5,material="aug",ex=1,baseline=2,level=50,rarity="magic",mods=mods,rolls=rolls)
    sale=dict(league="A",level=50,sold=100,indexed=10,amount=8,currency="exalted",
              profile=dict(base="iron ring",rarity="magic",rolls=rolls,groups=dict(explicit=list(mods))))
    step["signature"]=ed.signature({"explicit":mods},0)
    attempts=[step]
    monkeypatch.setattr(ed.market_journal,"craft_steps",lambda *_:attempts)
    monkeypatch.setattr(ed.receipt_model,"enrich",lambda rows:[dict(sale_ex=8) for r in rows])
    def result(rows):
        return ed.craft_report(rows,[(5,"iron ring",1,"aug")],"A",0,200)
    assert result([sale])["profit"]==5
    assert result([sale,sale])["unmatched"]==1
    assert result([dict(sale,indexed=3)])["profit"] is None
    attempts.append(step)
    assert result([sale])["profit"] is None
    attempts.pop()
    assert ed.signature({"explicit":mods},1)!=step["signature"]
    assert ed.signature({"explicit":mods,"implicit":["+10 to Strength"]},0)!=step["signature"]
    sale["profile"]["groups"]["explicit"].append("+10 to Dexterity")
    assert result([sale])["profit"] is None
