from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from app.client_log import ClientLogWatcher
from app.config import get_settings
from app.sale_history import SaleHistory

logger = logging.getLogger(__name__)

PREFS_PATH = Path(__file__).resolve().parent.parent / "data" / "overlay_prefs.json"
# Saved between runs. click_through is deliberately not: a freshly opened overlay must always be clickable.
PERSISTED_PREFS = ("auto_compare_clipboard", "auto_hide_outside_poe2", "show_mini_hud", "opacity", "comparison_session_id")
# The only file the Client.txt tailer may be pointed at through the API. PoE 2 writes logs/Client.txt
# (every path client_log.detect_client_txt_path looks for has this name).
CLIENT_LOG_FILE_NAME = "client.txt"


def validate_client_txt_path(raw: str) -> str:
    """Return the cleaned path, or raise ValueError unless it is an existing file named Client.txt.

    An empty value is allowed: it clears the override and goes back to auto-detection.
    """
    cleaned = (raw or "").strip().strip('"')
    if not cleaned:
        return ""
    path = Path(cleaned).expanduser()
    if path.name.lower() != CLIENT_LOG_FILE_NAME:
        raise ValueError("The log path must point to Path of Exile 2's Client.txt file.")
    try:
        exists = path.is_file()
    except OSError:
        exists = False
    if not exists:
        raise ValueError("Client.txt was not found at that path.")
    return str(path)


DEFAULT_PREFS: dict[str, Any] = {
    "comparison_session_id": "",
    "show_mini_hud": False,
    "auto_compare_clipboard": True,
    "auto_hide_outside_poe2": False,
    "opacity": 0.94,
    "click_through": False,
}


