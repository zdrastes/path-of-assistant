"""A free Google account lacks Gemini Neon: the chat goes on with a model the account has."""

import asyncio
from unittest.mock import patch

import pytest

from app import agent, cli_models
from app.config import Settings

FREE = ["gemini-helium-high", "gemini-helium-low", "gemini-4-hydrogen-high", "gemini-4-hydrogen-low"]
NO_MODEL = (
    'invalid model selection (--model "gemini-4-neon-high" --effort ""): model gemini-4-neon-high is not '
    "recognized as a known model or custom model in settings"
)


@pytest.fixture(autouse=True)
def _clean():
    cli_models.forget_account_models()
    yield
    cli_models.forget_account_models()


def _ask(offered: list[str], error: str = NO_MODEL) -> tuple[list[dict], list[str]]:
    asked: list[str] = []

    async def fake_turn(**kwargs):
        asked.append(kwargs["model"])
        if kwargs["model"] in FREE:
            yield {"type": "_turn_result", "response": "Yes.", "conversation_id": "c"}
        else:
            yield {"type": "_turn_error", "message": error}

    async def go():
        history = [{"role": "user", "content": "Is Lightning Arrow good?"}]
        return [ev async for ev in agent.stream_poe2_chat(history=history, mode="deep")]

    settings = Settings(_env_file=None, cli_provider="agy", cli_fallback_provider="", agy_deep_model="gemini-4-neon-high")
    with (
        patch("app.agent.get_settings", return_value=settings),
        patch("app.agent.shutil.which", return_value="agy"),
        patch("app.agent._run_cli_turn", side_effect=fake_turn),
        patch("app.cli_models.list_cli_models", return_value=[{"id": m, "label": m} for m in offered]),
    ):
        return asyncio.run(go()), asked


def test_goes_on_with_a_model_of_the_account_and_remembers_it():
    events, asked = _ask(FREE)
    assert asked == ["gemini-4-neon-high", "gemini-4-hydrogen-high"]
    assert [e["model"] for e in events if e["type"] == "meta"][-1] == "gemini-4-hydrogen-high"
    assert events[-1]["type"] == "done" and not any(e["type"] == "error" for e in events)
    # The next question asks the right model straight away
    assert _ask(FREE)[1] == ["gemini-4-hydrogen-high"]


def test_another_account_starts_over():
    _ask(FREE)
    cli_models.forget_account_models()
    assert cli_models.usable_model("agy", "gemini-4-neon-high") == "gemini-4-neon-high"


@pytest.mark.parametrize(
    ("offered", "error"),
    [
        (["gemini-4-neon-high"], NO_MODEL),  # the list could not be read: it is the configured one
        ([], NO_MODEL),
        (FREE, "some other error"),
    ],
)
def test_no_second_try_without_a_reason(offered, error):
    events, asked = _ask(offered, error)
    assert asked == ["gemini-4-neon-high"]
    assert events[-1] == {"type": "error", "message": error}
