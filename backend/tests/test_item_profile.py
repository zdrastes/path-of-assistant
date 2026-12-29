"""Synthetic copies paired with the same game facts from a merchant listing."""
from types import SimpleNamespace

import pytest

from app.item_compare import compare_item_against_build
from app.item_equipment import equipment_search
from app.item_parser import parse_single_item
from app.item_profile import item_identity, overlay_profile
from app.merchant import Details
from app.merchant_learning import item_profile


@pytest.mark.parametrize("category,base,explicit,implicit,rune,skill,properties,stats,expected", [
    (("Body Armours", "Нательные доспехи"), ("Revered Vestments", "Одеяние досточтимого"),
     [("20% increased Armour and Energy Shield", "20% повышение брони и энергетического щита"),
      ("+17% to Cold and Chaos Resistances", "+17% к сопротивлениям холоду и хаосу")],
     [("Immune to Curses", "Иммунитет к проклятиям"),
      ("+20% to all Elemental Resistances", "+20% к сопротивлению всем стихиям")],
     [("+20% to Fire Resistance", "+20% к сопротивлению огню")], [],
     ("Armour: 487 (augmented)\nEnergy Shield: 140", "Броня: 487 (augmented)\nЭнергетический щит: 140"),
     dict(ar=487, es=140), dict(armour=487, energy_shield=140, elemental_res=97, chaos_res=17)),
    (("Spears", "Копья"), ("Striking Spear", "Ударное копьё"),
     [("12% increased Attack Speed", "12% повышение скорости атаки")], [], [],
     [("Spear Throw", "Бросок копья")],
     ("Physical Damage: 70-110\nElemental Damage: 10-30, 20-40\nAttacks per Second: 1.50",
      "Физический урон: 70-110\nУрон от стихий: 10-30, 20-40\nАтак в секунду: 1,50"),
     dict(pdps=135, edps=75, dps=210, aps=1.5), dict(pDPS=135, eDPS=75, DPS=210, attacks_per_second=1.5)),
    (("Crest Shields", "Гербовые щиты"), ("Wayward Crest Shield", "Неуступчивый гербовый щит"),
     [("+17 to Armour", "+17 к броне"), ("+15 to maximum Energy Shield", "+15 к максимуму энергетического щита")],
     [], [], [("Raise Shield", "Поднять щит")],
     ("Block chance: 28%\nArmour: 117\nEnergy Shield: 46", "Шанс блока: 28%\nБроня: 117\nЭнергетический щит: 46"),
     dict(block=28, ar=117, es=46), dict(block_chance=28, armour=117, energy_shield=46)),
    (("Belts", "Пояса"), ("Heavy Belt", "Тяжёлый ремень"),
     [("+100 to maximum Life", "+100 к максимуму здоровья")],
     [("Has 2 Charm Slots", "Имеет 2 ячейки для оберегов")], [], [], ("", ""), {}, {"has # charm slot": 2}),
    (("Jewels", "Самоцветы"), ("Ruby", "Рубин"),
     [("12% increased Attack Speed", "12% повышение скорости атаки")],
     [], [], [], ("", ""), {}, {"#% increased attack speed": 12}),
    (("Charms", "Обереги"), ("Thawing Charm", "Тающий оберег"),
     [("20% increased Charges gained", "20% увеличение количества получаемых зарядов")],
     [], [], [], ("", ""), {}, {"#% increased charges gained": 20}),
], ids=["garment", "spear", "shield", "belt", "jewel", "charm"])
def test_clipboard_and_merchant_share_one_profile(category, base, explicit, implicit, rune, skill,
                                                  properties, stats, expected):
    results = []
    for lang in (0, 1):
        labels = ("Item Class", "Rarity: Rare", "Item Level", "Sockets", "Grants Skill") if not lang else (
            "Класс предмета", "Редкость: Редкий", "Уровень предмета", "Гнезда", "Дарует умение")
        kind, rarity, level, sockets, grant = labels
        sections = [f"{kind}: {category[lang]}\n{rarity}\nTest\n{base[lang]}", properties[lang],
                    f"{level}: 68", f"{sockets}: S S" if rune else "",
                    *[f"{grant}: {s[lang]}" for s in skill],
                    *[s[lang] + " (implicit)" for s in implicit],
                    *[s[lang] + " (rune)" for s in rune], *[s[lang] for s in explicit]]
        raw = "\n--------\n".join(s for s in sections if s)
        candidate = compare_item_against_build(raw)["candidate"]
        row = SimpleNamespace(base=base[lang], name="Test", details=Details(
            rarity="rare", corrupted=False, mods=[s[lang] for s in explicit], stats=stats,
            implicit_mods=[s[lang] for s in implicit], rune_mods=[s[lang] for s in rune],
            granted_skills=[s[lang] for s in skill], sockets=2 if rune else 0, rune_lines=len(rune), level=68))
        profile = overlay_profile({}, candidate)
        assert profile == item_profile(row)
        assert profile["level"] == 68 and expected.items() <= profile["rolls"].items()
        assert profile["groups"]["explicit"] == sorted(s[0] for s in explicit)
        if skill:
            assert profile["groups"]["skill"] == ["Grants Skill: " + skill[0][0]]
            assert not equipment_search({"category": category[0]}, {}, candidate).get("required_stats")
        if stats.get("ar"):
            assert not any("armour" in key or "energy shield" in key for key in profile["rolls"] if "#" in key)
        if rune:
            assert profile["rolls"]["sockets"] == 2 and profile["runes"] == 1
        results.append(profile)
    assert results[0] == results[1]


