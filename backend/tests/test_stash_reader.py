"""Stash screenshots: items are named by their icons, with stack sizes and gem levels."""

import asyncio
import io

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from app import agent, stash_reader  # noqa: E402

CELL = 52.6
NAMES = [
    ["Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb"], ["Uncut Skill Gem (Level 1)", "Uncut Skill Gem (Level 2)"],
    ["Storm Rune"], ["Iron Rune"], ["Verisium"], ["Vaal Orb"], ["Chaos Orb"], ["Divine Orb"],
    ["Essence of Ice"], ["Essence of Flames"],
]


def _icon(seed, size=64):
    """A round icon with a pattern of its own."""
    rng = np.random.default_rng(seed)
    pattern = np.asarray(Image.fromarray(rng.integers(20, 255, (7, 7, 3), np.uint8)).resize((size, size), Image.BICUBIC))
    y, x = np.mgrid[:size, :size] - size / 2
    alpha = ((x**2 + y**2 < (size * 0.46) ** 2) * 255).astype(np.uint8)
    return np.dstack([pattern, alpha])


def _png(array):
    out = io.BytesIO()
    Image.fromarray(array).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def icons(monkeypatch):
    raw = [_icon(k) for k in range(8)]
    # One drawing in two colours, like the essences
    drawing = _icon(50)
    gray = drawing[..., :3].mean(2, keepdims=True)
    for tint in ((0.7, 0.9, 1.4), (1.4, 0.9, 0.7)):
        raw.append(np.dstack([np.clip(gray * np.array(tint), 0, 255).astype(np.uint8), drawing[..., 3]]))
    arrays = {str(k): stash_reader._icon_array(_png(icon)) for k, icon in enumerate(raw)}
    library = stash_reader._prepare({str(k): NAMES[k] for k in range(len(NAMES))}, arrays)
    monkeypatch.setattr(stash_reader, "icon_library", lambda: library)
    return raw


def _write(image, text, x, y, right=False):
    """Signs of the game font, 16 high in the templates and 11 px in the game."""
    glyphs = stash_reader._load_glyphs()
    images = []
    for char in text:
        glyph = np.zeros((16, 16), np.float32) if char == "I" else np.clip(glyphs[char] * 1.6, 0, 1)
        if char == "I":
            glyph[:, 6:9] = 1
        used = np.nonzero(glyph.max(0) > 0.3)[0]
        images.append(Image.fromarray((glyph[:, used[0] : used[-1] + 1] * 255).astype(np.uint8)))
    sized = [i.resize((max(2, round(i.width * 11.5 / 16)), 11), Image.LANCZOS) for i in images]
    if right:
        x -= sum(i.width + 2 for i in sized)
    for sign in sized:
        image.paste((0, 0, 0), (round(x) - 1, y - 1, round(x) + sign.width + 1, y + 12))
        image.paste((255, 255, 255), (round(x), y), sign)
        x += sign.width + 2


def _stash(raw, cells, columns=6, rows=4):
    """A tab with {(row, column): (icon, stack size, numeral)}."""
    image = Image.new("RGB", (round(columns * CELL) + 16, round(rows * CELL) + 16), (3, 3, 3))
    for i in range(columns + 1):
        image.paste((52, 45, 30), (round(8 + i * CELL), 8, round(8 + i * CELL) + 1, round(8 + rows * CELL)))
    for i in range(rows + 1):
        image.paste((52, 45, 30), (8, round(8 + i * CELL), round(8 + columns * CELL), round(8 + i * CELL) + 1))
    for (row, column), (icon, count, numeral) in cells.items():
        x, y = round(8 + (column - 1) * CELL) + 1, round(8 + (row - 1) * CELL) + 1
        image.paste(stash_reader.CELL_COLOR, (x, y, x + 51, y + 51))
        picture = Image.fromarray(raw[icon]).resize((51, 51), Image.LANCZOS)
        image.paste(picture, (x, y), picture)
        if count:
            _write(image, str(count), x + 6, y + 6)
        if numeral:
            _write(image, numeral, x + 48, y + 35, right=True)
    return image


