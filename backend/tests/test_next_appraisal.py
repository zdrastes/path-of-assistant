from app import forecast_journal, market_journal, sale_demand, local_appraisal, upgrade_routes, item_profile
from app.tools.trade_price import summarize_listings


def test_replay_observed_unsold_and_only_sale_prices():
    now=300000
    history, receipts, offers=[],[],[]
    for i in range(13):
        profile=dict(base="ring",rarity="rare",rolls={"life":20+i})
        quote=dict(amount=5,currency="exalted")
        sale=dict(market=dict(league="L",plans=dict(market=quote),screened=10),
                  outlook=dict(tiers=dict(market=dict(chance="high"))))
        frozen=forecast_journal.snapshot(str(i),now-90002,now-90001,profile,sale,{})
        assert frozen["evidence"]["screened"]==10 and frozen["latency_ms"]==1000
        history.append(frozen)
        row=dict(profile=profile,base="Ring",indexed=now-90000,league="L",**quote)
        if i<3:
            receipts.append(dict(row,sold=now-85000))
        else:
            offers.append(dict(row,seen=now,gap=i==10,changed=i==11,missing=i==12))
    offers[-1]["seen"]=now-89000
    def replay():
        return market_journal.summary("L",receipts,history,{},[],7,now,offers=offers)
    result=replay()
    assert result["validation"]==replay()["validation"]
    assert result["validation"]["bands"]["high"]==dict(n=10,sold=3)
    assert result["validation"]["counts"]==dict(sold=3,active=7,gap=1,repriced=1,missing=1)
    assert result["accuracy"]==dict(price_n=3,error=0,demand_n=10,correct=3)


def test_expected_revenue_cross_currency_and_no_guess():
    plans={k:dict(amount=v,currency="exalted") for k,v in zip(("quick","market","patient"),(8,12,20))}
    tiers={k:dict(probability=v) for k,v in zip(plans,(95,80,35))}
    values=sale_demand.revenue_order(tiers,plans,"exalted",{},lambda k:True)
    assert values==dict(quick=7.6,market=9.6,patient=7)
    plans["patient"]=dict(amount=1,currency="divine")
    assert not sale_demand.revenue_order(tiers,plans,"exalted",{},lambda k:True)
    assert sale_demand.revenue_order(tiers,plans,"exalted",{"divine":100},lambda k:True)["patient"]==35
    del tiers["market"]["probability"]
    assert not sale_demand.revenue_order(tiers,plans,"exalted",{"divine":100},lambda k:True)


def test_free_sockets_and_resistance_distribution():
    parsed=dict(base_type="A",rarity="Rare",sockets=2,empty_sockets=2,resistances={"fire":30,"cold":20},
                defences={"armour":500},implicits=["Immune to Curses"])
    item=dict(base_name="A",explicits=["+30% to Fire Resistance","+20% to Cold Resistance"])
    stats,_=local_appraisal.target(item,parsed,{})
    assert stats["elemental_res"]==50 and not any("fire resistance" in k for k in stats)
    rows=[dict(listing=dict(account=dict(name=str(i)),price=dict(currency="exalted",amount=5 if i<5 else 1)),
               item=dict(baseType="B",extended=dict(ar=500),implicitMods=["Immune to Curses"] if i!=6 else [],
                         explicitMods=["+50% to Lightning Resistance"],sockets=[{},{}],
                         socketedItems=[{}] if i==5 else [])) for i in range(7)]
    raw=summarize_listings(rows,7)
    result=local_appraisal.nearest(raw,{"rarity":"rare"},item,parsed)
    assert result["excluded_slots"]==result["excluded_traits"]==1
    assert result["price"]["listings"]==5 and len(raw["observations"])==7


def test_own_sale_fallback_time_and_league():
    parsed=dict(base_type="Ring",rarity="Rare",explicits=["+25 to Strength","+30 to Dexterity"])
    row=dict(profile=item_profile.overlay_profile({},parsed),league="L",sold=True,at=10,sale_ex=3)
    reference=local_appraisal.receipt_reference("L",{},parsed,[row,dict(row,league="M",sale_ex=80),
        dict(row,at=30),dict(row,sold=False),dict(row,imported=True)],20)
    assert reference["receipts_only"] and reference["median"]==3 and reference["count"]==1
    assert not local_appraisal.receipt_reference("L",{},parsed,[row],1500000)


def test_selected_route_survives_reload_without_cross_profile(tmp_path,monkeypatch):
    monkeypatch.setattr(upgrade_routes.poe2brain,"DATA",tmp_path)
    revision="1"*16
    plan=upgrade_routes.SavedRoute(league="L",revision=revision,mode="balance",steps=[
        dict(slot="leftRing",base="Ring",cost=30,source="buy",done=True),
        dict(slot="mainHandSwap",base="Mace",cost=60,source="buy")])
    selected=upgrade_routes.selected
    selected("hero","L",revision,plan)
    assert selected("hero","L",revision)==plan.model_dump()
    assert not selected("guide","L",revision)
    assert not selected("hero","other",revision)
    assert not selected("hero","L","2"*16)
    selected("hero","L",revision,plan.model_copy(update={"steps":[]}))
    assert not selected("hero","L",revision)
