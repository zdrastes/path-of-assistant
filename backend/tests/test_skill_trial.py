"""A skill the build does not have is calculated in a copy of it instead of being called incalculable."""

import json
import xml.etree.ElementTree as ET

import pytest

from app import skill_trial
from app.agent import BASE_SYSTEM_PROMPT, _describe_agy_tool
from app.pob_engine import PobEngine, find_pob2_install
from scripts import poe2_tool

SPIRIT = ["Buff", "HasReservation"]

GEMS = [
    {"id": "G/Arrow", "name": "Lightning Arrow", "skill_id": "ArrowPlayer", "types": ["Attack"], "max_level": 20},
    {"id": "G/Freezing", "name": "Freezing Salvo", "skill_id": "FreezingPlayer", "types": ["Attack"], "max_level": 20},
    {"id": "G/Magnetic", "name": "Magnetic Salvo", "skill_id": "MagneticPlayer", "types": ["Attack"], "max_level": 20,
     "parts": ["Impact", "Explosion"], "description": "Needs lingering arrows", "weapon": "Bow"},
    {"id": "G/Mark", "name": "Voltaic Mark", "skill_id": "MarkPlayer", "types": ["Mark"], "max_level": 20},
    {"id": "G/Slam", "name": "Hidden Slam", "types": ["Attack"], "hidden": True},
    *(
        {"id": f"S/{name}", "name": name, "support": True, "tier": 1, "family": [name], "require": ["Attack"], "effects": [text]}
        for name, text in (("More", "more Damage"), ("Speed", "more Speed"), ("Freeze", "Freeze"), ("Move", "usable after you have moved"))
    ),
]
MORE = {"More": 1.3, "Speed": 1.2, "Move": 2.0}
BASE = {"Lightning Arrow": 1000, "Freezing Salvo": 500, "Magnetic Salvo": 100}

BUILD = """<PathOfBuilding2><Build mainSocketGroup="1"/><Skills activeSkillSet="2">
<SkillSet id="1"><Skill enabled="true"><Gem nameSpec="Unused" level="1"/></Skill></SkillSet>
<SkillSet id="2">
<Skill enabled="true" set1="true" set2="false" set3="true"><Gem gemId="G/Arrow" nameSpec="Lightning Arrow" level="13"/><Gem gemId="S/More" nameSpec="More" level="1"/></Skill>
<Skill enabled="true" set1="false" set2="true" set3="true"><Gem gemId="G/Freezing" nameSpec="Freezing Salvo" level="12"/><Gem gemId="S/Freeze" nameSpec="Freeze" level="1"/><Gem gemId="S/Speed" nameSpec="Speed" level="1"/></Skill>
</SkillSet></Skills></PathOfBuilding2>"""


class FakePob:
    """Reads the skills from the XML it is given; the Voltaic Mark raises the main skill's damage."""

    def _groups(self, xml):
        root = ET.fromstring(xml)
        return [s for s in root.iter("SkillSet") if s.get("id") == "2"][0].findall("Skill")

    def _stats(self, names, part="1", marked=False):
        dps = BASE.get(names[0], 0) * (2 if part == "2" else 1) * (1.1 if marked and names[0] == "Lightning Arrow" else 1)
        for name in names[1:]:
            dps *= MORE.get(name, 1)
        return {"CombinedDPS": dps, "AverageDamage": dps, "Speed": 1.0, "Dex": 50, "ReqDex": 80} if dps else {}

    def skill_details(self, xml):
        groups = self._groups(xml)
        marked = "Voltaic Mark" in xml
        out = []
        for index, group in enumerate(groups, 1):
            gems = group.findall("Gem")
            part = next((s.get("index") for s in group.iter("StatSetIndex")), "1")
            names = [g.get("nameSpec") for g in gems]
            out.append({
                "index": index, "main": index == 1, "enabled": True, "stats": self._stats(names, part, marked),
                "gems": [{"name": n, "support": i > 0, "enabled": True, "level": int(gems[i].get("level"))} for i, n in enumerate(names)],
            })
        return out

    def try_supports(self, xml, group, variants, _budget):
        element = self._groups(xml)[group - 1]
        names = [g.get("nameSpec") for g in element.findall("Gem")]
        part = next((s.get("index") for s in element.iter("StatSetIndex")), "1")
        return {
            "base": self._stats(names, part),
            "results": [self._stats([*names, *(c["gem"].removeprefix("S/") for c in v)], part) for v in variants],
        }


@pytest.fixture(autouse=True)
def _gems(monkeypatch):
    monkeypatch.setattr(skill_trial, "load_gems", lambda: GEMS)


