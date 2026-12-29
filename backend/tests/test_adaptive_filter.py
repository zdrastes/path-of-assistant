import hashlib

import pytest

from app import loot, neversink, poe2brain


@pytest.fixture
def assets(tmp_path, monkeypatch):
    bases = ("Armour", "Bow", "Ring", "Helm", "Gloves", "Shoes", "Staff")
    monkeypatch.setattr(poe2brain, "bases", lambda: dict.fromkeys(bases))
    monkeypatch.setattr(poe2brain, "DATA", tmp_path)
    monkeypatch.setattr(loot, "game_folder", lambda: tmp_path)
    monkeypatch.setattr(loot, "last_error", None)
    monkeypatch.setattr(loot.market_journal, "profitable_bases", lambda league, now: ["Gloves"])
    files = {}
    for name in neversink.LEVELS:
        path = tmp_path / (name + ".filter")
        path.write_bytes(b"\xef\xbb\xbf# " + name.encode())
        files[name] = path, hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(neversink, "source", files.__getitem__)
    return tmp_path / loot.FILTER_NAME


def appraisal(base="Staff", at=50000, chance="medium", league="A", amount=1):
    return dict(base=base, at=at, sale=dict(decision="list",
        market=dict(league=league, plans=dict(market=dict(amount=amount, currency="exalted")),
                    reliability=dict(low_confidence=False, partial=False, mixed_currency=False)),
        outlook=dict(group=["Staves","Rare","",False], sample=7, rates=dict(exalted=1, regal=.8),
                     tiers=dict(market=dict(chance=chance)))))


def test_all_signals_and_first_matching_border(assets):
    gear = dict(level=65, variants=[dict(items=[dict(base_type="Armour")])])
    guide = dict(stages=[dict(slots=dict(slot=[
        dict(base="Bow", levels=[50,80]), dict(base="Staff",levels=[70,80]), dict(base="Ring",unique="X")]))])
    data = dict(sales={i:dict(base=base, league="A", sold=49000, elapsed=duration)
                       for i,(base,duration) in enumerate([("Shoes", None), ("Shoes", 90000),
                                                         ("Ring", 100), ("Ring", 86400)])})
    groups = loot.highlights(gear, guide, data, [appraisal(), appraisal("Helm",chance="high")], "A", 50000)
    assert groups == dict(guide=["Bow"], hero=["Armour"], liquid=["Helm","Ring"], sold=["Shoes","Ring"],
                          craft=["Gloves"], market=["Staff","Helm"])
    payload = loot.render_filter(groups, "Soft", 65)
    assert all(f"Show # {k}".encode() in payload for k in loot.COLORS)
    assert b"ItemLevel >= 57" in payload and payload.count(b'"Ring"') == 1
    assert b"ItemLevel >= 82" in loot.render_filter(groups, "Soft", 100)
    assert payload.endswith(b"# Soft")


def test_ignore_stale_unknown_or_unsafe_signals(assets):
    entries = [appraisal("Ring",at=46399), appraisal("Staff",chance="low"), appraisal("Bow",league="B"),
               appraisal("Armour",amount=.6), appraisal("Helm"), appraisal("Shoes"), appraisal("Gloves")]
    entries[4]["sale"]["market"]["reliability"]["partial"] = True
    entries[5]["sale"]["outlook"]["group"][1] = "Unique"
    entries[6]["sale"]["outlook"]["rates"] = {}
    groups = loot.highlights({}, None, {}, entries, "A", 50000)
    assert groups["market"] == groups["liquid"] == []
    old = appraisal("Ring",at=49999,chance="high")
    new = appraisal("Ring",chance="low")
    assert not loot.highlights({}, None, {}, [old,new], "A", 50000)["market"]


def test_seven_sources_and_settings(assets):
    assert len(set(neversink.LEVELS)) == 7
    groups = {"hero":["Bow"]}

    def dashboard():
        return dict(brain=42, level=70, groups=groups, **loot.status())

    loot.update(lambda: pytest.fail("disabled"), background=True)
    for name in neversink.LEVELS:
        view = loot.update(dashboard, (name, True))
        assert view["automatic"] and view["strictness"] == name
        assert assets.read_bytes().endswith(name.encode())
        assert not assets.read_bytes().count(b"\xef\xbb\xbf")
    stamp = assets.stat().st_mtime_ns
    loot.update(dashboard, background=True)
    assert stamp == assets.stat().st_mtime_ns
    groups["hero"] = ["Staff"]
    loot.update(dashboard, background=True)
    assert b'"Staff"' in assets.read_bytes()
    assert b'"Bow"' in (assets.parent/"previous-adaptive.filter").read_bytes()
    with pytest.raises(ValueError):
        loot.update(dashboard, ("../invalid",True))
    source = neversink.source("Soft")[0]
    source.write_bytes(b"Hide")
    with pytest.raises(ValueError):
        loot.update(dashboard, ("Soft",True))
    assert loot.settings() == (neversink.LEVELS[-1], True)
    assets.write_bytes(b"manual")
    with pytest.raises(FileExistsError):
        loot.update(dashboard, background=True)
    with pytest.raises(FileExistsError):
        loot.update(dashboard, ("Strict",False))
    assert loot.settings() == (neversink.LEVELS[-1], False)
    assert assets.read_bytes() == b"manual"
    assert loot.status()["filter_error"] == "edited"
