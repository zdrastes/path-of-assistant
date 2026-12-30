"""Names the stackable items in a stash or inventory screenshot by comparing each cell with the game's own icons.

A language model reads tooltips well but guesses small icons: it took Uncut Gems for maps. The trade site lists every
currency, rune, essence, gem and fragment with its icon, so the grid is found in the picture, each cell is compared with
all icons, and the stack size and the Roman numeral (gem level, Greater / Perfect orbs) are read from their own corners.
Gear has no fixed icon there and stays unnamed. Everything runs locally; only the icons are downloaded, once.
"""

from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

import httpx

from app.tools.trade import HEADERS, TRADE_DATA_URL

try:
    import numpy as np
    from PIL import Image
except ImportError:  # an old install whose packages were not updated: the screenshot is read by the model alone
    np = None
    Image = None

logger = logging.getLogger(__name__)

ICON_HOST = "https://web.poecdn.com"
CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "item_icons"
CACHE_TTL_S = 7 * 24 * 3600
N = 48  # side a cell is compared at
ICON_IN_CELL = 0.965  # the 64 px icon in a cell of the game's grid
CELL_COLOR = (5, 5, 30)
MIN_PITCH, MAX_PITCH = 24, 140  # cell size in the picture
SURE = 0.80  # similarity of an icon that is certainly the right kind
MIN_SCORE = 0.70
CLOSE = 0.05
TINT = 0.3
SHORTLIST = 40
SAME = 0.02  # icons closer than this cannot be told apart in this picture
MIN_CELLS = 4
READABLE = 34  # smaller cells have numbers too blurred to trust
WHITE = (165, 135, 105)  # how bright the signs of the numbers are at least
MAX_SIDE = 8192
PAD = 24
MARGIN = 6
COARSE = 4
MAX_HEIGHT = 1440  # larger pictures are scaled down: their cells are big enough
SMALL_SIDE = 1100
_GLYPHS_PATH = Path(__file__).with_name("stash_glyphs.json")



class Library(NamedTuple):
    names: list[list[str]]  # of each icon; several items can share one
    full: Any  # the icons ready to compare
    coarse: Any  # the same at a quarter of the size, for the many tries that find the place
    tint: Any  # their colour without brightness: essences differ in nothing else


_lock = threading.Lock()
_library: tuple[Library, float] | None = None
_glyphs: dict[str, Any] | None = None


# --- Icons -------------------------------------------------------------------------------------------------------


def _fetch(client: httpx.Client, url: str) -> bytes | None:
    for _ in range(2):
        try:
            response = client.get(url)
            if response.status_code == 200:
                return response.content
        except httpx.HTTPError:
            continue
    return None


