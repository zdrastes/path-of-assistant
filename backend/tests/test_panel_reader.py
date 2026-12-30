"""Labeled synthetic panels with the existing anonymous icon and glyph renderer."""
import pytest

pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
from test_stash_reader import _stash, _icon, _png, NAMES  # noqa: E402
from app import panel_reader as panel, stash_reader as sr  # noqa: E402


@pytest.fixture
def stash(monkeypatch):
    raw = [_icon(seed) for seed in range(2)]
    library = sr._prepare({"0": NAMES[0], "1": ["Divine Orb"]},
                          {str(i): sr._icon_array(_png(icon)) for i, icon in enumerate(raw)})
    monkeypatch.setattr(panel, "_library", lambda: library)
    return _stash(raw, {(1, 1): (0, 18, ""), (2, 2): (1, 180, ""),
                        (3, 2): (0, 18, "II"), (4, 4): (0, 180, "III")}, 12, 12)


@pytest.mark.parametrize("layout", ["stash-12x12", "currency"])
def test_layout(stash, layout):
    if layout == "currency":
        grouped = Image.new("RGB", (480, 600))
        for i, (x, y) in enumerate([(8, 8), (61, 61), (61, 113), (166, 166)]):
            grouped.paste(stash.crop((x, y, x+54, y+54)), (58+75*i, 110+85*i))
        stash = grouped
    result = panel.read_panel(stash, "stash")
    assert result["layout"] == layout
    assert result["balances"] == {"Exalted Orb": 18, "Divine Orb": 180,
                                  "Greater Exalted Orb": 18, "Perfect Exalted Orb": 180}
    assert result["rejected"] == 0


def test_obstruction_and_incomplete_grid(stash):
    stash.paste((50, 20, 10), (61, 61, 114, 110))
    result = panel.read_panel(stash, "stash")
    assert "Divine Orb" not in result["balances"]
    assert result["rejected"] and result["grid"][1][1] == "?"
    assert result["grid"][8][5] == "."
    clip = stash.crop((0, 0, 340, 300))
    assert panel.read_panel(clip, "stash")["balances"] == {}
    assert panel.read_panel(clip, "merchant")["grid"] == []


def test_missing_number_does_not_reduce_a_known_stack(stash, monkeypatch):
    original = panel._read_icon

    def unreadable(image, box, library, counts):
        found = original(image, box, library, counts)
        if found and found["name"] == "Divine Orb":
            return {"name": "Exalted Orb"}
        return found

    monkeypatch.setattr(panel, "_read_icon", unreadable)
    result = panel.read_panel(stash, "stash")
    assert "Exalted Orb" not in result["balances"]
    assert result["rejected"] == 1


def test_rectangular_item_and_move(monkeypatch):
    monkeypatch.setattr(panel, "_library", lambda: None)
    img = _stash([], {}, 12, 12)
    gear = Image.fromarray(_icon(9)[:, :, :3]).resize((104, 157))
    img.paste(gear, (9, 9))
    first = panel.read_panel(img, "merchant")
    assert first["items"] == [dict(x=0, y=0, w=2, h=3)]
    img = _stash([], {}, 12, 12)
    img.paste(gear, (114, 9))
    second = panel.read_panel(img, "merchant")
    # If the adjacent item obscures a border it remains unknown, never free.
    assert second["grid"][0][0] == "." and second["grid"][0][2:4] == "##"
    assert second["items"] == [dict(x=2, y=0, w=2, h=3)]
    assert not panel.fits([".#.", "#.#", ".#.", "#.#"], 2, 3)
    assert not panel.fits(["..", ".?", ".."], 2, 3)
    assert panel.fits(["..", "..", ".."], 2, 3)


def test_refuse_ambiguous():
    ring = dict(x=0, y=0, w=1, h=1, base="Ruby Ring")
    offers = [dict(id=str(n), seen=3000, indexed=1200, base="Ruby Ring") for n in range(2)]
    assert panel.match_offers([ring], offers, 3000)[0]["match"] == "ambiguous"
    assert panel.match_offers([ring, ring], offers[:1], 3000)[0]["match"] == "ambiguous"
    assert panel.match_offers([ring], offers[:1], 3000)[0]["offer_id"] == "0"
    assert panel.match_offers([ring], offers, 5000)[0]["match"] == "unknown"
    assert panel.match_offers([ring], offers, 1000)[0]["match"] == "unknown"


def test_no_download(monkeypatch, tmp_path):
    monkeypatch.setattr(sr, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(sr, "_download", lambda *_: pytest.fail("unexpected network"))
    assert panel._library() is None