def test_a_skill_that_is_not_in_the_build_gets_numbers_for_each_part_with_its_best_supports():
    out = skill_trial.try_skill(BUILD, FakePob(), "magnetic salvo", "Freezing Salvo")
    assert out["ok"] and out["in_build"] is False and out["level"] == 12 and out["support_sockets"] == 2
    assert [g["name"] for g in out["with_best_supports"]["supports"]] == ["More", "Speed"]
    assert [(p["part"], p["dps"]) for p in out["with_best_supports"]["parts"]] == [("Impact", 156), ("Explosion", 312)]
    assert [g["name"] for g in out["only_under_a_condition"]] == ["Move"]
    assert out["instead_of"]["skill"] == "Freezing Salvo" and out["instead_of"]["dps"] == 600
    same = out["with_the_replaced_skills_supports"]
    assert (same["part"], same["supports"], same["dps"]) == ("Explosion", ["Freeze", "Speed"], 240)
    assert out["missing_attributes"] == {"dexterity": {"needed": 80, "has": 50}}
    assert out["effect_on_main_skill"]["dps_percent"] == 0


def test_a_skill_without_damage_is_judged_by_what_it_does_to_the_main_skill():
    out = skill_trial.try_skill(BUILD, FakePob(), "Voltaic Mark")
    assert "no_damage" in out and "with_best_supports" not in out and "instead_of" not in out
    assert out["effect_on_main_skill"]["dps_percent"] == 10.0


def test_the_copy_replaces_or_adds_only_in_the_active_skill_set():
    gem = GEMS[2]
    replaced = ET.fromstring(skill_trial.build_with_skill(BUILD, gem, 12, [GEMS[5]], part=2, replace_index=2))
    one, two = replaced.find("Skills").findall("SkillSet")
    assert len(one.findall("Skill")) == 1 and len(two.findall("Skill")) == 2
    group = two.findall("Skill")[1]
    assert [g.get("nameSpec") for g in group.findall("Gem")] == ["Magnetic Salvo", "More"] and group.get("set1") == "false"
    assert group.find("Gem/StatSetIndex").attrib == {"grantedEffect": "MagneticPlayer", "index": "2"}
    added = ET.fromstring(skill_trial.build_with_skill(BUILD, gem, 12, like_index=1)).find("Skills").findall("SkillSet")[1]
    assert len(added.findall("Skill")) == 3 and added.findall("Skill")[2].get("set2") == "false"


def test_unknown_names_are_reported_with_what_there_is():
    assert skill_trial.try_skill(BUILD, FakePob(), "Salvo")["similar"] == ["Freezing Salvo", "Magnetic Salvo"]
    assert skill_trial.try_skill(BUILD, FakePob(), "Hidden Slam")["error"] == "unknown_skill"
    assert skill_trial.try_skill(BUILD, FakePob(), "Magnetic Salvo", "Fireball")["skills"] == ["Lightning Arrow", "Freezing Salvo"]


def test_support_gems_falls_back_to_a_trial_for_a_skill_the_build_lacks(monkeypatch, capsys):
    monkeypatch.setattr(poe2_tool, "stored_build_xml", lambda _id: BUILD)
    monkeypatch.setattr(poe2_tool, "support_advice", lambda *_: {"ok": False, "error": "unknown_skill"})
    monkeypatch.setattr(poe2_tool, "try_skill", lambda xml, _engine, skill, max_tier=None: {"ok": True, "skill": skill, "same": xml == BUILD})
    monkeypatch.setattr("sys.argv", ["poe2_tool.py", "support-gems", "--id", "x", "--skill", "Magnetic Salvo"])
    poe2_tool.main()
    assert json.loads(capsys.readouterr().out) == {"ok": True, "skill": "Magnetic Salvo", "same": True}


