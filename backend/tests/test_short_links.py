"""Trade links the model never has to copy, and the resistance an upgrade search must require."""
import asyncio
import json
import os
import sys
import time

import pytest

from app import agent, short_links
from app.tool_guides import how_to_answer
from scripts import poe2_tool

URL = "https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast?q=%7B%22query%22%3A%7B%7D%2C%22sort%22%3A%7B%22price%22%3A%22asc%22%7D%7D"


@pytest.fixture(autouse=True)
def links_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(short_links, "LINKS_DIR", tmp_path / "links")
    return tmp_path / "links"


def test_a_link_comes_back_whole_however_the_text_is_cut():
    short = short_links.shorten(URL)
    assert len(short) < 65 and "%" not in short
    answer = f"See [this search]({short}), https://www.pathofexile.com/trade2 and http"
    for size in (1, 7, 33, len(answer)):
        links = short_links.Expander()
        pieces = [links.feed(answer[i : i + size]) for i in range(0, len(answer), size)]
        assert "".join(pieces) + links.flush() == answer.replace(short, URL)


@pytest.mark.parametrize("start", ["https://www.pathofexile.com/trade2/search/poe2/", "https://www.pathofexile.com/trade2/search/poe2/Standard/", "http://pathofexile.com/trade2/"])
def test_a_wrong_address_around_the_right_code_still_works(start):
    code = short_links.shorten(URL).rsplit("/", 1)[1]
    links = short_links.Expander()
    text = f"[a]({start}{code}) [b]({start}{code})"
    assert "".join(links.feed(char) for char in text) + links.flush() == f"[a]({URL}) [b]({URL})"


def test_text_without_a_link_is_not_held_back():
    links = short_links.Expander()
    assert links.feed("Wear the ring.") == "Wear the ring." and links.flush() == ""


def test_an_unknown_short_link_stays_and_is_called_broken():
    unknown = "https://www.pathofexile.com/trade2/search/poe2/poa-01234567"
    assert short_links.expand(unknown) == unknown
    assert agent._malformed_trade_urls(f"[x]({unknown})") == [unknown]
    assert agent._malformed_trade_urls("https://www.pathofexile.com/trade2/poa-12") != []
    assert agent._malformed_trade_urls("https://www.pathofexile.com/trade2/search/poe2/Standard/AbCd12") == []


def test_a_link_that_cannot_be_stored_stays_long(links_dir):
    links_dir.write_text("a file, not a folder")
    assert short_links.shorten(URL) == URL


def test_old_links_are_forgotten(links_dir):
    short_links.shorten(URL)
    short_links.forget_old_links()
    [path] = links_dir.glob("*.txt")
    old = time.time() - (short_links.KEEP_DAYS + 1) * 86400
    os.utime(path, (old, old))
    short_links.forget_old_links()
    assert not list(links_dir.glob("*.txt"))


@pytest.mark.parametrize("streamed", [True, False])
@pytest.mark.parametrize("ending", ["ok", "error"])
def test_the_chat_shows_and_keeps_the_real_link(monkeypatch, streamed, ending):
    answer = f"Buy it here: {short_links.shorten(URL)}"

    async def turn(**_kwargs):
        if streamed:
            for i in range(0, len(answer), 9):
                yield {"type": "token", "text": answer[i : i + 9]}
        if ending == "ok":
            yield {"type": "_turn_result", "response": answer, "streamed_any_delta": streamed}
        else:
            yield {"type": "_turn_error", "message": "stopped", "streamed_any_delta": streamed}

    monkeypatch.setattr(agent, "_run_cli_turn", turn)
    kept, state = [], {}

    async def run():
        return [ev async for ev in agent._stream_cli_attempt("claude", "x", "m", "p", 5, None, None, kept, state)]

    shown = "".join(ev["text"] for ev in asyncio.run(run()) if ev["type"] == "token")
    assert shown == "".join(kept) == ("" if ending == "error" and not streamed else f"Buy it here: {URL}")
    if ending == "ok":
        assert state["response"] == f"Buy it here: {URL}"


def test_earlier_answers_go_to_the_model_with_short_links():
    history = [{"role": "assistant", "content": f"[a]({URL})"}, {"role": "user", "content": "cheaper?"}]
    text = agent._format_recent_history(history)
    assert "?q=" not in text and short_links.expand(text).count(URL) == 1


def _tool(monkeypatch, capsys, *argv, in_chat=False):
    async def link(spec):
        return {"url": URL, "unresolved": [], "spec": spec}

    monkeypatch.setattr(poe2_tool, "build_trade_search_link", link)
    if in_chat:
        monkeypatch.setenv(short_links.ENV_FLAG, "1")
    else:
        monkeypatch.delenv(short_links.ENV_FLAG, raising=False)
    monkeypatch.setattr(sys, "argv", ["poe2_tool.py", "trade-link", *argv])
    poe2_tool.main()
    return json.loads(capsys.readouterr().out)


def test_only_a_chat_of_the_app_gets_short_links(monkeypatch, capsys):
    assert _tool(monkeypatch, capsys, "--category", "ring")["url"] == URL
    out = _tool(monkeypatch, capsys, "--category", "ring", in_chat=True)
    assert short_links.is_short(out["url"]) and short_links.expand(out["url"]) == URL
    assert list(out)[:2] == ["url", "how_to_answer"]
    assert agent._CLI_ENV[short_links.ENV_FLAG] == "1"


RING = ["--category", "ring", "--stat", "+60 to maximum Life", "--stat", "+30% to Fire Resistance", "--stat", "+30% to Cold Resistance"]


def test_an_upgrade_search_must_require_a_resistance(monkeypatch, capsys):
    out = _tool(monkeypatch, capsys, *RING, "--min-matches", "2")
    assert out["error"] == "which_resistance" and len(out["optional_now"]) == 2 and "url" not in out
    # One of them required, every mod required anyway, or left open on purpose
    assert "url" in _tool(monkeypatch, capsys, *RING, "--min-matches", "2", "--must-stat", "+35% to Lightning Resistance")
    assert "url" in _tool(monkeypatch, capsys, *RING)
    out = _tool(monkeypatch, capsys, *RING, "--min-matches", "2", "--resistances-optional")
    assert "url" in out and "resistances_optional" not in out["spec"]


def test_rules_come_only_with_the_result_they_are_about():
    assert how_to_answer("wiki-page", {"content": "x"}) == [] and how_to_answer("tree-path", []) == []
    assert "rate" not in " ".join(how_to_answer("trade-price", {"url": URL, "price": 1}))
    assert "do NOT call it again" in how_to_answer("trade-price", {"error": "rate_limited"})[0]
    assert "do NOT retry" in how_to_answer("trade-price", {"error": "busy"})[0]
    trial = {"ok": True, "with_best_supports": {"dps": 1}}
    assert how_to_answer("support-gems", trial) == how_to_answer("try-skill", trial)