def _icon_array(data: bytes) -> Any | None:
    """The icon as it sits in a cell: N x N, RGBA."""
    try:
        icon = Image.open(io.BytesIO(data)).convert("RGBA")
    except (OSError, ValueError):
        return None
    scale = ICON_IN_CELL * N / max(icon.size)
    small = icon.resize((max(1, round(icon.width * scale)), max(1, round(icon.height * scale))), Image.LANCZOS)
    cell = Image.new("RGBA", (N, N))
    cell.paste(small, ((N - small.width) // 2, (N - small.height) // 2))
    return np.asarray(cell)


def _download(old: dict[str, Any]) -> tuple[dict[str, list[str]], dict[str, Any]] | None:
    """({icon path: names}, {icon path: array}); icons in ``old`` are not asked for again."""
    with httpx.Client(headers=HEADERS, timeout=20, follow_redirects=True) as client:
        listing = _fetch(client, TRADE_DATA_URL.format(kind="static"))
        try:
            groups = json.loads(listing or b"")["result"]
        except (ValueError, KeyError, TypeError):
            return None
        names: dict[str, list[str]] = {}
        for group in groups:
            for entry in group.get("entries") or []:
                if entry.get("image") and entry.get("text"):
                    names.setdefault(entry["image"], []).append(entry["text"])
        wanted = [path for path in names if path not in old]
        with ThreadPoolExecutor(8) as pool:
            fetched = dict(zip(wanted, pool.map(lambda path: _fetch(client, ICON_HOST + path), wanted)))
    icons = {path: old[path] for path in names if path in old}
    for path, data in fetched.items():
        array = _icon_array(data) if data else None
        if array is not None:
            icons[path] = array
    return names, icons


def _read_cache() -> tuple[dict[str, list[str]], dict[str, Any], float] | None:
    try:
        meta = json.loads((CACHE_DIR / "icons.json").read_text(encoding="utf-8"))
        arrays = np.load(CACHE_DIR / "icons.npz", allow_pickle=False)["icons"]
        if len(arrays) != len(meta["paths"]):
            return None
        return meta["names"], dict(zip(meta["paths"], arrays)), float(meta["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_cache(names: dict[str, list[str]], icons: dict[str, Any], stamp: float) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(CACHE_DIR / "icons.npz", icons=np.stack(list(icons.values())))
        meta = {"fetched_at": stamp, "paths": list(icons), "names": names}
        (CACHE_DIR / "icons.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        logger.warning("The item icons could not be saved: %s", exc)


def _prepare(names: dict[str, list[str]], icons: dict[str, Any]) -> Library:
    rgba = np.stack(list(icons.values())).astype(np.float32)
    alpha = rgba[..., 3:] / 255
    cells = rgba[..., :3] * alpha + np.array(CELL_COLOR, np.float32) * (1 - alpha)
    return Library([names.get(path) or ["?"] for path in icons], _normal(cells), _normal(_small(cells)), _tint(_small(cells)))


def icon_library() -> Library | None:
    """The icons. Downloads them the first time and looks for new ones weekly."""
    global _library
    if np is None:
        return None
    with _lock:
        now = time.time()
        if _library and now - _library[1] < CACHE_TTL_S:
            return _library[0]
        cached = _read_cache()
        if not cached or now - cached[2] >= CACHE_TTL_S:
            fresh = _download(cached[1] if cached else {})
            if fresh and fresh[1]:
                # Many icons missing (a break in the connection): use what there is, ask again next time
                stamp = now if len(fresh[1]) >= 0.95 * len(fresh[0]) else 0.0
                _write_cache(*fresh, stamp)
                cached = (*fresh, now)
        if not cached:
            return _library[0] if _library else None
        _library = (_prepare(cached[0], cached[1]), now)
        return _library[0]


# --- Comparing ---------------------------------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _points(size: int) -> Any:
    """Which points of a cell are compared: not the corners with the stack size and the Roman numeral."""
    use = np.ones((N, N), bool)
    use[:18, :36] = False  # The third stack digit (e.g. 180) can extend well past the midpoint.
    use[33:, 21:] = False
    step = N // size
    return np.nonzero(use[::step, ::step].ravel())[0]


def _normal(cells: Any) -> Any:
    points = cells.reshape(len(cells), -1, 3)[:, _points(cells.shape[1])]
    flat = (points - points.mean((1, 2), keepdims=True)).reshape(len(cells), -1)
    return flat / (np.linalg.norm(flat, axis=1, keepdims=True) + 1e-6)


def _small(cells: Any) -> Any:
    return cells.reshape(len(cells), N // COARSE, COARSE, N // COARSE, COARSE, 3).mean((2, 4))


def _tint(cells: Any) -> Any:
    points = cells.reshape(len(cells), -1, 3)[:, _points(cells.shape[1])]
    gray = points.mean(2, keepdims=True)
    return (points - gray).reshape(len(cells), -1) / (gray.sum((1, 2)) + 1e-6)[:, None]


# --- Grid --------------------------------------------------------------------------------------------------------


def _ridges(gray: Any, axis: int) -> Any:
    """How much each column (axis 1) or row (axis 0) looks like a thin line brighter than both its sides."""
    lines = np.moveaxis(gray, axis, 0)
    out = np.zeros_like(lines)
    out[3:-3] = np.clip(np.minimum(lines[3:-3] - lines[:-6], lines[3:-3] - lines[6:]), 0, 25)
    return out.mean(1)


def _comb(profile: Any, pitch: float, lines: int) -> tuple[float, float]:
    """(strength, first line) of the best run of ``lines`` lines ``pitch`` apart; a panel seldom fills the picture."""
    count = int((len(profile) - 2) // pitch)
    lines = min(lines, count)
    if lines < 3:
        return 0.0, 0.0
    phases = np.arange(0, pitch, 0.5)
    low = (phases[:, None] + np.arange(count)[None] * pitch).astype(int)
    # Capped: one strong edge must not pass for a grid
    values = np.minimum(np.maximum(profile[low], profile[low + 1]), 4 * profile.mean() + 0.1)
    sums = np.cumsum(np.pad(values, ((0, 0), (1, 0))), axis=1)
    strength = (sums[:, lines:] - sums[:, :-lines]).max(1) / lines
    best = int(strength.argmax())
    return float(strength[best]), float(phases[best])


def _grids(gray: Any) -> list[tuple[float, float, float]]:
    """Likely grids as (pitch, x, y); the comparison with the icons decides."""
    columns, rows = _ridges(gray, 1), _ridges(gray, 0)
    out: list[tuple[float, float, float]] = []
    for across, down in ((13, 13), (13, 6)):  # a stash tab has 12 x 12 cells, the inventory 12 x 5
        found = []
        for pitch in np.arange(MIN_PITCH, min(MAX_PITCH, min(gray.shape) / 2), 0.1):
            (a, x), (b, y) = _comb(columns, pitch, across), _comb(rows, pitch, down)
            found.append((min(a, b), float(pitch), x, y))
        found.sort(reverse=True)
        chosen = 0
        for _, pitch, _x, _y in found:
            for part in (1, 2, 3):  # every second line is as regular as every line
                size = pitch / part
                if size < MIN_PITCH:
                    continue
                grid = (size, _comb(columns, size, across)[1], _comb(rows, size, down)[1])
                if any(abs(size - o[0]) < 0.25 and abs(grid[1] - o[1]) < 3 and abs(grid[2] - o[2]) < 3 for o in out):
                    continue
                out.append(grid)
                chosen += 1
            if chosen >= 8:
                break
    return out


class Sheet(NamedTuple):
    """The picture scaled so that a cell of the grid is N wide, with ``MARGIN`` around it to try small moves."""

    pixels: Any
    blurred: Any  # each point the mean of the COARSE x COARSE points from it on
    cells: list[tuple[int, int]]  # (row, column) of those that hold something


def _sheet(image: Any, grid: tuple[float, float, float]) -> tuple[Sheet, tuple[float, float, float]]:
    pitch, x0, y0 = grid
    edge = MARGIN * pitch / N
    # The padding is wider than the part of a cell left out here
    x0, y0 = (x0 if x0 >= edge else x0 + pitch), (y0 if y0 >= edge else y0 + pitch)
    columns, rows = int((image.width - x0 - edge) // pitch), int((image.height - y0 - edge) // pitch)
    if columns < 1 or rows < 1:
        return Sheet(None, None, []), (pitch, x0, y0)
    box = (x0 - edge, y0 - edge, x0 + columns * pitch + edge, y0 + rows * pitch + edge)
    scaled = image.resize((columns * N + 2 * MARGIN, rows * N + 2 * MARGIN), Image.BICUBIC, box=box)
    pixels = np.asarray(scaled, dtype=np.float32)
    gray = pixels.mean(2)
    cells = []
    for row in range(rows):
        for column in range(columns):
            top, left = MARGIN + row * N, MARGIN + column * N
            if gray[top + 8 : top + 40, left + 8 : left + 40].std() > 11:
                cells.append((row, column))
    sums = np.pad(pixels, ((1, 0), (1, 0), (0, 0))).cumsum(0, dtype=np.float64).cumsum(1)
    k = COARSE
    blurred = (sums[k:, k:] - sums[:-k, k:] - sums[k:, :-k] + sums[:-k, :-k]) / k**2
    return Sheet(pixels, blurred.astype(np.float32), cells), (pitch, x0, y0)


def _look(sheet: Sheet, cell: tuple[int, int], dx: int, dy: int) -> Any:
    top, left = MARGIN + cell[0] * N + dy, MARGIN + cell[1] * N + dx
    return sheet.pixels[top : top + N, left : left + N]


def _coarse_looks(sheet: Sheet, places: list[tuple[int, int, int, int]]) -> Any:
    """The (row, column, dx, dy) cells at a quarter of their size."""
    at = np.array(places)
    steps = np.arange(0, N, COARSE)
    rows = (MARGIN + at[:, 0] * N + at[:, 3])[:, None, None] + steps[None, :, None]
    columns = (MARGIN + at[:, 1] * N + at[:, 2])[:, None, None] + steps[None, None, :]
    return sheet.blurred[rows, columns]


def _icon_scores(sheet: Sheet, library: Library, dx: int, dy: int) -> Any:
    """How much each cell looks like the icon nearest to it, with the grid moved by dx, dy."""
    looks = _coarse_looks(sheet, [(row, column, dx, dy) for row, column in sheet.cells])
    return (_normal(looks) @ library.coarse.T).max(1)


def _find_grid(image: Any, library: Library) -> tuple[float, float, float] | None:
    """The grid whose cells look like icons, moved to where they do best."""

    def fit(sheet: Sheet, moves: list[tuple[int, int]]) -> tuple[float, tuple[int, int], int]:
        best = (0.0, (0, 0), 0)
        for move in moves:
            scores = _icon_scores(sheet, library, *move)
            best = max(best, (float(np.clip(scores - MIN_SCORE, 0, None).sum()), move, int((scores >= SURE).sum())))
        return best

    rough = []
    for number, candidate in enumerate(_grids(np.asarray(image.convert("L"), dtype=np.float32))):
        sheet, grid = _sheet(image, candidate)
        if len(sheet.cells) >= MIN_CELLS:
            score, move, _ = fit(sheet, [(x, y) for x in (-3, 0, 3) for y in (-3, 0, 3)])
            rough.append((score, number, move, sheet, grid))
    rough.sort(key=lambda found: -found[0])
    best = (0.0, None)
    for _, _, (x, y), sheet, (pitch, x0, y0) in rough[:4]:
        near = [(x + a, y + b) for a in (-2, -1, 0, 1, 2) for b in (-2, -1, 0, 1, 2)]
        score, move, sure = fit(sheet, near)
        if sure >= MIN_CELLS and score > best[0]:
            best = (score, (pitch, x0 + move[0] * pitch / N, y0 + move[1] * pitch / N))
    return best[1]


# --- Digits and Roman numerals -----------------------------------------------------------------------------------


def _shapes(corner: Any, bright: int) -> list[tuple[int, int, int, int, Any]]:
    """White signs of a corner, left to right: (left, top, width, height, picture)."""
    white = np.asarray(corner, dtype=np.float32).min(2) > bright
    seen = np.zeros_like(white)
    out = []
    height, width = white.shape
    for y0, x0 in zip(*np.nonzero(white)):
        if seen[y0, x0]:
            continue
        stack, points = [(int(y0), int(x0))], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            points.append((y, x))
            for ny in range(max(0, y - 1), min(height, y + 2)):
                for nx in range(max(0, x - 1), min(width, x + 2)):
                    if white[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        ys, xs = np.array(points).T
        sign = np.zeros((ys.max() - ys.min() + 1, xs.max() - xs.min() + 1), np.uint8)
        sign[ys - ys.min(), xs - xs.min()] = 255
        out.append((int(xs.min()), int(ys.min()), sign.shape[1], sign.shape[0], sign))
    return sorted(out, key=lambda s: s[0])


def _sign_vector(sign: Any) -> Any:
    """A sign 16 high in a 16 x 16 field, its proportions kept."""
    width = max(1, min(16, round(sign.shape[1] * 16 / sign.shape[0])))
    field = np.zeros((16, 16), np.float32)
    left = (16 - width) // 2
    field[:, left : left + width] = np.asarray(Image.fromarray(sign).resize((width, 16), Image.BILINEAR), dtype=np.float32) / 255
    return field


def _corner_signs(image: Any, x: float, y: float, pitch: float, corner: str, bright: int = WHITE[0]) -> list[Any]:
    """The signs of the stack size (``count``) or of the numeral (``level``) of the cell at x, y."""
    box, line = (((0, 0.0, 0.75, 0.38), (0.05, 0.3))) if corner == "count" else (((0.3, 0.6, 1.0, 0.97), (0.62, 0.92)))
    big = 4 * 52.6 / pitch  # the font is read at one size
    x1, y1, x2, y2 = (x + box[0] * pitch, y + box[1] * pitch, x + box[2] * pitch, y + box[3] * pitch)
    patch = image.resize((round((x2 - x1) * big), round((y2 - y1) * big)), Image.BICUBIC, box=(x1, y1, x2, y2))
    return _shapes(patch, bright)


def _load_glyphs() -> dict[str, Any]:
    """The game font's digits and I, V, X as 16 x 16 pictures (rows of hexadecimal brightness)."""
    global _glyphs
    if _glyphs is None:
        raw = json.loads(_GLYPHS_PATH.read_text(encoding="utf-8"))
        _glyphs = {sign: np.array([[int(c, 16) / 15 for c in line] for line in rows], np.float32) for sign, rows in raw.items()}
    return _glyphs


def _read_sign(sign: Any, allowed: str) -> str | None:
    vector = _sign_vector(sign)
    scores = {
        char: float((vector * glyph).sum() / (np.linalg.norm(vector) * np.linalg.norm(glyph) + 1e-6))
        for char, glyph in _load_glyphs().items() if char in allowed
    }
    first, second = sorted(scores, key=scores.get, reverse=True)[:2]
    return first if scores[first] >= 0.8 and scores[first] - scores[second] >= 0.03 else None


def _read_count(image: Any, x: float, y: float, pitch: float, bright: int) -> int | None:
    digits, end, line = "", None, (0, 0)
    for left, top, width, height, sign in _corner_signs(image, x, y, pitch, "count", bright):
        # Every digit fills the line of a 0, some reach above or below it. What does not is a bright part of the icon
        fills = end is None or (top - line[0] <= 4 and line[1] - (top + height) <= 4)
        if not (34 <= height <= 53 and width >= 9 and 14 <= top <= 42 and fills):
            # A broken digit, or one grown together with the icon: better no number than half of it
            if end is not None and -2 <= left - end <= 12 and fills:
                return None
            continue
        if (end is None and left > 44) or (end is not None and left - end > 12):
            break
        char = _read_sign(sign, "0123456789")
        if char is None:
            return None
        digits, end = digits + char, left + width
        line = (top + height - 39, top + height) if char in "68" else (top, top + 39)
    return int(digits) if digits and digits[0] != "0" else None


def _first(read: Any, *where: Any) -> int | None:
    """The number at the first brightness that gives one: thin strokes of a small picture are not quite white."""
    return next((value for bright in WHITE if (value := read(*where, bright))), None)


def _roman(text: str) -> int | None:
    values = {"I": 1, "V": 5, "X": 10}
    total = sum(-values[a] if values[a] < values[b] else values[a] for a, b in zip(text, text[1:] + "I")) if text else 0
    ones = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"]
    return total if total and "X" * (total // 10) + ones[total % 10] == text else None


def _read_level(image: Any, x: float, y: float, pitch: float, bright: int) -> int | None:
    """The Roman numeral in the lower right corner; read from the right, where it ends at the cell's edge."""
    text, start = "", None
    for left, top, width, height, sign in reversed(_corner_signs(image, x, y, pitch, "level", bright)):
        if not (37 <= height <= 50 and width >= 5 and 6 <= top <= 26):
            if start is not None and -2 <= start - (left + width) <= 14 and height >= 14 and width >= 4 and 20 <= top + height / 2 <= 54:
                return None
            continue
        if (start is None and left + width < 112) or (start is not None and start - (left + width) > 14):
            break
        char = "I" if width <= 14 else _read_sign(sign, "VX")
        if char is None:
            return None
        text, start = char + text, left
    return _roman(text)


# --- Result ------------------------------------------------------------------------------------------------------

_LEVEL_RE = re.compile(r"\s*\(Level \d+\)$")


def _name(names: list[str], level: int | None, readable: bool = True) -> str:
    """The item among those that share one icon: the numeral tells the gem level, or Greater and Perfect orbs."""
    if any(_LEVEL_RE.search(name) for name in names):
        base = next(_LEVEL_RE.sub("", name) for name in names if _LEVEL_RE.search(name))
        return f"{base} (Level {level})" if level else f"{base} (level not readable)"
    if len(names) == 1:
        return names[0]
    if not readable or not any(name.startswith(("Greater ", "Perfect ")) for name in names):
        return " or ".join(names[:3])  # two Ancient Runes can have the very same picture
    wanted = {2: "Greater ", 3: "Perfect "}.get(level or 1)
    for name in names:
        if (wanted and name.startswith(wanted)) or (not wanted and not name.startswith(("Greater ", "Perfect "))):
            return name
    return " or ".join(names[:3])


def read_image(data: bytes) -> dict[str, Any] | None:
    """What the grid cells of a screenshot hold: ``{"cells", "unknown"}``; None without a readable grid.

    A cell is ``{"row", "column", "name", "count"}``, with ``or`` naming what looks the same at this size;
    ``unknown`` lists the (row, column) of cells that hold something else.
    """
    if np is None:
        return None
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    if min(image.size) < 3 * MIN_PITCH or max(image.size) > MAX_SIDE:
        return None
    if image.height > MAX_HEIGHT:
        image = image.resize((round(image.width * MAX_HEIGHT / image.height), MAX_HEIGHT), Image.LANCZOS)
    # The stash is at the left of a full screenshot and the inventory at the right, each with its own grid
    parts = [(0, 0, image.width, image.height)]
    if image.height >= 700 and image.width > 1.35 * image.height:
        side = round(image.height * 0.64)
        parts = [(0, 0, side, image.height), (image.width - side, 0, image.width, image.height)]
    library = icon_library()
    if library is None:
        return None
    found = []
    for box in parts:
        # Room around the picture: a grid may start at its very edge
        part = Image.new("RGB", (box[2] - box[0] + 2 * PAD, box[3] - box[1] + 2 * PAD))
        part.paste(image.crop(box), (PAD, PAD))
        zoom = 1
        grid = _find_grid(part, library)
        if grid is None and max(part.size) <= SMALL_SIDE:  # a quad tab's cells are half as big
            zoom = 2
            part = part.resize((part.width * 2, part.height * 2), Image.LANCZOS)
            grid = _find_grid(part, library)
        if grid:
            found.append((part, grid, grid[0] / zoom))
    cells: list[dict[str, Any]] = []
    unknown: list[tuple[int, int]] = []
    for number, (part, grid, real_pitch) in enumerate(found, 1):
        read, missed = _read_grid(part, grid, library, real_pitch)
        if len(read) >= MIN_CELLS:
            unknown += missed
            cells += [{**cell, "grid": number} for cell in read] if len(found) > 1 else read
    return {"cells": cells, "unknown": unknown} if cells else None


def _read_grid(image: Any, grid: tuple[float, float, float], library: Library, real_pitch: float,
               *, counts: bool = True) -> tuple[list[dict[str, Any]], list[tuple[int, int]]]:
    sheet, (pitch, x0, y0) = _sheet(image, grid)
    out, missed = [], []
    shifts = [(dx, dy) for dx in range(-2, 3) for dy in range(-2, 3)]
    for row, column in sheet.cells:
        x, y = x0 + column * pitch, y0 + row * pitch
        rough = _normal(_coarse_looks(sheet, [(row, column, dx, dy) for dx, dy in shifts])) @ library.coarse.T
        near = np.argsort(-rough.max(0))[:SHORTLIST]
        looks = np.stack([_look(sheet, (row, column), *shifts[k]) for k in np.argsort(-rough.max(1))[:6]])
        scores = _normal(looks) @ library.full[near].T
        place = int(scores.max(1).argmax())
        best = scores[place]
        top = float(best.max())
        if top < SURE:  # something without an icon in the list, like a ring: no guess
            missed.append((row, column))
            continue
        # Icons of one drawing in several colours score almost the same: their colour decides
        tint = np.abs(library.tint[near] - _tint(_small(looks[place : place + 1]))).sum(1)
        rated = np.where(best >= top - CLOSE, best - TINT * tint, -1.0)
        order = np.argsort(-rated)[:6]
        level = _first(_read_level, image, x, y, pitch) if real_pitch >= READABLE else None
        labels = list(dict.fromkeys(_name(library.names[near[k]], level, real_pitch >= READABLE) for k in order if rated[order[0]] - rated[k] <= SAME))
        cell: dict[str, Any] = {"row": row + 1, "column": column + 1, "name": labels[0], "score": round(top, 2)}
        if len(labels) > 1:
            cell["or"] = labels[1:]
        if counts and real_pitch >= READABLE and (count := _first(_read_count, image, x, y, pitch)):
            cell["count"] = count
        out.append(cell)
    # A full screenshot has much more around the tab: only what lies between the named items is part of it
    if out:
        rows, columns = [c["row"] - 1 for c in out], [c["column"] - 1 for c in out]
        missed = [m for m in missed if min(rows) <= m[0] <= max(rows) and min(columns) <= m[1] <= max(columns)]
        # Count rows and columns from the first one that holds something
        for cell in out:
            cell["row"] -= min(rows)
            cell["column"] -= min(columns)
        missed = [(r - min(rows) + 1, c - min(columns) + 1) for r, c in missed]
    return out, missed


def describe(images: list[bytes]) -> str:
    """The items of the screenshots as a block for the prompt; empty when none shows a stash or inventory grid."""
    blocks = []
    for number, data in enumerate(images, 1):
        try:
            read = read_image(data)
        except Exception:  # a picture must never stop the answer
            logger.exception("The items of a screenshot could not be read")
            continue
        if not read:
            continue
        totals: dict[str, list[int]] = {}
        unread: dict[str, int] = {}
        for cell in read["cells"]:
            name = " or ".join([cell["name"], *cell.get("or", [])])
            if "count" not in cell and "Uncut" not in name:
                unread[name] = unread.get(name, 0) + 1
                continue
            total = totals.setdefault(name, [0, 0])
            total[0] += cell.get("count") or 1
            total[1] += 1
        lines = [f"- {count}x {name}" + (f" in {stacks} stacks" if stacks > 1 else "") for name, (count, stacks) in sorted(totals.items())]
        lines += [
            f"- ?x {name}: the size of {stacks} stack(s) was not readable, look at the picture for it" for name, stacks in sorted(unread.items())
        ]
        if read["unknown"]:
            lines.append("- Not recognised, look at them yourself (row, column): " + ", ".join(f"({r}, {c})" for r, c in read["unknown"][:40]))
        blocks.append(f"Screenshot {number}:\n" + "\n".join(lines))
    if not blocks:
        return ""
    return (
        "### ITEMS IN THE SCREENSHOT(S)\n"
        "Read by comparing every cell with the game's own item icons, with the stack sizes. Trust these names and numbers over what you see in "
        "the picture, copy each number exactly (group only items of the same number), and never call one of them unreadable. `A or B` looks the same in the picture: name "
        "both. Gear is not in this list. Asked what here improves an item, go through everything that can change it, not only runes: "
        "quality currency (Armourer's Scrap for armour, Blacksmith's Whetstone for martial weapons), Artificer's Orb for one more socket, then runes "
        "for every socket, and give the item's own numbers before and after.\n" + "\n\n".join(blocks)
    )
