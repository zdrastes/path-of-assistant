"""Read-only local panel analysis. Grid coordinates are zero-based, relative to the tab."""
from collections import Counter
from functools import lru_cache
import time

from app import stash_reader as sr

np = sr.np


@lru_cache(maxsize=1)
def _load(stamp):
    cached = sr._read_cache()
    if cached and cached[1]:
        return sr._prepare(cached[0], cached[1])


def _library():
    # icon_library() can download thousands of files. Never call it in the capture path.
    try:
        return _load((sr.CACHE_DIR / "icons.json").stat().st_mtime_ns)
    except OSError:
        return None


def fits(grid, w, h):
    """Unknown and clipped cells are unavailable. Area alone is not sufficient."""
    return bool(grid and w > 0 and h > 0 and any(
        all(row[x:x+w] == "."*w for row in grid[y:y+h])
        for y in range(len(grid)-h+1) for x in range(len(grid[0])-w+1)))


def match_offers(items, offers, now=None):
    """Never infer identity solely from size, price or identical icons."""
    now = time.time() if now is None else now
    entries = offers.items() if isinstance(offers, dict) else ((o.get("id"), o) for o in offers)
    available = [(key, o) for key, o in entries if key and not o.get("sold") and not o.get("missing")
                 and (o.get("indexed") or 0) <= now and 0 <= now-(o.get("seen") or 0) <= 1800]
    groups = []
    for item in items:
        candidates = []
        for key, o in available:
            base = (o.get("base") or "").casefold()
            shape = (o.get("w"), o.get("h"))
            if not all(shape) and base.endswith((" ring", " amulet", " jewel")):
                shape = (1, 1)
            if all(shape) and shape != (item["w"], item["h"]):
                continue
            if item.get("base"):
                if item["base"].casefold() != base:
                    continue
            elif not all(shape):
                continue
            candidates.append(key)
        groups.append(candidates)
    uses = Counter(key for keys in groups for key in keys)
    out = []
    for item, keys in zip(items, groups):
        if len(keys) == 1 and uses[keys[0]] == 1 and item.get("base"):
            out.append(dict(item, match="matched", offer_id=keys[0]))
        else:
            out.append(dict(item, match="ambiguous" if keys else "unknown"))
    return out


def _lines(gray):
    # A thin raised frame is brighter than pixels on either side. Require continuous
    # support along the edge rather than trusting isolated bright tooltip text.
    edges = np.zeros_like(gray, dtype=bool)
    edges[:, 3:-3] = gray[:, 3:-3] > np.maximum(gray[:, 1:-5], gray[:, 5:-1]) + 6
    return edges


def _lattice(edges):
    """Find the outer boundaries of a full 12x12 tab, allowing missing inner seams."""
    strength = edges.mean(0)
    peaks = np.flatnonzero((strength > .055) & (strength >= np.roll(strength, 1))
                            & (strength > np.roll(strength, -1)))
    peaks = np.sort(peaks[np.argsort(-strength[peaks])[:40]])
    if len(peaks) < 10:
        return []
    start, end = np.triu_indices(len(peaks), 1)
    sizes = (peaks[end]-peaks[start])/12
    good = (sizes >= sr.MIN_PITCH) & (sizes <= sr.MAX_PITCH)
    start, end, sizes = peaks[start[good]], peaks[end[good]], sizes[good]
    positions = np.rint(start[:, None]+sizes[:, None]*np.arange(13)).astype(int)
    support = np.maximum.reduce([strength[positions+i] for i in (-1, 0, 1)])
    scores = np.minimum(support, .4).sum(1)
    return [(float(scores[i]), int(start[i]), float(sizes[i])) for i in np.argsort(-scores)[:8]
            if (support[i] > .055).sum() >= 10]


def _edge(edges, x, y, size):
    return edges[y+3:y+size-3, x-2:x+3].any(1).mean() > .5


def _isolated(horizontal, vertical):
    """Non-uniform currency tabs: look for independent framed squares."""
    boxes = []
    # Runs of raised horizontal borders. Breaks of 1–2 pixels are tolerated.
    runs = horizontal | np.roll(horizontal, 1, 1) | np.roll(horizontal, 2, 1)
    ys, xs = np.nonzero(np.diff(np.pad(runs, ((0, 0), (1, 1))), axis=1))
    sizes = xs[1::2]-xs[::2]-3
    for i in np.flatnonzero((sizes >= sr.READABLE) & (sizes <= sr.MAX_PITCH)):
        y, x, end = ys[2*i], xs[2*i], xs[2*i+1]
        size = int(end-x-3)
        if x < 3 or y < 3:
            continue
        if y+size+3 >= len(horizontal) or x+size+3 >= len(vertical):
            continue
        if not (_edge(vertical, x, y, size) and _edge(vertical, x+size, y, size)
                and _edge(horizontal.T, y+size, x, size)):
            continue
        if any(abs(x-a) < size*.6 and abs(y-b) < size*.6 for a, b, _ in boxes):
            continue
        boxes.append((int(x), int(y), size))
        if len(boxes) >= 160:
            break
    return boxes


