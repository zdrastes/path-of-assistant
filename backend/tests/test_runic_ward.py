"""Runic Ward: PoB2 counts it in EHP, and every place that shows defences has to name it."""

import xml.etree.ElementTree as ET

import pytest

from app.agent import _format_pob_calculated_stats
from app.item_compare import _extract_metrics_from_equipped, character_impact_from_pob, compare_item_against_build
from app.item_parser import parse_single_item
from app.item_value import _line_use
from app.pob_engine import PobEngine, find_pob2_install
from app.pob_parser import _parse_pob_item_block, _parse_pob_player_stats
from app.rune_advice import _effect
from app.tools import trade


def _item(ward: int, extra: str = "") -> str:
    return (
        "Item Class: Body Armours\nRarity: Rare\nTest Shell\nRuneforged Maraketh Cuirass\n--------\n"
        f"Armour: 178\nRunic Ward: {ward} (augmented)\n--------\nItem Level: 80\n--------\n{extra}+50 to maximum Life\n"
    )


def test_the_item_parser_reads_runic_ward_in_english_and_turkish():
    parsed = parse_single_item(_item(361, "+300 to maximum Runic Ward\n"))
    assert parsed["defences"] == {"armour": 178.0, "runic_ward": 361.0}
    assert parsed["highlights"]["max_ward"] == 300
    assert parse_single_item(_item(61).replace("Runic Ward:", "Rünik Koruma:"))["defences"]["runic_ward"] == 61.0


def test_an_item_in_a_pob2_file_keeps_its_ward_as_a_defence_not_a_mod():
    item = _parse_pob_item_block(
        "Rarity: RARE\nTest Shell\nRuneforged Maraketh Cuirass\nArmour: 178\nRunic Ward: 61\nImplicits: 0\n+50 to maximum Life"
    )
    assert item["modifiers"] == ["+50 to maximum Life"] and "Runic Ward: 61" in item["stats"]
    assert _extract_metrics_from_equipped(item)["defences"] == {"armour": 178.0, "runic_ward": 61.0}


def test_a_comparison_shows_the_ward_of_the_item_and_of_the_character():
    build = {"name": "Test", "variants": [{"items": [{"slot": "body", "name": "Old", "item_class": "Body Armours", "stats": ["Armour: 178"], "modifiers": []}]}]}
    out = compare_item_against_build(_item(61), build)
    assert out["deltas"]["defences"]["runic_ward"] == 61
    calc = {
        "ok": True, "dps_stat": "CombinedDPS", "base": {"CombinedDPS": 100, "TotalEHP": 1922, "Ward": 0},
        "slots": [{"slot": "Body Armour", "stats": {"CombinedDPS": 100, "TotalEHP": 2388, "Ward": 361}}],
    }
    impact = character_impact_from_pob(calc, "body")
    assert impact and (impact["runic_ward_before"], impact["runic_ward_after"]) == (0, 361)


def test_the_build_summary_names_the_ward_and_that_ehp_holds_it():
    build = ET.fromstring('<Build><PlayerStat stat="Life" value="1000"/><PlayerStat stat="Ward" value="220"/><PlayerStat stat="TotalEHP" value="3000"/></Build>')
    stats = _parse_pob_player_stats(build)
    assert stats["defence"]["runic_ward"] == 220
    assert "Runic Ward (already counted in EHP): 220" in "\n".join([str(_format_pob_calculated_stats(stats, None))])


def test_a_rune_that_gives_ward_says_so():
    assert _effect({"Ward": 80, "TotalEHP": 1100}, {"Ward": 30, "TotalEHP": 1000})["changes"] == {"runic_ward": 50}


def test_the_trade_search_can_ask_for_ward():
    assert trade.EQUIPMENT_FILTERS["runic_ward"] == "ward"


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_reports_the_ward_and_counts_it_in_ehp():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
        '<Build level="50" className="Warrior" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/><Items/>'
        '<Skills activeSkillSet="1"><SkillSet id="1"/></Skills><Tree/><Config/></PathOfBuilding2>'
    )
    engine = PobEngine()
    try:
        plain, warded = (
            next(s["stats"] for s in engine.compare_item(xml, _item(w, extra))["slots"] if s["slot"] == "Body Armour")
            for w, extra in ((61, ""), (361, "+300 to maximum Runic Ward\n"))
        )
    finally:
        engine.shutdown()
    assert plain["Ward"] == 61 and warded["Ward"] == 361
    assert warded["TotalEHP"] > plain["TotalEHP"]


def test_ward_counts_as_a_defence_in_what_an_item_is_worth():
    assert _line_use("+45 to maximum Runic Ward", "gear") == _line_use("+45 to maximum Energy Shield", "gear")
    assert _line_use("+45 to maximum Runic Ward", "gear")[0]
