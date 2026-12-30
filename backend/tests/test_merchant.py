import time
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import merchant

BASE = "/api/overlay/merchant"
NOW = int(time.time()) - 10


@pytest.fixture(autouse=True)
def refresh_receipt_time(monkeypatch):
    # A full suite may run longer than the 60-second allowance for clock skew.
    monkeypatch.setitem(globals(), "NOW", int(time.time()) - 10)


ACCOUNT = "a" * 64
ITEM = dict(id="item_one", name="Test Blade", base="Sword", amount=3, currency="exalted")
BATCH = dict(account=ACCOUNT, league="Standard", listings=[], sales=[])


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(merchant, "store", merchant.MerchantStore(tmp_path / "ledger.json"))
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    key = client.post(BASE + "/connect").json()["key"]
    return client, {"Origin": merchant.ORIGIN, "X-Poa-Link": key}


def test_stash_snapshot_replaces_only_after_listing_check(pair, monkeypatch):
    from app import main
    c, h = pair
    monkeypatch.setattr(main, "_resolve_active_overlay_session", lambda: None)
    monkeypatch.setattr(main.overlay_hub.sale_history, "read", lambda: [])
    assert c.get("/api/loot", headers=h).status_code == 403
    assert c.post("/api/loot/filter", headers=h).status_code == 403
    assert c.post(BASE+"/sync",headers=h,json=dict(BATCH,listings=[dict(ITEM,indexed=NOW)])).is_success
    view = c.get("/api/loot").json()
    assert view["items"][0]["name"] == ITEM["name"] and ITEM["id"] not in str(view)
    assert c.post(BASE+"/sync",headers=h,json=dict(BATCH,history=True,partial=True)).is_success
    assert c.get("/api/loot").json()["items"]
    assert c.post(BASE+"/sync",headers=h,json=dict(BATCH,partial=True,listings_checked=True)).is_success
    assert not c.get("/api/loot").json()["items"]
    assert not c.get(BASE).json()["sales"]


def test_complete_listings_independent_of_partial_receipts(pair, monkeypatch):
    from app import main
    c, h = pair
    monkeypatch.setattr(main, "_resolve_active_overlay_session", lambda: None)
    monkeypatch.setattr(main.overlay_hub.sale_history, "read", lambda: [])
    rows = [dict(ITEM, indexed=NOW, id=f"item_{i}") for i in range(251)]
    body = dict(BATCH, listings=rows[:51], partial=True, listings_partial=False,
                listings_checked=True, listing_total=51, history=True)
    assert c.post(BASE+"/sync", headers=h, json=body).is_success
    assert c.post(BASE+"/sync", headers=h, json=dict(body, listings=rows)).status_code == 422
    view = c.get("/api/loot").json()
    assert len(view["items"]) == view["total"] == 51 and not view["partial"]


def test_independent_feed_success_and_partial_status_survive_restart(pair, monkeypatch):
    c, h = pair
    initial = dict(BATCH, listings_checked=True, listings=[dict(ITEM, indexed=NOW)],
                   listings_partial=True, history=False, partial=True)
    assert c.post(BASE+"/sync", headers=h, json=initial).is_success
    data = merchant.store.load()
    data["stash"]["at"] = NOW-7200
    merchant.store.write(data)
    monkeypatch.setattr(merchant, "store", merchant.MerchantStore(merchant.store.path))
    assert c.get(BASE).json()["synced"] is None
    assert c.post(BASE+"/sync", headers=h, json=dict(BATCH, history_partial=False)).is_success
    state = c.get(BASE).json()
    assert state["synced"] >= NOW and state["listings_at"] == NOW-7200
    assert state["listings_partial"] and not state["history_partial"]
    assert len(merchant.store.load()["stash"]["periods"]) == 1
    assert c.post(BASE+"/sync", headers=h, json=dict(BATCH, history=False, listings_checked=True)).is_success
    assert c.get(BASE).json()["partial"] is False
    assert merchant.store.load()["stash"]["periods"] == []