def test_repeated_runes_legacy_replay_and_rarity_are_distinct():
    line = "+10% to Fire Resistance"
    details = dict(rarity="rare", corrupted=False, mods=[line], stats={}, level=69, sockets=2, rune_lines=2)
    row = SimpleNamespace(base="Heavy Belt", name="Test", details=Details(
        **details, implicit_mods=[line], rune_mods=[line, line], granted_skills=[]))
    profile = item_profile(row)
    assert profile["rolls"]["elemental_res"] == 40
    assert profile["rolls"]["+#% to fire resistance"] == 10
    assert profile["groups"]["rune"] == [line, line]
    row.details = Details(**details)
    assert item_profile(row, profile) == profile
    assert item_identity(" Heavy  Belt ", "UNIQUE", True, " Test ") == dict(
        base="heavy belt", rarity="unique", unique="test", corrupted=True)
    assert item_identity("Heavy Belt", "Rare", True, "Test")["unique"] == ""


def test_grant_in_property_section_and_levelled_trade_stat():
    parsed = parse_single_item("Item Class: Wands\nRarity: Rare\nTest\nWand\n--------\n"
                               "Item Level: 80\nGrants Skill: Level 13 Spark (implicit)")
    assert parsed["granted_skills"] == ["Grants Skill: Level 13 Spark"]
    assert not parsed.get("explicits") and not parsed.get("implicits")
    spec = equipment_search({"category": "Wands"}, {}, parsed)
    assert spec["required_stats"] == ["Grants Skill: Level 13 Spark (skill)"]


def test_same_roll_in_different_sources_and_defence_highlights():
    line = "+10% to Fire Resistance"
    parsed = parse_single_item("Item Class: Body Armours\nRarity: Rare\nTest\nPlate\n--------\n"
                               "Energy Shield: 80\n--------\n+20 to maximum Energy Shield\n"
                               f"{line} (implicit)\n{line}\n{line} (rune)")
    profile = overlay_profile({"base_implicit": line}, parsed)
    assert profile["rolls"]["elemental_res"] == 30
    assert profile["groups"]["implicit"] == profile["groups"]["rune"] == [line]
    assert line in profile["groups"]["explicit"]
    assert "max_es" not in parsed.get("highlights", {})
    assert profile["rolls"]["energy_shield"] == 80
    ring = parse_single_item("Item Class: Rings\nRarity: Rare\nTest\nRing\n--------\n+20 to maximum Energy Shield")
    assert ring["highlights"]["max_es"] == 20
    assert overlay_profile({}, ring)["rolls"]["+# to maximum energy shield"] == 20


def test_legacy_flat_rolls_are_replaced_when_their_source_becomes_known():
    line = "+20 to maximum Life"
    details = dict(rarity="rare", corrupted=False, mods=[line], stats={}, rune_lines=1)
    row = SimpleNamespace(base="Heavy Belt", name="Test", details=Details(**details))
    legacy = item_profile(row)
    assert "groups" not in legacy and legacy["rolls"]["+# to maximum life"] == 20
    row.details = Details(**{**details, "mods": []}, implicit_mods=[], rune_mods=[line], granted_skills=[])
    enriched = item_profile(row, legacy)
    assert enriched["groups"]["rune"] == [line] and not enriched["groups"]["explicit"]
    assert "+# to maximum life" not in enriched["rolls"]
