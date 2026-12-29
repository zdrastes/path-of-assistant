import hashlib
import sqlite3

import pytest
from app import craft_cache, craft_odds, loot, market_journal, poe2brain


def test_personal_filter_uses_exact_bases_and_preserves_manual_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(loot, "game_folder", lambda: tmp_path)
    monkeypatch.setattr(poe2brain, "DATA", tmp_path)
    monkeypatch.setattr(craft_cache,"_path",lambda: tmp_path/"samples.db")
    monkeypatch.setattr(poe2brain, "bases", lambda: {"A Ring":1, "B Ring":1,"C Ring":1})
    source = tmp_path / "source.filter"
    raw = b"Show\n    Rarity Unique\n"
    source.write_bytes(raw)
    monkeypatch.setattr(poe2brain, "FILTER", source)
    monkeypatch.setattr(poe2brain, "FILTER_SHA", hashlib.sha256(raw).hexdigest())
    hero = dict(variants=[dict(items=[dict(base_type="A Ring"),dict(base_type='X"\nHide')])])
    data = dict(sales={str(i):dict(league="A",sold=99,name="Fine B Ring",visible=True) for i in range(2)})
    history = [dict(at=90,base="C Ring",sale=dict(market=dict(league="B"),margin=2))]
    groups = loot.highlights(hero,None,data,history,"A",100)
    assert groups == dict(hero=["A Ring"],sold=["B Ring"],craft=[],liquid=[],market=[],guide=[])
    loot.save_filter(groups)
    target = tmp_path/loot.FILTER_NAME
    assert target.read_bytes().endswith(raw) and b"Hide" not in target.read_bytes()
    target.write_bytes(b"manual")
    with pytest.raises(FileExistsError):
        loot.save_filter(groups)
    assert target.read_bytes() == b"manual"
    with pytest.raises(ValueError):
        loot.render_filter(dict(groups,hero=['Bad"\nHide']))


def test_margin_highlight_only_for_recent_positive_routes(monkeypatch,tmp_path):
    import time
    monkeypatch.setattr(craft_cache,"_path",lambda: tmp_path/"samples.db")
    card = dict(source=dict(base="Ring"),league="A",action="craft",price="2 regal",routes=[dict(ev=1)])
    market_journal.remember_margin(dict(card,saved_age=65))
    assert market_journal.profitable_bases("A",time.time()) == []
    market_journal.remember_margin(card)
    assert market_journal.profitable_bases("A",time.time()) == ["Ring"]
    assert market_journal.profitable_bases("B",time.time()) == []
    assert market_journal.profitable_bases("A",time.time()+22000) == []


def test_legacy_offers_do_not_mix_leagues_or_expose_account():
    row = dict(base="Ring",name="A",indexed=1,seen=10,league="A",amount=1,currency="regal",private="private")
    data = dict(league="A",link="secret",offers={"one":row,"two":dict(row,seen=11,league="B"),"old":dict(seen=2)})
    view = loot.listings(data,5000)
    assert view["stale"] and len(view["items"]) == 1
    assert "private" not in str(view) and "secret" not in str(view)


def test_poe2brain_uses_matching_mod_ids_only(monkeypatch,tmp_path):
    path = tmp_path/"brain.sqlite"
    monkeypatch.setattr(poe2brain, "DATABASE", path)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE base_items(name,poe2db_slug,tags_json,is_live_poe2,item_class)")
        db.execute("INSERT INTO base_items VALUES('Demo Ring','Rings','[]',1,'Ring')")
        db.execute("CREATE TABLE mod_tiers(base_group_slug,source_pool,mod_id,family_id,affix_side,"
                   "affix_name,required_level,weight,weight_confidence,spawn_weights_json,currency_name)")
        for ident, quality in (("Life","measured"),("Missing","equal_unmeasured")):
            db.execute("INSERT INTO mod_tiers VALUES('Rings','normal',?,'Life','prefix','Fine',7,800,?,'[]',null)",
                       (ident,quality))
    poe2brain.bases.cache_clear()
    poe2brain.catalogue.cache_clear()
    try:
        mod = dict(id="Life",group="Life",affix="Fine",type="Prefix",level=7,lines=["+10 to maximum Life"])
        weights,_ = poe2brain.catalogue("Demo Ring")
        assert "Missing" not in weights and not poe2brain.match(dict(mod,level=9),weights)
        monkeypatch.setattr(craft_odds,"_supplement",lambda: ({},{}))
        monkeypatch.setattr(craft_odds,"_tables",lambda: ({},[]))
        pool = craft_odds.craft_pool(dict(base_name="Demo Ring",mods=[mod]),dict(item_level=20))
        assert pool.brain_used == 1 and pool.rolls[0][2] == 800
        assert not craft_odds.craft_pool(dict(base_name="Demo Ring",mods=[dict(mod,group="Other")]),dict(item_level=20))
    finally:
        poe2brain.bases.cache_clear()
        poe2brain.catalogue.cache_clear()
