"""Read-only, single-roll resale comparison. Asking prices never imply drop or sale odds."""
import asyncio
import sqlite3
import math
import re
import statistics

from app import hot_priority, abyss_preview, craft_cache, craft_replace, craft_simulator, craft_special, craft_review, craft_alternatives
from app.craft_plan import CraftSpec
from app.craft_base import _minimum, base_goals, base_quote, base_report, decision_card, preview_odds, stat_label
from app.craft_odds import craft_pool, expected_return, percent
from app.item_parser import looks_like_item_copy, parse_single_item
from app.item_ratings import RANGE, _signature
from app.item_sale import ai_advice, craft_potential
from app.item_translate import is_english_item, translate_item_offline
from app.item_value import assess_item
from app.pob_engine import pob_engine
from app.tools.trade_price import _rolls, price_check


def _charm_copy(raw):
    """Strip only identifiable Russian display text. Never drop a rolled mod or lock flag."""
    header = raw.split("--------", 1)[0].splitlines()
    if not header or header[0].strip() != "Класс предмета: Обереги":
        return raw
    skip = re.compile(r"^(?:Длится [\d,.]+ сек|Действует [\d,.]+ сек|(?:Расходует|Использует|Тратит) \d+ из \d+ заряд|"
                      r"(?:Сейчас зарядов|Зарядов сейчас|Текущее количество зарядов|Заряды|Содержит зарядов): \d+|"
                      r"(?:Сейчас |В данный момент )?(?:содержит|имеет) \d+ заряд|"
                      r"Вставьте (?:в пояс|в ячейку для оберега)|Поместите (?:в пояс|в ячейку для оберега)|"
                      r"Для извлечения щ[её]лкните|Восстанавливает заряды при убийстве)", re.I)
    return "\n".join(line for line in raw.splitlines() if not skip.match(line.strip()))