def test_duplicate_listings_and_stale_replays_do_not_resurrect_a_sale(pair):
    c, h = pair
    offer = dict(ITEM, indexed=NOW-7200)
    sale = dict(ITEM, sold=NOW)
    def submit(**extra):
        response = c.post(BASE+"/sync", headers=h, json={**BATCH, **extra})
        assert response.is_success
        return response.json()["added"]
    assert submit(listings=[offer, offer]) == 0
    assert len(merchant.store.load()["stash"]["periods"]) == 1
    assert submit(listings=[offer], sales=[sale, sale]) == 1
    assert submit(listings=[offer], sales=[sale]) == 0
    assert not merchant.store.load()["offers"]
    assert not merchant.store.load()["stash"]["periods"]
    assert submit(listings=[dict(offer, indexed=NOW+1)]) == 0
    assert len(merchant.store.load()["offers"]) == 1
    assert c.get(BASE).json()["sales"][0]["elapsed"] == 7200


def test_extended_details_upgrade_existing_receipt_without_changing_time(pair):
    c, h = pair
    details = dict(rarity="rare", corrupted=False, mods=["+50 to maximum Life"], stats={})
    row = dict(ITEM, sold=NOW, details=details)
    def submit():
        return c.post(BASE+"/sync", headers=h, json=dict(BATCH, sales=[row]))
    assert submit().json()["added"] == 1
    details.update(implicit_mods=["+20 to Strength"], rune_mods=["+5 to Dexterity"],
                   granted_skills=["Charge"], stats=dict(aps=1.5, block=30, spirit=25, ward=20))
    assert submit().json()["added"] == 0
    result = c.get(BASE).json()["sales"][0]
    assert result["elapsed"] is None and result["mods"] == [
        "+50 to maximum Life", "+20 to Strength", "+5 to Dexterity", "Charge"]
    assert result["rune_mods"] == details["rune_mods"]
    details["implicit_mods"] *= 21
    assert submit().status_code == 422


def test_link_access_and_revoke(pair):
    c, h = pair
    assert c.post(BASE + "/connect", headers={"Origin": "https://example.com"}).status_code == 403
    for bad in [{}, {"Origin": merchant.ORIGIN}, {**h, "Origin": "https://bad.test"},
                {**h, "Host": "example.com"}, {**h, "X-Poa-Link": "wrong"}]:
        assert c.post(BASE + "/sync", headers=bad, json=BATCH).status_code == 403
    assert c.post(BASE + "/sync", headers=h, json=BATCH).status_code == 200
    assert c.post(BASE + "/sync", headers=h, json={**BATCH, "account": "b"*64}).status_code == 409
    assert c.get(BASE, headers=h).status_code == 403
    assert h["X-Poa-Link"] not in merchant.store.path.read_text()
    assert c.delete(BASE).status_code == 200
    assert c.post(BASE + "/sync", headers=h, json=BATCH).status_code == 403


def test_preflight_validates_account_before_collecting_history(pair):
    c, h = pair
    assert c.post(BASE + "/sync", headers=h, json=BATCH).is_success
    for tag, status in [(ACCOUNT, 200), ("b" * 64, 409)]:
        assert c.post(BASE + "/sync", headers={**h, "X-Poa-Account": tag}).status_code == status
    assert c.get(BASE).json()["paired"]


@pytest.mark.parametrize("first_page", [True, False])
def test_page_and_feed_reconcile_both_ways(pair, first_page):
    c, h = pair
    page = dict(ITEM, id="page_a", name="Test Blade Sword", base="", sold=NOW, visible=True)
    feed = dict(ITEM, sold=NOW)
    for row, expected in zip(([page, feed] if first_page else [feed, page]) + [page, feed], [1, 0, 0, 0]):
        assert c.post(BASE + "/sync", headers=h, json={**BATCH, "sales":[row]}).json()["added"] == expected
    sales = c.get(BASE).json()["sales"]
    assert len(sales) == 1 and sales[0]["base"] == "Sword"


def test_confirmed_price_duration_replay_and_unknown(pair):
    c, h = pair

    def send(**kw):
        assert c.post(BASE + "/sync", headers=h, json={**BATCH, **kw}).status_code == 200
        return c.get(BASE).json()["sales"]

    assert send(listings=[dict(ITEM, indexed=NOW-7200)]) == []
    assert send() == []  # disappearance proves nothing
    sale = dict(ITEM, sold=NOW, amount=2)
    result = send(sales=[sale])
    assert result[0]["amount"] == 2 and result[0]["elapsed"] == 7200
    assert send(sales=[sale, sale]) == result
    assert send(sales=[dict(sale, id="two", sold=NOW+1)])[0]["elapsed"] is None
    assert send(league="Other", sales=[dict(sale, sold=NOW+2)])[0]["elapsed"] is None
    assert len(send()) == 3
    assert c.delete(BASE + "?erase=true").is_success
    assert c.get(BASE).json()["sales"] == []


