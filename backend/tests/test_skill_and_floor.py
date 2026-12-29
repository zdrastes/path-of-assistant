"""Regression cases for native attack skills and cheap currency walls."""
import pytest

from app.item_equipment import equipment_search, implicits
from app.item_sale import sale_search, sale_snapshot
from app.item_parser import parse_single_item
from app.sale_market import estimate
from app.tools.trade import split_mod_suffix
from app.tools.trade_price import summarize_listings


@pytest.mark.parametrize("category,base,skill", [
    ("Spears", "Striking Spear", "Spear Throw"),
    ("Tower Shields", "Phalanx Tower Shield", "Raise Shield"),
    ("Crest Shields", "Seer Crest Shield", "Raise Shield"),
])
def test_native_skill_keeps_gear_filters(category, base, skill):
    grant = "Grants Skill: " + skill
    weapon = category == "Spears"
    props = "Physical Damage: 70-110\nAttacks per Second: 1.50" if weapon else "Armour: 340\nBlock Chance: 24%"
    parsed = parse_single_item(f"""Item Class: {category}
Rarity: Rare
Test Item
{base}
--------
{props}
--------
Sockets: S
--------
Item Level: 66
--------
{grant}
--------
+72 to maximum Life""")
    item = dict(ok=True, rarity="RARE", base_implicit=grant, weapon=weapon)
    spec = sale_search(item, parsed)
    assert not spec.get("required_stats")
    assert spec["category"] == category and spec["min_total_augment_sockets"] == 1
    assert spec["min_pdps" if weapon else "min_armour"] == (121 if weapon else 306)
    assert not implicits(item, parsed)


def test_typed_skill_and_genuine_implicit_are_preserved():
    parsed = dict(item_class="Wands", rarity="Rare", implicits=[
        "Grants Skill: Level 13 Spark", "Immune to Curses", "Grants Skill if in off hand: Raise Shield"])
    spec = equipment_search({"category":"Wands"}, {}, parsed)
    assert [split_mod_suffix(s) for s in spec["required_stats"]] == [
        ("Grants Skill: Level 13 Spark", "skill"), ("Immune to Curses", "implicit")]


def _offers(prices, partial=False):
    return summarize_listings([{"listing":{"price":{"amount":n,"currency":u},
                                           "account":{"name":str(i)}}}
                               for i,(n,u) in enumerate(prices)], 10000, partial=partial)


def test_mixed_floor_requires_repeated_real_quotes_and_no_forecast():
    prices = [(1,"aug")]*2 + [(1,"transmute")]*4 + [(2,"transmute"),(3,"transmute")] + [(1,"regal")]*11
    rates = {"exalted":1, "aug":.27, "transmute":.28, "regal":.9}
    raw = _offers(prices)
    market = estimate(raw, rates)
    assert market["reference_count"] == 11
    assert {k:(q["amount"],q["currency"]) for k,q in market["plans"].items()} == {
        "quick":(1,"transmute"), "market":(1,"regal")}
    snap = sale_snapshot(dict(decision="list", market=market), pending=False)
    assert snap["decision"] == "check" and "outlook" not in snap
    assert market["liquidity"]["level"]=="unknown"
    assert not estimate(_offers(prices,True),rates)["plans"]
    assert not estimate(raw,{})["plans"]
    assert not estimate(raw,{**rates,"regal":100})["plans"]

def test_russian_crest_shield_grant_without_level():
    from app.item_translate import translate_item_offline
    raw = """Класс предмета: Гербовые щиты
Редкость: Редкий
Проверочный щит
Неуступчивый гербовый щит
--------
Шанс блока: 28% (augmented)
Броня: 117 (augmented)
Энергетический щит: 46 (augmented)
--------
Требуется: Уровень 45, 27 (augmented) Сила, 27 (augmented) Инт
--------
Уровень предмета: 58
--------
Дарует умение: Поднять щит
--------
+17 к броне
+15 к максимуму энергетического щита
21% повышение брони и энергетического щита
+30 к порогу оглушения
15% увеличение шанса блока
25% снижение требований к характеристикам
+24% брони также применяется к получаемому урону от стихий
+20% к сопротивлению огню"""
    out = translate_item_offline(raw)
    assert out["ok"], out
    assert "Grants Skill: Raise Shield\n" in out["text"]
    parsed = parse_single_item(out["text"])
    assert parsed["base_type"] == "Wayward Crest Shield"
    item = dict(ok=True, rarity="RARE", type="Crest Shield", base_implicit="Grants Skill: Raise Shield",
                explicits=["15% increased Block chance","+20% to Fire Resistance"])
    spec = sale_search(item, parsed)
    assert spec["category"] == "Crest Shields"
    assert (spec["min_armour"],spec["min_energy_shield"],spec["min_block"]) == (105,41,25)
    assert not spec.get("required_stats")
    unknown = translate_item_offline(raw.replace("Поднять щит","Неизвестный навык"))
    assert not unknown["ok"] and unknown["unknown"] == ["Дарует умение: Неизвестный навык"]


def test_granted_skills_use_unambiguous_names_without_inventing_level():
    from app.item_text_table import load_table
    table = load_table("russian")
    assert table._property_value("Grants Skill", "Бросок копья") == "Spear Throw"
    assert table._property_value("Grants Skill if in off hand", "поднять щит") == "Raise Shield"
    assert table._property_value("Grants Skill", "Ловушка со шрапнелью") == "Shrapnel Trap"
    assert table._property_value("Grants Skill", "Спасение от огня 13 уровня") == "Level 13 Purity of Fire"

def test_ambiguous_grants_and_translation_problem(monkeypatch):
    from app import item_text_table, main
    gems = item_text_table.GemLocalizationTable(names={"A":"Умение","B":"умение"},descriptions={},stats=[],fallback=None)
    monkeypatch.setattr(item_text_table,"load_gem_table",lambda _: gems)
    assert item_text_table.load_table("russian")._property_value("Grants Skill","Умение") is None
    monkeypatch.setattr(main,"ui_language",lambda:"ru")
    reason = main._translation_problem({"unknown":["Незнакомая строка","Другой мод"]})
    assert "Незнакомая строка" in reason and "Другой мод" not in reason
    assert main._translation_problem({"error":"numbers changed"})=="numbers changed"
