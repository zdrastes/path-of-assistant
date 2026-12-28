"""The passive tree and weapon bases follow the installed Path of Building 2."""

import json

import pytest

from app import pob_data
from app.passive_tree import TREE_JSON_PATH, PassiveTreeEngine
from app.weapon_dps import WEAPON_BASES_PATH

BOW = """itemBases["Metadata/New"] = {
\tname = "Patch Bow",
\ttype = "Bow",
\tweapon = { PhysicalMin = 10, PhysicalMax = 20, CritChanceBase = 5, AttackRateBase = 1.2, Range = 120, },
}
"""


def _raw_tree(rename: str = "Patch Notable") -> dict:
    """The shipped tree in PoB2's format, with one node renamed and one added."""
    shipped = json.loads(TREE_JSON_PATH.read_text(encoding="utf-8"))
    nodes = {
        nid: {
            "skill": int(nid), "name": n["name"], "stats": [line for s in n["stats"] for line in s.split("\n")],
            "group": i + 1, "orbit": 0, "connections": [{"id": int(nb)} for nb in n["neighbors"]],
            "isNotable": n["isNotable"], "classesStart": n["classesStart"], "ascendancyName": n["ascendancyName"],
        }
        for i, (nid, n) in enumerate(shipped["nodes"].items())
    }
    groups = {str(n["group"]): {"x": 1.0, "y": 2.0} for n in nodes.values()}
    nodes["9609"]["name"] = rename
    nodes["999999"] = {"skill": 999999, "name": "New Node", "stats": ["+1 to Level of all Tests"], "group": 1,
                       "connections": [{"id": 9609}]}
    classes = [{"name": c["name"], "integerId": c["integerId"], "ascendancies": [{"name": a} for a in c["ascendancies"]]}
               for c in shipped["classes"]]
    return {"classes": classes, "groups": groups, "nodes": nodes}


@pytest.fixture
def install(tmp_path, monkeypatch):
    """A PoB2 install newer than our copies; returns a function that writes its files."""
    monkeypatch.setattr(pob_data, "find_pob2_install", lambda: tmp_path)

    def write(version="99.0.0", tree=None, folder="1_0"):
        (tmp_path / "manifest.xml").write_text(f'<PoBVersion>\n<Version branch="master" number="{version}"/>', "utf-8")
        (tmp_path / "Data" / "Bases").mkdir(parents=True, exist_ok=True)
        (tmp_path / "Data" / "Bases" / "some_new_file.lua").write_text(BOW, "utf-8")
        (tmp_path / "TreeData" / folder).mkdir(parents=True, exist_ok=True)
        text = tree if isinstance(tree, str) else json.dumps(tree or _raw_tree())
        (tmp_path / "TreeData" / folder / "tree.json").write_text(text, "utf-8")
        return tmp_path

    return write


def test_a_newer_pob2_gives_the_tree_and_the_weapons(install):
    install()
    engine = PassiveTreeEngine(data=pob_data.load_tree(TREE_JSON_PATH))
    assert engine.nodes["9609"]["name"] == "Patch Notable"
    assert engine.nodes["999999"]["neighbors"] == ["9609"]
    # A stat of several lines stays one text: the translations need the whole stat
    assert engine.nodes["9609"]["stats"][0].startswith("Traps Triggered by breaking Stealth")
    assert "\nFirst Trap" in engine.nodes["9609"]["stats"][0]
    assert not engine.plan_path("Shadow", ["New Node"])["not_found"]

    bases = pob_data.load_weapon_bases(WEAPON_BASES_PATH)
    assert bases["Patch Bow"]["attacks_per_second"] == 1.2
    assert "Dualstring Bow" in bases


def test_an_older_or_unknown_pob2_is_not_used(install):
    shipped = json.loads(TREE_JSON_PATH.read_text(encoding="utf-8"))
    install(version="0.1.0")
    assert pob_data.load_tree(TREE_JSON_PATH) == shipped
    assert "Patch Bow" not in pob_data.load_weapon_bases(WEAPON_BASES_PATH)
    folder = install()
    (folder / "manifest.xml").unlink()
    assert pob_data.load_tree(TREE_JSON_PATH) == shipped


def test_the_newest_tree_folder_wins(install):
    install(tree=_raw_tree("Old Patch"))
    install(tree=_raw_tree("Next League"), folder="1_10")
    tree = pob_data.load_tree(TREE_JSON_PATH)
    assert (tree["version"], tree["nodes"]["9609"]["name"]) == ("1_10", "Next League")


@pytest.mark.parametrize("broken", ["", "{", '{"nodes": {}}', '{"nodes": {"1": {"name": "x"}}, "classes": 5}'])
def test_a_tree_that_cannot_be_read_falls_back(install, broken):
    install(tree=broken or " ")
    assert pob_data.load_tree(TREE_JSON_PATH) == json.loads(TREE_JSON_PATH.read_text(encoding="utf-8"))


def test_a_tree_without_connections_falls_back(install):
    raw = _raw_tree()
    for node in raw["nodes"].values():
        node["links"] = node.pop("connections")
    install(tree=raw)
    assert "999999" not in pob_data.load_tree(TREE_JSON_PATH)["nodes"]


def test_version_from_the_changelog_of_ports_without_a_manifest(tmp_path):
    (tmp_path / "changelog.txt").write_text("VERSION[0.28.1][2026/12/26]\n\n--- What's New ---\n", "utf-8")
    assert pob_data.pob2_version(tmp_path) == (0, 28, 1)


def test_an_update_of_pob2_is_seen_while_the_app_runs(monkeypatch):
    stamp, loads = ["a"], []
    monkeypatch.setattr(pob_data, "installed_pob2_stamp", lambda: stamp[0])
    data = pob_data.FollowsPob2(lambda: loads.append(1) or len(loads))
    assert (data.get(), data.get()) == (1, 1)
    stamp[0] = "b"
    assert data.get() == 1  # looks again after CHECK_EVERY_S
    monkeypatch.setattr(pob_data, "CHECK_EVERY_S", 0)
    assert (data.get(), data.get()) == (2, 2)
