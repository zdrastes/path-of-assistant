import pytest

from app import item_sale
from app.item_value import assess_item
from app.item_translate import translate_item_offline
from app.sale_market import estimate
from app.tools.trade_price import summarize_listings


def test_magic_ruby_uses_base_and_both_mods():
    item = {"ok": True, "name": "Ruby", "rarity": "MAGIC", "type": "Jewel", "tags": ["jewel"],
            "explicits": ["12% increased Elemental Damage", "14% increased Critical Damage Bonus"],
            "mods": [{"id": i, "type": kind, "affix": "", "group": i, "level": 1, "lines": [text]}
                     for i, kind, text in [("A", "Prefix", "(8-12)% increased Elemental Damage"),
                                           ("B", "Suffix", "(10-14)% increased Critical Damage Bonus")]]}
    parsed = {"rarity": "Magic", "item_class": "Jewels", "base_type": "Радужный Ruby мощи"}
    value = assess_item(item)
    assert value and len(value["mods"]) == 2
    assert item_sale.sale_search(item, parsed, value) == {
        "rarity": "magic", "category": "Jewels", "base_type": "Ruby", "corrupted": False,
        "stats": ["10% increased Elemental Damage", "12% increased Critical Damage Bonus"]}
    assert not item_sale.sale_search(item, {**parsed, "properties":{"unidentified":True}}, value)
    assert item_sale.craft_potential(item, {**parsed, "rarity":"Rare"}, value)["status"] == "unknown"


def test_russian_jewel_footer_translates_offline():
    item = ("Класс предмета: Самоцветы\nРедкость: Волшебный\nРадужный Рубин мощи\n--------\n"
            "Уровень предмета: 58\n--------\n12% увеличение урона от стихий\n"
            "14% увеличение бонуса к критическому урону\n--------\n"
            "Поместите в доступное гнездо для самоцвета на дереве пассивных умений. "
            "Щёлкните правой кнопкой мыши, чтобы вынуть из гнезда.")
    result = translate_item_offline(item)
    assert result["ok"] and "14% increased Critical Damage Bonus" in result["text"]
    assert not translate_item_offline(item+"\nНепонятное свойство 12%")["ok"]


def sample(amounts, partial=False):
    return summarize_listings([{"listing":{"price":{"amount":v,"currency":u}}}
                               for v,u in amounts], 142, partial=partial)


@pytest.mark.parametrize("mixed", [False, True])
def test_sceptre_reference_from_competitive_band_only(mixed, monkeypatch):
    rows = [(v, "exalted") for v in [1,1,2,2,2,2,2,3,4,5,5,7,10,25]]
    rows += [(v, "chaos") if mixed else (v*16, "exalted") for v in [1,1,1,2,2,2]]
    raw = sample(rows)
    rates = {"chaos":16.185,"exalted":1}
    if mixed:
        assert not estimate(raw, {}).get("converted")
    market = estimate(raw, rates)
    assert market["price"]["median"] == 6 and market["reference_count"] == 9
    assert [market["plans"][k]["amount"] for k in ("quick","market","patient")] == [2,3,5]
    assert market["liquidity"]["level"] == "unknown"
    monkeypatch.setattr(item_sale,"ui_language",lambda:"ru")
    snap = item_sale.sale_snapshot({"decision":"list", "market":market, "explanation":"Скипетр."},pending=False)
    assert snap["decision"] == "check" and "9" in snap["explanation"] and "Скипетр." in snap["explanation"]
    assert "outlook" not in snap
    assert not estimate(sample(rows, True),rates)["plans"]


def test_no_plans_from_two_unrelated_price_groups():
    rows = [(1,"exalted")]*10+[(300,"exalted")]*10
    assert not estimate(sample(rows), {})["plans"]


def test_ruby_ignores_isolated_floor_and_expensive_chaos_wall():
    rows = [(v, "exalted") for v in [1,1,1,4,5,5,5,7,10,10,10]] + [(1, "chaos")]*9
    result = estimate(sample(rows), {"exalted":1, "chaos":16.185})
    assert result["reference_count"] == 8
    assert [result["plans"][k]["amount"] for k in ("quick","market","patient")] == [5,7,10]
    assert not estimate(sample(rows), {})["plans"]
