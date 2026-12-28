"""One-orb options for normal bases. Trade offers are not a distribution of craft outcomes."""
import asyncio
import math
from itertools import combinations

# Choose search filters, not prices. Every threshold must be a roll on this base at this ilvl.
_PRIORITY = (
    "increased movement speed", "to level of all", "increased physical damage",
    "increased spell damage", "to maximum life", "increased attack speed", "to chaos resistance",
    "increased cast speed", "critical damage bonus", "to all elemental resistances",
    "to maximum energy shield", "to strength", "to fire resistance", "to cold resistance",
    "to lightning resistance", "to maximum mana", "increased armour", "increased evasion rating",
    "increased rarity of items found", "increased damage", "critical hit chance",
)


def base_goals(pool):
    goals = {}
    for stat in _PRIORITY:
        for key in sorted(pool):
            if not key.endswith(stat) and not (stat == "to level of all" and stat in key):
                continue
            tiers = pool[key]
            # Upper two attainable tiers. Do not mix in rolls requiring a higher base.
            minima = sorted({lo for lo, _, _ in tiers}, reverse=True)
            threshold = minima[min(1, len(minima) - 1)]
            goals[key] = [(lo, hi) for lo, hi, _ in tiers if lo >= threshold]
            if len(goals) == 3:
                return goals
    return goals


def _label(goals, keys):
    return " + ".join(key.replace("#", f"{min(goals[key])[0]:g}") for key in keys)


def _minimum(base, cost, rates):
    """Whole listing strictly above combined cost, subject to the user's 1 regal minimum."""
    choices = []
    for unit in ("exalted", "regal"):
        rate = rates.get(unit)
        if rate:
            amount = max(math.floor((base + cost) / rate + 1e-9) + 1,
                         math.ceil(rates.get("regal", 0) / rate))
            choices.append((amount * rate, f"{amount} {unit}"))
    return min(choices)[1]


