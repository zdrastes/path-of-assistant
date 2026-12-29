"""Pinned NeverSink PoE 2 snapshots. Local file names are independent of user input."""
from app import poe2brain

REVISION = "1060872099223f442448b5769f0685e58861c1e3"
LEVELS = ("Soft", "Regular", "Semi-Strict", "Strict", "Very-Strict", "Uber-Strict", "Uber-Plus-Strict")
DIGESTS = (
    "ebc10c832c4baaccacd0e84a24572ca249bb93f8f5f58c63055a122309cce9dd",
    "66711a231cd3a21447fdc88d683dedecfdd29ff627af45b2eed6aae1dc73438d",
    poe2brain.FILTER_SHA,
    "3d39166363c524f80b3b14346dca647bbc41a6f8a64313217a48b37f380e5efe",
    "b926622773b2a58b96773d87eb7babcdc4c7ed0c4bd80c1caa260af4e3427206",
    "855678a8286448ee0364ef5d6d150bf3dc5ec378a519f320cd24a89e1ece46f7",
    "232e1d8dc095526b2e8617b1497813119374f6e245bcb24f7876140895204493",
)


def source(level):
    i = LEVELS.index(level)
    if i == 2:
        return poe2brain.FILTER, poe2brain.FILTER_SHA
    return poe2brain.DATA / f"NeverSink-{level}.filter", DIGESTS[i]


def sources():
    root = f"https://raw.githubusercontent.com/NeverSinkDev/NeverSink-Filter-for-PoE2/{REVISION}"
    for i, level in enumerate(LEVELS):
        yield (*source(level), f"{root}/NeverSink%27s%20filter%202%20-%20{i}-{level.upper()}.filter")
