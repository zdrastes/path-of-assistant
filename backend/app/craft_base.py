"""One-orb options for normal bases. Trade offers are not a distribution of craft outcomes."""
import asyncio
import math
from itertools import combinations

from app.craft_odds import percent, priced_outcomes
from app.item_text_table import load_reverse_table

# Choose search filters, not prices. Every threshold must be a roll on this base at this ilvl.
_PRIORITY = (
    "increased movement speed", "to level of all", "increased physical damage",
    "increased spell damage", "to maximum life", "increased attack speed", "to chaos resistance",
    "to all elemental resistances", "increased cast speed", "critical damage bonus",
    "to maximum energy shield", "to strength", "to fire resistance", "to cold resistance",
    "to lightning resistance", "to maximum mana", "increased armour", "increased evasion rating",
    "increased rarity of items found", "increased damage", "critical hit chance",
)


def base_goals(pool, odds=None):
    goals = {}
    used = set()
    for stat in _PRIORITY:
        for key in sorted(pool):
            if not key.endswith(stat) and not (stat == "to level of all" and stat in key):
                continue
            if odds:
                families = odds.families(key)
                if not odds.covers(key) or used & families:
                    continue
                used.update(families)
            tiers = pool[key]
            # Upper two attainable tiers. Do not mix in rolls requiring a higher base.
            minima = sorted({lo for lo, _, _ in tiers}, reverse=True)
            threshold = minima[min(1, len(minima) - 1)]
            goals[key] = [(lo, hi) for lo, hi, _ in tiers if lo >= threshold]
            if len(goals) == 3:
                return goals
    return goals or (base_goals(pool) if odds else {})


def stat_label(key, roll, ru):
    line = key.replace("#", f"{roll:g}")
    table = load_reverse_table("ru") if ru else None
    return table.localize_stat(line) if table else line


def _label(goals, keys, ru=False):
    return " / ".join(stat_label(key, min(goals[key])[0], ru) for key in keys)


def preview_odds(goals, odds, ru):
    """Local result can be streamed while the first trade request is running."""
    if not odds or not goals or not all(odds.covers(k) for k in goals):
        return ""
    heading = "Сфера превращения · шанс за одну попытку" if ru else "Orb of Transmutation · chance per attempt"
    parts = [odds.note(ru), f"**{heading}**"]
    for key in goals:
        chance = odds.chance({key: goals[key]}, "transmute")
        if chance:
            parts.append(f"- {_label(goals, [key], ru)} · {percent(chance)}")
    return "\n\n".join(parts[:2]) + "\n" + "\n".join(parts[2:]) + "\n\n"


def base_quote(base, plan):
    quote = f"{base:.3g} ex"
    if plan and plan["currency"] != "exalted":
        return f'{plan["amount"]:g} {plan["currency"]} (≈ {quote})'
    return quote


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
    from app.sale_market import outcome_price
    for keys, asks in groups.items():
        if price := outcome_price(asks):
            options.append((price, len(asks), keys))
    return options


def decision_card(sale, odds, rows, ru):
    market = sale.get("market") or {}
    plan = (market.get("plans") or {}).get("market")
    if market.get("reference_count") or market.get("error"):
        plan = None
    rates = (sale.get("_basis") or (None, {}))[1]
    fx = {**rates, "exalted": 1}.get(plan["currency"]) if plan else None
    if plan and rates.get("regal"):
        if fx and plan["amount"] * fx < rates["regal"]:
            plan = None
    ranked = sorted(rows, key=lambda row: row.get("ev", -math.inf), reverse=True)
    best = ranked[0] if ranked else {}
    craft = bool(plan and odds and odds.complete and best.get("ev", 0) > 0)
    wait = max([market.get("retry_after_seconds") or 0, *(r.get("retry") or 0 for r in rows)])
    return dict(action="craft" if craft else "list" if plan else "hold",
                price=f'{plan["amount"]:g} {plan["currency"]}' if plan else None,
                base_ex=plan["amount"] * fx if plan and fx else None,
                evidence=odds.note(ru) if odds else None, complete=bool(odds and odds.complete),
                routes=ranked, retry=wait)


