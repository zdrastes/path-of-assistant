from copy import deepcopy

import pytest

from app import craft_simulator as sim, craft_special as special


def _ring():
    lines = ["+100 to maximum Life", "+80 to maximum Mana", "+32 to Strength", "+32% to Fire Resistance"]
    mods = [dict(type="Prefix" if i < 2 else "Suffix", id=str(i), group=str(i), affix=f"name{i}",
                 lines=[line], tags=[tag], level=25)
            for i, (line, tag) in enumerate(zip(lines, ["life", "mana", "attribute", "fire"]))]
    return dict(ok=True, type="Ring", rarity="RARE", base_name="Prismatic Ring", explicits=lines, mods=mods,
                special=dict(corruption=[dict(lines=["+(2-4) to all Attributes"], level=10),
                                         dict(lines=["Something else"], level=90)],
                             essences=[dict(name="Essence of Hysteria", type="Suffix", group="new",
                                            lines=["(50-59)% increased Mana Regeneration Rate"])]))


def _compare(item, **extra):
    quotes = ("A", {"fracturing-orb": 12, "flesh-catalyst": .25, "vaal": 1, "essence-of-hysteria": 6,
                    "omen-of-sinistral-crystallisation": 3})
    return special.compare(item, {"item_level": 70, **extra}, {"_basis": ({"league": "A"}, {})}, quotes, False)


def test_catalyst_tags_cost_remaining_and_quality_switch():
    item = _ring()
    assert _compare(item)["catalysts"][0]["cost"] == 5
    item["base_name"] = "Breach Ring"
    item["special"].update(quality=13, catalyst=1)
    life, mana, *_ = _compare(item)["catalysts"]
    assert life["count"] == 27 and life["cost"] == 6.75 and life["affected"] == item["explicits"][:1]
    assert mana["change"] and mana["count"] is None and mana["cost"] is None
    item["type"] = "Jewel"
    assert _compare(item)["catalysts"][0]["unit"] == "refined-flesh-catalyst"
    assert "fracture" not in _compare(item)
    item["type"] = "Belt"
    assert "catalysts" not in _compare(item)


def test_remove_one_affix_and_restrict_omen_side():
    item = _ring()
    data = _compare(item)
    assert data["fracture"] == dict(cost=12, chance=.25)
    assert len(data["vaal"]["targets"]) == 1 and "chance" not in data["vaal"]
    paths = data["essences"][0]["paths"]
    assert paths[0]["risks"] == [0, 1, 2, 3] and paths[0]["cost"] == 6
    assert paths[1]["risks"] == [0, 1] and paths[1]["cost"] == 9
    assert paths[2]["risks"] == [2, 3] and paths[2]["cost"] is None
    item["special"]["essences"][0]["group"] = "0"
    assert not _compare(item)["essences"]
    item["explicits"].pop()
    assert "fracture" not in _compare(item)


def test_special_eligibility_limits_and_unknowns():
    assert not _compare(dict(_ring(), craft_locked=True))
    assert not _compare(_ring(), properties={"mirrored": True})
    assert not _compare(_ring(), properties={"unidentified": True})
    assert "fracture" not in _compare(_ring(), special_affixes=True)
    item = _ring()
    item["explicits"].append("Unknown affix")
    assert "fracture" not in _compare(item)
    assert not _compare(item).get("essences")


def test_full_side_does_not_assume_opposite_removal_makes_space():
    item = _ring()
    item["mods"][1]["type"] = "Suffix"
    paths = _compare(item)["essences"][0]["paths"]
    assert [row["scope"] for row in paths] == ["Suffix"]


@pytest.mark.parametrize("unit,floors", [
    ("transmute", [1, 44, 70]), ("aug", [1, 44, 70]),
    ("chaos", [1, 35, 50]), ("regal", [1, 35, 50]), ("exalted", [1, 35, 50]),
])
def test_orb_grade_filters_before_renormalizing(unit, floors):
    assert [floor for _, floor in sim._grades(unit)] == floors
    entries = [(dict(id=i, type="Prefix", level=level), i, weight)
               for i, (level, weight) in enumerate(zip(floors, [6, 3, 1]))]
    assert sim._graded(entries, 0, 0, (1, ""), floors[1]) == pytest.approx({1: .75, 2: .25})
    assert sim._graded(entries, 0, 0, (1, ""), floors[2]) == {2: 1.0}
    assert not sim._graded(entries, 0, 0, (1, ""), floors[2] + 1)


def test_perfect_chaos_recomputes_each_removal_and_never_uses_low_tiers(monkeypatch):
    item = _ring()
    mods = item["mods"]
    for m in mods[1:]:
        m["level"] = 50
    value = {"mods": deepcopy(mods)}

    def pool(after, _):
        return [(m, m["group"], 1) for m in mods], 2, 2 if len(after["explicits"]) == 4 else 1, True, False
    monkeypatch.setattr(sim, "_pool", pool)
    result = sim.simulate(item, {"item_level": 70}, value, False)
    method = next(i for i, m in enumerate(result["methods"]) if m["units"] == ["perfect-chaos-orb"])
    assert result["methods"][method]["destructive"]
    chances = {g["mod"]["id"]: dict(g["paths"]).get(method, 0) for g in result["goals"]}
    assert chances == pytest.approx({"0": 0, "1": 1/3, "2": 1/3, "3": 1/3})
