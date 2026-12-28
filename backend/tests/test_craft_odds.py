import asyncio
import itertools

import pytest

from app.craft_base import base_goals, base_report
from app.craft_odds import Pool, _index, _tables, craft_pool, expected_return, priced_outcomes
from app.craft_profit import _price_rolls, report


def model(*entries, missing=0, p=0, s=0):
    return Pool(tuple(entries), missing, frozenset(), p, s)


def entry(key, w=1, side="p", group=None):
    return side, group or key, w, key, 1, 1


def goal(*names):
    return {k: [(1, 1)] for k in names}


def test_pinned_poe_craft_class_override_and_ilvl():
    boots = _index("Boots_str", ("ar",))
    # PoE-Craft eligibility for Rough Greaves ilvl 80. The level 82 speed tier is unavailable.
    assert sum(w for (_, _, level), (_, w) in boots.items() if level <= 80) == 109300
    assert boots["s", "of the Titan", 74] == ("Strength", 1000)
    assert _tables()[0]["Rough Greaves"] == [("Boots_str", ("ar",))]
    mods = [dict(type="Prefix" if side == "p" else "Suffix", level=level, affix=name,
                 lines=["25% increased Movement Speed"] if g == "MovementVelocity" and level >= 46 else [])
            for (side, name, level), (g, _) in boots.items()]
    pool = craft_pool(dict(mods=mods), dict(base_type="Rough Greaves", item_level=80))
    assert pool.complete
    assert pool.chance({"#% increased movement speed": [(25, 30)]}, "transmute") == pytest.approx(2000 / 109300)


def test_weighted_roll_inclusive_range_blockers_and_open_sides():
    pool = model(("p", "life", 6, "life", 10, 15), entry("res", 2, "s"), p=1)
    assert pool.chance({"life": [(13, 15)]}, "regal") == pytest.approx(.375)
    assert pool.chance(goal("res"), "aug") == 1
    assert pool.chance(goal("life"), "aug") == 0
    assert pool.chance(goal("missing"), "exalted") is None
    assert model(entry("life"), entry("res", 3, "s"), s=3).chance(goal("life"), "exalted") == 1


def test_known_affix_blocks_all_related_tiers_and_unknown_affix_refuses():
    mods = [dict(type="Prefix", affix="Cheetah's", level=65, lines=["30% increased Movement Speed"]),
            dict(type="Prefix", affix="Gazelle's", level=46, lines=["25% increased Movement Speed"]),
            dict(type="Suffix", affix="of the Titan", level=74, lines=["+(31-33) to Strength"])]
    item = dict(rarity="MAGIC", name="Rough Greaves", explicits=["30% increased Movement Speed"], mods=mods)
    parsed = dict(item_level=80)
    pool = craft_pool(item, parsed, {"mods": [mods[0]]})
    assert pool.complete and len(pool.rolls) == 1 and pool.prefixes == 1
    assert not pool.covers("#% increased movement speed")
    compact = {"mods": [{"type": "Prefix", "lines": item["explicits"]}]}
    copied = dict(item, name="Cheetah's Rough Greaves", base_name="Rough Greaves")
    assert craft_pool(copied, parsed, compact) == pool
    assert craft_pool(item, parsed, {"mods": [{"type": "Prefix", "affix": "unknown"}]}) is None
    assert craft_pool(item, {**parsed, "rune_mods": ["special"]}, {"mods": [mods[0]]}) is None


def test_four_draws_match_independent_ordered_enumeration():
    rolls = (entry("A", 2), entry("bad A", 5, group="A"), entry("B", 3, "s"),
             entry("C"), entry("D"), entry("E", 4), entry("F", 6, "s"))
    total = hit = 0
    for order in itertools.permutations(rolls, 4):
        picked = set()
        sides = []
        prob = 1.
        for row in order:
            choices = [r for r in rolls if r[1] not in picked and sides.count(r[0]) < 3]
            if row not in choices:
                break
            prob *= row[2] / sum(r[2] for r in choices)
            picked.add(row[1])
            sides.append(row[0])
        else:
            total += prob
            if {"A", "B"} <= {r[3] for r in order}:
                hit += prob
    assert total == pytest.approx(1)
    assert model(*rolls).chance(goal("A", "B"), "alch") == pytest.approx(hit)
    assert model(*rolls).chance(goal("A", "bad A"), "alch") == 0


def test_triple_is_valued_once_not_three_times():
    pool = model(entry("A"), entry("B"), entry("C", side="s"), entry("D", side="s"))
    offers = [(5, 6, ("A", "B")), (8, 4, ("B", "C")), (7, 8, ("A", "C"))]
    hit, revenue = priced_outcomes(pool, goal("A", "B", "C"), "alch", offers)
    assert hit == pytest.approx(1)
    assert revenue == pytest.approx(8)
    assert expected_return(.1, 10, 2, .5) == pytest.approx(-1.5)
    assert expected_return(.1, 10, 2, .5, 2) == pytest.approx(.3)


def test_goals_prefer_priced_distinct_groups():
    odds = model(entry("to level of all spells", group="lvl"), entry("to level of all melee", group="lvl"),
                 entry("to maximum life"), entry("to strength", side="s"))
    options = {r[3]: [(1, 1, "Prefix")] for r in odds.rolls}
    goals = base_goals(options, odds)
    assert len(goals) == 3 and "to maximum life" in goals and "to strength" in goals


@pytest.mark.parametrize("price,missing,verdict", [(8, 0, "Выгоднее продать"), (50, 0, "По расчёту выгоднее"),
                                                     (50, 3, "Веса неполные")])
def test_profit_verdict_uses_failed_bases_and_never_endorses_incomplete_data(price, missing, verdict):
    pool = model(entry("A"), entry("X", 9, "s"), missing=missing)
    sale = {"market": {"plans": {"market": {"amount": 1, "currency": "exalted"}}},
            "_basis": ({"league": "test"}, {"transmute": .25}, None, None, {})}

    async def check(spec):
        return {"league": "test", "observations": [{"currency": "exalted", "amount": price,
                "explicit_lines": 1, "rolls": {"A": 1}}] * 4}
    card = {}
    text = asyncio.run(base_report(sale, goal("A"), check, True, pool, card=card))
    assert card["action"] == ("craft" if price == 50 and not missing else "list")
    assert card["routes"][0]["ev"] == pytest.approx(price * .1 - 1.25)
    assert verdict in text and "шанс цели 10%" in text
    assert ("-0.45 ex" if price == 8 else "+3.75 ex") in text


def test_upgrade_prices_both_loss_scenarios():
    odds = model(entry("life", 1, "s"), entry("other", 9, "s"), p=1)
    options = [dict(key="life", minimum=1, after=10, count=3, control=4, needed=None)]
    route = _price_rolls(options, {"life": [(1, 1, "Suffix")]}, odds, "aug", 2, .5, 1)
    assert route["ev"] == pytest.approx(-1.5) and route["preserved"] == pytest.approx(.3)
    text = report(2, [route], True, odds)
    assert "10%" in text and "-1.5 ex" in text and "+0.3 ex" in text
