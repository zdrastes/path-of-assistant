"""Regression for a Russian Wide Belt rejected by the exact-filter guard."""
import pytest

from app import item_sale
from app.tools import trade, trade_price


def belt_data():
    return {
        "leagues": [{"id": "Standard", "realm": "poe2"}],
        "filters": [{"filters": [{"id": "category", "option": {
            "options": [{"id": "accessory.belt", "text": "Belt"}]}}]}],
        "stats": [{"id": "explicit", "entries": [
            {"id": "explicit.stat_2582079000", "text": "Has # Charm Slot"},
            {"id": "explicit.stat_1416292992", "text": "Has # Charm Slot"},
            {"id": "explicit.stat_1671376347", "text": "#% to Lightning Resistance"},
            {"id": "explicit.stat_1836676211", "text": "#% increased Flask Charges gained"},
        ]}, {"id": "implicit", "entries": [
            {"id": "implicit.stat_1416292992", "text": "Has # Charm Slot"},
        ]}],
    }


@pytest.mark.parametrize("line, minimum", [
    ("Has 1 Charm Slot", 1), ("Has 2 Charm Slots", 2), ("Has 3 Charm Slots", 3),
    ("Имеет 2 ячейки для оберегов", 2),
])
def test_belt_uses_builtin_slots_and_keeps_other_mods(line, minimum, monkeypatch):
    data = belt_data()
    monkeypatch.setattr(trade, "translate_game_mod", lambda s: "Has 2 Charm Slots" if s.startswith("Имеет") else None)
    link = trade.build_trade_query({"category": "Belts", "rarity": "rare", "stats": [
        "+25% to Lightning Resistance", "25% increased Flask Charges gained", line]}, data)
    assert trade_price._refusal(link, data) is None
    assert [s["value"]["min"] for s in link["resolved_stats"]] == [25, 25, minimum]
    assert link["resolved_stats"][-1]["id"] == "implicit.stat_1416292992"
    assert len(link["query"]["query"]["stats"][0]["filters"]) == 3


def test_charm_alias_preserves_requested_type_and_fuzzy_guard():
    data = belt_data()
    explicit = trade.build_trade_query({"category": "Belt", "stats": [
        {"text": "Has 2 Charm Slots", "type": "explicit"}]}, data)
    assert explicit["resolved_stats"][0]["type"] == "explicit"
    assert explicit["resolved_stats"][0]["exact"]
    assert trade.resolve_stat("Has 2 Charm Slots", data["stats"])["type"] == "explicit"
    suspect = trade.build_trade_query({"category": "Belt", "stats": ["Charm Slots"]}, data)
    assert trade_price._refusal(suspect, data)["error"] in ("fuzzy_filters", "unresolved_filters")


def test_only_builtin_slots_included_in_roll_comparison():
    offers = [{"item": {"implicitMods": [{"description": "Has 2 [Charm] Slots"}, "+100 to Armour"]},
               "listing": {"price": {"currency": "exalted", "amount": 1}}} for _ in range(10)]
    result = trade_price.summarize_listings(offers, len(offers))
    assert result["observations"][0]["rolls"] == {"has # charm slot": 2}
    assert trade_price.compare_rolls(result, ["Has 1 Charm Slot"], {})[0]["median"] == 2


def test_russian_filter_error_is_local_and_keeps_rejected_mod(monkeypatch):
    monkeypatch.setattr(item_sale, "ui_language", lambda: "ru")
    market = {"error": "fuzzy_filters", "message": "No price check was sent",
              "fuzzy": [{"requested": "Example mod"}]}
    shown = item_sale.sale_snapshot({"decision":"list", "market": market}, pending=False)
    assert "Example mod" in shown["market"]["message"]
    assert "свойств" in shown["market"]["message"]
    assert shown["decision"] == "check"
    assert market["message"] == "No price check was sent"