def test_bad_input_and_relisting(pair):
    c, h = pair
    for invalid in [dict(ITEM, sold=NOW, amount=0), dict(ITEM, sold=NOW, secret="no"),
                    dict(ITEM, sold=NOW+86400)]:
        assert c.post(BASE+"/sync", headers=h, json={**BATCH, "sales":[invalid]}).status_code == 422
    for stamp in [NOW-90000, NOW-100]:
        assert c.post(BASE+"/sync", headers=h, json={**BATCH,"listings":[dict(ITEM,indexed=stamp)]}).is_success
    assert c.post(BASE+"/sync", headers=h, json={**BATCH,"sales":[dict(ITEM,sold=NOW)]}).is_success
    assert c.get(BASE).json()["sales"][0]["elapsed"] == 100


def test_translated_receipts_keep_authoritative_listing_and_repair_old_duplicates(pair):
    c, h = pair
    page = dict(ITEM, id="page_a", name="Storm Crest Heavy Belt", base="", sold=NOW, visible=True)
    feed = dict(ITEM, name="Грозовой гребень", base="Тяжёлый ремень", sold=NOW)
    details = dict(rarity="rare", corrupted=False, mods=["+56 to maximum Life"], stats={}, level=65, sockets=1)

    def send(**kw):
        return c.post(BASE + "/sync", headers=h, json={**BATCH, **kw}).json()["added"]

    send(listings=[dict(ITEM, indexed=NOW-2700)])
    assert send(sales=[page]) == 1
    old = merchant.store.load()["sales"]
    assert send(sales=[feed, page]) == 0
    assert send(sales=[page, dict(feed, details=details)]) == 0
    data = merchant.store.load()
    # Existing 1.7 ledgers can contain both translations.
    data["sales"].update(old)
    merchant.store.write(data)
    result = c.get(BASE).json()["sales"]
    assert len(result) == 1
    assert result[0]["elapsed"] == 2700 and result[0]["indexed"] == NOW-2700
    assert result[0]["mods"] == details["mods"] and result[0]["level"] == 65
    assert result[0]["sockets"] == 1
    assert send(sales=[page]) == 0
    assert len(merchant.store.load()["sales"]) == 1


def test_two_authoritative_sales_are_never_combined(pair):
    c, h = pair
    page = dict(ITEM, id="page", name="Sapphire Ring", base="", sold=NOW, visible=True)
    feed = dict(ITEM, name="", base="Кольцо с сапфиром", sold=NOW)
    other = dict(page, id="page_b", name="Gold Ring")
    for rows in ([page, other], [feed, dict(feed, id="two")], [page, other]):
        assert c.post(BASE+"/sync", headers=h, json={**BATCH, "sales":rows}).is_success
    result = c.get(BASE).json()["sales"]
    assert len(result) == 3
    assert sum(r.get("visible", False) for r in result) == 1
    assert all(r["elapsed"] is None for r in result)


def test_late_details_backfill_existing_profile_and_keep_timing(pair):
    c, h = pair
    details = dict(rarity="magic", corrupted=False, mods=["+55 to maximum Life"], stats={}, level=66)
    sale = dict(ITEM, sold=NOW, details=details)
    assert c.post(BASE+"/sync", headers=h, json={**BATCH,"sales":[sale]}).is_success
    data = merchant.store.load()
    row = next(iter(data["sales"].values()))
    assert row["profile"]
    row.pop("mods")
    row.pop("level")
    merchant.store.write(data)
    assert c.post(BASE+"/sync", headers=h, json={**BATCH,"sales":[sale]}).json()["added"] == 0
    result = c.get(BASE).json()["sales"][0]
    assert result["mods"] == details["mods"] and result["level"] == 66
    assert result["elapsed"] is None


def test_link_uses_running_instance_port(pair):
    client, headers = pair
    c = TestClient(app, base_url="http://127.0.0.1:8766")
    key = c.post(BASE+"/connect").json()["key"]
    assert key.startswith("8766.")
    headers["X-Poa-Link"] = key
    assert client.post(BASE+"/sync", headers=headers, json=BATCH).status_code == 403
    assert c.post(BASE+"/sync", headers=headers, json=BATCH).status_code == 200

