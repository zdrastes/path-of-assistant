from app import forecast_journal as fj, market_journal


def profile(rolls, mods, runes=()):
    return dict(base="gear", level=65, rarity="rare", corrupted=False, unique="", rolls=rolls,
                groups=dict(explicit=["+23 to Strength", "+55 to maximum Life", *mods],
                            implicit=[], skill=[], rune=list(runes)), runes=len(runes))


def event(p):
    return fj.snapshot("id", 100, 101, p, {"market": {"league": "A", "price": {
        "median": 1, "currency": "exalted"}}}, {})


def test_weapon_projection_keeps_nonphysical_damage_and_identity():
    mods = ["Adds 12 to 38 Physical Damage", "12% increased Attack Speed"]
    a = profile(dict(pDPS=200, eDPS=50, DPS=250, attacks_per_second=1.5), mods)
    b = profile(dict(pDPS=240, eDPS=50, DPS=290), mods)
    entry = event(a)
    offer = dict(profile=b, league="A", indexed=130, seen=150, amount=1, currency="exalted")
    assert fj._matches(entry, b)
    for change in (dict(level=64), dict(rolls=dict(b["rolls"], DPS=292)),
                   dict(rolls=dict(b["rolls"], attacks_per_second=1.7)), dict(corrupted=True)):
        assert not fj._matches(entry, dict(b, **change))
    assert [r for _, r in fj.links([entry], [offer, offer])] == ["ambiguous"] * 2
    assert next(fj.links([entry], [dict(offer, indexed=101)]))[0] is None
    report = market_journal.summary("A", [], [entry], {}, [], 1, 200, offers=[offer], snapshot_at=150)
    assert report["quality"]["listed_matches"] == 1
    assert report["quality"]["total"] == 0
    sale = dict(offer, sold=175, elapsed=45)
    assert next(fj.links([entry], [sale])) == (entry, "linked")


def test_defence_projection_preserves_real_runes_and_affixes():
    a = profile(dict(armour=589, evasion_rating=512, sockets=1),
                ["+118 to Armour", "+32 to Armour"], ["+10% to Cold Resistance"])
    b = profile(dict(armour=707, evasion_rating=615, sockets=1),
                ["+150 to Armour"], ["+10% to Cold Resistance", "Связаны: +40 к максимуму маны"])
    entry = event(a)
    assert fj._matches(entry, b)
    assert not fj._matches(entry, dict(b, rolls=dict(b["rolls"], sockets=2)))
    assert not fj._matches(entry, dict(b, rolls=dict(b["rolls"], armour=705)))
    b["groups"]["rune"][0] = "+11% to Cold Resistance"
    assert not fj._matches(entry, b)


def test_legacy_resemblance_is_not_a_published_forecast():
    old = dict(at=100, roll_base="Gear", roll_key=dict(life=40, cold=10),
               sale=dict(market=dict(league="A", price=dict(median=1))))
    sale = dict(league="A", sold=150, profile=dict(base="gear", rolls=dict(old["roll_key"], sockets=1)))
    assert fj.legacy_candidates([old], [sale], "A", 0, 200) == 1
    for other in (dict(old, at=151), dict(old, journal_id="id"), dict(old, roll_key={"life": 40})):
        assert not fj.legacy_candidates([other], [sale], "A", 0, 200)
    assert not fj.legacy_candidates([old], [sale, sale], "A", 0, 200)
    assert next(fj.links([old], [sale])) == (None, "no_start")
