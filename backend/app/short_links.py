"""Short stand-ins for trade search links, so the model never has to copy the long ones.

A trade search URL is about 900 characters of percent-encoded JSON, and a model that types it again gets
one wrong now and then. Inside a chat the tool prints a short address instead (``shorten``) and the app
puts the real one back while the answer streams (``Expander``). Each link is one small file, because the
tool runs in its own process.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# Set for the CLIs the app starts; anyone else who runs the tool gets the real link
ENV_FLAG = "POA_SHORT_TRADE_LINKS"
LINKS_DIR = Path(__file__).resolve().parent.parent / "data" / "trade_links"
KEEP_DAYS = 60

_SITE = "https://www.pathofexile.com/trade2/"
_ID_LENGTH = 8
# Only the code counts: a model has dropped or added a part of even the short address
_SHORT_RE = re.compile(r"https?://(?:www\.)?pathofexile\.com/trade2/[^\s?\"()<>\]]*?poa-([0-9a-f]{%d})(?![0-9a-zA-Z])" % _ID_LENGTH)
_ANY_CODE_RE = re.compile(r"/poa-\w*")
# An address at the end of the text that is not finished yet
_OPEN_URL_RE = re.compile(r"https?://(?:www\.)?pathofexile\.com/trade2/[^\s\"()<>\]]*\Z")
_OPEN_STARTS = tuple(f"{scheme}://{www}pathofexile.com/trade2/" for scheme in ("https", "http") for www in ("www.", ""))
_LONG_RE = re.compile(r"https://www\.pathofexile\.com/trade2/search/[^\s\"\\()<>\]]+\?q=[^\s\"\\()<>\]]+")


def is_short(url: str) -> bool:
    return bool(_ANY_CODE_RE.search(url.split("?")[0]))


def _store(url: str) -> str:
    link_id = hashlib.sha256(url.encode("utf-8")).hexdigest()[:_ID_LENGTH]
    try:
        LINKS_DIR.mkdir(parents=True, exist_ok=True)
        (LINKS_DIR / f"{link_id}.txt").write_text(url, encoding="utf-8")
    except OSError as exc:  # e.g. a CLI that runs its commands without write access
        logger.warning("Trade link not shortened: %s", exc)
        return url
    return f"{_SITE}poa-{link_id}"


def shorten(text: str) -> str:
    """``text`` with every trade search link replaced by its short one; a link that cannot be stored stays."""
    return _LONG_RE.sub(lambda match: _store(match.group(0)), text)


def expand(text: str) -> str:
    """``text`` with the real links back in. An unknown short link stays as it is."""

    def real(match: re.Match[str]) -> str:
        try:
            return (LINKS_DIR / f"{match.group(1)}.txt").read_text(encoding="utf-8").strip()
        except OSError:
            return match.group(0)

    return _SHORT_RE.sub(real, text)


def forget_old_links() -> None:
    limit = time.time() - KEEP_DAYS * 86400
    for path in LINKS_DIR.glob("*.txt"):
        try:
            if path.stat().st_mtime < limit:
                path.unlink()
        except OSError:
            continue


def _open_end(text: str) -> int:
    """Where an unfinished trade site address at the end of ``text`` begins; its length when there is none."""
    if match := _OPEN_URL_RE.search(text):
        return match.start()
    for size in range(min(len(text), len(_SITE)), 0, -1):
        if any(start.startswith(text[-size:]) for start in _OPEN_STARTS):
            return len(text) - size
    return len(text)


class Expander:
    """``expand`` for text that arrives in pieces: holds back an address that is not finished yet."""

    def __init__(self) -> None:
        self._held = ""

    def feed(self, piece: str) -> str:
        text = self._held + piece
        end = _open_end(text)
        self._held = text[end:]
        return expand(text[:end])

    def flush(self) -> str:
        text, self._held = self._held, ""
        return expand(text)
