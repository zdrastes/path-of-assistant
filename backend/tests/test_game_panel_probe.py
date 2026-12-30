"""No screenshots or user data: fake windows and generated in-memory labels."""
import ctypes
import os
import struct
import threading
from types import SimpleNamespace

import pytest

from app import game_panel_probe as probe


@pytest.mark.parametrize("text,expected", [
    ("СУНДУК", "stash"), ("Тайник", "stash"), ("Stash", "stash"),
    ("Merchant's Stash", "merchant"), ("ТОРГОВЕЦ", "merchant"),
    ("Торговля Лавка Выручка (только забрать)", "merchant"),
    ("Торговля", "unknown"), ("Торговля Лавка", "unknown"), ("Торговля Выручка", "unknown"),
    ("Buy / Sell", "unknown"), ("Инвентарь", "unknown"), ("", "unknown"),
])
def test_labels(text, expected):
    assert probe.classify(text) == expected


def test_background_screen_watch_is_disabled_even_when_requested(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Background screen reader was created")
    monkeypatch.setattr(probe,"_Window",forbidden)
    monkeypatch.setattr(probe,"_LocalOCR",forbidden)
    monkeypatch.setenv("POA_PANEL_PROBE","1")
    assert probe.PanelProbe().watch(threading.Event(),forbidden,forbidden) is None


def test_pending_read_invalidated_by_alt_tab_resize_exit_and_timeout(monkeypatch):
    state = probe.PanelProbe()
    stop = threading.Event()
    calls = []
    tick = [1.]
    monkeypatch.setattr(probe.time, "monotonic", lambda: tick[0])
    target = [None]
    window = state._window = SimpleNamespace(target=lambda: target[0],
                                            capture=lambda t: calls.append(t) or object())
    reader = SimpleNamespace(read=lambda frame: "stash")
    def poll():
        state.poll(window, reader, stop)
        return state.status()
    assert poll() == "idle" and not calls
    target[0] = (1, 123, 1280, 720)
    assert poll() == "unknown" and poll() == "stash"
    target[0] = (1, 123, 1920, 1080)
    assert poll() == "unknown"
    reader.read = lambda frame: state.focus_changed() or "stash"
    assert poll() == "idle"
    reader.read = lambda frame: "merchant"
    assert poll() == "unknown" and poll() == "merchant"
    tick[0] += 3
    assert state.status() == "idle"
    reader.read = lambda frame: tick.__setitem__(0, tick[0]+1.1) or "merchant"
    assert poll() == "idle"
    reader.read = lambda frame: stop.set() or "merchant"
    assert poll() == "idle"


@pytest.mark.parametrize("width,height", [(1280,720), (1920,1080), (3440,1440), (3840,2160)])
def test_small_client_region(width, height):
    x,y,w,h = probe.title_region(width,height)
    assert x>=0 and y>=0 and x+w<=width and y+h<=height
    assert w*h < .085*width*height
    assert probe.title_region(100,50) is None


@pytest.mark.skipif(os.name!="nt", reason="Windows GDI")
def test_capture_synthetic_client_never_desktop():
    window = probe._Window(lambda: 123)
    target = (18, 123, 1280, 720, probe.title_region(1280,720))
    window.target = lambda: target
    # The source device is a private memory DC holding a uniform colour.
    source = window.CreateCompatibleDC(None)
    data = ctypes.c_void_p()
    info = ctypes.create_string_buffer(struct.pack("<IiiHH24x",40,1280,-720,1,32))
    bitmap = window.CreateDIBSection(source,info,0,ctypes.byref(data),None,0)
    assert source and bitmap
    old = window.SelectObject(source,bitmap)
    released = []
    window.GetDC = lambda hwnd: source if hwnd == 18 else None
    window.ReleaseDC = lambda hwnd,dc: released.append((hwnd,dc))
    try:
        ctypes.memset(data, 211, 1280*720*4)
        image = window.capture(target)
        assert image.size == target[-1][2:] and image.getpixel((0,0))==(211,211,211)
        assert released == [(18,source)]
        window.target = lambda: None
        assert window.capture(target) is None
        assert released == [(18,source)]
    finally:
        window.SelectObject(source,old)
        window.DeleteObject(bitmap)
        window.DeleteDC(source)


@pytest.mark.skipif(os.name!="nt", reason="Windows OCR")
def test_windows_ocr_synthetic_headings():
    from PIL import Image, ImageDraw, ImageFont
    pytest.importorskip("clr")
    try:
        reader = probe._LocalOCR()
    except RuntimeError as err:
        if "OCR packs" in str(err):
            pytest.skip("No Windows OCR pack installed")
        raise
    if len(reader.engines) != 2:
        pytest.skip("Both Russian and English OCR packs required")
    for w,h in [(1280,720),(1920,1080),(3440,1440),(3840,2160)]:
        for label in ("Сундук","Тайник","Торговец","Stash","Merchant","Inventory"):
            image = Image.new("RGB",probe.title_region(w,h)[2:],"#20170E")
            ImageDraw.Draw(image).text((int(.3*h),int(.055*h)), label,
                font=ImageFont.truetype("times.ttf",int(.028*h)),fill="#e8c99a",anchor="mm")
            assert reader.read(image) == probe.classify(label)
