"""Read-only, single-roll resale comparison. Asking prices never imply drop or sale odds."""
import asyncio
import math
import statistics

from app.craft_plan import CraftSpec
from app.craft_base import base_goals, base_report
from app.item_parser import looks_like_item_copy, parse_single_item
from app.item_ratings import RANGE, _signature
from app.item_sale import ai_advice, craft_potential
from app.item_translate import is_english_item, translate_item_offline
from app.item_value import assess_item
from app.pob_engine import pob_engine
from app.tools.trade_price import _rolls, price_check


def inspect_item(raw):
    if not looks_like_item_copy(raw):
        return None
    if not is_english_item(raw):
        result = translate_item_offline(raw)
        if not result.get("ok"):
            return None
        raw = result["text"]
    parsed = parse_single_item(raw)
    item = pob_engine.item_mods(raw) or {}
    value = assess_item(item)
    return item, parsed, value, craft_potential(item, parsed, value)


def targets(item, level, space):
    """Only numeric single-line families available at this ilvl and on a free side."""
    if not level:
        return {}
    existing = {_signature(line) for line in item["explicits"]}
    used = {mod.get("group") for mod in item["mods"]
            if any(_signature(line) in existing for line in mod["lines"])}
    pool = {}
    for mod in item["mods"]:
        side = {"Prefix": "prefixes", "Suffix": "suffixes"}.get(mod["type"])
        if (not space.get(side) or not mod.get("group") or mod["group"] in used
                or len(mod["lines"]) != 1 or not 0 < (mod.get("level") or 0) <= level):
            continue
        line = mod["lines"][0]
        lo = _rolls([RANGE.sub(r"\2", line)], {})
        hi = _rolls([RANGE.sub(r"\3", line)], {})
        if not lo or lo.keys() != hi.keys():
            continue
        key, (_, minimum) = next(iter(lo.items()))
        maximum = hi[key][1]
        if 0 < minimum <= maximum:
            pool.setdefault(key, []).append((minimum, maximum, mod["type"]))
    return pool


