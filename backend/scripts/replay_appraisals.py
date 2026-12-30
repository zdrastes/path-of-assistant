"""Replay a private journal in a temporary directory, reporting aggregate counts only."""
import json
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from app import forecast_journal, market_journal
from app.sale_history import SaleHistory


def replay(folder, events, league, now):
    history = list(SaleHistory(folder / "sale_history.json").evidence())
    matches = list(forecast_journal.links(history, events))
    audit = {}
    report = market_journal.accuracy(history, league, now-30*86400, {}, events,
                                     matched=matches, now=now, audit=audit)
    return matches, report, audit, len(history)


def main(source):
    now = time.time()
    data = json.loads((source / "sale_history.merchant.json").read_text(encoding="utf-8"))
    events = list(data["sales"].values()) + list(data["offers"].values())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copyfile(source / "sale_history.json", folder / "sale_history.json")
        db = source / "sale_history.forecasts.sqlite3"
        with sqlite3.connect(db.as_uri()+"?mode=ro", uri=True) as src, sqlite3.connect(folder/db.name) as dst:
            src.backup(dst)
        dst.close()
        src.close()
        args = folder, events, data.get("league"), now
        first = replay(*args)
        if first != replay(*args):
            raise RuntimeError("Replay mismatch")
        matches, _, audit, count = first
        print("Stable replay", count, Counter(reason for _, reason in matches), audit)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
