from app.listing_priority import current, priority


def test_deduplicate_reprice_then_sell():
    data = {"offers":{k:dict(indexed=i,league="A") for i,k in enumerate(["a:1","a:2","b:3"],1)}}
    keys = ["a:1","a:2","a:2","b:3"]
    assert current(data,keys,"A")==["a:2","b:3"]
    data["sales"]={"a:3":dict(sold=3,league="A")}
    assert current(data,keys,"A")==["b:3"]
    assert "a:1" in data["offers"]


def test_priority_by_age_and_demand():
    offer=dict(indexed=1,seen=1000000,prices=[dict(at=1),dict(at=10)])
    def rank(wins):
        row=dict(action="lower",ask=12,market=8,count=6,demand={"24":dict(n=8,wins=wins)})
        priority(row,offer,"k")
        return row
    assert rank(1)["priority"]>rank(7)["priority"]
    assert rank(4)["daily"]==6 and rank(4)["previous"]["at"]==1