class SpiritPob(FakePob):
    """Answers like PoB2 for each kind of Spirit skill; the build has 40 Spirit left."""

    base = {"CombinedDPS": 1000, "TotalEHP": 500, "SpiritUnreserved": 40}
    answers = {
        "Frenzy": {"modelled": True, "labels": ["Frenzy Charges at maximum (3)"], "active": {"CombinedDPS": 1750},
                   "active_one_charge": {"CombinedDPS": 1250}},
        "Regulation": {"modelled": True, "needs": ["Frenzy Charges at maximum (3)"], "active": {"CombinedDPS": 1925}, "active_base": {"CombinedDPS": 1750}},
        "Banner": {"modelled": True, "labels": ["Is Banner Planted"], "active": {"TotalEHP": 550, "Evasion": 90}},
        "Ghost": {"modelled": False},
        "Alchemist": {"modelled": True},
        "Shield": {"modelled": False, "disabled": True},
        "Dear": {"modelled": True, "stats": {"SpiritUnreserved": -20}},
        "Broken": None,
    }

    def try_buffs(self, _xml, gems, _budget, without=None):
        self.without = without
        results = []
        for gem in gems:
            answer = self.answers[gem["id"]]
            if answer is None:
                results.append(None)
                continue
            full = {k: ({**self.base, "SpiritUnreserved": 10, **v} if k.startswith(("active", "stats")) else v) for k, v in answer.items()}
            results.append({"stats": {**self.base, "SpiritUnreserved": 10}, **full})
        return {"base": self.base, "results": results}


@pytest.fixture
def spirit_gems(monkeypatch):
    spirit = [{"id": n, "name": n, "types": SPIRIT, "max_level": 20, "effects": ["Reservation: 30 Spirit", f"does {n}"]} for n in SpiritPob.answers]
    monkeypatch.setattr(skill_trial, "load_gems", lambda: [*GEMS, *spirit])


def test_free_spirit_is_spent_by_what_each_skill_gives_while_it_is_active(spirit_gems):
    out = skill_trial.spirit_skills(BUILD, SpiritPob())
    assert out["free_spirit"] == 40
    frenzy, regulation = out["raise_damage"]
    assert frenzy["skill"] == "Frenzy" and frenzy["spirit"] == 30 and frenzy["now"]["dps_percent"] == 0
    assert frenzy["while_active"]["dps_percent"] == 75.0 and frenzy["with_one_charge"]["dps_percent"] == 25.0
    # The charges come from elsewhere, so what they give by themselves is not this skill's gain
    assert regulation["while_active"]["dps_percent"] == 10.0 and regulation["needs"] == ["Frenzy Charges at maximum (3)"]
    assert [r["skill"] for r in out["raise_defences"]] == ["Banner"]
    assert out["raise_defences"][0]["while_active"]["changes"] == {"evasion": [0, 90]}
    assert out["not_calculated"] == [{"skill": "Ghost", "effects": "does Ghost"}]
    assert [r["skill"] for r in out["no_change_in_pob"]] == ["Alchemist"]
    assert out["need_another_weapon"] == ["Shield"] and out["need_more_spirit"] == ["Dear (30)"] and out["failed"] == ["Broken"]


def test_a_buff_on_trial_is_measured_while_it_is_active(spirit_gems):
    engine = SpiritPob()
    out = skill_trial.try_skill(BUILD, engine, "Frenzy", "Freezing Salvo")
    assert out["as_a_buff"]["with_one_charge"]["dps_percent"] == 25.0 and engine.without == 2
    assert skill_trial.try_skill(BUILD, engine, "Ghost")["as_a_buff"]["not_calculated"] is True


def test_the_chat_never_sends_the_player_to_the_config_for_a_buff():
    assert "NEVER say that a buff cannot be measured" in BASE_SYSTEM_PROMPT
    command = {"command": "python scripts/poe2_tool.py spirit-skills --id x"}
    assert _describe_agy_tool("run_command", command) == "Trying the skill in Path of Building 2..."


