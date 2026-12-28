"""A pasted jewel: every socket it can go into, with the passive points a new socket costs."""
from __future__ import annotations

import re

import pytest

from app.agent import _format_comparison_cards, _swap_for_prompt
from app.item_compare import SlotOverrideError, compare_item_against_build, infer_candidate_slots
from app.pob_engine import PobEngine, find_pob2_install

JEWEL = """Item Class: Jewels
Rarity: Rare
Symbol Scar
Sapphire
--------
Item Level: 60
--------
12% increased Elemental Damage
14% increased Critical Damage Bonus
--------
Place into an allocated Jewel Socket on the Passive Skill Tree. Right click to remove from the Socket."""
BUILD = {
    "variants": [{
        "items": [],
        "passives": {"jewels": [{"name": "Old Ruby", "rarity": "Rare", "node_id": "7", "modifiers": ["5% increased Damage"]}]},
    }]
}


def _socket(node_id: int, points: int, dps: float, ehp: float = 1000.0, **extra) -> dict:
    return {
        "slot": f"Jewel {node_id}", "node_id": node_id, "points": points, "path": [],
        "stats": {"CombinedDPS": dps, "TotalEHP": ehp}, **extra,
    }


def _calc(*slots: dict, elsewhere: list | None = None) -> dict:
    return {
        "ok": True, "jewel": True, "dps_stat": "CombinedDPS", "base": {"CombinedDPS": 1000.0, "TotalEHP": 1000.0},
        "slots": list(slots), "elsewhere": elsewhere or [],
    }


def _elsewhere(points: int, dps: float) -> list[dict]:
    return [{
        "points": points,
        "dps": {"name": "Bow Critical Damage", "points": 1, "value": dps},
        "ehp": {"name": "Evasion", "points": 1, "value": 1010.0},
    }]


def test_a_jewel_that_leaves_an_attribute_short_is_no_upgrade():
    short, fine = _socket(1, 0, 1200.0, worn=False), _socket(2, 1, 1100.0)
    calc = _calc(short, fine)
    calc["base"].update(Dex=60, ReqDex=50)
    short["stats"].update(Dex=45, ReqDex=50)
    fine["stats"].update(Dex=60, ReqDex=50)
    # The socket without the problem comes first, although it costs a point
    best = compare_item_against_build(JEWEL, BUILD, pob_calc=calc)
    assert (best["matched_slot"], best["verdict"], best["warnings"]) == ("jewel:2", "upgrade", [])
    res = compare_item_against_build(JEWEL, BUILD, slot_override="jewel:1", pob_calc=calc)
    assert res["verdict"] == "sidegrade"
    assert res["warnings"] == ["Not enough Dexterity for your gear and gems after this swap: 45 of 50 (PoB2)."]
    # A main skill that stops working is named first and does not hide the attribute
    short["stats"]["CombinedDPS"] = 0
    res = compare_item_against_build(JEWEL, BUILD, slot_override="jewel:1", pob_calc=calc)
    assert [w.split(" ")[0] for w in res["warnings"]] == ["Your", "Not"]


@pytest.mark.parametrize("item", [
    {"item_class": "Jewels"}, {"item_class": "Mücevher"}, {"base_type": "Time-Lost Sapphire"}, {"base_type": "Ruby"},
])
def test_a_jewel_goes_into_a_jewel_socket(item):
    assert infer_candidate_slots(item) == ["jewel"]


def test_rings_named_after_a_gem_stay_rings():
    assert infer_candidate_slots({"base_type": "Sapphire Ring"}) == ["leftRing", "rightRing"]


def test_new_socket_shows_its_cost_and_what_the_point_gives_elsewhere():
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(1, 1, 1038.0), elsewhere=_elsewhere(1, 1020.0)))
    assert res["verdict"] == "upgrade"
    assert res["matched_slot"] == "jewel:1"
    assert res["matched_slot_label"] == "Jewel Socket"
    assert res["deltas"]["character"]["slot"] == "jewel:1"
    assert res["deltas"]["character"]["dps_pct"] == 3.8
    row = res["jewel_sockets"][0]
    assert (row["points"], row["dps_pct"], row["replaces"]) == (1, 3.8, None)
    assert row["elsewhere"]["dps"] == {"name": "Bow Critical Damage", "points": 1, "pct": 2.0}
    assert "1 passive point" in res["summary"]
    assert not any("Place into" in mod for mod in res["candidate"]["mods"])