def _read_icon(image, box, library, counts):
    """Re-use the stash reader's matching and check for conflicting digit readings."""
    x, y, size = box
    if library is None or size < sr.READABLE:
        return None
    margin = sr.PAD
    tile = image.crop((x-margin, y-margin, x+size+margin, y+size+margin))
    cells, _ = sr._read_grid(tile, (size, margin, margin), library, size, counts=False)
    if len(cells) != 1 or cells[0].get("or") or " or " in cells[0]["name"]:
        return None
    cell = cells[0]
    if counts:
        values = {sr._read_count(tile, margin, margin, size, b) for b in sr.WHITE} - {None}
        if len(values) == 1:
            cell["count"] = values.pop()
    if cell["name"] == "?" or "level not readable" in cell["name"]:
        return None
    return cell


def _rectangles(grid, right, bottom):
    cells = {(x, y) for y, row in enumerate(grid) for x, code in enumerate(row) if code == "#"}
    while cells:
        stack, group = [cells.pop()], set()
        while stack:
            x, y = stack.pop()
            group.add((x, y))
            for a, b in ((x+1, y), (x, y+1), (x-1, y), (x, y-1)):
                if (a, b) in cells and not (right[y][min(x, a)] if a != x else bottom[min(y, b)][x]):
                    cells.remove((a, b))
                    stack.append((a, b))
        xs, ys = zip(*group)
        x, y = min(xs), min(ys)
        w, h = max(xs)-x+1, max(ys)-y+1
        if w*h == len(group) and w <= 2 and h <= 4:
            yield dict(x=x, y=y, w=w, h=h)
        else:
            for a, b in group:
                grid[b][a] = "?"


def read_panel(image, label):
    result = dict(layout="unsupported", balances={}, rejected=0, grid=[], items=[], fits_2x3=False)
    if (label not in ("stash", "merchant") or np is None
            or min(image.size) < sr.READABLE or max(image.size) > sr.MAX_SIDE):
        return result
    if image.height > sr.MAX_HEIGHT:
        image = image.resize((round(image.width*sr.MAX_HEIGHT/image.height), sr.MAX_HEIGHT))
    image = image.convert("RGB")
    gray = np.asarray(image.convert("L"), np.float32)
    vertical, horizontal = _lines(gray), _lines(gray.T)
    columns, rows = _lattice(vertical), _lattice(horizontal)
    layout = max(((a+b, x, y, p, q) for a, x, p in columns for b, y, q in rows
                  if abs(p-q) < .35), default=None)
    library = _library()
    checks = []
    if layout:
        _, left, top, p, q = layout
        grid, right, bottom = [], [], []
        for r in range(12):
            grid.append([])
            right.append([])
            bottom.append([])
            for c in range(12):
                x, y = round(left+p*c), round(top+q*r)
                size = round(p)
                tile = gray[y+3:y+size-3, x+3:x+size-3]
                right[-1].append(_edge(vertical, round(left+p*(c+1)), y, size))
                bottom[-1].append(_edge(horizontal, round(top+q*(r+1)), x, size))
                enclosed = (right[-1][-1] and bottom[-1][-1] and _edge(vertical, x, y, size)
                            and _edge(horizontal, y, x, size))
                if tile.std() < 7 and tile.max() < 52:
                    state = "." if enclosed and tile.mean() < 20 else "?"
                else:
                    state = "#" if tile.std() > 10 else "?"
                grid[-1].append(state)
        items = sorted(_rectangles(grid, right, bottom), key=lambda o: (o["y"], o["x"]))
        result.update(layout=label+"-12x12", grid=["".join(row) for row in grid], items=items)
        result["fits_2x3"] = fits(result["grid"], 2, 3)
        result["rejected"] = sum(row.count("?") for row in grid)
        for obj in items:
            if obj["w"] == obj["h"] == 1:
                checks.append(((round(left+p*obj["x"]), round(top+q*obj["y"]), round(p)), obj))
    elif label == "stash":
        boxes = _isolated(horizontal.T, vertical)
        if len(boxes) >= 3:
            result["layout"] = "currency"
            checks = [(box, {}) for box in boxes if gray[box[1]+3:box[1]+box[2]-3,
                                                        box[0]+3:box[0]+box[2]-3].std() > 10]
    blocked = set()
    for box, obj in checks:
        cell = _read_icon(image, box, library, label == "stash")
        if not cell:
            if label == "stash":
                result["rejected"] += 1
            continue
        name = cell["name"]
        obj["base"] = name
        if label == "stash" and ("Orb" in name or name.endswith((" Catalyst", " Prism", " Whetstone", " Scrap"))):
            if cell.get("count"):
                result["balances"][name] = result["balances"].get(name, 0) + cell["count"]
            else:
                result["rejected"] += 1
                blocked.add(name)
    for name in blocked:
        result["balances"].pop(name, None)
    return result