def test_the_chat_must_calculate_a_skill_before_it_calls_it_incalculable():
    assert "NEVER say that such a skill cannot be calculated" in BASE_SYSTEM_PROMPT
    assert "never say PoB2 does not calculate it" in BASE_SYSTEM_PROMPT
    command = {"command": "python scripts/poe2_tool.py try-skill --id x --skill y"}
    assert _describe_agy_tool("run_command", command) == "Trying the skill in Path of Building 2..."


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_calculates_a_skill_the_build_does_not_have(monkeypatch):
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
        '<Build level="50" className="Sorceress" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/><Items/>'
        '<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">'
        '<Gem enabled="true" level="10" quality="0" nameSpec="Spark"/></Skill></SkillSet></Skills><Tree/><Config/></PathOfBuilding2>'
    )
    engine = PobEngine()
    try:
        gems = engine.all_gems()
        monkeypatch.setattr(skill_trial, "load_gems", lambda: gems)
        out = skill_trial.try_skill(xml, engine, "Ice Nova", "Spark", max_tier=1)
        assert out["ok"] and out["level"] == 10 and out["instead_of"]["dps"] > 0
        assert max(p["dps"] for p in out["with_best_supports"]["parts"]) > 0 and out["with_best_supports"]["supports"]
        assert next(g for g in gems if g["name"] == "Magnetic Salvo")["parts"] == ["Impact", "Explosion"]
    finally:
        engine.shutdown()


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_switches_on_what_a_spirit_skill_brings():
    gem = '<Gem enabled="true" enableGlobal1="true" enableGlobal2="true" level="10" quality="0" nameSpec="{}"/>'
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
        '<Build level="90" className="Ranger" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/>'
        '<Items activeItemSet="1"><Item id="1">\nRarity: NORMAL\nCrude Bow\n</Item>'
        '<ItemSet id="1"><Slot name="Weapon 1" itemId="1"/></ItemSet></Items><Skills activeSkillSet="1"><SkillSet id="1">'
        f'<Skill enabled="true" mainActiveSkill="1">{gem.format("Lightning Arrow")}</Skill>'
        f'<Skill enabled="true" mainActiveSkill="1">{gem.format("Barrage")}</Skill></SkillSet></Skills><Tree/><Config/></PathOfBuilding2>'
    )
    engine = PobEngine()
    try:
        by_name = {g["name"]: g for g in engine.all_gems()}
        names = ["Combat Frenzy", "War Banner", "Charge Regulation", "Attrition", "Wind Dancer", "Ghost Dance"]
        first = engine.skill_details(xml)
        out = engine.try_buffs(xml, [{"id": by_name[n]["id"], "level": 10} for n in names], 30)
        dps = out["base"]["CombinedDPS"]
        frenzy, banner, regulation, attrition, dancer, ghost = out["results"]
        assert dps > 0 and frenzy["stats"]["CombinedDPS"] == dps
        assert dps < frenzy["active_one_charge"]["CombinedDPS"] < frenzy["active"]["CombinedDPS"]
        assert banner["active"]["CombinedDPS"] > dps and banner["labels"] == ["Is Banner Planted"]
        # 1% more for every 2 of the 30 seconds
        assert attrition["active"]["CombinedDPS"] / attrition["active_base"]["CombinedDPS"] == pytest.approx(1.15, abs=0.01)
        assert any("up to 49%" in line for line in attrition["effects"])
        assert regulation["needs"] and regulation["active"]["CombinedDPS"] > regulation["active_base"]["CombinedDPS"] > dps
        assert dancer["active"]["Evasion"] > out["base"]["Evasion"]
        assert ghost["modelled"] is False and "active" not in ghost
        # Nothing stays switched on in the loaded build
        assert engine.skill_details(xml) == first
    finally:
        engine.shutdown()


def _frenzy_row(with_barrage_off_gain, xml='<Gem enabled="true" skillId="BarragePlayer"/>', effects="Gain a Frenzy Charge when you Freeze, no more than once every 5 seconds"):
    asked = []

    class Pob:
        def try_buffs(self, build_xml, _gems, _budget, without=None):
            asked.append(build_xml)
            return {"base": {"CombinedDPS": 1000}, "results": [{"active_one_charge": {"CombinedDPS": 1000 * (1 + with_barrage_off_gain)}}]}

    base = {"CombinedDPS": 2000, "Speed": 2.0}
    result = {"stats": base, "active": {"CombinedDPS": 3500}, "active_one_charge": {"CombinedDPS": 2500}}
    row = {"effects": effects, "while_active": {"dps_percent": 75.0}, "with_one_charge": {"dps_percent": 25.0}, "now": {"dps_percent": 0}}
    skill_trial._average_through_barrage(row, {"id": "Frenzy"}, 10, result, base, xml, Pob())
    return row, asked


def test_charges_that_only_feed_barrage_are_averaged_over_the_fight():
    row, asked = _frenzy_row(0)
    # One charge = one more repeat of one shot: 500 DPS / 2 shots = 250 damage every 5 seconds, on 1000 DPS
    assert row["average_over_a_fight"]["dps_percent_at_most"] == 5.0
    assert row["on_a_single_barrage_shot"] == {"one_charge_percent": 25.0, "all_charges_percent": 75.0}
    assert "while_active" not in row and skill_trial._gain(row, "dps_percent") == 5.0
    assert asked == ['<Gem enabled="false" skillId="BarragePlayer"/>']


def test_charges_with_a_worth_of_their_own_keep_pob2s_numbers():
    for row, _ in (_frenzy_row(0.04), _frenzy_row(0, xml="<x/>"), _frenzy_row(0, effects="Gain a Frenzy Charge on Kill")):
        assert "average_over_a_fight" not in row and row["while_active"]["dps_percent"] == 75.0
