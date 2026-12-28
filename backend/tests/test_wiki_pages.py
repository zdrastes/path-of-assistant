import asyncio

import httpx

from app import agent
from app.tools import wiki


def test_several_pages_come_without_their_tables_and_one_failure_hurts_no_other(monkeypatch):
    async def page(title):
        if title == "Down":
            raise httpx.ConnectError("no network")
        if title == "Nope":
            return {"error": "not found"}
        return {"title": title, "url": "u", "content": "What it does\n\n## Gem level progression\n\n| 1 |\n\n## Version history\n\nBuffed"}

    monkeypatch.setattr(wiki, "get_poe2_wiki_page", page)
    result = asyncio.run(wiki.get_poe2_wiki_pages(["Glory", "Glory", "Down", "Nope", "A", "B", "C", "D"]))
    first, down, nope = result["pages"][:3]
    assert first["content"] == "What it does\n\n## Version history\n\nBuffed"
    assert "ConnectError" in down["error"] and nope["error"] == "not found"
    assert len(result["pages"]) == wiki.MAX_PAGES and result["not_read"] == ["D"]


def test_the_agent_reads_how_things_work_before_it_judges_by_pob2():
    prompt = agent._build_system_prompt("full")
    assert prompt.index("Read before you judge") < prompt.index("support-gems --id")
    assert "Never rank or remove a skill by its own DPS" in prompt
