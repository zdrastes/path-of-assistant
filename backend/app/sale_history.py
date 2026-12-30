"""Bounded, local snapshots of explicit sale checks. Never store raw clipboard text."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from app import forecast_journal
import threading
import time

_LIMIT = 100
_MARKET_FIELDS = ("league", "quote_basis", "total", "price", "plans", "liquidity", "converted", "exchange", "error", "reliability",
                  "reference_count", "reference_issue", "lower_quotes", "similar", "saved_age", "broad", "refined_from", "screened")


class SaleHistory:
    def __init__(self, path: Path):
        self.path = path
        self.journal = path.with_suffix(".forecasts.sqlite3")
        self._lock = threading.Lock()
        self._cleared_at = 0.0

    def _read(self) -> list:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(rows, list):
            return []
        return [r for r in rows if isinstance(r, dict) and isinstance(r.get("at"), (float, int))
                and isinstance(r.get("sale"), dict)][:_LIMIT]

    def read(self) -> list:
        with self._lock:
            rows = self._read()
        # Render earlier appraisals without changing the saved statistics or fetching new rates.
        for row in rows:
            market = row["sale"].get("market")
            if isinstance(market, dict) and isinstance(market.get("plans"), dict):
                try:
                    plans = market["plans"]
                    if any(int(q["amount"]) != q["amount"] for q in plans.values()):
                        # Round only legacy records. Keep each price in its original currency.
                        for quote in plans.values():
                            quote["amount"] = math.floor(quote["amount"] + .5)
                        target = plans["market"]
                        for key in ("quick", "patient"):
                            quote = plans.get(key)
                            if quote and (quote["amount"] <= 0 or
                                          (quote["amount"], quote["currency"]) == (target["amount"], target["currency"])):
                                del plans[key]
                        if target["amount"] <= 0:
                            market["plans"] = {}
                except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                    market["plans"] = {}
        return rows

    def publish(self, event):
        with self._lock:
            if event["at"] > self._cleared_at:
                forecast_journal.store(self.journal, [event])

    def evidence(self) -> list:
        """Historical predictions for the report and training, never the hot path."""
        with self._lock:
            return forecast_journal.read(self.journal, self._read())

    def clear(self) -> None:
        with self._lock:
            self.journal.unlink(missing_ok=True)
            self.path.unlink(missing_ok=True)
            self._cleared_at = time.time()

    def _write(self, rows: list) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def record(self, at: float, outcome: dict) -> bool:
        with self._lock:
            rows = self._read()
            entry = next((r for r in rows if r["at"] == at), None)
            if entry is None:
                return False
            if outcome["status"] == "reset":
                entry.pop("outcome", None)
            else:
                entry["outcome"] = outcome
            self._write(rows)
            return True

    def append(self, started: float, candidate: dict, value: dict | None, sale: dict, *, roll_key=None, base=None,
               forecasts=()) -> None:
        snapshot = {k: sale[k] for k in ("ai", "decision", "craft", "comparisons", "explanation",
                                         "buyer_fit", "outlook", "trend", "margin", "prediction", "scout",
                                         "price_reason", "archive_status") if k in sale}
        snapshot["pending"] = False
        market = sale.get("market") or {}
        snapshot["market"] = {k: market[k] for k in _MARKET_FIELDS if k in market}
        entry = {"at": started, "observed_at": time.time(), "name": str(candidate.get("name") or "")[:120],
                 "base": str(candidate.get("base_type") or candidate.get("item_class") or "")[:120],
                 "value": value, "sale": snapshot}
        if roll_key:
            entry["roll_key"] = roll_key
            entry["roll_base"] = base or entry["base"]
        with self._lock:
            if started <= self._cleared_at:
                return
            if sale.get("journal_id"):
                entry["journal_id"] = sale["journal_id"]
            if forecasts:
                forecast_journal.store(self.journal, forecasts)
            rows = sorted([entry, *self._read()], key=lambda r: r["at"], reverse=True)[:_LIMIT]
            self._write(rows)