def load_preferences(path: Path) -> dict[str, Any]:
    prefs = dict(DEFAULT_PREFS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return prefs
    if not isinstance(raw, dict):
        return prefs
    pinned = raw.get("comparison_session_id")
    if isinstance(pinned, str) and len(pinned) <= 100:
        prefs["comparison_session_id"] = pinned.strip()
    for key in ("auto_compare_clipboard", "auto_hide_outside_poe2", "show_mini_hud"):
        if isinstance(raw.get(key), bool):
            prefs[key] = raw[key]
    if isinstance(raw.get("opacity"), (int, float)) and not isinstance(raw.get("opacity"), bool):
        prefs["opacity"] = max(0.35, min(1.0, float(raw["opacity"])))
    return prefs


def save_preferences(path: Path, prefs: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({k: prefs[k] for k in PERSISTED_PREFS}), encoding="utf-8")
    except Exception as exc:
        logger.debug("Could not save overlay preferences: %s", exc)


class OverlayHub:
    """In-memory pub/sub hub connecting the native Windows overlay runner, Client.txt watcher, and WebView UI."""

    def __init__(self, prefs_path: Path = PREFS_PATH) -> None:
        settings = get_settings()
        self.prefs_path = prefs_path
        self.sale_history = SaleHistory(prefs_path.with_name("sale_history.json"))
        self.client_log = ClientLogWatcher(configured_path=settings.poe2_client_txt)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._seq: int = 0
        self.latest_comparison: dict[str, Any] | None = None
        self.latest_comparison_raw: str = ""
        self.latest_comparison_at: float = 0.0
        # What the "I equipped it" action needs about the comparison on screen: ``session_id``,
        # ``pob_text`` (the English text PoB2 read), ``slot_fixed`` (the player picked the slot),
        # ``compared_at`` (when the item was compared; a background update does not reset it) and
        # ``applied`` once the item was equipped into the session build.
        self.latest_comparison_meta: dict[str, Any] = {}
        self.preferences: dict[str, Any] = load_preferences(prefs_path)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def publish(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._seq += 1
        event = {
            "type": event_type,
            "seq": self._seq,
            "ts": time.time(),
            "payload": payload,
        }
        stale: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    stale.append(q)
        for q in stale:
            self._subscribers.discard(q)
        return event

    def record_comparison(
        self,
        raw_text: str,
        comparison: dict[str, Any],
        source: str = "manual",
        update: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish a comparison. ``update`` refreshes the card already shown without reopening it.

        ``meta`` replaces ``latest_comparison_meta`` for a new comparison and is merged into it for
        an update (so a background update keeps ``compared_at``).
        """
        if update and self.latest_comparison_raw == raw_text and (self.latest_comparison or {}).get("sale"):
            # Character translation/equip can finish after the independent sale result.
            comparison = {**comparison, "sale": self.latest_comparison["sale"]}
        self.latest_comparison_raw = raw_text
        self.latest_comparison = comparison
        self.latest_comparison_at = time.time()
        if update:
            self.latest_comparison_meta = {**self.latest_comparison_meta, **(meta or {})}
        else:
            self.latest_comparison_meta = {
                "compared_at": self.latest_comparison_at, "comparison_id": self._seq + 1, **(meta or {}),
            }
        return self.publish(
            "item_compared",
            {
                "source": source,
                "raw_text": raw_text,
                "comparison": comparison,
                "update": update,
            },
        )

    def update_sale(self, comparison_id: int, sale: dict[str, Any], item_value: dict | None = None) -> bool:
        """Only update the originating copy, without resetting the character-translation timestamp."""
        if not self.latest_comparison or self.latest_comparison_meta.get("comparison_id") != comparison_id:
            return False
        self.latest_comparison = {**self.latest_comparison, "sale": sale}
        if item_value and not self.latest_comparison.get("item_value"):
            self.latest_comparison["item_value"] = item_value
        self.publish("item_compared", {
            "source": "appraise", "raw_text": self.latest_comparison_raw,
            "comparison": self.latest_comparison, "update": True,
        })
        return True

    def clear_comparison(self) -> dict[str, Any]:
        self.latest_comparison_raw = ""
        self.latest_comparison = None
        self.latest_comparison_at = 0.0
        self.latest_comparison_meta = {}
        return self.publish("comparison_cleared", {})

    def poll_client_log(self) -> dict[str, Any]:
        changed, state = self.client_log.poll()
        if changed:
            self.publish("client_log", state)
        return state

    def update_config(
        self,
        *,
        client_txt_path: str | None = None,
        auto_compare_clipboard: bool | None = None,
        auto_hide_outside_poe2: bool | None = None,
        show_mini_hud: bool | None = None,
        opacity: float | None = None,
        click_through: bool | None = None,
        comparison_session_id: str | None = None,
    ) -> dict[str, Any]:
        if client_txt_path is not None:
            # Raises ValueError (HTTP 400) for anything but an existing Client.txt: this endpoint
            # must not be a way to make the server open and tail arbitrary files.
            log_state = self.client_log.set_path(validate_client_txt_path(client_txt_path))
            self.publish("client_log", log_state)
        if auto_compare_clipboard is not None:
            self.preferences["auto_compare_clipboard"] = bool(auto_compare_clipboard)
        if auto_hide_outside_poe2 is not None:
            self.preferences["auto_hide_outside_poe2"] = bool(auto_hide_outside_poe2)
        if opacity is not None:
            self.preferences["opacity"] = max(0.35, min(1.0, float(opacity)))
        if show_mini_hud is not None:
            self.preferences["show_mini_hud"] = show_mini_hud
            if not show_mini_hud:
                self.preferences["click_through"] = False
        if click_through is not None:
            self.preferences["click_through"] = bool(click_through and self.preferences["show_mini_hud"])
        if comparison_session_id is not None:
            self.preferences["comparison_session_id"] = comparison_session_id
            if self.latest_comparison and self.latest_comparison_meta.get("session_id") != comparison_session_id:
                self.clear_comparison()
        if any(v is not None for v in (auto_compare_clipboard, auto_hide_outside_poe2, show_mini_hud, opacity,
                                       comparison_session_id)):
            save_preferences(self.prefs_path, self.preferences)
        self.publish("preferences", dict(self.preferences))
        return {
            "preferences": dict(self.preferences),
            "client_log": self.client_log.state.to_dict(),
        }


overlay_hub = OverlayHub()
