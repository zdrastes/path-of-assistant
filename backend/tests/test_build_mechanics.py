import asyncio
import json

import pytest

from app import build_check, build_mechanics
from app.tools.wiki import _html_to_markdown

GEMS = [
    {"name": "Spark Bolt", "tags": "Spell", "description": "Fires a bolt.", "effects": ["Deals 5 damage"], "effects_max": ["Deals 50 damage"]},
    {"name": "Rod Shot", "tags": "Attack", "description": "The Rod lets Lightning damage Electrocute.", "effects": ["Lasts 25 seconds"], "effects_max": ["Lasts 25 seconds"]},
    {"name": "Cold Touch", "support": True, "effects": ["Freezes more"], "effects_max": ["Freezes more"]},
]
BUILD = {"skills": [{"name": "Spark Bolt", "supports": [{"name": "Cold Touch"}]}, {"name": "Rod Shot", "supports": []}],
         "items": [{"modifiers": ["Gain Onslaught on kill"]}]}


@pytest.fixture(autouse=True)
def _data(monkeypatch, tmp_path):
    monkeypatch.setattr(build_mechanics, "load_gems", lambda: GEMS)
    monkeypatch.setattr(build_mechanics, "CACHE_PATH", tmp_path / "wiki.json")


def test_the_chat_gets_the_texts_of_the_build_and_who_does_what(monkeypatch):
    asked = []

    async def page(title, _client):
        asked.append(title)
        if title == "Onslaught":
            raise OSError("offline")
        return {"title": title, "url": f"https://wiki/{title}", "text": f"{title} explained."}

    monkeypatch.setattr(build_mechanics, "get_poe2_wiki_lead", page)
    asyncio.run(build_mechanics.prepare(BUILD))
    asyncio.run(build_mechanics.prepare(BUILD))  # from the cache, the failed page too
    assert sorted(asked) == ["Electrocute", "Freeze", "Onslaught"]
    block = build_mechanics.mechanics_block(BUILD)
    assert "Deals (5 to 50) damage" in block and "Lasts 25 seconds" in block
    assert "Electrocute explained. Named in the text of: Rod Shot." in block
    assert "Freeze explained. Named in the text of: Spark Bolt (through Cold Touch)." in block
    assert "Onslaught" not in block


def test_a_buffs_condition_is_explained_with_the_skills_that_meet_it(monkeypatch):
    async def page(title, _client):
        return {"title": title, "url": "u", "text": f"{title} explained."}

    monkeypatch.setattr(build_mechanics, "get_poe2_wiki_lead", page)
    xml = ('<PathOfBuilding2><Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true"><Gem nameSpec="Rod Shot"/></Skill>'
           '<Skill enabled="false"><Gem nameSpec="Spark Bolt"/><Gem nameSpec="Cold Touch"/></Skill></SkillSet></Skills></PathOfBuilding2>')
    out = build_mechanics.explain_conditions(xml, [{"effects": "Gain a Frenzy Charge when you Freeze or Electrocute an enemy"}])
    assert out["Electrocute"] == {"means": "Electrocute explained.", "named_by_skills_of_this_build": ["Rod Shot"]}
    assert out["Freeze"]["named_by_skills_of_this_build"] == "none" and "Frenzy Charge" in out


def test_wiki_pop_ups_stay_out_of_the_text():
    html = ('<p>Only <span class="hoverbox"><span class="hoverbox__activator">Lightning</span><span class="hoverbox__display">One of '
            '<span>five<br/></span> types</span></span> damage</p><table><tr><td>Orb<span class="hoverbox__display"><div>x</div></span></td></tr></table>')
    text = _html_to_markdown('<div class="info-card__header"><div>Shock</div>Tooltip</div>' + html)
    assert "Only Lightning damage" in text and "five" not in text and "Tooltip" not in text and "| Orb |" in text


def test_the_build_check_keeps_what_worked(monkeypatch):
    def run(args):
        if args[0] == "runes":
            return {"error": "too_slow"}
        if args[0] == "passive-respec":
            return {"ok": True, "add": [{"name": "Attack Speed", "stats": ["3%"]}], "dps_pct": 2.0, "via": args,
                    "changes": [{"label": "Mana Cost", "before": 1, "after": 2, "better": False}]}
        return {"ok": True, "skills": [{"skill": "Bolt", "swaps": []}], "raise_damage": [1, 2, 3, 4, 5], "free_spirit": 30}

    monkeypatch.setattr(build_check, "_run", run)
    out = build_check.build_check("a" * 40, session="s", api="http://127.0.0.1:1")
    assert out["runes"] == {"not_measured": "too_slow"} and out["supports"][0]["swaps"].startswith("none better")
    assert out["spirit"]["raise_damage"] == [1, 2, 3, 4]
    assert out["next_passives_without_loss"]["gets_worse"] == ["Mana Cost: 1 -> 2"]
    json.dumps(out)


def test_the_weakest_item_comes_first(monkeypatch):
    from app import weighted_trade

    def weigh(_xml, slot, _level):
        worth = {"Belt": 20.0, "Amulet": 5.0}.get(slot)
        mods = [{"text": t} for t in ("Legacy of Jade", "# to maximum Life", "# to maximum Life", "#% to Fire Resistance")]
        return ({"weighted_sum": {"min": worth, "mods": mods}}, "") if worth else (None, "empty_slot")

    monkeypatch.setattr(weighted_trade, "_weigh", weigh)
    out = weighted_trade.slot_mods("<x/>")
    assert [(r["slot"], r["worn_item_score"]) for r in out["slots"]] == [("Amulet", 10), ("Belt", 40)]
    assert out["slots"][0]["most_valuable_mods"] == ["# to maximum Life", "#% to Fire Resistance"]
    monkeypatch.setattr(weighted_trade, "_weigh", lambda *_: (None, "engine_unavailable"))
    assert weighted_trade.slot_mods("<x/>")["error"] == "engine_unavailable"
