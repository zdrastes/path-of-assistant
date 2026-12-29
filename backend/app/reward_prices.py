"""Read public exchange categories only. No stash contents or game screenshots are sent."""
import asyncio

from app import craft_replace
from app.item_text_table import load_reverse_table
from app.sale_market import rates_for
from app.tools.trade_price import price_check_enabled


def _catalog(league, category, ru):
    values = craft_replace._prices(league, category)
    names = craft_replace._names.get((category, league), {})
    table = load_reverse_table("ru") if ru else None
    return [(unit, names.get(unit, unit), table.localize_name(names[unit]) if table and unit in names else None, pair)
            for unit, pair in values.items()]


async def rewards(league, ru):
    if not price_check_enabled():
        return {"error":"disabled", "items":[]}
    tasks = [asyncio.to_thread(_catalog, league, category, ru) for category in craft_replace._locks]
    rates, *groups = await asyncio.gather(rates_for(league), *tasks, return_exceptions=True)
    if not isinstance(rates, dict) or not rates:
        return {"error":"rates", "items":[]}
    items = []
    missing = []
    for category, rows in zip(craft_replace._locks, groups):
        if not isinstance(rows, list) or not rows:
            missing.append(category)
            continue
        for unit, name, local, (primary, value) in rows:
            if rates.get(primary):
                items.append(dict(unit=unit, name=name, local=local, category=category,
                                  ex=rates.get(unit, value*rates[primary])))
    return dict(items=items, rates=rates, missing=missing, league=league)
