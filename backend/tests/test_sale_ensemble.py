import math

from app import receipt_model as rm, sale_ensemble as se
from app.item_equipment import equipment_search

RING = dict(base="iron ring", rarity="rare", corrupted=False, unique="",
            rolls={"+# to maximum life":95,"+#% to cold resistance":30})


def test_implicit_curse_uses_numeric_singular():
    spec = equipment_search({"category":"Quarterstaves","min_dps":291}, {},
                            dict(item_class="Quarterstaves",rarity="Rare",implicits=["You can apply an additional Curse"]))
    assert spec["required_stats"] == ["You can apply 1 additional Curses (implicit)"]
    assert spec["min_dps"] == 291


def test_prequential_no_peeking_even_at_shared_timestamps():
    rows = [(i,{},0) for i in range(32)]
    folds = list(rm.folds(rows))
    assert sum(len(test) for _,test in folds)==20
    rows[13] = rows[12]
    assert all(max(x[0] for x in train)<min(x[0] for x in test) for train,test in rm.folds(rows))
    assert not list(rm.folds([rows[0]]*20))


def test_snapshot_is_anchored_before_listing():
    offer = dict(profile=RING,league="L",indexed=2000,amount=150,currency="exalted")
    market=dict(league="L",price=dict(median=10,currency="exalted",listings=8),
                plans={"market":dict(amount=9,currency="exalted")})
    item = dict(at=1800,roll_base="Iron Ring",roll_key=RING["rolls"],sale=dict(market=market))
    assert se.from_history(offer,[item])["ex"]==10
    assert se.from_history(offer,[item])["suggested"]["amount"]==9
    for bad in [dict(item, at=2001),dict(item,roll_key={}),dict(item,roll_base="Iron Amulet"),
                dict(item,sale=dict(market=dict(market,league="Other"))),dict(item,sale=dict(market=dict(market,broad=True)))]:
        assert se.from_history(offer,[bad]) is None


def test_segments_and_directional_guard():
    assert se.segment(RING)!=se.segment(dict(RING,rarity="normal"))
    assert se.segment(RING)!=se.segment(dict(RING,base="heavy belt"))
    assert se.segment(RING)==se.segment(dict(RING,base="gold ring"))
    assert se.weight([.1]*8,[.4]*8)>0
    assert se.weight([.1]*7+[5],[.4]*8)==0
    assert se.weight([.1]*2,[.4]*2)==0


def test_pretrained_source_cannot_include_future():
    data={("Rings","rare"):[(10,"iron ring",RING["rolls"],1),(99,"iron ring",RING["rolls"],70)]}
    rows=se.corpus(data)
    assert len(rows)==2
    assert all(at<50 for at,_,_ in se.before(rows,50))
    assert len(se.before(rows,50))==1


def test_relative_price_target_requires_prior_market():
    sale=dict(at=3000,listed=2000,sale_ex=3,profile=RING,sold=True,league="L",outcome=True,
              anchor={"ex":6,"at":1800})
    x=se.relative_rows([sale,dict(sale,anchor={"ex":10,"at":3001}),dict(sale,listed=None)])
    assert len(x)==1 and x[0][-1]==math.log(.5)
    assert "ask" not in x[0][1]


def test_frozen_market_timestamp_and_special_bases():
    history = [dict(at=5,observed_at=12,roll_base="Iron Ring",roll_key=RING["rolls"],sale=dict(
        market=dict(league="L",price=dict(median=10,currency="exalted",listings=8),
                    plans={"market":dict(amount=9,currency="exalted")})))]
    assert se.from_history(dict(profile=RING,league="L",indexed=10),history) is None
    normal = dict(RING,rolls={},rarity="normal",level=62)
    sample = [{"item_level":64,"ex":1}]*4+[{"item_level":90,"ex":100}]*6
    assert se.normal_price(normal,sample)==1
    assert se.normal_price(dict(normal,level=80),sample) is None
    assert se.normal_price(dict(normal,rolls={"sockets":1}),sample) is None


def test_feature_pairs_and_level():
    values = rm.features(dict(RING,level=65,runes=1))
    assert values["ilvl"]==65 and values["rune_lines"]==1
    assert values["modifiable"]==1 and values["life_res"]>0
    assert rm.features(dict(RING,corrupted=True))["modifiable"]==0


def test_expert_is_scoped_and_market_keeps_majority(monkeypatch):
    stamp = se.time.time()
    sample = [(stamp-1,RING,2)]*5
    label = se.segment(RING)
    mix = dict(weights={label:dict(base=.35,nearest=.35)},runtime=dict(archive={label:sample},sold={}))
    monkeypatch.setattr(rm,"current",dict(league="L",at=stamp,ensemble=mix))
    factor,methods = se.blend("L",RING,1)
    assert set(methods)=={"base","nearest"} and 1<factor<=1.4
    assert se.blend("L",dict(RING,rarity="magic"),1)==(None,[])
    assert se.blend("Other",RING,1)==(None,[])