def _peers(data, goals, rates, count):
    """Match one explicit line on magic, or two target stats on four-line rares."""
    groups = {}
    for row in data.get("observations") or []:
        rate = rates.get(row["currency"])
        if not rate or row.get("explicit_lines") != (1 if count == 1 else 4):
            continue
        rolls = row.get("rolls") or {}
        hits = [k for k, ranges in goals.items() if k in rolls and
                any(lo <= rolls[k] <= hi for lo, hi in ranges)]
        for keys in combinations(hits, count):
            groups.setdefault(keys, []).append(row["amount"] * rate)
    options = []
    for keys, asks in groups.items():
        asks.sort()
        if len(asks) < 3:
            continue
        q1 = asks[(len(asks) - 1) // 4]
        if asks[math.ceil(3 * (len(asks) - 1) / 4)] <= 3 * q1:
            options.append((q1, len(asks), keys))
    return max(options, default=None)


async def base_report(sale, goals, check, ru):
    def tr(a, b):
        return a if ru else b

    if not goals:
        return tr("Нет подходящих целей для этого уровня базы. Сравните цену без крафта через Alt+E.",
                  "No supported targets at this item level. Check the base price with Alt+E.")
    market = sale.get("market") or {}
    raw, fx, _, _, spec = sale.get("_basis") or ({}, {}, None, None, {})
    rates = {**fx, "exalted": 1.0}
    plan = (market.get("plans") or {}).get("market")
    base = None
    if plan and not market.get("reference_count") and not market.get("error"):
        base = plan["amount"] * rates.get(plan["currency"], 0) or None
    league = raw.get("league")
    stats = [{"text": key, "min": min(ranges)[0], "type": "explicit"} for key, ranges in goals.items()]

    async def route(unit, rarity, count, name):
        data = {}
        if league and not raw.get("error") and not market.get("error") and rates.get(unit):
            try:
                data = await check({**spec, "rarity": rarity, "league": league,
                                    "stats": stats, "min_matches": count})
            except (OSError, ValueError, TimeoutError, KeyError):
                data = {"error": "network_error"}
        valid = (league and data.get("league") == league and not data.get("error")
                 and not (data.get("reliability") or {}).get("partial"))
        peers = _peers(data, goals, rates, count) if valid else None
        cost = rates.get(unit)
        text = f"**1 × {name}**"
        if cost:
            text += f" · ≈ {cost:.3g} ex"
        if not peers:
            line = tr("Магическая вещь, одно случайное свойство.", "Magic, one random affix.") if count == 1 else tr(
                "Редкая вещь, четыре случайных свойства.", "Rare, four random affixes.")
            if (data.get("error") or market.get("error")) == "rate_limited":
                why = tr("Лимит запросов торговли.", "Trade rate limit.")
            elif not cost:
                why = tr("Нет курса сферы.", "Orb price unavailable.")
            else:
                why = tr("Нет надёжной группы аналогов.", "No reliable group of comparable offers.")
            if base and cost:
                minimum = _minimum(base, cost, rates)
                why += tr(f" Для прибыли с одной попытки нужна продажа от {minimum}.",
                          f" Minimum profitable one-attempt sale is {minimum}.")
            return None, name, f"{text} · {line} {why}"
        price, n, keys = peers
        goal = _label(goals, keys)
        text += tr(f" · цель от {goal}. При совпадении ≈ {price:.3g} ex по {n} объявлениям.",
                   f" · target at least {goal}. On hit ≈ {price:.3g} ex across {n} offers.")
        if not base:
            return None, name, text
        net = price - base - cost
        text += tr(f" После вычета базы и сферы **{net:+.3g} ex**.",
                   f" After base and orb **{net:+.3g} ex**.")
        if net > 0:
            needed = math.ceil(1000 * (base + cost) / price) / 10
            text += tr(f" Для окупаемости нужно продать по этой цене хотя бы {needed:g}% попыток, если промах ничего не стоит.",
                       f" Break-even requires selling at this price on {needed:g}% of attempts if misses are worthless.")
        if rates.get("regal") and price < rates["regal"]:
            return None, name, text + tr(" Ниже 1 regal.", " Below 1 regal.")
        return net, name, text

    jobs = [route("transmute", "magic", 1, tr("Сфера превращения", "Orb of Transmutation"))]
    if len(goals) >= 2:
        jobs.append(route("alch", "rare", 2, tr("Сфера алхимии", "Orb of Alchemy")))
    results = await asyncio.gather(*jobs)
    results.sort(key=lambda r: r[0] if r[0] is not None else -math.inf, reverse=True)
    net, name, _ = results[0]
    if net is None:
        verdict = tr("Окупаемость не подтверждена. Пока не тратьте валюту.", "Profit unconfirmed. Hold off.")
    elif net <= 0:
        verdict = tr("В проверенных вариантах выгоднее продать базу.", "Selling the base beats the priced routes.")
    else:
        verdict = tr(f"Лучший результат при удаче — {name}, {net:+.3g} ex. Только если готовы рискнуть базой.",
                     f"Best on hit — {name}, {net:+.3g} ex. Only if willing to risk the base.")
    start = (tr(f"Без крафта ≈ {base:.3g} ex.", f"As is ≈ {base:.3g} ex.") if base else
             tr("Надёжной цены базы нет.", "No reliable base quote."))
    targets = " / ".join(_label(goals, [k]) for k in goals)
    return "\n\n".join([f"**{verdict}**", start + tr(" Цели по PoB2 от ", " PoB2 targets from ") + targets,
                        *(row[2] for row in results),
                        tr("Пути альтернативные. После одной сферы остановитесь и проверьте Alt+E. Это цены объявлений. Другие моды влияют на цену, шанс выпадения и продажи за сутки неизвестен.",
                           "Choose one route. Stop after one orb and check Alt+E. These are asks. Other mods affect price. Roll and 24h sale odds are unknown.")])