def test_no_upgrade_when_the_point_is_worth_more_elsewhere():
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(1, 1, 1038.0), elsewhere=_elsewhere(1, 1090.0)))
    assert res["verdict"] == "sidegrade"


def test_an_allocated_socket_comes_before_one_that_costs_points():
    calc = _calc(_socket(7, 0, 1025.0, equipped="Old Ruby"), _socket(1, 1, 1040.0))
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=calc)
    assert res["matched_slot"] == "jewel:7"
    assert res["equipped"]["name"] == "Old Ruby"
    assert res["equipped"]["modifiers"] == ["5% increased Damage"]
    # The other one can be picked on the card
    other = compare_item_against_build(JEWEL, BUILD, slot_override="jewel:1", pob_calc=calc)
    assert (other["matched_slot"], other["equipped"]) == ("jewel:1", None)


def test_a_worse_swap_is_not_chosen_over_a_helpful_new_socket():
    calc = _calc(_socket(7, 0, 950.0, equipped="Old Ruby"), _socket(1, 1, 1040.0))
    assert compare_item_against_build(JEWEL, BUILD, pob_calc=calc)["matched_slot"] == "jewel:1"


def test_a_tiny_gain_from_a_swap_does_not_hide_an_upgrade():
    calc = _calc(_socket(7, 0, 1008.0, equipped="Old Ruby"), _socket(1, 1, 1045.0))
    assert compare_item_against_build(JEWEL, BUILD, pob_calc=calc)["matched_slot"] == "jewel:1"


def test_ehp_decides_when_the_damage_stays_the_same():
    better = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(7, 0, 1000.0, 1050.0)))
    worse = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(7, 0, 1000.0, 950.0)))
    assert (better["verdict"], worse["verdict"]) == ("upgrade", "downgrade")


def test_the_gain_of_the_passives_on_the_way_is_shown_apart():
    far = _socket(9, 8, 1165.0, path=["Lightning Damage"], path_stats={"CombinedDPS": 1125.0, "TotalEHP": 1000.0})
    row = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(far))["jewel_sockets"][0]
    assert (row["dps_pct"], row["path_dps_pct"]) == (16.5, 12.5)


def test_a_jewel_that_is_already_socketed_is_no_upgrade():
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(7, 0, 1000.0, equipped="Symbol Scar", worn=True)))
    assert res["verdict"] == "sidegrade"
    assert res["jewel_sockets"][0]["already_socketed"] is True
    assert "already in a Jewel Socket" in res["summary"]


def test_no_socket_in_reach_says_why():
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc())
    assert res["verdict"] == "inspect"
    assert res["character_unavailable"]["code"] == "no_jewel_socket"


def test_without_pob2_there_is_no_verdict():
    res = compare_item_against_build(JEWEL, BUILD)
    assert (res["verdict"], res["matched_slot"], res["jewel_sockets"]) == ("inspect", "jewel", [])


def test_a_jewel_cannot_go_into_another_slot():
    with pytest.raises(SlotOverrideError):
        compare_item_against_build(JEWEL, BUILD, slot_override="helmet", pob_calc=_calc(_socket(1, 1, 1038.0)))


def test_the_chat_sees_every_socket():
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(1, 1, 1038.0), _socket(2, 5, 1038.0)))
    prompt = _swap_for_prompt(res)
    assert [s["points"] for s in prompt["jewel_sockets"]] == [1, 5]