CELLS = {
    (1, 1): (0, 20, ""), (1, 2): (0, 7, ""), (1, 4): (0, 5, "II"), (1, 6): (1, None, "XIV"), (2, 1): (1, None, "IX"), (2, 3): (2, 136, ""),
    (2, 5): (3, 4, ""), (3, 2): (4, 30, ""), (3, 6): (5, 18, ""), (4, 1): (6, 2, ""), (4, 4): (8, 1, ""), (4, 5): (9, 1, ""),
}


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=92)
    return out.getvalue()


def _read(data):
    return {(c["row"], c["column"]): (c["name"], c.get("count")) for c in stash_reader.read_image(data)["cells"]}


EXPECTED = {
    (1, 1): ("Exalted Orb", 20), (1, 2): ("Exalted Orb", 7), (1, 4): ("Greater Exalted Orb", 5), (1, 6): ("Uncut Skill Gem (Level 14)", None),
    (2, 1): ("Uncut Skill Gem (Level 9)", None), (2, 3): ("Storm Rune", 136), (2, 5): ("Iron Rune", 4), (3, 2): ("Verisium", 30),
    (3, 6): ("Vaal Orb", 18), (4, 1): ("Chaos Orb", 2), (4, 4): ("Essence of Ice", 1), (4, 5): ("Essence of Flames", 1),
}


def test_a_stash_tab_is_read_with_stack_sizes_and_levels(icons):
    assert _read(_jpeg(_stash(icons, CELLS))) == EXPECTED


def test_the_stash_and_the_inventory_of_a_full_screenshot_are_read(icons):
    tab, inventory = _stash(icons, CELLS, 12, 12), _stash(icons, CELLS, 12, 5)
    screen = Image.new("RGB", (1920, 1080), (40, 30, 20))
    screen.paste(tab, (14, 130))
    screen.paste(inventory, (1920 - inventory.width - 10, 580))
    cells = stash_reader.read_image(_jpeg(screen.resize((2560, 1440), Image.LANCZOS)))["cells"]
    for grid in (1, 2):
        assert {(c["row"], c["column"]): c["name"] for c in cells if c["grid"] == grid} == {place: name for place, (name, _) in EXPECTED.items()}


def test_an_item_without_an_icon_is_reported_instead_of_guessed(icons):
    out = stash_reader.describe([_jpeg(_stash([*icons, _icon(99)], {**CELLS, (3, 4): (10, None, "")}))])
    assert "- 27x Exalted Orb in 2 stacks" in out and "- 1x Uncut Skill Gem (Level 14)" in out
    assert "Not recognised, look at them yourself (row, column): (3, 4)" in out


def test_other_pictures_give_no_items(icons):
    noise = np.random.default_rng(1).integers(0, 255, (400, 700, 3), np.uint8)
    assert stash_reader.describe([_jpeg(Image.fromarray(noise)), _jpeg(Image.new("RGB", (600, 400))), b"not a picture"]) == ""


def test_roman_numerals():
    read = stash_reader._roman
    assert [read(t) for t in ("I", "IV", "IX", "XIII", "XIV", "XX")] == [1, 4, 9, 13, 14, 20]
    assert read("") is None and read("IIX") is None and read("VX") is None