def compare(pool, observations, rates, base, cost, upgrade=False):
    """Compare lower-quartile asks against both the existing item and peers lacking that roll."""
    options = []
    for key, tiers in pool.items():
        with_roll, without = [], []
        for row in observations:
            rate = rates.get(row["currency"])
            rolls = row.get("rolls") or {}
            if not rate or not rolls:
                continue
            amount = rate * row["amount"]
            if key not in rolls:
                without.append(amount)
            elif any(lo <= rolls[key] <= hi for lo, hi, _ in tiers):
                with_roll.append((amount, rolls[key]))
        if len(with_roll) < 3 or len(without) < 3:
            continue
        mid = statistics.median_low(v for _, v in with_roll)
        asks = sorted(a for a, _ in with_roll)
        q1 = asks[(len(asks)-1)//4]
        if asks[math.ceil(3*(len(asks)-1)/4)] > q1 * 3:
            continue
        # A rare upgrade changes the baseline rarity. Do not treat other rare items as the magic one.
        before = base if upgrade else max(base, statistics.median(without))
        gain = q1 - before
        options.append(dict(key=key, roll=mid, after=q1, before=before, cost=cost,
                            net=gain-cost, needed=100*cost/gain if gain > cost else None,
                            count=len(asks), control=len(without)))
    return sorted(options, key=lambda x: (x["net"], x["count"]), reverse=True)


async def estimate_routes(item, parsed, space, sale):
    market = sale.get("market") or {}
    plan = (market.get("plans") or {}).get("market")
    if not sale.get("_basis") or not plan or market.get("reference_count"):
        return None, []
    raw, exchange, _, _, spec = sale["_basis"]
    rates = {**exchange, "exalted": 1.0}
    base = plan["amount"] * rates.get(plan["currency"], 0)
    if not base:
        return None, []
    magic = item["rarity"] == "MAGIC"
    routes = []
    def add(unit, data, slots):
        if (unit not in rates or data.get("error") or data.get("reliability", {}).get("partial")
                or data.get("league") != raw.get("league")):
            return
        pool = targets(item, parsed.get("item_level"), slots)
        options = compare(pool, data.get("observations") or [], rates, base, rates[unit], unit == "regal")
        if options:
            routes.append({**options[0], "unit": unit, "alternatives": options[1:3]})

    add("aug" if magic else "exalted", raw, space)
    if magic and "regal" in rates and item.get("type") not in {"Flask", "Charm", "Relic"}:
        # A second price check only for a change in rarity. Same guard, currency table and league.
        extra = 1 if item.get("type") == "Jewel" else 2
        slots = {k: space[k] + extra for k in ("prefixes", "suffixes")}
        try:
            rare = await price_check({**spec, "rarity": "rare", "league": raw["league"]})
            add("regal", rare, slots)
        except (OSError, ValueError, TimeoutError, KeyError):
            pass
    return base, sorted(routes, key=lambda r: r["net"], reverse=True)


def report(base, routes, ru):
    def tr(a, b):
        return a if ru else b

    if base is None:
        return tr("**Не тратьте валюту.** Нет надёжной цены исходной вещи или курса в ex. Проверьте оценку Alt+E.",
                  "**Hold off.** No reliable starting price or exchange rate. Check Alt+E.")
    if not routes:
        return tr(f"**Пока не крафтить.** Ориентир без изменений ≈ {base:g} ex. Не хватает аналогов с доступным свойством и без него или курса материала.",
                  f"**Hold off.** As-is ≈ {base:g} ex. Missing matched groups or material price.")
    best = routes[0]
    names = {"exalted": tr("Сфера возвышения", "Exalted Orb"),
             "regal": tr("Сфера царей", "Regal Orb"), "aug": tr("Сфера усиления", "Orb of Augmentation")}
    if best["net"] <= 0:
        verdict = tr("Не крафтить — выгоднее оставить как есть", "Skip crafting — keep as is")
    else:
        verdict = tr(f'Лучший вариант при удаче — {names[best["unit"]]}. Без подтверждённого шанса безопаснее продать как есть.',
                     f'Best on hit — {names[best["unit"]]}. Selling as is is safer without verified odds.')
    lines = [f"**{verdict}**"]
    for row in routes:
        net = row["net"]
        name = names[row["unit"]]
        key = row["key"].replace("#", f'{row["roll"]:g}')
        lines.extend([f'**1 × {name}** · ≈ {row["cost"]:.3g} ex',
                      tr(f'Цель при удаче — {key} ({row["count"]} аналогов с модом, {row["control"]} без).',
                         f'Target on hit — {key} ({row["count"]} with, {row["control"]} without).'),
                      tr(f'Сейчас ≈ {row["before"]:.3g} ex → при удаче ≈ {row["after"]:.3g} ex. Разница после затрат **{net:+.3g} ex**.',
                         f'Before ≈ {row["before"]:.3g} ex → hit ≈ {row["after"]:.3g} ex. Net change **{net:+.3g} ex**.')])
        if row["needed"]:
            threshold = math.ceil(row["needed"]*10)/10
            lines.append(tr(f'Для окупаемости нужно ≈ {threshold:g}% успеха, если промах не снизит цену.',
                            f'Break-even ≈ {threshold:g}% if a miss preserves the price.'))
        if row["alternatives"]:
            lines.append(tr("Другие исходы той же попытки", "Other outcomes of this roll") + " · " +
                         " · ".join(f'{r["key"].replace("#", str(r["roll"]))} ({r["net"]:+.3g} ex)'
                                    for r in row["alternatives"]))
    if best["net"] > 0:
        lines.append(tr("Мод случайный. Если риск приемлем, проверьте свободное место, используйте одну сферу и заново оцените предмет через Alt+E. При промахе остановитесь. Можно потерять цену сферы и ценность свободного места.",
                        "Random outcome. If accepting risk, check the open slot, use one orb and reprice with Alt+E. Stop on a miss. You risk the orb and the open slot."))
    lines.append(tr("Сравнение по объявлениям. Фактический шанс и цена сделки неизвестны. Другие моды тоже влияют на цену.",
                    "Based on asks. Actual odds and sale price are unknown. Other mods affect price too."))
    return "\n\n".join(lines)


async def profit_plan(spec: CraftSpec, market_lookup):
    ru = spec.language == "ru"
    token = lambda text: {"type": "token", "text": text}
    advice = None
    try:
        facts = await asyncio.to_thread(inspect_item, spec.item.strip())
        if not facts:
            yield token("Не удалось прочитать предмет. Скопируйте его целиком." if ru else "Copy the complete item.")
            yield {"type": "done", "usage": {}}
            return
        item, parsed, value, space = facts
        magic = item.get("rarity") == "MAGIC"
        if (space.get("status") in {"unknown", "locked", "unique"} or not parsed.get("item_level")
                or (space["status"] == "full" and not magic)
                or item.get("type") in {"Flask", "Charm", "Relic"}):
            yield token("**Не тратьте валюту.** Обычное добавление мода недоступно или не удалось проверить уровень и свободные места."
                        if ru else "**Hold off.** Cannot verify an available roll or item level.")
            yield {"type": "done", "usage": {}}
            return
        if space["status"] == "base":
            pool = targets(item, parsed["item_level"], {"prefixes": 1, "suffixes": 1})
            goals = base_goals(pool)
            label = f'**{parsed["base_type"]} · ilvl {parsed["item_level"]}**'
            yield token(label + (" · белая база\n\n" if ru else " · normal base\n\n"))
            sale = await market_lookup(item, parsed, value, lambda _: None)
            yield token(await base_report(sale, goals, price_check, ru))
            yield {"type": "done", "usage": {}}
            return
        advice = asyncio.create_task(ai_advice(item, parsed, value, space))
        sale = await market_lookup(item, parsed, value, lambda _: None)
        base, routes = await estimate_routes(item, parsed, space, sale)
        yield token(report(base, routes, ru))
        try:
            comment = await asyncio.wait_for(advice, timeout=12)
            if comment and comment.get("explanation"):
                yield token(("\n\n**Кому полезно** · " if ru else "\n\n**Buyer fit** · ") + comment["explanation"])
        except Exception:
            pass
    except Exception:
        yield token("**Не тратьте валюту.** Не удалось завершить сравнение." if ru else "**Hold off.** Comparison unavailable.")
    finally:
        if advice is not None and not advice.done():
            advice.cancel()
    yield {"type": "done", "usage": {}}