def test_a_compared_jewel_needs_no_item_value_for_the_prompt():
    """The client may send no build although the session has one: this used to end the chat turn."""
    res = compare_item_against_build(JEWEL, BUILD, pob_calc=_calc(_socket(1, 1, 1038.0)))
    block = _format_comparison_cards([{"raw_text": JEWEL, "comparison": res, "other_slots": []}])
    assert "PASTED ITEM SWAPPED INTO THE BUILD" in block and '"points": 1' in block
    no_build = {"candidate": {"name": "Ring"}, "item_value": {"verdict": "keep"}, "character_unavailable": {"code": "no_build"}}
    assert "PASTED ITEM FOR OTHER BUILDS" in _format_comparison_cards([{"raw_text": "", "comparison": no_build}])


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_counts_the_socket_and_the_jewel():
    engine = PobEngine()
    try:
        def build(tree: str) -> str:
            return (
                '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
                '<Build level="60" className="Ranger" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/>'
                f"<Items/><Skills/>{tree}<Config/></PathOfBuilding2>"
            )

        jewel = JEWEL.replace("12% increased Elemental Damage", "20% increased Evasion Rating")
        start = engine.compare_item(build("<Tree/>"), jewel)
        assert start is not None, engine.last_error
        # A bare Ranger may have no socket within reach: walk there with the bundled tree
        from app.passive_tree import get_passive_tree

        tree = get_passive_tree()
        state = engine.tree_state(build("<Tree/>"), 30)
        nodes = {n["id"]: n for n in state["nodes"]}
        begin = [i for i, n in nodes.items() if n["alloc"]]
        previous: dict[int, int | None] = dict.fromkeys(begin)
        queue = list(begin)
        socket = None
        for current in queue:
            if nodes[current]["type"] == "Socket":
                socket = current
                break
            for link in nodes[current]["links"]:
                if link in nodes and link not in previous:
                    previous[link] = current
                    queue.append(link)
        assert socket is not None and str(socket) in tree.nodes
        path = []
        step: int | None = socket
        while step is not None:
            path.append(step)
            step = previous[step]
        applied = engine.apply_tree(
            build("<Tree/>"), [{"id": i, "mode": 0, "attribute": 1} for i in path if not nodes[i]["alloc"] and i != socket], [], []
        )
        near = engine.compare_item(applied["xml"], jewel)
        new = next(s for s in near["slots"] if s["node_id"] == socket)
        assert new["points"] == 1 and new["path"] == []
        assert new["stats"]["Evasion"] > near["base"]["Evasion"]
        assert next(e for e in near["elsewhere"] if e["points"] == 1)["dps"]["points"] == 1
        assert near["unsupported"] == []

        opened = engine.apply_tree(applied["xml"], [{"id": socket, "mode": 0}], [], [])
        filled = engine.compare_item(opened["xml"], jewel)
        same = next(s for s in filled["slots"] if s["node_id"] == socket)
        # Free now, and worth exactly what was promised before the point was spent
        assert same["points"] == 0
        assert same["stats"]["Evasion"] == new["stats"]["Evasion"]
        assert re.fullmatch(r"Jewel \d+", same["slot"])

        # The jewel in the socket itself, copied from a client that shows another name
        item_xml = (
            '<Item id="1">Rarity: RARE\nOther Name\nSapphire\nImplicits: 0\n'
            "{range:0.333333}(12-18)% increased Critical Damage Bonus\n20% increased Evasion Rating</Item>"
        )
        with_jewel, items = re.subn(r"(<Items\b[^>]*[^/]>)", lambda m: m[1] + item_xml, opened["xml"], count=1)
        with_jewel, sockets = re.subn(
            r"<Sockets\s*/>|<Sockets>.*?</Sockets>",
            f'<Sockets><Socket nodeId="{socket}" itemId="1"/></Sockets>', with_jewel, flags=re.S,
        )
        assert (items, sockets) == (1, 1)
        worn = engine.compare_item(with_jewel, jewel)
        assert [(s["node_id"], s.get("worn")) for s in worn["slots"]] == [(socket, True)]
        assert worn["base"]["Evasion"] == new["stats"]["Evasion"]
    finally:
        engine.shutdown()