def inspect_item(raw):
    if not looks_like_item_copy(raw):
        return None
    if not is_english_item(raw):
        result = translate_item_offline(_charm_copy(raw))
        if not result.get("ok"):
            return None
        raw = result["text"]
    # Advanced copies include the range after each actual roll (e.g. 17(13-20)).
    raw = re.sub(r"(?<=\d)\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)", "", raw)
    parsed = parse_single_item(raw)
    abyss_preview.mark(raw, parsed)
    if re.search(r"\((?:fractured|crafted)\)|\{\s*(?:fractured|crafted)", raw, re.I):
        parsed["other_special"] = True
    if any(tag in raw.lower() for tag in ("(fractured)", "(desecrated)", "(crafted)", "{fractured", "{desecrated")):
        parsed["special_affixes"] = True
    item = pob_engine.item_mods(raw, crafting=True) or {}
    if item.get("type") == "Charm" and item.get("charm_buff"):
        lines = list(item.get("explicits") or [])
        for buff in item["charm_buff"]:
            if lines.count(buff) == 1 and not any(
                    _signature(buff) == _signature(line) for mod in item.get("mods", []) for line in mod["lines"]):
                lines.remove(buff)
        item["explicits"] = lines
    if item.get("base_name") and item.get("rarity") in {"NORMAL", "MAGIC"}:
        parsed["base_type"] = item["base_name"]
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
        if (mod.get("genesis_only") or not space.get(side) or not mod.get("group") or mod["group"] in used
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


def compare(pool, observations, rates, base, cost, upgrade=False, controls=None):
    """Compare lower-quartile asks against both the existing item and peers lacking that roll."""
    options = []
    for key, tiers in pool.items():
        with_roll, without = [], []
        if controls is not None:
            without = [r["amount"] * rates[r["currency"]] for r in controls
                       if rates.get(r["currency"]) and key not in (r.get("rolls") or {})]
        for row in observations:
            rate = rates.get(row["currency"])
            rolls = row.get("rolls") or {}
            if not rate or not rolls:
                continue
            amount = rate * row["amount"]
            if key not in rolls:
                if controls is None:
                    without.append(amount)
            elif any(lo <= rolls[key] <= hi for lo, hi, _ in tiers):
                with_roll.append((amount, rolls[key]))
        if len(with_roll) < 3 or len(without) < 3:
            continue
        mid = statistics.median_low(v for _, v in with_roll)
        from app.sale_market import outcome_price
        asks = [a for a, _ in with_roll]
        q1 = outcome_price(asks)
        if not q1:
            continue
        # A rare upgrade changes the baseline rarity. Do not treat other rare items as the magic one.
        before = base if upgrade else max(base, statistics.median(without))
        gain = q1 - before
        options.append(dict(key=key, roll=mid, after=q1, before=before, cost=cost,
                            net=gain-cost, needed=100*cost/gain if gain > cost else None,
                            count=len(asks), control=len(without), minimum=min(v for _, v in with_roll)))
    return sorted(options, key=lambda x: (x["net"], x["count"]), reverse=True)


def _price_rolls(options, pool, odds, unit, base, cost, floor):
    """Only price single-line outcomes. Each add can land at most one such outcome."""
    priced = []
    for row in options:
        key = row["key"]
        if row["after"] < floor:
            continue
        # compare()'s quote is based on the full observed group, not only its best rolls.
        threshold = row["minimum"]
        intervals = [(max(lo, threshold), hi) for lo, hi, _ in pool[key] if hi >= threshold]
        chance = odds.chance({key: intervals}, unit)
        if chance:
            priced.append({**row, "chance": chance, "roll": threshold, "cost": cost,
                           "before": base, "net": row["after"] - base - cost})
    if not priced:
        return None
    priced.sort(key=lambda r: r["chance"] * r["after"], reverse=True)
    hit = sum(r["chance"] for r in priced)
    revenue = sum(r["chance"] * r["after"] for r in priced)
    return {**priced[0], "unit": unit, "alternatives": priced[1:3], "hit": hit,
            "profit_chance": min(1., sum(r["chance"] for r in priced if r["net"] > 0)),
            "ev": expected_return(hit, revenue / hit, base, cost),
            "preserved": expected_return(hit, revenue / hit, base, cost, base)}


async def search_target(item, sale, sim, odds=None):
    """Reserve one search for the reachable tier that cheap mixed samples tend to miss."""
    example = (sim or {}).get("example")
    market = sale.get("market") or {}
    if not example or not sale.get("_basis") or not item.get("base_name") or market.get("error"):
        return
    raw, _, _, _, spec = sale["_basis"]
    from app import craft_market
    await asyncio.to_thread(craft_market.scout, item, sim, sale, odds)
    example = sale.get("_target") or example
    line = craft_simulator._line(sim["goals"][example["goal"]]["mod"])
    if not line or line[1] <= 0 or raw.get("error") or not raw.get("league"):
        return
    key, low, high = line
    unit = sim["methods"][example["method"]]["units"][-1]
    rarity = example.get("rarity") or ("magic" if unit in ("transmute", "aug") else "rare")
    query = {**spec, "base_type": item["base_name"], "rarity": rarity, "league": raw["league"],
             "stats": [{"text": key, "min": low, "max": high, "type": "explicit"}]}
    query.pop("min_matches", None)
    if example.get("other") is not None:
        second, lo, hi = craft_simulator._line(sim["goals"][example["other"]]["mod"])
        query["stats"].append({"text": second, "min": lo, "max": hi, "type": "explicit"})
        sale["_pair_filter"] = True
    if spec.get("stats"):
        query["required_stats"] = [*(spec.get("required_stats") or []), *spec["stats"]]
    try:
        result = await craft_cache.peer_price(query, sale, price_check)
    except (OSError, ValueError, TimeoutError, KeyError):
        result = {"error": "network_error"}
    sale["_focus"] = (rarity, result)
    sale["_focus_key"] = key
    sale["_focus_query"] = query


async def estimate_routes(item, parsed, space, sale, odds=None):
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
    def add(unit, data, slots, focused=None):
        if (unit not in rates or data.get("error") or data.get("reliability", {}).get("partial")
                or data.get("league") != raw.get("league")):
            return
        pool = focused or targets(item, parsed.get("item_level"), slots)
        sale.setdefault("_craft_peers", {})["rare" if unit in ("regal", "exalted") else "magic"] = data
        offers = data.get("observations") or []
        controls = None
        if focused:
            # One orb cannot produce a fully crafted six-affix competitor.
            max_lines = len(item["explicits"]) + 1
            offers = [r for r in offers if 0 < (r.get("explicit_lines") or 0) <= max_lines]
            controls = raw.get("observations") or []
        options = compare(pool, offers, rates, base, rates[unit], unit == "regal" or bool(focused), controls)
        if odds and (priced := _price_rolls(options, pool, odds, unit, base, rates[unit], rates.get("regal", 0))):
            routes.append(priced)
            return
        if options:
            routes.append({**options[0], "unit": unit, "alternatives": options[1:3]})

    if magic and item.get("weapon") and item.get("base_name") and raw.get("league"):
        # A DPS-only sample of the cheapest weapons rarely contains the target roll.
        # Keep the original sample as the control, and query the actual upgraded base.
        async def upgrade(unit, rarity, extra):
            if unit not in rates:
                return
            slots = {k: space[k] + extra for k in ("prefixes", "suffixes")}
            pool = targets(item, parsed["item_level"], slots)
            goals = base_goals(pool, odds)
            if not goals:
                return
            stats = [{"text": key, "min": min(ranges)[0], "type": "explicit"} for key, ranges in goals.items()]
            query = {**spec, "base_type": item["base_name"], "rarity": rarity,
                     "league": raw["league"], "stats": stats, "min_matches": 1}
            try:
                data = await craft_cache.peer_price(query, sale, price_check)
            except (OSError, ValueError, TimeoutError, KeyError):
                return
            focused = {key: [t for t in pool[key] if t[:2] in bounds] for key, bounds in goals.items()}
            sale.setdefault("_peer_filters", {})[rarity] = stats
            add(unit, data, slots, focused)

        await asyncio.gather(upgrade("aug", "magic", 0), upgrade("regal", "rare", 2))
    elif magic and "regal" in rates and item.get("type") not in {"Flask", "Charm", "Relic"}:
        add("aug", raw, space)
        # A second price check only for a change in rarity. Same guard, currency table and league.
        extra = 1 if item.get("type") == "Jewel" else 2
        slots = {k: space[k] + extra for k in ("prefixes", "suffixes")}
        try:
            rare = await craft_cache.peer_price({**spec, "rarity": "rare", "league": raw["league"]}, sale, price_check)
            add("regal", rare, slots)
        except (OSError, ValueError, TimeoutError, KeyError):
            pass
    elif magic:
        add("aug", raw, space)
    elif item.get("base_name"):
        # A DPS-only search cannot establish an upgrade. Check all retained rolls in the simulator.
        sale.setdefault("_craft_peers", {})["rare"] = raw
    return base, sorted(routes, key=lambda r: ("ev" in r, r.get("ev", r["net"])), reverse=True)


def unpriced_odds(item, parsed, space, odds, ru, sale=None, base=None):
    """Keep local roll odds useful when the market is unavailable or too thin."""
    if not odds:
        return ""
    magic = item["rarity"] == "MAGIC"
    units = ([("aug", 0), ("regal", 2)] if magic else [("exalted", 0)])
    result = []
    rates = ((sale or {}).get("_basis") or (None, {}))[1]
    for unit, extra in units:
        slots = {k: space[k] + extra for k in ("prefixes", "suffixes")}
        goals = base_goals(targets(item, parsed["item_level"], slots), odds)
        options = []
        for key, ranges in goals.items():
            chance = odds.chance({key: ranges}, unit)
            if chance:
                options.append(f"{key.replace('#', f'{min(ranges)[0]:g}')} · {percent(chance)}")
        if options:
            heading = f"**1 × {unit}**"
            if base and rates.get(unit):
                minimum = _minimum(base, rates[unit], {**rates, "exalted": 1.0})
                heading += (f" · для прибыли с одной попытки нужна продажа от {minimum}"
                            if ru else f" · minimum profitable one-attempt sale {minimum}")
            result.append(heading + "\n\n" + "\n".join(f"- {o}" for o in options))
    return "\n\n" + "\n\n".join([odds.note(ru), *result]) if result else ""


def report(base, routes, ru, odds=None, plan=None):
    def tr(a, b):
        return a if ru else b

    if base is None:
        return tr("**Не тратьте валюту.** Нет надёжной цены исходной вещи или курса в ex. Проверьте оценку Alt+E.",
                  "**Hold off.** No reliable starting price or exchange rate. Check Alt+E.")
    quote = base_quote(base, plan)
    if not routes:
        return tr(f"**Прибыль пока не подтверждена.** Без крафта — {quote}. Недостаточно сопоставимых цен или нет курса сферы.",
                  f"**Profit unconfirmed.** As-is — {quote}. Missing comparable asks or orb price.")
    best = routes[0]
    names = {"exalted": tr("Сфера возвышения", "Exalted Orb"),
             "regal": tr("Сфера царей", "Regal Orb"), "aug": tr("Сфера усиления", "Orb of Augmentation")}
    if "ev" in best and not odds.complete:
        verdict = tr("Модель неполная. Пока не рискуйте предметом.", "Incomplete model. Hold off.")
    elif "ev" in best and best["ev"] > 0:
        verdict = tr(f'По расчёту выгоднее {names[best["unit"]]} · {best["ev"]:+.3g} ex за попытку.',
                     f'Best expected return · {names[best["unit"]]} · {best["ev"]:+.3g} ex per attempt.')
    elif "ev" in best:
        verdict = tr("Без выручки за промахи выгоднее продать как есть.", "Sell as is if misses have no resale value.")
    elif best["net"] <= 0:
        verdict = tr("Не крафтить — выгоднее оставить как есть", "Skip crafting — keep as is")
    else:
        verdict = tr(f'Лучший вариант при удаче — {names[best["unit"]]}. Без подтверждённого шанса безопаснее продать как есть.',
                     f'Best on hit — {names[best["unit"]]}. Selling as is is safer without verified odds.')
    lines = [f"**{verdict}**", tr(f"Без крафта — {quote}.", f"As-is — {quote}.")]
    if "ev" in best:
        lines.append(odds.note(ru))
    for row in routes:
        net = row["net"]
        name = names[row["unit"]]
        key = row["key"].replace("#", f'{row["roll"]:g}')
        lines.extend([f'**1 × {name}** · ≈ {row["cost"]:.3g} ex',
                      tr(f'Цель от {key} ({row["count"]} аналогов с модом, {row["control"]} без).',
                         f'Target from {key} ({row["count"]} with, {row["control"]} without).'),
                      tr(f'Сейчас ≈ {row["before"]:.3g} ex → при удаче ≈ {row["after"]:.3g} ex. Разница после затрат **{net:+.3g} ex**.',
                         f'Before ≈ {row["before"]:.3g} ex → hit ≈ {row["after"]:.3g} ex. Net change **{net:+.3g} ex**.')])
        if "ev" in row:
            lines.append(tr(f'Шанс цели {percent(row["chance"])}. Любой оценённый исход {percent(row["hit"])}. '
                            f'**В среднем {row["ev"]:+.3g} ex за попытку** при нулевой выручке за промах. '
                            f'Если промах сохранит цену вещи, {row["preserved"]:+.3g} ex.',
                            f'Target {percent(row["chance"])}. Any priced hit {percent(row["hit"])}. '
                            f'**Average {row["ev"]:+.3g} ex per attempt** with worthless misses. '
                            f'If misses retain full value, {row["preserved"]:+.3g} ex.'))
        elif row["needed"]:
            threshold = math.ceil(row["needed"]*10)/10
            lines.append(tr(f'Для окупаемости нужно ≈ {threshold:g}% успеха, если промах не снизит цену.',
                            f'Break-even ≈ {threshold:g}% if a miss preserves the price.'))
        if row["alternatives"]:
            lines.append(tr("Другие исходы той же попытки", "Other outcomes of this roll") + " · " +
                         " · ".join(f'{r["key"].replace("#", str(r["roll"]))} ({r["net"]:+.3g} ex)'
                                    for r in row["alternatives"]))
    if best.get("ev", best["net"]) > 0 and ("ev" not in best or odds.complete):
        lines.append(tr("Мод случайный. Если риск приемлем, проверьте свободное место, используйте одну сферу и заново оцените предмет через Alt+E. При промахе остановитесь. Можно потерять цену сферы и ценность свободного места.",
                        "Random outcome. If accepting risk, check the open slot, use one orb and reprice with Alt+E. Stop on a miss. You risk the orb and the open slot."))
    lines.append(tr("Сравнение по объявлениям. Фактический шанс и цена сделки неизвестны. Другие моды тоже влияют на цену.",
                    "Based on asks. Actual odds and sale price are unknown. Other mods affect price too."))
    return "\n\n".join(lines)


def route_report(card, text, ru):
    sim = card.get("simulator") or {}
    route = sim.get("preferred")
    if route:
        label = sim["goals"][route["goal"]]["label"]
        if route.get("other") is not None:
            label += " + " + sim["goals"][route["other"]]["label"]
        units = " → ".join(sim["methods"][route["method"]]["units"])
        hit = percent(route["probability"])
        return (f"**{units}** · {label} · {hit}. " +
                (f"При успехе ≈ {route['price']:g} ex. В среднем {route['ev']:+.3g} ex за попытку."
                 if ru else f"Hit ≈ {route['price']:g} ex. Average {route['ev']:+.3g} ex per attempt."))
    if card.get("estimated") and card["action"] == "craft":
        return ("Предварительный расчёт по оценочным весам." if ru else "Provisional estimate using approximate weights.") + "\n\n" + text.partition("\n\n")[2]
    return text


async def profit_plan(spec: CraftSpec, market_lookup, translate=None):
    ru = spec.language == "ru"
    token = lambda text: {"type": "token", "text": text}
    advice = lookup = materials = simulation = market_task = None
    try:
        raw = spec.item.strip()
        facts = await hot_priority.measured("local", asyncio.to_thread(inspect_item, raw))
        missing = []
        translating = not facts and looks_like_item_copy(raw) and not is_english_item(raw)
        if translating:
            source = _charm_copy(raw)
            offline = translate_item_offline(source)
            missing = offline.get("unknown", [])
            if translate and offline.get("cli_can_help"):
                yield token("Проверяю перевод свойств…\n\n" if ru else "Checking modifier translation…\n\n")
                result = await translate(source)
                if result and result.get("ok") and result.get("text"):
                    facts = await asyncio.to_thread(inspect_item, result["text"])
        if not facts:
            if missing:
                message = (("Не распознано · " if ru else "Unrecognized · ") + " / ".join(missing[:3])
                           + ("\n\nСкопируйте подробное описание." if ru else "\n\nCopy the advanced description."))
            else:
                message = "Не удалось прочитать предмет. Скопируйте его целиком." if ru else "Copy the complete item."
            yield {**token(message), **({"craft_status": "translation_failed"} if translating else {})}
            yield {"type": "done", "usage": {}}
            return
        item, parsed, value, space = facts
        magic = item.get("rarity") == "MAGIC"
        replace = craft_replace.eligible(item, parsed, value, space)
        full = space["status"] == "full" and not magic
        special = craft_special.eligible(item, parsed)
        abyss = (item.get("rarity") == "RARE" and abyss_preview.bone(item) and item.get("ok")
                 and space.get("status") != "locked" and parsed.get("item_level")
                 and not parsed.get("properties", {}).get("unidentified"))
        special_only = (special or abyss) and (space["status"] == "unique" or item.get("type") == "Jewel"
                                    or parsed.get("special_affixes") or space["status"] == "unknown" or (full and not replace))
        if not special_only and (space.get("status") in {"unknown", "locked", "unique"} or not parsed.get("item_level")
                or (full and not replace)
                or item.get("type") == "Relic"):
            card = decision_card({}, None, [], ru)
            craft_review.annotate(card, item, parsed, space)
            card["source"] = dict(base=item.get("base_name"), level=parsed.get("item_level"),
                                  rarity=item.get("rarity"), mods=item.get("explicits") or [])
            if space.get("status") == "unknown" and value and not parsed.get("properties", {}).get("unidentified"):
                unknown = [line for m in value.get("mods", []) if not m.get("type") for line in m["lines"]]
                if unknown:
                    yield {**token(("**Не удалось отличить префикс от суффикса.** Скопируйте подробное описание предмета. Не распознано · "
                                 if ru else "**Unknown affix side.** Copy the advanced item description. Unmatched · ")
                                + " / ".join(unknown)), "craft_result": card}
                    yield {"type": "done", "usage": {}}
                    return
            yield {**token("**Не тратьте валюту.** Обычное добавление мода недоступно или не удалось проверить уровень и свободные места."
                        if ru else "**Hold off.** Cannot verify an available roll or item level."), "craft_result": card}
            yield {"type": "done", "usage": {}}
            return
        limited = item.get("type") in {"Flask", "Charm"}
        if not special_only and not limited and space["status"] != "base":
            advice = asyncio.create_task(hot_priority.measured("ai", lambda: ai_advice(item, parsed, value, space)))
            if replace:
                lookup = asyncio.create_task(asyncio.to_thread(craft_replace.scenarios, item, parsed, value, space, targets, ru))

        async def market():
            try:
                return await market_lookup(item, parsed, value, lambda _: None)
            except (OSError, ValueError, TimeoutError, KeyError):
                return {"market": {"error": "network_error"}}

        market_task = asyncio.create_task(market())
        if not special_only:
            simulation = asyncio.create_task(asyncio.to_thread(craft_simulator.simulate, item, parsed, value, ru))
        if special or (abyss and parsed.get("abyss_lines")):
            materials = asyncio.create_task(craft_replace.materials(
                bool(magic or (item.get("special") or {}).get("essences")), craft_special.jewellery(item),
                **({"abyss": True} if abyss else {})))
        elif replace or (magic and not limited and item.get("mods")):
            materials = asyncio.create_task(craft_replace.materials(True) if magic else craft_replace.materials())

        async def enrich(card, sale, odds=None):
            craft_cache.annotate(card, sale)
            if craft_cache.limited(sale.get("market") or {}):
                card["market_limit"] = True
            if sale.get("equipment"):
                card["equipment"] = sale["equipment"]
            card["trend"] = sale.get("_trend")
            # A rate-limit error can strip the league from the displayed estimate.
            # Keep the query's actual league so the user can still confirm the previous step.
            card["league"] = ((sale.get("market") or {}).get("league") or
                              (sale.get("_basis") or ({},))[0].get("league") or sale.get("_local_league"))
            card["source"] = dict(base=item.get("base_name"), level=parsed.get("item_level"),
                                  rarity=item.get("rarity"), mods=item.get("explicits") or [])
            from app.item_profile import overlay_groups
            groups = overlay_groups(item, parsed)
            from app.economy_details import signature
            card["source"]["signature"] = signature(groups, parsed.get("sockets"))
            # Mods change after each attempt. Pool indistinguishable bases conservatively.
            import hashlib
            src = card["source"]
            if src.get("base") and src.get("level"):
                src["budget_key"] = hashlib.sha256(
                    (src["base"].casefold()+"|"+str(src["level"])).encode()).hexdigest()
            if not (groups["skill"] or groups["rune"] or parsed.get("special_affixes") or parsed.get("quality")):
                card["source"].update(implicit=sorted(groups["implicit"]), sockets=parsed.get("sockets") or 0)
            # Computed once per merchant refresh. Never scan the ledger on the hotkey.
            from app.merchant import store
            cache = store.analysis
            if card["league"] and cache.get("league")==card["league"]:
                attempts = [r for r in cache["crafts"] if r["base"]==(card["source"]["base"] or "").casefold()]
                if attempts:
                    card["outcomes"] = attempts[:5]
            quotes = ("", {})
            if materials:
                try:
                    quotes = await asyncio.wait_for(materials, timeout=1.5)
                except TimeoutError:
                    pass
            if abyss:
                try:
                    card["abyss"] = await asyncio.to_thread(abyss_preview.preview, item, parsed, sale, quotes, ru)
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
            try:
                if simulation:
                    await asyncio.to_thread(craft_simulator.finish, await simulation, card, item, sale, quotes, odds)
                if special:
                    card["special"] = await asyncio.to_thread(craft_special.compare, item, parsed, sale, quotes, ru)
                if not replace:
                    craft_simulator.advice(card, sale, value)
                if card.get("action") == "craft":
                    from app.market_journal import remember_margin
                    try:
                        await asyncio.to_thread(remember_margin, card)
                    except (OSError, sqlite3.Error):
                        pass
            except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
                pass  # The initial price and single-orb result remain usable.
            await asyncio.to_thread(craft_review.annotate, card, item, parsed, space, odds)
            # Only expose extended fields after the stricter recipe-cache check above.
            src.update(name=parsed.get("name") or item.get("name"), sockets=parsed.get("sockets") or 0,
                       implicit=sorted(groups["implicit"]), runes=sorted(groups["rune"]))
            if not replace:
                craft_alternatives.attach(card)
            return quotes

        # Stream just one local path before the price checks, without serializing the full pool twice.
        local_sim = None
        if simulation and not limited:
            try:
                local_sim = await simulation
            except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
                local_sim = None
            example = (local_sim or {}).get("example")
            if example:
                goal = local_sim["goals"][example["goal"]]
                method = local_sim["methods"][example["method"]]
                card = decision_card({}, None, [], ru)
                card["preview"] = dict(label=goal["label"], tier=goal["tier"], unit=method["units"][0],
                                       complete=method["complete"], probability=example["probability"])
                yield {**token("\n"), "craft_result": card}

        if special_only:
            sale = await market_task
            card = decision_card(sale, None, [], ru)
            await enrich(card, sale)
            note = ("Изменение обычных свойств не рассчитано. Перед применением проверьте ограничения предмета."
                    if ru else "Ordinary affix odds unavailable. Check item restrictions before applying currency.")
            if space["status"] == "unknown" and value:
                unknown = [line for m in value.get("mods", []) if not m.get("type") for line in m["lines"]]
                if unknown:
                    note += (" Не распознано · " if ru else " Unmatched · ") + " / ".join(unknown)
            yield {**token(note), "craft_result": card}
            yield {"type": "done", "usage": {}}
            return
        if limited:
            sale = await market_task
            odds = await asyncio.to_thread(craft_pool, item, parsed, value)
            card = decision_card(sale, odds, [], ru)
            await enrich(card, sale, odds)
            note = ("Обереги и флаконы не улучшаются до редких. " if ru else "Charms and flasks cannot become rare. ")
            if space["status"] == "full":
                note += "Префикс и суффикс уже заняты." if ru else "Both magic slots are occupied."
            elif not odds:
                note += "Веса неизвестны. Точный шанс и прибыль не рассчитаны." if ru else "Unknown weights. No odds or profit estimate."
            yield {**token(note), "craft_result": card}
            yield {"type": "done", "usage": {}}
            return
        if space["status"] == "base":
            pool = targets(item, parsed["item_level"], {"prefixes": 1, "suffixes": 1})
            label = f'**{parsed["base_type"]} · ilvl {parsed["item_level"]}**'
            yield token(label + (" · белая база\n\n" if ru else " · normal base\n\n"))
            odds = await asyncio.to_thread(craft_pool, item, parsed)
            goals = base_goals(pool, odds)
            preview = preview_odds(goals, odds, ru)
            if preview:
                yield {**token(preview), "craft_status": "suggestion"}
            card = {}
            sale = await market_task

            async def check(spec):
                result = await craft_cache.peer_price(spec, sale, price_check)
                sale.setdefault("_craft_peers", {})[spec["rarity"]] = result
                sale.setdefault("_peer_filters", {})[spec["rarity"]] = spec["stats"]
                return result

            _, text = await asyncio.gather(search_target(item, sale, local_sim, odds),
                                           base_report(sale, goals, check, ru, odds, bool(preview), card))
            if not card:
                card.update(decision_card(sale, odds, [], ru))
            await enrich(card, sale, odds)
            yield {**token(route_report(card, text, ru)), "craft_result": card}
            yield {"type": "done", "usage": {}}
            return
        sale, odds = await asyncio.gather(market_task,
                                          asyncio.to_thread(craft_pool, item, parsed, value))
        _, (base, routes) = await asyncio.gather(search_target(item, sale, local_sim, odds),
                                                 estimate_routes(item, parsed, space, sale, odds))
        local = unpriced_odds(item, parsed, space, odds, ru, sale, base) if not routes and not full else ""
        plan = ((sale.get("market") or {}).get("plans") or {}).get("market")
        rows = [dict(unit=r["unit"], cost=r["cost"], price=r["after"], count=r["count"],
                     target=stat_label(r["key"], r["roll"], ru), chance=r.get("chance"), net=r["net"],
                     hit=r.get("hit"), profit_chance=r.get("profit_chance") or 0,
                     **({"ev": r["ev"]} if "ev" in r else {})) for r in routes]
        card = decision_card(sale, odds, rows, ru)
        quotes = await enrich(card, sale, odds)
        if replace:
            card["replacements"] = craft_replace.price_scenarios(await lookup, item, sale, base, quotes)
            craft_review.replacement_risks(card["replacements"], base)
            card["slots"] = {k: space[k] for k in ("prefixes", "suffixes")}
            craft_simulator.advice(card, sale, value)
            craft_alternatives.attach(card)
        yield {**token(route_report(card, report(base, routes, ru, odds, plan) + local, ru)), "craft_result": card}
        try:
            comment = await asyncio.wait_for(advice, timeout=12)
            if comment and comment.get("explanation"):
                yield token(("\n\n**Кому полезно** · " if ru else "\n\n**Buyer fit** · ") + comment["explanation"])
        except Exception:
            pass
    except Exception:
        yield token("**Не тратьте валюту.** Не удалось завершить сравнение." if ru else "**Hold off.** Comparison unavailable.")
    finally:
        for task in (advice, lookup, materials, simulation, market_task):
            if task is not None and not task.done():
                task.cancel()
    yield {"type": "done", "usage": {}}
