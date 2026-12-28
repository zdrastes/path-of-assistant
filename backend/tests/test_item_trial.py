"""Items known only as text or a picture, and worn items after a craft, measured in PoB2."""

from app import agent, item_trial

XML = """<PathOfBuilding2><Items activeItemSet="2">
<Item id="1">
Rarity: RARE
Behemoth Noose
Pearlescent Amulet
Item Level: 46
Implicits: 1
{tags:fire}+9% to all Elemental Resistances
{tags:life}{prefix}+22 to maximum Life
37% increased Mana Regeneration Rate
</Item>
<Item id="2">
Rarity: MAGIC
Hale Iron Ring of Fire
Implicits: 0
+10 to maximum Life
</Item>
<ItemSet id="1"><Slot name="Amulet" itemId="2"/></ItemSet>
<ItemSet id="2"><Slot name="Amulet" itemId="1"/><Slot name="Ring 1" itemId="2"/><Slot name="Ring 2" itemId="0"/></ItemSet>
</Items></PathOfBuilding2>"""


class Engine:
    def __init__(self, dps=1010, ehp=1074, slots=("Amulet",), unsupported=()):
        self.after = {"CombinedDPS": dps, "TotalEHP": ehp, "Life": 590, "ManaRegen": 4.0}
        self.slots, self.unsupported, self.text = slots, list(unsupported), None

    def compare_item(self, _xml, text):
        self.text = text
        return {
            "ok": True, "dps_stat": "CombinedDPS", "base": {"CombinedDPS": 1000, "TotalEHP": 1000, "Life": 500, "ManaRegen": 10.0},
            "unsupported": self.unsupported, "slots": [{"slot": s, "equipped": "Old", "stats": self.after} for s in self.slots],
        }


def test_an_item_from_text_is_measured_and_gets_a_verdict():
    engine = Engine(unsupported=["Bananas are louder"])
    out = item_trial.try_item(XML, engine, "Lapis Amulet", ["+134 to maximum Life", "Bananas are louder"])
    assert engine.text == "Rarity: RARE\nTried Item\nLapis Amulet\nImplicits: 0\n+134 to maximum Life\nBananas are louder"
    row = out["results"][0]
    assert (row["verdict"], row["dps_pct"], row["ehp_pct"]) == ("better", 1.0, 7.4)
    assert row["changes"] == {"life": 90, "mana_regen": -6.0} and out["not_calculated"] == ["Bananas are louder"]


def test_a_craft_changes_only_the_named_mods_of_the_worn_item():
    engine = Engine()
    out = item_trial.try_item(XML, engine, change="amulet", mods=["+2 to Level of all Projectile Skills"], remove=["to maximum life", "no such mod"])
    lines = engine.text.splitlines()
    assert "Implicits: 1" in lines and "{tags:fire}+9% to all Elemental Resistances" in lines and lines[-1] == "+2 to Level of all Projectile Skills"
    assert not any("+22 to maximum Life" in line for line in lines) and "37% increased Mana Regeneration Rate" in lines
    assert out["removed"] == ["to maximum life"] and out["not_found_to_remove"] == ["no such mod"]


def test_removing_an_implicit_keeps_the_count_right():
    engine = Engine()
    item_trial.try_item(XML, engine, change="Amulet", remove=["all Elemental Resistances"])
    assert "Implicits: 0" in engine.text


def test_an_unknown_base_is_taken_from_the_worn_item():
    engine = Engine(slots=("Ring 1", "Ring 2"))
    out = item_trial.try_item(XML, engine, slot="Ring 1", mods=["+80 to maximum Life"])
    assert engine.text.startswith("Rarity: MAGIC\nHale Iron Ring of Fire\n") and "base_note" in out
    assert [r["slot"] for r in out["results"]] == ["Ring 1"]


def test_what_is_missing_is_said():
    assert item_trial.try_item(XML, Engine(), "Lapis Amulet")["error"] == "no_mods"
    assert item_trial.try_item(XML, Engine(), mods=["+1 to X"])["error"] == "no_base"
    assert item_trial.try_item(XML, Engine(), change="Belt", mods=["+1 to X"])["error"] == "unknown_slot"

    class Broken:
        def compare_item(self, *_):
            return None

    assert "judge the item yourself" in item_trial.try_item(XML, Broken(), "Nope", ["+1 to X"])["message"]


def test_verdicts():
    assert item_trial._verdict(5, -10) == "more damage, less survival" and item_trial._verdict(-5, 10) == "more survival, less damage"
    assert item_trial._verdict(-5, 0) == "worse" and item_trial._verdict(0.1, 0.2) == "no measurable difference"


def test_the_chat_must_decide_instead_of_refusing():
    prompt = agent.BASE_SYSTEM_PROMPT
    assert "try-item --id" in prompt and "Always end in a decision" in prompt
    assert "name the differing stats without a verdict" not in prompt and "NEVER recommend a support for damage from its text" not in prompt
    assert agent._describe_agy_tool("run_command", {"command": "poe2_tool.py try-item --id x"}) == "Equipping the item in your PoB2 build..."


def test_an_item_that_breaks_a_requirement_says_so():
    engine = Engine()
    engine.after |= {"Dex": 80, "ReqDex": 92, "Int": 40, "ReqInt": 56}
    result = engine.compare_item(XML, "x")
    result["base"] |= {"Dex": 93, "ReqDex": 92, "Int": 40, "ReqInt": 56}
    engine.compare_item = lambda _xml, _text: result
    row = item_trial.try_item(XML, engine, "Lapis Amulet", ["+134 to maximum Life"])["results"][0]
    # Int was short before the swap too: not this item's doing
    assert row["attributes_short"] == {"Dex": {"has": 80, "needed": 92}} and row["changes"]["dexterity"] == -13
    assert row["verdict"] == "better, but it breaks an attribute requirement"
    from app.item_compare import _attribute_warnings

    assert _attribute_warnings(row["attributes_short"]) == [
        "Not enough Dexterity for your gear and gems after this swap: 80 of 92 (PoB2)."
    ]