def test_icons_are_downloaded_once_and_only_new_ones_later(monkeypatch, tmp_path):
    asked = []
    listing = [{"text": "Vaal Orb", "image": "/a.png"}, {"text": "Heading"}]

    def fetch(_client, url):
        asked.append(url)
        if url.endswith("static"):
            return stash_reader.json.dumps({"result": [{"entries": listing}]}).encode()
        return _png(_icon(len(asked)))

    monkeypatch.setattr(stash_reader, "_fetch", fetch)
    monkeypatch.setattr(stash_reader, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(stash_reader, "_library", None)
    assert stash_reader.icon_library().names == [["Vaal Orb"]] and len(asked) == 2
    monkeypatch.setattr(stash_reader, "_library", None)
    assert stash_reader.icon_library().names == [["Vaal Orb"]] and len(asked) == 2
    listing.append({"text": "Chaos Orb", "image": "/b.png"})
    monkeypatch.setattr(stash_reader, "_library", None)
    monkeypatch.setattr(stash_reader, "CACHE_TTL_S", 0)
    assert stash_reader.icon_library().names == [["Vaal Orb"], ["Chaos Orb"]]
    assert [u for u in asked if u.endswith("a.png")] == [stash_reader.ICON_HOST + "/a.png"]


def test_without_the_picture_packages_or_the_icons_the_chat_goes_on(monkeypatch, tmp_path):
    shot = tmp_path / "a.png"
    shot.write_bytes(_png(_icon(1)))
    monkeypatch.setattr(stash_reader, "np", None)
    assert stash_reader.icon_library() is None and asyncio.run(agent._screenshot_items([str(shot)])) == ""
    monkeypatch.undo()
    monkeypatch.setattr(stash_reader, "icon_library", lambda: None)
    assert asyncio.run(agent._screenshot_items([str(shot), str(tmp_path / "gone.png")])) == ""


def test_a_picture_too_small_for_the_numeral_names_every_tier():
    names = NAMES[0]
    assert stash_reader._name(names, 3) == "Perfect Exalted Orb"
    assert stash_reader._name(names, None) == "Exalted Orb"
    assert stash_reader._name(names, None, readable=False) == "Exalted Orb or Greater Exalted Orb or Perfect Exalted Orb"


def test_an_unreadable_stack_size_is_not_counted_as_one(monkeypatch):
    cells = [{"row": 1, "column": 1, "name": "Iron Rune", "count": 4}, {"row": 1, "column": 2, "name": "Iron Rune"}]
    monkeypatch.setattr(stash_reader, "read_image", lambda _data: {"cells": cells, "unknown": []})
    out = stash_reader.describe([b""])
    assert "- 4x Iron Rune\n- ?x Iron Rune: the size of 1 stack(s) was not readable" in out


def test_a_bright_rim_beside_the_digit_does_not_hide_the_stack_size(icons):
    tab = _stash(icons, {**CELLS, (2, 3): (2, 2, "")})
    x, y = round(8 + 2 * CELL), round(8 + 1 * CELL)
    tab.paste((250, 250, 250), (x + 15, y + 9, x + 20, y + 15))
    assert _read(_jpeg(tab))[(2, 3)] == ("Storm Rune", 2)


def test_two_items_with_the_same_picture_are_both_named():
    from app.stash_reader import _name

    runes = ["Ancient Rune of Blades", "Ancient Rune of Dueling"]
    assert _name(runes, None) == "Ancient Rune of Blades or Ancient Rune of Dueling"
    orbs = ["Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb"]
    assert [_name(orbs, level) for level in (None, 2, 3)] == orbs


@pytest.mark.parametrize("count", [12, 14, 20, 36])
def test_a_bright_part_of_the_icon_as_high_as_a_digit_never_gives_a_wrong_stack_size(icons, count):
    x, y = round(8 + 2 * CELL), round(8 + 1 * CELL)
    read = []
    for left in range(17, 30):  # from on the last digit to well beside it
        tab = _stash(icons, {(2, 3): (2, count, "")})
        tab.paste((250, 250, 250), (x + left, y + 4, x + left + 9, y + 14))
        image = Image.open(io.BytesIO(_jpeg(tab))).convert("RGB")
        read.append(stash_reader._first(stash_reader._read_count, image, x, y, CELL))
    assert set(read) <= {count, None}
    assert read[-4:] == [count] * 4
