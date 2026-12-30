"""Local, bounded hotkey-to-paint measurements. Never receive item or player data."""
import math
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

DB = Path(__file__).resolve().parents[1] / "data" / "sale_history.timings.db"
MAX_AGE_MS = 300_000
CAPACITY = 1000


class TimingStart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$", max_length=32)
    key: Literal["alt_e", "alt_q"]
    cache: Literal["cold", "warm"]
    started_ms: int = Field(gt=0, lt=10**14)


class TimingEvent(TimingStart):
    stage: Literal["start", "first", "refined", "final", "cancelled", "no_result"]
    ms: int = Field(ge=0, le=MAX_AGE_MS)
    reason: Literal["market_limit", "translation_failed"] | None = None


def _local(request: Request):
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in ("127.0.0.1", "::1")
            or request.url.hostname not in ("127.0.0.1", "::1", "localhost")
            or (origin is not None and origin != str(request.base_url).rstrip("/"))):
        raise HTTPException(403, "Local overlay only.")


router = APIRouter(prefix="/api/overlay/timings", dependencies=[Depends(_local)])


def _connect():
    db = sqlite3.connect(DB, timeout=1)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS timings (
        id TEXT PRIMARY KEY, key TEXT, cache TEXT, started_ms INTEGER,
        first INTEGER, refined INTEGER, final INTEGER, outcome TEXT, reason TEXT
    )""")
    return db


@router.post("/dismiss")
async def dismiss(event: TimingStart, request: Request):
    notify = getattr(request.app.state, "dismiss_appraisal", None)
    if notify and event.key == "alt_e":
        notify(event.id)
    return {"ok": True}


@router.post("")
def record(event: TimingEvent):
    # A resumed WebView can replay an old comparison. Never record that as a fresh sample.
    age = time.time_ns() // 1_000_000 - event.started_ms
    if age > MAX_AGE_MS or age < -1000 or event.ms > age + 1000:
        raise HTTPException(422, "Invalid timing window.")
    with closing(_connect()) as db, db:
        db.execute("INSERT OR IGNORE INTO timings(id,key,cache,started_ms) VALUES(?,?,?,?)",
                   (event.id, event.key, event.cache, event.started_ms))
        db.execute("""DELETE FROM timings WHERE rowid IN
                    (SELECT rowid FROM timings ORDER BY rowid DESC LIMIT -1 OFFSET ?)""", (CAPACITY,))
        row = db.execute("SELECT * FROM timings WHERE id=?", (event.id,)).fetchone()
        if (row["key"], row["cache"], row["started_ms"]) != (event.key, event.cache, event.started_ms):
            raise HTTPException(409, "Inconsistent timing metadata.")
        # Native dismissal may arrive after a painted result. A delayed earlier paint
        # must still be counted, but a replay after cancellation must not be.
        if (event.stage in ("first", "refined")
                and (row["final"] is None or event.ms <= row["final"])):
            column = event.stage
            db.execute(f"UPDATE timings SET {column}=min(coalesce({column},?),?) WHERE id=?",
                       (event.ms, event.ms, event.id))
        elif event.stage in ("final", "cancelled", "no_result") and (
                row["final"] is None or event.ms < row["final"]
                or (event.ms == row["final"] and event.stage == "final" and row["outcome"] != "final")):
            # final is the earliest terminal timestamp, including dismissal.
            db.execute("""UPDATE timings SET final=?,outcome=?,reason=?,
                          first=CASE WHEN first<=? THEN first END,
                          refined=CASE WHEN refined<=? THEN refined END WHERE id=?""",
                       (event.ms, event.stage, event.reason, event.ms, event.ms, event.id))
    return {"ok": True}


def _metric(values):
    samples = sorted(v for v in values if v is not None)
    n = len(samples)
    return {"count": n, "p50": samples[math.ceil(n * .50) - 1] if n else None,
            "p95": samples[math.ceil(n * .95) - 1] if n else None}


@router.get("")
def summary():
    with closing(_connect()) as db, db:
        cutoff = time.time_ns() // 1_000_000 - MAX_AGE_MS
        db.execute("UPDATE timings SET outcome='no_result' WHERE outcome IS NULL AND started_ms < ?", (cutoff,))
        rows = db.execute("SELECT * FROM timings").fetchall()
    result = []
    for key in ("alt_e", "alt_q"):
        for cache in ("cold", "warm"):
            group = [r for r in rows if r["key"] == key and r["cache"] == cache]
            result.append({
                "key": key, "cache": cache, "count": len(group),
                **{stage: _metric(r[stage] for r in group) for stage in ("first", "refined")},
                "final": _metric(r["final"] for r in group if r["outcome"] == "final"),
                **{name: sum(r["outcome"] == name for r in group) for name in ("cancelled", "no_result")},
                **{name: sum(r["reason"] == name for r in group) for name in ("market_limit", "translation_failed")},
                "pending": sum(r["outcome"] is None for r in group),
            })
    from app.hot_priority import runtime
    return {"rows": result, "runtime": runtime(_metric)}
