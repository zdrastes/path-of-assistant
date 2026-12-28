"""Issue 66: a mod the item must have is never one of the 'at least N of these' mods."""
import asyncio
import subprocess
import sys

import pytest

from app import weighted_trade
from app.agent import _trade_url_is_tool_shaped
from app.item_upgrades import trade_spec
from app.tools.trade import build_trade_query
from app.weighted_trade import BY_FILTERS

SPELLS, CAST, LIFE = "explicit.stat_1", "explicit.stat_2", "explicit.stat_3"
SPIRIT = ["explicit.stat_10", "explicit.stat_11"]
SPIRIT_IMPLICIT, LIFE_IMPLICIT = "implicit.stat_10", "implicit.stat_3"
DATA = {
    "leagues": [{"id": "Test League", "text": "Test League"}],
    "stats": [
        {"id": "pseudo", "entries": [{"id": "pseudo.life", "text": "+# total maximum Life", "type": "pseudo"}]},
        {"id": "explicit", "entries": [
            {"id": SPELLS, "text": "# to Level of all Spell Skills", "type": "explicit"},
            {"id": CAST, "text": "#% increased Cast Speed", "type": "explicit"},
            {"id": LIFE, "text": "# to maximum Life", "type": "explicit"},
            *({"id": sid, "text": "# to Spirit", "type": "explicit"} for sid in SPIRIT),
        ]},
        {"id": "implicit", "entries": [
            {"id": SPIRIT_IMPLICIT, "text": "# to Spirit", "type": "implicit"},
            {"id": LIFE_IMPLICIT, "text": "# to maximum Life", "type": "implicit"},
        ]},
    ],
    "items": [],
    "filters": [{"id": "type_filters", "filters": [{"id": "category", "option": {"options": [
        {"id": "accessory.amulet", "text": "Amulet"},
    ]}}]}],
}
MUST = ["+2 to Level of all Spell Skills", "+25 to Spirit"]
WEIGHTED = {"min": 50, "max_filters": 16, "mods": [{"id": CAST, "text": "x", "weight": 2.0, "gain": 30.0}]}


def _groups(**spec):
    out = build_trade_query({"category": "amulet", **spec}, DATA)
    assert out["unresolved"] == [] and _trade_url_is_tool_shaped(out["url"])
    shown = [(g["type"], (g.get("value") or {}).get("min"), [f["id"] for f in g["filters"]]) for g in out["query"]["query"]["stats"]]
    return shown, out


def test_required_mods_stay_out_of_the_optional_group():
    groups, out = _groups(required_stats=MUST, stats=["10% increased Cast Speed", "+30 to maximum Life"], min_matches=1)
    assert groups == [("and", None, [SPELLS]), ("count", 1, SPIRIT), ("count", 1, [CAST, LIFE])]
    assert out["query"]["sort"] == {"price": "asc"}
    assert [s.get("required") for s in out["resolved_stats"]] == [True, True, None, None]
    flagged = [{"text": MUST[0], "required": True}, "10% increased Cast Speed", "+30 to maximum Life"]
    assert _groups(stats=flagged, min_matches=1)[0] == [("and", None, [SPELLS]), ("count", 1, [CAST, LIFE])]


def test_required_mods_alone_and_without_a_choice():
    assert _groups(required_stats=MUST)[0] == [("and", None, [SPELLS]), ("count", 1, SPIRIT)]
    # As many optional mods as asked for: all of them are needed
    assert _groups(required_stats=MUST[:1], stats=["10% increased Cast Speed"], min_matches=1)[0] == [("and", None, [SPELLS, CAST])]


def test_a_mod_given_as_required_and_optional_counts_once():
    groups, _ = _groups(
        required_stats=MUST[:1], stats=[MUST[0], "10% increased Cast Speed", "+30 to maximum Life"], min_matches=2
    )
    assert groups == [("and", None, [SPELLS]), ("count", 1, [CAST, LIFE])]


def test_bad_required_stats_are_reported():
    assert build_trade_query({"required_stats": 5}, DATA)["unresolved"] == ["required_stats: 5"]


def test_only_a_weighted_search_adds_implicit_and_explicit_spirit():
    groups, out = _groups(required_stats=[*MUST, "+30 to maximum Life"], weighted_sum=WEIGHTED)
    # The PoB2 sum stays first: the sort names it by position. Life has a pseudo total, so it is left alone
    assert groups == [
        ("weight", 50, [CAST]), ("and", None, [SPELLS, LIFE]), ("weight", 25, [*SPIRIT, SPIRIT_IMPLICIT]),
    ]
    assert out["query"]["sort"] == {"statgroup.0": "desc"}
    # One mod source asked for, or an optional mod: no sum
    typed = {"text": "+25 to Spirit", "type": "explicit"}
    assert _groups(required_stats=[typed], weighted_sum=WEIGHTED)[0][1] == ("count", 1, SPIRIT)
    assert _groups(stats=["+25 to Spirit"], weighted_sum=WEIGHTED)[0][1] == ("count", 1, SPIRIT)


def test_extra_filters_leave_less_room_for_weights():
    many = {**WEIGHTED, "max_filters": 5, "mods": WEIGHTED["mods"] * 9}
    groups, _ = _groups(required_stats=MUST, weighted_sum=many)
    assert sum(len(ids) for _, _, ids in groups) == 5


def test_required_mods_are_enough_for_the_fallback_link(monkeypatch):
    monkeypatch.setattr(weighted_trade, "stored_build_xml", lambda _id: ("<xml/>", None))
    monkeypatch.setattr(weighted_trade, "_weigh", lambda *a: (None, "engine_error"))

    async def link(spec):
        return build_trade_query(spec, DATA)

    out = asyncio.run(weighted_trade.build_trade_link("x", "Amulet", {"required_stats": MUST}, link))
    assert out["link_type"] == BY_FILTERS and len(out["resolved_stats"]) == 2


def _mods(*gains):
    return [{"type": "Prefix", "lines": [f"+{10 + i} to Stat {i}"], "gain": gain} for i, gain in enumerate(gains)]


@pytest.mark.parametrize(("gains", "required", "min_matches"), [
    ((30, 10, 9, 8), [0], 2),       # far ahead of the next one
    ((10, 9, 30, 8), [2], 2),       # not always the first
    ((14, 12, 5, 4), [0], 2),       # 40% of the whole gain
    ((10, 9, 9, 8), [], 3),         # even
    ((30, 5), [], 3),               # two mods: both are asked for anyway
])
def test_the_mod_that_carries_an_upgrade_is_required(gains, required, min_matches):
    spec = trade_spec("Amulet", _mods(*gains), 50)
    assert [i for i, stat in enumerate(spec["stats"]) if stat.get("required")] == required
    assert spec["min_matches"] == min_matches


def test_cli_and_mcp_take_required_mods():
    import mcp_server

    tools = {t.name: t for t in asyncio.run(mcp_server.mcp.list_tools())}
    for name in ("poe2_trade_search_link", "poe2_trade_price"):
        assert "required_stats" in tools[name].input_schema["properties"]
    shown = subprocess.run(
        [sys.executable, "scripts/poe2_tool.py", "trade-link", "--help"], capture_output=True, text=True, check=True
    )
    assert "--must-stat" in shown.stdout


def test_a_resistance_is_never_required():
    mods = [{**_mods(30)[0], "lines": ["+(31-35)% to Fire Resistance"]}, *_mods(10, 9, 8)]
    spec = trade_spec("Amulet", mods, 50)
    assert spec["min_matches"] == 3 and not any(stat.get("required") for stat in spec["stats"])