async def base_report(sale, goals, check, ru, odds=None, previewed=False, card=None):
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
    if odds and not all(odds.covers(k) for k in goals):
        odds = None
    stats = [{"text": key, "min": min(ranges)[0], "type": "explicit"} for key, ranges in goals.items()]
    rows = []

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
        offers = _peers(data, goals, rates, count) if valid else []
        if odds:
            probabilities = {keys: odds.chance({k: goals[k] for k in keys}, unit)
                             for keys in combinations(goals, count)}
            offers = [o for o in offers if probabilities[o[2]] and o[0] >= rates.get("regal", 0)]
        peers = max(offers, key=lambda o: o[0] * (probabilities[o[2]] if odds else 1), default=None)
        cost = rates.get(unit)
        row = dict(unit=unit, cost=cost)
        rows.append(row)
        text = f"**1 × {name}**"
        if cost:
            text += f" · ≈ {cost:.3g} ex"
        if not peers:
            row["issue"] = data.get("error") or market.get("error") or ("rate" if not cost else "sample")
            row["retry"] = data.get("retry_after_seconds") or 0
            line = tr("Магическая вещь, одно случайное свойство.", "Magic, one random affix.") if count == 1 else tr(
                "Редкая вещь, четыре случайных свойства.", "Rare, four random affixes.")
            if (data.get("error") or market.get("error")) == "rate_limited":
                why = tr("Лимит запросов торговли.", "Trade rate limit.")
            elif not cost:
                why = tr("Нет курса сферы.", "Orb price unavailable.")
            else:
                why = tr("Нет надёжной группы аналогов.", "No reliable group of comparable offers.")
            if odds:
                best = max(probabilities, key=lambda k: probabilities[k] or 0)
                if probabilities[best]:
                    row.update(target=_label(goals, best, ru), chance=probabilities[best])
                    line += f" {row['target']} · {percent(probabilities[best])}."
            if base and cost:
                minimum = _minimum(base, cost, rates)
                why += tr(f" Для прибыли с одной попытки нужна продажа от {minimum}.",
                          f" Minimum profitable one-attempt sale is {minimum}.")
            return None, name, f"{text} · {line} {why}"
        price, n, keys = peers
        goal = _label(goals, keys, ru)
        row.update(target=goal, price=price, count=n, chance=probabilities[keys] if odds else None)
        if odds:
            text += tr(f" · шанс цели {percent(probabilities[keys])}", f" · target chance {percent(probabilities[keys])}")
        text += tr(f" · цель от {goal}. При совпадении ≈ {price:.3g} ex по {n} объявлениям.",
                   f" · target at least {goal}. On hit ≈ {price:.3g} ex across {n} offers.")
        if not base:
            return None, name, text
        net = price - base - cost
        row["net"] = net
        if odds:
            hit, revenue = priced_outcomes(odds, goals, unit, offers)
            ev = revenue - base - cost
            profitable = [o for o in offers if o[0] > base + cost]
            positive, _ = priced_outcomes(odds, goals, unit, profitable)
            row.update(ev=ev, hit=hit, profit_chance=positive)
            if unit == "transmute" and ev > 0:
                row["priced_tiers"] = [(key, lo, hi, price) for price, _, (key,) in offers
                                       for lo, hi in goals[key]]
            text += tr(f" При таком результате {net:+.3g} ex.", f" On this hit {net:+.3g} ex.")
            if len(offers) > 1:
                text += tr(f" Шанс любого из оценённых исходов {percent(hit)}.",
                           f" Any priced outcome {percent(hit)}.")
            text += tr(f" **В среднем {ev:+.3g} ex за попытку**.", f" **Average {ev:+.3g} ex per attempt**.")
            return ev, name, text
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
    if card is not None:
        card.update(decision_card(sale, odds, rows, ru))
    results.sort(key=lambda r: r[0] if r[0] is not None else -math.inf, reverse=True)
    net, name, _ = results[0]
    if net is None:
        verdict = tr("Окупаемость не подтверждена. Пока не тратьте валюту.", "Profit unconfirmed. Hold off.")
    elif odds and not odds.complete:
        verdict = tr("Веса неполные. Не рискуйте базой по этому прогнозу.",
                     "Incomplete weights. Do not risk the base on this forecast.")
    elif odds and net <= 0:
        verdict = tr("Выгоднее продать базу. С учётом промахов прибыль не ожидается.",
                     "Sell the base. No expected profit after misses.")
    elif odds:
        verdict = tr(f"По расчёту выгоднее {name} · {net:+.3g} ex за попытку.",
                     f"Best expected return · {name} · {net:+.3g} ex per attempt.")
    elif net <= 0:
        verdict = tr("В проверенных вариантах выгоднее продать базу.", "Selling the base beats the priced routes.")
    else:
        verdict = tr(f"Лучший результат при удаче — {name}, {net:+.3g} ex. Только если готовы рискнуть базой.",
                     f"Best on hit — {name}, {net:+.3g} ex. Only if willing to risk the base.")
    start = (tr(f"Без крафта — {base_quote(base, plan)}.", f"As is — {base_quote(base, plan)}.") if base else
             tr("Надёжной цены базы нет.", "No reliable base quote."))
    targets = " / ".join(_label(goals, [k], ru) for k in goals)
    if odds and not previewed:
        start += " " + odds.note(ru)
    extra = tr("Расчёт на новую базу и одну сферу. Промах и исход без цены дают 0 выручки. Удачный результат оценён по объявлениям. Продажа за 24 часа не гарантирована.",
               "Each attempt costs a fresh base and one orb. Misses and unpriced results return zero. Hits use asking prices. A sale within 24h is not guaranteed.")
    if not previewed:
        start += tr(" Цели по PoB2 от ", " PoB2 targets from ") + targets
    return "\n\n".join([f"**{verdict}**", start,
                        *(row[2] for row in results),
                        extra if odds else tr("Пути альтернативные. После одной сферы остановитесь и проверьте Alt+E. Это цены объявлений. Другие моды влияют на цену, шанс выпадения и продажи за сутки неизвестен.",
                           "Choose one route. Stop after one orb and check Alt+E. These are asks. Other mods affect price. Roll and 24h sale odds are unknown.")])
