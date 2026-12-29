"""One opt-in, guarded query for a slot. Compare only readable, affordable offers on a copy of PoB."""
import asyncio
import re
import time

from app import item_upgrades, market_watch, sale_market
from app.item_trial import try_item
from app.tools import trade_price


def search_spec(xml, engine, audit, slot, cap, goal):
    current = next((s for s in audit.get("slots", []) if
                    item_upgrades.POB_TO_PAPERDOLL_ALL_SETS.get(s["slot"]) == slot), None)
    if not current or not current.get("type"):
        return None
    level = int(audit.get("level") or 1)
    mods = item_upgrades._wearable_mods(current.get("mods") or [], level, 2)
    spec = dict(category=current["type"], rarity="rare", corrupted=False, max_level=level,
                max_price=cap, price_currency="exalted")
    if mods:
        trials = engine.try_mods(xml, current["slot"], [item_upgrades._rolled(m) for m in mods]+[[]])
        stat = (audit.get("dps_stat") or "CombinedDPS") if goal=="dps" else "TotalEHP"
        if trials and trials[-1]:
            gains = [((s.get(stat) or 0)-(trials[-1].get(stat) or 0), i)
                     for i,s in enumerate(trials[:-1]) if s and len(mods[i]["lines"])==1]
            best = [mods[i] for gain,i in sorted(gains,reverse=True) if gain>0][:4]
            if best:
                spec.update(stats=item_upgrades.trade_spec(current["type"],best,level)["stats"], min_matches=1)
    return current["slot"], spec


def evaluate(xml, engine, slot, offers, rates, cap, goal):
    ranked, checked = [], 0
    start = time.monotonic()
    for offer in offers:
        if checked>=12 or time.monotonic()-start>8:
            break
        item = offer["item"]
        price = offer["amount"] * rates.get(offer["currency"], 0)
        if (not 0 < price <= cap or not isinstance(item.get("baseType"), str)
                or not item["baseType"] or re.search(r"[\r\n{}]",item["baseType"])):
            continue
        lines = []
        for field in ("implicitMods","explicitMods","fracturedMods","runeMods"):
            for line in item.get(field) or []:
                if isinstance(line,dict):
                    line = line.get("description")
                if isinstance(line,str):
                    lines.append(trade_price._TRADE_TAG.sub(r"\1",line))
        if not lines or any(len(m)>300 or re.search(r"[\n\r{}]",m) for m in lines):
            continue
        quality = None
        for prop in item.get("properties") or []:
            if prop.get("name")=="Quality" and (match:=re.search(r"\d+",str(prop.get("values")))):
                quality = int(match[0])
        checked += 1
        trial = try_item(xml, engine, base=item["baseType"], mods=lines, slot=slot, quality=quality)
        result = next((r for r in trial.get("results",[]) if r.get("slot")==slot), None)
        if not result or trial.get("not_calculated") or result.get("attributes_short"):
            continue
        gain = result.get(goal+"_pct") or 0
        if gain>0:
            ranked.append(dict(name=item.get("name") or item["baseType"], base=item["baseType"], mods=lines,
                               amount=offer["amount"], currency=offer["currency"], ex=price, gain=gain,
                               dps=result.get("dps_pct"), ehp=result.get("ehp_pct"), changes=result.get("changes")))
    ranked.sort(key=lambda r:(-r["gain"], r["ex"]))
    return dict(checked=checked, upgrades=ranked[:5], limited=len(offers)>checked)


async def search(xml, engine, audit, slot, cap, goal):
    if not trade_price.price_check_enabled():
        return dict(error="disabled")
    params = await asyncio.to_thread(search_spec, xml, engine, audit, slot, cap, goal)
    if not params:
        return dict(error="slot")
    target, spec = params
    raw = await trade_price.price_check(spec)
    view = {k:raw.get(k) for k in ("url","total","error","retry_after_seconds")}
    if raw.get("error"):
        return view
    offers = market_watch.trials(raw)
    if not offers and raw.get("total"):
        return {**view, "error":"no_trials"}
    rates = await sale_market.rates_for(raw["league"]) if any(o["currency"]!="exalted" for o in offers) else {}
    result = await asyncio.to_thread(evaluate, xml, engine, target, offers, {**rates,"exalted":1}, cap, goal)
    return {**view, **result}