def test_monitor_auth_and_pause_independent_of_sales(pair):
    c,h=pair
    status=dict(status="limit",next=NOW+10800,blocked=NOW+10800,checked=NOW)
    assert c.post(BASE+"/monitor",headers=h,json=status).status_code==403
    assert c.post(BASE+"/sync",headers=h,json=BATCH).is_success
    h={**h,"X-Poa-Account":ACCOUNT}
    before=c.get(BASE).json()
    assert c.post(BASE+"/monitor",headers=h,json=status).is_success
    state=c.get(BASE).json()
    assert state["monitor"]["blocked"]==NOW+10800 and state["synced"]==before["synced"]
    assert c.post(BASE+"/monitor",headers={**h,"X-Poa-Account":"b"*64},json=status).status_code==403
    assert c.post(BASE+"/monitor",headers=h,json=dict(status,key="unexpected")).status_code==422
    c.delete(BASE)
    assert not c.get(BASE).json().get("monitor")

def test_only_paired_monitor_receives_complete_local_extension(pair, tmp_path, monkeypatch):
    import json
    import shutil
    from app import updater
    c,h=pair
    folder=tmp_path/"merchant-extension"
    shutil.copytree(updater.PROJECT_ROOT/"merchant-extension",folder)
    monkeypatch.setattr(merchant,"EXTENSION_DIR",folder)
    assert c.post(BASE+"/sync",headers=h,json=BATCH).is_success
    h={**h,"X-Poa-Account":ACCOUNT}
    payload=dict(status="limit",next=NOW+10800,blocked=NOW+10800,version="1.10.0")
    def check():
        r=c.post(BASE+"/monitor",headers=h,json=payload)
        assert r.is_success
        return r.json()["extension"]
    first=check()
    assert first["version"]==json.loads((folder/"manifest.json").read_text(encoding="utf-8"))["version"]
    assert len(first["revision"])==64
    status=c.get(BASE).json()["monitor"]
    assert status["version"]=="1.10.0" and status["target"]==first["version"]
    assert not status["current"]
    assert c.post(BASE+"/monitor",headers=h,json=dict(payload,version="http://bad")).status_code==422
    payload.update(first)
    assert check()==first and c.get(BASE).json()["monitor"]["current"]
    (folder/"popup.js").write_text("// replacement",encoding="utf-8")
    assert check()["revision"]!=first["revision"]
    monkeypatch.setattr(updater,"update_in_progress",lambda:True)
    assert check() is None
    monkeypatch.setattr(updater,"update_in_progress",lambda:False)
    (folder/"worker.js").unlink()
    assert check() is None
def test_recheck_only_local_current_and_once(pair):
    c,h=pair
    assert c.post(BASE+"/recheck").status_code==409
    assert c.post(BASE+"/sync",headers=h,json=BATCH).is_success
    assert c.post(BASE+"/recheck",headers={"Origin":"https://example.org"}).status_code==403
    assert c.post(BASE+"/recheck").json()=={"queued":True}
    h={**h,"X-Poa-Account":ACCOUNT}
    def report(**extra):
        return c.post(BASE+"/monitor",headers=h,json=dict(status="waiting",next=NOW+600,**extra)).json()
    current=report()["extension"]
    assert not report(**current,blocked=NOW+600).get("recheck")
    assert report(**current)["recheck"]
    assert not report(**current).get("recheck")
def test_legacy_price_only_offers_do_not_abort_full_snapshot(pair):
    c,h=pair
    data=merchant.store.load()
    old=dict(indexed=NOW-100,seen=NOW-90,currency="regal",amount=1)
    data["offers"]={"legacy":old}
    merchant.store.write(data)
    batch=dict(BATCH,listings_checked=True,listing_total=1,
               listings=[dict(ITEM,indexed=NOW)],sales=[dict(ITEM,id="sold_item",sold=NOW)])
    for added in (1,0):
        response=c.post(BASE+"/sync",headers=h,json=batch)
        assert response.is_success and response.json()["added"]==added
        after=merchant.store.load()
        assert after["offers"]["legacy"]==old
        assert len(after["sales"])==len(after["stash"]["periods"])==1
        assert not after["partial"]
